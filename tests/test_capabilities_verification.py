"""Stage 1 切片 3/4：能力门控、六态验收、熔断。"""
from __future__ import annotations

from core.capabilities import TaskContract, build_registry, gate
from core.runtime.state import RunStatus
from core.verification import (
    BLOCKED, CANCELLED, COMPLETED_UNVERIFIED, COMPLETED_VERIFIED, FAILED, PARTIAL,
    EvidenceLedger, verify,
)


def test_registry_reflects_registered_tools():
    reg = build_registry(["get_time", "create_task"])
    assert reg["time.read"].available and reg["task.create"].available
    assert not reg["task.cancel"].available


def test_gate_blocks_missing_capability():
    reg = build_registry(["get_time"])
    ok, missing = gate(TaskContract("读 D 盘文件", ("files.read",)), reg)
    assert not ok and missing == ["files.read"]


def test_gate_passes_when_all_present():
    reg = build_registry(["get_time"])
    ok, missing = gate(TaskContract("现在几点", ("time.read",)), reg)
    assert ok and missing == []


def test_verify_six_states():
    led = EvidenceLedger()
    led.add("get_time", True)
    assert verify(ledger=led, acceptance_met=True) == COMPLETED_VERIFIED
    assert verify(ledger=led, acceptance_met=None) == COMPLETED_UNVERIFIED
    led.add("create_task", False)
    assert verify(ledger=led) == PARTIAL
    bad = EvidenceLedger(); bad.add("x", False)
    assert verify(ledger=bad) == FAILED
    assert verify(ledger=EvidenceLedger(), blocked_reason="缺 files.read") == BLOCKED
    assert verify(ledger=EvidenceLedger(), cancelled=True) == CANCELLED


def test_abstained_status_exists():
    assert RunStatus.ABSTAINED.value == "abstained"
