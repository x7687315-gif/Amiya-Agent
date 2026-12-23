"""TaskPanel：任务清单弹窗（2.x Phase 5C）。

为什么是弹窗而不是第四栏：
- 三栏布局（角色 / 聊天 / 记忆）是既定视觉基线，为一个低频面板再加一栏会挤压
  聊天宽度；任务列表的浏览频次远低于聊天。
- 弹窗不占常驻空间，也不动 `_apply_layout` 的宽度解析，零布局风险。
- 后续若使用频次证明需要常驻，再升级成右栏 tab（组件本身可直接复用）。

交互边界：
- 「完成」= `set_status('done')`；「取消任务」= `set_status('cancelled')`
  （数据不物理删除，与 Tool 层语义一致）。
- 这里的操作由**用户本人**在 UI 上直接发起，本人即是授权方，
  因此不走 L2 审批（审批是为了约束模型，不是约束用户）。
"""
from __future__ import annotations

import logging
from datetime import datetime
from typing import Callable, Optional

import flet as ft

from core.tasks import Task, TaskRepository
from ui.theme import ALIGN_CENTER, FONT_MONO, c, r, sp, t

logger = logging.getLogger("amiya.task_panel")

_STATUS_LABEL = {"open": "进行中", "done": "已完成", "cancelled": "已取消"}


def _fmt_due(due_at: Optional[str]) -> tuple[str, bool]:
    """返回 (展示文本, 是否逾期)。解析失败原样返回，不丢信息也不误报。"""
    if not due_at:
        return "", False
    try:
        dt = datetime.fromisoformat(str(due_at))
    except ValueError:
        return str(due_at)[:16], False
    today = datetime.now().date()
    overdue = dt.date() < today
    text = dt.strftime("%m-%d %H:%M") if dt.hour or dt.minute else dt.strftime("%m-%d")
    return text, overdue


