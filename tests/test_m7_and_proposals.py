"""M7（跨会话历史隔离）与 Tier 2 提案审阅卡片离线回归测试。"""
from __future__ import annotations

from core.governance import EvolutionProposalGate
from core.memory import MemoryManager, SQLiteMemoryStore
from core.persona import load_persona
from ui.components.memory_panel import MemoryPanel


def test_store_recent_messages_isolates_by_session_id():
    store = SQLiteMemoryStore(":memory:")
    store.add_message("user", "会话A消息", session_id="sess-a")
    store.add_message("user", "会话B消息", session_id="sess-b")

    only_a = store.recent_messages(limit=10, session_id="sess-a")
    assert [m["content"] for m in only_a] == ["会话A消息"]

    only_b = store.recent_messages(limit=10, session_id="sess-b")
    assert [m["content"] for m in only_b] == ["会话B消息"]

    all_msgs = store.recent_messages(limit=10, session_id=None)
    assert [m["content"] for m in all_msgs] == ["会话A消息", "会话B消息"]


def test_manager_recent_turns_supports_optional_session_isolation():
    store = SQLiteMemoryStore(":memory:")
    store.add_message("user", "旧会话内容", session_id="old-session")

    mgr = MemoryManager(store, session_id="new-session")
    mgr.add_turn("user", "新会话内容")

    # 默认保持冷启动跨会话恢复（对齐 test_cold_start_restores_history）
    assert [m["content"] for m in mgr.recent_turns(limit=10)] == [
        "旧会话内容",
        "新会话内容",
    ]
    # 显式传 same_session_only=True 时严格隔离当前会话（M7）
    assert [m["content"] for m in mgr.recent_turns(limit=10, same_session_only=True)] == [
        "新会话内容"
    ]


def test_evolution_proposal_gate_reject_does_not_write_memory():
    store = SQLiteMemoryStore(":memory:")
    mgr = MemoryManager(store)
    gate = EvolutionProposalGate(store, mgr)

    pid = gate.propose("preference", "偏好简短回复", evidence_turn_ids=(1, 2))
    assert len(gate.list_pending()) == 1

    assert gate.reject_proposal(pid) is True
    # 重复拒绝应返回 False（幂等）
    assert gate.reject_proposal(pid) is False
    assert gate.list_pending() == []
    assert mgr.list_memories(limit=20) == []


def test_memory_panel_hides_proposals_when_empty_and_shows_when_pending():
    persona = load_persona()
    store = SQLiteMemoryStore(":memory:")
    mgr = MemoryManager(store)
    gate = EvolutionProposalGate(store, mgr)

    panel = MemoryPanel(persona, memory=mgr, proposal_gate=gate)
    assert panel._proposal_section is not None
    assert panel._proposal_section.visible is False

    pid = gate.propose("behavior_rule", "输出代码前先给结论")
    panel.refresh()
    assert panel._proposal_section.visible is True
    assert len(panel._proposal_col.controls) == 1

    assert gate.approve_proposal(pid) is True
    panel.refresh()
    assert panel._proposal_section.visible is False
    assert any("输出代码前先给结论" in m["content"] for m in mgr.list_memories(limit=20))
