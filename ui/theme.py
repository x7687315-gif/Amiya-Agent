"""Design Token：amiya-agent v3 视觉系统（Liquid Glass 磨砂玻璃 + Material 3 色阶层级）。

重要（Flet 0.86.5 / Flutter 渲染规范）：
- Flutter 仅原生解析 `#RRGGBB` 与 8 位 `#AARRGGBB` 十六进制透明度色值，
  **禁止**将 CSS `rgba(...)` 直接赋给 Flet 控件的 bgcolor / border / BoxShadow
  （否则 Flutter 会回退渲染为纯黑 #000000）。
- 保留 `SHADOW` 字段仅为兼容旧测试；实际渲染投影一律使用 `SHADOW_HEX`。
"""
from __future__ import annotations

from dataclasses import dataclass, fields

import flet as ft


# 便捷对齐常量（Flet 0.86 不再提供 ft.alignment.center 等预设）
ALIGN_CENTER = ft.alignment.Alignment(0, 0)
ALIGN_CENTER_RIGHT = ft.alignment.Alignment(1, 0)
ALIGN_CENTER_LEFT = ft.alignment.Alignment(-1, 0)
ALIGN_TOP_CENTER = ft.alignment.Alignment(0, -1)

# 真实 BackdropFilter 高斯磨砂预设（对应 v3 HTML backdrop-filter: blur(...)）
GLASS_BLUR = ft.Blur(18, 18, ft.BlurTileMode.CLAMP)
GLASS_BLUR_STRONG = ft.Blur(22, 22, ft.BlurTileMode.CLAMP)
GLASS_BLUR_SOFT = ft.Blur(12, 12, ft.BlurTileMode.CLAMP)


@dataclass(frozen=True)
class Colors:
    """配色 Token（默认：日间晨光雏菊 / 暖白磨砂玻璃，对应 v3 HTML 日间色板）。"""

    PRIMARY: str = "#7C6BC4"  # 助手紫（降饱和）
    PRIMARY_LIGHT: str = "#EDE9FA"  # 浅紫高亮
    PRIMARY_DARK: str = "#5E4FA3"  # Hover / Pressed
    PRIMARY_SOFT: str = "#1F7C6BC4"  # 12% 淡紫柔底（#AARRGGBB）
    ON_PRIMARY: str = "#FFFFFF"  # 紫色上的文字/图标

    BG: str = "#FAF9F6"  # 暖白极简画布
    SURFACE: str = "#FFFFFF"  # 纯白表面
    SURFACE_SECONDARY: str = "#F3F1EC"  # 暖石浅底（Surface Low）
    SURFACE_GLASS: str = "#D9FFFFFF"  # 85% 亮透白玻璃

    # —— v3 真实 #AARRGGBB 磨砂控制层与双阶段阅读柔纱 ——
    GLASS_CONTROL: str = "#ADFCFAF6"  # 68% 顶栏 / 轻磨砂控制层（对应 v3 HTML）
    GLASS_STRONG: str = "#C7FFFFFF"  # 78% 悬浮输入舱 / 日期胶囊
    GLASS_THUMB: str = "#F5FFFFFF"  # 96% 顶栏激活按钮（工作台 / 壁纸）白玻璃胶囊
    GLASS_BORDER: str = "#EBFFFFFF"  # 92% 镜面高光内边
    GLASS_OUTLINE: str = "#141D1D22"  # 8% 极细结构轮廓线
    GLASS_SIDEBAR: str = "#C2F7F5F0"  # 76% 左右抽屉柔砂玻璃
    VEIL_EMPTY: str = "#1EFCFAF5"  # 12% 空对话通透柔纱（完整赏壁纸）
    VEIL_CHAT: str = "#9EFCFAF6"  # 62% 对话阅读柔纱（清晰不刺眼）
    SEGMENT_TRACK: str = "#B8ECE9E2"  # 72% 分段控制器底托
    HAIRLINE: str = "#121C1D22"  # 7% 极淡分隔线（取代重边框）

    # —— v3 独立「联网」天蓝强调色 ——
    WEB_ACCENT: str = "#2F7DB2"
    WEB_SOFT: str = "#242F7DB2"  # 14% 天蓝浅底
    WEB_BORDER: str = "#522F7DB2"  # 32% 天蓝细边

    # —— v3 聊天气泡玻璃表面 ——
    USER_BUBBLE_GLASS: str = "#E0EFECE6"  # 暖石柔雾气泡
    AMIYA_BUBBLE_GLASS: str = "#D6FFFFFF"  # 亮白阅读玻璃层

    BORDER: str = "#EAE8E2"  # 暖灰 1px 极细描边
    BORDER_STRONG: str = "#DBD8CF"  # 较强描边

    TEXT_PRIMARY: str = "#1E1E24"  # 炭黑正文
    TEXT_SECONDARY: str = "#53555F"  # 辅助说明
    TEXT_MUTED: str = "#848692"  # 占位符、弱提示

    SUCCESS: str = "#22C55E"  # 在线状态点
    ERROR: str = "#EF4444"  # 错误提示
    ERROR_SURFACE: str = "#1FD64545"  # 12% 危险浅底
    WARN_SOFT: str = "#24D47E27"  # 14% 告警/降级柔和底色
    SHADOW: str = "rgba(31, 31, 46, 0.12)"  # 兼容旧测试，渲染请用 SHADOW_HEX
    SHADOW_HEX: str = "#1A181822"  # 10% 极轻弥散投影（Flutter 安全 #AARRGGBB）

    # —— 情绪状态色 ——
    STATE_CALM: str = "#8FBF9F"
    STATE_THINKING: str = "#7C6BC4"
    STATE_WORRIED: str = "#E0A458"
    STATE_HAPPY: str = "#E58FA8"

    # —— 信赖度 ——
    TRUST_LOW: str = "#C9C3E0"
    TRUST_HIGH: str = "#7C6BC4"

    # —— 舰桥强调 ——
    BRIDGE_ACCENT: str = "#7FB8C4"

    # —— 消息表面（兼容既有单测）——
    MESSAGE_SURFACE: str = "#FFFEFC"
    USER_MESSAGE_SURFACE: str = "#EEEBF7"
    HOVER_SURFACE: str = "#F3F1F8"
    PRESSED_SURFACE: str = "#E9E5F2"
    FOCUS: str = "#B9AEE0"

    # —— 状态灯三级语义 ——
    STATUS_OK: str = "#22C55E"
    STATUS_WARN: str = "#E0A458"
    STATUS_BAD: str = "#EF4444"


