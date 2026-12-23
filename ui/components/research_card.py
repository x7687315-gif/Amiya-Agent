"""ResearchCard：一次联网检索的过程与来源卡片（2.x Phase 4B）。

与 RunCard 的区别（不要合并）：
- RunCard 展示**本地工具执行**（可审批、可取消、逐步事件）；
- ResearchCard 展示**服务端工具**（DeepSeek 侧闭环、不可取消、只有开始/结束两态）。
两者视觉同族但语义不同，合并会让「能不能取消/审批」这类状态互相污染。

诚实约束：服务端请求是非流式的，**拿不到逐条进度**，所以卡片只有一个「检索中…」
状态，完成时一次性填入调用与来源。不伪造进度条。
"""
from __future__ import annotations

from typing import Callable, Optional

import flet as ft

from core.application.research import ResearchResult
from ui.theme import ALIGN_CENTER_LEFT, FONT_MONO, c, r, sp, t

_MAX_SOURCES = 6


class ResearchCard(ft.Container):
    """联网检索卡片：标题 + 调用行 + 来源列表。"""

    def __init__(
        self,
        *,
        available_width: float = 0.0,
        title: str = "联网检索",
        on_open_url: Optional[Callable[[str], None]] = None,
    ) -> None:
        super().__init__()
        self._on_open_url = on_open_url
        self._finished = False

        self._spinner = ft.ProgressRing(width=14, height=14, stroke_width=2, color=c.PRIMARY)
        self._done_icon = ft.Icon(ft.Icons.CHECK_CIRCLE_ROUNDED, size=16, color=c.SUCCESS,
                                  visible=False)
        self._fail_icon = ft.Icon(ft.Icons.ERROR_OUTLINE_ROUNDED, size=16, color=c.ERROR,
                                  visible=False)
        self._status = ft.Text("正在检索…", size=t.CAPTION, color=c.TEXT_SECONDARY)
        self._calls = ft.Column(spacing=sp.XS, tight=True)
        self._sources = ft.Column(spacing=sp.XS, tight=True)
        self._sources_title = ft.Text("", size=t.TINY, color=c.TEXT_MUTED, visible=False)

        self.content = ft.Column(
            [
                ft.Row(
                    [ft.Icon(ft.Icons.PUBLIC_ROUNDED, size=14, color=c.PRIMARY),
                     ft.Text(title, size=t.CAPTION, weight=ft.FontWeight.BOLD,
                             color=c.TEXT_PRIMARY)],
                    spacing=sp.XS,
                ),
                ft.Row(
                    [
                        ft.Container(
                            content=ft.Stack([self._spinner, self._done_icon, self._fail_icon],
                                             width=16, height=16),
                            width=16, height=16, alignment=ALIGN_CENTER_LEFT,
                        ),
                        self._status,
                    ],
                    spacing=sp.SM,
                    vertical_alignment=ft.CrossAxisAlignment.CENTER,
                ),
                self._calls,
                self._sources_title,
                self._sources,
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
        try:
            width = max(0.0, float(available_width or 0))
        except (TypeError, ValueError):
            width = 0.0
        self.width = width if width > 0 else None

    def complete(self, result: ResearchResult) -> None:
        """填入结果（调用行 + 来源）并切终态。幂等。"""
        if self._finished:
            return
        self._finished = True
        self._spinner.visible = False

        ok = bool(result.ok)
        self._done_icon.visible = ok
        self._fail_icon.visible = not ok
        if ok:
            # 没有服务端调用 = 模型没查就答了。必须区别于"查完答了"，
            # 否则用户会以为检索生效（2026-11-25 实机就是这么被误导的）。
            suffix = {"continued": " · 延续上次检索",
                      "restarted": " · 已重新检索"}.get(result.session_state, "")
            if not result.calls:
                self._status.value = "已完成（模型未调用搜索）" + suffix
                self._status.color = c.STATUS_WARN
            else:
                self._status.value = "已完成" + suffix
                self._status.color = c.SUCCESS
        else:
            # 卡片只放一句话；完整报文在日志里（气泡另有友好文案）
            self._status.value = (result.error or "检索失败")[:60]
            self._status.color = c.ERROR

        for row in result.calls:
            self._calls.controls.append(self._call_row(row))

        sources = list(result.sources or [])
        if sources:
            self._sources_title.value = f"来源（{len(sources)}）"
            self._sources_title.visible = True
            for idx, src in enumerate(sources[:_MAX_SOURCES], start=1):
                self._sources.controls.append(self._source_row(idx, src))
            if len(sources) > _MAX_SOURCES:
                self._sources.controls.append(
                    ft.Text(f"… 另有 {len(sources) - _MAX_SOURCES} 条",
                            size=t.TINY, color=c.TEXT_MUTED))
        self._safe_update()

    def fail(self, message: str) -> None:
        """兜底失败（Runner 之外的异常）。"""
        self.complete(ResearchResult(False, error=message or "联网检索失败"))

    # ----- 内部 -----
    def _call_row(self, row) -> ft.Control:
        icon = ft.Icon(
            ft.Icons.CHECK_ROUNDED if row.ok else ft.Icons.CLOSE_ROUNDED,
            size=13,
            color=c.SUCCESS if row.ok else c.ERROR,
        )
        return ft.Row(
            [
                icon,
                ft.Text(row.label, size=t.CAPTION, color=c.TEXT_PRIMARY,
                        max_lines=1, overflow=ft.TextOverflow.ELLIPSIS, expand=True),
                ft.Text(row.detail, size=t.TINY, color=c.TEXT_MUTED,
                        font_family=FONT_MONO, max_lines=1,
                        overflow=ft.TextOverflow.ELLIPSIS),
            ],
            spacing=sp.SM,
            vertical_alignment=ft.CrossAxisAlignment.CENTER,
        )

    def _source_row(self, idx: int, src) -> ft.Control:
        title = (src.title or src.url).strip()
        controls: list[ft.Control] = [
            ft.Text(f"{idx}.", size=t.TINY, color=c.TEXT_MUTED, font_family=FONT_MONO),
            ft.Column(
                [
                    ft.Text(title, size=t.TINY, color=c.TEXT_PRIMARY, max_lines=1,
                            overflow=ft.TextOverflow.ELLIPSIS),
                    # URL 用可选文本呈现：本阶段不引入外部浏览器启动依赖，
                    # 用户可直接选中复制（比一个点了没反应的「打开」按钮诚实）。
                    ft.Text(src.url, size=t.TINY, color=c.TEXT_MUTED,
                            font_family=FONT_MONO, selectable=True, max_lines=1,
                            overflow=ft.TextOverflow.ELLIPSIS),
                ],
                spacing=0,
                tight=True,
                expand=True,
            ),
        ]
        return ft.Row(controls, spacing=sp.XS,
                      vertical_alignment=ft.CrossAxisAlignment.START)

    def _safe_update(self) -> None:
        try:
            self.update()
        except Exception:  # noqa: BLE001 - 未挂载/已摘除
            pass
