"""输入栏组件（v3 1-to-1 悬浮磨砂玻璃输入舱）：
- 居中悬浮圆角玻璃舱（真实 BackdropFilter 高斯模糊 + 镜面高光边 + 轻弥散投影）
- 左下角：「对话 | 任务」两态分段控制器
- 右下角（发送键左侧）：独立天蓝「联网」开关 + 圆形发送/停止键
"""
from __future__ import annotations

from typing import Callable, Optional

import flet as ft

from ui.theme import GLASS_BLUR_STRONG, c, t, sp, r, layout, anim

_MODE_HINT_TASK = "任务模式未开启：在 .env 设置 RUNTIME_ENABLED=1 后重启应用"
_MODE_HINT_WEB = "联网模式未开启：在 .env 设置 WEB_TOOLS_ENABLED=1 后重启应用"


class InputBar(ft.Container):
    """底部悬浮磨砂输入舱（v3 1-to-1）。"""

    def __init__(
        self,
        on_send: Callable[[str], None],
        max_lines: int = 4,
        on_stop: Optional[Callable[[], None]] = None,
        task_mode_available: bool = False,
        web_mode_available: bool = False,
        on_unavailable: Optional[Callable[[str], None]] = None,
        wallpaper_mode: bool = False,
    ) -> None:
        super().__init__()
        self.on_send = on_send
        self.on_stop = on_stop
        self._max_lines = max_lines
        self._is_loading = False
        self._wallpaper_mode = bool(wallpaper_mode)
        self.task_mode = False
        self._task_mode_available = task_mode_available
        self.web_mode = False
        self._web_mode_available = web_mode_available
        self._on_unavailable = on_unavailable

        # ---- 左下角：2-way「对话 | 任务」分段胶囊 ----
        self._chat_icon = ft.Icon(ft.Icons.CHAT_BUBBLE_OUTLINE_ROUNDED, size=14, color=c.PRIMARY)
        self._chat_label = ft.Text("对话", size=t.CAPTION, weight=ft.FontWeight.W_600, color=c.TEXT_PRIMARY)
        self._chat_mode_btn = ft.Container(
            content=ft.Row(
                [self._chat_icon, self._chat_label],
                spacing=5,
                vertical_alignment=ft.CrossAxisAlignment.CENTER,
                tight=True,
            ),
            bgcolor=c.SURFACE,
            border_radius=r.FULL,
            padding=ft.Padding.symmetric(horizontal=12, vertical=5),
            tooltip="对话模式：日常陪伴聊天（快路径）",
            on_click=self._select_chat_mode,
        )

        self._task_icon = ft.Icon(ft.Icons.BOLT_OUTLINED, size=14, color=c.TEXT_SECONDARY)
        self._task_label = ft.Text("任务", size=t.CAPTION, weight=ft.FontWeight.W_500, color=c.TEXT_SECONDARY)
        self._task_btn = ft.Container(
            content=ft.Row(
                [self._task_icon, self._task_label],
                spacing=4,
                vertical_alignment=ft.CrossAxisAlignment.CENTER,
                tight=True,
            ),
            bgcolor=None,
            border_radius=r.FULL,
            padding=ft.Padding.symmetric(horizontal=12, vertical=5),
            tooltip=(_MODE_HINT_TASK if not task_mode_available
                     else "任务模式：允许助手调用工具（时间/计算/任务管理）"),
            on_click=self._toggle_task_mode,
        )

        self._mode_segment = ft.Container(
            content=ft.Row(
                [self._chat_mode_btn, self._task_btn],
                spacing=2,
                vertical_alignment=ft.CrossAxisAlignment.CENTER,
                tight=True,
            ),
            bgcolor=c.SEGMENT_TRACK,
            border_radius=r.FULL,
            padding=3,
        )

        # ---- 右下角（紧贴发送键左侧）：独立天蓝「联网」开关 ----
        self._web_icon = ft.Icon(ft.Icons.PUBLIC_ROUNDED, size=15, color=c.TEXT_SECONDARY)
        self._web_label = ft.Text("联网", size=t.CAPTION, weight=ft.FontWeight.W_500, color=c.TEXT_SECONDARY)
        self._web_btn = ft.Container(
            content=ft.Row(
                [self._web_icon, self._web_label],
                spacing=5,
                vertical_alignment=ft.CrossAxisAlignment.CENTER,
                tight=True,
            ),
            bgcolor=None,
            border=ft.Border.all(width=1, color=c.HAIRLINE),
            border_radius=r.FULL,
            padding=ft.Padding.symmetric(horizontal=11, vertical=5),
            tooltip=(_MODE_HINT_WEB if not web_mode_available
                     else "联网模式：让 DeepSeek 搜索网页 / 读取链接"),
            on_click=self._toggle_web_mode,
        )

        self._send_btn = ft.IconButton(
            icon=ft.Icons.ARROW_UPWARD_ROUNDED,
            icon_color=c.ON_PRIMARY,
            bgcolor=c.PRIMARY,
            tooltip="发送",
            width=38,
            height=38,
            disabled=True,
            on_click=self._handle_send,
        )

        self._hint_counter = ft.Text(
            f"0/{layout.INPUT_MAX_LENGTH}",
            color=c.TEXT_MUTED,
            size=t.TINY,
            visible=False,
        )

        self._field = ft.TextField(
            hint_text="想和助手聊点什么？",
            hint_style=ft.TextStyle(color=c.TEXT_MUTED),
            text_style=ft.TextStyle(color=c.TEXT_PRIMARY, size=t.BODY),
            bgcolor="transparent",
            border=ft.InputBorder.NONE,
            content_padding=ft.Padding.only(left=sp.MD, right=sp.MD, top=10, bottom=6),
            cursor_color=c.PRIMARY,
            multiline=True,
            min_lines=1,
            max_lines=max_lines,
            expand=True,
            on_submit=self._handle_send,
            on_change=self._on_change,
            on_focus=self._on_focus,
            on_blur=self._on_blur,
        )

        self._build()
        self._refresh_mode_ui()

        self.opacity = 0
        self.animate_opacity = ft.Animation(anim.NORMAL, anim.EASE_OUT)

    def _build(self) -> None:
        self.bgcolor = "transparent" if self._wallpaper_mode else c.BG
        self.padding = ft.Padding.only(left=sp.LG, right=sp.LG, top=sp.SM, bottom=sp.LG)
        self.border = None
        self._toolbar_row = ft.Row(
            [
                self._mode_segment,
                ft.Container(expand=True),
                self._hint_counter,
                self._web_btn,
                self._send_btn,
            ],
            spacing=sp.SM,
            vertical_alignment=ft.CrossAxisAlignment.CENTER,
        )
        self._composer_card = ft.Container(
            content=ft.Column(
                [
                    self._field,
                    self._toolbar_row,
                ],
                spacing=sp.XS,
                tight=True,
            ),
            bgcolor=c.GLASS_STRONG if self._wallpaper_mode else c.SURFACE,
            blur=GLASS_BLUR_STRONG if self._wallpaper_mode else None,
            border=ft.Border.all(
                width=1,
                color=c.GLASS_BORDER if self._wallpaper_mode else c.BORDER,
            ),
            border_radius=24,
            padding=ft.Padding.only(left=sp.MD, right=sp.MD, top=sp.XS, bottom=sp.SM),
            shadow=ft.BoxShadow(
                spread_radius=0,
                blur_radius=24 if self._wallpaper_mode else 14,
                color=c.SHADOW_HEX,
                offset=ft.Offset(0, 8 if self._wallpaper_mode else 4),
            ),
            width=780,
        )
        self.content = ft.Row(
            [self._composer_card],
            alignment=ft.MainAxisAlignment.CENTER,
        )

    def set_wallpaper_mode(self, enabled: bool) -> None:
        self._wallpaper_mode = bool(enabled)
        self.bgcolor = "transparent" if self._wallpaper_mode else c.BG
        self._composer_card.bgcolor = c.GLASS_STRONG if self._wallpaper_mode else c.SURFACE
        self._composer_card.blur = GLASS_BLUR_STRONG if self._wallpaper_mode else None
        self._composer_card.border = ft.Border.all(
            width=1,
            color=c.GLASS_BORDER if self._wallpaper_mode else c.BORDER,
        )
        try:
            self.update()
        except Exception:  # noqa: BLE001
            pass

    def _on_change(self, e: ft.ControlEvent) -> None:
        text = (self._field.value or "").strip()
        length = len(self._field.value or "")
        self._hint_counter.value = f"{length}/{layout.INPUT_MAX_LENGTH}"
        self._update_send_btn(bool(text))

    def _select_chat_mode(self, _e: ft.ControlEvent | None = None) -> None:
        if self._is_loading:
            return
        if self.task_mode:
            self.set_task_mode(False)

    def _toggle_task_mode(self, _e: ft.ControlEvent | None = None) -> None:
        if self._is_loading:
            return
        if not self._task_mode_available:
            self._notify_unavailable(_MODE_HINT_TASK)
            return
        self.set_task_mode(not self.task_mode)

    def _toggle_web_mode(self, _e: ft.ControlEvent | None = None) -> None:
        if self._is_loading:
            return
        if not self._web_mode_available:
            self._notify_unavailable(_MODE_HINT_WEB)
            return
        self.set_web_mode(not self.web_mode)

    def _notify_unavailable(self, message: str) -> None:
        if self._on_unavailable is not None:
            try:
                self._on_unavailable(message)
            except Exception:  # noqa: BLE001
                pass

    def set_task_mode(self, enabled: bool) -> None:
        enabled = bool(enabled) and self._task_mode_available
        self.task_mode = enabled
        if enabled:
            self.web_mode = False
        self._refresh_mode_ui()

    def set_web_mode(self, enabled: bool) -> None:
        enabled = bool(enabled) and self._web_mode_available
        self.web_mode = enabled
        if enabled:
            self.task_mode = False
        self._refresh_mode_ui()

    def _refresh_mode_ui(self) -> None:
        chat_active = not self.task_mode
        self._chat_mode_btn.bgcolor = c.SURFACE if chat_active else None
        self._chat_icon.color = c.PRIMARY if chat_active else c.TEXT_SECONDARY
        self._chat_label.color = c.TEXT_PRIMARY if chat_active else c.TEXT_SECONDARY

        if self.task_mode:
            self._task_btn.bgcolor = c.PRIMARY
            self._task_icon.name = ft.Icons.BOLT_ROUNDED
            self._task_icon.color = c.ON_PRIMARY
            self._task_label.color = c.ON_PRIMARY
        else:
            self._task_btn.bgcolor = None
            self._task_icon.name = ft.Icons.BOLT_OUTLINED
            muted = not self._task_mode_available
            self._task_icon.color = c.TEXT_MUTED if muted else c.TEXT_SECONDARY
            self._task_label.color = c.TEXT_MUTED if muted else c.TEXT_SECONDARY

        if not self._task_mode_available:
            self._task_btn.tooltip = _MODE_HINT_TASK
        else:
            self._task_btn.tooltip = (
                "任务模式已开启：将调用工具执行（再点切回对话）" if self.task_mode
                else "任务模式：允许助手调用工具（时间/计算/任务管理）"
            )

        # v3 独立天蓝「联网」开关
        if self.web_mode:
            self._web_btn.bgcolor = c.WEB_SOFT
            self._web_btn.border = ft.Border.all(width=1, color=c.WEB_BORDER)
            self._web_icon.name = ft.Icons.PUBLIC_ROUNDED
            self._web_icon.color = c.WEB_ACCENT
            self._web_label.color = c.WEB_ACCENT
        else:
            self._web_btn.bgcolor = None
            self._web_btn.border = ft.Border.all(width=1, color=c.HAIRLINE)
            self._web_icon.name = ft.Icons.PUBLIC_OFF_ROUNDED if not self._web_mode_available else ft.Icons.PUBLIC_ROUNDED
            muted = not self._web_mode_available
            self._web_icon.color = c.TEXT_MUTED if muted else c.TEXT_SECONDARY
            self._web_label.color = c.TEXT_MUTED if muted else c.TEXT_SECONDARY

        if not self._web_mode_available:
            self._web_btn.tooltip = _MODE_HINT_WEB
        else:
            self._web_btn.tooltip = (
                "联网模式已开启：将搜索网页 / 读取链接（再点关闭）" if self.web_mode
                else "联网模式：让 DeepSeek 搜索网页 / 读取链接"
            )

        if self.task_mode:
            self._field.hint_text = "描述一个任务，助手会调用工具去做…"
        elif self.web_mode:
            self._field.hint_text = "问点需要联网的事，或贴一个链接让我读…"
        else:
            self._field.hint_text = "想和助手聊点什么？"

        for ctrl in (self._mode_segment, self._web_btn, self._field):
            try:
                ctrl.update()
            except Exception:  # noqa: BLE001
                pass

    def _on_focus(self, _e: ft.ControlEvent) -> None:
        self._hint_counter.visible = True
        if getattr(self, "_composer_card", None) is not None:
            self._composer_card.border = ft.Border.all(width=1, color=c.FOCUS)
            try:
                self._composer_card.update()
            except Exception:  # noqa: BLE001
                pass
        try:
            self._hint_counter.update()
        except Exception:  # noqa: BLE001
            pass

    def _on_blur(self, _e: ft.ControlEvent) -> None:
        if getattr(self, "_composer_card", None) is not None:
            rest_border = c.GLASS_BORDER if self._wallpaper_mode else c.BORDER
            self._composer_card.border = ft.Border.all(width=1, color=rest_border)
            try:
                self._composer_card.update()
            except Exception:  # noqa: BLE001
                pass
        if not (self._field.value or "").strip():
            self._hint_counter.visible = False
            try:
                self._hint_counter.update()
            except Exception:  # noqa: BLE001
                pass

    def _update_send_btn(self, enabled: bool) -> None:
        if self._is_loading:
            return
        self._send_btn.disabled = not enabled
        self._send_btn.bgcolor = c.PRIMARY if enabled else c.SURFACE_SECONDARY
        self._send_btn.icon_color = c.ON_PRIMARY if enabled else c.TEXT_MUTED
        try:
            self._send_btn.update()
        except Exception:  # noqa: BLE001
            pass

    def _handle_send(self, _e: ft.ControlEvent | None) -> None:
        text = (self._field.value or "").strip()
        if not text or self._is_loading:
            return
        self._field.value = ""
        self._hint_counter.value = f"0/{layout.INPUT_MAX_LENGTH}"
        self._hint_counter.visible = False
        try:
            self._field.update()
            self._hint_counter.update()
        except Exception:  # noqa: BLE001
            pass
        self._update_send_btn(False)
        self.on_send(text)

    def _handle_stop(self, _e: ft.ControlEvent | None) -> None:
        if self._is_loading and self.on_stop is not None:
            self.on_stop()

    def set_loading(self, loading: bool, *, stoppable: bool = True) -> None:
        self._is_loading = loading
        self._field.disabled = loading
        self._chat_mode_btn.disabled = loading
        self._task_btn.disabled = loading
        self._web_btn.disabled = loading
        if loading:
            if self.on_stop is not None and stoppable:
                self._send_btn.icon = ft.Icons.STOP_CIRCLE_ROUNDED
                self._send_btn.tooltip = "停止生成"
                self._send_btn.disabled = False
                self._send_btn.bgcolor = c.ERROR
                self._send_btn.icon_color = c.ON_PRIMARY
                self._send_btn.on_click = self._handle_stop
            else:
                self._send_btn.icon = ft.ProgressRing(
                    color=c.PRIMARY, width=18, height=18, stroke_width=2)
                self._send_btn.disabled = True
                self._send_btn.bgcolor = c.SURFACE_SECONDARY
        else:
            self._send_btn.icon = ft.Icons.ARROW_UPWARD_ROUNDED
            self._send_btn.tooltip = "发送"
            self._send_btn.on_click = self._handle_send
            self._send_btn.icon_color = c.TEXT_MUTED
            self._update_send_btn(bool((self._field.value or "").strip()))
        for ctrl in (self._send_btn, self._field, self._mode_segment, self._web_btn):
            try:
                ctrl.update()
            except Exception:  # noqa: BLE001
                pass

    def reveal(self) -> None:
        self.opacity = 1
        self.update()

    def draft(self) -> str:
        return self._field.value or ""

    def set_draft(self, text: str) -> None:
        self._field.value = text or ""
        self._hint_counter.value = f"{len(self._field.value)}/{layout.INPUT_MAX_LENGTH}"
        self._update_send_btn(bool(self._field.value.strip()))
        try:
            self._field.update()
        except Exception:  # noqa: BLE001
            pass

    def focus(self) -> None:
        import asyncio

        try:
            result = self._field.focus()
        except Exception:  # noqa: BLE001
            return
        if asyncio.iscoroutine(result):
            page = getattr(self._field, "page", None)
            if page is not None:
                try:
                    page.run_task(lambda: result)
                    return
                except Exception:  # noqa: BLE001
                    pass
            result.close()