# v3 日/夜双主题预设（严格使用 #AARRGGBB，与 v3 HTML 1-to-1 对应）
DAY_COLORS = Colors()

NIGHT_COLORS = Colors(
    PRIMARY="#E6AE74",  # 夜间暖月金强调色（呼应星夜抱月壁纸）
    PRIMARY_LIGHT="#33E6AE74",
    PRIMARY_DARK="#F0BC86",
    PRIMARY_SOFT="#2EE6AE74",
    ON_PRIMARY="#1B1714",
    BG="#16151A",  # 深炭夜空画布
    SURFACE="#212028",  # 深烟熏表面
    SURFACE_SECONDARY="#282630",
    SURFACE_GLASS="#B81A191F",
    GLASS_CONTROL="#8A16151A",  # 54% 烟熏顶栏（对应 v3 HTML）
    GLASS_STRONG="#A81A191F",  # 66% 烟熏悬浮输入舱 / 日期胶囊
    GLASS_THUMB="#DB3A3642",  # 86% 夜间激活按钮烟熏玻璃胶囊
    GLASS_BORDER="#2EFFF2E0",  # 18% 暖月光镜面细边
    GLASS_OUTLINE="#1AFFF2E0",  # 10% 暖微轮廓
    GLASS_SIDEBAR="#9E16151A",  # 62% 烟熏侧栏
    VEIL_EMPTY="#2E16151A",  # 18% 空对话星夜暗角
    VEIL_CHAT="#A6141318",  # 65% 夜间对话阅读柔纱
    SEGMENT_TRACK="#9E26242C",  # 62% 烟熏分段底托
    HAIRLINE="#1AFFF4E8",  # 10% 暖白极细分隔线
    WEB_ACCENT="#8AC4EE",
    WEB_SOFT="#2E8AC4EE",
    WEB_BORDER="#598AC4EE",
    USER_BUBBLE_GLASS="#CC2E2A34",
    AMIYA_BUBBLE_GLASS="#B818171E",
    BORDER="#312F3B",
    BORDER_STRONG="#454252",
    TEXT_PRIMARY="#F5F2EE",
    TEXT_SECONDARY="#C2BCB6",
    TEXT_MUTED="#8E8884",
    SUCCESS="#55C994",
    ERROR="#F17070",
    ERROR_SURFACE="#2EF17070",
    WARN_SOFT="#2EF0AE62",
    SHADOW="rgba(0, 0, 0, 0.42)",
    SHADOW_HEX="#73000000",  # 45% 深影
    STATE_CALM="#55C994",
    STATE_THINKING="#E6AE74",
    STATE_WORRIED="#F0AE62",
    STATE_HAPPY="#F472B6",
    TRUST_LOW="#4B445C",
    TRUST_HIGH="#E6AE74",
    BRIDGE_ACCENT="#67B8C8",
    MESSAGE_SURFACE="#1E1D24",
    USER_MESSAGE_SURFACE="#2E2A34",
    HOVER_SURFACE="#2B2934",
    PRESSED_SURFACE="#343140",
    FOCUS="#E6AE74",
    STATUS_OK="#55C994",
    STATUS_WARN="#F0AE62",
    STATUS_BAD="#F17070",
)


