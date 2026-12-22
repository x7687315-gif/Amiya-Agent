"""Tool System（Phase 2A）离线测试：五类拦截 + 白名单 + 幂等 + L3 禁用。

所有测试零网络、零真实工具副作用；cancel/审批器用内存替身。
"""
import json
import threading
import time

import pytest

from core.application import build_runtime_stack
from core.memory.store import SQLiteMemoryStore
from core.tools import (
    ApprovalOutcome,
    PermissionLevel,
    PermissionManager,
    SchemaValidator,
    ToolExecutor,
    ToolRegistry,
    ToolResult,
    ToolSpec,
)
from core.tools.base import ToolResultErrorCode
from core.tools.permissions import Approver


class _EchoTool:
    def __init__(self, *, permission=PermissionLevel.L0, delay=0.0,
                 raise_exc=False, spec_name="echo"):
        self.spec = ToolSpec(
            name=spec_name,
            description="回显输入（测试工具）",
            parameters={
                "type": "object",
                "properties": {"text": {"type": "string", "maxLength": 20}},
                "required": ["text"],
                "additionalProperties": False,
            },
            permission=permission,
            timeout_s=0.4,
        )
        self._delay = delay
        self._raise = raise_exc

    def execute(self, args, *, cancel=None):
        if self._delay:
            time.sleep(self._delay)
        if self._raise:
            raise RuntimeError("工具内部炸了")
        return ToolResult.success(args["text"])


class _Approver:
    def __init__(self, outcome):
        self.outcome = outcome
        self.calls = []

    def ask(self, *, tool_name, reason, args):
        self.calls.append(tool_name)
        return self.outcome


def _registry_with(tool):
    r = ToolRegistry()
    r.register(tool)
    return r


# ---------- base / registry ----------

def test_spec_rejects_bad_name():
    with pytest.raises(ValueError):
        ToolSpec("Bad-Name", "x", {"type": "object"}, PermissionLevel.L0)


def test_spec_rejects_l3():
    with pytest.raises(ValueError, match="L3"):
        ToolSpec("danger", "x", {"type": "object"}, PermissionLevel.L3)


def test_registry_whitelist_schema():
    r = _registry_with(_EchoTool())
    schemas = r.schemas()
    assert len(schemas) == 1
    fn = schemas[0]["function"]
    assert set(fn) == {"name", "description", "parameters"}
    assert "execute" not in fn and "permission" not in fn and "timeout_s" not in fn


def test_registry_duplicate_rejected_and_disposer():
    r = ToolRegistry()
    tool = _EchoTool()
    dispose = r.register(tool)
    with pytest.raises(ValueError):
        r.register(_EchoTool())
    dispose()
    assert len(r) == 0


# 工具声明的字节稳定性（Stage C，2026-12-12）。这两组是护栏，不是红灯用例：
# registry.schemas() 本来就按名字排序，这里把现状钉住，免得以后有人改成按注册顺序导出。

def test_registry_schema_order_is_independent_of_registration_order():
    """工具声明的顺序与注册顺序无关：按名字排序。

    模型每次请求看到的 tools 字节只由「注册了哪些工具」决定；装配代码里调换 register
    的先后，不应让任务路径的请求前缀悄悄变化。
    """
    names = ["zeta", "alpha", "mid", "beta"]
    orders = [names, list(reversed(names)), names[2:] + names[:2], names[1::2] + names[::2]]
    exported = []
    for order in orders:
        r = ToolRegistry()
        for n in order:
            r.register(_EchoTool(spec_name=n))
        exported.append(json.dumps(r.schemas(), ensure_ascii=False).encode("utf-8"))
    assert all(b == exported[0] for b in exported), "导出顺序随注册顺序变了"
    assert [s["function"]["name"] for s in json.loads(exported[0])] == sorted(names)


def test_builtin_tools_declaration_bytes_are_identical_across_stacks():
    """两次独立装配的 Runtime 栈，工具声明是同一串字节，且顺序固定。"""
    store = SQLiteMemoryStore(":memory:")
    stack = build_runtime_stack(llm=object(), store=store, max_steps=8,
                                max_timeout_s=120, max_total_tokens=0)
    again = build_runtime_stack(llm=object(), store=store, max_steps=8,
                                max_timeout_s=120, max_total_tokens=0)

    def dump(s):
        return json.dumps(s.registry.schemas(), ensure_ascii=False).encode("utf-8")

    assert dump(stack) == dump(again)
    names = [s["function"]["name"] for s in stack.registry.schemas()]
    assert names == ["calculate", "delete_task", "get_time", "manage_task"]
    store.close()


