"""日期导航条（v3 1-to-1 居中悬浮磨砂胶囊）：按天浏览历史对话。"""
from __future__ import annotations

from datetime import datetime
from typing import Callable, List, Optional

import flet as ft

from ui.theme import GLASS_BLUR, c, sp, r

_WEEKDAY_ZH = "一二三四五六日"


def format_day(day: str) -> str:
    """"2026-08-16" → "2026年8月16日 · 周日"。非法输入原样返回。"""
    try:
        d = datetime.strptime(day, "%Y-%m-%d")
    except ValueError:
        return day
    return f"{d.year}年{d.month}月{d.day}日 · 周{_WEEKDAY_ZH[d.weekday()]}"


def format_day_compact(day: str) -> str:
    """紧凑格式："2026-08-16" → "9月6日 · 周日"。"""
    try:
        d = datetime.strptime(day, "%Y-%m-%d")
    except ValueError:
        return day
    return f"{d.month}月{d.day}日 · 周{_WEEKDAY_ZH[d.weekday()]}"


COMPACT_WIDTH = 480


class DateNav(ft.Container):
    """居中悬浮小胶囊日期导航（对齐 v3 网页原型，不再铺满整行）。"""

    def __init__(
        self,
        on_day_change: Callable[[str], None],
        today: str,
        wallpaper_mode: bool = False,
    ) -> None:
        super().__init__()
        self._on_day_change = on_day_change
        self._today = today
        self._current = today
        self._days: List[str] = [today]
        self._narrow = False
        self._wallpaper_mode = bool(wallpaper_mode)

        self._dropdown = ft.Dropdown(
            options=self._build_options(),
            value=today,
            on_select=self._on_dropdown_change,
            dense=True,
            border=ft.InputBorder.NONE,
            text_size=12,
            color=c.TEXT_PRIMARY,
            text_style=ft.TextStyle(color=c.TEXT_PRIMARY, size=12, weight=ft.FontWeight.W_500),
            content_padding=ft.Padding.only(left=4, right=4, top=2, bottom=2),
            width=152,
            tooltip=format_day(today),
        )
        self._prev_btn = ft.IconButton(
            icon=ft.Icons.CHEVRON_LEFT_ROUNDED,
            icon_size=16,
            icon_color=c.TEXT_SECONDARY,
            width=28,
            height=28,
            tooltip="上一天（有记录的）",
            on_click=self._on_prev,
        )
        self._next_btn = ft.IconButton(
            icon=ft.Icons.CHEVRON_RIGHT_ROUNDED,
            icon_size=16,
            icon_color=c.TEXT_SECONDARY,
            width=28,
            height=28,
            tooltip="下一天（有记录的）",
            on_click=self._on_next,
        )
        self._today_btn = ft.TextButton(
            "回到今天",
            icon=ft.Icons.EVENT_AVAILABLE_ROUNDED,
            on_click=self._on_today_click,
            visible=False,
            style=ft.ButtonStyle(
                shape=ft.RoundedRectangleBorder(radius=r.FULL),
                bgcolor=c.PRIMARY_SOFT,
                color=c.PRIMARY,
                padding=ft.Padding.symmetric(horizontal=10, vertical=4),
            ),
        )
        self._today_btn_icon = ft.IconButton(
            icon=ft.Icons.EVENT_AVAILABLE_ROUNDED,
            icon_size=16,
            icon_color=c.PRIMARY,
            tooltip="回到今天",
            on_click=self._on_today_click,
            visible=False,
        )

        self._pill = ft.Container(
            content=ft.Row(
                [
                    self._prev_btn,
                    self._dropdown,
                    self._next_btn,
                ],
                spacing=0,
                vertical_alignment=ft.CrossAxisAlignment.CENTER,
                tight=True,
            ),
            border_radius=r.FULL,
            padding=ft.Padding.symmetric(horizontal=6, vertical=2),
        )
        self._apply_surface_style()
        self.padding = ft.Padding.only(top=sp.SM, bottom=sp.XS)
        self.content = ft.Row(
            [self._pill, self._today_btn, self._today_btn_icon],
            alignment=ft.MainAxisAlignment.CENTER,
            vertical_alignment=ft.CrossAxisAlignment.CENTER,
            spacing=sp.SM,
        )
        self._sync_buttons()

    def _apply_surface_style(self) -> None:
        self.bgcolor = "transparent"
        self.border = None
        if self._wallpaper_mode:
            self._pill.bgcolor = c.GLASS_STRONG
            self._pill.blur = GLASS_BLUR
            self._pill.border = ft.Border.all(width=1, color=c.GLASS_BORDER)
            self._pill.shadow = ft.BoxShadow(
                spread_radius=0,
                blur_radius=14,
                color=c.SHADOW_HEX,
                offset=ft.Offset(0, 4),
            )
        else:
            self._pill.bgcolor = c.SURFACE
            self._pill.blur = None
            self._pill.border = ft.Border.all(width=1, color=c.BORDER)
            self._pill.shadow = ft.BoxShadow(
                spread_radius=0,
                blur_radius=8,
                color=c.SHADOW_HEX,
                offset=ft.Offset(0, 2),
            )

    def set_wallpaper_mode(self, enabled: bool) -> None:
        self._wallpaper_mode = bool(enabled)
        self._apply_surface_style()
        try:
            self.update()
        except Exception:  # noqa: BLE001
            pass

    def set_width(self, width: float) -> None:
        try:
            width = float(width or 0)
        except (TypeError, ValueError):
            return
        narrow = 0 < width < COMPACT_WIDTH
        if narrow == self._narrow:
            return
        self._narrow = narrow
        self._sync_buttons()

    def set_days(self, days: List[str]) -> None:
        self._days = list(days)
        if self._today not in self._days:
            self._days = [self._today] + self._days
        self._dropdown.options = self._build_options()
        self._dropdown.value = self._current if self._current in self._days else self._today
        self._current = self._dropdown.value
        try:
            self._dropdown.update()
        except Exception:  # noqa: BLE001
            pass
        self._sync_buttons()

    def set_today(self, today: str) -> None:
        self._today = today
        if today not in self._days:
            self.set_days(self._days)
        self._sync_buttons()

    def set_current(self, day: str) -> None:
        self._current = day
        self._dropdown.value = day if day in self._days else self._today
        try:
            self._dropdown.update()
        except Exception:  # noqa: BLE001
            pass
        self._sync_buttons()

    def _build_options(self) -> List[ft.dropdown.Option]:
        return [
            ft.dropdown.Option(
                key=d,
                text=format_day_compact(d) + ("（今天）" if d == self._today else ""),
            )
            for d in self._days
        ]

    def _sync_buttons(self) -> None:
        try:
            idx = self._days.index(self._current)
        except ValueError:
            idx = self._days.index(self._today) if self._today in self._days else 0
            self._current = self._days[idx]
        self._prev_btn.disabled = idx >= len(self._days) - 1
        self._next_btn.disabled = idx <= 0
        show_today = self._current != self._today
        self._today_btn.visible = show_today and not self._narrow
        self._today_btn_icon.visible = show_today and self._narrow
        self._dropdown.tooltip = format_day(self._current)
        for btn in (self._prev_btn, self._next_btn, self._today_btn, self._today_btn_icon):
            try:
                btn.update()
            except Exception:  # noqa: BLE001
                pass

    def _emit(self, day: Optional[str]) -> None:
        if not day or day == self._current:
            return
        self.set_current(day)
        self._on_day_change(day)

    def _on_dropdown_change(self, e: ft.ControlEvent) -> None:
        self._emit(getattr(e, "control", None) and e.control.value or None)

    def _on_prev(self, _e: ft.ControlEvent) -> None:
        try:
            idx = self._days.index(self._current)
        except ValueError:
            return
        self._emit(self._days[idx + 1] if idx + 1 < len(self._days) else None)

    def _on_next(self, _e: ft.ControlEvent) -> None:
        try:
            idx = self._days.index(self._current)
        except ValueError:
            return
        self._emit(self._days[idx - 1] if idx - 1 >= 0 else None)

    def _on_today_click(self, _e: ft.ControlEvent) -> None:
        self._emit(self._today)
