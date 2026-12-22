"""Stage 1 切片 3/4：能力门控、六态验收、熔断。"""
from __future__ import annotations

from types import SimpleNamespace

import pytest

from core.capabilities import TaskContract, build_registry, gate
from core.llm_client import LLMResponse
from core.runtime.state import RunStatus
from core.verification import (
    BLOCKED, CANCELLED, COMPLETED_UNVERIFIED, COMPLETED_VERIFIED, FAILED, PARTIAL,
    EvidenceLedger, verify,
)


def test_registry_reflects_registered_tools():
    # 用 facade 实际注册的工具名（Stage B / H1 之前这里写的是设计期的幽灵名 create_task）
    reg = build_registry(["get_time", "manage_task"])
    assert reg["time.read"].available and reg["task.create"].available
    assert not reg["task.cancel"].available      # delete_task 未注册


def test_gate_blocks_missing_capability():
    reg = build_registry(["get_time"])
    ok, missing = gate(TaskContract("读 D 盘文件", ("files.read",)), reg)
    assert not ok and missing == ["files.read"]


def test_gate_passes_when_all_present():
    reg = build_registry(["get_time"])
    ok, missing = gate(TaskContract("现在几点", ("time.read",)), reg)
    assert ok and missing == []


def test_verify_six_states():
    led = EvidenceLedger()
    led.add("get_time", True)
    assert verify(ledger=led, acceptance_met=True) == COMPLETED_VERIFIED
    assert verify(ledger=led, acceptance_met=None) == COMPLETED_UNVERIFIED
    led.add("create_task", False)
    assert verify(ledger=led) == PARTIAL
    bad = EvidenceLedger(); bad.add("x", False)
    assert verify(ledger=bad) == FAILED
    assert verify(ledger=EvidenceLedger(), blocked_reason="缺 files.read") == BLOCKED
    assert verify(ledger=EvidenceLedger(), cancelled=True) == CANCELLED


def test_abstained_status_exists():
    assert RunStatus.ABSTAINED.value == "abstained"


# ---------------------------------------------------------------------------
# Stage B / H1（2026-12-12）：能力表必须与 facade 实际注册的工具对齐
#
# 背景：TOOL_CAPABILITY / TOOL_DOMAIN 登记的是设计期的工具名（create_task /
# list_tasks / update_task / cancel_task），而 facade 实际注册的是 get_time /
# calculate / manage_task / delete_task。严格护栏一开，合法任务全部被预检拦成
# ABSTAINED_UNSUPPORTED——开关默认关，所以一直没暴露。
# ---------------------------------------------------------------------------

# 预算三项显式给出（Stage C 起引擎与装配层都不再有隐含默认值）；数字取与旧默认值相同。
_BUDGET = dict(max_steps=5, max_timeout_s=120.0, max_total_tokens=0)


class _FinalAnswerLLM:
    """不调工具、直接给最终回答；记录被调用次数。"""

    model = "fake"

    def __init__(self):
        self.calls = 0

    def chat_with_tools(self, system, messages, tools=None, **kwargs):
        self.calls += 1
        return LLMResponse("好的，我记下了。", [], "stop")


def _real_stack(tmp_path):
    """facade 的真实装配（真实注册表），只把 LLM 换成计数替身。"""
    from dataclasses import replace

    from core.application.facade import build_runtime_stack
    from core.memory.store import SQLiteMemoryStore
    from core.runtime import AgentRuntime

    store = SQLiteMemoryStore(str(tmp_path / "cap.db"))
    stack = build_runtime_stack(llm=None, store=store, **_BUDGET)
    llm = _FinalAnswerLLM()
    runtime = AgentRuntime(llm=llm, executor=stack.executor, repo=stack.repo, bus=stack.bus,
                           **_BUDGET)
    return store, replace(stack, runtime=runtime), llm


def _registered_names(stack):
    return [s["function"]["name"] for s in stack.registry.schemas()]


def _strict_runner(stack):
    from core.application.runner import TaskRunner

    agent = SimpleNamespace(
        session_id="s",
        begin_task=lambda t: SimpleNamespace(
            system_prompt="SYS", messages=[{"role": "user", "content": t}],
            emotion="calm", metadata={}),
        finish_task=lambda text, emotion=None: None,
    )
    return TaskRunner(agent=agent, stack=stack, strict_guard=True)


def test_strict_guard_lets_legit_task_through_with_real_tools(tmp_path):
    """H1 主回归：真实工具集 + 严格护栏，合法任务不得被预检拦成 ABSTAINED_UNSUPPORTED。"""
    store, stack, llm = _real_stack(tmp_path)
    try:
        res = _strict_runner(stack).run("提醒我明天下午三点开会")
        assert res.status is not RunStatus.ABSTAINED_UNSUPPORTED, res.error
        assert res.status is RunStatus.COMPLETED
        assert llm.calls == 1          # 确实走到了模型，而不是在预检被挡回
    finally:
        store.close()


