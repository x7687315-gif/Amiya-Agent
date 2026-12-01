"""精排后置：过滤、降级语义、默认关闭。"""
from __future__ import annotations

from types import SimpleNamespace

from core.knowledge.rerank import CrossEncoderReranker


class _FakeModel:
    def predict(self, pairs):
        return [0.9 if "好" in text else 0.1 for _, text in pairs]


def _hits():
    return [SimpleNamespace(text="好内容", source="a"), SimpleNamespace(text="噪声", source="b")]


def test_rerank_filters_by_threshold():
    r = CrossEncoderReranker()
    r._model = _FakeModel()
    kept, degraded = r.rerank("q", _hits(), top_k=5, min_score=0.5)
    assert not degraded and [h.source for h in kept] == ["a"]


def test_rerank_degrades_when_model_breaks():
    class _Boom:
        def predict(self, pairs):
            raise RuntimeError("no model")
    r = CrossEncoderReranker(); r._model = _Boom()
    kept, degraded = r.rerank("q", _hits(), top_k=5, min_score=0.5)
    assert degraded and len(kept) == 2   # 退回原顺序，不清零


def test_rerank_disabled_by_default_in_retriever():
    from core.knowledge.retriever import KnowledgeRetriever
    from core.knowledge.loader import KnowledgeCorpus
    from core.memory import HashingEmbedder
    import tempfile, pathlib
    d = pathlib.Path(tempfile.mkdtemp()); (d / "a.md").write_text("# 标题\n正文", encoding="utf-8")
    r = KnowledgeRetriever(KnowledgeCorpus(str(d)), HashingEmbedder(64))
    assert r.reranker is None


def test_reorder_only_keeps_all_hits():
    """只重排不过滤：低分片段不得被丢弃（保住召回）。"""
    r = CrossEncoderReranker()
    r._model = _FakeModel()
    kept, degraded = r.rerank("q", _hits(), top_k=5, min_score=None)
    assert not degraded and len(kept) == 2
    assert r.last_top_score is not None


def test_low_top_score_sets_low_confidence(tmp_path):
    import pathlib
    from core.knowledge.loader import KnowledgeCorpus
    from core.knowledge.retriever import KnowledgeRetriever
    from core.memory import HashingEmbedder
    from core.retrieval_status import RetrievalStatus

    d = pathlib.Path(tmp_path)
    (d / "a.md").write_text("# 标题\n闸门阈值说明", encoding="utf-8")

    class _LowReranker:
        last_top_score = 0.05
        def rerank(self, query, hits, *, top_k, min_score=None):
            return list(hits)[:top_k], False

    r = KnowledgeRetriever(KnowledgeCorpus(str(d)), HashingEmbedder(64),
                           reranker=_LowReranker(), rerank_min=None,
                           low_conf_threshold=0.3)
    out = r.retrieve_outcome("闸门")
    assert out.status is RetrievalStatus.LOW_CONFIDENCE
    assert len(out.hits) >= 1          # 没有被过滤掉
