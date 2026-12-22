"""M1 回归测试：MonotonicSessionGuard 收紧优先 + 独立 Run 级审批放行缓存。"""
from __future__ import annotations

from core.governance import MonotonicSessionGuard
from core.tools.base import PermissionLevel, ToolSpec
from core.tools.executor import ToolExecutor
from core.tools.permissions import (
    NEVER_CACHE_APPROVAL_TOOLS,
    ApprovalOutcome,
    PermissionManager,
)
from core.tools.registry import ToolRegistry


def _spec(name: str, perm: PermissionLevel) -> ToolSpec:
    return ToolSpec(
        name=name,
        description=f"测试工具 {name}",
        parameters={"type": "object", "properties": {}, "additionalProperties": True},
        permission=perm,
    )


class _CountingApprover:
    def __init__(self, outcome: ApprovalOutcome) -> None:
        self.outcome = outcome
        self.calls = 0

    def ask(self, *, tool_name: str, reason: str, args: dict) -> ApprovalOutcome:
        self.calls += 1
        return self.outcome


def test_monotonic_guard_escalates_and_survives_reset_run_approvals():
    guard = MonotonicSessionGuard()
    guard.escalate_tool("manage_task", PermissionLevel.L2)
    pm = PermissionManager(session_guard=guard)
    spec = _spec("manage_task", PermissionLevel.L1)

    # 无审批器时 fail-closed 拒绝
    d1 = pm.check(spec, {}, approver=None)
    assert not d1.allowed
    assert d1.outcome is ApprovalOutcome.UNAVAILABLE

    # 清空 Run 级缓存绝不影响 Tier 1 单调收紧
    pm.reset_run_approvals()
    d2 = pm.check(spec, {}, approver=None)
    assert not d2.allowed
    assert d2.outcome is ApprovalOutcome.UNAVAILABLE


def test_run_approval_cache_allows_non_destructive_l2_and_resets_per_run():
    pm = PermissionManager()
    spec = _spec("export_notes", PermissionLevel.L2)
    approver = _CountingApprover(ApprovalOutcome.ALLOWED_FOR_RUN)

    d1 = pm.check(spec, {}, approver=approver)
    assert d1.allowed and d1.outcome is ApprovalOutcome.ALLOWED_FOR_RUN
    assert approver.calls == 1

    # 同一 Run 内第二次调用命中缓存，不再弹窗
    d2 = pm.check(spec, {}, approver=approver)
    assert d2.allowed and d2.outcome is ApprovalOutcome.ALLOWED_FOR_RUN
    assert approver.calls == 1

    # 新 Run 重置后必须重新审批
    pm.reset_run_approvals()
    d3 = pm.check(spec, {}, approver=approver)
    assert d3.allowed and d3.outcome is ApprovalOutcome.ALLOWED_FOR_RUN
    assert approver.calls == 2


def test_delete_task_is_never_cached_even_on_allowed_for_run():
    assert "delete_task" in NEVER_CACHE_APPROVAL_TOOLS
    pm = PermissionManager()
    spec = _spec("delete_task", PermissionLevel.L2)
    approver = _CountingApprover(ApprovalOutcome.ALLOWED_FOR_RUN)

    d1 = pm.check(spec, {"task_id": "t1"}, approver=approver)
    assert d1.allowed
    # 如实降级为 ALLOWED_ONCE，不写入缓存
    assert d1.outcome is ApprovalOutcome.ALLOWED_ONCE
    assert approver.calls == 1

    d2 = pm.check(spec, {"task_id": "t2"}, approver=approver)
    assert d2.allowed
    assert d2.outcome is ApprovalOutcome.ALLOWED_ONCE
    assert approver.calls == 2


def test_guard_escalated_tool_cannot_use_run_approval_cache():
    guard = MonotonicSessionGuard()
    guard.escalate_tool("manage_task", PermissionLevel.L2)
    pm = PermissionManager(session_guard=guard)
    spec = _spec("manage_task", PermissionLevel.L1)
    approver = _CountingApprover(ApprovalOutcome.ALLOWED_FOR_RUN)

    d1 = pm.check(spec, {}, approver=approver)
    assert d1.allowed and d1.outcome is ApprovalOutcome.ALLOWED_ONCE
    assert approver.calls == 1

    d2 = pm.check(spec, {}, approver=approver)
    assert d2.allowed and d2.outcome is ApprovalOutcome.ALLOWED_ONCE
    assert approver.calls == 2


def test_executor_reset_run_state_clears_idempotency_and_run_approvals():
    pm = PermissionManager()
    pm._run_allowed.add("export_notes")
    executor = ToolExecutor(ToolRegistry(), permissions=pm)
    executor._executed.add("call-1")

    executor.reset_run_state()
    assert executor._executed == set()
    assert pm._run_allowed == set()
    executor.shutdown()


def test_monotonic_guard_exposes_no_relax_or_remove_methods():
    guard = MonotonicSessionGuard()
    for forbidden in ("remove", "relax", "downgrade", "reset", "clear"):
        assert not hasattr(guard, forbidden)
