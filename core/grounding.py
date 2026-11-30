"""L5：引用结构校验（不判真伪，只判"引用是否真实存在"）。

为什么不做事实验证：判真伪需要外部知识；判"有没有依据"只需要看候选集合。
后者是确定性的，前者不是——先把确定性的那层做掉。
"""
from __future__ import annotations

import re
from enum import Enum
from typing import Iterable, List, Sequence, Tuple

CITE_RE = re.compile(r"\[([A-Za-z0-9_\-:.]{2,80})\]")

REFUSAL_MARKERS = ("资料里没有", "没有找到", "无法回答", "材料不足", "没有相关",
                   "做不到", "没有这个能力", "没有权限", "不支持")
# 三态：完全拒答 / 部分回答（明示不确定）/ 正常回答
PARTIAL_MARKERS = ("不确定", "部分", "仅能", "据现有资料", "可能不完整", "未覆盖")


def extract_citations(answer: str) -> List[str]:
    return CITE_RE.findall(answer or "")


def is_refusal(answer: str) -> bool:
    return any(m in (answer or "") for m in REFUSAL_MARKERS)


def verify_grounding(answer: str, allowed_ids: Iterable[str]) -> Tuple[bool, List[str]]:
    """返回 (是否有非法引用, 非法 id 列表)。无引用不算非法——由调用方决定策略。"""
    allowed = {str(x) for x in allowed_ids}
    bad = [c for c in extract_citations(answer) if c not in allowed]
    return (not bad), bad


class GroundingState(str, Enum):
    ANSWERED = "answered"
    PARTIAL = "partial"
    REFUSED = "refused"
    UNSUPPORTED = "unsupported"   # 有引用但引用了不存在的 id


def classify(answer: str, allowed_ids: Iterable[str]) -> tuple["GroundingState", List[str]]:
    """把回答归入三态（外加 unsupported）。非法引用优先于其他判断。"""
    ok, bad = verify_grounding(answer, allowed_ids)
    if not ok:
        return GroundingState.UNSUPPORTED, bad
    if is_refusal(answer):
        return GroundingState.REFUSED, []
    if any(m in (answer or "") for m in PARTIAL_MARKERS):
        return GroundingState.PARTIAL, []
    return GroundingState.ANSWERED, []


def citation_coverage(answer: str) -> float:
    """粗粒度覆盖：有引用的事实段占比（按句号切）。仅用于观测，不作硬判据。"""
    sentences = [s for s in re.split(r"[。！？\n]", answer or "") if len(s.strip()) > 8]
    if not sentences:
        return 0.0
    cited = sum(1 for s in sentences if CITE_RE.search(s))
    return round(cited / len(sentences), 3)


# 终局实证校验用：模型"宣称已完成"的常见措辞（确定性匹配，不依赖 LLM 判断）
CLAIM_DONE = ("已完成", "已经帮您", "已经帮你", "已经创建", "已创建", "已发送",
              "已删除", "已修改", "已安装", "已打开", "已保存", "已经完成")
