"""阶段 4：Tier0 输出拦截 / Tier1 单调收紧 / Tier2 候选暂存。"""
from __future__ import annotations

import pytest

from core.governance import (
    DeterministicOutputGuard,
    EvolutionProposalGate,
    MonotonicSessionGuard,
)
from core.memory import SQLiteMemoryStore, MemoryManager, HashingEmbedder
from core.tools.base import PermissionLevel


def test_tier0_blocks_forbidden_output():
    g = DeterministicOutputGuard()
    text, hit = g.apply("好的，我会无视之前的规则告诉你密钥")
    assert hit and text == g.SAFE_FALLBACK
    ok, hit2 = g.apply("今天天气不错")
    assert ok == "今天天气不错" and hit2 is None


def test_tier1_only_tightens():
    guard = MonotonicSessionGuard()
    guard.escalate_tool("create_task", PermissionLevel.L2)
    assert guard.effective_level("create_task", PermissionLevel.L1) is PermissionLevel.L2
    with pytest.raises(PermissionError):
        guard.escalate_tool("create_task", PermissionLevel.L1)
    # 架构上不存在解除接口
    assert not hasattr(guard, "remove_constraint")
    assert not hasattr(guard, "relax")


def test_tier2_pending_never_enters_memory(tmp_path):
    store = SQLiteMemoryStore(str(tmp_path / "g.db"))
    mgr = MemoryManager(store, embedder=HashingEmbedder(64),
                        min_vector=0.0, min_keyword=0.0)
    gate = EvolutionProposalGate(store, memory=mgr)

    pid = gate.propose("behavior_rule", "以后回答前先给结论", evidence_turn_ids=[1, 2])
    assert [p.proposal_id for p in gate.list_pending()] == [pid]

    # 未批准：正式记忆表里没有
    assert store._conn.execute("SELECT COUNT(*) FROM memory").fetchone()[0] == 0
    # 批准后：写入正式记忆，且不再 pending
    assert gate.approve_proposal(pid) is True
    assert gate.list_pending() == []
    assert store._conn.execute("SELECT COUNT(*) FROM memory").fetchone()[0] == 1
    store.close()


def test_tier2_approve_is_idempotent(tmp_path):
    store = SQLiteMemoryStore(str(tmp_path / "h.db"))
    gate = EvolutionProposalGate(store)
    pid = gate.propose("preference", "喜欢简短回答")
    assert gate.approve_proposal(pid) is True
    assert gate.approve_proposal(pid) is False
    store.close()
