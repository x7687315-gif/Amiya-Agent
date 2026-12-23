"""v3 1-to-1 UI 重构回归测试：Flutter #AARRGGBB 磨砂玻璃色板、顶栏、居中日期胶囊、输入舱、3-Tab 工作台与双阶段阅读柔纱。"""
from __future__ import annotations

import flet as ft

from core.persona import load_persona
from core.runtime.events import AgentEvent, EventType
from ui.app import AssistantApp
from ui.components.date_nav import DateNav
from ui.components.empty_state import EmptyState
from ui.components.header import Header
from ui.components.input_bar import InputBar
from ui.components.memory_panel import MemoryPanel
from ui.theme import DAY_COLORS, NIGHT_COLORS, apply_skin, c


def test_v3_flutter_hex_alpha_tokens_never_use_css_rgba():
    # 防止 Flutter 将 CSS rgba(...) 解析为纯黑 #000000
    for palette in (DAY_COLORS, NIGHT_COLORS):
        for attr in (
            "GLASS_CONTROL",
            "GLASS_STRONG",
            "GLASS_THUMB",
            "GLASS_BORDER",
            "GLASS_OUTLINE",
            "GLASS_SIDEBAR",
            "VEIL_EMPTY",
            "VEIL_CHAT",
            "SEGMENT_TRACK",
            "WARN_SOFT",
            "SHADOW_HEX",
            "USER_BUBBLE_GLASS",
            "AMIYA_BUBBLE_GLASS",
        ):
            val = getattr(palette, attr)
            assert isinstance(val, str) and val.startswith("#"), f"{attr} 必须是 #AARRGGBB: {val}"

    assert c.BG == "#FAF9F6"
    assert NIGHT_COLORS.BG == "#16151A"
    assert NIGHT_COLORS.PRIMARY == "#E6AE74"

    try:
        apply_skin(NIGHT_COLORS)
        assert c.BG == "#16151A"
        assert c.PRIMARY == "#E6AE74"
    finally:
        apply_skin(DAY_COLORS)
    assert c.BG == "#FAF9F6"


def test_header_activity_pill_and_v3_toggles():
    persona = load_persona()
    h = Header(
        persona,
        wallpaper_enabled=True,
        on_toggle_wallpaper=lambda: None,
        is_night_theme=False,
        on_toggle_time_theme=lambda: None,
    )

    assert h.bgcolor == c.GLASS_CONTROL
    assert h.blur is not None
    assert h._wallpaper_btn.visible is True
    assert h._wallpaper_btn.bgcolor == c.GLASS_THUMB
    assert h._theme_btn.visible is True

    # 工作台待审紫色角标
    h.set_pending_badge(2)
    assert h._pending_badge.visible is True
    assert h._badge_text.value == "2"
    h.set_pending_badge(0)
    assert h._pending_badge.visible is False

    h.set_wallpaper_state(False)
    assert h.bgcolor == c.BG
    assert h.blur is None
    assert h._wallpaper_btn.bgcolor is None

    h.set_time_theme(True)
    assert h._theme_btn.icon == ft.Icons.DARK_MODE_ROUNDED

    h.set_activity("正在检索记忆与知识…", level="active")
    assert h._activity_level == "active"
    assert isinstance(h._status_dot, ft.ProgressRing)

    h.set_activity("等待你的审批：delete_task", level="degraded")
    assert h._activity_level == "degraded"
    assert h._status_text.color == c.STATUS_WARN

    h.set_activity("执行出错：delete_task", level="error")
    assert h._activity_level == "error"
    assert h._status_text.color == c.ERROR

    h.set_activity("空闲", level="idle")
    assert h._activity_level == "idle"
    assert h._status_text.value == "在线"


