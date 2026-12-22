"""Phase 3B 测试：状态机 + EventBus + RunRepository + Runtime 循环（全离线，fake LLM）。"""
import threading

import pytest

from core.context import AssembledContext
from core.llm_client import LLMError, LLMResponse, ToolCall
from core.memory.store import SQLiteMemoryStore
from core.runtime import (
    AgentEvent, AgentRuntime, EventBus, EventType, InvalidTransition,
    RunRepository, RunStateMachine, RunStatus,
)
from core.tools import ToolExecutor, ToolRegistry, ToolResult, ToolSpec
from core.tools.base import PermissionLevel
from core.tools.builtin import TimeTool
from core.verification import (
    BLOCKED, CANCELLED, COMPLETED_UNVERIFIED, COMPLETED_VERIFIED, FAILED,
)


# ---------- 状态机 ----------

def test_state_machine_transitions():
    assert RunStateMachine.can(RunStatus.CREATED, RunStatus.RUNNING)
    assert RunStateMachine.can(RunStatus.RUNNING, RunStatus.WAITING_APPROVAL)
    assert RunStateMachine.can(RunStatus.WAITING_APPROVAL, RunStatus.RUNNING)
    assert not RunStateMachine.can(RunStatus.COMPLETED, RunStatus.RUNNING)
    assert not RunStateMachine.can(RunStatus.CANCELLED, RunStatus.COMPLETED)
    assert RunStateMachine.is_terminal(RunStatus.COMPLETED)
    with pytest.raises(InvalidTransition):
        RunStateMachine.require(RunStatus.COMPLETED, RunStatus.RUNNING)


# ---------- EventBus ----------

def test_event_bus_seq_and_subscriber_isolation():
    bus = EventBus()
    got = []
    bus.subscribe(got.append)
    bus.subscribe(lambda e: (_ for _ in ()).throw(RuntimeError("sub crash")))
    e1 = bus.emit("r1", EventType.RUN_STARTED, {"a": 1})
    e2 = bus.emit("r1", EventType.THINKING_STARTED)
    assert e1.seq == 1 and e2.seq == 2
    assert isinstance(e1, AgentEvent) and e1.ts
    assert len(got) == 2  # 崩溃订阅者不影响其他订阅者
    assert bus.emit("r2", EventType.RUN_STARTED).seq == 1  # 按 run 独立递增


def test_event_bus_disposer():
    bus = EventBus()
    got = []
    d = bus.subscribe(got.append)
    bus.emit("r", EventType.RUN_STARTED)
    d()
    bus.emit("r", EventType.RUN_STARTED)
    assert len(got) == 1


# ---------- RunRepository ----------

def test_run_repository_crud(tmp_path):
    store = SQLiteMemoryStore(str(tmp_path / "run.db"))
    repo = RunRepository(store)
    rid = repo.create_run("s1", trigger="task")
    assert repo.get_run(rid).status is RunStatus.CREATED
    repo.start_run(rid)
    assert repo.get_run(rid).status is RunStatus.RUNNING
    s1 = repo.add_step(rid, 1, "model_request", "running")
    repo.finish_step(s1, "ok", result_summary="done")
    repo.set_status(rid, RunStatus.COMPLETED, final_response="最终", completed_at="now")
    assert repo.get_run(rid).status is RunStatus.COMPLETED
    steps = repo.list_steps(rid)
    assert len(steps) == 1 and steps[0].status == "ok"
    assert store._conn.execute("SELECT final_response FROM agent_run WHERE run_id=?",
                               (rid,)).fetchone()[0] == "最终"
    store.close()


# ---------- Fake LLM / Tool ----------

class _FakeTool:
    def __init__(self):
        self.spec = ToolSpec("fake", "fake tool", {"type": "object"}, PermissionLevel.L0,
                             timeout_s=2.0)
        self.calls = []

    def execute(self, args, *, cancel=None):
        self.calls.append(args)
        return ToolResult.success("fake-result")


class _ScriptedLLM:
    """按脚本返回：tool_calls 轮 → tool_calls 轮 → 最终文本。"""

    def __init__(self, script):
        self.script = list(script)
        self.payloads = []
        self.cancel_seen = []

    def chat_with_tools(self, system, messages, **kwargs):
        self.payloads.append(list(messages))
        self.cancel_seen.append(kwargs.get("cancel"))
        item = self.script.pop(0)
        if isinstance(item, Exception):
            raise item
        return item