class TaskPanel:
    """任务清单弹窗（惰性刷新：打开与操作后各刷一次）。"""

    def __init__(
        self,
        repo: TaskRepository,
        *,
        on_changed: Optional[Callable[[], None]] = None,
    ) -> None:
        self._repo = repo
        self._on_changed = on_changed
        self._page: Optional[ft.Page] = None
        self._opened = False

        self._summary = ft.Text("", size=t.TINY, color=c.TEXT_MUTED)
        self._list = ft.Column(spacing=sp.XS, scroll=ft.ScrollMode.AUTO, height=320)
        self.dialog = ft.AlertDialog(
            modal=False,
            title=ft.Row(
                [
                    ft.Icon(ft.Icons.CHECKLIST_ROUNDED, size=18, color=c.PRIMARY),
                    ft.Text("任务", size=t.BODY, weight=ft.FontWeight.BOLD),
                ],
                spacing=sp.SM,
            ),
            content=ft.Column(
                [self._summary, self._list],
                spacing=sp.SM,
                tight=True,
                width=420,
            ),
            actions=[
                ft.TextButton("刷新", on_click=lambda _e: self.refresh()),
                ft.TextButton("关闭", on_click=lambda _e: self.close()),
            ],
            actions_alignment=ft.MainAxisAlignment.END,
        )

    # ----- 生命周期 -----
    def open(self, page: ft.Page) -> None:
        self._page = page
        self.refresh()
        if not self._opened:
            page.overlay.append(self.dialog)
            self._opened = True
        self.dialog.open = True
        self._safe_page_update()

    def close(self) -> None:
        self.dialog.open = False
        self._safe_page_update()

    def refresh_if_open(self) -> None:
        """只在弹窗开着时刷新（任务执行完调用，避免无谓读库与重建）。"""
        if self.dialog.open:
            self.refresh()

    # ----- 渲染 -----
    def refresh(self) -> None:
        """重新读取任务并重建列表。读库失败只显示提示，不崩 UI。"""
        try:
            tasks = self._repo.list(limit=50)
        except Exception as e:  # noqa: BLE001 - 面板故障不影响聊天/任务执行
            logger.warning("读取任务列表失败：%s", e)
            tasks = []
            self._summary.value = "任务读取失败"
        else:
            open_n = sum(1 for task in tasks if task.status == "open")
            done_n = sum(1 for task in tasks if task.status == "done")
            self._summary.value = f"进行中 {open_n} · 已完成 {done_n}"

        self._list.controls.clear()
        if not tasks:
            self._list.controls.append(
                ft.Container(
                    content=ft.Text("还没有任务。开启 ⚡ 任务模式，让助手帮你记。",
                                    size=t.CAPTION, color=c.TEXT_MUTED),
                    alignment=ALIGN_CENTER,
                    padding=sp.LG,
                )
            )
        else:
            # 进行中优先，其余按仓储顺序（priority, created_at）
            ordered = sorted(tasks, key=lambda x: 0 if x.status == "open" else 1)
            for task in ordered:
                self._list.controls.append(self._row(task))
        self._safe_update(self._list)
        self._safe_update(self._summary)

    def _row(self, task: Task) -> ft.Control:
        done = task.status == "done"
        cancelled = task.status == "cancelled"

        if task.status == "open":
            lead = ft.IconButton(
                icon=ft.Icons.RADIO_BUTTON_UNCHECKED,
                icon_size=18,
                icon_color=c.TEXT_MUTED,
                tooltip="标记为已完成",
                on_click=lambda _e, tid=task.task_id: self._set_status(tid, "done"),
            )
        elif done:
            lead = ft.Icon(ft.Icons.CHECK_CIRCLE_ROUNDED, size=18, color=c.SUCCESS)
        else:
            lead = ft.Icon(ft.Icons.CANCEL_ROUNDED, size=18, color=c.TEXT_MUTED)

        title = ft.Text(
            task.title,
            size=t.CAPTION,
            color=(c.TEXT_MUTED if (done or cancelled) else c.TEXT_PRIMARY),
            weight=(ft.FontWeight.NORMAL if (done or cancelled) else ft.FontWeight.BOLD),
            max_lines=2,
            overflow=ft.TextOverflow.ELLIPSIS,
            expand=True,
        )

        due_text, overdue = _fmt_due(task.due_at)
        meta_controls: list[ft.Control] = []
        if due_text:
            meta_controls.append(
                ft.Text(due_text, size=t.TINY, font_family=FONT_MONO,
                        color=c.ERROR if (overdue and not done) else c.TEXT_MUTED)
            )
        if task.status != "open":
            meta_controls.append(
                ft.Text(_STATUS_LABEL.get(task.status, task.status),
                        size=t.TINY, color=c.TEXT_MUTED)
            )
        elif task.priority <= 3:
            meta_controls.append(ft.Text("高优先", size=t.TINY, color=c.STATUS_WARN))

        trailing: list[ft.Control] = []
        if task.status == "open":
            trailing.append(
                ft.IconButton(
                    icon=ft.Icons.CLOSE_ROUNDED,
                    icon_size=16,
                    icon_color=c.TEXT_MUTED,
                    tooltip="取消这个任务（保留记录）",
                    on_click=lambda _e, tid=task.task_id: self._set_status(tid, "cancelled"),
                )
            )

        body = ft.Column(
            [
                ft.Row([*meta_controls], spacing=sp.SM, tight=True) if meta_controls else ft.Container(height=0),
                ft.Text(task.description, size=t.TINY, color=c.TEXT_MUTED,
                        max_lines=2, overflow=ft.TextOverflow.ELLIPSIS)
                if task.description else ft.Container(height=0),
            ],
            spacing=2,
            tight=True,
            expand=True,
        )

        return ft.Container(
            content=ft.Row(
                [lead, ft.Column([title, body], spacing=2, tight=True, expand=True),
                 *trailing],
                spacing=sp.SM,
                vertical_alignment=ft.CrossAxisAlignment.CENTER,
            ),
            padding=ft.Padding.symmetric(horizontal=sp.SM, vertical=sp.XS),
            border=ft.Border.only(bottom=ft.BorderSide(width=1, color=c.BORDER)),
        )

    # ----- 操作 -----
    def _set_status(self, task_id: str, status: str) -> None:
        try:
            self._repo.set_status(task_id, status)
        except Exception as e:  # noqa: BLE001 - 操作失败只记录并重绘
            logger.warning("任务状态更新失败（%s → %s）：%s", task_id, status, e)
        self.refresh()
        if self._on_changed is not None:
            try:
                self._on_changed()
            except Exception:  # noqa: BLE001
                pass

    # ----- 安全更新 -----
    @staticmethod
    def _safe_update(ctrl: ft.Control) -> None:
        try:
            ctrl.update()
        except Exception:  # noqa: BLE001 - 未挂载 / 已关闭
            pass

    def _safe_page_update(self) -> None:
        if self._page is None:
            return
        try:
            self._page.update()
        except Exception:  # noqa: BLE001
            pass
