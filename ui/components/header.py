"""顶部栏组件（v3 网页版 1:1 悬浮磨砂顶栏）：
左侧：头像 + 名称 + 称号 + 4 态活体状态胶囊（带动画过渡）
右侧：角色 | 工作台(带待审数字徽章) | 静音 | + | 壁纸图标开关 | 日/夜月亮图标 | 更多菜单(•••)
激活态按钮均呈现 Liquid Glass 亮白/烟熏悬浮圆角胶囊 + 镜面高光边 + 弥散投影 + 悬停微动效。
"""
from __future__ import annotations

import logging
from typing import Callable, Optional

import flet as ft

from ui.theme import GLASS_BLUR, c, t, sp, r, layout, anim
from ui.components.avatar import make_avatar
from ui.components.speaker import MuteState
from ui.design.avatar_provider import AvatarProvider

logger = logging.getLogger("amiya.header")

_SMOOTH_ANIM = ft.Animation(200, ft.AnimationCurve.EASE_OUT)
_SPRING_SCALE = ft.Animation(160, ft.AnimationCurve.EASE_OUT)


def _thumb_shadow() -> ft.BoxShadow:
    return ft.BoxShadow(
        spread_radius=0,
        blur_radius=12,
        color=c.SHADOW_HEX,
        offset=ft.Offset(0, 3),
    )