# ---------- validator ----------

def test_validator_required_and_extra():
    v = SchemaValidator()
    spec = _EchoTool().spec
    assert v.validate(spec.parameters, {"text": "hi"})[0] is True
    ok, msg = v.validate(spec.parameters, {"wrong": "hi"})
    assert not ok and "缺少" in msg
    ok, msg = v.validate(spec.parameters, {"text": "hi", "extra": 1})
    assert not ok and "额外字段" in msg
    ok, msg = v.validate(spec.parameters, {"text": "x" * 21})
    assert not ok and "长度" in msg


# ---------- executor 五类拦截 ----------

def test_unknown_tool():
    ex = ToolExecutor(ToolRegistry())
    r = ex.execute("c1", "not_exist", {})
    assert not r.ok and r.error_code == ToolResultErrorCode.UNKNOWN_TOOL.value


def test_invalid_args_rejected():
    ex = ToolExecutor(_registry_with(_EchoTool()))
    r = ex.execute("c1", "echo", {"text": "x" * 30})
    assert not r.ok and r.error_code == ToolResultErrorCode.INVALID_ARGS.value


def test_idempotency():
    ex = ToolExecutor(_registry_with(_EchoTool()))
    r1 = ex.execute("c1", "echo", {"text": "a"})
    r2 = ex.execute("c1", "echo", {"text": "b"})
    assert r1.ok and not r2.ok and r2.error_code == ToolResultErrorCode.DUPLICATE_CALL.value


def test_l2_without_approver_denied():
    ex = ToolExecutor(_registry_with(_EchoTool(permission=PermissionLevel.L2)))
    r = ex.execute("c2", "echo", {"text": "a"})
    assert not r.ok and r.error_code == ToolResultErrorCode.PERMISSION_DENIED.value


def test_l2_approval_allowed_once():
    ex = ToolExecutor(_registry_with(_EchoTool(permission=PermissionLevel.L2)))
    r = ex.execute("c3", "echo", {"text": "a"},
                   approver=_Approver(ApprovalOutcome.ALLOWED_ONCE))
    assert r.ok and r.content == "a"


def test_l2_approval_rejected():
    ex = ToolExecutor(_registry_with(_EchoTool(permission=PermissionLevel.L2)))
    r = ex.execute("c4", "echo", {"text": "a"},
                   approver=_Approver(ApprovalOutcome.REJECTED))
    assert not r.ok and r.error_code == ToolResultErrorCode.PERMISSION_DENIED.value


def test_approval_exception_fail_closed():
    class _Broken:
        def ask(self, **kwargs):
            raise RuntimeError("审批器崩了")

    ex = ToolExecutor(_registry_with(_EchoTool(permission=PermissionLevel.L2)))
    r = ex.execute("c5", "echo", {"text": "a"}, approver=_Broken())
    assert not r.ok and r.error_code == ToolResultErrorCode.PERMISSION_DENIED.value


def test_timeout():
    ex = ToolExecutor(_registry_with(_EchoTool(delay=2.0)))
    t0 = time.monotonic()
    r = ex.execute("c6", "echo", {"text": "a"})
    assert not r.ok and r.error_code == ToolResultErrorCode.TIMEOUT.value
    assert time.monotonic() - t0 < 1.5  # 0.4s 超时生效


def test_tool_exception_converged():
    ex = ToolExecutor(_registry_with(_EchoTool(raise_exc=True)))
    r = ex.execute("c7", "echo", {"text": "a"})
    assert not r.ok and r.error_code == ToolResultErrorCode.EXECUTION_ERROR.value


def test_cancel_before_execute():
    ex = ToolExecutor(_registry_with(_EchoTool()))
    ev = threading.Event()
    ev.set()
    r = ex.execute("c8", "echo", {"text": "a"}, cancel=ev)
    assert not r.ok and r.error_code == ToolResultErrorCode.EXECUTION_ERROR.value


