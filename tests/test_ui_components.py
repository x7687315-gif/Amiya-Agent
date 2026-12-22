"""UI 组件单元测试：构造、工厂产出、关键交互逻辑（离线，无需 page）。"""
from __future__ import annotations

import flet as ft
import pytest

from core.persona import load_persona
from ui.components.chat_bubble import ChatBubble
from ui.components.avatar import make_avatar, make_user_avatar
from ui.components.header import Header
from ui.components.chat_area import ChatArea
from ui.components.input_bar import InputBar
from ui.components.persona_drawer import PersonaDrawer
from ui.components.empty_state import EmptyState
from ui.components.thinking_indicator import ThinkingIndicator
from ui.components.persona_status import PersonaStatusPanel
from ui.components.memory_panel import MemoryPanel
from ui.components.thinking_overlay import ThinkingOverlay
from ui.design.avatar_provider import TextAvatarProvider, ImageAvatarProvider
from ui.theme import c


@pytest.fixture(scope="module")
def persona():
    return load_persona()


def test_components_construct(persona):
    Header(persona)
    ChatArea(persona)
    InputBar(on_send=lambda t: None)
    PersonaDrawer(persona)
    EmptyState(persona)
    ThinkingIndicator()
    PersonaStatusPanel(persona)
    MemoryPanel(persona)
    ThinkingOverlay()


def test_chat_bubble_factories():
    assert isinstance(ChatBubble.user("hi"), ft.Control)
    assert isinstance(ChatBubble.amiya("yo"), ft.Control)
    assert isinstance(ChatBubble.error("err"), ft.Control)


def test_make_avatar():
    av = make_avatar(None, state_key="calm", radius=36, text_size=24, bgcolor=c.PRIMARY_LIGHT, text_color=c.PRIMARY)
    assert isinstance(av, ft.CircleAvatar)
    assert av.bgcolor == c.PRIMARY_LIGHT
    assert av.content.color == c.PRIMARY


def test_make_user_avatar():
    av = make_user_avatar(radius=20)
    assert isinstance(av, ft.CircleAvatar)
    assert av.bgcolor == c.SURFACE_SECONDARY
    assert av.content.value == "博"


def test_avatar_provider_text_and_fallback():
    provider = TextAvatarProvider(text="阿")
    av = provider.get(state_key="thinking", radius=36)
    assert isinstance(av, ft.CircleAvatar)
    assert av.content.value == "阿"

    # 图片提供方在文件缺失时回退到文字头像
    img_provider = ImageAvatarProvider(folder="/nonexistent/path", fallback=provider)
    fallback_av = img_provider.get(state_key="happy", radius=36)
    assert isinstance(fallback_av, ft.CircleAvatar)
    assert fallback_av.content.value == "阿"


def test_header_set_thinking(persona):
    h = Header(persona)
    h.set_thinking(True)
    assert h._status_text.value == "正在思考…"
    assert isinstance(h._status_dot, ft.ProgressRing)
    h.set_thinking(False)
    assert h._status_text.value == "在线"
    assert isinstance(h._status_dot, ft.Container)


def test_persona_status_panel(persona):
    panel = PersonaStatusPanel(persona)
    panel.set_state("thinking")
    assert panel._state_label.value == "思考"
    assert panel._state_dot.bgcolor == c.STATE_THINKING
    panel.set_trust(85)
    assert panel._trust_bar.value == 0.85
    assert panel._trust_label.value == "85%"
    panel.set_companionship_minutes(23)
    assert "23" in panel._companionship_label.value
    panel.set_recent_memories(["事件A", "事件B"])
    assert panel._recent == ["事件A", "事件B"]


def test_persona_status_panel_has_no_placeholder_fake_data(persona):
    """H4 回归：默认不展示写死的信赖度 70 与三条占位假记忆。"""
    panel = PersonaStatusPanel(persona)
    assert panel._trust is None
    assert panel._trust_label.value == "—"
    assert panel._trust_bar.value == 0.0
    assert panel._recent == []
    panel.set_activity("正在执行 manage_task", level="active")
    assert panel._activity_level == "active"
    assert "manage_task" in panel._activity_label.value
    assert panel._activity_dot.bgcolor == c.STATE_THINKING


