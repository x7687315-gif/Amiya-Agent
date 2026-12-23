"""布局度量：把「窗口 / 分栏 / 气泡」的宽度关系收敛为纯函数。

背景（docs/20_UI_ADAPTATION_ISSUES.md 的 P1 / P2 / P5 / P7）：
这些数值原先散落在两处且互不联动——

- ``ui/app.py``：``LEFT_MIN/LEFT_MAX = 180/560``、``RIGHT_MIN/RIGHT_MAX = 220/620``
  是**静态常量**，两边拉满（560+620=1180）恰好等于默认窗口宽，聊天区直接归零；
- ``ui/components/chat_bubble.py``：``max_width_ratio`` 是**死参数**（声明了从未
  使用），气泡靠 ``expand=bool(on_speak)`` 无条件撑满整行；两侧 64px margin 是
  「聊天区 ≥700px」时代的固定值。

结果是：窗口一窄或分栏一拖，四处同时失配。本模块把它们收敛成**纯函数**
（刻意不 import flet），目的有二：

1. **单一真源**：app（钳制）与 bubble（上限/边距）共用同一套计算，不再各写各的；
2. **可测**：不依赖 Flet 运行时即可写回归测试（见 tests/test_ui_layout_metrics.py）。
"""
from __future__ import annotations

from dataclasses import dataclass

# —— 结构常量（必须与控件实现保持一致）——
HANDLE_WIDTH = 9  # SplitHandle 竖条宽（ui/components/split_handle.py）
HANDLE_COUNT = 2  # 左栏|聊天区、聊天区|右栏 各一个手柄
CHAT_LIST_PADDING = 32  # ChatArea 的 ListView 左右 padding 各 sp.LG(16)

# —— 保底 / 下限 ——
CHAT_MIN_WIDTH = 420  # 聊天区（中间栏）最小可用宽度，含 list padding
LEFT_MIN = 220  # P5：身份行「头像 52 + 间距 + 名字」的最小舒适宽（原 180）
RIGHT_MIN = 220
LEFT_PREF_MAX = 560  # 静态偏好上限；实际还要再按窗口宽度动态收窄
RIGHT_PREF_MAX = 620

# —— 气泡 ——
BUBBLE_SIDE_MARGIN_MAX = 64  # 宽聊天区下的呼吸边距上限（原固定 64）
BUBBLE_SIDE_MARGIN_RATIO = 0.08  # 窄幅时按比例收缩（P7）
BUBBLE_LINE_CAP = 760  # P2 §7.3：大窗口阅读行宽上限（正文行长可控，720-800 区间）


def chat_column_width(
    window_width: float,
    left_width: float,
    right_width: float,
    handle_width: int = HANDLE_WIDTH,
    handle_count: int = HANDLE_COUNT,
) -> int:
    """中间栏（聊天区 Column）宽度。"""
    return int(window_width - left_width - right_width - handle_width * handle_count)


def chat_text_width(
    window_width: float,
    left_width: float,
    right_width: float,
    handle_width: int = HANDLE_WIDTH,
    handle_count: int = HANDLE_COUNT,
    list_padding: int = CHAT_LIST_PADDING,
) -> int:
    """聊天区内文本可用宽度（再扣掉 ListView 左右 padding）。

    气泡的 max_width 与 side_margin 都以这个值（而非窗口宽）为基准，
    因为气泡实际是画在 ListView 的 padding 之内的。
    """
    col = chat_column_width(window_width, left_width, right_width, handle_width, handle_count)
    return max(0, col - list_padding)


def bubble_side_margin(chat_width: float) -> int:
    """P7：气泡让位边距 = min(64, 聊天区宽 × 8%)。

    宽聊天区保持 64px 的呼吸感，窄幅自动收窄，避免吃掉本就不多的文本带宽。
    """
    if chat_width <= 0:
        return BUBBLE_SIDE_MARGIN_MAX  # 未知宽度：回退到原固定值
    return max(0, int(min(BUBBLE_SIDE_MARGIN_MAX, chat_width * BUBBLE_SIDE_MARGIN_RATIO)))


