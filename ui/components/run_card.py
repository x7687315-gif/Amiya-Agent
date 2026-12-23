"""RunCard：任务执行过程卡片（2.x Phase 5B）。

设计约束：
- **只订阅事件**（AgentEvent），不轮询、不读数据库、不猜进度——卡片上的每个
  状态都对应一条真实事件；显示精度 ≤ 接口精度。
- 只消费 `data` 里已脱敏的字段（tool/call_id/summary/error/outcome），不展示
  提示词、不做参数回显以外的推断。
- 视觉沿用设计 Token：白卡 + 细描边 + 小圆角，无持续动画（运行态用 14px 转圈）。
- 控件更新一律 `_safe_update()`：卡片可能已被「新对话」摘掉，更新失败只忽略。
"""
from __future__ import annotations

import json
from typing import Callable, Optional

import flet as ft

from core.runtime import EventType, RunStatus
from ui.theme import ALIGN_CENTER_LEFT, FONT_MONO, c, r, sp, t

# 工具名 → 用户可读标签（未知工具回退原名，绝不隐藏）
_TOOL_LABELS = {
    "get_time": "查询时间",
    "calculate": "计算表达式",
    "manage_task": "管理任务",
    "delete_task": "删除任务",
}

_STATUS_TEXT = {
    RunStatus.COMPLETED: "已完成",
    RunStatus.CANCELLED: "已取消",
    RunStatus.FAILED: "执行失败",
}


def _brief_args(args: dict, limit: int = 28) -> str:
    """取首个标量参数做摘要；空参数返回空串。"""
    if not args:
        return ""
    for value in args.values():
        if isinstance(value, (str, int, float)) and not isinstance(value, bool):
            text = str(value).strip()
            if text:
                return text if len(text) <= limit else text[: limit - 1] + "…"
    payload = json.dumps(args, ensure_ascii=False)
    return payload if len(payload) <= limit else payload[: limit - 1] + "…"