def _ctx():
    return AssembledContext(system_prompt="SYS", messages=[{"role": "user", "content": "do it"}])


def _setup(tmp_path, llm, *, tool=None):
    store = SQLiteMemoryStore(str(tmp_path / "rt.db"))
    reg = ToolRegistry()
    t = tool or _FakeTool()
    reg.register(t)
    ex = ToolExecutor(reg)
    repo = RunRepository(store)
    bus = EventBus()
    rt = AgentRuntime(llm=llm, executor=ex, repo=repo, bus=bus, **_BUDGET)
    return store, rt, bus, repo, t


# ---------- Runtime 循环 ----------

def test_runtime_two_tool_rounds_then_final(tmp_path):
    tc1 = ToolCall("id1", "fake", {})
    tc2 = ToolCall("id2", "fake", {})
    llm = _ScriptedLLM([
        LLMResponse(None, [tc1], "tool_calls"),
        LLMResponse(None, [tc2], "tool_calls"),
        LLMResponse("全部完成", [], "stop"),
    ])
    store, rt, bus, repo, tool = _setup(tmp_path, llm)
    events = []
    bus.subscribe(events.append)

    result = rt.run(_ctx(), session_id="s1", tools=[tool.spec.white_listed_schema()])
    assert result.status is RunStatus.COMPLETED
    assert result.final_response == "全部完成"
    assert result.steps_used >= 4
    assert len(tool.calls) == 2
    types = [e.type for e in events]
    assert EventType.RUN_STARTED in types
    assert types.count(EventType.TOOL_COMPLETED) == 2
    assert types[-1] == EventType.RUN_COMPLETED
    # 2026-11-30 修订：不再伪造空串——没有思考内容就不写该字段；
    # 有则必须原样回传（空串会被服务端判为篡改）。
    for payload in llm.payloads[1:]:
        for m in payload:
            if m.get("role") == "assistant":
                assert m.get("reasoning_content", None) != ""
    store.close()


def test_runtime_no_tool_final(tmp_path):
    llm = _ScriptedLLM([LLMResponse("直接回答", [], "stop")])
    store, rt, bus, repo, tool = _setup(tmp_path, llm)
    result = rt.run(_ctx(), session_id="s1", tools=[tool.spec.white_listed_schema()])
    assert result.status is RunStatus.COMPLETED and result.final_response == "直接回答"
    assert len(tool.calls) == 0
    store.close()


def test_runtime_budget_exceeded(tmp_path):
    tc = ToolCall("idX", "fake", {})
    llm = _ScriptedLLM([LLMResponse(None, [tc], "tool_calls") for _ in range(10)])
    store, rt, bus, repo, tool = _setup(tmp_path, llm)
    result = rt.run(_ctx(), session_id="s1", tools=[tool.spec.white_listed_schema()])
    # 2026-11-30：同一工具连续失败 2 次会先触发 L2 熔断（ABSTAINED），
    # 优先于步数预算——报告 §2.2 要求"禁止耗尽步数空转"。
    assert result.status in (RunStatus.FAILED, RunStatus.ABSTAINED)
    store.close()


def test_runtime_cancel_at_boundary(tmp_path):
    # 脚本：第一次工具调用后取消，第二次循环边界应识别
    tc = ToolCall("idY", "fake", {})
    llm = _ScriptedLLM([
        LLMResponse(None, [tc], "tool_calls"),
        LLMResponse(None, [tc], "tool_calls"),
    ])
    store, rt, bus, repo, tool = _setup(tmp_path, llm)
    ev = threading.Event()
    original = llm.chat_with_tools

    def cancel_after_first(*a, **kw):
        r = original(*a, **kw)
        ev.set()
        return r

    llm.chat_with_tools = cancel_after_first
    result = rt.run(_ctx(), session_id="s1", tools=[tool.spec.white_listed_schema()],
                    cancel=ev)
    assert result.status is RunStatus.CANCELLED
    store.close()


def test_runtime_llm_error_classified(tmp_path):
    llm = _ScriptedLLM([LLMError("401 bad key", "auth", 401)])
    store, rt, bus, repo, tool = _setup(tmp_path, llm)
    events = []
    bus.subscribe(events.append)
    result = rt.run(_ctx(), session_id="s1", tools=[tool.spec.white_listed_schema()])
    assert result.status is RunStatus.FAILED and "bad key" in result.error
    assert EventType.RUN_FAILED in [e.type for e in events]
    store.close()


