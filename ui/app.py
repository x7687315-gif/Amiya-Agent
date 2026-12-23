"""Flet 桌面 UI：助手三栏界面（浅色几何极简 + 本地舰桥基调）。

要点：
- 三栏布局：左「角色状态」/ 中「聊天区」/ 右「记忆档案」，传达存在感（Presence）。
- 用 page.run_thread 把 LLM 调用挪到后台，UI 不阻塞。
- 流式逐字更新气泡；思考态覆盖层外显 RAG 检索过程。
- 启动时显示空态欢迎区，不自动发送主动问候。
- API Key 缺失时显示明确错误，不把故障伪装成台词。
- 舰桥基调：极淡青色光晕呼吸作为背景动态元素（克制）。
"""
from __future__ import annotations

import asyncio
import json
import logging
import os
import sys
import threading
import time
from datetime import datetime
from typing import Callable, Optional

# 允许 `python ui/app.py` 直接运行（把项目根加入 path）
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import flet as ft  # noqa: E402

from config import ConfigError, load_settings, persist_ui_layout, persist_ui_skin  # noqa: E402
from core.agent import Agent
from core.governance import DeterministicOutputGuard, EvolutionProposalGate, MonotonicSessionGuard  # noqa: E402
from core.application import (  # noqa: E402  (2.x Phase 4/5：行动与联网)
    ResearchRunner,
    build_backend,
)
from core.application.research import friendly_error  # noqa: E402
from core.llm_client import DeepSeekLLMClient, server_tool_declarations  # noqa: E402
from core.runtime import EventType, RunStatus  # noqa: E402
from core.tools.permissions import ApprovalOutcome  # noqa: E402
from core.memory import (  # noqa: E402
    ExtractionEngine,
    MemoryExtractor,
    MemoryManager,
    SQLiteMemoryStore,
    get_embedder,
)
from core.knowledge import build_knowledge_manager  # noqa: E402
from core.persona import load_persona  # noqa: E402
from core.scheduler import TaskScheduler  # noqa: E402
from core.skills import SkillRegistry  # noqa: E402
from core.tasks import TaskRepository  # noqa: E402
from core.tts.service import TTSService  # noqa: E402
from core.tts.player import AudioPlayer  # noqa: E402
from ui.components.chat_area import ChatArea  # noqa: E402
from ui.components.date_nav import DateNav  # noqa: E402
from ui.components.header import Header  # noqa: E402
from ui.components.input_bar import InputBar  # noqa: E402
from ui.components.memory_panel import MemoryPanel  # noqa: E402
from ui.components.persona_drawer import PersonaDrawer  # noqa: E402
from ui.components.persona_status import PersonaStatusPanel  # noqa: E402
from ui.components.speaker import MuteState  # noqa: E402
from ui.components.split_handle import SplitHandle  # noqa: E402
from ui.components.task_panel import TaskPanel  # noqa: E402
from ui.components.tts_status import TTSStatusBanner, TTSStatusState  # noqa: E402
from ui.design.avatar_provider import AvatarProvider  # noqa: E402
from ui.design.skin import DEFAULT_SKINS_DIR, SkinContext, bootstrap_skin  # noqa: E402
from ui.theme import (  # noqa: E402
    ALIGN_CENTER,
    DAY_COLORS,
    FONT_FAMILY,
    FONT_MONO,
    GLASS_BLUR_STRONG,
    NIGHT_COLORS,
    apply_skin,
    c,
    layout,
    r,
    sp,
    t,
    anim,
)
from ui.layout_metrics import (  # noqa: E402
    LAYOUT_MODE_CHAT_ONLY,
    LAYOUT_MODE_LEFT,
    LAYOUT_MODE_LEGACY,
    LAYOUT_MODE_RIGHT,
    LAYOUT_MODES,
    chat_column_width,
    chat_text_width,
    clamp_pair,
    resolve_layout,
    window_width_of,
)

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger("amiya")