@dataclass(frozen=True)
class Typography:
    """字号与字重 Token（行高对齐 v3 HTML 1.65）。"""

    DISPLAY: int = 24
    HEADLINE: int = 18
    TITLE: int = 16
    BODY: int = 14
    CAPTION: int = 12
    TINY: int = 11
    LINE_HEIGHT: float = 1.65

    WEIGHT_NORMAL: str = "normal"
    WEIGHT_BOLD: str = "bold"
    WEIGHT_500: str = "w500"


@dataclass(frozen=True)
class Spacing:
    """间距 Token（4/8/12/16/24 网格）。"""

    XS: int = 4
    SM: int = 8
    MD: int = 12
    LG: int = 16
    XL: int = 24
    XXL: int = 32


@dataclass(frozen=True)
class Radius:
    """圆角 Token。"""

    SM: int = 8
    MD: int = 12
    LG: int = 16
    FULL: int = 9999


@dataclass(frozen=True)
class Layout:
    """布局常量。"""

    HEADER_HEIGHT: int = 60
    INPUT_BAR_MIN_HEIGHT: int = 72
    WINDOW_WIDTH: int = 1180
    WINDOW_HEIGHT: int = 760
    WINDOW_MIN_WIDTH: int = 960
    WINDOW_MIN_HEIGHT: int = 640
    DRAWER_WIDTH: int = 320
    DRAWER_MAX_WIDTH_RATIO: float = 0.7
    USER_BUBBLE_MAX_RATIO: float = 0.75
    AI_BUBBLE_MAX_RATIO: float = 0.78
    AI_AVATAR_TEXT: str = "阿"
    USER_AVATAR_TEXT: str = "博"
    LEFT_COL_WIDTH: int = 260
    RIGHT_COL_WIDTH: int = 300
    COLUMN_GAP: int = 0

    INPUT_MAX_LENGTH: int = 2000
    SCROLL_DURATION: int = 200
    SCROLL_DURATION_FAST: int = 100
    BUBBLE_TAIL: int = 4
    HEADER_PAD_Y: int = 10


@dataclass(frozen=True)
class Animations:
    """动效时长与曲线 Token。"""

    FAST: int = 150
    NORMAL: int = 200
    SLOW: int = 250
    EASE_OUT: str = "easeOut"
    EASE_IN_OUT: str = "easeInOut"

    STAGGER: int = 80
    PULSE_MS: int = 1200
    BREATH_MS: int = 8000


FONT_FAMILY = "Microsoft YaHei UI"
FONT_MONO = "Consolas"


@dataclass(frozen=True)
class EmotionState:
    """情绪状态（供左栏状态与头像切换）。"""

    key: str
    emoji: str
    label: str
    color: str


c = Colors()
t = Typography()
sp = Spacing()
r = Radius()
layout = Layout()
anim = Animations()

EMOTIONS: dict[str, EmotionState] = {
    "calm": EmotionState("calm", "🌱", "平静", c.STATE_CALM),
    "thinking": EmotionState("thinking", "🤔", "思考", c.STATE_THINKING),
    "worried": EmotionState("worried", "😟", "担忧", c.STATE_WORRIED),
    "happy": EmotionState("happy", "🙂", "愉悦", c.STATE_HAPPY),
}

DEFAULT_EMOTION = "calm"


def apply_skin(colors: Colors) -> None:
    """把皮肤色板原地写入单例 ``c``。"""
    for f in fields(Colors):
        object.__setattr__(c, f.name, getattr(colors, f.name))
    for key, state in EMOTIONS.items():
        EMOTIONS[key] = EmotionState(
            state.key, state.emoji, state.label, getattr(c, f"STATE_{key.upper()}")
        )