# ---------------------------------------------------------------------------
# Stage B / M5（2026-12-12）：熔断跨 Run 泄漏 + verified 终态不可达
# ---------------------------------------------------------------------------

_BAD_TIME_CALL = {"timezone": "Not/AZone"}      # 让真实 TimeTool 返回 invalid_args 失败


def test_failure_streak_does_not_leak_across_runs(tmp_path):
    """_fail_streak 过去是 Runtime 实例级状态：两个**不同的** Run 各失败一次，第二个 Run 的
    第一次失败就被算成"连续失败"而熔断。连续失败必须只在同一个 Run 内计数。"""
    llm = _ScriptedLLM([
        LLMResponse(None, [ToolCall("id-leak-1", "get_time", _BAD_TIME_CALL)], "tool_calls"),
        LLMResponse("第一轮结束", [], "stop"),
        LLMResponse(None, [ToolCall("id-leak-2", "get_time", _BAD_TIME_CALL)], "tool_calls"),
        LLMResponse("第二轮结束", [], "stop"),
    ])
    store, rt, bus, repo, tool = _setup(tmp_path, llm, tool=TimeTool())
    try:
        tools = [tool.spec.white_listed_schema()]
        first = rt.run(_ctx(), session_id="s1", tools=tools)
        second = rt.run(_ctx(), session_id="s1", tools=tools)
        assert first.status is RunStatus.COMPLETED, first.error
        assert second.status is RunStatus.COMPLETED, second.error
        assert llm.script == []                 # 四轮回复都被消费：两个 Run 都走到了最终回答
    finally:
        store.close()


def test_verified_when_caller_supplies_a_passing_acceptance_check(tmp_path):
    """引擎从不给 verify() 传 acceptance_met，verified 终态永远到不了。调用方提供**确定性**
    验收函数且判定通过时，必须能到 completed_verified。"""
    llm = _ScriptedLLM([
        LLMResponse(None, [ToolCall("id-acc", "fake", {})], "tool_calls"),
        LLMResponse("好了", [], "stop"),
    ])
    store, rt, bus, repo, tool = _setup(tmp_path, llm)
    try:
        result = rt.run(_ctx(), session_id="s1", tools=[tool.spec.white_listed_schema()],
                        acceptance=lambda ledger: ledger.total >= 1 and ledger.failures == 0)
        assert result.status is RunStatus.COMPLETED
        assert result.verification == COMPLETED_VERIFIED
    finally:
        store.close()


def test_without_acceptance_check_a_successful_run_stays_unverified(tmp_path):
    """没有验收函数 = 没有可自动校验的标准。工具全部成功也不能自称"已验证"。"""
    llm = _ScriptedLLM([
        LLMResponse(None, [ToolCall("id-noacc", "fake", {})], "tool_calls"),
        LLMResponse("好了", [], "stop"),
    ])
    store, rt, bus, repo, tool = _setup(tmp_path, llm)
    try:
        result = rt.run(_ctx(), session_id="s1", tools=[tool.spec.white_listed_schema()])
        assert result.status is RunStatus.COMPLETED
        assert result.verification == COMPLETED_UNVERIFIED
    finally:
        store.close()


@pytest.mark.parametrize("check", [
    lambda ledger: False,                       # 判定不通过
    lambda ledger: (_ for _ in ()).throw(RuntimeError("验收器崩了")),   # 验收器自身出错
])
def test_acceptance_check_that_fails_or_raises_never_yields_verified(tmp_path, check):
    """验收不通过、或验收器自己抛异常，都只能算"没验过"；验收器出错也不能中断 Run。"""
    llm = _ScriptedLLM([
        LLMResponse(None, [ToolCall("id-acc-bad", "fake", {})], "tool_calls"),
        LLMResponse("好了", [], "stop"),
    ])
    store, rt, bus, repo, tool = _setup(tmp_path, llm)
    try:
        result = rt.run(_ctx(), session_id="s1", tools=[tool.spec.white_listed_schema()],
                        acceptance=check)
        assert result.status is RunStatus.COMPLETED
        assert result.verification == COMPLETED_UNVERIFIED
    finally:
        store.close()


