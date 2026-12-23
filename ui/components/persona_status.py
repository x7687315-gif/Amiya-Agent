"""左栏：角色抽屉（v3 1-to-1 对齐网页版 4 张独立白玻璃卡片 + 4 项外观与壁纸）。

视觉结构严格对齐网页版：
- 顶部：助手头像 + 名称 + 副标题
- 卡片 1：实时活动（绿点 + 在线待命 / 实时运行态）
- 卡片 2：当前心境（平静 · 专注陪伴中 / 实时情绪）
- 卡片 3：最近一条记忆（最新已确认记忆）
- 卡片 4：外观与壁纸（2x2 仅 4 项：白昼雏菊 / 暗夜星月 / 暖白极简 / 深炭纯色）

保留既有公开方法与测试属性（set_state / set_trust / set_companionship_minutes /
set_recent_memories / set_activity 以及仅在单测显式传入 skins 时的兼容开关）。
"""
from __future__ import annotations

from typing import Callable, Dict, List, Optional

import flet as ft

from ui.theme import c, t, sp, r, layout, EMOTIONS, DEFAULT_EMOTION
from ui.components.avatar import make_avatar
from ui.design.avatar_provider import AvatarProvider
from ui.design.skin import Skin

_SMOOTH_ANIM = ft.Animation(200, ft.AnimationCurve.EASE_OUT_CUBIC)
_SCALE_ANIM = ft.Animation(150, ft.AnimationCurve.EASE_OUT_CUBIC)

_APPEARANCE_OPTIONS = [
    ("day_daisy", "白昼雏菊", False, True),
    ("night_moon", "暗夜星月", True, True),
    ("day_minimal", "暖白极简", False, False),
    ("night_minimal", "深炭纯色", True, False),
]


def _card_shadow() -> ft.BoxShadow:
    return ft.BoxShadow(
        spread_radius=0,
        blur_radius=12,
        color=c.SHADOW_HEX,
        offset=ft.Offset(0, 3),
    )