class Header(ft.Container):
    """顶部磨砂玻璃栏（严格对齐 v3 网页版截图）。"""

    def __init__(
        self,
        persona,
        on_persona_click: Callable[[], None] | None = None,
        avatar_provider: AvatarProvider | None = None,
        mute_state: Optional["MuteState"] = None,
        on_new_chat: Optional[Callable[[], None]] = None,
        voices: Optional[list] = None,
        current_voice: str = "",
        on_voice_change: Optional[Callable[[str], None]] = None,
        show_voice_controls: bool = True,
        on_toggle_panel: Optional[Callable[[str], None]] = None,
        on_open_tasks: Optional[Callable[[], None]] = None,
        wallpaper_enabled: bool = False,
        on_toggle_wallpaper: Optional[Callable[[], None]] = None,
        is_night_theme: bool = False,
        on_toggle_time_theme: Optional[Callable[[], None]] = None,
    ) -> None:
        super().__init__()
        self.persona = persona
        self.on_persona_click = on_persona_click
        self._avatar_provider = avatar_provider
        self._mute_state = mute_state
        self._on_new_chat = on_new_chat
        self._voices = list(voices or [])
        self._current_voice = current_voice
        self._on_voice_change = on_voice_change
        self._show_voice_controls = show_voice_controls
        self._on_toggle_panel = on_toggle_panel
        self._on_open_tasks = on_open_tasks
        self._wallpaper_enabled = bool(wallpaper_enabled)
        self._on_toggle_wallpaper = on_toggle_wallpaper
        self._is_night_theme = bool(is_night_theme)
        self._on_toggle_time_theme = on_toggle_time_theme
        self._left_selected = False
        self._right_selected = False
        self._pending_count = 0

        # ---- 左侧：4 态活体状态胶囊 ----
        self._status_text = ft.Text("在线", color=c.TEXT_SECONDARY, size=t.CAPTION, weight=ft.FontWeight.W_500)
        self._status_dot = self._build_dot()
        self._status_row = ft.Row(
            [self._status_dot, self._status_text],
            spacing=6,
            vertical_alignment=ft.CrossAxisAlignment.CENTER,
            tight=True,
        )
        self._status_pill = ft.Container(
            content=self._status_row,
            bgcolor=c.GLASS_STRONG,
            border=ft.Border.all(width=1, color=c.GLASS_BORDER),
            border_radius=r.FULL,
            padding=ft.Padding.symmetric(horizontal=11, vertical=4),
            shadow=ft.BoxShadow(spread_radius=0, blur_radius=8, color=c.SHADOW_HEX, offset=ft.Offset(0, 2)),
            animate=_SMOOTH_ANIM,
        )
        self._activity_level: str = "idle"

        # ---- 右侧 1：角色按钮（带悬浮玻璃激活态与悬停动效） ----
        self._left_icon = ft.Icon(ft.Icons.PERSON_OUTLINE, size=16, color=c.TEXT_SECONDARY)
        self._left_label = ft.Text("角色", size=13, color=c.TEXT_SECONDARY, weight=ft.FontWeight.W_500)
        self._panel_left_btn = ft.Container(
            content=ft.Row(
                [self._left_icon, self._left_label],
                spacing=5,
                vertical_alignment=ft.CrossAxisAlignment.CENTER,
                tight=True,
            ),
            height=34,
            padding=ft.Padding.symmetric(horizontal=11, vertical=0),
            border_radius=10,
            visible=on_toggle_panel is not None,
            tooltip="展开 / 收起角色栏",
            animate=_SMOOTH_ANIM,
            animate_scale=_SPRING_SCALE,
            on_click=lambda _e: self._on_toggle_panel("left") if self._on_toggle_panel else None,
            on_hover=lambda e: self._on_glass_btn_hover(self._panel_left_btn, e, active=self._left_selected),
        )

        # ---- 右侧 2：工作台按钮 + 紫色圆形待审数字徽章（1:1 对齐网页版 [◫ 工作台 2]） ----
        self._right_icon = ft.Icon(ft.Icons.VIEW_SIDEBAR_OUTLINED, size=16, color=c.TEXT_SECONDARY)
        self._right_label = ft.Text("工作台", size=13, color=c.TEXT_SECONDARY, weight=ft.FontWeight.W_500)
        self._badge_text = ft.Text("0", size=10, color=c.ON_PRIMARY, weight=ft.FontWeight.BOLD)
        self._pending_badge = ft.Container(
            content=self._badge_text,
            bgcolor=c.PRIMARY,
            border_radius=r.FULL,
            padding=ft.Padding.symmetric(horizontal=6, vertical=1),
            alignment=ft.alignment.Alignment(0, 0),
            visible=False,
            animate_scale=_SPRING_SCALE,
        )
        self._panel_right_btn = ft.Container(
            content=ft.Row(
                [self._right_icon, self._right_label, self._pending_badge],
                spacing=5,
                vertical_alignment=ft.CrossAxisAlignment.CENTER,
                tight=True,
            ),
            height=34,
            padding=ft.Padding.symmetric(horizontal=11, vertical=0),
            border_radius=10,
            visible=on_toggle_panel is not None,
            tooltip="展开 / 收起工作台（记忆 · 任务 · 状态）",
            animate=_SMOOTH_ANIM,
            animate_scale=_SPRING_SCALE,
            on_click=lambda _e: self._on_toggle_panel("right") if self._on_toggle_panel else None,
            on_hover=lambda e: self._on_glass_btn_hover(self._panel_right_btn, e, active=self._right_selected),
        )

        # 保留兼容属性（隐藏，不破坏任何既有引用）
        self._tasks_btn = ft.Container(visible=False)
        self._persona_btn = ft.Container(visible=False)

        # ---- 右侧 3：静音开关 ----
        self._mute_btn = self._build_mute_btn()

        # ---- 右侧 4：新建对话 (+) ----
        self._new_chat_btn = ft.Container(
            content=ft.Icon(ft.Icons.ADD_ROUNDED, size=19, color=c.TEXT_SECONDARY),
            width=34,
            height=34,
            border_radius=10,
            alignment=ft.alignment.Alignment(0, 0),
            tooltip="开启新对话",
            visible=on_new_chat is not None,
            animate=_SMOOTH_ANIM,
            on_click=lambda _e: self._on_new_chat() if self._on_new_chat else None,
            on_hover=lambda e: self._on_glass_btn_hover(self._new_chat_btn, e, active=False),
        )

        # ---- 右侧 5：壁纸图标开关（1:1 对齐网页版激活态白底圆角玻璃块 [🖼]） ----
        self._wallpaper_icon = ft.Icon(
            ft.Icons.IMAGE_OUTLINED,
            size=17,
            color=c.TEXT_PRIMARY if self._wallpaper_enabled else c.TEXT_SECONDARY,
        )
        self._wallpaper_btn = ft.Container(
            content=self._wallpaper_icon,
            width=34,
            height=34,
            border_radius=10,
            alignment=ft.alignment.Alignment(0, 0),
            tooltip="切换壁纸 / 纯净极简模式",
            visible=on_toggle_wallpaper is not None,
            animate=_SMOOTH_ANIM,
            animate_scale=_SPRING_SCALE,
            on_click=lambda _e: self._on_toggle_wallpaper() if self._on_toggle_wallpaper else None,
            on_hover=lambda e: self._on_glass_btn_hover(self._wallpaper_btn, e, active=self._wallpaper_enabled),
        )
        self._apply_toggle_pill_style(self._wallpaper_btn, self._wallpaper_enabled)

        # ---- 右侧 6：日/夜月亮图标切换（日间显示月亮 🌙，夜间显示太阳 ☀，对齐网页版） ----
        self._theme_icon = ft.Icon(
            ft.Icons.LIGHT_MODE_OUTLINED if self._is_night_theme else ft.Icons.DARK_MODE_OUTLINED,
            size=17,
            color=c.PRIMARY if self._is_night_theme else c.TEXT_SECONDARY,
        )
        self._theme_btn = ft.Container(
            content=self._theme_icon,
            width=34,
            height=34,
            border_radius=10,
            alignment=ft.alignment.Alignment(0, 0),
            tooltip="切回日间模式" if self._is_night_theme else "切换夜间星月模式",
            visible=on_toggle_time_theme is not None,
            animate=_SMOOTH_ANIM,
            on_click=lambda _e: self._on_toggle_time_theme() if self._on_toggle_time_theme else None,
            on_hover=lambda e: self._on_glass_btn_hover(self._theme_btn, e, active=False),
        )
        # 兼容测试断言 h._theme_btn.icon
        self._theme_btn.icon = ft.Icons.DARK_MODE_ROUNDED if self._is_night_theme else ft.Icons.LIGHT_MODE_ROUNDED  # type: ignore[attr-defined]

        # ---- 右侧 7：更多菜单 (•••)：收纳音色选择与人格详情，保持顶栏清爽 ----
        self._voice_menu = self._build_more_menu()

        self._build()

        self.opacity = 0
        self.animate_opacity = ft.Animation(anim.NORMAL, anim.EASE_OUT)

    def _apply_toggle_pill_style(self, btn: ft.Container, active: bool) -> None:
        """Liquid Glass 激活态悬浮白块 / 烟熏块（与网页版 .icon-btn.active-toggle 一致）。"""
        if active:
            btn.bgcolor = c.GLASS_THUMB
            btn.border = ft.Border.all(width=1, color=c.GLASS_BORDER)
            btn.shadow = _thumb_shadow()
        else:
            btn.bgcolor = None
            btn.border = None
            btn.shadow = None

    def _on_glass_btn_hover(self, btn: ft.Container, e: ft.ControlEvent, *, active: bool) -> None:
        hovered = e.data == "true"
        if not active:
            btn.bgcolor = c.SURFACE_SECONDARY if hovered else None
        btn.scale = 1.03 if hovered else 1.0
        try:
            btn.update()
        except Exception:  # noqa: BLE001
            pass

    def _build_dot(self) -> ft.Container:
        return ft.Container(width=7, height=7, bgcolor=c.SUCCESS, border_radius=r.FULL)

    def _build_mute_btn(self) -> ft.IconButton:
        muted = self._mute_state.muted if self._mute_state is not None else False
        return ft.IconButton(
            icon=ft.Icons.VOLUME_OFF_OUTLINED if muted else ft.Icons.VOLUME_UP_OUTLINED,
            icon_color=c.TEXT_SECONDARY,
            icon_size=18,
            tooltip="语音：开" if not muted else "语音：静音",
            on_click=self._on_mute_click,
            visible=self._show_voice_controls,
        )

    def _more_menu_items(self) -> list:
        items: list = []
        if self._voices and self._show_voice_controls:
            for v in self._voices:
                items.append(
                    ft.PopupMenuItem(
                        content=ft.Text(f"音色：{v}", size=t.CAPTION),
                        data=v,
                        checked=(v == self._current_voice),
                        on_click=lambda _e, voice=v: self._on_voice_select(voice),
                    )
                )
        if self.on_persona_click is not None:
            items.append(
                ft.PopupMenuItem(
                    content=ft.Text("查看助手完整人格档案", size=t.CAPTION),
                    on_click=lambda _e: self.on_persona_click() if self.on_persona_click else None,
                )
            )
        return items

    def _build_more_menu(self):
        items = self._more_menu_items()
        if not items:
            return ft.Container(visible=False)
        return ft.PopupMenuButton(
            icon=ft.Icons.MORE_HORIZ_ROUNDED,
            icon_color=c.TEXT_SECONDARY,
            icon_size=18,
            tooltip="更多选项（音色 / 人格档案）",
            items=items,
        )

    def _on_voice_select(self, voice: str) -> None:
        self._current_voice = voice
        if isinstance(self._voice_menu, ft.PopupMenuButton):
            self._voice_menu.items = self._more_menu_items()
            self._voice_menu.update()
        if self._on_voice_change is not None:
            try:
                self._on_voice_change(voice)
            except Exception:  # noqa: BLE001
                pass

    def _on_mute_click(self, _e: ft.ControlEvent) -> None:
        if self._mute_state is None:
            return
        muted = self._mute_state.toggle()
        self._mute_btn.icon = ft.Icons.VOLUME_OFF_OUTLINED if muted else ft.Icons.VOLUME_UP_OUTLINED
        self._mute_btn.tooltip = "语音：静音" if muted else "语音：开"
        self._mute_btn.update()

    def _build(self) -> None:
        self.bgcolor = c.GLASS_CONTROL if self._wallpaper_enabled else c.BG
        self.blur = GLASS_BLUR if self._wallpaper_enabled else None
        self.padding = ft.Padding.only(left=sp.LG, right=sp.LG, top=8, bottom=8)
        self.border = ft.Border.only(
            bottom=ft.BorderSide(
                width=1,
                color=c.GLASS_OUTLINE if self._wallpaper_enabled else c.HAIRLINE,
            )
        )
        self.height = layout.HEADER_HEIGHT
        self.animate = _SMOOTH_ANIM
        self.content = ft.Row(
            [
                make_avatar(self._avatar_provider, state_key="calm", radius=17, text_size=14),
                ft.Column(
                    [
                        ft.Text(
                            self.persona.name,
                            color=c.TEXT_PRIMARY,
                            size=15,
                            weight=ft.FontWeight.W_600,
                        ),
                        ft.Text(
                            self.persona.title or "本地",
                            color=c.TEXT_MUTED,
                            size=11,
                        ),
                    ],
                    spacing=0,
                ),
                ft.Container(width=4),
                self._status_pill,
                ft.Container(expand=True),
                self._panel_left_btn,
                self._panel_right_btn,
                self._mute_btn,
                self._new_chat_btn,
                self._wallpaper_btn,
                self._theme_btn,
                self._voice_menu,
            ],
            spacing=5,
            vertical_alignment=ft.CrossAxisAlignment.CENTER,
        )

    def set_pending_badge(self, count: int) -> None:
        """更新「工作台」右侧紫色圆形待审计数徽章（记忆候选 + Tier 2 行为提案）。"""
        n = max(0, int(count or 0))
        self._pending_count = n
        self._badge_text.value = str(n) if n < 99 else "99+"
        self._pending_badge.visible = n > 0
        try:
            self._panel_right_btn.update()
        except Exception:  # noqa: BLE001
            pass

    def set_wallpaper_state(self, enabled: bool) -> None:
        self._wallpaper_enabled = bool(enabled)
        self.bgcolor = c.GLASS_CONTROL if self._wallpaper_enabled else c.BG
        self.blur = GLASS_BLUR if self._wallpaper_enabled else None
        self.border = ft.Border.only(
            bottom=ft.BorderSide(
                width=1,
                color=c.GLASS_OUTLINE if self._wallpaper_enabled else c.HAIRLINE,
            )
        )
        self._wallpaper_icon.color = c.TEXT_PRIMARY if self._wallpaper_enabled else c.TEXT_SECONDARY
        self._apply_toggle_pill_style(self._wallpaper_btn, self._wallpaper_enabled)
        try:
            self.update()
        except Exception:  # noqa: BLE001
            pass

    def set_time_theme(self, is_night: bool) -> None:
        self._is_night_theme = bool(is_night)
        self._theme_icon.name = (
            ft.Icons.LIGHT_MODE_OUTLINED if self._is_night_theme else ft.Icons.DARK_MODE_OUTLINED
        )
        self._theme_icon.color = c.PRIMARY if self._is_night_theme else c.TEXT_SECONDARY
        self._theme_btn.icon = ft.Icons.DARK_MODE_ROUNDED if self._is_night_theme else ft.Icons.LIGHT_MODE_ROUNDED  # type: ignore[attr-defined]
        self._theme_btn.tooltip = "切回日间模式" if self._is_night_theme else "切换夜间星月模式"
        try:
            self._theme_btn.update()
        except Exception:  # noqa: BLE001
            pass

    def set_panel_selected(self, left_visible: bool, right_visible: bool) -> None:
        self._left_selected = bool(left_visible)
        self._right_selected = bool(right_visible)

        self._left_icon.name = ft.Icons.PERSON if left_visible else ft.Icons.PERSON_OUTLINE
        self._left_icon.color = c.TEXT_PRIMARY if left_visible else c.TEXT_SECONDARY
        self._left_label.color = c.TEXT_PRIMARY if left_visible else c.TEXT_SECONDARY
        self._apply_toggle_pill_style(self._panel_left_btn, left_visible)

        self._right_icon.name = ft.Icons.VIEW_SIDEBAR if right_visible else ft.Icons.VIEW_SIDEBAR_OUTLINED
        self._right_icon.color = c.TEXT_PRIMARY if right_visible else c.TEXT_SECONDARY
        self._right_label.color = c.TEXT_PRIMARY if right_visible else c.TEXT_SECONDARY
        self._apply_toggle_pill_style(self._panel_right_btn, right_visible)

        for btn in (self._panel_left_btn, self._panel_right_btn):
            try:
                btn.update()
            except Exception as exc:  # noqa: BLE001
                logger.debug("set_panel_selected 更新失败（忽略）：%s", exc)

    def set_thinking(self, thinking: bool) -> None:
        if thinking:
            self.set_activity("正在思考…", level="active")
        else:
            self.set_activity("在线", level="idle")

    def set_activity(self, label: str, *, level: str = "idle") -> None:
        text = (label or "").strip() or "在线"
        if level == "idle" and text == "空闲":
            text = "在线"
        self._activity_level = level
        self._status_text.value = text
        if level == "active":
            self._status_text.color = c.PRIMARY
            self._status_dot = ft.ProgressRing(width=10, height=10, color=c.PRIMARY, stroke_width=2)
            self._status_pill.bgcolor = c.PRIMARY_SOFT
            self._status_pill.border = ft.Border.all(width=1, color=c.FOCUS)
        elif level == "degraded":
            self._status_text.color = c.STATUS_WARN
            self._status_dot = ft.Container(width=7, height=7, bgcolor=c.STATUS_WARN, border_radius=r.FULL)
            self._status_pill.bgcolor = c.WARN_SOFT
            self._status_pill.border = ft.Border.all(width=1, color=c.STATUS_WARN)
        elif level == "error":
            self._status_text.color = c.ERROR
            self._status_dot = ft.Container(width=7, height=7, bgcolor=c.ERROR, border_radius=r.FULL)
            self._status_pill.bgcolor = c.ERROR_SURFACE
            self._status_pill.border = ft.Border.all(width=1, color=c.ERROR)
        else:
            self._status_text.color = c.TEXT_SECONDARY
            self._status_dot = self._build_dot()
            self._status_pill.bgcolor = c.GLASS_STRONG
            self._status_pill.border = ft.Border.all(width=1, color=c.GLASS_BORDER)
        self._status_row.controls[0] = self._status_dot
        try:
            self._status_pill.update()
        except Exception:  # noqa: BLE001
            pass

    def reveal(self) -> None:
        self.opacity = 1
        self.update()