class AssistantApp:
    def __init__(self) -> None:
        self.page: ft.Page | None = None
        self.agent: Agent | None = None
        self.avatar_provider: "AvatarProvider | None" = None
        self._persona = None  # run() 后有值；运行时换肤重建用
        self._rebuilding = False  # 运行时换肤重建中（防重入）
        self._generating = False  # 回复生成中（单一 busy 真源：导航/换肤据此让位）
        # 可调分栏（用户需求：聊天框尺寸/位置手动调节）
        self._left_width = 260   # 实际生效宽度（由 _apply_layout 解析）
        self._right_width = 300
        # P1 提交 3/4：偏好宽度（用户选择，隐藏侧栏也保留）与布局模式
        self._left_pref = 260
        self._right_pref = 300
        self._layout_mode = LAYOUT_MODE_LEGACY  # run() 里按 UI_LAYOUT 覆盖
        self._handle_left: SplitHandle | None = None
        self._handle_right: SplitHandle | None = None
        self.body: ft.Row | None = None
        self._skin_ctx: "SkinContext | None" = None
        self.header: Header | None = None
        self.persona_status: PersonaStatusPanel | None = None
        self.chat_area: ChatArea | None = None
        self.input_bar: InputBar | None = None
        self.date_nav: DateNav | None = None
        self.memory_panel: MemoryPanel | None = None
        # self.middle：内容列为 Column（无壁纸皮肤）或 Stack（壁纸层 + 内容列）
        self.drawer: PersonaDrawer | None = None
        self._session_start: float = 0.0
        # 语音链路默认值：保证 run() 之前访问这些属性也不崩（测试可注入替换）。
        # tts 默认 None——未 run 就点朗读属异常路径，静默跳过而非 AttributeError。
        self.mute_state = MuteState()
        self.player = AudioPlayer()
        self.tts: TTSService | None = None
        self.tts_state = TTSStatusState()  # 合成/播放忙碌态（🔊 转圈外显）
        self.tts_banner: TTSStatusBanner | None = None  # TTS 不可用提示条
        self._tts_voice = "amiya"
        self._tts_lang = "zh"
        self._tts_enabled = True  # run() 前的安全默认：语音视为可用
        # 朗读互斥锁：🔊 的 disabled 由后台线程改 Flet 控件实现，UI 生效有延迟，
        # 快速双击会两次进入 _speak → 合成两次、排队播两遍。逻辑层串行化兜底。
        self._speak_lock = threading.Lock()
        self._settings = None
        self._memory = None
        self._extract_callback = None
        self._view_day: str | None = None  # 当前浏览日（显式状态，计划一 §7.3）
        # 2.x Phase 5：任务路径（Runtime）运行时状态
        self._runtime_stack = None
        self._runtime_enabled = False
        self._task_runner: TaskRunner | None = None
        self._approval_bridge: ApprovalBridge | None = None
        self._run_card = None  # 当前 Run 的卡片（同一时刻最多一个 Run）
        self._task_panel = None  # 任务清单弹窗（Phase 5C）
        self._memory_warned = False  # 记忆写入降级只提示一次
        self._research_runner = None  # 联网研究（Phase 4B）
        self._research_card = None
        self._scheduler = None  # 到期任务提醒（Phase 7）
        # 检索健康探针：embedding 失败时检索会"静默为空"，必须主动自检并外显
        self._health_checks: "list[tuple[str, object]]" = []
        self._retrieval_issue_reported = False
        # v3 视觉状态：日/夜双壁纸 + 纯净极简切换 + 双阶段阅读柔纱
        self._wallpaper_enabled: bool = True
        self._is_night_theme: bool = False
        self._theme_override: str | None = None  # "day" | "night" | None
        self._veil_layer: ft.Container | None = None

    def run(self, page: ft.Page) -> None:
        self.page = page
        try:
            page.on_disconnect = lambda _e: self.shutdown()
        except Exception:  # noqa: BLE001 - 部分 Flet 测试替身无此属性
            pass
        try:
            settings = load_settings()
        except ConfigError as e:
            self._fatal(str(e))
            return

        try:
            persona = load_persona()
            self._persona = persona  # 运行时换肤重建 UI 需要
        except Exception as e:  # noqa: BLE001
            logger.exception("人格加载失败")
            self._fatal(f"人格配置加载失败：{e}")
            return

        # 后端装配统一委托给 application 层组合根 build_backend（H8）。
        # 皮肤系统仍由 UI 层基于 memory.state() 单独初始化，保持单向依赖。
        backend = build_backend(
            settings,
            persona,
            on_phase=self._on_phase,
            on_retrieval=self._on_retrieval,
            on_reply_complete=self._on_reply_complete,
            request_approval=self._request_approval,
            on_task_due=self._on_task_due,
        )
        memory = backend.memory
        self._health_checks = backend.health_checks
        self._research_llm = backend.research_llm
        self._skills = backend.skills
        self.agent = backend.agent
        self._research_runner = backend.research_runner
        self._runtime_stack = backend.runtime_stack
        self._task_runner = backend.task_runner
        self._approval_bridge = backend.approval_bridge
        self._monotonic_guard = backend.monotonic_guard
        self._scheduler = backend.scheduler
        self._proposal_gate = (
            getattr(backend.extractor, "_proposal_gate", None)
            if backend.extractor is not None else None
        )
        self._runtime_enabled = settings.runtime_enabled
        self._task_panel = (
            TaskPanel(self._runtime_stack.tasks) if self._runtime_stack is not None else None
        )

        # 皮肤系统：初始化归属 bootstrap 层，app.py 只消费 SkinContext（计划 §7）。
        # 一次性 apply_skin 必须发生在 _apply_page_style/_build_ui 读取 c 之前。
        # Skin 只读取情绪，绝不写回 Agent（红线：单向，Skin 不影响 Agent 行为）。
        agent_state = None
        if memory is not None:
            try:
                agent_state = memory.state()
            except Exception as e:  # noqa: BLE001
                logger.warning("读取 persona_state 失败（皮肤情绪联动降级）：%s", e)
                agent_state = None
        self._skin_ctx = bootstrap_skin(settings, agent_state=agent_state)
        # v3 重构：启动时锁定 v3 日/夜色板，避免旧皮肤黄/灰配色污染磨砂界面
        apply_skin(NIGHT_COLORS if self._is_night_theme else DAY_COLORS)
        self.avatar_provider = self._skin_ctx.avatar_provider

        # 记忆整理回调（M3）：仅当抽取引擎可用时，面板「让助手整理候选」按钮才生效。
        # 点击后后台线程调 Agent.extract_now（AI 只提议 candidate），人再走 M3.2 拍板。
        self._extract_callback = self._make_extract_callback()

        # M3 语音朗读链路：与 Agent / LLM 完全解耦，失败降级不致命。
        # - MuteState：全局语音开关（observable，默认开）。
        # - AudioPlayer：本地 wav 播放（winsound 后端，零依赖，FIFO 串行）。
        # - TTSService：薄 HTTP 客户端，把文本送去已运行的 GPT-SoVITS API。
        # - voice / lang 来自 .env（TTS_VOICE / TTS_TEXT_LANG），换声音不改代码。
        # P3：TTS_ENABLED=0 → 语音功能整体关闭（区别于会话级静音）：
        # 以"已静音"启动 MuteState（🔊 按钮自动隐藏），并隐藏顶栏语音控件；_speak 另设总闸。
        self._tts_enabled = settings.tts_enabled
        self.mute_state = MuteState(muted=not settings.tts_enabled)
        self.player = AudioPlayer()
        self.tts = TTSService()  # 默认加载 amiya 语音档案
        self._tts_voice = settings.tts_voice
        self._tts_lang = settings.tts_text_lang
        self._settings = settings
        # 可调分栏：从配置恢复**偏好宽度**（越界值钳回合法区间）。
        # P2：按**默认窗口宽**重校一次——换显示器/窗口变小后，上次持久化的布局
        # 可能已非法。此时 page 尚未挂载，故以 layout.WINDOW_WIDTH 为基准；
        # 真实窗口宽就绪后 _apply_layout / on_resize 会再校。
        self._left_pref, self._right_pref = clamp_pair(
            int(settings.ui_left_width),
            int(settings.ui_right_width),
            layout.WINDOW_WIDTH,
        )
        # P1 提交 4/5：布局模式。UI_LAYOUT 语义：legacy=旧三栏（回退）；
        # new=新外壳（启动为 chat-only，侧栏经顶栏入口展开）；也可直接写
        # chat/left/right。非法值回退 legacy。
        raw = (settings.ui_layout or "").strip().lower()
        if raw == "new":
            self._layout_mode = LAYOUT_MODE_CHAT_ONLY
        elif raw in LAYOUT_MODES:
            self._layout_mode = raw
        else:
            self._layout_mode = LAYOUT_MODE_LEGACY
        # 静音即刻停掉正在播/排队的语音（用户预期：按下静音，世界安静）
        self.mute_state.subscribe(
            lambda muted: self.player.stop_all() if muted else None
        )

        # 将记忆系统生命周期延长到实例属性，供 _build_ui 构造 MemoryPanel 使用
        self._memory = memory

        self._init_window_once()
        self._apply_page_style(persona)
        self._build_ui(persona)
        self._start_ambience()
        self._maintain_history()  # 启动维护：三个月滚动清理（仅启动，换肤不跑）
        self._restore_history_view()  # 时间轴：刷新日期下拉 + 回显当前浏览日
        # 调度线程最后启动：此时聊天区/面板都已建好，首轮 tick 的提醒能正常落屏
        if self._scheduler is not None:
            try:
                self._scheduler.start()
            except Exception:  # noqa: BLE001
                logger.exception("任务调度启动失败（忽略）")
        # 检索自检放在最后：跑一次真实 encode（可能触发模型加载），
        # 失败时在聊天区明确提示——而不是让检索一直"安静地返回空"。
        if self._health_checks:
            threading.Thread(target=self._probe_retrieval,
                             name="amiya-retrieval-probe", daemon=True).start()
        # 诊断钩子（2026-09-13 面板开合白屏事故）：AMIYA_DEBUG_TOGGLE=left|right
        # 时启动后自动触发一次面板切换，等效真实点击，用于复现拿 traceback。
        debug_toggle = os.environ.get("AMIYA_DEBUG_TOGGLE", "").strip().lower()
        if debug_toggle in ("left", "right") and self.page is not None:
            self.page.run_task(self._debug_toggle, debug_toggle)
        if self.page is not None:
            self.page.run_thread(self._check_tts_service)  # 后台探活，慢不挡 UI

    def _check_tts_service(self) -> None:
        """TTS 探活：不可用则亮提示条（总设计 §16：语音挂了要告知，聊天不崩）。"""
        if self.tts is None:
            return
        try:
            ok = self.tts.health_check()
        except Exception as e:  # noqa: BLE001 - 探活异常同样视为不可用
            # 区分"服务未启动"（正常降级）与"代码 bug"（需要排查）：必须留痕
            logger.warning("TTS 探活异常（视为不可用）：%s", e)
            ok = False
        if not ok:
            self._notify_tts_unavailable(
                "语音服务未启动——文字聊天不受影响。需要语音时请使用 Amiya.exe 启动。"
            )

    def _notify_tts_unavailable(self, message: str) -> None:
        if self.tts_banner is not None:
            self.tts_banner.show(message)

    def _on_stop(self) -> None:
        """停止本轮执行：任务路径取消 Run，聊天路径停止流式生成。

        两条路径分开处理——`agent.request_stop()` 只对 `stream_chat` 生效，
        对 Runtime 的循环毫无作用（它看的是自己的 cancel Event）。
        """
        runner = self._task_runner
        if runner is not None and runner.is_running:
            runner.cancel()
            return
        if self.agent is not None:
            self.agent.request_stop()

    def _on_new_chat(self) -> None:
        """开启新对话：轮换 session、清空短期窗口与当前视图。

        只清屏不删库——当天已聊的内容仍归档在「今天」，可从日期导航回看。
        生成中直接忽略：清屏会摘掉正在流式输出的控件，导致半截回复丢失
        （2026-09-06 审查 CRITICAL-2 防线 1）。
        """
        if self._generating:
            logger.info("回复生成中，已忽略「新对话」请求")
            return
        if self.agent is not None:
            try:
                self.agent.reset()
            except Exception:  # noqa: BLE001 - 轮换失败不致命
                logger.exception("新会话轮换失败（已忽略）")
        if self.chat_area is not None:
            self.chat_area.clear()
        self._sync_reading_veil(False)

    # ----- 时间轴（按日期浏览对话） -----
    def _today_str(self) -> str:
        return datetime.now().strftime("%Y-%m-%d")

    def _maintain_history(self) -> None:
        """历史维护：启动时三个月滚动清理（计划一 §7.2 拆分）。

        **只在启动执行**——换肤重建绝不触发数据删除。
        """
        if self._memory is None:
            return
        try:
            deleted = self._memory.purge_old_conversations(keep_months=3)
            if deleted:
                logger.info("滚动清理：%d 条早于保留窗口的对话已删除", deleted)
        except Exception:  # noqa: BLE001
            logger.exception("滚动清理失败（已忽略）")

    def _restore_history_view(self) -> None:
        """历史视图恢复：刷新日期列表 + 回显「当前浏览日」（默认今天）。

        与维护拆分后，换肤重建只走本方法——不删数据、不重置浏览日。
        """
        if self._memory is None:
            return
        self._refresh_day_options()
        self._load_day(self._view_day or self._today_str())

    def _refresh_day_options(self) -> None:
        if self._memory is None or self.date_nav is None:
            return
        try:
            days = self._memory.days_with_messages()
        except Exception:  # noqa: BLE001
            logger.exception("读取对话日期列表失败（已忽略）")
            days = []
        self.date_nav.set_days(days)

    def _load_day(self, day: str) -> None:
        """加载某天的对话到聊天区；非今天进入只读模式（隐藏输入框）。"""
        today = self._today_str()
        messages: list = []
        if self._memory is not None:
            try:
                messages = self._memory.messages_on_day(day)
            except Exception:  # noqa: BLE001
                logger.exception("读取历史对话失败（按空日处理）")
                messages = []
        self._view_day = day  # 显式记录当前浏览日（计划一 §7.3），换肤后据此恢复
        if self.chat_area is not None:
            self.chat_area.show_day(day, messages, today)
        self._sync_reading_veil(bool(messages))
        readonly = day != today
        if self.input_bar is not None:
            self.input_bar.visible = not readonly
            self.input_bar.update()
        if self.date_nav is not None:
            self.date_nav.set_today(today)
            self.date_nav.set_current(day)

    def _on_day_change(self, day: str) -> None:
        """切换浏览日期。生成中忽略：show_day 会摘掉流式输出控件
        （2026-09-06 审查 CRITICAL-2 防线 1）。"""
        if self._generating:
            logger.info("回复生成中，已忽略日期切换：%s", day)
            return
        self._load_day(day)

    def _init_window_once(self) -> None:
        """窗口初始化：**只在启动执行一次**（计划一 §7.1）。

        写默认/最小窗口尺寸与 resize 回调。换肤重建路径绝不调用——
        否则用户调整过的窗口会被重置回默认尺寸。
        """
        assert self.page is not None
        self.page.window.width = layout.WINDOW_WIDTH
        self.page.window.height = layout.WINDOW_HEIGHT
        self.page.window.min_width = layout.WINDOW_MIN_WIDTH
        self.page.window.min_height = layout.WINDOW_MIN_HEIGHT
        # P2：窗口宽就绪后对**偏好**栏宽再校一次（换显示器后 .env 里可能存着
        # 按旧窗口算出的非法布局）。实际宽度由 _apply_layout 按模式解析。
        self._left_pref, self._right_pref = clamp_pair(
            self._left_pref, self._right_pref, layout.WINDOW_WIDTH
        )
        self._left_width, self._right_width = self._left_pref, self._right_pref
        # P1/P2/P7：窗口尺寸变化是「聊天区宽度」重算的时机源——拖手柄/换肤重建
        # 之外的第 3 个同步时机。
        self.page.on_resize = self._on_window_resize

    def _apply_page_style(self, persona) -> None:
        """页面样式：启动与换肤重建都可执行（标题/背景/字体等可重复属性）。

        刻意**不写**任何 window.* 尺寸——那是 _init_window_once 的职责。
        """
        assert self.page is not None
        self.page.title = f"{persona.name} · 你的伙伴"
        self.page.bgcolor = c.BG
        self.page.padding = 0
        self.page.spacing = 0
        self.page.font_family = FONT_FAMILY
        self.page.theme = ft.Theme(font_family=FONT_FAMILY)
        self.page.dark_theme = ft.Theme(font_family=FONT_FAMILY)

    def _on_window_resize(self, _e=None) -> None:
        """窗口尺寸变化：统一走布局解析入口（P1 提交 4）。

        壁纸已内嵌中栏（Stack 布局自适应），无需手动重算——拖手柄/resize
        都由 Flet 布局天然跟随（2026-09-06 壁纸重构，docs/25）。
        """
        if self.page is None:
            return
        if self._window_width() <= 0:
            return
        self._apply_layout()

    def _build_ui(self, persona) -> None:
        assert self.page is not None

        # 右侧人格抽屉（点击 Header 人名展开）
        # 右侧人格抽屉（点击 Header 人名展开）。皮肤计划 Phase 2：附「外观」区块。
        self.drawer = PersonaDrawer(
            persona,
            avatar_provider=self.avatar_provider,
            skins=list(self._skin_ctx.skins) if self._skin_ctx else None,
            ui_skin=getattr(self._settings, "ui_skin", "auto") if self._settings else "auto",
            current_skin_id=self._skin_ctx.skin.id if self._skin_ctx else "starry",
            on_skin_selected=self._on_skin_selected,
        )
        self.page.end_drawer = self.drawer

        wallpaper_path = self._resolve_wallpaper_path()
        wallpaper_active = bool(self._wallpaper_enabled and wallpaper_path)

        # 三栏组件
        self.header = Header(
            persona,
            on_persona_click=self._open_drawer,
            avatar_provider=self.avatar_provider,
            mute_state=self.mute_state,
            on_new_chat=self._on_new_chat,
            voices=self.tts.list_voices() if self.tts is not None else [],
            current_voice=self._tts_voice,
            on_voice_change=self._on_voice_change,
            show_voice_controls=self._tts_enabled,
            on_toggle_panel=self._on_toggle_panel,
            on_open_tasks=self._open_tasks if self._task_panel is not None else None,
            wallpaper_enabled=wallpaper_active,
            on_toggle_wallpaper=self._on_toggle_wallpaper,
            is_night_theme=self._is_night_theme,
            on_toggle_time_theme=self._on_toggle_time_theme,
        )
        self.persona_status = PersonaStatusPanel(
            persona,
            avatar_provider=self.avatar_provider,
            skins=None,
            wallpaper_enabled=wallpaper_active,
            is_night_theme=self._is_night_theme,
            on_appearance_select=self._on_appearance_select,
        )
        self.chat_area = ChatArea(
            persona,
            avatar_provider=self.avatar_provider,
            on_speak=self._speak_async,
            mute_state=self.mute_state,
            tts_state=self.tts_state,
        )
        self.input_bar = InputBar(
            on_send=self._on_send,
            on_stop=self._on_stop,
            task_mode_available=self._task_runner is not None,
            web_mode_available=self._research_runner is not None,
            on_unavailable=self._toast,
            wallpaper_mode=wallpaper_active,
        )
        self.date_nav = DateNav(
            on_day_change=self._on_day_change,
            today=self._today_str(),
            wallpaper_mode=wallpaper_active,
        )
        self.tts_banner = TTSStatusBanner()
        self.memory_panel = MemoryPanel(
            persona,
            memory=self._memory,
            on_extract=self._extract_callback,
            proposal_gate=getattr(self, "_proposal_gate", None),
            task_repo=self._runtime_stack.tasks if self._runtime_stack is not None else None,
            monotonic_guard=getattr(self, "_monotonic_guard", None),
            on_pending_change=self._on_pending_change,
        )
        self.header.set_pending_badge(self.memory_panel.pending_count())

        # ---- v3 双壁纸磨砂玻璃 / 纯净极简自适应底盘 ----
        content_col = ft.Column(
            [self.date_nav, self.tts_banner, self.chat_area, self.input_bar],
            expand=True,
            spacing=0,
        )
        self.middle = ft.Container(
            content=content_col,
            bgcolor="transparent" if wallpaper_active else c.BG,
            expand=True,
        )
        # 侧栏采用高流畅度半透明玻璃底色（避免多层 BackdropFilter 叠帧导致抽屉动画卡顿）
        sidebar_bg = c.GLASS_SIDEBAR if wallpaper_active else c.SURFACE_SECONDARY
        self.persona_status.bgcolor = sidebar_bg
        self.persona_status.blur = None
        self.memory_panel.bgcolor = sidebar_bg
        self.memory_panel.blur = None

        self._handle_left = SplitHandle(on_resize=self._drag_left, on_done=self._persist_layout)
        self._handle_right = SplitHandle(on_resize=self._drag_right, on_done=self._persist_layout)
        body = ft.Row(
            [
                self.persona_status,
                self._handle_left,
                self.middle,
                self._handle_right,
                self.memory_panel,
            ],
            expand=True,
            spacing=0,
            vertical_alignment=ft.CrossAxisAlignment.STRETCH,
        )
        self.body = body

        # 入场淡入（错峰），避免一次性闪现
        for ctrl in (self.header, self.persona_status, self.middle, self.memory_panel):
            ctrl.opacity = 0
            ctrl.animate_opacity = ft.Animation(anim.NORMAL, anim.EASE_OUT)

        root_layers: list[ft.Control] = [ft.Container(bgcolor=c.BG, expand=True)]
        if wallpaper_active and wallpaper_path:
            self._veil_layer = ft.Container(
                bgcolor=c.VEIL_EMPTY,
                left=0,
                top=0,
                right=0,
                bottom=0,
                animate=ft.Animation(anim.SLOW, anim.EASE_OUT),
            )
            root_layers.extend(
                [
                    ft.Container(
                        content=ft.Image(src=wallpaper_path, fit=ft.BoxFit.COVER),
                        left=0,
                        top=0,
                        right=0,
                        bottom=0,
                    ),
                    self._veil_layer,
                ]
            )
        else:
            self._veil_layer = None
        root_layers.append(ft.Column([self.header, body], expand=True, spacing=0))
        root = ft.Stack(root_layers, expand=True)

        self.page.add(root)
        # P1 提交 4：按当前布局模式应用宽度与面板可见性（单一入口）
        self._apply_layout()
        # 首帧就把聊天区宽度同步给气泡（P1/P7）
        self._sync_chat_width()

        # 错峰入场
        assert self.page is not None
        self.page.run_task(self._reveal_all)

    async def _reveal_all(self, instant: bool = False) -> None:
        """入场展示（计划一 §7.5）：主内容与输入区**立即**出现，侧栏错峰跟随。

        - instant=True（换肤重建路径）：全部直接置 1，不做错峰等待——
          重建本身已有遮罩语义，再错峰会让用户多等一次。
        - 启动路径：header/middle 先亮（输入框随之可用），左右侧栏错峰淡入。
        """
        await asyncio.sleep(0)
        if instant:
            for ctrl in (self.header, self.persona_status, self.middle, self.memory_panel):
                if ctrl is not None:
                    ctrl.opacity = 1
            self._safe_ctrl_update(self.page)
            if self.input_bar is not None:
                self.input_bar.reveal()
            return
        # 主内容先亮（0 延迟）：聊天与输入立即可用
        for ctrl in (self.header, self.middle):
            if ctrl is not None:
                ctrl.opacity = 1
                ctrl.update()
        if self.input_bar is not None:
            self.input_bar.reveal()  # 输入区不等侧栏（§7.5）
        # 侧栏错峰淡入（纯装饰，晚点无妨）；当前模式隐藏的侧栏跳过（§7.5）
        for ctrl, delay in (
            (self.persona_status, anim.STAGGER),
            (self.memory_panel, anim.STAGGER * 2),
        ):
            if ctrl is None or ctrl.visible is False:
                continue
            await asyncio.sleep(delay / 1000)
            ctrl.opacity = 1
            ctrl.update()

    def _start_ambience(self) -> None:
        """启动陪伴计时（背景光晕已随壁纸方案移除）。"""
        assert self.page is not None
        self._session_start = time.monotonic()
        self.page.run_task(self._tick_companionship)

    async def _tick_companionship(self) -> None:
        try:
            while True:
                await asyncio.sleep(30)
                mins = int((time.monotonic() - self._session_start) / 60)
                if self.persona_status is not None:
                    self.persona_status.set_companionship_minutes(mins)
        except asyncio.CancelledError:
            return

    def _make_extract_callback(self) -> "Optional[Callable[[], int]]":
        """构造「让助手整理候选」回调（仅抽取引擎可用时非 None）。

        返回 callable：调用即在后台线程跑 Agent.extract_now，返回新入队候选数；
        抽取引擎缺失 / Agent 未就绪时返回 None，面板即不显示该按钮。
        """
        agent = self.agent
        if agent is None or not agent.can_extract:
            return None

        def _run() -> int:
            try:
                return len(agent.extract_now() or [])
            except Exception as e:  # noqa: BLE001 - 抽取失败只降级，绝不崩 UI
                logger.warning("后台记忆整理失败（面板按失败态显示）：%s", e)
                return -1

        return _run

    def _on_voice_change(self, voice: str) -> None:
        """P3 声音切换：更新本会话使用的语音档案。

        仅会话级生效（永久修改请改 .env 的 TTS_VOICE）。UI 只把声音名字符串
        交给这里，TTSService / GPT-SoVITS 仍对 UI 不可见——解耦边界不破。
        """
        self._tts_voice = voice

    def _speak_async(self, text: str) -> None:
        """在后台线程朗读（TTS 网络往返约 1-2s，绝不在主线程阻塞 UI）。

        由气泡 🔊 按钮的 on_click 调用，文本固定为「该气泡自己的台词」。
        """
        assert self.page is not None
        self.page.run_thread(self._speak, text)

    def _speak(self, text: str) -> None:
        """朗读一句台词：TTS 合成 → 排队播放，全程忙碌态外显（🔊 转圈）。

        原则（M3）：语音失败 ≠ Agent 失败。合成/播放失败不抛、不拖垮 UI，
        但要给用户可见反馈（提示条）——不再只写日志。
        整个链路在后台线程跑（_speak_async 经 run_thread 调度）；
        忙碌态从合成开始持续到队列播完（wait_all），期间所有 🔊 禁用，
        连点自然收敛为串行。AudioPlayer 内部 FIFO 串行播放不互相截断。
        """
        if not text or not text.strip():
            return  # 空文本 / 纯空白：没有可朗读内容，跳过
        if not self._tts_enabled:
            return  # 语音功能总开关关闭（TTS_ENABLED=0）：不发起任何合成
        if self.tts is None:
            return  # run() 尚未完成：语音链路未就绪，静默跳过
        if self.mute_state is not None and self.mute_state.muted:
            return  # 全局静音：直接跳过，不发任何 TTS 请求
        # ★ 防重复触发（2026-09-15）：UI 禁用从后台线程改控件、生效有延迟，
        # 快速双击会两次进入本函数 → 同一文本合成两次、排队播两遍。
        # 非阻塞锁在逻辑层兜底：已有朗读任务时直接忽略新触发。
        if not self._speak_lock.acquire(blocking=False):
            logger.info("已有语音任务进行中，忽略本次重复触发")
            return
        logger.info("正在为文本请求助手语音：%s", text[:40])
        self.tts_state.set_busy(True)
        try:
            # ★ 分块直发：返回多段音频（每块 ≤200 字独立合成），FIFO 顺序播放
            segments = self.tts.synthesize_segments(
                text=text, voice=self._tts_voice, text_lang=self._tts_lang
            )
            if self.mute_state is not None and self.mute_state.muted:
                return  # 合成期间被静音：结果作废，不播
            ok_segments = [
                s for s in segments
                if s.success and s.audio is not None and getattr(s.audio, "data", b"")
            ]
            if ok_segments:
                queued = 0
                for s in ok_segments:
                    if self.player.play(s.audio):
                        queued += 1
                if queued:
                    logger.info("助手语音已排队播放（%d/%d 段）", queued, len(ok_segments))
                    self.player.wait_all()  # 后台线程里等播完：忙碌态覆盖播放期
                    if self.tts_banner is not None:
                        self.tts_banner.hide()  # 本条成功：撤掉不可用提示
                else:
                    logger.warning("助手语音播放失败（winsound 不可用或音频无效）")
                    self._notify_tts_unavailable("本条语音播放失败（播放后端不可用）。")
            else:
                logger.warning("助手语音合成失败，本条不朗读")
                self._notify_tts_unavailable(
                    "语音服务暂不可用，这条不朗读；文字聊天不受影响。"
                )
        finally:
            self.tts_state.set_busy(False)
            self._speak_lock.release()

    # ----- 可调分栏（聊天区尺寸/位置手动调节） -----
    # P2：上限不再是静态常量（原 LEFT_MAX+RIGHT_MAX=560+620=1180 恰为默认窗口宽，
    # 两边拉满会把聊天区挤成 0），改为按当前窗口宽动态推导，保证聊天区始终
    # ≥ CHAT_MIN_WIDTH(420)。计算收敛在 ui/layout_metrics.py（纯函数，可测）。

    def _window_width(self) -> int:
        """当前窗口宽；取不到时回退到布局默认宽（离线/未挂载场景）。"""
        width = window_width_of(self.page) if self.page is not None else 0
        return width if width > 0 else layout.WINDOW_WIDTH

    @staticmethod
    def _build_middle_background(
        bg_path: "os.PathLike | str | None",
        dominant: str,
        scrim_opacity: float,
        edge_colors: "Optional[dict]" = None,
    ) -> "list[ft.Control]":
        """聊天框（中栏）的壁纸背景**定位层列表**（直接铺进中栏 Stack）。v3。

        用户反馈（docs/26）：v2 的 COVER 裁切让壁纸"被压缩+一圈黑边"，且
        不居中；两侧灰色与亮色壁纸反差突兀。v3 按用户口径重做：
        - **壁纸居中**：CONTAIN 完整显示、不裁不压、在中栏正中。
        - **周围逐边延伸**：周围填充用壁纸自身四边环均值色做垂直渐变
          （顶边色 → 环均值 → 底边色，edge_colors 由 tools/sample_skin_dominant
          采样写入 skin.json）——"以壁纸周围那一圈颜色为基准慢慢延伸开"，
          接缝处颜色同源、整体平和，无突兀深色边。
        - 可读性遮罩同色系（dominant），沿用皮肤 scrim_opacity。
        - 四向定位（left/top/right/bottom=0）：嵌套 Stack 的 expand 语义不可靠
          （probe v11 实证），定位子项是已验证可行的机制。
        - bg_path 无效时返回 []：中栏退化为纯 dominant（与无壁纸皮肤一致）。
        """
        if not bg_path or not os.path.isfile(str(bg_path)):
            return []

        ec = edge_colors or {}
        top_c = ec.get("top") or dominant
        bottom_c = ec.get("bottom") or dominant
        align = ft.alignment.Alignment  # flet 0.86 无预设，Alignment(x, y) 构造
        return [
            # 周围填充：壁纸边色垂直渐变（顶边色→环均值→底边色），逐边延续
            ft.Container(
                gradient=ft.LinearGradient(
                    begin=align(0, -1),
                    end=align(0, 1),
                    colors=[top_c, dominant, bottom_c],
                ),
                left=0,
                top=0,
                right=0,
                bottom=0,
            ),
            # 壁纸：CONTAIN 居中完整显示（不裁切、不压缩）
            ft.Container(
                content=ft.Image(src=str(bg_path), fit=ft.BoxFit.CONTAIN),
                left=0,
                top=0,
                right=0,
                bottom=0,
            ),
            # 可读性遮罩：同色系，保证气泡文字对比度
            ft.Container(
                bgcolor=dominant,
                opacity=scrim_opacity,
                left=0,
                top=0,
                right=0,
                bottom=0,
            ),
        ]

    def _sync_chat_width(self) -> None:
        """把「聊天区可用宽度」同步给各组件（P1/P3/P7 的唯一宽度基准）。

        - chat_area 收**文本宽度**（气泡上限/边距的基准，已扣 ListView padding）
        - date_nav 收**栏宽**（决定是否切紧凑形态）
        - 壁纸焦点锚定随之重算（2026-09-06「跟随聊天框」：拖手柄/窗口 resize/
          换肤重建三个时机都经过这里）
        """
        if self.chat_area is None:
            return
        width = self._window_width()
        col_w = chat_column_width(width, self._left_width, self._right_width)
        self.chat_area.set_chat_text_width(chat_text_width(width, self._left_width, self._right_width))
        if self.date_nav is not None:
            self.date_nav.set_width(col_w)

    # ----- 布局统一入口（P1 提交 4：拖动/resize/面板切换共用） -----
    def _apply_layout(self) -> None:
        """按当前模式解析布局并应用到控件（单一真源 = resolve_layout）。

        面板切换/resize/拖动三个时机都必须走这里；禁止散落的手工赋值。

        防崩护栏（2026-09-13 白屏事故）：事件回调链里的异常会让 Flutter 视图
        崩溃（整页消失、进程残留）——任何异常都不允许逃出本方法，出错记录
        完整 traceback 并降级为 page.update()。
        """
        try:
            width = self._window_width() or layout.WINDOW_WIDTH
            snap = resolve_layout(self._layout_mode, width, self._left_pref, self._right_pref)
            self._left_width = snap.left_width
            self._right_width = snap.right_width
            live_anim = self.page is not None and hasattr(self.page, "run_task")
            if self.persona_status is not None:
                target_w = snap.left_width or int(self._left_pref)
                if live_anim and isinstance(self.persona_status, ft.Container):
                    self._animate_drawer(self.persona_status, snap.left_visible, target_w, side="left")
                else:
                    self.persona_status.visible = snap.left_visible
                    self.persona_status.width = target_w
                    if snap.left_visible and self.persona_status.opacity == 0:
                        self.persona_status.opacity = 1
            if self.memory_panel is not None:
                target_w = snap.right_width or int(self._right_pref)
                if live_anim and isinstance(self.memory_panel, ft.Container):
                    self._animate_drawer(self.memory_panel, snap.right_visible, target_w, side="right")
                else:
                    self.memory_panel.visible = snap.right_visible
                    self.memory_panel.width = target_w
                    if snap.right_visible and self.memory_panel.opacity == 0:
                        self.memory_panel.opacity = 1
            # 手柄与面板同步显隐（§11.2 风险：隐藏面板仍占位）
            if self._handle_left is not None:
                self._handle_left.visible = snap.left_visible
            if self._handle_right is not None:
                self._handle_right.visible = snap.right_visible
            if self.header is not None:
                self.header.set_panel_selected(snap.left_visible, snap.right_visible)
            self._sync_chat_width()
            self._safe_ctrl_update(self.page)
        except Exception as exc:  # noqa: BLE001 - 布局失败绝不拖垮会话
            logger.exception("布局应用失败（会话保持存活）：%s", exc)
            self._safe_ctrl_update(self.page)

    async def _debug_toggle(self, side: str) -> None:
        """诊断协程：等待入场完成后自动触发一次面板切换（复现白屏用）。"""
        await asyncio.sleep(4)
        logger.info("[debug-toggle] 触发面板切换：%s", side)
        self._on_toggle_panel(side)

    def _on_toggle_panel(self, side: str) -> None:
        """顶栏「角色/记忆」入口：展开/收起对应侧栏（计划一 §4.2 行为表）。

        - 打开一个会收起另一个（新布局一次最多一个侧栏）；
        - 再点已打开的入口 = 收起（回到 chat-only）；
        - 面板开关只改布局，不写 .env、不触发历史清理/重建（§5.5/§7.2）；
        - 生成期间允许操作：显隐侧栏不触碰聊天控件树。

        防崩护栏：整个切换包在 try/except 里——事件回调中的异常会让 Flet
        会话被回收（2026-09-13 白屏事故根因模式），这里绝不允许异常逃逸。
        """
        try:
            if side == "left":
                self._layout_mode = LAYOUT_MODE_CHAT_ONLY if self._layout_mode == LAYOUT_MODE_LEFT else LAYOUT_MODE_LEFT
            elif side == "right":
                self._layout_mode = LAYOUT_MODE_CHAT_ONLY if self._layout_mode == LAYOUT_MODE_RIGHT else LAYOUT_MODE_RIGHT
            else:
                return
            logger.info("布局切换：%s", self._layout_mode)
            self._apply_layout()
        except Exception:  # noqa: BLE001 - 切换失败保会话，并给用户反馈
            logger.exception("面板切换失败（会话保持存活）")
            self._toast("面板切换失败，已恢复原布局")

    def _drag_left(self, delta: float) -> None:
        """左栏手柄：调整**偏好**宽度，实际宽度由 _apply_layout 解析。"""
        self._left_pref = max(220, min(560, self._left_pref + delta))
        self._apply_layout()

    def _drag_right(self, delta: float) -> None:
        """右栏手柄：向右拖收窄右栏（聊天区变宽）。"""
        self._right_pref = max(220, min(620, self._right_pref - delta))
        self._apply_layout()

    def _persist_layout(self) -> None:
        """拖完持久化**偏好**栏宽（下次启动保持；隐藏侧栏不写 0——偏好永不为 0）。"""
        try:
            persist_ui_layout(int(self._left_pref), int(self._right_pref))
        except Exception:  # noqa: BLE001 - 持久化失败不影响当前会话
            logger.exception("保存栏宽失败（已忽略）")

    @staticmethod
    def _safe_ctrl_update(ctrl) -> None:
        try:
            ctrl.update()
        except Exception:  # noqa: BLE001 - 离线/未挂载场景
            pass

    def _on_pending_change(self, count: int) -> None:
        if self.header is not None:
            self.header.set_pending_badge(count)

    def _resolve_wallpaper_path(self) -> Optional[str]:
        """解析 v3 日/夜专属壁纸路径。

        读取项目目录 `resources/skins/{day_daisy,night_moon}/background.jpg`。
        """
        candidates = (
            [str(DEFAULT_SKINS_DIR / "night_moon" / "background.jpg")]
            if self._is_night_theme
            else [str(DEFAULT_SKINS_DIR / "day_daisy" / "background.jpg")]
        )
        for path in candidates:
            if os.path.isfile(path):
                return path
        return None

    def _sync_reading_veil(self, has_messages: bool) -> None:
        """双阶段阅读柔纱：空态通透看完整壁纸，有消息时升起柔和阅读遮罩。"""
        if self._veil_layer is None:
            return
        target = c.VEIL_CHAT if has_messages else c.VEIL_EMPTY
        if self._veil_layer.bgcolor == target:
            return
        self._veil_layer.bgcolor = target
        self._safe_ctrl_update(self._veil_layer)

    def _on_toggle_wallpaper(self) -> None:
        """v3 顶栏「壁纸」按钮：在壁纸氛围与纯净极简模式之间切换。"""
        if self._generating:
            self._toast("回复生成中，完成后再切换壁纸模式")
            return
        if not self._wallpaper_enabled and self._resolve_wallpaper_path() is None:
            self._toast("未检测到壁纸文件：请确认桌面 amy 目录或 resources/skins 下存在壁纸")
            return
        self._wallpaper_enabled = not self._wallpaper_enabled
        self._apply_skin_runtime()

    def _animate_drawer(self, panel: ft.Container, show: bool, target_w: int, *, side: str = "right") -> None:
        """对称平滑滑入/滑出抽屉动画（展开与关闭均走异步帧推进，彻底避免关闭时瞬间消失）。"""
        if not hasattr(self, "_drawer_anim_seq"):
            self._drawer_anim_seq: dict[str, int] = {}
        seq = self._drawer_anim_seq.get(side, 0) + 1
        self._drawer_anim_seq[side] = seq
        off_dx = -0.35 if side == "left" else 0.35

        if show:
            was_closed = (not panel.visible) or (panel.width or 0) == 0
            panel.visible = True
            if was_closed and self.page is not None:
                panel.width = 0
                panel.offset = ft.Offset(off_dx, 0)
                panel.opacity = 0
                self._safe_ctrl_update(panel)

                async def _expand() -> None:
                    await asyncio.sleep(0.02)
                    if self._drawer_anim_seq.get(side) != seq:
                        return
                    panel.width = target_w
                    panel.offset = ft.Offset(0, 0)
                    panel.opacity = 1
                    self._safe_ctrl_update(panel)

                self.page.run_task(_expand)
            else:
                panel.width = target_w
                panel.offset = ft.Offset(0, 0)
                panel.opacity = 1
        else:
            if not panel.visible or (panel.width or 0) == 0:
                panel.visible = False
                panel.width = 0
                panel.offset = ft.Offset(0, 0)
                panel.opacity = 0
                return
            if self.page is not None:
                async def _collapse() -> None:
                    await asyncio.sleep(0.016)
                    if self._drawer_anim_seq.get(side) != seq:
                        return
                    panel.width = 0
                    panel.offset = ft.Offset(off_dx, 0)
                    panel.opacity = 0
                    self._safe_ctrl_update(panel)
                    await asyncio.sleep(0.28)
                    if self._drawer_anim_seq.get(side) != seq:
                        return
                    panel.visible = False
                    panel.offset = ft.Offset(0, 0)
                    self._safe_ctrl_update(panel)

                self.page.run_task(_collapse)
            else:
                panel.visible = False
                panel.width = 0
                panel.opacity = 0

    def _on_appearance_select(self, is_night: bool, wallpaper_enabled: bool) -> None:
        """左侧「外观与壁纸」四选一快捷切换（白昼雏菊 / 暗夜星月 / 暖白极简 / 深炭纯色）。"""
        if self._generating:
            self._toast("回复生成中，完成后再切换外观")
            return
        self._is_night_theme = bool(is_night)
        self._theme_override = "night" if self._is_night_theme else "day"
        if wallpaper_enabled and self._resolve_wallpaper_path() is None:
            self._toast("未检测到对应壁纸文件，已切换为纯色模式")
            self._wallpaper_enabled = False
        else:
            self._wallpaper_enabled = bool(wallpaper_enabled)
        self._apply_skin_runtime()

    def _on_toggle_time_theme(self) -> None:
        """v3 顶栏「日/夜」按钮：在日间雏菊暖白与夜间星月深炭之间切换。"""
        if self._generating:
            self._toast("回复生成中，完成后再切换日/夜主题")
            return
        self._is_night_theme = not self._is_night_theme
        self._theme_override = "night" if self._is_night_theme else "day"
        self._apply_skin_runtime()

    def _on_skin_selected(self, skin_id: str) -> None:
        """手动选肤：持久化到 .env 并**立即生效**（整体重建 UI）。"""
        self._theme_override = None
        try:
            persist_ui_skin(skin_id)
        except Exception:  # noqa: BLE001 - 保存失败不影响当前会话
            logger.exception("保存皮肤选择失败（已忽略）")
            return
        if self._generating:
            self._toast("皮肤已保存；回复生成中，完成后重新选择即可生效")
            return
        self._apply_skin_runtime()

    def _apply_skin_runtime(self) -> None:
        """运行时整体换肤：**延迟到事件循环异步重建**。

        实测教训（2026-08-17）：在点击事件回调的调用栈里同步 page.clean()
        会话会被回收——窗口直接关闭（用户点 winter 后应用消失）。
        因此这里只调度，真正重建在 run_task 协程里、回调返回之后执行；
        重建期间置 _rebuilding 防重入。
        """
        if self.page is None or self._persona is None or self._rebuilding:
            return
        self._rebuilding = True
        try:
            self.page.run_task(self._rebuild_ui_async)
        except Exception:  # noqa: BLE001 - 调度失败恢复标志位
            self._rebuilding = False
            raise

    async def _rebuild_ui_async(self) -> None:
        """重建协程：重读配置 → 重解析皮肤（apply_skin 重写色板单例）→
        清空页面重建全部控件 → 回放今天的对话。

        依赖属性化的回调（_breathe/_tick）每轮重新读 self.*，自动接管新控件。
        """
        try:
            try:
                self._settings = load_settings()  # 重读 .env（含刚写入的 UI_SKIN）
            except ConfigError:
                return  # 配置异常不重建
            agent_state = None
            if self._memory is not None:
                try:
                    agent_state = self._memory.state()
                except Exception as e:  # noqa: BLE001
                    logger.warning("重建时读取 persona_state 失败（情绪联动降级）：%s", e)
                    agent_state = None
            self._skin_ctx = bootstrap_skin(self._settings, agent_state=agent_state)
            if self._theme_override == "night" or self._is_night_theme:
                apply_skin(NIGHT_COLORS)
            elif self._theme_override == "day":
                apply_skin(DAY_COLORS)
            self.avatar_provider = self._skin_ctx.avatar_provider
            logger.info("运行时切换皮肤：%s", self._skin_ctx.skin.id)
            # TOCTOU 防护：busy 检查发生在点击回调（同步），重建在本协程（异步）——
            # 期间可能已开始生成回复；此时 page.clean() 会摘掉流式控件。
            if self._generating:
                self._toast("皮肤已保存；回复生成中，完成后重新选择即可生效")
                return
            page = self.page
            # §7.4 状态快照（在 page.clean 之前）：输入草稿。浏览日 _view_day 是
            # 实例字段，page.clean 不影响，_restore_history_view 会按它恢复。
            # 布局模式/打开面板的快照随提交 4 的布局状态一起补。
            draft = self.input_bar.draft() if self.input_bar is not None else ""
            page.clean()
            self._apply_page_style(self._persona)  # 不写窗口尺寸（§7.1）
            self._build_ui(self._persona)
            self._apply_layout()  # 重建后按当前模式重新应用宽度与面板可见性
            self._restore_history_view()  # 只恢复视图（含 _view_day）；绝不触发清理（§7.2）
            page.update()
            await self._reveal_all(instant=True)  # 换肤不重复整页错峰等待（§7.5）
            if self.input_bar is not None:
                if draft:
                    self.input_bar.set_draft(draft)  # §7.4：草稿恢复
                self.input_bar.focus()
        except Exception:  # noqa: BLE001 - 重建失败绝不拖垮会话
            logger.exception("运行时换肤重建失败")
        finally:
            self._rebuilding = False  # 无论成败都复位，避免换肤功能被锁死

    def _toast(self, message: str) -> None:
        """轻量全局提示（计划一 §7.6：被阻止的操作要有明确反馈，不静默失效）。

        Flet 0.86.5 走 page.show_dialog(SnackBar)；失败降级为日志——
        提示本身绝不打断聊天。
        """
        if self.page is None:
            return
        try:
            self.page.show_dialog(
                ft.SnackBar(content=ft.Text(message, color=c.ON_PRIMARY))
            )
        except Exception as e:  # noqa: BLE001 - 提示失败只留痕
            logger.info("toast 显示失败（降级为日志）：%s / %s", message, e)

    def _open_drawer(self) -> None:
        if self.drawer is not None and self.page is not None:
            self.drawer.open = True
            self.page.update()

    def _set_activity(self, label: str, *, level: str = "idle") -> None:
        """统一同步活态运行状态到顶栏胶囊与左栏状态条。"""
        if self.header is not None:
            set_hdr = getattr(self.header, "set_activity", None)
            if callable(set_hdr):
                set_hdr(label, level=level)
        if self.persona_status is not None:
            self.persona_status.set_activity(label, level=level)

    def _on_phase(self, phase: str) -> None:
        """由 Agent 阶段事件驱动思考态检索进度（RAG 可视化 + 顶栏/左栏活态状态位）。"""
        if self.chat_area is not None:
            self.chat_area.set_phase(phase)
        if phase == "retrieving":
            self._set_activity("正在检索记忆与知识…", level="active")
        elif phase == "reasoning":
            self._set_activity("正在思考…", level="active")

    def _on_retrieval(self, hits) -> None:
        """检索命中回调：把本轮想起的记忆交给记忆面板高亮（清债 #2，占位钩子落地）。

        该回调运行在后台 worker 线程（Agent.reply 经 page.run_thread 执行），
        直接用 Flet 控件更新会跨线程操作 UI。这里通过 page.run_task 把更新
        调度回主事件循环，避免线程竞争。主线程场景下 run_task 同样安全。
        """
        panel = self.memory_panel
        if panel is None or self.page is None:
            return

        async def _apply() -> None:
            panel.set_active_memories(hits)

        try:
            self.page.run_task(_apply)
        except Exception:  # noqa: BLE001 - 退化：直接调用（主线程/测试场景）
            panel.set_active_memories(hits)

    # ----- Phase 5C：任务清单 + 回复完成钩子 + 记忆降级外显 -----
    def _open_tasks(self) -> None:
        """打开任务清单弹窗（仅 Runtime 可用时 Header 才显示该入口）。"""
        if self._task_panel is None or self.page is None:
            return
        self._task_panel.open(self.page)

    def _on_reply_complete(self, text: str) -> None:
        """回复完成钩子（原先构造未传，Phase 5C 接线）。

        只做两件低风险的事：
        1. EXTRACT_AUTO=1 时刷新记忆面板——抽取是在回复末尾触发的，不刷新的话
           新候选要等下次手动开面板才可见；
        2. 检查记忆写入健康度，降级时一次性提示（不再静默）。
        绝不做 TTS（语音边界冻结：只由气泡 🔊 触发）。
        """
        if self._settings is not None and getattr(self._settings, "extract_auto", False):
            self._refresh_memory_panel()
        self._notify_memory_degraded()

    def _refresh_memory_panel(self) -> None:
        panel = self.memory_panel
        if panel is None:
            return

        async def _apply() -> None:
            panel.refresh()

        try:
            if self.page is None:
                raise RuntimeError("no page")
            self.page.run_task(_apply)
        except Exception:  # noqa: BLE001 - 主线程/离线场景：直接刷新
            try:
                panel.refresh()
            except Exception:  # noqa: BLE001
                logger.debug("记忆面板刷新失败（忽略）", exc_info=True)

    def _notify_memory_degraded(self) -> None:
        """记忆写入降级的一次性外显。

        `Agent.memory_degraded` 从 Step 2-A 起就只写不读（P0 审计的"零接线项"之一），
        导致"用户以为记住了、其实没写进去"。这里把它变成一次明确提示，
        且只提示一次——反复弹窗会变成噪音。
        """
        agent = self.agent
        if agent is None or not getattr(agent, "memory_degraded", False):
            return
        if self._memory_warned:
            return
        self._memory_warned = True
        self._toast("记忆写入出现问题，本轮对话可能没有被记住。")

    def _on_send(self, text: str) -> None:
        assert self.chat_area is not None and self.input_bar is not None and self.header is not None
        is_web = self._use_web_path()
        self.chat_area.add_user(text, ts=datetime.now().strftime("%H:%M"))
        self._sync_reading_veil(True)
        # 联网走非流式服务端请求，在途无法打断——不显示「停止」（点了没反应更糟）
        self._begin_busy(stoppable=not is_web)
        assert self.agent is not None and self.page is not None
        if is_web:
            self.page.run_thread(self._research_worker, text)
        elif self._use_task_path():
            self.page.run_thread(self._task_worker, text)
        else:
            self.page.run_thread(self._worker, text)

    def _begin_busy(self, *, stoppable: bool) -> None:
        """统一进入「忙碌」态（聊天 / 任务 / 联网 / 定时任务共用）。

        单一 busy 真源：导航与换肤据此让位；各 worker 的 finally 负责复位。
        """
        assert self.input_bar is not None and self.header is not None
        self.input_bar.set_loading(True, stoppable=stoppable)
        self.header.set_thinking(True)
        if self.persona_status is not None:
            self.persona_status.set_state("thinking")
            self.persona_status.set_companionship_minutes(
                int((time.monotonic() - self._session_start) / 60)
            )
        self._generating = True

    def _calm_persona(self) -> None:
        if self.persona_status is not None:
            self.persona_status.set_state("calm")

    def _finish_busy(self, *extra_restore_actions) -> None:
        """worker 收尾：**先**解除忙碌态，再逐项恢复界面。三个 worker 的 finally 共用。

        顺序是硬要求。_generating 是「忙碌」的单一真源（新对话 / 日期切换 / 换肤重建 /
        定时任务都据此让位），必须最先复位——排在界面调用之后的话，一次控件异常
        （视图已重建、控件脱离）就会让应用永远停在「生成中」。
        之后的每一项恢复动作各自独立防御：一项失败只记日志，不吞掉其余几项。
        """
        self._generating = False
        actions = [
            lambda: self.header.set_thinking(False),
            self._calm_persona,
            lambda: self.input_bar.set_loading(False),
            self.input_bar.focus,
            self._refresh_day_options,      # 新消息落库后，「今天」应出现在日期下拉里
            self._notify_memory_degraded,
            *extra_restore_actions,
        ]
        for action in actions:
            try:
                action()
            except Exception as e:  # noqa: BLE001
                logger.warning("收尾时恢复界面失败（已忽略）：%s", e)

    def _use_web_path(self) -> bool:
        """是否走联网：能力已装配 + 用户显式开启联网模式。

        与任务模式互斥（InputBar 保证），这里仍按「先联网后任务」判定，
        避免两个开关同时为真时发出一个必 400 的混合请求。
        """
        runner = self._research_runner
        bar = self.input_bar
        return bool(runner is not None and bar is not None
                    and getattr(bar, "web_mode", False))

    def _use_task_path(self) -> bool:
        """是否走 Runtime：能力已装配 + 用户显式开启任务模式 + 非生成中。

        绝不做「关键词猜意图」——任务模式是用户自己按下的开关，误判成本
        远高于多按一次按钮（工具调用有真实副作用）。
        """
        runner = self._task_runner
        bar = self.input_bar
        return bool(runner is not None and bar is not None
                    and getattr(bar, "task_mode", False))

    def _drain_after_view_lost(self, gen) -> None:
        """视图已离开时的优雅收尾：请求停止 → 排空生成器。

        排空会让 reply() 走到正常收尾段（已生成部分落库 + 入短期窗口 +
        情绪持久化），与「停止生成」按钮同一条已测试的路径——半截回复
        绝不丢失（2026-09-06 审查 CRITICAL-2 防线 2）。期间 UI 更新全部丢弃。
        """
        if self.agent is not None:
            self.agent.request_stop()
        try:
            for _ in gen:
                pass  # request_stop 后至多再吐一个 delta，随即触发收尾
        except Exception as e:  # noqa: BLE001 - 排空阶段的 LLM 故障只记日志
            logger.warning("视图切换后收尾回复流失败（已忽略）：%s", e)

    def _worker(self, text: str) -> None:
        assert self.agent is not None and self.chat_area is not None
        assert self.input_bar is not None and self.header is not None and self.page is not None
        try:
            gen = self.agent.reply(text)
            try:
                text_control = self.chat_area.start_amiya()
            except Exception:
                # 视图在首个 token 前就被换走（残余竞态/重建）：优雅收尾不出错误气泡
                logger.info("回复开始前聊天视图已被切换：停止生成并保留已落库内容")
                self._drain_after_view_lost(gen)
                return
            started = False
            for delta in gen:
                try:
                    self.chat_area.append_amiya_text(text_control, delta)
                except Exception:
                    # 视图被换走 ≠ LLM 故障：排空生成器保住半截回复落库，
                    # 不向（已被替换的）视图误报「通讯有些干扰」
                    logger.info("流式输出中聊天视图被切换：停止生成并保留已落库内容")
                    self._drain_after_view_lost(gen)
                    return
                started = True
            if not started:
                self.chat_area.remove_thinking()
                self.chat_area.add_amiya("（用户，我一时语塞了……）")
            # P2 常驻时间戳：流式完成后回填 HH:MM（重放路径由库内 ts 提供）。
            # 装饰性能力：失败绝不触发错误气泡。
            try:
                self.chat_area.set_active_ts(datetime.now().strftime("%H:%M"))
            except Exception as e:  # noqa: BLE001
                logger.debug("回填时间戳失败（忽略）：%s", e)
            self._show_retrieval_trace()
        except Exception:  # noqa: BLE001
            logger.exception("回复失败")
            # 异常细节只进日志，不进 UI（用户看到固定话术即可，见 config 哲学：
            # 既不把故障伪装成台词，也不把 stack 细节直接甩给用户）
            self.chat_area.add_error("通讯有些干扰，请稍后再试。")
        finally:
            self._finish_busy()

    # ----- 任务路径（Phase 5B：Runtime 可视化 + 审批 + 取消） -----
    def _task_worker(self, text: str, trigger: str = "task") -> None:
        """在后台线程执行一次显式任务。

        线程模型与 `_worker` 一致：`page.run_thread` 启动，UI 控件更新从该线程
        直接调用（既有约定）。事件回调**同步**处理——Run 是单飞的，不存在并发
        事件交错；若改成异步调度，「卡片已创建」的时序就失去保证。
        """
        assert self.chat_area is not None and self.input_bar is not None
        assert self.header is not None and self._task_runner is not None
        self._run_card = None
        try:
            result = self._task_runner.run(
                text, on_event=self._handle_task_event, trigger=trigger)
            # 先给卡片收尾，再追加最终回答——保证「过程在上、回答在下」的阅读顺序
            card = self._run_card
            if card is not None:
                card.finish(result.status, result.error)
            if (result.final_response or "").strip():
                # Runtime 用非流式 chat_with_tools：回答一次性抵达，不做假流式
                self.chat_area.add_amiya(result.final_response,
                                         ts=datetime.now().strftime("%H:%M"))
            elif result.status is RunStatus.FAILED:
                self.chat_area.add_error(f"任务失败：{result.error or '未知原因'}")
        except Exception:  # noqa: BLE001 - Runtime 已收敛常规错误，这里是兜底
            logger.exception("任务执行异常")
            self.chat_area.add_error("任务没有跑完，请稍后再试。")
        finally:
            self._run_card = None
            # 任务可能改动了任务表：面板开着就即时刷新（关着不白刷）
            self._finish_busy(
                lambda: self._task_panel.refresh_if_open() if self._task_panel is not None else None,
            )

    # ----- 联网路径（Phase 4B：DeepSeek 服务端工具） -----
    def _research_worker(self, text: str) -> None:
        """后台执行一次联网检索。

        与任务路径的差异：
        - 服务端请求是**非流式**且不可取消，所以没有停止按钮、也没有逐条进度；
        - 结果只有「调用行 + 来源列表 + 最终回答」，卡片一次填满；
        - 失败一律降级为错误气泡，不伪造部分结果。
        """
        assert self.chat_area is not None and self.input_bar is not None
        assert self.header is not None and self._research_runner is not None
        card = None
        try:
            card = self.chat_area.add_research_card(title="联网检索")
            self._research_card = card
            result = self._research_runner.run(text)
            card.complete(result)
            if result.ok:
                self.chat_area.add_amiya(result.text,
                                         ts=datetime.now().strftime("%H:%M"))
            else:
                # 原始报文（JSON/request_id）只进日志；气泡里给可读的一句话
                logger.warning("联网检索失败（kind=%s）：%s",
                               result.error_kind, result.error)
                self.chat_area.add_error(
                    f"联网检索失败：{friendly_error(result.error_kind, result.error)}")
        except Exception:  # noqa: BLE001 - Runner 已收敛常规错误，这里是兜底
            logger.exception("联网检索异常")
            if card is not None:
                card.fail("联网检索异常")
            self.chat_area.add_error("联网检索没有完成，请稍后再试。")
        finally:
            self._research_card = None
            self._finish_busy()

    def _handle_task_event(self, event) -> None:
        """把 AgentEvent 转成卡片更新与左栏活态状态位。"""
        try:
            self._sync_activity_from_event(event)
            if event.type == EventType.RUN_STARTED:
                if self.chat_area is None:
                    return
                self._run_card = self.chat_area.add_run_card(
                    event.run_id, on_cancel=self._on_task_cancel)
                return
            if self._run_card is not None:
                self._run_card.apply_event(event)
        except Exception:  # noqa: BLE001 - 渲染失败绝不影响任务本身
            logger.debug("任务事件渲染失败（忽略）：%s", event.type, exc_info=True)

    def _sync_activity_from_event(self, event) -> None:
        """将 Runtime 事件投影到顶栏胶囊与左栏状态条（真实状态，不编造进度）。"""
        if self.persona_status is None and self.header is None:
            return
        data = getattr(event, "data", None) or {}
        tool = str(data.get("tool") or data.get("tool_name") or "").strip()
        et = getattr(event, "type", "")
        if et == EventType.RUN_STARTED:
            self._set_activity("任务执行中…", level="active")
        elif et == EventType.THINKING_STARTED:
            self._set_activity("正在思考…", level="active")
        elif et == EventType.TOOL_STARTED:
            self._set_activity(f"正在执行 {tool}" if tool else "正在调用工具…", level="active")
        elif et == EventType.APPROVAL_REQUIRED:
            self._set_activity(f"等待你的审批：{tool}" if tool else "等待你的审批…", level="degraded")
        elif et in (EventType.TOOL_FAILED, EventType.RUN_FAILED):
            label = f"执行出错：{tool}" if tool else "任务执行出错"
            self._set_activity(label, level="error")
        elif et in (EventType.RUN_COMPLETED, EventType.RUN_CANCELLED):
            self._set_activity("空闲", level="idle")

    def _on_task_cancel(self) -> None:
        """卡片上的取消按钮：同时停循环与待决审批（否则 worker 卡在对话框上）。"""
        runner = self._task_runner
        if runner is not None and runner.is_running:
            runner.cancel()

    # ----- 到期提醒（Phase 7 Scheduler） -----
    def _on_task_due(self, task) -> None:
        """调度线程回调：把提醒切回 UI 线程（控件只能在主线程动）。"""
        page = self.page
        if page is None:
            return
        try:
            page.run_task(self._show_task_due, task)
        except Exception:  # noqa: BLE001 - 提醒失败不影响调度线程
            logger.exception("到期提醒调度失败（已忽略）：%s",
                             getattr(task, "task_id", ""))

    async def _show_task_due(self, task) -> None:
        if self.chat_area is None:
            return
        when = self._format_due(task.due_at)
        self.chat_area.add_notice(
            f"到点了：{task.title}" + (f"（原定 {when}）" if when else ""))
        if self._task_panel is not None:
            self._task_panel.refresh_if_open()
        if self._settings is not None and getattr(self._settings, "scheduler_autorun", False):
            self._autorun_due_task(task)

    @staticmethod
    def _format_due(due_at) -> str:
        if not due_at:
            return ""
        try:
            return datetime.fromisoformat(str(due_at)).strftime("%m-%d %H:%M")
        except (ValueError, TypeError):
            return str(due_at)[:16]

    def _autorun_due_task(self, task) -> None:
        """到点后交给 Runtime（默认关闭；开启才产生 LLM 调用与费用）。

        走 Router 的 `internal_task` 信号做判定，而不是绕过它直接调 Runner——
        「哪些来源能进 Runtime」只应有一个裁决点（P0 审计里这个信号一直零调用，
        这里是它唯一的真实消费者）。
        """
        stack = self._runtime_stack
        runner = self._task_runner
        if stack is None or runner is None or runner.is_running or self._generating:
            return  # 正忙：本次只提醒，不排队（排队会累积成意外的连续执行）
        decision = stack.router.decide(task_source="scheduler",
                                       runtime_enabled=self._runtime_enabled)
        if decision.path != "runtime":
            return
        assert self.chat_area is not None and self.page is not None
        prompt = (f"（系统提醒）任务「{task.title}」到点了。"
                  "请用一两句话提醒用户，并说明可以怎么帮他推进这件任务；"
                  "不要擅自执行任何写操作。")
        self.chat_area.add_user(prompt, ts=datetime.now().strftime("%H:%M"))
        self._begin_busy(stoppable=True)
        self.page.run_thread(self._task_worker, prompt, "scheduler")

    def _request_approval(self, request, resolve) -> None:
        """ApprovalBridge 的渲染回调（**在 worker 线程被调用**）。

        必须把弹窗调度回主线程；调度失败一律按拒绝处理（fail-closed），
        绝不让「UI 出问题」变成「权限被放行」。
        """
        page = self.page
        if page is None:
            resolve(ApprovalOutcome.UNAVAILABLE)
            return
        try:
            page.run_task(self._show_approval_dialog, request, resolve)
        except Exception:  # noqa: BLE001
            logger.exception("审批弹窗调度失败（按拒绝处理）")
            resolve(ApprovalOutcome.UNAVAILABLE)

    async def _show_approval_dialog(self, request, resolve) -> None:
        """L2 工具审批弹窗：允许一次 / 拒绝。模态，无「记住选择」。"""
        page = self.page
        if page is None:
            resolve(ApprovalOutcome.UNAVAILABLE)
            return
        settled = {"done": False}

        def _decide(outcome: ApprovalOutcome) -> None:
            if settled["done"]:
                return
            settled["done"] = True
            dialog.open = False
            try:
                if dialog in page.overlay:
                    page.overlay.remove(dialog)
            except Exception:  # noqa: BLE001
                pass
            try:
                page.update()
            except Exception:  # noqa: BLE001
                pass
            resolve(outcome)

        args_text = json.dumps(request.args, ensure_ascii=False)
        if len(args_text) > 240:
            args_text = args_text[:239] + "…"
        dialog = ft.AlertDialog(
            modal=True,
            on_dismiss=lambda _e: _decide(ApprovalOutcome.REJECTED),
            title=ft.Text("需要你的确认", size=t.BODY, weight=ft.FontWeight.BOLD),
            content=ft.Column(
                [
                    ft.Text(f"工具：{request.tool_name}",
                            size=t.CAPTION, color=c.TEXT_PRIMARY),
                    ft.Text(request.reason, size=t.TINY, color=c.TEXT_SECONDARY),
                    ft.Container(
                        content=ft.Text(args_text, size=t.TINY, color=c.TEXT_SECONDARY,
                                        font_family=FONT_MONO, selectable=True),
                        bgcolor=c.SURFACE_SECONDARY,
                        border_radius=r.SM,
                        padding=sp.SM,
                    ),
                    ft.Text("仅本次有效，不会记住你的选择；关闭弹窗视同拒绝。", size=t.TINY,
                            color=c.TEXT_MUTED),
                ],
                spacing=sp.SM,
                tight=True,
                width=340,
            ),
            actions=[
                ft.TextButton("拒绝", on_click=lambda _e: _decide(ApprovalOutcome.REJECTED)),
                ft.FilledButton("允许一次",
                                on_click=lambda _e: _decide(ApprovalOutcome.ALLOWED_ONCE)),
            ],
            actions_alignment=ft.MainAxisAlignment.END,
        )
        page.overlay.append(dialog)
        dialog.open = True
        page.update()

    def _show_retrieval_trace(self) -> None:
        """在回复下方留一行「本轮参考」，并把检索降级/失败外显到左栏状态条。"""
        agent = self.agent
        if agent is None:
            return
        # 先更新顶栏胶囊、左栏活态状态条与右栏「状态」页：区分"正常无命中"与"检索降级/失败"
        status_map = getattr(agent, "last_retrieval_status", None) or {}
        if self.memory_panel is not None and hasattr(self.memory_panel, "set_retrieval_status"):
            self.memory_panel.set_retrieval_status(status_map)
        if self.persona_status is not None or self.header is not None:
            issues: list[str] = []
            level = "idle"
            for name, entry in status_map.items():
                st = entry.get("status") if isinstance(entry, dict) else str(entry or "")
                if st == "failed":
                    issues.append(f"{name}: failed")
                    level = "error"
                elif st == "degraded":
                    issues.append(f"{name}: degraded")
                    if level != "error":
                        level = "degraded"
            if issues:
                self._set_activity("检索降级（" + "、".join(issues) + "）", level=level)
            else:
                self._set_activity("空闲", level="idle")
        if self.chat_area is None:
            return
        info = getattr(agent, "last_retrieval", None) or {}
        parts: list[str] = []
        try:
            mem = int(info.get("memory") or 0)
        except (TypeError, ValueError):
            mem = 0
        if mem:
            parts.append(f"{mem} 条记忆")
        if info.get("knowledge"):
            parts.append("角色知识")
        if not parts:
            return
        try:
            self.chat_area.add_trace("参考：" + " · ".join(parts))
        except Exception as e:  # noqa: BLE001 - 轨迹失败不影响对话
            logger.debug("检索轨迹显示失败（忽略）：%s", e)

    # ----- 检索健康自检（2026-11-27 事故的直接产物） -----
    def _probe_retrieval(self) -> None:
        """后台跑一次真实 encode；坏掉就把原因送到聊天区。

        为什么值得单独一个探针：`sentence-transformers` 因依赖漂移导入失败时，
        `_embed_all()` 会捕获异常返回空列表，之后每轮检索都为空的，
        界面上只是"没有参考"——这种"安静地坏掉"比报错危险得多。
        """
        problems: list[str] = []
        for name, check in list(self._health_checks):
            try:
                issue = check()
            except Exception as e:  # noqa: BLE001 - 探针自身异常也算不可用
                issue = f"{type(e).__name__}: {e}"
            if issue:
                problems.append(f"{name}：{issue}")
        if not problems:
            logger.info("检索自检通过（记忆/知识嵌入可用）")
            return
        detail = "；".join(problems)
        logger.warning("检索自检失败：%s", detail)
        page = self.page
        if page is None:
            return
        try:
            page.run_task(self._show_retrieval_issue, detail)
        except Exception:  # noqa: BLE001 - 提示失败不影响主流程
            logger.debug("检索自检提示调度失败（忽略）", exc_info=True)

    async def _show_retrieval_issue(self, detail: str) -> None:
        if self.chat_area is None or self._retrieval_issue_reported:
            return
        self._retrieval_issue_reported = True
        self.chat_area.add_notice(
            f"检索不可用（{detail[:60]}）——助手暂时只能靠对话上下文回答，详见日志。")

    def _fatal(self, msg: str) -> None:
        assert self.page is not None
        self.page.add(
            ft.Container(
                content=ft.Column(
                    [
                        ft.Icon(ft.Icons.ERROR_OUTLINE, color=c.ERROR, size=48),
                        ft.Text("无法启动助手", color=c.TEXT_PRIMARY, size=18, weight=ft.FontWeight.BOLD),
                        ft.Text(msg, color=c.TEXT_SECONDARY, size=13, width=380),
                    ],
                    spacing=16,
                    horizontal_alignment=ft.CrossAxisAlignment.CENTER,
                ),
                padding=40,
                alignment=ALIGN_CENTER,
                expand=True,
            )
        )
        self.page.update()

    def shutdown(self) -> None:
        """应用退出时的幂等资源清理（Stage E2 / N11）：审批桥 → 执行器线程池 → 调度器。"""
        bridge = self._approval_bridge
        if bridge is not None:
            try:
                bridge.close()
            except Exception as e:  # noqa: BLE001
                logger.debug("关闭审批桥失败（忽略）：%s", e)
        stack = self._runtime_stack
        if stack is not None:
            executor = getattr(stack, "executor", None)
            shutdown_fn = getattr(executor, "shutdown", None)
            if callable(shutdown_fn):
                try:
                    shutdown_fn()
                except Exception as e:  # noqa: BLE001
                    logger.debug("关闭工具执行器失败（忽略）：%s", e)
        scheduler = self._scheduler
        if scheduler is not None:
            stop_fn = getattr(scheduler, "stop", None)
            if callable(stop_fn):
                try:
                    stop_fn()
                except Exception as e:  # noqa: BLE001
                    logger.debug("停止调度器失败（忽略）：%s", e)


def main(page: ft.Page) -> None:
    AssistantApp().run(page)


if __name__ == "__main__":
    ft.run(main)