class PersonaStatusPanel(ft.Container):
    """左侧「角色」抽屉（v3 1-to-1 独立圆角白玻璃卡片）。"""

    def __init__(
        self,
        persona,
        avatar_provider: AvatarProvider | None = None,
        skins: Optional[List[Skin]] = None,
        ui_skin: str = "auto",
        current_skin_id: str = "starry",
        on_skin_selected: Optional[Callable[[str], None]] = None,
        wallpaper_enabled: bool = True,
        is_night_theme: bool = False,
        on_appearance_select: Optional[Callable[[bool, bool], None]] = None,
    ) -> None:
        super().__init__()
        self.persona = persona
        self._avatar_provider = avatar_provider
        self._skins = list(skins) if skins else []
        self._ui_skin = ui_skin or "auto"
        self._current_skin_id = current_skin_id
        self._on_skin_selected = on_skin_selected
        self._wallpaper_enabled = bool(wallpaper_enabled)
        self._is_night_theme = bool(is_night_theme)
        self._on_appearance_select = on_appearance_select

        # 兼容既有 test_skin_manager 单测的属性（真实运行态不传 skins，界面零旧皮肤）
        self._skin_toggle_btn: Optional[ft.Control] = None
        self._skin_panel: Optional[ft.Control] = None
        self._skin_status: Optional[ft.Text] = None
        self._auto_switch: Optional[ft.Switch] = None
        self._thumb_by_id: Dict[str, ft.Container] = {}

        self._appearance_btns: Dict[str, ft.Container] = {}
        self._state_key = DEFAULT_EMOTION

        # 兼容单测隐藏属性
        self._trust: Optional[int] = None
        self._companionship_minutes = 0
        self._recent: List[str] = []
        self._activity_level = "idle"

        self._activity_dot = ft.Container(width=7, height=7, border_radius=r.FULL, bgcolor=c.STATUS_OK)
        self._activity_label = ft.Text(
            "在线待命",
            color=c.TEXT_PRIMARY,
            size=t.CAPTION,
            weight=ft.FontWeight.W_500,
            overflow=ft.TextOverflow.ELLIPSIS,
            max_lines=1,
            expand=True,
        )
        self._state_emoji = ft.Text("", size=15)
        self._state_label = ft.Text(
            "平静 · 专注陪伴中",
            color=c.TEXT_PRIMARY,
            size=t.CAPTION,
            weight=ft.FontWeight.W_500,
        )
        self._state_dot = ft.Container(width=7, height=7, border_radius=r.FULL, bgcolor=c.STATE_CALM)
        self._trust_bar = ft.ProgressBar(value=0.0, color=c.TRUST_HIGH, bgcolor=c.TRUST_LOW, height=6)
        self._trust_label = ft.Text("—", color=c.TEXT_SECONDARY, size=t.TINY)
        self._companionship_label = ft.Text("已经陪伴 0 分钟", color=c.TEXT_SECONDARY, size=t.CAPTION)
        self._recent_col = ft.Column(spacing=4)

        self._build()
        self.set_state(self._state_key)

    def _glass_card(self, title: str, body: ft.Control) -> ft.Container:
        return ft.Container(
            content=ft.Column(
                [
                    ft.Text(title, color=c.TEXT_MUTED, size=11, weight=ft.FontWeight.W_500),
                    body,
                ],
                spacing=8,
            ),
            bgcolor=c.GLASS_THUMB,
            border=ft.Border.all(width=1, color=c.GLASS_BORDER),
            border_radius=16,
            padding=ft.Padding.symmetric(horizontal=14, vertical=12),
            shadow=_card_shadow(),
            animate=_SMOOTH_ANIM,
        )

    def _current_appearance_key(self) -> str:
        if self._is_night_theme and self._wallpaper_enabled:
            return "night_moon"
        if not self._is_night_theme and self._wallpaper_enabled:
            return "day_daisy"
        if self._is_night_theme and not self._wallpaper_enabled:
            return "night_minimal"
        return "day_minimal"

    def _build_appearance_card(self) -> ft.Container:
        active_key = self._current_appearance_key()
        row1: list[ft.Control] = []
        row2: list[ft.Control] = []

        for idx, (key, label, is_night, wall_on) in enumerate(_APPEARANCE_OPTIONS):
            selected = key == active_key
            lbl = ft.Text(
                label,
                size=12,
                weight=ft.FontWeight.W_600 if selected else ft.FontWeight.W_500,
                color=c.PRIMARY if selected else c.TEXT_SECONDARY,
                text_align=ft.TextAlign.CENTER,
            )
            btn = ft.Container(
                content=lbl,
                bgcolor=c.PRIMARY_SOFT if selected else c.SURFACE_SECONDARY,
                border=ft.Border.all(width=1, color=c.PRIMARY if selected else "transparent"),
                border_radius=10,
                padding=ft.Padding.symmetric(horizontal=10, vertical=8),
                expand=True,
                scale=1.0,
                animate=_SMOOTH_ANIM,
                animate_scale=_SCALE_ANIM,
                on_click=lambda _e, n=is_night, w=wall_on: self._select_appearance(n, w),
            )
            btn.on_hover = lambda e, b=btn, k=key: self._on_pill_hover(b, e, k == self._current_appearance_key())
            self._appearance_btns[key] = btn
            if idx < 2:
                row1.append(btn)
            else:
                row2.append(btn)

        grid = ft.Column(
            [
                ft.Row(row1, spacing=8),
                ft.Row(row2, spacing=8),
            ],
            spacing=8,
        )
        return self._glass_card("外观与壁纸", grid)

    def _on_pill_hover(self, btn: ft.Container, e: ft.ControlEvent, selected: bool) -> None:
        hovered = e.data == "true"
        btn.scale = 1.03 if hovered else 1.0
        if not selected:
            btn.bgcolor = c.HOVER_SURFACE if hovered else c.SURFACE_SECONDARY
        try:
            btn.update()
        except Exception:  # noqa: BLE001
            pass

    def _select_appearance(self, is_night: bool, wallpaper_enabled: bool) -> None:
        self._is_night_theme = bool(is_night)
        self._wallpaper_enabled = bool(wallpaper_enabled)
        self._refresh_appearance_pills()
        if self._on_appearance_select is not None:
            self._on_appearance_select(self._is_night_theme, self._wallpaper_enabled)

    def _refresh_appearance_pills(self) -> None:
        active_key = self._current_appearance_key()
        for key, btn in self._appearance_btns.items():
            selected = key == active_key
            btn.bgcolor = c.PRIMARY_SOFT if selected else c.SURFACE_SECONDARY
            btn.border = ft.Border.all(width=1, color=c.PRIMARY if selected else "transparent")
            if isinstance(btn.content, ft.Text):
                btn.content.color = c.PRIMARY if selected else c.TEXT_SECONDARY
                btn.content.weight = ft.FontWeight.W_600 if selected else ft.FontWeight.W_500
        self._safe_update()

    def _build(self) -> None:
        self.width = layout.LEFT_COL_WIDTH
        self.bgcolor = c.GLASS_SIDEBAR
        self.border = ft.Border.only(right=ft.BorderSide(width=1, color=c.GLASS_OUTLINE))
        self.padding = ft.Padding.only(left=14, right=14, top=16, bottom=16)
        self.clip_behavior = ft.ClipBehavior.HARD_EDGE
        self.offset = ft.Offset(0, 0)
        self.animate = ft.Animation(260, ft.AnimationCurve.EASE_OUT_CUBIC)
        self.animate_offset = ft.Animation(260, ft.AnimationCurve.EASE_OUT_CUBIC)
        self.animate_opacity = ft.Animation(220, ft.AnimationCurve.EASE_OUT)

        identity = ft.Container(
            content=ft.Row(
                [
                    make_avatar(self._avatar_provider, state_key="calm", radius=22, text_size=16),
                    ft.Column(
                        [
                            ft.Text(
                                self.persona.name,
                                color=c.TEXT_PRIMARY,
                                size=15,
                                weight=ft.FontWeight.W_600,
                                overflow=ft.TextOverflow.ELLIPSIS,
                                max_lines=1,
                            ),
                            ft.Text(
                                self.persona.title or "本地",
                                color=c.TEXT_MUTED,
                                size=11,
                                overflow=ft.TextOverflow.ELLIPSIS,
                                max_lines=1,
                            ),
                        ],
                        spacing=2,
                        expand=True,
                    ),
                ],
                spacing=12,
                vertical_alignment=ft.CrossAxisAlignment.CENTER,
            ),
            padding=ft.Padding.only(left=2, right=2, bottom=6),
        )

        # 卡片 1：实时活动
        activity_card = self._glass_card(
            "实时活动",
            ft.Row(
                [self._activity_dot, self._activity_label],
                spacing=8,
                vertical_alignment=ft.CrossAxisAlignment.CENTER,
            ),
        )

        # 卡片 2：当前心境
        mood_card = self._glass_card(
            "当前心境",
            ft.Row(
                [self._state_dot, self._state_label],
                spacing=8,
                vertical_alignment=ft.CrossAxisAlignment.CENTER,
            ),
        )

        # 卡片 3：最近一条记忆
        self._render_recent()
        recent_card = self._glass_card("最近一条记忆", self._recent_col)

        # 卡片 4：外观与壁纸（固定 4 项：白昼雏菊 / 暗夜星月 / 暖白极简 / 深炭纯色）
        appearance_card = self._build_appearance_card()

        column_items: list[ft.Control] = [
            identity,
            activity_card,
            mood_card,
            recent_card,
            appearance_card,
        ]

        # 仅在单测显式传入旧 skins 列表时保留兼容属性，真实运行态绝不渲染旧 6 皮肤
        if self._skins:
            self._skin_panel = self._build_skin_panel()
            column_items.append(self._skin_panel)

        self.content = ft.Column(
            column_items,
            spacing=12,
            scroll=ft.ScrollMode.AUTO,
            expand=True,
        )

    def _render_recent(self) -> None:
        if not self._recent:
            self._recent_col.controls = [
                ft.Text("暂无近期确认记忆", color=c.TEXT_MUTED, size=12)
            ]
            return
        latest = self._recent[0]
        self._recent_col.controls = [
            ft.Text(
                latest,
                color=c.TEXT_PRIMARY,
                size=12,
                max_lines=3,
                overflow=ft.TextOverflow.ELLIPSIS,
            )
        ]

    # ----- 公开状态更新接口 -----
    def set_state(self, state_key: str) -> None:
        state = EMOTIONS.get(state_key) or EMOTIONS[DEFAULT_EMOTION]
        self._state_key = state.key
        self._state_emoji.value = state.emoji
        self._state_label.value = f"{state.label} · 专注陪伴中" if state.key == "calm" else state.label
        self._state_dot.bgcolor = state.color
        self._safe_update()

    def set_activity(self, label: str, *, level: str = "idle") -> None:
        self._activity_level = level
        text = (label or "").strip() or "在线待命"
        if level == "idle" and text == "空闲":
            text = "在线待命"
        self._activity_label.value = text
        if level == "active":
            self._activity_dot.bgcolor = c.STATE_THINKING
            self._activity_label.color = c.PRIMARY
        elif level == "degraded":
            self._activity_dot.bgcolor = c.STATUS_WARN
            self._activity_label.color = c.STATUS_WARN
        elif level == "error":
            self._activity_dot.bgcolor = c.ERROR
            self._activity_label.color = c.ERROR
        else:
            self._activity_dot.bgcolor = c.STATUS_OK
            self._activity_label.color = c.TEXT_PRIMARY
        self._safe_update()

    def set_trust(self, value: int) -> None:
        v = max(0, min(100, int(value)))
        self._trust = v
        self._trust_bar.value = v / 100.0
        self._trust_label.value = f"{v}%"

    def set_companionship_minutes(self, minutes: int) -> None:
        self._companionship_minutes = max(0, int(minutes))
        self._companionship_label.value = f"已经陪伴 {self._companionship_minutes} 分钟"

    def set_recent_memories(self, items: List[str]) -> None:
        self._recent = list(items)
        self._render_recent()
        self._safe_update()

    # ----- 单测兼容：皮肤选择器（默认隐藏） -----
    def _build_skin_panel(self) -> ft.Container:
        self._skin_status = ft.Text("", color=c.TEXT_MUTED, size=t.TINY, visible=False)
        self._auto_switch = ft.Switch(
            label="跟随情绪",
            value=(self._ui_skin == "auto"),
            active_color=c.PRIMARY,
            on_change=self._on_auto_change,
        )
        grid_rows: list[ft.Control] = []
        row_items: list[ft.Control] = []
        for sk in self._skins:
            selected = sk.id == self._current_skin_id
            tile = ft.Container(
                content=ft.Text(sk.name, size=t.TINY, color=c.PRIMARY if selected else c.TEXT_PRIMARY, text_align=ft.TextAlign.CENTER),
                bgcolor=c.PRIMARY_SOFT if selected else c.GLASS_STRONG,
                border=ft.Border.all(width=1, color=c.PRIMARY if selected else c.HAIRLINE),
                border_radius=r.SM,
                padding=ft.Padding.symmetric(horizontal=8, vertical=6),
                expand=True,
                on_click=lambda _e, sid=sk.id: self._select_skin(sid),
            )
            self._thumb_by_id[sk.id] = tile
            row_items.append(tile)
            if len(row_items) == 2:
                grid_rows.append(ft.Row(row_items, spacing=6))
                row_items = []
        if row_items:
            grid_rows.append(ft.Row(row_items, spacing=6))

        return ft.Container(
            content=ft.Column([self._auto_switch, *grid_rows, self._skin_status], spacing=6),
            padding=ft.Padding.only(top=6),
            visible=False,
        )

    def _toggle_skin_panel(self) -> None:
        if self._skin_panel is None:
            return
        self._skin_panel.visible = not self._skin_panel.visible
        self._safe_update()

    def _on_auto_change(self, e: ft.ControlEvent) -> None:
        if e.control.value:
            self._select_skin("auto")
        else:
            self._select_skin(self._current_skin_id)

    def _select_skin(self, skin_id: str) -> None:
        self._ui_skin = skin_id
        if skin_id != "auto":
            self._current_skin_id = skin_id
        for sid, tile in self._thumb_by_id.items():
            sel = sid == self._current_skin_id
            tile.bgcolor = c.PRIMARY_SOFT if sel else c.GLASS_STRONG
            tile.border = ft.Border.all(width=1, color=c.PRIMARY if sel else c.HAIRLINE)
        if self._on_skin_selected is not None:
            self._on_skin_selected(skin_id)
        self._safe_update()

    def _safe_update(self) -> None:
        try:
            self.update()
        except Exception:  # noqa: BLE001
            pass