# ---------- permissions ----------

def test_permission_levels():
    pm = PermissionManager()
    spec_l0 = _EchoTool().spec
    assert pm.check(spec_l0, {}).allowed
    spec_l2 = _EchoTool(permission=PermissionLevel.L2).spec
    assert not pm.check(spec_l2, {}).allowed


# ---------- Stage B / H9（2026-12-12）：线程池关闭接口 ----------
# 过去线程池没有 shutdown：池与 worker 线程随进程常驻，没有任何途径释放。

def test_shutdown_is_idempotent_and_rejects_new_work():
    ex = ToolExecutor(_registry_with(_EchoTool()))
    assert ex.execute("c1", "echo", {"text": "a"}).ok
    ex.shutdown()
    ex.shutdown()                                   # 幂等：重复调用不抛
    r = ex.execute("c2", "echo", {"text": "b"})
    assert not r.ok and r.error_code == ToolResultErrorCode.EXECUTION_ERROR.value
    assert "关闭" in r.content


def test_shutdown_does_not_wait_and_cancels_queued_work():
    """两个 worker 都在忙时，shutdown 必须立刻返回；排队中的调用被取消并立刻返回。"""
    ex = ToolExecutor(_registry_with(_EchoTool(delay=1.2)))
    timeout = ToolResultErrorCode.TIMEOUT.value
    # 两次调用各自 0.4s 超时返回，但 worker 会把 1.2s 睡完 → 此刻两个 worker 都在忙
    assert ex.execute("c-busy-1", "echo", {"text": "x"}).error_code == timeout
    assert ex.execute("c-busy-2", "echo", {"text": "x"}).error_code == timeout
    box = {}

    def queued_call():
        box["r"] = ex.execute("c-queued", "echo", {"text": "x"})     # 池满 → 排队

    queued = threading.Thread(target=queued_call, daemon=True)
    queued.start()
    time.sleep(0.1)

    t0 = time.monotonic()
    ex.shutdown()
    assert time.monotonic() - t0 < 0.3              # wait=False：不等还在忙的 worker

    queued.join(timeout=1.0)
    assert not queued.is_alive(), "排队中的调用没有被取消，一直等到了超时"
    assert "关闭" in box["r"].content


# ---------- Stage B / M5（2026-12-12）：幂等占坑时机 ----------
# 过去 tool_call_id 在参数校验与权限判定**之前**就被记为"已执行"：被拒绝的调用白占一个坑，
# 同一 id 改对参数重试（或审批通过后重试）会被误报 duplicate_call。

def test_validation_failure_does_not_claim_idempotency_slot():
    ex = ToolExecutor(_registry_with(_EchoTool()))
    r1 = ex.execute("c1", "echo", {"text": "x" * 30})            # 参数校验失败
    assert r1.error_code == ToolResultErrorCode.INVALID_ARGS.value
    r2 = ex.execute("c1", "echo", {"text": "fixed"})             # 同一 id，改对后重试
    assert r2.ok and r2.content == "fixed", (r2.error_code, r2.content)


def test_permission_denied_does_not_claim_idempotency_slot():
    ex = ToolExecutor(_registry_with(_EchoTool(permission=PermissionLevel.L2)))
    r1 = ex.execute("c1", "echo", {"text": "a"})                 # 无审批器 → fail-closed 拒绝
    assert r1.error_code == ToolResultErrorCode.PERMISSION_DENIED.value
    r2 = ex.execute("c1", "echo", {"text": "a"},
                    approver=_Approver(ApprovalOutcome.ALLOWED_ONCE))   # 审批通过后重试
    assert r2.ok and r2.content == "a", (r2.error_code, r2.content)


def test_failed_execution_still_claims_idempotency_slot():
    """真正执行过（哪怕失败）的调用仍占坑：有副作用的工具不能因为失败就被重复执行。"""
    ex = ToolExecutor(_registry_with(_EchoTool(raise_exc=True)))
    r1 = ex.execute("c1", "echo", {"text": "a"})
    assert r1.error_code == ToolResultErrorCode.EXECUTION_ERROR.value
    r2 = ex.execute("c1", "echo", {"text": "a"})
    assert r2.error_code == ToolResultErrorCode.DUPLICATE_CALL.value
