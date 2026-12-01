"""可选精排：cross-encoder 后置过滤（默认关闭）。

为什么不全靠它：reranker 判的是"query-doc 相关性"，不是"事实真伪"，
所以它只能减少噪声，不能替代生成侧的证据校验（见 RERANKER_AND_ABSTENTION.md）。

失败语义：模型加载/推理失败时**原样返回候选**，并在 outcome 里标 DEGRADED，
绝不因为精排挂了就把知识检索清零。
"""
from __future__ import annotations

import logging
from typing import List, Sequence

log = logging.getLogger(__name__)


class CrossEncoderReranker:
    def __init__(self, model_name: str = "BAAI/bge-reranker-base", max_length: int = 512):
        self._model_name = model_name
        self._max_length = max_length
        self._model = None
        self.last_top_score = None

    def _ensure(self):
        if self._model is None:
            from sentence_transformers import CrossEncoder
            self._model = CrossEncoder(self._model_name, max_length=self._max_length)
        return self._model

    def rerank(self, query: str, hits: Sequence, *, top_k: int,
               min_score: float | None = 0.3) -> tuple[List, bool]:
        """min_score=None → 只重排不过滤（对照组用）。"""
        """返回 (过滤并重排后的 hits, 是否降级)。"""
        if not hits:
            self.last_top_score = None
            return [], False
        try:
            model = self._ensure()
            scores = model.predict([(query, h.text[:1000]) for h in hits])
        except Exception as e:  # noqa: BLE001
            log.warning("精排不可用（本轮退回召回顺序）：%s", e)
            return list(hits)[:top_k], True
        ranked = sorted(zip(hits, scores), key=lambda x: -float(x[1]))
        self.last_top_score = float(ranked[0][1]) if ranked else None
        kept = ([h for h, s in ranked if float(s) >= min_score]
                if min_score is not None else [h for h, _ in ranked])
        return kept[:top_k], False
