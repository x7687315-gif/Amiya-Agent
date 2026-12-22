"""Stage 5：静态前缀 / 分模式 reasoning_effort / Agent 预算熔断。"""
from __future__ import annotations

from datetime import datetime, timedelta
from types import SimpleNamespace

from config import load_settings
from core.context import ContextAssembler
from core.llm_client import DeepSeekLLMClient, LLMResponse
from core.memory import HashingEmbedder, MemoryManager, SQLiteMemoryStore
from core.persona import load_persona
from core.persona.persona_manager import PersonaManager
from core.prompt_builder import PromptBuilder
from core.runtime.engine import AgentRuntime
from core.runtime.events import EventBus
from core.runtime.state import RunStatus
from core.runtime.store import RunRepository


def _assembler(static: bool, store):
    m = MemoryManager(store, embedder=HashingEmbedder(64),
                      min_vector=0.0, min_keyword=0.0)
    m.remember("fact", "用户在准备考试", importance=8, confidence=4)
    m.reindex()
    p = load_persona()
    return ContextAssembler(prompt_builder=PromptBuilder(p),
                            persona_manager=PersonaManager(p), memory=m,
                            static_prefix_cache=static)


def test_static_prefix_is_byte_identical(tmp_path):
    store = SQLiteMemoryStore(str(tmp_path / "a.db"))
    a = _assembler(True, store)
    t = datetime(2026, 11, 30, 12, 0)
    c1 = a.assemble("考试准备得怎么样", now=t)
    c2 = a.assemble("考试准备得怎么样", now=t + timedelta(minutes=5))
    assert c1.system_prompt == c2.system_prompt
    assert "当前时间" not in c1.system_prompt
    assert "[turn_context]" in c1.user_prefix and "当前时间" in c1.user_prefix
    store.close()


def test_default_layout_unchanged_when_flag_off(tmp_path):
    store = SQLiteMemoryStore(str(tmp_path / "b.db"))
    c = _assembler(False, store).assemble("你好", now=datetime(2026, 1, 1, 9, 0))
    assert "[turn_context]" not in c.user_prefix
    store.close()


def test_reasoning_effort_is_sent(monkeypatch):
    captured = {}

    class _Resp:
        status_code = 200
        text = ""

        def json(self):
            return {"choices": [{"message": {"content": "好"}, "finish_reason": "stop"}],
                    "usage": {"prompt_tokens": 1, "completion_tokens": 1}, "model": "m"}

        def __enter__(self): return self
        def __exit__(self, *a): return False

    def fake_post(url, json=None, headers=None, timeout=None):
        captured.update(json or {})
        return _Resp()

    monkeypatch.setattr("core.llm_client.requests.post", fake_post)
    llm = DeepSeekLLMClient(api_key="k", base_url="https://x", model="deepseek-flash",
                            thinking={"type": "enabled"}, reasoning_effort="high")
    llm.chat_with_tools("sys", [{"role": "user", "content": "hi"}])
    assert captured.get("reasoning_effort") == "high"


def test_budget_fuse_stops_loop(tmp_path):
    store = SQLiteMemoryStore(str(tmp_path / "c.db"))

    class _LLM:
        model = "fake"
        def chat_with_tools(self, *a, **k):
            return LLMResponse(content=None, tool_calls=[], finish_reason="tool_calls",
                               usage={"prompt_tokens": 10, "completion_tokens": 5})

    rt = AgentRuntime(llm=_LLM(), executor=None, repo=RunRepository(store),
                      bus=EventBus(), max_steps=8, max_timeout_s=120.0, max_total_tokens=10)
    res = rt.run(SimpleNamespace(system_prompt="s", messages=[], emotion="calm"),
                 session_id="s", tools=[])
    assert res.status is RunStatus.ABSTAINED_BUDGET_EXCEEDED
    store.close()


def test_config_defaults(monkeypatch):
    # 测试进程不读本机 .env（Stage A）：load_settings() 需要的 Key 必须显式给
    monkeypatch.setenv("DEEPSEEK_API_KEY", "sk-test")
    s = load_settings()
    # Agent Profile 与 Runtime 预算（Stage C 起真正接线到任务路径）
    assert s.agent_reasoning_effort == "high"
    assert s.agent_max_steps == 8
    assert s.agent_max_timeout_seconds == 120
    assert s.agent_max_total_tokens == 60000


