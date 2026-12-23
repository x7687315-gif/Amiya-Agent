"""聊天区组件：消息列表、空态、错误提示、滚动控制。"""
from __future__ import annotations

from typing import Callable, List, Optional

import flet as ft

from ui.theme import ALIGN_CENTER, FONT_FAMILY, c, t, sp, r, layout, anim
from ui.components.chat_bubble import ChatBubble
from ui.components.date_nav import format_day
from ui.components.speaker import MuteState
from ui.components.thinking_overlay import ThinkingOverlay
from ui.components.tts_status import TTSStatusState
from ui.components.empty_state import EmptyState
from ui.components.run_card import RunCard
from ui.components.research_card import ResearchCard
from ui.design.avatar_provider import AvatarProvider


class ChatArea(ft.Container):
    """主聊天区，承载消息气泡与状态。"""

    def __init__(
        self,
        persona,
        avatar_provider: AvatarProvider | None = None,
        on_speak: Callable[[str], None] | None = None,
        mute_state: Optional["MuteState"] = None,
        tts_state: Optional["TTSStatusState"] = None,
    ) -> None:
        super().__init__()
        self.persona = persona
        self._avatar_provider = avatar_provider
        self._on_speak = on_speak
        self._mute_state = mute_state
        self._tts_state = tts_state
        self._has_messages = False
        self._auto_scroll = True
        self._thinking_indicator: ft.Control | None = None
        self._empty_state = EmptyState(persona, avatar_provider=avatar_provider)
        # 聊天区文本可用宽度（由 app 层按窗口/分栏计算后注入；0 = 未知，不限宽）
        self._chat_text_width: float = 0

        self._scroll_btn = self._build_scroll_btn()
        self._list = ft.Column(
            controls=[self._empty_state],
            spacing=sp.SM,
            expand=True,
            on_scroll=self._on_scroll,
            # 滚动条常显（与 P6 记忆面板同一裁定）：侧边条要随时可抓
            scroll=ft.ScrollMode.ALWAYS,
        )
        # ★ 为什么是 Column 而不是 ListView（2026-09-06 探针实证 v4-v9）：
        # 1) ListView（懒构建）的 max_scroll_extent 按"已构建子项"估算且滚动
        #    被钳在估算值内——触达估算末端时位置修正把视图**传送回顶部**，
        #    滚轮/拖滚动条/scroll_to 全部到不了底（探针截屏复现）；
        #    build_controls_on_demand=False 反而破坏子项宽度约束（文本不换行）。
        # 2) 纯 Column(scroll=ALWAYS) 的 extent 与手算真值**精确一致**（8 轮
        #    混合气泡 1149.6 == 理论值），跳底无重置（probe v7-D）。
        # 3) 因此放弃 Flutter 侧 auto_scroll 钉底（它在 ListView 上是唯一"能用"
        #    的跟随手段，且与 scroll_to 互斥），改为**显式 scroll_to 跟随**：
        #    _scroll_if_auto 在每次追加/流式增量后跳到真实底部。
        # 按天会话量级（数百气泡）一次性布局，性能可接受。
        self.content = ft.Stack([self._list, self._scroll_btn], expand=True)
        # 透明背景：让皮肤壁纸透出（气泡本身是 SURFACE/PRIMARY_LIGHT 不透明卡片，
        # 聊天文字始终落在卡片上，可读性不受影响）
        self.bgcolor = None
        self.expand = True

    def _build_scroll_btn(self) -> ft.Container:
        return ft.Container(
            content=ft.Icon(ft.Icons.ARROW_DOWNWARD_ROUNDED, color=c.PRIMARY, size=20),
            width=40,
            height=40,
            bgcolor=c.SURFACE,
            border=ft.Border.all(width=1, color=c.BORDER),
            border_radius=r.FULL,
            alignment=ALIGN_CENTER,
            right=sp.LG,
            bottom=sp.LG + sp.SM,
            visible=False,
            tooltip="回到最新消息",
            on_click=self._scroll_to_bottom,
            shadow=ft.BoxShadow(blur_radius=6, color=c.SHADOW),
        )

    def _append_fade(self, ctrl: ft.Control) -> None:
        """追加控件并播放淡入动画。"""
        ctrl.opacity = 0
        ctrl.animate_opacity = ft.Animation(anim.NORMAL, anim.EASE_OUT)
        self._list.controls.append(ctrl)
        self._list.update()
        ctrl.opacity = 1
        ctrl.update()

    @staticmethod
    def _safe_page(control: ft.Control):
        """安全获取控件所属 page；未挂载时返回 None（避免触发 RuntimeError）。"""
        try:
            return control.page
        except RuntimeError:
            return None

    def _scroll_if_auto(self, duration: int = layout.SCROLL_DURATION) -> None:
        page = self._safe_page(self._list)
        if self._auto_scroll and page is not None:
            # Flet 0.86 的 scroll_to 为协程，须经 run_task 调度
            page.run_task(self._async_scroll, duration)

    async def _async_scroll(self, duration: int) -> None:
        """跳到最新消息。Column 的 extent 为真实内容高度（探针 v7-D 实证），
        offset=-1 即真实底部；无需任何 auto_scroll 标志切换。"""
        await self._list.scroll_to(offset=-1, duration=duration)

    def set_chat_text_width(self, width: float) -> None:
        """更新聊天区文本可用宽度（拖手柄 / 窗口 resize 时由 app 层调用）。

        只回写气泡的**外层容器宽度**，不重建气泡——重建会打断流式输出，
        并且要重新挂 🔊 的静音/忙碌订阅，风险与收益不成比例。
        """
        try:
            width = max(0.0, float(width or 0))
        except (TypeError, ValueError):
            return
        if width == self._chat_text_width:
            return
        self._chat_text_width = width
        for ctrl in self._list.controls:
            if isinstance(ctrl, (RunCard, ResearchCard)):
                ctrl.set_width(width)
            else:
                ChatBubble.apply_width(ctrl, width)
        try:
            self._list.update()
        except Exception:  # noqa: BLE001 - 未挂载时忽略
            pass

    def _ensure_message_list(self) -> None:
        """第一条消息加入时移除空态。"""
        if not self._has_messages:
            self._has_messages = True
            self._list.controls.clear()

    def add_user(self, text: str, ts: str | None = None) -> None:
        """添加用户消息并显示思考态覆盖层。ts=HH:MM 常驻时间戳（P2）。"""
        self._ensure_message_list()
        self._append_fade(
            ChatBubble.user(text, available_width=self._chat_text_width, ts=ts)
        )
        self._thinking_indicator = ThinkingOverlay(self._avatar_provider)
        self._list.controls.append(self._thinking_indicator)
        self._list.update()
        self._scroll_if_auto()

    def set_phase(self, phase: str) -> None:
        """由 Agent 阶段事件驱动思考态检索进度（RAG 可视化）。"""
        if isinstance(self._thinking_indicator, ThinkingOverlay):
            self._thinking_indicator.set_phase(phase)

    def start_amiya(self) -> ft.Text:
        """开始助手回复，移除思考指示器并返回文本控件用于流式更新。

        持有气泡 holder：流式结束后由 set_active_ts 回填常驻时间戳（P2）。
        """
        self._remove_thinking()
        text_control = ft.Text(
            "",
            color=c.TEXT_PRIMARY,
            size=t.BODY,
            font_family=FONT_FAMILY,
            style=ft.TextStyle(height=t.LINE_HEIGHT),
            selectable=True,
        )
        bubble = ChatBubble.amiya(
            "",
            text_control=text_control,
            avatar_provider=self._avatar_provider,
            on_speak=self._on_speak,
            mute_state=self._mute_state,
            tts_state=self._tts_state,
            available_width=self._chat_text_width,
        )
        self._active_holder = bubble
        self._append_fade(bubble)
        self._scroll_if_auto(layout.SCROLL_DURATION_FAST)
        return text_control

    def set_active_ts(self, ts: str) -> None:
        """回填当前（最后一条）流式助手气泡的时间戳（P2 常驻时间戳）。"""
        holder = getattr(self, "_active_holder", None)
        if holder is not None:
            ChatBubble.set_ts(holder, ts)

    def append_amiya_text(self, text_control: ft.Text, delta: str) -> None:
        """向助手文本控件追加流式内容。"""
        text_control.value += delta
        text_control.update()
        self._scroll_if_auto(layout.SCROLL_DURATION_FAST)

    def remove_thinking(self) -> None:
        """移除思考指示器（回复为空或失败时）。"""
        self._remove_thinking()

    def _remove_thinking(self) -> None:
        if self._thinking_indicator is not None and self._thinking_indicator in self._list.controls:
            self._list.controls.remove(self._thinking_indicator)
            self._thinking_indicator = None
            self._list.update()

    def add_amiya(self, text: str, ts: str | None = None) -> None:
        """直接添加完整的助手消息（非流式或兜底）。ts=HH:MM 常驻时间戳。"""
        self._ensure_message_list()
        self._remove_thinking()
        self._append_fade(
            ChatBubble.amiya(
                text,
                avatar_provider=self._avatar_provider,
                on_speak=self._on_speak,
                mute_state=self._mute_state,
                tts_state=self._tts_state,
                available_width=self._chat_text_width,
                ts=ts,
            )
        )
        self._scroll_if_auto()

    # ----- 按日期回放（时间轴 UI） -----
    def show_day(self, day: str, messages: list, today: str) -> None:
        """用某一天的库内对话重建聊天区。

        - day == today：交互模式（正常欢迎空态 / 历史回放），可继续输入
        - day != today：只读浏览——顶部加只读横幅，输入框由 app 层隐藏
        历史气泡的 🔊 朗读仍可用（朗读的是历史台词本身，无副作用）。
        """
        self._unsubscribe_mute(self._list.controls)
        self._thinking_indicator = None
        self._has_messages = bool(messages)
        self._list.controls.clear()
        if day != today:
            self._list.controls.append(self._make_readonly_banner(day))
        if not messages:
            # 今天没聊过 → 正常欢迎空态；别的天没记录 → 空日提示
            self._list.controls.append(
                self._empty_state if day == today else self._make_empty_day_hint(day)
            )
        else:
            for m in messages:
                role = m.get("role")
                content = m.get("content") or ""
                if not content:
                    continue
                if role == "user":
                    self._list.controls.append(
                        ChatBubble.user(
                            content, available_width=self._chat_text_width, ts=m.get("ts")
                        )
                    )
                elif role == "assistant":
                    self._list.controls.append(
                        ChatBubble.amiya(
                            content,
                            avatar_provider=self._avatar_provider,
                            on_speak=self._on_speak,
                            mute_state=self._mute_state,
                            tts_state=self._tts_state,
                            available_width=self._chat_text_width,
                            ts=m.get("ts"),
                        )
                    )
        self._list.update()
        self._scroll_if_auto()

    def _make_readonly_banner(self, day: str) -> ft.Control:
        return ft.Container(
            content=ft.Row(
                [
                    ft.Icon(ft.Icons.HISTORY_ROUNDED, size=14, color=c.TEXT_MUTED),
                    ft.Text(
                        f"正在查看 {format_day(day)} 的对话（只读）",
                        color=c.TEXT_MUTED,
                        size=t.CAPTION,
                    ),
                ],
                spacing=sp.SM,
                vertical_alignment=ft.CrossAxisAlignment.CENTER,
            ),
            alignment=ALIGN_CENTER,
            margin=ft.Margin.only(top=sp.SM, bottom=0),
        )

    def _make_empty_day_hint(self, day: str) -> ft.Control:
        return ft.Container(
            content=ft.Text(
                f"{format_day(day)} 没有对话记录",
                color=c.TEXT_MUTED,
                size=t.CAPTION,
                text_align=ft.TextAlign.CENTER,
            ),
            alignment=ALIGN_CENTER,
            expand=True,
            padding=sp.XL,
        )

    def add_run_card(
        self,
        run_id: str,
        *,
        on_cancel: Callable[[], None] | None = None,
    ) -> RunCard:
        """追加一张任务过程卡片（Phase 5B：Runtime 路径的可视化容器）。

        卡片在 `run_started` 事件时创建；后续事件由 app 层转发给
        `RunCard.apply_event`——聊天区不持有 Run 逻辑，只负责摆放。
        """
        self._ensure_message_list()
        self._remove_thinking()
        card = RunCard(run_id, on_cancel=on_cancel,
                       available_width=self._chat_text_width)
        self._append_fade(card)
        return card

    def add_research_card(self, *, title: str = "联网检索") -> ResearchCard:
        """追加一张联网检索卡片（Phase 4B）。过程与来源同卡展示，与 RunCard 分开。"""
        self._ensure_message_list()
        self._remove_thinking()
        card = ResearchCard(title=title, available_width=self._chat_text_width)
        self._append_fade(card)
        return card

    def add_trace(self, text: str) -> None:
        """追加一行「本轮参考」轨迹（真实检索结果，不是装饰）。

        为什么需要它：带检索进度的思考态只在「发送 → 第一个字」之间闪现，
        回复一出来就消失，用户很容易以为 RAG 没生效（2026-11-23 实机反馈）。
        这一行是持久痕迹，数据来自本轮真实的命中数与知识库使用情况。
        """
        if not text or not text.strip():
            return
        row = ft.Row(
            [
                ft.Icon(ft.Icons.SEARCH_ROUNDED, size=11, color=c.TEXT_MUTED),
                ft.Text(text, size=t.TINY, color=c.TEXT_MUTED),
            ],
            spacing=sp.XS,
            tight=True,
        )
        self._list.controls.append(
            ft.Container(
                content=row,
                padding=ft.Padding.only(left=sp.XXL + sp.SM, bottom=sp.SM),
            )
        )
        self._list.update()
        self._scroll_if_auto(layout.SCROLL_DURATION_FAST)

    def add_notice(self, text: str) -> None:
        """添加系统提示（到期提醒等）：中性色，不伪装成助手台词。"""
        self._ensure_message_list()
        self._append_fade(ChatBubble.notice(text, available_width=self._chat_text_width))
        self._scroll_if_auto()

    def add_error(self, text: str) -> None:
        """添加系统错误提示。"""
        self._ensure_message_list()
        self._remove_thinking()
        self._append_fade(ChatBubble.error(text, available_width=self._chat_text_width))
        self._scroll_if_auto()

    def clear(self) -> None:
        """清空聊天区，回到空态。气泡销毁前先退订其静音回调，防订阅泄漏。"""
        self._unsubscribe_mute(self._list.controls)
        self._has_messages = False
        self._thinking_indicator = None
        self._list.controls.clear()
        self._list.controls.append(self._empty_state)
        self._list.update()

    @staticmethod
    def _unsubscribe_mute(controls) -> None:
        """对列表中的气泡退订 MuteState / TTSStatusState（订阅句柄挂在控件上）。"""
        for ctrl in controls:
            for state_attr, cb_attr in (("_mute_state", "_mute_cb"), ("_tts_state", "_tts_cb")):
                state = getattr(ctrl, state_attr, None)
                cb = getattr(ctrl, cb_attr, None)
                if state is not None and cb is not None:
                    state.unsubscribe(cb)

    def _on_scroll(self, e: ft.OnScrollEvent) -> None:
        if e.max_scroll_extent is None:
            return
        at_bottom = e.pixels >= e.max_scroll_extent - 8
        # 只在状态翻转时改 FAB 可见性（跟随模式的 _auto_scroll 同步翻转；
        # 列表本身没有 auto_scroll 标志——显式 scroll_to 跟随，见 __init__ 注释）
        if at_bottom and not self._auto_scroll:
            self._auto_scroll = True
            self._scroll_btn.visible = False
            self._scroll_btn.update()
        elif not at_bottom and self._auto_scroll:
            self._auto_scroll = False
            self._scroll_btn.visible = True
            self._scroll_btn.update()

    def _scroll_to_bottom(self, _e: ft.ControlEvent) -> None:
        """FAB 回调：隐藏按钮并跳到真实底部；落底后 _on_scroll 的 at_bottom
        分支恢复跟随（后续流式增量继续自动回底）。"""
        self._scroll_btn.visible = False
        page = self._safe_page(self._list)
        if page is not None:
            page.run_task(self._async_scroll, layout.SCROLL_DURATION)
        self._scroll_btn.update()
