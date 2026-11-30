"""定性证据卡：把命中渲染成"可引用、无数值分"的结构。

铁律（三柱隔离 + 防注入）：送去提示词的文本**不得出现任何相似度小数**。
分数只留在 RetrievalOutcome / trace 里，供排序与日志使用。
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Iterable, List, Sequence

EVID_RE = re.compile(r"EVID-(\d+)")


@dataclass(frozen=True)
class EvidenceCard:
    id: str                 # EVID-1
    pillar: str             # KB / MEM
    origin: str             # 文档名或日期
    state: str              # 已确认 / 历史推断
    content: str

    def render(self) -> str:
        return (f"- [{self.id} | 来源:{self.pillar} | 文档/时间:{self.origin}"
                f" | 状态:{self.state}] {self.content}")


def build_cards(memory_hits: Sequence = (), knowledge_hits: Sequence = (),
                *, max_cards: int = 6) -> List[EvidenceCard]:
    """按 KB 优先于 MEM 的顺序编号；编号一旦生成即固定。"""
    cards: List[EvidenceCard] = []
    idx = 1
    for h in knowledge_hits:
        cards.append(EvidenceCard(f"EVID-{idx}", "KB",
                                  getattr(h, "source", "unknown"), "已确认",
                                  getattr(h, "text", "")))
        idx += 1
    for h in memory_hits:
        cards.append(EvidenceCard(f"EVID-{idx}", "MEM",
                                  str(getattr(h, "created_at", ""))[:10] or "历史",
                                  "历史推断", getattr(h, "content", "")))
        idx += 1
    return cards[:max_cards]


def render_block(cards: Sequence[EvidenceCard]) -> str:
    if not cards:
        return ""
    return ("【证据卡】以下编号供引用；只能引用本清单内的编号。\n"
            + "\n".join(c.render() for c in cards))


# 状态 → 是否注入警示（empty/low_confidence 在四态里分别对应 no_relevant_results / degraded）
_WARN = {"no_relevant_results", "empty", "low_confidence", "degraded", "failed"}


def needs_warning(*statuses: str) -> bool:
    return any(str(s) in _WARN for s in statuses)


def warning_block(status: str) -> str:
    return (f"[检索状态警示：当前本地知识/记忆检索状态为 {status}，未获得高置信度支撑。"
            "涉及具体参数、设定或过往事实时，严禁靠联想补全，必须坦诚告知暂无可靠记录。]")


def validate_used(used_ids: Iterable[str], allowed: Iterable[str]) -> tuple[bool, list[str]]:
    """主张—证据校验：声明的编号必须真实存在于本轮候选。"""
    allowed_set = {str(x) for x in allowed}
    bad = [x for x in used_ids if str(x) not in allowed_set]
    return (not bad), bad