# ---------------------------------------------------------------------------
# Stage C / N10（2026-12-12）：每条终态都要带 verification
#
# 背景：_finish 收下 verification 形参，却只有「完成」路径有人在传。取消 / 失败 / 熔断 /
# 预算这些终态的 RunResult.verification 一律是空串——统计六态分布时，这些 Run 会从
# 分母里消失。约定见 docs/2x/STAGE_1_HANDOFF.md §2：非完成终态用
# verify(blocked_reason=…, cancelled=…) 表达。
#
# 预算三项显式给出（Stage C 起引擎不再有隐含默认值）；数字取与旧默认值相同。
# ---------------------------------------------------------------------------

_BUDGET = dict(max_steps=5, max_timeout_s=120.0, max_total_tokens=0)


def _runtime(tmp_path, llm, tool=None, **budget):
    store = SQLiteMemoryStore(str(tmp_path / "rt.db"))
    reg = ToolRegistry()
    chosen = tool or _FakeTool()
    reg.register(chosen)
    rt = AgentRuntime(llm=llm, executor=ToolExecutor(reg), repo=RunRepository(store),
                      bus=EventBus(), **{**_BUDGET, **budget})
    return store, rt, chosen


def test_cancelled_run_carries_cancelled_verification(tmp_path):
    llm = _ScriptedLLM([LLMResponse("不该被用到", [], "stop")])
    store, rt, tool = _runtime(tmp_path, llm)
    try:
        cancel = threading.Event()
        cancel.set()
        result = rt.run(_ctx(), session_id="s", tools=[tool.spec.white_listed_schema()],
                        cancel=cancel)
        assert result.status is RunStatus.CANCELLED
        assert result.verification == CANCELLED
    finally:
        store.close()


def test_llm_failure_carries_failed_verification(tmp_path):
    llm = _ScriptedLLM([LLMError("401 bad key", "auth", 401)])
    store, rt, tool = _runtime(tmp_path, llm)
    try:
        result = rt.run(_ctx(), session_id="s", tools=[tool.spec.white_listed_schema()])
        assert result.status is RunStatus.FAILED
        assert result.verification == FAILED
    finally:
        store.close()


def test_circuit_breaker_carries_blocked_verification(tmp_path):
    """同一工具连续失败 2 次 → 熔断。被熔断拦下的 Run 是「被阻断」，不是「失败」，更不是空串。"""
    failing = ToolCall("id-block", "get_time", _BAD_TIME_CALL)
    llm = _ScriptedLLM([LLMResponse(None, [failing], "tool_calls")] * 2)
    store, rt, tool = _runtime(tmp_path, llm, tool=TimeTool())
    try:
        result = rt.run(_ctx(), session_id="s", tools=[tool.spec.white_listed_schema()])
        assert result.status is RunStatus.ABSTAINED
        assert result.verification == BLOCKED
    finally:
        store.close()


def test_token_budget_carries_blocked_verification(tmp_path):
    llm = _ScriptedLLM([LLMResponse("好了", [], "stop",
                                   usage={"prompt_tokens": 10, "completion_tokens": 5})])
    store, rt, tool = _runtime(tmp_path, llm, max_total_tokens=10)
    try:
        result = rt.run(_ctx(), session_id="s", tools=[tool.spec.white_listed_schema()])
        assert result.status is RunStatus.ABSTAINED_BUDGET_EXCEEDED
        assert result.verification == BLOCKED
    finally:
        store.close()


def test_step_budget_carries_blocked_verification(tmp_path):
    """步数耗尽是「预算触顶」，不是执行出错：状态沿用契约里的 failed(budget_exceeded)，
    verification 如实记为 blocked。"""
    llm = _ScriptedLLM([LLMResponse(None, [ToolCall("id-s", "fake", {})], "tool_calls")] * 2)
    store, rt, tool = _runtime(tmp_path, llm, max_steps=2)
    try:
        result = rt.run(_ctx(), session_id="s", tools=[tool.spec.white_listed_schema()])
        assert result.status is RunStatus.FAILED and result.error == "budget_exceeded"
        assert result.verification == BLOCKED
    finally:
        store.close()


def test_capability_precheck_carries_blocked_verification(tmp_path):
    llm = _ScriptedLLM([])                      # 预检就该挡回，模型一次都不该被调用
    store, rt, tool = _runtime(tmp_path, llm)
    try:
        result = rt.run(_ctx(), session_id="s", tools=[tool.spec.white_listed_schema()],
                        required_caps={"gui_automation"}, strict_guard=True)
        assert result.status is RunStatus.ABSTAINED_UNSUPPORTED
        assert result.verification == BLOCKED
    finally:
        store.close()
