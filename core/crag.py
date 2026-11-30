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
