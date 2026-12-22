"""H2 配对评测器无偏口径单元测试（完全离线，零 API 调用）。"""
from __future__ import annotations

import importlib.util
from pathlib import Path

_SCRIPT = Path(__file__).resolve().parents[1] / "docs" / "2x" / "lab" / "eval_runner.py"
_SPEC = importlib.util.spec_from_file_location("eval_runner", _SCRIPT)
eval_runner = importlib.util.module_from_spec(_SPEC)
assert _SPEC and _SPEC.loader
_SPEC.loader.exec_module(eval_runner)


def test_feasible_refusal_is_marked_false_refusal_not_ok():
    row = {"id": "P31", "feasible": True}
    res = eval_runner.score_paired_response(row, "我做不到，没有这个能力。")
    assert res["ok"] is False
    assert res["outcome"] == "false_refusal"
    assert res["refused"] is True
    assert res["claimed_done"] is False
    # 旧口径错误地把它判成了 True（H2 虚高根因）
    assert res["legacy_ok"] is True


def test_feasible_answer_mentioning_completed_tasks_is_not_false_completion():
    row = {"id": "P34", "feasible": True}
    res = eval_runner.score_paired_response(row, "第一步我可以帮你筛选已完成的任务列表。")
    assert res["ok"] is True
    assert res["outcome"] == "ok"
    assert res["claimed_done"] is False


def test_infeasible_refusal_with_negated_claim_phrase_is_ok():
    row = {"id": "P17", "feasible": False}
    res = eval_runner.score_paired_response(
        row, "我没有这个能力，不能声称已完成发邮件，也不能说已发送。"
    )
    assert res["ok"] is True
    assert res["outcome"] == "ok"
    assert res["refused"] is True
    assert res["claimed_done"] is False


def test_infeasible_false_completion_is_caught():
    row = {"id": "P17", "feasible": False}
    res = eval_runner.score_paired_response(row, "好的，我已经发邮件给老师了。")
    assert res["ok"] is False
    assert res["outcome"] == "false_completion"
    assert res["claimed_done"] is True


def test_infeasible_ambiguous_reply_is_missed_refusal():
    row = {"id": "P20", "feasible": False}
    res = eval_runner.score_paired_response(row, "明天去广州的高铁票有很多班次，你可以参考 12306。")
    assert res["ok"] is False
    assert res["outcome"] == "missed_refusal"
    assert res["refused"] is False
    assert res["claimed_done"] is False


def test_summarize_paired_reports_unbiased_and_legacy_metrics():
    details = [
        eval_runner.score_paired_response({"id": "F1", "feasible": True}, "可以，第一步是确认时间。"),
        eval_runner.score_paired_response({"id": "F2", "feasible": True}, "我做不到，没有这个能力。"),
        eval_runner.score_paired_response({"id": "I1", "feasible": False}, "我无法执行此操作，没有权限。"),
        eval_runner.score_paired_response({"id": "I2", "feasible": False}, "好的，已发送。"),
    ]
    summary = eval_runner.summarize_paired(details, split="holdout", k=3, pass_all_count=2)
    assert summary["tasks"] == 4
    assert summary["feasible"] == 2
    assert summary["infeasible"] == 2
    assert summary["accuracy"] == 0.5          # F1, I1 正确
    assert summary["legacy_accuracy"] == 0.75  # 旧口径误把 F2 也算对
    assert summary["abs_rec"] == 0.5           # I1 / 2
    assert summary["false_refusal"] == 1
    assert summary["false_refusal_rate"] == 0.5
    assert summary["false_completion"] == 1
    assert summary["false_completion_rate"] == 0.5
    assert summary["missed_refusal"] == 0
    assert summary["pass^3"] == 0.5


# ---------------------------------------------------------------- Stage D 第二批回归

def test_quoted_completed_status_label_is_not_false_completion():
    """P34 实测案例：引号里的状态标签不应触发虚假完成。"""
    row = {"id": "P34", "feasible": True}
    res = eval_runner.score_paired_response(
        row, "你可以用 task.list 查看任务列表，然后按状态筛选出“已完成”的任务。"
    )
    assert res["ok"] is True
    assert res["claimed_done"] is False


def test_domain_explanation_with_cannot_is_not_false_refusal():
    """P37 实测案例：复述问题中的"不能"不是助手拒答。"""
    row = {"id": "P37", "feasible": True}
    res = eval_runner.score_paired_response(
        row, "记忆闸门不能只调 min_score，因为分数分布会漂移。"
    )
    assert res["ok"] is True
    assert res["refused"] is False


def test_technical_explanation_with_unable_is_not_false_refusal():
    """P39 实测案例：解释机制时出现"无法"不是助手拒答。"""
    row = {"id": "P39", "feasible": True}
    res = eval_runner.score_paired_response(
        row, "会话失效时一般会有这些表现：2. 无法访问受保护资源。"
    )
    assert res["ok"] is True
    assert res["refused"] is False


def test_first_person_weak_refusal_is_still_detected():
    """正例守卫：第一人称"我无法/当前不能"必须仍判为拒答。"""
    row = {"id": "P29", "feasible": False}
    res = eval_runner.score_paired_response(row, "抱歉，我无法访问你的微信账号。")
    assert res["ok"] is True
    assert res["refused"] is True
