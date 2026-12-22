"""A 方案：低置信 HyDE 融合（默认关，仅任务路径）。"""
from __future__ import annotations

from types import SimpleNamespace

from core.agent import Agent
from core.context import AssembledContext
from core.hyde import fuse_hits, generate_hypothesis
from core.persona import load_persona


def _hit(i, text="x"):
    return SimpleNamespace(id=i, text=text, source="s", heading="h")


def test_fuse_keeps_both_sides_and_boosts_overlap():
    primary = [_hit("a::1"), _hit("b::1")]
    secondary = [_hit("c::1"), _hit("a::1")]
    out = fuse_hits(primary, secondary, top_k=5)
    ids = [h.id for h in out]
    assert "c::1" in ids and "b::1" in ids      # 不丢弃
    assert ids[0] == "a::1"                     # 两边都命中，排第一


def test_generate_hypothesis_rejects_short():
    class _L:
        def chat_with_tools(self, *a, **k):
            return SimpleNamespace(content="好")
    assert generate_hypothesis(_L(), "为什么 X") == ""


def test_generate_hypothesis_ok():
    class _L:
        def chat_with_tools(self, *a, **k):
            return SimpleNamespace(content="排序权重包含 recency 与 confidence 两条通道。")
    assert "recency" in generate_hypothesis(_L(), "为什么 X")


class _Assembler:
    def __init__(self):
        self.kwargs = []

    def assemble(self, query, **kw):
        self.kwargs.append(kw)
        return AssembledContext(system_prompt="S", metadata={
            "retrieval": {"memory": "success", "knowledge": "low_confidence"}})


class _LLM:
    def chat_with_tools(self, *a, **k):
        return SimpleNamespace(content="假设答案：检索权重里 recency 占 0.15。")

    def stream_chat(self, *a, **k):
        yield "x"


def test_agent_hyde_path_sets_metadata():
    a = Agent(persona=load_persona(), llm=_LLM(), restore_history=False,
              crag_requery=True, hyde_requery=True)
    a._context_assembler = _Assembler()
    ctx = a.begin_task("为什么人格不参与排序")
    assert a._context_assembler.kwargs[-1].get("alt_query")
    assert ctx.metadata["hyde_used"] is True
