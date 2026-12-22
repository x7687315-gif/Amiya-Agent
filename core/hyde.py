"""HyDE：低置信时的假设答案检索（受开关控制）。

原理：问题本身与文档正文的词汇距离远（问句 vs 陈述）。先让模型写一段"假设答案"，
再用答案去检索，能显著拉近语义距离——它只用于**检索**，绝不作为回答内容。

边界：
- 只在首轮 empty / low_confidence 时触发（正常轮零成本）；
- 假设答案不进提示词、不入库、不返回给用户；
- 生成失败或为空时原样退回，不阻断主流程。
"""
from __future__ import annotations

import logging
from typing import Optional

log = logging.getLogger(__name__)

_PROMPT = (
    "你在为检索系统生成一段「假设性答案」，用于改善向量检索。"
    "请用 60–120 字、陈述句、技术文档口吻回答下面的问题；"
    "不确定的地方也要写得像文档，不要加「可能」「大概」。只输出正文。"
)


def generate_hypothesis(llm, query: str, *, max_chars: int = 240) -> str:
    """单次调用生成假设答案；失败返回空串（调用方应退回原查询）。"""
    if not (query or "").strip():
        return ""
    try:
        resp = llm.chat_with_tools(
            _PROMPT, [{"role": "user", "content": query}],
            temperature=0.3, max_tokens=160,
        )
        text = (resp.content or "").strip().strip('"')
    except Exception as e:  # noqa: BLE001 - HyDE 失败绝不阻断检索
        log.warning("HyDE 生成失败（退回原查询）：%s", e)
        return ""
    if len(text) < 10:
        return ""
    return text[:max_chars]


def fuse_hits(primary, secondary, *, top_k: int, k: int = 60):
    """按 chunk id 做 RRF 融合；只重排不丢弃（保召回）。"""
    scores: dict = {}
    for rank, hit in enumerate(primary, 1):
        scores[hit.id] = scores.get(hit.id, 0.0) + 1.0 / (k + rank)
    for rank, hit in enumerate(secondary, 1):
        scores[hit.id] = scores.get(hit.id, 0.0) + 1.0 / (k + rank)
    by_id = {h.id: h for h in list(primary) + list(secondary)}
    ordered = sorted(by_id.values(), key=lambda h: -scores.get(h.id, 0.0))
    return ordered[:top_k]
