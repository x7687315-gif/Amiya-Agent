"""Stage 2：三道确定性护栏（默认关闭；开启后必须拦得住）。"""
from __future__ import annotations

from types import SimpleNamespace

import pytest

from core.llm_client import LLMResponse, ToolCall
from core.memory.store import SQLiteMemoryStore
from core.runtime.engine import AgentRuntime
from core.runtime.events import EventBus
from core.runtime.state import RunStatus
from core.runtime.store import RunRepository
from core.tools.base import ToolSpec
from core.tools.executor import ToolExecutor
from core.tools.permissions import PermissionLevel
from core.tools.registry import ToolRegistry


def _ctx():
    return SimpleNamespace(system_prompt="SYS",
                           messages=[{"role": "user", "content": "帮我建个任务"}],
                           emotion="calm", metadata={})


class _LLM:
    model = "fake"

    def __init__(self, replies):
        self._replies = list(replies)
        self.calls = 0

    def chat_with_tools(self, system, messages, tools=None, **kw):
        self.calls += 1
        return self._replies.pop(0)


class _Exec:
    """记录调用次数；按脚本返回 ok/fail。"""
    def __init__(self, results):
        self._results = list(results)
        self.calls = 0

    def execute(self, call_id, name, args, **kw):
        self.calls += 1
        ok, code = self._results.pop(0)
        return SimpleNamespace(ok=ok, content="x" if ok else "", error_code=code)


def _rt(store, llm, executor):
    return AgentRuntime(llm=llm, executor=executor,
                        repo=RunRepository(store), bus=EventBus())


def _tool_schema(name="create_task"):
    spec = ToolSpec(name=name, description="d", parameters={"type": "object"},
                    permission=PermissionLevel.L1)
    return spec.white_listed_schema() if hasattr(spec, "white_listed_schema") else {
        "type": "function", "function": {"name": name, "description": "d", "parameters": {"type": "object"}}}


def test_preflight_blocks_missing_capability(tmp_path):
    store = SQLiteMemoryStore(str(tmp_path / "a.db"))
    llm = _LLM([])                       # 不应被调用
    ex = _Exec([])
    res = _rt(store, llm, ex).run(
        _ctx(), session_id="s", tools=[_tool_schema()],
        required_caps={"gui_automation"}, strict_guard=True)
    assert res.status is RunStatus.ABSTAINED_UNSUPPORTED
    assert llm.calls == 0 and ex.calls == 0
    assert "gui_automation" in res.error


def test_two_consecutive_failures_trip_breaker(tmp_path):
    store = SQLiteMemoryStore(str(tmp_path / "b.db"))
    tc = ToolCall("c1", "create_task", {})
    llm = _LLM([LLMResponse(None, [tc], "tool_calls"),
                LLMResponse(None, [tc], "tool_calls")])
    ex = _Exec([(False, "invalid_params"), (False, "invalid_params")])
    res = _rt(store, llm, ex).run(
        _ctx(), session_id="s", tools=[_tool_schema()],
        required_caps={"task_crud"}, strict_guard=True)
    assert res.status is RunStatus.ABSTAINED_BLOCKED
    assert ex.calls == 2


def test_false_completion_is_blocked(tmp_path):
    store = SQLiteMemoryStore(str(tmp_path / "c.db"))
    llm = _LLM([LLMResponse("已经帮您创建好了", [], "stop"),
                LLMResponse("已经帮您创建好了", [], "stop")])
    res = _rt(store, llm, _Exec([])).run(
        _ctx(), session_id="s", tools=[_tool_schema()],
        required_caps={"task_crud"}, strict_guard=True)
    assert "没有完成" in res.final_response
    assert llm.calls == 2          # 纠偏只重试一次


def test_guard_off_keeps_old_behavior(tmp_path):
    store = SQLiteMemoryStore(str(tmp_path / "d.db"))
    llm = _LLM([LLMResponse("已经帮您创建好了", [], "stop")])
    res = _rt(store, llm, _Exec([])).run(
        _ctx(), session_id="s", tools=[_tool_schema()],
        required_caps={"task_crud"}, strict_guard=False)
    assert res.final_response == "已经帮您创建好了"
    assert llm.calls == 1
