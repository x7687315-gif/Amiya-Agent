"""CRAG 非流式闭环：仅在任务路径、最多 1 次、默认关闭。"""
from __future__ import annotations

from core.agent import Agent
from core.context import AssembledContext
from core.persona import load_persona


class _Assembler:
    def __init__(self, status):
        self.calls = []
        self._status = status

    def assemble(self, query, **kw):
        self.calls.append(query)
        return AssembledContext(system_prompt="S", metadata={
            "retrieval": {"memory": "success", "knowledge": self._status}})


class _LLM:
    def stream_chat(self, *a, **k):
        yield "x"


def _agent(status, *, on: bool):
    a = Agent(persona=load_persona(), llm=_LLM(), restore_history=False,
              crag_requery=on)
    a._context_assembler = _Assembler(status)
    return a


def test_crag_off_assembles_once():
    a = _agent("low_confidence", on=False)
    a.begin_task("请帮我查一下闸门阈值呢")
    assert len(a._context_assembler.calls) == 1


def test_crag_on_requeries_once_on_low_confidence():
    a = _agent("low_confidence", on=True)
    ctx = a.begin_task("请帮我查一下闸门阈值呢")
    assert len(a._context_assembler.calls) == 2
    assert a._context_assembler.calls[1] == "查闸门阈值"
    assert ctx.metadata["crag_requeried"] is True
    assert ctx.metadata["crag_query"] == "查闸门阈值"


def test_crag_on_no_requery_when_success():
    a = _agent("success", on=True)
    ctx = a.begin_task("请帮我查一下闸门阈值呢")
    assert len(a._context_assembler.calls) == 1
    assert ctx.metadata["crag_requeried"] is False


def test_rewrite_is_idempotent_and_bounded():
    from core.crag import rewrite_query
    q = "请帮我查一下闸门阈值呢"
    once = rewrite_query(q)
    assert once and rewrite_query(once) == ""      # 已改写过的查询不再触发
