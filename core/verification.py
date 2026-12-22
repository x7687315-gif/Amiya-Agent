"""L3 验收：EvidenceLedger + 六态交付。

模型说"做完了"不算证据；只有工具执行的真实结果（ok/错误码/回读）才算。
本模块只做**判定**，不做执行——保证验收逻辑与被验收对象分离。
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import List, Optional

COMPLETED_VERIFIED = "completed_verified"
COMPLETED_UNVERIFIED = "completed_unverified"
PARTIAL = "partial"
BLOCKED = "blocked"
FAILED = "failed"
CANCELLED = "cancelled"


@dataclass(frozen=True)
class Evidence:
    tool: str
    ok: bool
    detail: str = ""
    call_id: str = ""
    data: Optional[dict] = None


@dataclass
class EvidenceLedger:
    """只追加的实证账本（进程内；持久化由 Runtime 的 step 表承担）。"""

    entries: List[Evidence] = field(default_factory=list)

    def add(
        self,
        tool: str,
        ok: bool,
        detail: str = "",
        call_id: str = "",
        data: Optional[dict] = None,
    ) -> None:
        self.entries.append(Evidence(tool, ok, detail, call_id, data))

    @property
    def total(self) -> int:
        return len(self.entries)

    @property
    def failures(self) -> int:
        return sum(1 for e in self.entries if not e.ok)

    def summary(self) -> str:
        return f"{self.total} 步，{self.failures} 失败"


def verify(
    *,
    ledger: EvidenceLedger,
    blocked_reason: str = "",
    cancelled: bool = False,
    acceptance_met: Optional[bool] = None,
) -> str:
    """产出六态之一。

    `acceptance_met` 由调用方的验收函数给出；None 表示"没有可自动校验的标准"，
    此时最多只能给 completed_unverified——**不允许把"没验过"说成"已验证"**。
    """
    if cancelled:
        return CANCELLED
    if blocked_reason:
        return BLOCKED
    if ledger.failures and ledger.failures == ledger.total:
        return FAILED
    if ledger.failures:
        return PARTIAL
    if ledger.total == 0:
        # 一步都没做：纯回答可以，但绝不能算"完成"
        return COMPLETED_UNVERIFIED
    return COMPLETED_VERIFIED if acceptance_met else COMPLETED_UNVERIFIED