def test_approval_dialog_cleans_overlay_and_rejects_on_dismiss():
    """M12 回归：关闭/取消审批弹窗时必须移除 overlay 并立即回调 REJECTED。"""
    import asyncio
    from types import SimpleNamespace
    from core.tools.permissions import ApprovalOutcome
    from ui.app import AssistantApp

    class _FakePage:
        def __init__(self):
            self.overlay = []
            self.updates = 0

        def update(self):
            self.updates += 1

    app = AssistantApp()
    app.page = _FakePage()
    outcomes = []
    req = SimpleNamespace(tool_name="delete_task", reason="取消任务", args={"task_id": "t1"})

    asyncio.run(app._show_approval_dialog(req, outcomes.append))
    assert len(app.page.overlay) == 1
    dialog = app.page.overlay[0]
    assert dialog.on_dismiss is not None

    # 模拟按 Esc / 点遮罩关闭
    dialog.on_dismiss(None)
    assert outcomes == [ApprovalOutcome.REJECTED]
    assert app.page.overlay == []
    # 重复触发应幂等
    dialog.on_dismiss(None)
    assert outcomes == [ApprovalOutcome.REJECTED]


def test_on_phase_and_retrieval_status_drive_activity_indicator(persona):
    """Stage E2：聊天阶段与检索降级/失败状态应准确投影到左栏活态状态条。"""
    from types import SimpleNamespace
    from ui.app import AssistantApp

    app = AssistantApp()
    panel = PersonaStatusPanel(persona)
    app.persona_status = panel

    app._on_phase("retrieving")
    assert panel._activity_level == "active"
    assert "检索" in panel._activity_label.value

    app._on_phase("reasoning")
    assert panel._activity_level == "active"
    assert "思考" in panel._activity_label.value

    app.agent = SimpleNamespace(
        last_retrieval_status={"memory": {"status": "degraded"}, "knowledge": {"status": "ok"}},
        last_retrieval={},
    )
    app._show_retrieval_trace()
    assert panel._activity_level == "degraded"
    assert "memory: degraded" in panel._activity_label.value

    app.agent.last_retrieval_status = {"memory": {"status": "failed"}}
    app._show_retrieval_trace()
    assert panel._activity_level == "error"
    assert "memory: failed" in panel._activity_label.value

    app.agent.last_retrieval_status = {"memory": {"status": "ok"}}
    app._show_retrieval_trace()
    assert panel._activity_level == "idle"
    assert panel._activity_label.value == "空闲"


def test_handle_task_event_updates_activity_indicator(persona):
    """Stage E2：Runtime 事件流应实时驱动左栏活态状态条。"""
    from core.runtime.events import AgentEvent, EventType
    from ui.app import AssistantApp

    app = AssistantApp()
    panel = PersonaStatusPanel(persona)
    app.persona_status = panel

    app._handle_task_event(AgentEvent.create("r1", EventType.RUN_STARTED, 1))
    assert panel._activity_level == "active"
    assert "执行" in panel._activity_label.value

    app._handle_task_event(AgentEvent.create("r1", EventType.TOOL_STARTED, 2, {"tool": "manage_task"}))
    assert panel._activity_level == "active"
    assert "manage_task" in panel._activity_label.value

    app._handle_task_event(AgentEvent.create("r1", EventType.APPROVAL_REQUIRED, 3, {"tool": "delete_task"}))
    assert panel._activity_level == "degraded"
    assert "delete_task" in panel._activity_label.value

    app._handle_task_event(AgentEvent.create("r1", EventType.RUN_FAILED, 4, {"tool": "delete_task"}))
    assert panel._activity_level == "error"
    assert "delete_task" in panel._activity_label.value

    app._handle_task_event(AgentEvent.create("r1", EventType.RUN_COMPLETED, 5))
    assert panel._activity_level == "idle"
    assert panel._activity_label.value == "空闲"


def test_app_shutdown_closes_bridge_executor_and_scheduler():
    """Stage E2 / N11：shutdown() 应安全依次关闭审批桥、工具执行器与调度器。"""
    from types import SimpleNamespace
    from ui.app import AssistantApp

    calls: list[str] = []

    app = AssistantApp()
    app._approval_bridge = SimpleNamespace(close=lambda: calls.append("bridge.close"))
    app._runtime_stack = SimpleNamespace(
        executor=SimpleNamespace(shutdown=lambda: calls.append("executor.shutdown"))
    )
    app._scheduler = SimpleNamespace(stop=lambda: calls.append("scheduler.stop"))

    app.shutdown()
    assert calls == ["bridge.close", "executor.shutdown", "scheduler.stop"]


