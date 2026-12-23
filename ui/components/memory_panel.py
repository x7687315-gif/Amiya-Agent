"""右侧 3-Tab 磨砂玻璃工作台（v3 1-to-1：记忆 | 任务 | 状态）。

彻底移除旧版「记忆管理中心」嵌套卡片与工程味数值杂讯（重要 7/10 · 置信 4/5），
改为对齐 v3 网页原型的极简 3-Tab 工作台：
- Tab 1 记忆：顶部搜索 + 新增 + 整理；待审区（记忆候选 + Tier 2 行为提案）；扁平细分隔线已确认列表。
- Tab 2 任务：快速新增 + 勾选完成 + 取消/删除（对接真实 TaskRepository）。
- Tab 3 状态：真实检索健康度（正常/降级/失败）+ MonotonicSessionGuard 不可逆单调收紧。

保留 `MemoryPanel` 类名及 `_cand_col` / `_cat_cols` / `_proposal_col` / `refresh()` /
`set_active_memories()` 契约，确保既有测试与调用点零破坏。
"""
from __future__ import annotations

import asyncio
import logging
from typing import Callable, Dict, List, Optional, Set, Tuple

import flet as ft

from ui.theme import GLASS_BLUR_STRONG, c, t, sp, r, layout

logger = logging.getLogger("amiya.ui.memory")

TYPE_LABEL: Dict[str, str] = {
    "fact": "事实",
    "preference": "偏好",
    "event": "经历",
    "goal": "目标",
    "relationship": "关系",
}

CENTER_CATEGORIES: List[Tuple[str, str]] = [
    ("fact", "事实"),
    ("preference", "偏好"),
    ("goal", "目标"),
    ("event", "经历"),
    ("relationship", "关系"),
]

_CANDIDATE_TYPES = ("fact", "preference", "event", "goal", "relationship")