class RunCard(ft.Container):
    """一次 Run 的过程卡片：状态行 + 工具步骤列表 + 取消按钮。"""

    def __init__(
        self,
        run_id: str,
        *,
        on_cancel: Optional[Callable[[], None]] = None,
        available_width: float = 0.0,
        title: str = "任务执行",
    ) -> None:
        super().__init__()
        self.run_id = run_id
        self._on_cancel = on_cancel
        self._finished = False
        self._steps: dict[str, dict] = {}

        self._spinner = ft.ProgressRing(width=14, height=14, stroke_width=2, color=c.PRIMARY)
        self._done_icon = ft.Icon(ft.Icons.CHECK_CIRCLE_ROUNDED, size=16, color=c.SUCCESS,
                                  visible=False)
        self._fail_icon = ft.Icon(ft.Icons.ERROR_OUTLINE_ROUNDED, size=16, color=c.ERROR,
                                  visible=False)
        self._status = ft.Text("执行中", size=t.CAPTION, color=c.TEXT_SECONDARY)
        self._meta = ft.Text("", size=t.TINY, color=c.TEXT_MUTED, font_family=FONT_MONO)
        self._cancel_btn = ft.TextButton(
            "取消",
            on_click=self._handle_cancel,
            style=ft.ButtonStyle(color=c.TEXT_SECONDARY),
            height=28,
        )
        self._rows = ft.Column(spacing=sp.XS, tight=True)

        header = ft.Row(
            [
                ft.Container(
                    content=ft.Stack(
                        [self._spinner, self._done_icon, self._fail_icon],
                        width=16, height=16,
                    ),
                    width=16,
                    height=16,
                    alignment=ALIGN_CENTER_LEFT,
                ),
                self._status,
                self._meta,
                ft.Container(expand=True),
                self._cancel_btn,
            ],
            spacing=sp.SM,
            vertical_alignment=ft.CrossAxisAlignment.CENTER,
        )

        self.content = ft.Column(
            [
                ft.Row(
                    [ft.Icon(ft.Icons.BOLT_ROUNDED, size=14, color=c.PRIMARY),
                     ft.Text(title, size=t.CAPTION, weight=ft.FontWeight.BOLD,
                             color=c.TEXT_PRIMARY)],
                    spacing=sp.XS,
                ),
                header,
                self._rows,
            ],
            spacing=sp.SM,
            tight=True,
        )

        self.bgcolor = c.SURFACE
        self.border = ft.Border.all(width=1, color=c.BORDER)
        self.border_radius = r.LG
        self.padding = ft.Padding.symmetric(horizontal=sp.MD, vertical=sp.SM + 2)
        self.margin = ft.Margin.only(left=sp.SM, right=sp.SM, top=sp.XS, bottom=sp.XS)
        self.set_width(available_width)

    # ----- 对外 API -----
    def set_width(self, available_width: float) -> None:
        """宽度跟随聊天区（拖手柄 / 窗口 resize）。0 = 未知，自适应。"""
        try:
            width = max(0.0, float(available_width or 0))
        except (TypeError, ValueError):
            width = 0.0
        # 留出与气泡一致的侧边让位，避免卡片比气泡更"贴边"
        self.width = width if width > 0 else None

    def apply_event(self, event) -> None:
        """吃一条 AgentEvent，更新卡片。未知事件类型忽略（向前兼容）。"""
        etype = getattr(event, "type", "")
        data = getattr(event, "data", {}) or {}
        try:
            if etype == EventType.THINKING_STARTED:
                self._set_status("思考中…")
            elif etype == EventType.TOOL_REQUESTED:
                self._set_status("执行中")
                self._add_step(data)
            elif etype == EventType.APPROVAL_REQUIRED:
                self._set_status("等待你的确认…")
                self._mark_step(data.get("tool", ""), "awaiting")
            elif etype == EventType.APPROVAL_DECIDED:
                self._set_status("执行中")
            elif etype == EventType.TOOL_STARTED:
                self._set_status("执行中")
                self._mark_step(data.get("call_id", ""), "running")
            elif etype == EventType.TOOL_COMPLETED:
                self._mark_step(data.get("call_id", ""), "done", data.get("summary", ""))
            elif etype == EventType.TOOL_FAILED:
                self._mark_step(data.get("call_id", ""), "failed",
                                data.get("detail") or data.get("error", ""))
            elif etype == EventType.RUN_COMPLETED:
                self.finish(RunStatus.COMPLETED)
            elif etype == EventType.RUN_CANCELLED:
                self.finish(RunStatus.CANCELLED)
            elif etype == EventType.RUN_FAILED:
                self.finish(RunStatus.FAILED, data.get("error", ""))
            self._safe_update()
        except Exception:  # noqa: BLE001 - 卡片异常绝不影响任务本身
            pass

    def finish(self, status: RunStatus, detail: str = "") -> None:
        """收尾：换成终态图标/文案，隐藏取消按钮（幂等）。"""
        if self._finished:
            return
        self._finished = True
        self._spinner.visible = False
        ok = status is RunStatus.COMPLETED
        self._done_icon.visible = ok
        self._fail_icon.visible = not ok
        self._status.value = _STATUS_TEXT.get(status, status.value)
        self._status.color = c.SUCCESS if ok else (
            c.TEXT_SECONDARY if status is RunStatus.CANCELLED else c.ERROR
        )
        self._cancel_btn.visible = False
        if detail and not ok:
            self._meta.value = detail[:60]
        self._safe_update()

    # ----- 内部 -----
    def _set_status(self, text: str) -> None:
        if self._finished:
            return
        self._status.value = text

    def _add_step(self, data: dict) -> None:
        call_id = str(data.get("call_id") or data.get("name") or len(self._steps))
        if call_id in self._steps:
            return
        name = str(data.get("name") or "")
        icon = ft.Icon(ft.Icons.CIRCLE_OUTLINED, size=13, color=c.TEXT_MUTED)
        label = ft.Text(_TOOL_LABELS.get(name, name or "工具"),
                        size=t.CAPTION, color=c.TEXT_PRIMARY)
        detail = ft.Text(_brief_args(data.get("arguments") or {}),
                         size=t.TINY, color=c.TEXT_MUTED, font_family=FONT_MONO)
        row = ft.Row(
            [icon, label, ft.Container(expand=True), detail],
            spacing=sp.SM,
            vertical_alignment=ft.CrossAxisAlignment.CENTER,
        )
        self._steps[call_id] = {"icon": icon, "detail": detail, "name": name, "row": row}
        self._rows.controls.append(row)
        self._meta.value = f"{len(self._steps)} 步"

    def _mark_step(self, key: str, state: str, detail: str = "") -> None:
        step = self._steps.get(key)
        if step is None:
            # 事件乱序/缺失 call_id：按工具名兜底找最近一条未完成行
            for candidate in reversed(list(self._steps.values())):
                if candidate.get("state") not in ("done", "failed") and (
                        not key or candidate.get("name") == key):
                    step = candidate
                    break
        if step is None:
            return
        icon = step["icon"]
        if state == "awaiting":
            icon.name = ft.Icons.LOCK_OUTLINE_ROUNDED
            icon.color = c.STATUS_WARN
        elif state == "running":
            icon.name = ft.Icons.PLAY_CIRCLE_OUTLINE_ROUNDED
            icon.color = c.PRIMARY
        elif state == "done":
            icon.name = ft.Icons.CHECK_ROUNDED
            icon.color = c.SUCCESS
            step["state"] = "done"
        elif state == "failed":
            icon.name = ft.Icons.CLOSE_ROUNDED
            icon.color = c.ERROR
            step["state"] = "failed"
        if detail:
            text = str(detail).replace("\n", " ").strip()
            step["detail"].value = text[:36] + ("…" if len(text) > 36 else "")

    def _handle_cancel(self, _e) -> None:
        if self._on_cancel is not None:
            self._on_cancel()

    def _safe_update(self) -> None:
        try:
            self.update()
        except Exception:  # noqa: BLE001 - 未挂载/已摘除
            pass