def test_input_bar_v3_layout_glass_and_independent_web_toggle():
    bar = InputBar(on_send=lambda s: None, task_mode_available=True, web_mode_available=True)
    assert bar.bgcolor == c.BG
    assert bar._composer_card.bgcolor == c.SURFACE
    assert bar._composer_card.width == 780

    # 左下角「对话|任务」两态分段，右下角独立「联网」紧贴发送键左侧
    controls = bar._toolbar_row.controls
    assert controls[0] is bar._mode_segment
    assert controls[-2] is bar._web_btn
    assert controls[-1] is bar._send_btn

    # 独立联网天蓝激活态
    bar.set_web_mode(True)
    assert bar.web_mode is True
    assert bar._web_btn.bgcolor == c.WEB_SOFT

    # 焦点环
    bar._on_focus(None)
    assert bar._hint_counter.visible is True
    assert bar._composer_card.border.top.color == c.FOCUS
    bar._on_blur(None)
    assert bar._composer_card.border.top.color == c.BORDER

    # 壁纸真实磨砂模糊
    bar.set_wallpaper_mode(True)
    assert bar.bgcolor == "transparent"
    assert bar._composer_card.bgcolor == c.GLASS_STRONG
    assert bar._composer_card.blur is not None


def test_date_nav_compact_floating_pill_and_empty_state_transparent():
    nav = DateNav(on_day_change=lambda d: None, today="2026-12-22")
    assert nav.bgcolor == "transparent"
    assert nav._pill.bgcolor == c.SURFACE
    assert nav._dropdown.color == c.TEXT_PRIMARY

    nav.set_wallpaper_mode(True)
    assert nav._pill.bgcolor == c.GLASS_STRONG
    assert nav._pill.blur is not None

    empty = EmptyState(load_persona())
    assert empty.bgcolor == "transparent"


def test_persona_panel_four_appearance_options_and_no_legacy_skins():
    from ui.components.persona_status import PersonaStatusPanel

    chosen: list[tuple[bool, bool]] = []
    panel = PersonaStatusPanel(
        load_persona(),
        skins=None,
        wallpaper_enabled=True,
        is_night_theme=False,
        on_appearance_select=lambda n, w: chosen.append((n, w)),
    )
    assert panel._skin_panel is None
    assert set(panel._appearance_btns.keys()) == {"day_daisy", "night_moon", "day_minimal", "night_minimal"}
    panel._select_appearance(True, True)
    assert chosen == [(True, True)]


def test_right_workbench_three_tabs_and_retrieval_status():
    persona = load_persona()
    seen_counts: list[int] = []
    wb = MemoryPanel(persona, memory=None, on_pending_change=seen_counts.append)
    assert wb._active_tab == "memory"
    assert wb._tab_views["memory"].visible is True
    assert wb._tab_views["tasks"].visible is False
    assert wb._tab_views["status"].visible is False
    assert wb.pending_count() == 0

    wb.select_tab("tasks")
    assert wb._tab_views["tasks"].visible is True
    assert wb._tab_views["memory"].visible is False

    wb.select_tab("status")
    assert wb._tab_views["status"].visible is True
    wb.set_retrieval_status({"memory": {"status": "degraded"}})
    assert "降级" in wb._retrieval_status_text.value


def test_app_syncs_activity_and_two_stage_reading_veil():
    persona = load_persona()
    app = AssistantApp()
    app.header = Header(persona)
    app.persona_status = None
    app._veil_layer = ft.Container(bgcolor=c.VEIL_EMPTY)

    app._sync_reading_veil(True)
    assert app._veil_layer.bgcolor == c.VEIL_CHAT
    app._sync_reading_veil(False)
    assert app._veil_layer.bgcolor == c.VEIL_EMPTY

    app._on_phase("retrieving")
    assert app.header._activity_level == "active"

    app._handle_task_event(AgentEvent.create("r1", EventType.TOOL_STARTED, 1, {"tool": "manage_task"}))
    assert "manage_task" in app.header._status_text.value

    app._handle_task_event(AgentEvent.create("r1", EventType.RUN_COMPLETED, 2))
    assert app.header._activity_level == "idle"
    assert app.header._status_text.value == "在线"