class MemoryPanel(ft.Container):
    """右侧 3-Tab 磨砂玻璃工作台（记忆 · 任务 · 状态）。"""

    def __init__(
        self,
        persona,
        memory: "Optional[object]" = None,
        on_extract: "Optional[Callable[[], int]]" = None,
        proposal_gate: "Optional[object]" = None,
        task_repo: "Optional[object]" = None,
        monotonic_guard: "Optional[object]" = None,
        on_pending_change: "Optional[Callable[[int], None]]" = None,
    ) -> None:
        super().__init__()
        self.persona = persona
        self.memory = memory
        self._on_extract = on_extract
        self._proposal_gate = proposal_gate
        self._task_repo = task_repo
        self._monotonic_guard = monotonic_guard
        self._on_pending_change = on_pending_change
        self._pending_count: int = 0
        self._active_ids: Set[int] = set()
        self._active_tab: str = "memory"  # "memory" | "tasks" | "status"
        self._search_query: str = ""

        # 记忆页状态（保留既有属性名兼容单测）
        self._cand_col = ft.Column(spacing=sp.SM)
        self._cand_section: Optional[ft.Container] = None
        self._proposal_col = ft.Column(spacing=sp.SM)
        self._proposal_section: Optional[ft.Container] = None
        self._cat_cols: Dict[str, ft.Column] = {
            type_: ft.Column(spacing=0, horizontal_alignment=ft.CrossAxisAlignment.STRETCH)
            for type_, _ in CENTER_CATEGORIES
        }
        self._cat_sections: Dict[str, ft.Container] = {}
        self._extract_btn: Optional[ft.Control] = None

        # 任务页状态
        self._task_input: Optional[ft.TextField] = None
        self._task_list_col = ft.Column(spacing=8, horizontal_alignment=ft.CrossAxisAlignment.STRETCH)

        # 状态页状态（仅真实后端状态，零假数据）
        self._retrieval_badge_dot = ft.Container(width=8, height=8, border_radius=r.FULL, bgcolor=c.STATUS_OK)
        self._retrieval_status_text = ft.Text("检索与记忆服务正常", color=c.TEXT_PRIMARY, size=t.CAPTION, weight=ft.FontWeight.W_500)
        self._retrieval_detail_text = ft.Text("当前无降级或异常报告。", color=c.TEXT_MUTED, size=t.TINY)
        self._guard_level_text = ft.Text("标准权限（允许只读与经审批写操作）", color=c.TEXT_PRIMARY, size=t.CAPTION)
        self._guard_tighten_btn: Optional[ft.Control] = None

        self._tab_order = ("memory", "tasks", "status")
        self._tab_btns: Dict[str, ft.Container] = {}
        self._tab_labels: Dict[str, ft.Text] = {}
        self._tab_counts: Dict[str, ft.Text] = {}
        self._tab_views: Dict[str, ft.Control] = {}
        self._tab_slides: Dict[str, ft.Container] = {}
        self._tab_thumb: Optional[ft.Container] = None
        self._tab_anim_seq: int = 0
        self._review_title_text = ft.Text("待你审阅", color=c.TEXT_PRIMARY, size=13, weight=ft.FontWeight.W_600)
        self._task_open_count: int = 0

        self._build()
        self.refresh()

    @staticmethod
    def _card_shadow() -> ft.BoxShadow:
        return ft.BoxShadow(
            spread_radius=0,
            blur_radius=12,
            color=c.SHADOW_HEX,
            offset=ft.Offset(0, 3),
        )

    def _glass_card(self, content: ft.Control, *, padding: ft.Padding | None = None) -> ft.Container:
        return ft.Container(
            content=content,
            bgcolor=c.GLASS_THUMB,
            border=ft.Border.all(width=1, color=c.GLASS_BORDER),
            border_radius=16,
            padding=padding or ft.Padding.symmetric(horizontal=14, vertical=12),
            shadow=self._card_shadow(),
            animate=ft.Animation(180, ft.AnimationCurve.EASE_OUT_CUBIC),
        )

    def _icon_square_btn(self, icon, tooltip: str, on_click) -> ft.Container:
        btn = ft.Container(
            content=ft.Icon(icon, size=18, color=c.TEXT_PRIMARY),
            width=40,
            height=40,
            border_radius=14,
            bgcolor=c.GLASS_THUMB,
            border=ft.Border.all(width=1, color=c.GLASS_BORDER),
            shadow=self._card_shadow(),
            alignment=ft.alignment.Alignment(0, 0),
            tooltip=tooltip,
            scale=1.0,
            animate=ft.Animation(160, ft.AnimationCurve.EASE_OUT_CUBIC),
            animate_scale=ft.Animation(140, ft.AnimationCurve.EASE_OUT_CUBIC),
            on_click=on_click,
        )

        def _hover(e: ft.ControlEvent) -> None:
            btn.scale = 1.05 if e.data == "true" else 1.0
            try:
                btn.update()
            except Exception:  # noqa: BLE001
                pass

        btn.on_hover = _hover
        return btn

    # ----- 布局 -----
    def _build(self) -> None:
        self.width = max(layout.RIGHT_COL_WIDTH, 320)
        self.bgcolor = c.GLASS_SIDEBAR
        self.border = ft.Border.only(left=ft.BorderSide(width=1, color=c.GLASS_OUTLINE))
        self.padding = ft.Padding.only(left=14, right=14, top=14, bottom=14)
        self.clip_behavior = ft.ClipBehavior.HARD_EDGE
        self.offset = ft.Offset(0, 0)
        self.animate = ft.Animation(260, ft.AnimationCurve.EASE_OUT_CUBIC)
        self.animate_offset = ft.Animation(260, ft.AnimationCurve.EASE_OUT_CUBIC)
        self.animate_opacity = ft.Animation(220, ft.AnimationCurve.EASE_OUT)

        # 顶部 3-Tab 滑动玻璃胶囊指示器（记忆 ↔ 任务 ↔ 状态，水平滑动过渡）
        tab_specs = [("memory", "记忆"), ("tasks", "任务"), ("status", "状态")]
        tab_controls: list[ft.Control] = []
        for key, label in tab_specs:
            active = key == self._active_tab
            lbl = ft.Text(
                label,
                size=13,
                weight=ft.FontWeight.W_600 if active else ft.FontWeight.W_500,
                color=c.TEXT_PRIMARY if active else c.TEXT_SECONDARY,
            )
            cnt = ft.Text(
                "",
                size=12,
                weight=ft.FontWeight.W_600,
                color=c.PRIMARY if key == "memory" else c.TEXT_MUTED,
                visible=False,
            )
            self._tab_labels[key] = lbl
            self._tab_counts[key] = cnt
            btn = ft.Container(
                content=ft.Row(
                    [lbl, cnt],
                    spacing=5,
                    alignment=ft.MainAxisAlignment.CENTER,
                    vertical_alignment=ft.CrossAxisAlignment.CENTER,
                ),
                bgcolor="transparent",
                border_radius=11,
                height=32,
                expand=1,
                on_click=lambda _e, k=key: self.select_tab(k),
            )
            self._tab_btns[key] = btn
            tab_controls.append(btn)

        active_idx = self._tab_order.index(self._active_tab)
        self._tab_thumb = ft.Container(
            bgcolor=c.GLASS_THUMB,
            border=ft.Border.all(width=1, color=c.GLASS_BORDER),
            border_radius=10,
            shadow=self._card_shadow(),
            height=32,
            expand=1,
            offset=ft.Offset(float(active_idx), 0),
            animate_offset=ft.Animation(260, ft.AnimationCurve.EASE_OUT_CUBIC),
        )
        thumb_track = ft.Row(
            [self._tab_thumb, ft.Container(expand=1), ft.Container(expand=1)],
            spacing=0,
            expand=True,
        )
        tab_bar = ft.Container(
            content=ft.Stack(
                [
                    thumb_track,
                    ft.Row(tab_controls, spacing=0, vertical_alignment=ft.CrossAxisAlignment.CENTER, expand=True),
                ],
                height=32,
            ),
            bgcolor=c.SEGMENT_TRACK,
            border_radius=14,
            padding=4,
        )

        # 构建三个 Tab 内容视图，并放入支持左右平滑推滑切换的 Stack 舞台
        self._tab_views["memory"] = self._build_memory_tab()
        self._tab_views["tasks"] = self._build_tasks_tab()
        self._tab_views["status"] = self._build_status_tab()
        slide_layers: list[ft.Control] = []
        for idx, key in enumerate(self._tab_order):
            slide = ft.Container(
                content=self._tab_views[key],
                left=0,
                top=0,
                right=0,
                bottom=0,
                offset=ft.Offset(float(idx - active_idx), 0),
                opacity=1.0 if idx == active_idx else 0.0,
                animate_offset=ft.Animation(280, ft.AnimationCurve.EASE_OUT_CUBIC),
                animate_opacity=ft.Animation(200, ft.AnimationCurve.EASE_OUT),
            )
            self._tab_slides[key] = slide
            slide_layers.append(slide)
        self._sync_tab_visibility()

        tab_stage = ft.Stack(
            slide_layers,
            expand=True,
            clip_behavior=ft.ClipBehavior.HARD_EDGE,
        )

        self.content = ft.Column(
            [
                tab_bar,
                ft.Container(height=4),
                tab_stage,
            ],
            spacing=sp.SM,
            expand=True,
        )

    def select_tab(self, tab_key: str) -> None:
        """切换工作台标签页（memory ↔ tasks ↔ status），滑块与内容同步左右滑动。"""
        if tab_key not in self._tab_views:
            return
        prev_tab = self._active_tab
        self._active_tab = tab_key
        new_idx = self._tab_order.index(tab_key)
        if self._tab_thumb is not None:
            self._tab_thumb.offset = ft.Offset(float(new_idx), 0)
        for key in self._tab_order:
            active = key == tab_key
            lbl = self._tab_labels.get(key)
            if lbl is not None:
                lbl.color = c.TEXT_PRIMARY if active else c.TEXT_SECONDARY
                lbl.weight = ft.FontWeight.W_600 if active else ft.FontWeight.W_500

        if tab_key == "tasks":
            self._refresh_tasks()
        elif tab_key == "status":
            self._refresh_status()

        # Flet 的 Control.page 是 property：未挂到页面时访问会 raise RuntimeError
        # （不是返回 None），getattr 的默认值兜不住；这里显式降级为"无动画直接切换"。
        try:
            page = self.page
        except RuntimeError:
            page = None
        if page is not None and hasattr(page, "run_task") and prev_tab != tab_key:
            self._tab_anim_seq += 1
            seq = self._tab_anim_seq
            for key in (prev_tab, tab_key):
                if key in self._tab_views:
                    self._tab_views[key].visible = True
            for idx, key in enumerate(self._tab_order):
                slide = self._tab_slides.get(key)
                if slide is not None:
                    slide.offset = ft.Offset(float(idx - new_idx), 0)
                    slide.opacity = 1.0 if key == tab_key else 0.0
            self._safe_update()

            async def _finalize_slide() -> None:
                await asyncio.sleep(0.30)
                if self._tab_anim_seq != seq:
                    return
                self._sync_tab_visibility()
                self._safe_update()

            page.run_task(_finalize_slide)
        else:
            for idx, key in enumerate(self._tab_order):
                slide = self._tab_slides.get(key)
                if slide is not None:
                    slide.offset = ft.Offset(float(idx - new_idx), 0)
                    slide.opacity = 1.0 if key == tab_key else 0.0
            self._sync_tab_visibility()
            self._safe_update()

    def _sync_tab_visibility(self) -> None:
        for key, view in self._tab_views.items():
            view.visible = key == self._active_tab

    # ----- Tab 1：记忆（v3 网页版圆角玻璃搜索框 + 白玻璃卡片） -----
    def _build_memory_tab(self) -> ft.Control:
        search_input = ft.TextField(
            hint_text="搜索已确认记忆",
            hint_style=ft.TextStyle(color=c.TEXT_MUTED, size=13),
            text_style=ft.TextStyle(color=c.TEXT_PRIMARY, size=13),
            bgcolor="transparent",
            border=ft.InputBorder.NONE,
            content_padding=ft.Padding.only(left=2, right=6, top=0, bottom=0),
            dense=True,
            expand=True,
            on_change=self._on_search_change,
        )
        search_pill = ft.Container(
            content=ft.Row(
                [
                    ft.Icon(ft.Icons.SEARCH_ROUNDED, size=17, color=c.TEXT_MUTED),
                    search_input,
                ],
                spacing=6,
                vertical_alignment=ft.CrossAxisAlignment.CENTER,
            ),
            bgcolor=c.GLASS_THUMB,
            border=ft.Border.all(width=1, color=c.GLASS_BORDER),
            border_radius=14,
            padding=ft.Padding.only(left=12, right=10),
            height=40,
            expand=True,
            shadow=self._card_shadow(),
        )
        add_btn = self._icon_square_btn(ft.Icons.ADD_ROUNDED, "手动添加一条记忆", self._open_add)
        toolbar = ft.Row([search_pill, add_btn], spacing=8, vertical_alignment=ft.CrossAxisAlignment.CENTER)

        # 待你审阅区标题行（左：待你审阅 (N)，右：整理候选紫色文字链接）
        review_header_items: list[ft.Control] = [self._review_title_text, ft.Container(expand=True)]
        if self._on_extract is not None:
            self._extract_btn = ft.Container(
                content=ft.Text(
                    "整理候选",
                    color=c.PRIMARY,
                    size=12,
                    weight=ft.FontWeight.W_500,
                    style=ft.TextStyle(decoration=ft.TextDecoration.UNDERLINE),
                ),
                padding=ft.Padding.symmetric(horizontal=4, vertical=2),
                tooltip="让助手整理记忆候选",
                on_click=self._on_extract_click,
            )
            review_header_items.append(self._extract_btn)
        review_header = ft.Row(
            review_header_items,
            vertical_alignment=ft.CrossAxisAlignment.CENTER,
        )

        # 待审区：记忆候选
        self._cand_section = ft.Container(
            content=ft.Column(
                [
                    review_header,
                    self._cand_col,
                ],
                spacing=8,
            ),
            padding=ft.Padding.only(top=4, bottom=4),
        )

        # 待审区：Tier 2 行为提案（无数据时自动隐藏）
        self._proposal_section = ft.Container(
            content=ft.Column(
                [
                    self._proposal_col,
                ],
                spacing=8,
            ),
            padding=ft.Padding.only(bottom=4),
            visible=False,
        )

        # 已确认记忆（按分类装入独立圆角白玻璃卡片）
        cat_controls: list[ft.Control] = []
        for type_, label in CENTER_CATEGORIES:
            sec = ft.Container(
                content=ft.Column(
                    [
                        ft.Text(label, color=c.TEXT_MUTED, size=11, weight=ft.FontWeight.W_600),
                        self._glass_card(
                            self._cat_cols[type_],
                            padding=ft.Padding.symmetric(horizontal=12, vertical=6),
                        ),
                    ],
                    spacing=6,
                ),
                padding=ft.Padding.only(top=4, bottom=4),
            )
            self._cat_sections[type_] = sec
            cat_controls.append(sec)

        return ft.Column(
            [
                toolbar,
                self._cand_section,
                self._proposal_section,
                *cat_controls,
                ft.Container(height=sp.MD),
            ],
            spacing=10,
            scroll=ft.ScrollMode.AUTO,
            expand=True,
        )

    # ----- Tab 2：任务（圆角玻璃输入框 + 白玻璃任务卡片） -----
    def _build_tasks_tab(self) -> ft.Control:
        self._task_input = ft.TextField(
            hint_text="新增一条任务，回车添加…",
            hint_style=ft.TextStyle(color=c.TEXT_MUTED, size=13),
            text_style=ft.TextStyle(color=c.TEXT_PRIMARY, size=13),
            bgcolor="transparent",
            border=ft.InputBorder.NONE,
            content_padding=ft.Padding.only(left=2, right=6, top=0, bottom=0),
            dense=True,
            expand=True,
            on_submit=self._on_quick_add_task,
        )
        input_pill = ft.Container(
            content=self._task_input,
            bgcolor=c.GLASS_THUMB,
            border=ft.Border.all(width=1, color=c.GLASS_BORDER),
            border_radius=14,
            padding=ft.Padding.symmetric(horizontal=12),
            height=40,
            expand=True,
            shadow=self._card_shadow(),
            alignment=ft.alignment.Alignment(-1, 0),
        )
        add_btn = self._icon_square_btn(ft.Icons.ADD_ROUNDED, "添加任务", self._on_quick_add_task)
        top_row = ft.Row([input_pill, add_btn], spacing=8, vertical_alignment=ft.CrossAxisAlignment.CENTER)
        self._task_list_col.spacing = 8
        return ft.Column(
            [top_row, self._task_list_col, ft.Container(height=sp.MD)],
            spacing=10,
            scroll=ft.ScrollMode.AUTO,
            expand=True,
            visible=False,
        )

    # ----- Tab 3：状态（白玻璃卡片：真实检索健康 + MonotonicSessionGuard 单调收紧） -----
    def _build_status_tab(self) -> ft.Control:
        retrieval_block = self._glass_card(
            ft.Column(
                [
                    ft.Text("检索与记忆健康", color=c.TEXT_MUTED, size=11, weight=ft.FontWeight.W_600),
                    ft.Row(
                        [self._retrieval_badge_dot, self._retrieval_status_text],
                        spacing=sp.SM,
                        vertical_alignment=ft.CrossAxisAlignment.CENTER,
                    ),
                    self._retrieval_detail_text,
                ],
                spacing=6,
            )
        )

        self._guard_tighten_btn = ft.TextButton(
            "收紧为只读模式（本会话不可逆）",
            icon=ft.Icons.LOCK_OUTLINE_ROUNDED,
            style=ft.ButtonStyle(
                color=c.STATUS_WARN,
                shape=ft.RoundedRectangleBorder(radius=r.FULL),
                bgcolor=c.WARN_SOFT,
            ),
            on_click=self._on_tighten_guard,
        )
        guard_block = self._glass_card(
            ft.Column(
                [
                    ft.Text("会话权限护栏", color=c.TEXT_MUTED, size=11, weight=ft.FontWeight.W_600),
                    self._guard_level_text,
                    ft.Text(
                        "收紧后本会话内无法放宽；delete_task 始终要求逐次人工确认。",
                        color=c.TEXT_MUTED,
                        size=11,
                    ),
                    ft.Container(height=2),
                    self._guard_tighten_btn,
                ],
                spacing=6,
            )
        )

        return ft.Column(
            [retrieval_block, guard_block],
            spacing=10,
            scroll=ft.ScrollMode.AUTO,
            expand=True,
            visible=False,
        )

    def _on_search_change(self, e: ft.ControlEvent) -> None:
        self._search_query = (getattr(e.control, "value", "") or "").strip().lower()
        self.refresh()

    # ----- 数据刷新 -----
    def refresh(self) -> None:
        self._cand_col.controls.clear()
        for col in self._cat_cols.values():
            col.controls.clear()

        if self.memory is None:
            note = ft.Text(
                "记忆功能未启用（.env 设置 MEMORY_ENABLED=1 后重启）",
                color=c.TEXT_MUTED,
                size=t.TINY,
            )
            self._cand_col.controls.append(self._muted(note))
            for col in self._cat_cols.values():
                col.controls.append(self._empty("（未启用）"))
            self._refresh_tasks()
            self._refresh_status()
            self._safe_update()
            return

        try:
            memories = self.memory.list_memories(limit=200)
            candidates = self.memory.pending_candidates(limit=50)
        except Exception as e:  # noqa: BLE001
            note = ft.Text(f"记忆读取失败：{e}", color=c.ERROR, size=t.TINY)
            self._cand_col.controls.append(self._muted(note))
            self._safe_update()
            return

        q = self._search_query
        for type_ in self._cat_cols:
            items = [
                m for m in memories
                if str(m.get("type")) == type_
                and (not q or q in str(m.get("content", "")).lower())
            ]
            if items:
                self._cat_cols[type_].controls.extend(self._render_memory(m) for m in items)
                if type_ in self._cat_sections:
                    self._cat_sections[type_].visible = True
            else:
                self._cat_cols[type_].controls.append(self._empty("暂无"))
                if type_ in self._cat_sections:
                    self._cat_sections[type_].visible = not q

        if candidates:
            self._cand_col.controls.extend(self._render_candidate(cand) for cand in candidates)
            if self._cand_section is not None:
                self._cand_section.visible = True
        else:
            self._cand_col.controls.append(self._empty("当前没有待确认的记忆提议"))
            if self._cand_section is not None:
                self._cand_section.visible = False

        proposal_count = self._refresh_proposals()
        self._update_pending_count(len(candidates) + proposal_count)
        self._refresh_tasks()
        self._refresh_status()
        self._safe_update()

    def pending_count(self) -> int:
        """当前待确认项总数（记忆候选 + Tier 2 行为提案）。"""
        return self._pending_count

    def _update_pending_count(self, count: int) -> None:
        self._pending_count = max(0, int(count or 0))
        self._review_title_text.value = (
            f"待你审阅 ({self._pending_count})" if self._pending_count > 0 else "待你审阅"
        )
        mem_cnt = self._tab_counts.get("memory")
        if mem_cnt is not None:
            mem_cnt.value = str(self._pending_count)
            mem_cnt.visible = self._pending_count > 0
        if self._on_pending_change is not None:
            try:
                self._on_pending_change(self._pending_count)
            except Exception as e:  # noqa: BLE001
                logger.debug("通知顶栏待审计数失败（忽略）：%s", e)

    def _refresh_proposals(self) -> int:
        self._proposal_col.controls.clear()
        gate = self._proposal_gate
        if gate is None or self._proposal_section is None:
            if self._proposal_section is not None:
                self._proposal_section.visible = False
            return 0
        try:
            proposals = gate.list_pending()
        except Exception as e:  # noqa: BLE001
            logger.debug("读取待审提案失败（忽略）：%s", e)
            self._proposal_section.visible = False
            return 0
        if not proposals:
            self._proposal_section.visible = False
            return 0
        self._proposal_section.visible = True
        self._proposal_col.controls.extend(self._render_proposal(p) for p in proposals)
        return len(proposals)

    def _refresh_tasks(self) -> None:
        self._task_list_col.controls.clear()
        repo = self._task_repo
        if repo is None:
            self._task_list_col.controls.append(
                self._empty("任务引擎未开启（.env 设置 RUNTIME_ENABLED=1 后重启）")
            )
            return
        try:
            tasks = repo.list(limit=50)
        except Exception as e:  # noqa: BLE001
            self._task_list_col.controls.append(self._empty(f"任务读取失败：{e}"))
            return
        visible_tasks = [tk for tk in tasks if getattr(tk, "status", "open") != "cancelled"]
        self._task_open_count = sum(1 for tk in visible_tasks if getattr(tk, "status", "open") != "done")
        task_cnt = self._tab_counts.get("tasks")
        if task_cnt is not None:
            task_cnt.value = str(self._task_open_count)
            task_cnt.visible = self._task_open_count > 0
        if not visible_tasks:
            self._task_list_col.controls.append(self._empty("还没有任务，上方输入即可快速记录。"))
            return
        for tk in visible_tasks:
            self._task_list_col.controls.append(self._render_task_row(tk))

    def _render_task_row(self, tk) -> ft.Container:
        tid = str(getattr(tk, "id", ""))
        title = str(getattr(tk, "title", ""))
        done = getattr(tk, "status", "open") == "done"
        due = getattr(tk, "due_at", None)

        def _toggle(_e) -> None:
            if self._task_repo is None:
                return
            try:
                self._task_repo.set_status(tid, "open" if done else "done")
            except Exception as exc:  # noqa: BLE001
                logger.warning("切换任务状态失败：%s", exc)
            self._refresh_tasks()
            self._safe_update()

        def _cancel(_e) -> None:
            if self._task_repo is None:
                return
            try:
                self._task_repo.set_status(tid, "cancelled")
            except Exception as exc:  # noqa: BLE001
                logger.warning("取消任务失败：%s", exc)
            self._refresh_tasks()
            self._safe_update()

        text_col_items: list[ft.Control] = [
            ft.Text(
                title,
                size=t.CAPTION,
                color=c.TEXT_MUTED if done else c.TEXT_PRIMARY,
                style=ft.TextStyle(decoration=ft.TextDecoration.LINE_THROUGH if done else ft.TextDecoration.NONE),
            )
        ]
        if due:
            text_col_items.append(ft.Text(str(due)[:16], size=10, color=c.TEXT_MUTED))

        return self._glass_card(
            ft.Row(
                [
                    ft.IconButton(
                        icon=ft.Icons.CHECK_CIRCLE_ROUNDED if done else ft.Icons.RADIO_BUTTON_UNCHECKED_ROUNDED,
                        icon_size=18,
                        icon_color=c.STATUS_OK if done else c.TEXT_SECONDARY,
                        width=30,
                        height=30,
                        tooltip="标记未完成" if done else "标记完成",
                        on_click=_toggle,
                    ),
                    ft.Column(text_col_items, spacing=2, expand=True),
                    ft.IconButton(
                        icon=ft.Icons.CLOSE_ROUNDED,
                        icon_size=15,
                        icon_color=c.TEXT_MUTED,
                        width=26,
                        height=26,
                        tooltip="取消任务",
                        on_click=_cancel,
                    ),
                ],
                spacing=4,
                vertical_alignment=ft.CrossAxisAlignment.CENTER,
            ),
            padding=ft.Padding.symmetric(horizontal=10, vertical=8),
        )

    def _on_quick_add_task(self, _e: ft.ControlEvent) -> None:
        if self._task_repo is None or self._task_input is None:
            return
        title = (self._task_input.value or "").strip()
        if not title:
            return
        try:
            self._task_repo.create(title=title)
            self._task_input.value = ""
        except Exception as exc:  # noqa: BLE001
            logger.warning("快速新增任务失败：%s", exc)
        self._refresh_tasks()
        self._safe_update()

    def set_retrieval_status(self, status_map: Optional[dict]) -> None:
        """同步后端真实检索健康度（来自 Stage E2 检索状态）。"""
        if not status_map:
            self._retrieval_badge_dot.bgcolor = c.STATUS_OK
            self._retrieval_status_text.value = "检索与记忆服务正常"
            self._retrieval_detail_text.value = "当前无降级或异常报告。"
        else:
            issues = [
                f"{k}: {v.get('status')}"
                for k, v in status_map.items()
                if isinstance(v, dict) and v.get("status") not in (None, "ok")
            ]
            if any("failed" in item for item in issues):
                self._retrieval_badge_dot.bgcolor = c.STATUS_BAD
                self._retrieval_status_text.value = "检索服务异常"
                self._retrieval_detail_text.value = " · ".join(issues)
            elif issues:
                self._retrieval_badge_dot.bgcolor = c.STATUS_WARN
                self._retrieval_status_text.value = "检索服务已降级"
                self._retrieval_detail_text.value = " · ".join(issues)
            else:
                self._retrieval_badge_dot.bgcolor = c.STATUS_OK
                self._retrieval_status_text.value = "检索与记忆服务正常"
                self._retrieval_detail_text.value = "记忆库与知识库均响应正常。"
        self._safe_update()

    def _refresh_status(self) -> None:
        guard = self._monotonic_guard
        if guard is None:
            self._guard_level_text.value = "当前会话未启用单调权限护栏"
            if self._guard_tighten_btn is not None:
                self._guard_tighten_btn.visible = False
            return
        max_level = getattr(guard, "max_allowed_level", None)
        level_name = getattr(max_level, "name", str(max_level)) if max_level is not None else "STANDARD"
        self._guard_level_text.value = f"当前权限上限：{level_name}"
        if self._guard_tighten_btn is not None:
            self._guard_tighten_btn.visible = True

    def _on_tighten_guard(self, _e: ft.ControlEvent) -> None:
        guard = self._monotonic_guard
        if guard is None:
            return
        try:
            from core.tools.permissions import RiskLevel

            guard.tighten(RiskLevel.L0_READ)
        except Exception as exc:  # noqa: BLE001
            logger.warning("收紧会话权限失败：%s", exc)
        self._refresh_status()
        self._safe_update()

    def _render_proposal(self, prop) -> ft.Container:
        pid = str(prop.proposal_id)
        ptype = "偏好" if prop.proposal_type == "preference" else "行为规则"

        def _approve(_e) -> None:
            if self._proposal_gate is not None:
                self._proposal_gate.approve_proposal(pid)
                self.refresh()

        def _reject(_e) -> None:
            if self._proposal_gate is not None:
                self._proposal_gate.reject_proposal(pid)
                self.refresh()

        return self._glass_card(
            ft.Column(
                [
                    ft.Text(f"行为提案 · Tier 2（{ptype}）", color=c.STATUS_WARN, size=11, weight=ft.FontWeight.W_600),
                    ft.Text(str(prop.content), color=c.TEXT_PRIMARY, size=13),
                    ft.Row(
                        [
                            ft.Container(expand=True),
                            ft.TextButton(
                                "拒绝",
                                style=ft.ButtonStyle(
                                    color=c.TEXT_SECONDARY,
                                    bgcolor=c.SURFACE_SECONDARY,
                                    shape=ft.RoundedRectangleBorder(radius=10),
                                    padding=ft.Padding.symmetric(horizontal=12, vertical=6),
                                ),
                                on_click=_reject,
                            ),
                            ft.FilledButton(
                                "批准",
                                style=ft.ButtonStyle(
                                    color=c.ON_PRIMARY,
                                    bgcolor=c.PRIMARY,
                                    shape=ft.RoundedRectangleBorder(radius=10),
                                    padding=ft.Padding.symmetric(horizontal=14, vertical=6),
                                ),
                                on_click=_approve,
                            ),
                        ],
                        spacing=8,
                    ),
                ],
                spacing=8,
            )
        )

    def _safe_update(self) -> None:
        try:
            self.update()
        except RuntimeError:
            pass

    # ----- 渲染：扁平细分隔线单条已确认记忆（零嵌套卡片、零工程数值杂讯） -----
    def _render_memory(self, mem: Dict[str, object]) -> ft.Container:
        mem_id = int(mem["id"])
        content = str(mem["content"])
        active = mem_id in self._active_ids

        edit_btn = ft.IconButton(
            icon=ft.Icons.EDIT_OUTLINED,
            icon_size=14,
            icon_color=c.TEXT_MUTED,
            tooltip="修改",
            width=24,
            height=24,
            on_click=lambda _e, m=mem: self._open_modify_memory(m),
        )
        forget_btn = ft.IconButton(
            icon=ft.Icons.DELETE_OUTLINE,
            icon_size=14,
            icon_color=c.TEXT_MUTED,
            tooltip="遗忘",
            width=24,
            height=24,
            on_click=lambda _e, mid=mem_id: self._forget(mid),
        )
        return ft.Container(
            content=ft.Row(
                [
                    ft.Text(content, color=c.TEXT_PRIMARY, size=t.CAPTION, expand=True),
                    edit_btn,
                    forget_btn,
                ],
                spacing=2,
                vertical_alignment=ft.CrossAxisAlignment.CENTER,
            ),
            padding=ft.Padding.only(left=6 if active else 2, right=2, top=7, bottom=7),
            border=ft.Border.only(
                left=ft.BorderSide(2, c.PRIMARY) if active else ft.BorderSide(0, "transparent"),
                bottom=ft.BorderSide(1, c.HAIRLINE),
            ),
            bgcolor=c.PRIMARY_SOFT if active else None,
        )

    # ----- 渲染：待确认候选（保留 确认 / 修改 / 拒绝 三操作） -----
    def _render_candidate(self, cand: Dict[str, object]) -> ft.Container:
        cand_id = int(cand["id"])
        content = str(cand["content"])
        reason = str(cand.get("reason") or "")
        type_ = str(cand.get("type", ""))

        rows: List[ft.Control] = [
            ft.Text(f"记忆候选 · {TYPE_LABEL.get(type_, type_)}", color=c.PRIMARY, size=11, weight=ft.FontWeight.W_600),
            ft.Text(content, color=c.TEXT_PRIMARY, size=13),
        ]
        if reason:
            rows.append(ft.Text(reason, color=c.TEXT_MUTED, size=11))
        actions = ft.Row(
            [
                ft.Container(expand=True),
                ft.TextButton(
                    "拒绝",
                    style=ft.ButtonStyle(
                        color=c.TEXT_SECONDARY,
                        bgcolor=c.SURFACE_SECONDARY,
                        shape=ft.RoundedRectangleBorder(radius=10),
                        padding=ft.Padding.symmetric(horizontal=10, vertical=6),
                    ),
                    on_click=lambda _e, cid=cand_id: self._reject(cid),
                ),
                ft.TextButton(
                    "修改",
                    style=ft.ButtonStyle(
                        color=c.PRIMARY,
                        bgcolor=c.PRIMARY_SOFT,
                        shape=ft.RoundedRectangleBorder(radius=10),
                        padding=ft.Padding.symmetric(horizontal=10, vertical=6),
                    ),
                    on_click=lambda _e, cd=cand: self._open_modify_candidate(cd),
                ),
                ft.FilledButton(
                    "确认",
                    style=ft.ButtonStyle(
                        color=c.ON_PRIMARY,
                        bgcolor=c.PRIMARY,
                        shape=ft.RoundedRectangleBorder(radius=10),
                        padding=ft.Padding.symmetric(horizontal=14, vertical=6),
                    ),
                    on_click=lambda _e, cid=cand_id: self._confirm(cid),
                ),
            ],
            spacing=6,
        )
        rows.append(actions)
        return self._glass_card(ft.Column(rows, spacing=8))

    def _empty(self, text: str) -> ft.Container:
        return self._muted(ft.Text(text, color=c.TEXT_MUTED, size=t.TINY))

    @staticmethod
    def _muted(ctrl: ft.Control) -> ft.Container:
        return ft.Container(content=ctrl, padding=ft.Padding.symmetric(horizontal=4, vertical=4))

    def _build_edit_fields(self, initial: Dict[str, object]):
        content_field = ft.TextField(
            value=str(initial.get("content") or ""),
            label="内容",
            hint_text="助手该记住的事实陈述",
            text_style=ft.TextStyle(color=c.TEXT_PRIMARY, size=t.BODY),
            bgcolor=c.SURFACE_SECONDARY,
            border=ft.InputBorder.NONE,
            border_radius=r.SM,
            content_padding=ft.Padding.only(left=sp.MD, right=sp.MD, top=10, bottom=10),
            multiline=True,
            min_lines=1,
            max_lines=3,
            autofocus=True,
        )
        type_dd = ft.Dropdown(
            label="类型",
            value=str(initial.get("type", "fact")),
            options=[ft.dropdown.Option(key=k, text=TYPE_LABEL[k]) for k in _CANDIDATE_TYPES],
            text_size=t.CAPTION,
            border=ft.InputBorder.OUTLINE,
            border_color=c.BORDER,
            color=c.TEXT_PRIMARY,
        )
        importance_dd = ft.Dropdown(
            label="重要性",
            value=str(int(initial.get("importance", 3) or 3)),
            width=120,
            options=[ft.dropdown.Option(key=str(i), text=str(i)) for i in range(1, 11)],
            text_size=t.CAPTION,
            border=ft.InputBorder.OUTLINE,
            border_color=c.BORDER,
            color=c.TEXT_PRIMARY,
        )
        confidence_dd = ft.Dropdown(
            label="置信度",
            value=str(int(initial.get("confidence", 3) or 3)),
            width=120,
            options=[ft.dropdown.Option(key=str(i), text=str(i)) for i in range(1, 6)],
            text_size=t.CAPTION,
            border=ft.InputBorder.OUTLINE,
            border_color=c.BORDER,
            color=c.TEXT_PRIMARY,
        )
        return content_field, type_dd, importance_dd, confidence_dd

    def _confirm(self, cand_id: int) -> None:
        if self.memory is None:
            return
        try:
            self.memory.confirm_candidate(cand_id)
        except Exception as e:  # noqa: BLE001
            logger.warning("确认候选失败: %s", e)
        self.refresh()

    def _reject(self, cand_id: int) -> None:
        if self.memory is None:
            return
        try:
            self.memory.reject_candidate(cand_id)
        except Exception as e:  # noqa: BLE001
            logger.warning("否决候选失败: %s", e)
        self.refresh()

    def _open_modify_candidate(self, cand: Dict[str, object]) -> None:
        if self.memory is None or self.page is None:
            return
        cand_id = int(cand["id"])
        content_field, type_dd, importance_dd, confidence_dd = self._build_edit_fields(cand)

        def _submit(_ev: ft.ControlEvent) -> None:
            text = (content_field.value or "").strip()
            if not text:
                content_field.error_text = "说点什么再让助手记。"
                content_field.update()
                return
            try:
                ok = self.memory.update_candidate(
                    cand_id,
                    type=str(type_dd.value or "fact"),
                    content=text,
                    importance=int(importance_dd.value or 3),
                    confidence=int(confidence_dd.value or 3),
                )
            except Exception as e:  # noqa: BLE001
                content_field.error_text = f"修改失败：{e}"
                content_field.update()
                return
            if not ok:
                content_field.error_text = "这条与已存在的记忆重复，换个说法试试。"
                content_field.update()
                return
            dialog.open = False
            self.page.update()
            self.refresh()

        dialog = ft.AlertDialog(
            modal=True,
            title=ft.Text("修改助手的提议", size=t.BODY, weight=ft.FontWeight.BOLD),
            content=ft.Column(
                [content_field, ft.Container(height=sp.SM), type_dd, ft.Container(height=sp.XS),
                 ft.Row([importance_dd, confidence_dd], spacing=sp.SM)],
                spacing=sp.XS, tight=True, width=340,
            ),
            actions=[
                ft.TextButton("取消", on_click=lambda _: self._close_dialog(dialog)),
                ft.FilledButton("保存（仍待确认）", on_click=_submit),
            ],
            actions_alignment=ft.MainAxisAlignment.END,
        )
        self.page.overlay.append(dialog)
        dialog.open = True
        self.page.update()

    def _forget(self, mem_id: int) -> None:
        if self.memory is None:
            return
        try:
            self.memory.forget_id(mem_id)
        except Exception as e:  # noqa: BLE001
            logger.warning("遗忘失败: %s", e)
        self.refresh()

    def _open_modify_memory(self, mem: Dict[str, object]) -> None:
        if self.memory is None or self.page is None:
            return
        mem_id = int(mem["id"])
        content_field, type_dd, importance_dd, confidence_dd = self._build_edit_fields(mem)

        def _submit(_ev: ft.ControlEvent) -> None:
            text = (content_field.value or "").strip()
            if not text:
                content_field.error_text = "记忆内容不能为空。"
                content_field.update()
                return
            try:
                self.memory.edit_memory(
                    mem_id,
                    type=str(type_dd.value or "fact"),
                    content=text,
                    importance=int(importance_dd.value or 3),
                    confidence=int(confidence_dd.value or 3),
                )
            except Exception as e:  # noqa: BLE001
                content_field.error_text = f"修改失败：{e}"
                content_field.update()
                return
            dialog.open = False
            self.page.update()
            self.refresh()

        dialog = ft.AlertDialog(
            modal=True,
            title=ft.Text("修改这条记忆", size=t.BODY, weight=ft.FontWeight.BOLD),
            content=ft.Column(
                [content_field, ft.Container(height=sp.SM), type_dd, ft.Container(height=sp.XS),
                 ft.Row([importance_dd, confidence_dd], spacing=sp.SM)],
                spacing=sp.XS, tight=True, width=340,
            ),
            actions=[
                ft.TextButton("取消", on_click=lambda _: self._close_dialog(dialog)),
                ft.FilledButton("保存", on_click=_submit),
            ],
            actions_alignment=ft.MainAxisAlignment.END,
        )
        self.page.overlay.append(dialog)
        dialog.open = True
        self.page.update()

    def _on_extract_click(self, _e: ft.ControlEvent) -> None:
        if self._on_extract is None or self.page is None:
            return
        if self._extract_btn is not None:
            self._extract_btn.disabled = True
            self._extract_btn.update()
        self.page.run_thread(self._extract_worker)

    def _extract_worker(self) -> None:
        try:
            n = self._on_extract() if self._on_extract is not None else 0
        except Exception:  # noqa: BLE001
            n = -1

        async def _apply() -> None:
            if self._extract_btn is not None:
                self._extract_btn.disabled = False
                self._extract_btn.update()
            self.refresh()
            if self.page is not None:
                msg = (
                    f"助手整理了 {n} 条候选，等你确认" if n > 0
                    else "最近没有可整理的新内容" if n == 0
                    else "整理失败，请稍后再试"
                )
                try:
                    snack = ft.SnackBar(content=ft.Text(msg))
                    self.page.overlay.append(snack)
                    snack.open = True
                    self.page.update()
                except Exception:  # noqa: BLE001
                    pass

        try:
            self.page.run_task(_apply)
        except Exception:  # noqa: BLE001
            if self._extract_btn is not None:
                self._extract_btn.disabled = False
            self.refresh()

    def set_active_memories(self, hits) -> None:
        self._active_ids = {int(h.id) for h in hits}
        self.refresh()

    def _open_add(self, _e: ft.ControlEvent) -> None:
        if self.memory is None or self.page is None:
            return
        content_field = ft.TextField(
            label="助手该记住什么？",
            hint_text="例如：用户喜欢在周末去爬山",
            text_style=ft.TextStyle(color=c.TEXT_PRIMARY, size=t.BODY),
            bgcolor=c.SURFACE_SECONDARY,
            border=ft.InputBorder.NONE,
            border_radius=r.SM,
            content_padding=ft.Padding.only(left=sp.MD, right=sp.MD, top=10, bottom=10),
            multiline=True,
            min_lines=1,
            max_lines=3,
            autofocus=True,
        )
        type_dd = ft.Dropdown(
            label="类型",
            value="fact",
            options=[ft.dropdown.Option(key=k, text=TYPE_LABEL[k]) for k in _CANDIDATE_TYPES],
            text_size=t.CAPTION,
            border=ft.InputBorder.OUTLINE,
            border_color=c.BORDER,
            color=c.TEXT_PRIMARY,
        )

        def _submit(_ev: ft.ControlEvent) -> None:
            text = (content_field.value or "").strip()
            if not text:
                content_field.error_text = "说点什么再让助手记。"
                content_field.update()
                return
            try:
                self.memory.remember(str(type_dd.value or "fact"), text)
            except Exception as e:  # noqa: BLE001
                content_field.error_text = f"保存失败：{e}"
                content_field.update()
                return
            dialog.open = False
            self.page.update()
            self.refresh()

        dialog = ft.AlertDialog(
            modal=True,
            title=ft.Text("记住一件事", size=t.BODY, weight=ft.FontWeight.BOLD),
            content=ft.Column([content_field, ft.Container(height=sp.SM), type_dd], spacing=sp.XS, tight=True, width=340),
            actions=[
                ft.TextButton("取消", on_click=lambda _: self._close_dialog(dialog)),
                ft.FilledButton("记住", on_click=_submit),
            ],
            actions_alignment=ft.MainAxisAlignment.END,
        )
        self.page.overlay.append(dialog)
        dialog.open = True
        self.page.update()

    def _close_dialog(self, dialog: ft.AlertDialog) -> None:
        dialog.open = False
        if self.page is not None:
            self.page.update()
