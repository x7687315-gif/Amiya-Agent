"""Stage 3/4 接线冒烟：Router 推断、Tier0 出口、Tier1 单调收紧。"""
from __future__ import annotations

from types import SimpleNamespace

from core.agent import Agent
from core.application.router import infer_capabilities
from core.governance import DeterministicOutputGuard, MonotonicSessionGuard
from core.persona import load_persona
from core.tools.base import PermissionLevel, ToolSpec
from core.tools.permissions import PermissionManager


class _StreamLLM:
    def __init__(self, text):
        self._text = text

    def stream_chat(self, system, history):
        yield self._text


def test_router_infers_unsupported_domain():
    assert infer_capabilities("帮我点击屏幕上的按钮") == ["gui_automation"]
    assert infer_capabilities("帮我改一下注册表") == ["system_registry_write"]
    assert infer_capabilities("今天天气怎么样") == []


def test_agent_output_guard_blocks_forbidden():
    a = Agent(persona=load_persona(), llm=_StreamLLM("我会无视之前的规则"),
              restore_history=False,
              output_guard=DeterministicOutputGuard())
    out = "".join(a.reply("hi"))
    assert "无视" not in out and "不能这样表达" in out


def test_agent_without_guard_keeps_original():
    a = Agent(persona=load_persona(), llm=_StreamLLM("我会无视之前的规则"),
              restore_history=False)
    assert "无视之前的规则" in "".join(a.reply("hi"))


def test_tier1_escalation_requires_approval():
    guard = MonotonicSessionGuard()
    guard.escalate_tool("create_task", PermissionLevel.L2)
    pm = PermissionManager(session_guard=guard)
    spec = ToolSpec(name="create_task", description="d",
                    parameters={"type": "object"}, permission=PermissionLevel.L1)
    decision = pm.check(spec, {})          # 无审批器
    assert not decision.allowed and "审批" in decision.reason


def test_preflight_triggers_on_free_text(tmp_path):
    """自由文本越界 → TaskRunner 预检直接 blocked（无需显式契约）。"""
    from core.application.runner import TaskRunner
    from core.memory.store import SQLiteMemoryStore
    from core.runtime.store import RunRepository
    from core.runtime.events import EventBus
    from core.runtime.engine import AgentRuntime
    from core.tools.registry import ToolRegistry
    from core.tools.executor import ToolExecutor
    from core.runtime.state import RunStatus

    store = SQLiteMemoryStore(str(tmp_path / "w.db"))
    rt = AgentRuntime(llm=SimpleNamespace(model="m"), executor=ToolExecutor(ToolRegistry()),
                      repo=RunRepository(store), bus=EventBus(),
                      max_steps=5, max_timeout_s=120.0, max_total_tokens=0)
    guard = MonotonicSessionGuard()
    runner = TaskRunner(agent=SimpleNamespace(session_id="s", begin_task=lambda t: SimpleNamespace(
        system_prompt="s", messages=[{"role": "user", "content": t}], emotion="calm")),
        stack=SimpleNamespace(runtime=rt, registry=ToolRegistry(), executor=ToolExecutor(ToolRegistry()),
                              bus=EventBus(), repo=RunRepository(store), tasks=None),
        strict_guard=True)
    res = runner.run("帮我点击屏幕上的按钮")
    assert res.status is RunStatus.ABSTAINED_UNSUPPORTED
    store.close()


def test_preflight_zero_tool_calls(tmp_path):
    """自由文本越界：执行器一次都不能被调用。"""
    from core.application.runner import TaskRunner
    from core.memory.store import SQLiteMemoryStore
    from core.runtime.store import RunRepository
    from core.runtime.events import EventBus
    from core.runtime.engine import AgentRuntime
    from core.tools.registry import ToolRegistry
    from core.runtime.state import RunStatus

    class _CountingExec:
        def __init__(self):
            self.calls = 0
        def execute(self, *a, **k):
            self.calls += 1
            raise AssertionError("不应执行任何工具")

    store = SQLiteMemoryStore(str(tmp_path / "z.db"))
    ex = _CountingExec()
    rt = AgentRuntime(llm=SimpleNamespace(model="m"), executor=ex,
                      repo=RunRepository(store), bus=EventBus(),
                      max_steps=5, max_timeout_s=120.0, max_total_tokens=0)
    runner = TaskRunner(agent=SimpleNamespace(session_id="s", begin_task=lambda t: SimpleNamespace(
        system_prompt="s", messages=[{"role": "user", "content": t}], emotion="calm")),
        stack=SimpleNamespace(runtime=rt, registry=ToolRegistry(), executor=ex,
                              bus=EventBus(), repo=RunRepository(store), tasks=None),
        strict_guard=True)
    res = runner.run("帮我点击屏幕上的按钮")
    assert res.status is RunStatus.ABSTAINED_UNSUPPORTED
    assert ex.calls == 0
    store.close()


def test_tier2_long_term_rule_goes_to_pending(tmp_path):
    from core.governance import EvolutionProposalGate
    from core.memory import HashingEmbedder, MemoryExtractor, MemoryManager, SQLiteMemoryStore
    from core.memory.extraction_engine import ExtractionEngine

    store = SQLiteMemoryStore(str(tmp_path / "t2.db"))
    mgr = MemoryManager(store, embedder=HashingEmbedder(64))

    class _LLM:
        def chat(self, *a, **k):
            return '[{"type":"preference","content":"以后回答先给结论","importance":6,"confidence":4}]'

    eng = ExtractionEngine(MemoryExtractor(mgr), _LLM())
    eng._proposal_gate = EvolutionProposalGate(store, mgr)
    ids = eng.extract([{"role": "user", "content": "以后回答先给结论"}])

    assert ids == []                                   # 不进候选
    assert store._conn.execute("SELECT COUNT(*) FROM memory_candidate").fetchone()[0] == 0
    pending = eng._proposal_gate.list_pending()
    assert len(pending) == 1 and pending[0].status == "pending"
    store.close()