def bubble_max_width(
    chat_width: float,
    ratio: float,
    reserved: float = 0,
    line_cap: int = BUBBLE_LINE_CAP,
) -> int:
    """P1：气泡内容宽度上限；P2 §7.3：大窗口加**阅读行宽绝对上限**。

    - 理想上限 = ``ratio × chat_width``（气泡最宽占聊天区的 75%/78%）；
    - 但气泡行里还站着头像/朗读键/间距（``reserved``），窄幅下 ``ratio × 宽``
      可能比"剩余空间"还大导致行溢出，故最终取
      ``min(ratio × chat_width, chat_width − reserved)``。
      宽幅下前者生效（保持设计比例），窄幅下后者生效（保证不溢出）。
    - 大窗口下 ``ratio × 宽`` 会产生过长正文行，再与 ``line_cap``（默认 760）
      取 min——最大化时行宽不无限增长（T3 Chat 等成熟前端同款策略）。

    返回 0 表示「不设上限」（调用方据此不写 width），用于宽度未知时
    回退到内容自适应，保持向后兼容。
    """
    if chat_width <= 0 or ratio <= 0:
        return 0
    by_ratio = int(chat_width * ratio)
    if reserved > 0:
        by_ratio = min(by_ratio, max(0, int(chat_width - reserved)))
    if line_cap > 0:
        by_ratio = min(by_ratio, line_cap)
    return max(0, by_ratio)


def clamp_left_width(
    desired: float,
    right_width: float,
    window_width: float,
    handle_width: int = HANDLE_WIDTH,
    handle_count: int = HANDLE_COUNT,
    chat_min: int = CHAT_MIN_WIDTH,
    left_min: int = LEFT_MIN,
    left_pref_max: int = LEFT_PREF_MAX,
) -> int:
    """P2：左栏宽度钳制，上限由窗口宽度动态推导。

    上限 = 窗口宽 − 右栏 − 手柄 − 聊天区保底，从而保证「左栏拖到底也压不死
    聊天区」。下限仍为 left_min：窗口过窄时宁可让聊天区略小于保底，也不让
    左栏塌缩到不可用（min 窗口 960 下两者可同时满足，见测试）。
    """
    dynamic_max = window_width - right_width - handle_width * handle_count - chat_min
    upper = max(left_min, min(left_pref_max, dynamic_max))
    return int(max(left_min, min(desired, upper)))


def clamp_right_width(
    desired: float,
    left_width: float,
    window_width: float,
    handle_width: int = HANDLE_WIDTH,
    handle_count: int = HANDLE_COUNT,
    chat_min: int = CHAT_MIN_WIDTH,
    right_min: int = RIGHT_MIN,
    right_pref_max: int = RIGHT_PREF_MAX,
) -> int:
    """P2：右栏宽度钳制（与 clamp_left_width 对称）。"""
    dynamic_max = window_width - left_width - handle_width * handle_count - chat_min
    upper = max(right_min, min(right_pref_max, dynamic_max))
    return int(max(right_min, min(desired, upper)))


def clamp_pair(
    left_width: float,
    right_width: float,
    window_width: float,
    **kwargs,
) -> tuple[int, int]:
    """同时钳制两侧，返回 (left, right)。顺序敏感：**先钳左、再钳右**。

    用于**校验持久化值**：换显示器 / 窗口变小后，上次保存的布局可能已非法
    （两侧之和超出当前窗口）。
    必须先钳左的原因：左栏被抬到地板值（LEFT_MIN）会吃掉聊天区宽度，若此时
    仍按**旧左栏**钳右，右栏会保留一个过大的值，聊天区最终跌破保底。先左后右
    保证右栏在「新左栏」的约束下收敛，聊天区恒 ≥ CHAT_MIN_WIDTH（见测试）。
    """
    left = clamp_left_width(left_width, right_width, window_width, **kwargs)
    right = clamp_right_width(right_width, left, window_width, **kwargs)
    return left, right


def window_width_of(page) -> int:
    """从 page 取当前窗口宽度；取不到时返回 0（调用方自行回退默认值）。

    容错原因：page.window.width 在某些平台/时机可能为 None（例如窗口尚未
    完成首次布局），此时不能让布局计算崩溃或产出负值。
    """
    try:
        width = getattr(getattr(page, "window", None), "width", None)
    except Exception:  # noqa: BLE001 - page 可能未就绪
        return 0
    if width is None:
        return 0
    try:
        return int(width)
    except (TypeError, ValueError):
        return 0


# ---------------------------------------------------------------------------
# 可见布局解析（计划一 §5.1–§5.3 / 提交 3）：偏好与实际宽度分离
# ---------------------------------------------------------------------------

LAYOUT_MODE_LEGACY = "legacy"      # 旧三栏：左 │ 聊天 │ 右（回退模式）
LAYOUT_MODE_CHAT_ONLY = "chat"     # 新布局：仅聊天与壁纸（侧栏全收）
LAYOUT_MODE_LEFT = "left"          # 新布局：仅展开角色栏
LAYOUT_MODE_RIGHT = "right"        # 新布局：仅展开记忆栏
LAYOUT_MODES = (LAYOUT_MODE_LEGACY, LAYOUT_MODE_CHAT_ONLY, LAYOUT_MODE_LEFT, LAYOUT_MODE_RIGHT)

