"""N13 确定性任务验收函数回归测试（离线，内存 SQLite）。"""
from __future__ import annotations

from core.application.runner import verify_task_ledger
from core.memory.store import SQLiteMemoryStore
from core.runtime.engine import AgentRuntime
from core.tasks.repository import TaskRepository
from core.tools.builtin.task_tool import TaskDeleteTool, TaskTool
from core.verification import (
    COMPLETED_UNVERIFIED,
    COMPLETED_VERIFIED,
    EvidenceLedger,
    verify,
)


def _make_repo() -> TaskRepository:
    store = SQLiteMemoryStore(":memory:")
    return TaskRepository(store)


def test_verify_task_ledger_create_and_complete_match_db():
    repo = _make_repo()
    tool = TaskTool(repo)

    r_create = tool.execute({"action": "create", "title": "写周报"})
    assert r_create.ok
    tid = r_create.data["task_id"]

    ledger = EvidenceLedger()
    ledger.add("manage_task", True, call_id="c1", data=r_create.data)
    assert verify_task_ledger(repo, ledger) is True
    assert verify(ledger=ledger, acceptance_met=True) == COMPLETED_VERIFIED

    r_done = tool.execute({"action": "complete", "task_id": tid})
    assert r_done.ok
    ledger.add("manage_task", True, call_id="c2", data=r_done.data)
    # 同一任务先 create(open) 再 complete(done)，按最后一次预期状态核验
    assert verify_task_ledger(repo, ledger) is True


def test_verify_task_ledger_delete_checks_cancelled_status():
    repo = _make_repo()
    tool = TaskTool(repo)
    del_tool = TaskDeleteTool(repo)

    r_create = tool.execute({"action": "create", "title": "临时任务"})
    tid = r_create.data["task_id"]
    r_del = del_tool.execute({"task_id": tid})
    assert r_del.ok

    ledger = EvidenceLedger()
    ledger.add("delete_task", True, call_id="c1", data=r_del.data)
    assert verify_task_ledger(repo, ledger) is True

    # 人为改回 open 后验收应判定失败
    repo.set_status(tid, "open")
    assert verify_task_ledger(repo, ledger) is False


def test_verify_task_ledger_detects_missing_task_and_missing_id():
    repo = _make_repo()

    ledger_missing_row = EvidenceLedger()
    ledger_missing_row.add(
        "manage_task",
        True,
        call_id="c1",
        data={"action": "create", "task_id": "nonexistent", "status": "open"},
    )
    assert verify_task_ledger(repo, ledger_missing_row) is False

    ledger_missing_id = EvidenceLedger()
    ledger_missing_id.add(
        "manage_task",
        True,
        call_id="c2",
        data={"action": "update"},
    )
    assert verify_task_ledger(repo, ledger_missing_id) is False


def test_verify_task_ledger_returns_none_for_no_task_or_missing_metadata():
    repo = _make_repo()

    empty = EvidenceLedger()
    assert verify_task_ledger(repo, empty) is None
    assert verify(ledger=empty, acceptance_met=None) == COMPLETED_UNVERIFIED

    other = EvidenceLedger()
    other.add("calculator", True, call_id="c1")
    assert verify_task_ledger(repo, other) is None

    no_meta = EvidenceLedger()
    no_meta.add("manage_task", True, call_id="c2", data=None)
    assert verify_task_ledger(repo, no_meta) is None


def test_verify_task_ledger_list_only_returns_true():
    repo = _make_repo()
    tool = TaskTool(repo)

    r_list = tool.execute({"action": "list"})
    assert r_list.ok
    ledger = EvidenceLedger()
    ledger.add("manage_task", True, call_id="c1", data=r_list.data)
    assert verify_task_ledger(repo, ledger) is True


def test_verify_task_ledger_update_without_status_checks_existence():
    repo = _make_repo()
    tool = TaskTool(repo)

    tid = tool.execute({"action": "create", "title": "原名"}).data["task_id"]
    r_upd = tool.execute({"action": "update", "task_id": tid, "title": "新名"})
    assert r_upd.ok
    ledger = EvidenceLedger()
    ledger.add("manage_task", True, call_id="c1", data=r_upd.data)
    assert verify_task_ledger(repo, ledger) is True


def test_acceptance_met_preserves_none():
    ledger = EvidenceLedger()
    assert AgentRuntime._acceptance_met(lambda _l: None, ledger) is None
    assert AgentRuntime._acceptance_met(lambda _l: True, ledger) is True
    assert AgentRuntime._acceptance_met(lambda _l: False, ledger) is False