def test_memory_panel(persona):
    from core.memory import MemoryManager, SQLiteMemoryStore

    store = SQLiteMemoryStore(":memory:")
    mgr = MemoryManager(store)
    mgr.remember("fact", "用户喜欢爬山", importance=6)
    mgr.remember("preference", "爱喝咖啡", importance=4)
    mgr.remember("goal", "想学吉他", importance=5)
    mgr.remember("event", "今天去了公园", importance=4)
    mgr.remember("relationship", "和助手是伙伴", importance=5)
    mgr.propose("preference", "爱喝咖啡", reason="提过几次")

    panel = MemoryPanel(persona, memory=mgr)
    # M3.3：我的记忆五分类各至少 1 条 + M3.1 候选 1 条
    assert len(panel._cat_cols["fact"].controls) >= 1
    assert len(panel._cat_cols["preference"].controls) >= 1
    assert len(panel._cat_cols["goal"].controls) >= 1
    assert len(panel._cat_cols["event"].controls) >= 1
    assert len(panel._cat_cols["relationship"].controls) >= 1
    assert len(panel._cand_col.controls) >= 1

    # 记忆功能未启用时只显示一条空态提示
    disabled = MemoryPanel(persona, memory=None)
    assert len(disabled._cand_col.controls) == 1
    for col in disabled._cat_cols.values():
        assert len(col.controls) == 1


def _control_texts(ctrl):
    """递归收集控件树里出现的文本，便于断言候选卡片的动作按钮。

    覆盖 flet 两种文本存储：Text/TextField 用 `.value`，按钮用 `.content`(str)。
    """
    found = set()
    stack = [ctrl]
    while stack:
        c = stack.pop()
        for attr in ("text", "value"):
            v = getattr(c, attr, None)
            if isinstance(v, str):
                found.add(v)
        content = getattr(c, "content", None)
        if isinstance(content, str):
            found.add(content)
        elif content is not None and content is not c:
            stack.append(content)
        for child in getattr(c, "controls", None) or []:
            stack.append(child)
    return found


def test_memory_panel_candidate_has_three_actions(persona):
    """M3.2：每条候选必须同时具备确认 / 修改 / 拒绝三个操作。"""
    from core.memory import MemoryManager, SQLiteMemoryStore

    store = SQLiteMemoryStore(":memory:")
    mgr = MemoryManager(store)
    mgr.propose("preference", "爱喝咖啡", reason="提过几次")

    panel = MemoryPanel(persona, memory=mgr)
    card = panel._cand_col.controls[0]
    texts = _control_texts(card)
    assert "确认" in texts
    assert "修改" in texts
    assert "拒绝" in texts


def test_thinking_overlay_phases():
    ov = ThinkingOverlay()
    ov.set_phase("retrieving")
    assert "检索" in ov._status_text.value
    # retrieving 阶段仅「长期记忆」完成
    assert ov._checks[0].controls[0].value == "✓"
    assert ov._checks[1].controls[0].value == "○"

    ov.set_phase("reasoning")
    assert "整理" in ov._status_text.value
    # reasoning 阶段三项全部完成
    assert all(row.controls[0].value == "✓" for row in ov._checks)


def test_chat_area_add_and_scroll_pause(persona):
    ca = ChatArea(persona)
    ca.add_user("用户好")
    tc = ca.start_amiya()
    ca.append_amiya_text(tc, "我")
    ca.append_amiya_text(tc, "在。")
    ca.add_error("干扰")

    # 模拟用户向上滚动 -> 暂停自动回底 + 显示"新消息"按钮
    ca._on_scroll(type("E", (), {"pixels": 0, "max_scroll_extent": 800})())
    assert ca._auto_scroll is False and ca._scroll_btn.visible is True

    # 点击按钮回底 -> 隐藏按钮（无 page 时 run_task 跳过，仅验证状态）
    ca._scroll_to_bottom(None)
    assert ca._scroll_btn.visible is False

    # 模拟落底 -> 恢复自动回底（后续流式增量继续跟随）
    ca._on_scroll(type("E", (), {"pixels": 800, "max_scroll_extent": 800})())
    assert ca._auto_scroll is True and ca._scroll_btn.visible is False