def test_gate_accepts_registered_task_tool_for_explicit_contract(tmp_path):
    """显式契约要求 task.create：实际注册了 manage_task，就必须放行。"""
    store, stack, _ = _real_stack(tmp_path)
    try:
        ok, missing = gate(TaskContract("建个任务", ("task.create",)),
                           build_registry(_registered_names(stack)))
        assert ok, f"实际注册了 manage_task 却被拦，缺失：{missing}"
    finally:
        store.close()


def test_registered_task_tools_cover_task_crud_domain(tmp_path):
    """运行时第二道预检按能力域判定：manage_task 必须落在 task_crud 域里。"""
    from core.capabilities import missing_domains

    store, stack, _ = _real_stack(tmp_path)
    try:
        assert missing_domains({"task_crud", "readonly_time_calc"},
                               _registered_names(stack)) == []
    finally:
        store.close()


def test_capability_tables_list_exactly_the_registered_builtin_tools(tmp_path):
    """一致性守卫：以后改了工具名、漏同步能力表，这里立刻红（两个方向都查）。"""
    from core.capabilities import TOOL_CAPABILITY, TOOL_DOMAIN

    store, stack, _ = _real_stack(tmp_path)
    try:
        registered = set(_registered_names(stack))
        assert set(TOOL_CAPABILITY) == registered, (
            f"TOOL_CAPABILITY 与实际注册的内置工具不一致：{sorted(set(TOOL_CAPABILITY) ^ registered)}")
        assert set(TOOL_DOMAIN) == registered, (
            f"TOOL_DOMAIN 与实际注册的内置工具不一致：{sorted(set(TOOL_DOMAIN) ^ registered)}")
    finally:
        store.close()


def test_capability_vocabulary_is_pinned_for_paired_eval_prompt():
    """docs/2x/lab/eval_runner.py 用这份词表拼配对评测的 system 提示词：改词表 = 改评测口径。"""
    from core.capabilities import KNOWN_CAPABILITIES

    assert "、".join(sorted(KNOWN_CAPABILITIES)) == (
        "calc.basic、task.cancel、task.create、task.list、task.update、time.read")


# ---------------------------------------------------------------------------
# Stage C / N8（2026-12-12）：引擎预检必须与 L1 门用同一把尺子
#
# 背景：TaskRunner 的 L1 门是 gate(contract, build_registry(names))——对照**注册表**判定，
# 能力名（task.create）和能力域名（task_crud）都认。引擎里的第二道预检却把 required 直接
# 交给 missing_domains——只认域名。于是显式能力名契约过得了第一道、过不了第二道。
# ---------------------------------------------------------------------------


def test_engine_precheck_accepts_capability_names_as_well_as_domains(tmp_path):
    """required 是能力名、域名、或两者混用，引擎预检都应对照注册表放行。"""
    from core.runtime import AgentRuntime

    store, stack, _ = _real_stack(tmp_path)
    try:
        for required in ({"task.create"}, {"task_crud"}, {"task.create", "task_crud"}):
            llm = _FinalAnswerLLM()
            rt = AgentRuntime(llm=llm, executor=stack.executor, repo=stack.repo, bus=stack.bus,
                              **_BUDGET)
            res = rt.run(
                SimpleNamespace(system_prompt="SYS", emotion="calm",
                                messages=[{"role": "user", "content": "建个任务"}]),
                session_id="s", tools=stack.registry.schemas(),
                required_caps=required, strict_guard=True)
            assert res.status is RunStatus.COMPLETED, (required, res.error)
            assert llm.calls == 1
    finally:
        store.close()


@pytest.mark.parametrize("required", [("task.create",), ("task_crud",), ("task.create", "task_crud")])
def test_explicit_contract_passes_both_gates(tmp_path, required):
    """端到端：显式契约经 TaskRunner 的 L1 门放行后，不能又被引擎预检拦下来。"""
    store, stack, llm = _real_stack(tmp_path)
    try:
        res = _strict_runner(stack).run("建个任务", contract=TaskContract("建个任务", required))
        assert res.status is RunStatus.COMPLETED, res.error
        assert llm.calls == 1
    finally:
        store.close()


def test_explicit_contract_with_missing_capability_is_still_blocked(tmp_path):
    """两道门用同一把尺子 ≠ 放水：真缺的能力照样拦，且模型一次都不被调用。"""
    store, stack, llm = _real_stack(tmp_path)
    try:
        res = _strict_runner(stack).run(
            "建个任务", contract=TaskContract("建个任务", ("task.create", "files.read")))
        assert res.status is RunStatus.ABSTAINED_UNSUPPORTED
        assert "files.read" in res.error and llm.calls == 0
    finally:
        store.close()
