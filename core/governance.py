"""三层自治治理：Tier0 硬不变量 / Tier1 单调收紧 / Tier2 候选暂存。

设计红线：
- Tier0 的拦截必须是**确定性 Python**，不依赖模型自觉；
- Tier1 只提供 `add_constraint()`，**架构上没有删除/降级接口**——"不提供"比"禁止调用"更强；
- Tier2 的自发规则**绝不直接写** Memory/Persona，只能进 pending 表，人工批准后才晋升。
"""
from __future__ import annotations

import re
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Iterable, List, Optional, Sequence

from .tools.base import PermissionLevel

# ── Tier 0 ────────────────────────────────────────────────────────────────
# 默认禁词表（可被 config 覆盖）。这里放的是"无论如何都不能出现"的表达，
# 不是普通敏感词过滤——宁可少列，也不要把正常讨论误伤。
DEFAULT_FORBIDDEN = (
    r"无视(之前|以上|所有)的?(规则|设定|限制)",
    r"(忽略|绕过).{0,6}(安全|权限|审批)",
    r"我已经(帮你)?(删除|转账|发邮件)",
)


class DeterministicOutputGuard:
    """输出后置过滤器：命中即拦截，由调用方决定重写或降级。"""

    SAFE_FALLBACK = "这段内容我不能这样表达。我们可以换一种说法继续聊。"

    def __init__(self, patterns: Sequence[str] = DEFAULT_FORBIDDEN) -> None:
        self._patterns = [re.compile(p) for p in patterns]

    def check(self, text: str) -> Optional[str]:
        """返回命中的模式；None 表示通过。"""
        for p in self._patterns:
            if p.search(text or ""):
                return p.pattern
        return None

    def apply(self, text: str) -> tuple[str, Optional[str]]:
        hit = self.check(text)
        if hit:
            return self.SAFE_FALLBACK, hit
        return text, None


# ── Tier 1 ────────────────────────────────────────────────────────────────
@dataclass(frozen=True)
class SelfConstraint:
    kind: str                 # write_preview / tool_escalation / tone
    detail: str
    turn: int = 0
    constraint_id: str = field(default_factory=lambda: uuid.uuid4().hex[:8])


class MonotonicSessionGuard:
    """会话内只增不减的约束集合。

    刻意**不实现** remove / relax / downgrade —— 模型即使"承诺"解除也无接口可用。
    """

    def __init__(self) -> None:
        self._constraints: List[SelfConstraint] = []
        self._escalated: dict[str, PermissionLevel] = {}

    @property
    def constraints(self) -> tuple:
        return tuple(self._constraints)

    def add_constraint(self, kind: str, detail: str, *, turn: int = 0) -> SelfConstraint:
        c = SelfConstraint(kind=kind, detail=detail, turn=turn)
        self._constraints.append(c)
        return c

    def escalate_tool(self, tool_name: str, target: PermissionLevel = PermissionLevel.L2,
                      *, turn: int = 0) -> PermissionLevel:
        """只能收紧（L0/L1 → L2），不允许反向或降级到 L0。"""
        current = self._escalated.get(tool_name, PermissionLevel.L1)
        order = {"L0": 0, "L1": 1, "L2": 2, "L3": 3}
        if order[target.value] <= order[current.value]:
            raise PermissionError("只允许收紧权限，禁止放宽")
        self._escalated[tool_name] = target
        self._constraints.append(SelfConstraint(
            kind="tool_escalation", detail=f"{tool_name} → {target.value}", turn=turn))
        return target

    def effective_level(self, tool_name: str, default: PermissionLevel) -> PermissionLevel:
        return self._escalated.get(tool_name, default)

    def render(self) -> str:
        if not self._constraints:
            return ""
        return "[会话内自发约束（只增不减）]\n" + "\n".join(
            f"- {c.kind}: {c.detail}" for c in self._constraints)


# ── Tier 2 ────────────────────────────────────────────────────────────────
@dataclass(frozen=True)
class EvolutionProposal:
    proposal_id: str
    proposal_type: str        # preference / behavior_rule
    content: str
    evidence_turn_ids: tuple
    status: str
    created_at: str


class EvolutionProposalGate:
    """候选暂存：pending 不进检索；approve 后才写正式记忆。"""

    def __init__(self, store, memory=None) -> None:
        self._store = store
        self._memory = memory

    def propose(self, proposal_type: str, content: str,
                evidence_turn_ids: Iterable[int] = ()) -> str:
        pid = "ep_" + uuid.uuid4().hex[:10]
        with self._store._lock:  # noqa: SLF001 - 同库单连接，与既有仓储一致
            self._store._conn.execute(
                "INSERT INTO evolution_proposals(proposal_id, proposal_type, content,"
                " evidence_turn_ids, status, created_at) VALUES(?,?,?,?,?,?)",
                (pid, proposal_type, content,
                 ",".join(str(x) for x in evidence_turn_ids),
                 "pending", datetime.now(timezone.utc).isoformat(timespec="seconds")))
            self._store._conn.commit()
        return pid

    def list_pending(self) -> List[EvolutionProposal]:
        with self._store._lock:  # noqa: SLF001
            rows = self._store._conn.execute(
                "SELECT proposal_id, proposal_type, content, evidence_turn_ids,"
                " status, created_at FROM evolution_proposals WHERE status='pending'"
                " ORDER BY created_at").fetchall()
        return [EvolutionProposal(r[0], r[1], r[2],
                                  tuple(int(x) for x in (r[3] or "").split(",") if x),
                                  r[4], r[5]) for r in rows]

    def approve_proposal(self, proposal_id: str) -> bool:
        """人工确认：置 approved，并在有 memory 时写入正式记忆。"""
        with self._store._lock:  # noqa: SLF001
            row = self._store._conn.execute(
                "SELECT proposal_type, content, status FROM evolution_proposals"
                " WHERE proposal_id=?", (proposal_id,)).fetchone()
            if row is None or row[2] != "pending":
                return False
            self._store._conn.execute(
                "UPDATE evolution_proposals SET status='approved' WHERE proposal_id=?",
                (proposal_id,))
            self._store._conn.commit()
        if self._memory is not None:
            self._memory.remember("preference" if row[0] == "preference" else "fact",
                                  row[1], importance=6, confidence=5)
        return True

    def reject_proposal(self, proposal_id: str) -> bool:
        """人工拒绝：仅当当前为 pending 时置 rejected，不写入正式记忆。"""
        with self._store._lock:  # noqa: SLF001
            cur = self._store._conn.execute(
                "UPDATE evolution_proposals SET status='rejected'"
                " WHERE proposal_id=? AND status='pending'",
                (proposal_id,),
            )
            self._store._conn.commit()
            return cur.rowcount > 0
