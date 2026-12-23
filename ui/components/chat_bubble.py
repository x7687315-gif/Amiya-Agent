"""聊天气泡组件。"""
from __future__ import annotations

import logging
from datetime import datetime
from typing import Callable, Optional

import flet as ft

from ui.theme import (
    ALIGN_CENTER_LEFT,
    ALIGN_CENTER_RIGHT,
    GLASS_BLUR_SOFT,
    c,
    t,
    sp,
    r,
    layout,
    FONT_FAMILY,
    FONT_MONO,
)
from ui.components.avatar import make_avatar
from ui.components.speaker import MuteState
from ui.components.tts_status import TTSStatusState
from ui.design.avatar_provider import AvatarProvider
from ui.layout_metrics import bubble_max_width, bubble_side_margin

logger = logging.getLogger("amiya.chat_bubble")


def _fmt_ts(ts: str | None) -> str | None:
    """把库内 ISO 时间戳（或已格式化 HH:MM）转成展示用 HH:MM；失败返回 None。"""
    if not ts:
        return None
    if "T" in ts:  # isoformat → 只取时分
        try:
            return datetime.fromisoformat(ts).strftime("%H:%M")
        except ValueError:
            return None
    return ts


class ChatBubble:
    """气泡工厂，返回 Flet 控件。

    宽度契约（docs/20_UI_ADAPTATION_ISSUES.md 的 P1 / P7）：
    - ``available_width`` 为**聊天区文本可用宽度**（已扣除 ListView padding）。
      传入后气泡内容宽度被限制在 ``ratio × available_width``，短消息仍按内容
      自适应（用带 alignment 的容器做「至多」语义，而非写死宽度把短气泡拉长）。
    - 侧边让位边距由固定 64px 改为 ``min(64, 8% × available_width)``，窄聊天区
      自动收窄。
    - ``available_width=0`` 表示宽度未知，回退到内容自适应 + 原固定边距，
      保持向后兼容（测试与离线构造场景）。
    """

    @staticmethod
    def user(
        text: str,
        max_width_ratio: float = layout.USER_BUBBLE_MAX_RATIO,
        available_width: float = 0,
        ts: str | None = None,
    ) -> ft.Control:
        """用户气泡（右侧，浅主题色承载层）。ts 提供时常驻显示 HH:MM。"""
        side = bubble_side_margin(available_width)
        # reserved = cap 自身左右 margin（左侧弹性 spacer 不占固定宽）
        max_w = bubble_max_width(available_width, max_width_ratio, reserved=side + sp.SM)

        body = ft.Text(
            text,
            color=c.TEXT_PRIMARY,
            size=t.BODY,
            font_family=FONT_FAMILY,
            style=ft.TextStyle(height=t.LINE_HEIGHT),
            selectable=True,
        )
        fmt = _fmt_ts(ts)
        content: ft.Control = body
        if fmt:
            content = ft.Column(
                [
                    body,
                    ft.Text(
                        fmt,
                        size=t.TINY,
                        color=c.TEXT_SECONDARY,
                        font_family=FONT_MONO,
                        text_align=ft.TextAlign.END,
                    ),
                ],
                spacing=2,
                horizontal_alignment=ft.CrossAxisAlignment.END,
                tight=True,
            )
        bubble = ft.Container(
            content=content,
            bgcolor=c.USER_BUBBLE_GLASS,
            border=ft.Border.all(width=1, color=c.GLASS_BORDER),
            padding=ft.Padding.only(left=16, right=16, top=10, bottom=10),
            border_radius=ft.BorderRadius.only(
                top_left=18,
                top_right=18,
                bottom_left=18,
                bottom_right=6,
            ),
            shadow=ft.BoxShadow(
                spread_radius=0,
                blur_radius=12,
                color=c.SHADOW_HEX,
                offset=ft.Offset(0, 3),
            ),
        )
        cap_kwargs: dict = {}
        if max_w:
            cap_kwargs["width"] = max_w
            cap_kwargs["alignment"] = ALIGN_CENTER_RIGHT
        cap = ft.Container(
            content=bubble,
            margin=ft.Margin.only(left=side, right=sp.SM, top=4, bottom=4),
            **cap_kwargs,
        )
        holder = ft.Row([ft.Container(expand=True), cap], spacing=0)
        holder._bubble_cap = cap  # type: ignore[attr-defined]
        holder._bubble_kind = "user"  # type: ignore[attr-defined]
        holder._bubble_ratio = max_width_ratio  # type: ignore[attr-defined]
        return holder

    @staticmethod
    def amiya(
        text: str,
        text_control: ft.Text | None = None,
        avatar_provider: AvatarProvider | None = None,
        max_width_ratio: float = layout.AI_BUBBLE_MAX_RATIO,
        on_speak: Callable[[str], None] | None = None,
        mute_state: Optional["MuteState"] = None,
        tts_state: Optional["TTSStatusState"] = None,
        available_width: float = 0,
        ts: str | None = None,
    ) -> ft.Control:
        """助手气泡（v3 呼吸感磨砂玻璃阅读表面，无厚重灰框）。"""
        body = text_control or ft.Text(
            text,
            color=c.TEXT_PRIMARY,
            size=t.BODY,
            font_family=FONT_FAMILY,
            style=ft.TextStyle(height=t.LINE_HEIGHT),
            selectable=True,
        )
        fmt = _fmt_ts(ts)
        ts_text = ft.Text(
            _fmt_ts(ts) or "",
            size=t.TINY,
            color=c.TEXT_MUTED,
            font_family=FONT_MONO,
            visible=bool(fmt),
        )
        content = ft.Column(
            [body, ts_text],
            spacing=4,
            horizontal_alignment=ft.CrossAxisAlignment.START,
            tight=True,
        )
        max_w = bubble_max_width(
            available_width,
            max_width_ratio,
            reserved=104,
        )

        bubble = ft.Container(
            content=content,
            bgcolor=c.AMIYA_BUBBLE_GLASS,
            border=ft.Border.all(width=1, color=c.GLASS_BORDER),
            padding=ft.Padding.only(left=18, right=18, top=13, bottom=12),
            border_radius=ft.BorderRadius.only(
                top_left=6,
                top_right=18,
                bottom_left=18,
                bottom_right=18,
            ),
            shadow=ft.BoxShadow(
                spread_radius=0,
                blur_radius=14,
                color=c.SHADOW_HEX,
                offset=ft.Offset(0, 4),
            ),
            margin=ft.Margin.only(left=sp.SM, top=4, bottom=4),
        )

        cap_kwargs: dict = {}
        if max_w:
            cap_kwargs["width"] = max_w
            cap_kwargs["alignment"] = ALIGN_CENTER_LEFT
        cap = ft.Container(content=bubble, **cap_kwargs)

        row: list[ft.Control] = [
            make_avatar(avatar_provider, state_key="calm", radius=16, text_size=13),
            cap,
        ]

        # M3-B：每个最终助手气泡末尾挂一个 🔊，点它只读这一句
        mute_cb = None
        tts_cb = None
        if on_speak is not None:
            speaker = ft.IconButton(
                icon=ft.Icons.VOLUME_UP,
                icon_color=c.PRIMARY,
                icon_size=16,
                tooltip="朗读这句",
                on_click=lambda _e: on_speak(body.value or ""),
            )

            def _apply_mute(muted: bool) -> None:
                # 订阅静音状态：静音时隐藏 🔊；无 page 时跳过 update 避免 RuntimeError
                speaker.visible = not muted
                try:
                    speaker.update()
                except Exception:  # noqa: BLE001 - 未挂载控件 update 会抛，忽略即可
                    pass

            def _apply_busy(busy: bool) -> None:
                # 合成/播放忙碌：禁用并转圈，防止连点并发合成
                speaker.disabled = busy
                speaker.icon = (
                    ft.Icons.HOURGLASS_TOP_ROUNDED if busy else ft.Icons.VOLUME_UP
                )
                speaker.tooltip = "语音生成/播放中…" if busy else "朗读这句"
                try:
                    speaker.update()
                except Exception:  # noqa: BLE001
                    pass

            if mute_state is not None:
                mute_state.subscribe(_apply_mute)
                mute_cb = _apply_mute
            else:
                speaker.visible = True
            if tts_state is not None:
                tts_state.subscribe(_apply_busy)
                tts_cb = _apply_busy

            # P2 用户决策：复制按钮常驻（与 🔊 并列）
            def _copy(e: ft.ControlEvent) -> None:
                text = body.value or ""
                if not text:
                    return
                page = getattr(e, "page", None)
                if page is None:
                    return
                try:
                    page.run_task(lambda: page.clipboard.set(text))
                except Exception as exc:  # noqa: BLE001 - 复制失败不致命
                    logger.debug("复制失败：%s", exc)

            row.append(
                ft.IconButton(
                    icon=ft.Icons.COPY_OUTLINED,
                    icon_color=c.TEXT_SECONDARY,
                    icon_size=14,
                    tooltip="复制这条回复",
                    on_click=_copy,
                )
            )
            # 用弹性占位把 🔊 推到行尾（替代原先「气泡 expand 撑满」的做法，
            # 否则气泡会无条件占满整行、宽度上限形同虚设）。
            row.append(ft.Container(expand=True))
            row.append(speaker)

        holder = ft.Row(
            row,
            spacing=sp.SM,
            vertical_alignment=ft.CrossAxisAlignment.START,
        )
        # 供 ChatArea.clear() 退订，防止气泡销毁后订阅闭包滞留状态对象（泄漏）
        if mute_state is not None and mute_cb is not None:
            holder._mute_state = mute_state  # type: ignore[attr-defined]
            holder._mute_cb = mute_cb  # type: ignore[attr-defined]
        if tts_state is not None and tts_cb is not None:
            holder._tts_state = tts_state  # type: ignore[attr-defined]
            holder._tts_cb = tts_cb  # type: ignore[attr-defined]
        # 供布局变化时回写宽度上限
        holder._bubble_cap = cap  # type: ignore[attr-defined]
        holder._bubble_kind = "amiya"  # type: ignore[attr-defined]
        holder._bubble_ratio = max_width_ratio  # type: ignore[attr-defined]
        # 供流式结束后回填时间戳（P2 用户决策：常驻时间戳）
        holder._ts_text = ts_text  # type: ignore[attr-defined]
        return holder

    @staticmethod
    def set_ts(holder: ft.Control, ts: str) -> None:
        """回填流式气泡的时间戳（HH:MM）；无时间戳控件的持有者直接忽略。"""
        fmt = _fmt_ts(ts)
        ts_text = getattr(holder, "_ts_text", None)
        if ts_text is None or not fmt:
            return
        ts_text.value = fmt
        ts_text.visible = True
        try:
            ts_text.update()
        except Exception:  # noqa: BLE001 - 未挂载时忽略
            pass

    @staticmethod
    def error(text: str, available_width: float = 0) -> ft.Control:
        """系统错误提示气泡（不伪装成助手台词）。"""
        side = bubble_side_margin(available_width)
        return ft.Row(
            [
                ft.Container(expand=True),
                ft.Container(
                    content=ft.Row(
                        [
                            ft.Icon(ft.Icons.WARNING_AMBER_ROUNDED, color=c.ERROR, size=16),
                            ft.Text(text, color=c.ERROR, size=t.CAPTION),
                        ],
                        spacing=sp.SM,
                        vertical_alignment=ft.CrossAxisAlignment.CENTER,
                    ),
                    bgcolor=c.ERROR_SURFACE,
                    border=ft.Border.all(width=1, color=c.ERROR),
                    border_radius=r.MD,
                    padding=ft.Padding.only(left=sp.MD, right=sp.MD, top=sp.SM, bottom=sp.SM),
                    margin=ft.Margin.only(left=side, right=side, top=sp.SM, bottom=sp.SM),
                ),
                ft.Container(expand=True),
            ],
            spacing=0,
        )

    @staticmethod
    def notice(text: str, available_width: float = 0, icon=None) -> ft.Control:
        """系统提示气泡（到期提醒 / 状态通知）。

        与 error 的区别：中性信息，不用错误色——把「到点了」画成红色警告
        会让用户误以为出了问题。也不伪装成助手台词（那是另一条边界）。
        """
        side = bubble_side_margin(available_width)
        return ft.Row(
            [
                ft.Container(expand=True),
                ft.Container(
                    content=ft.Row(
                        [
                            ft.Icon(icon or ft.Icons.NOTIFICATIONS_ACTIVE_ROUNDED,
                                    color=c.PRIMARY, size=16),
                            ft.Text(text, color=c.TEXT_PRIMARY, size=t.CAPTION),
                        ],
                        spacing=sp.SM,
                        vertical_alignment=ft.CrossAxisAlignment.CENTER,
                    ),
                    bgcolor=c.PRIMARY_SOFT,
                    border=ft.Border.all(width=1, color=c.PRIMARY_LIGHT),
                    border_radius=r.MD,
                    padding=ft.Padding.only(left=sp.MD, right=sp.MD, top=sp.SM, bottom=sp.SM),
                    margin=ft.Margin.only(left=side, right=side, top=sp.SM, bottom=sp.SM),
                ),
                ft.Container(expand=True),
            ],
            spacing=0,
        )

    @staticmethod
    def apply_width(holder: ft.Control, available_width: float) -> None:
        """回写一个已存在气泡的宽度上限/边距（拖手柄、窗口 resize 后调用）。

        只更新**容器**而不重建气泡，避免打断流式输出与 🔊 订阅状态。
        """
        cap = getattr(holder, "_bubble_cap", None)
        if cap is None:
            return
        ratio = getattr(holder, "_bubble_ratio", 0.0) or 0.0
        kind = getattr(holder, "_bubble_kind", "")
        max_w = bubble_max_width(available_width, ratio)
        if max_w:
            cap.width = max_w
        if kind == "user":
            side = bubble_side_margin(available_width)
            cap.margin = ft.Margin.only(left=side, right=sp.SM, top=4, bottom=4)