# 舞台/聊天区在各模式下的最小可用宽度（约束不可满足时允许低于它，但调用方
# 必须能看到实际值并做降级呈现，而不是假装保住了）。
CHAT_MIN_DEFAULT = CHAT_MIN_WIDTH


@dataclass(frozen=True)
class LayoutSnapshot:
    """一次布局解析的不可变结果（计划一 §5.3）。

    这是 UI 布局数据，不是 AgentState——不含 Emotion/Memory/TTS。
    """

    mode: str                 # LAYOUT_MODE_* 之一
    left_visible: bool
    right_visible: bool
    left_width: int           # 实际生效宽度（隐藏时为 0）
    right_width: int
    handle_count: int
    chat_column_width: int    # 中栏宽度（含 list padding 之前的口径同旧函数）
    chat_text_width: int      # 聊天文本可用宽（≥0；可能低于保底，见 degraded）
    chat_min_respected: bool = True  # False = 约束不可满足，聊天区低于保底


def handle_count_for(mode: str) -> int:
    """手柄数量由布局模式决定（§5.2 表）。"""
    if mode == LAYOUT_MODE_LEGACY:
        return 2
    if mode in (LAYOUT_MODE_LEFT, LAYOUT_MODE_RIGHT):
        return 1
    return 0


def resolve_layout(
    mode: str,
    window_width: float,
    left_pref: float,
    right_pref: float,
    *,
    handle_width: int = HANDLE_WIDTH,
    list_padding: int = CHAT_LIST_PADDING,
    chat_min: int = CHAT_MIN_DEFAULT,
    left_min: int = LEFT_MIN,
    right_min: int = RIGHT_MIN,
    left_pref_max: int = LEFT_PREF_MAX,
    right_pref_max: int = RIGHT_PREF_MAX,
) -> LayoutSnapshot:
    """由布局模式 + 窗口宽 + **偏好**宽度解析出实际布局（单一真源入口）。

    规则：
    - 未知模式按 chat（最保守）处理；
    - 隐藏侧栏的实际宽度为 0，**偏好宽度原样保留**（绝不因隐藏写 0）；
    - 展开的侧栏先按偏好取值，再按「窗口 − 对侧(实际或偏好) − 手柄 − 聊天保底」
      收窄到不超过偏好上限；旧三栏模式沿用 clamp_pair 的先左后右次序；
    - 聊天文本宽恒 ≥0；约束不可满足时 chat_min_respected=False 交由调用方降级。
    """
    if mode not in LAYOUT_MODES:
        mode = LAYOUT_MODE_CHAT_ONLY
    window_width = max(0.0, float(window_width))
    left_pref = max(0.0, float(left_pref))
    right_pref = max(0.0, float(right_pref))
    handle_count = handle_count_for(mode)
    handle_total = handle_width * handle_count

    if mode == LAYOUT_MODE_CHAT_ONLY:
        left = right = 0
    elif mode == LAYOUT_MODE_LEFT:
        right = 0
        budget = window_width - handle_total - chat_min
        upper = max(left_min, min(left_pref_max, budget))
        left = int(max(left_min, min(left_pref, upper)))
    elif mode == LAYOUT_MODE_RIGHT:
        left = 0
        budget = window_width - handle_total - chat_min
        upper = max(right_min, min(right_pref_max, budget))
        right = int(max(right_min, min(right_pref, upper)))
    else:  # legacy 三栏：先左后右（与 clamp_pair 同序）
        left = clamp_left_width(
            left_pref, right_pref, window_width,
            handle_width=handle_width, handle_count=handle_count,
            chat_min=chat_min, left_min=left_min, left_pref_max=left_pref_max,
        )
        right = clamp_right_width(
            right_pref, left, window_width,
            handle_width=handle_width, handle_count=handle_count,
            chat_min=chat_min, right_min=right_min, right_pref_max=right_pref_max,
        )

    chat_col = chat_column_width(
        window_width, left, right, handle_width=handle_width, handle_count=handle_count
    )
    chat_text = max(0, chat_col - list_padding)
    return LayoutSnapshot(
        mode=mode,
        left_visible=mode in (LAYOUT_MODE_LEGACY, LAYOUT_MODE_LEFT),
        right_visible=mode in (LAYOUT_MODE_LEGACY, LAYOUT_MODE_RIGHT),
        left_width=left,
        right_width=right,
        handle_count=handle_count,
        chat_column_width=chat_col,
        chat_text_width=chat_text,
        # chat_min 是「列宽」口径（与 clamp_* 的保底一致，padding 之前）
        chat_min_respected=chat_col >= chat_min,
    )
