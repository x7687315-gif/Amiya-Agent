"""Phase 3C 测试：RequestRouter 分流 + 配置默认关 + Runtime 栈装配。"""
import pytest

from config import load_settings
from core.application import Handoff, RequestRouter, RuntimeStack, build_runtime_stack
from core.memory.store import SQLiteMemoryStore
from core.runtime import AgentRuntime, EventBus, RunRepository
from core.tools import PermissionLevel


def test_router_fast_chat():
    r = RequestRouter()
    d = r.decide()
    assert d.path == "fast" and d.reason == "chat"


def test_router_explicit_task_wins():
    r = RequestRouter()
    d = r.decide(explicit_task=True, tool_calls=[object()], runtime_enabled=False)
    assert d.path == "runtime" and d.reason == "explicit_task"


def test_router_internal_task():
    r = RequestRouter()
    d = r.decide(task_source="scheduler", runtime_enabled=False)
    assert d.path == "runtime" and d.reason == "internal_task" and d.tool_hint == "scheduler"


def test_router_tool_calls_respects_flag():
    r = RequestRouter()
    off = r.decide(tool_calls=[object()], runtime_enabled=False)
    on = r.decide(tool_calls=[object()], runtime_enabled=True)
    assert off.path == "fast" and off.reason == "model_tool_calls"  # 灰度关：不接管
    assert on.path == "runtime" and on.reason == "model_tool_calls"


def test_handoff_fields():
    h = Handoff("s1", "SYS", [{"role": "user", "content": "x"}], 42)
    assert h.trigger == "chat_tool" and h.last_msg_id == 42
    assert h.messages_snapshot[0]["role"] == "user"


def test_settings_runtime_enabled_default_off(monkeypatch):
    monkeypatch.delenv("RUNTIME_ENABLED", raising=False)
    monkeypatch.setenv("DEEPSEEK_API_KEY", "test-key")  # 避免 load_settings 缺 Key
    s = load_settings()
    assert s.runtime_enabled is False


def test_settings_runtime_enabled_on(monkeypatch):
    monkeypatch.setenv("DEEPSEEK_API_KEY", "test-key")
    monkeypatch.setenv("RUNTIME_ENABLED", "1")
    s = load_settings()
    assert s.runtime_enabled is True
    monkeypatch.delenv("RUNTIME_ENABLED")


def test_build_runtime_stack(tmp_path):
    store = SQLiteMemoryStore(str(tmp_path / "stack.db"))
    stack = build_runtime_stack(llm=object(), store=store,
                                max_steps=8, max_timeout_s=120, max_total_tokens=60000)
    assert isinstance(stack, RuntimeStack)
    assert isinstance(stack.runtime, AgentRuntime)
    assert set(stack.registry.names()) == {
        "calculate", "delete_task", "get_time", "manage_task",
    }
    # 白名单导出只含 name/description/parameters
    for s in stack.registry.schemas():
        assert set(s["function"]) == {"name", "description", "parameters"}
    assert stack.repo.get_run("nonexistent") is None
    store.close()


# ---------------------------------------------------------------------------
# Stage C（2026-12-12）：Runtime 预算必须由组合根显式注入（开工前文档 H7）
#
# AGENT_MAX_STEPS / AGENT_MAX_TIMEOUT_SECONDS / AGENT_MAX_TOTAL_TOKENS 读进了 Settings，却从来
# 没有人传给 Runtime：运行时一直用引擎里写死的 5 步、token 不限。配置写了 8 / 120 / 60000，
# 实际生效的是另一组数字——忘了接线也不会报错，这才是 H7 的成因。
# ---------------------------------------------------------------------------


def test_build_runtime_stack_passes_budgets_to_the_runtime(tmp_path):
    store = SQLiteMemoryStore(str(tmp_path / "stack.db"))
    stack = build_runtime_stack(llm=object(), store=store,
                                max_steps=8, max_timeout_s=120, max_total_tokens=60000)
    assert (stack.runtime._max_steps, stack.runtime._max_timeout_s,
            stack.runtime._max_total_tokens) == (8, 120, 60000)
    store.close()


def test_runtime_stack_has_no_hidden_budget_defaults(tmp_path):
    """预算必须显式给：没有隐含默认值，漏接线会在装配时立刻 TypeError，而不是悄悄用错数字。"""
    store = SQLiteMemoryStore(str(tmp_path / "stack.db"))
    with pytest.raises(TypeError):
        build_runtime_stack(llm=object(), store=store)
    with pytest.raises(TypeError):
        AgentRuntime(llm=object(), executor=object(), repo=RunRepository(store), bus=EventBus())
    store.close()


# ---------------------------------------------------------------- Stage D 第二批：N9

def test_infer_capabilities_does_not_treat_generic_latest_as_web_research():
    from core.application.router import infer_capabilities
    assert "web_research" not in infer_capabilities("解释一下最新的记忆方案")
    assert "web_research" not in infer_capabilities("看看我们最新的进度")


def test_infer_capabilities_keeps_explicit_web_research_keywords():
    from core.application.router import infer_capabilities
    assert "web_research" in infer_capabilities("联网查一下明天天气")
    assert "web_research" in infer_capabilities("搜索 DeepSeek 文档")
