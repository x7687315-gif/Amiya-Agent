"""空态占位组件（v3 纯净壁纸模式：不遮挡中央壁纸，完全透明留白）。"""
from __future__ import annotations

import flet as ft

from ui.design.avatar_provider import AvatarProvider


class EmptyState(ft.Container):
    """无消息时的完全透明占位，让用户完整欣赏中央壁纸。"""

    def __init__(self, persona, avatar_provider: AvatarProvider | None = None) -> None:
        super().__init__()
        self.persona = persona
        self.expand = True
        self.bgcolor = "transparent"
        self.content = ft.Container(expand=True, bgcolor="transparent")
