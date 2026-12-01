"""CRAG 二次重查：只允许一次，且必须携带可校验的证据编号。

限制来自失败模式：模型不断"再查一次"会让延迟与成本失控，
所以这里是**有界循环**，不是自由重试。
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass
from typing import Iterable

from .evidence import validate_used

MAX_REQUERY = 1


@dataclass(frozen=True)
class GroundingDecision:
    used_ids: tuple
    requery: str
    action: str          # accept / requery / reject
    reason: str = ""


def parse_declaration(text: str) -> GroundingDecision:
    """从模型输出里解析 {used_evidence_ids, requery_request}；缺省视为未声明。"""
    m = re.search(r"\{[^{}]*\"used_evidence_ids\"[^{}]*\}", text or "", re.S)
    data = {}
    if m:
        try:
            data = json.loads(m.group(0))
        except ValueError:
            data = {}
    used = tuple(data.get("used_evidence_ids") or ())
    requery = str(data.get("requery_request") or "").strip()
    return GroundingDecision(used, requery, "accept" if not requery else "requery")


def decide(decision: GroundingDecision, allowed: Iterable[str], *,
           requery_used: int = 0) -> GroundingDecision:
    ok, bad = validate_used(decision.used_ids, allowed)
    if not ok:
        return GroundingDecision(decision.used_ids, decision.requery, "reject",
                                 "unknown_evidence:" + ",".join(bad))
    if not decision.requery:
        return decision
    if requery_used >= MAX_REQUERY:
        return GroundingDecision(decision.used_ids, decision.requery, "accept",
                                 "requery_exhausted")
    return decision


# 触发重查的状态（empty 与 low_confidence；degraded 不重查——重查也救不了链路）
REQUERY_STATUSES = ("no_relevant_results", "empty", "low_confidence")

_FILLERS = ("帮我", "请", "麻烦", "一下", "呢", "吗", "能不能", "可以帮我", "我想问")


def should_requery(statuses: Iterable[str]) -> bool:
    return any(str(s) in REQUERY_STATUSES for s in statuses)


def rewrite_query(text: str) -> str:
    """确定性查询改写：去掉口语填充词，保留关键词。不调模型，零成本、可复现。"""
    q = (text or "").strip()
    for w in _FILLERS:
        q = q.replace(w, "")
    q = q.strip("，。！？、,.!? ")
    return q if len(q) >= 2 and q != (text or "").strip() else ""