def test_token_estimate_when_usage_missing(tmp_path):
    """Q26：服务端不回 usage 时不能失效——按字符数保守估算并打标。"""
    store = SQLiteMemoryStore(str(tmp_path / "e.db"))
    long_text = "很长的回答" * 40

    class _LLM:
        model = "fake"
        def chat_with_tools(self, *a, **k):
            return LLMResponse(content=long_text, tool_calls=[], finish_reason="stop",
                               usage=None)

    repo = RunRepository(store)
    rt = AgentRuntime(llm=_LLM(), executor=None, repo=repo, bus=EventBus(),
                      max_steps=8, max_timeout_s=120.0, max_total_tokens=10)
    res = rt.run(SimpleNamespace(system_prompt="sys", emotion="calm",
                                 messages=[{"role": "user", "content": "hi"}]),
                 session_id="s", tools=[])
    assert res.status is RunStatus.ABSTAINED_BUDGET_EXCEEDED
    run_id = store._conn.execute("SELECT run_id FROM agent_run ORDER BY rowid DESC").fetchone()[0]
    kinds = [s.step_type for s in repo.list_steps(run_id)]
    assert "token_estimate" in kinds
    store.close()


# ---------------------------------------------------------------------------
# Stage C（2026-12-12）：预算触顶必须「稳定熔断 + 写明 stop_reason」
#
# stop_reason 是 agent_run_step 的可观测列，此前只记模型的 finish_reason。交接文档
# （TASK_OBSERVABILITY_TRUTHFULNESS_HANDOFF §4）把它列为遗留：「步数耗尽需要运行时在
# 终态时补写」。三项预算（步数 / token / 超时）走同一个出口，各写一个明确的
# stop_reason；超时那条不再冒充 tokens=N。
# ---------------------------------------------------------------------------

_BUDGET = dict(max_steps=8, max_timeout_s=120.0, max_total_tokens=0)


def _fuse_stop_reasons(repo, result):
    return [repo.get_step_metrics(s.step_id)["stop_reason"]
            for s in repo.list_steps(result.run_id) if s.step_type == "budget_fuse"]


def _empty_ctx():
    return SimpleNamespace(system_prompt="s", messages=[], emotion="calm")


def test_token_budget_writes_explicit_stop_reason(tmp_path):
    store = SQLiteMemoryStore(str(tmp_path / "f.db"))

    class _LLM:
        model = "fake"

        def chat_with_tools(self, *a, **k):
            return LLMResponse(content=None, tool_calls=[], finish_reason="tool_calls",
                               usage={"prompt_tokens": 10, "completion_tokens": 5})

    repo = RunRepository(store)
    rt = AgentRuntime(llm=_LLM(), executor=None, repo=repo, bus=EventBus(),
                      **{**_BUDGET, "max_total_tokens": 10})
    res = rt.run(_empty_ctx(), session_id="s", tools=[])
    assert res.status is RunStatus.ABSTAINED_BUDGET_EXCEEDED
    assert _fuse_stop_reasons(repo, res) == ["budget_tokens"]
    assert "tokens" in res.error            # 错误文本说清是哪一项预算
    store.close()


def test_step_budget_writes_explicit_stop_reason(tmp_path):
    """步数耗尽过去只发一个事件、不落任何步骤：观测数据里看不出这个 Run 是为什么停的。"""
    from core.llm_client import ToolCall
    from core.tools import ToolExecutor, ToolRegistry
    from core.tools.builtin import TimeTool

    store = SQLiteMemoryStore(str(tmp_path / "g.db"))
    tool = TimeTool()
    reg = ToolRegistry()
    reg.register(tool)

    class _LLM:
        model = "fake"

        def __init__(self):
            self.n = 0

        def chat_with_tools(self, *a, **k):
            self.n += 1
            return LLMResponse(None, [ToolCall(f"c{self.n}", "get_time", {})], "tool_calls")

    repo = RunRepository(store)
    rt = AgentRuntime(llm=_LLM(), executor=ToolExecutor(reg), repo=repo, bus=EventBus(),
                      **{**_BUDGET, "max_steps": 2})
    res = rt.run(_empty_ctx(), session_id="s", tools=[tool.spec.white_listed_schema()])
    assert res.status is RunStatus.FAILED and res.error == "budget_exceeded"
    assert _fuse_stop_reasons(repo, res) == ["budget_steps"]
    store.close()


def test_timeout_budget_writes_stop_reason_and_says_so(tmp_path):
    """超时熔断过去落库的摘要是 tokens=0——完全看不出是超时。"""
    store = SQLiteMemoryStore(str(tmp_path / "h.db"))

    class _LLM:
        model = "fake"

        def chat_with_tools(self, *a, **k):
            return LLMResponse("好", [], "stop",
                               usage={"prompt_tokens": 1, "completion_tokens": 1})

    repo = RunRepository(store)
    rt = AgentRuntime(llm=_LLM(), executor=None, repo=repo, bus=EventBus(),
                      **{**_BUDGET, "max_timeout_s": 0.0})   # 预算为 0：第一轮之前就触顶
    res = rt.run(_empty_ctx(), session_id="s", tools=[])
    assert res.status is RunStatus.ABSTAINED_BUDGET_EXCEEDED
    assert _fuse_stop_reasons(repo, res) == ["budget_timeout"]
    assert "耗时" in res.error
    store.close()
