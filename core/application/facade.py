"""Application Facade：组合根装配 Helper（2.x Phase 3C）。

目的：把 Runtime 栈的构造集中到 application 层，避免 ui/app.py 组合根继续膨胀
（docs/23 指出组合根是全仓库杠杆最高的重构点）。本工厂只装配、不启动任何任务。

灰度纪律：调用方（UI）在 RUNTIME_ENABLED=False 时不使用 runtime；
快路径（Agent.reply）逐字不动。本函数不改变任何现有对象。
"""
from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Optional

from core.llm_client import DeepSeekLLMClient
from core.memory.store import SQLiteMemoryStore
from core.runtime import AgentRuntime, EventBus, RunRepository
from core.skills import SkillTool
from core.tasks import TaskRepository
from core.tools import ToolExecutor, ToolRegistry
from core.tools.builtin import CalculatorTool, TaskDeleteTool, TaskTool, TimeTool

from .router import RequestRouter

log = logging.getLogger(__name__)


@dataclass
class RuntimeStack:
    """装配好的行动系统（供显式任务入口 / 未来 UI 使用）。"""

    router: RequestRouter
    registry: ToolRegistry
    executor: ToolExecutor
    repo: RunRepository
    bus: EventBus
    runtime: AgentRuntime
    tasks: TaskRepository


def build_runtime_stack(
    *,
    llm,
    store: SQLiteMemoryStore,
    task_repo: Optional[TaskRepository] = None,
    skills=None,
    permissions=None,
    max_steps: int,
    max_timeout_s: float,
    max_total_tokens: int,
) -> RuntimeStack:
    """构造行动系统全栈：注册表 → 工具 → 执行器 → RunRepository → Runtime。

    - 零网络、零 I/O（除 SQLite 表已由 v5 迁移建好）。
    - 任何一步失败由调用方捕获降级——本函数不吞异常（组合根决定降级策略）。
    - skills 非空时额外注册 `load_skill`（L0）；技能正文按需加载，不常驻提示词。
    - 三项预算**必须**由调用方显式给（组合根从 Settings 读出）。以前这里是可选的：
      Runtime 于是用着引擎里写死的 5 步 / token 不限，AGENT_MAX_* 形同虚设（H7）。
    """
    registry = ToolRegistry()
    tasks = task_repo or TaskRepository(store)
    # 注册顺序固定：L0 → L1 → L2（确定性好测）
    registry.register(TimeTool())
    registry.register(CalculatorTool())
    registry.register(TaskTool(tasks))
    registry.register(TaskDeleteTool(tasks))
    if skills:
        registry.register(SkillTool(skills))
    executor = ToolExecutor(registry, permissions=permissions)
    repo = RunRepository(store)
    bus = EventBus()
    runtime = AgentRuntime(llm=llm, executor=executor, repo=repo, bus=bus,
                           max_steps=max_steps, max_timeout_s=max_timeout_s,
                           max_total_tokens=max_total_tokens)
    return RuntimeStack(
        router=RequestRouter(), registry=registry, executor=executor,
        repo=repo, bus=bus, runtime=runtime, tasks=tasks,
    )


def build_task_llm(settings) -> DeepSeekLLMClient:
    """任务路径专用 LLM 客户端——三 Profile 里的 Agent Profile（docs/2x/MODEL_SELECTION.md §2）。

    任务路径过去直接拿聊天客户端用：thinking 被显式关闭，AGENT_MODEL / AGENT_THINKING /
    AGENT_REASONING_EFFORT 没有任何消费方。这里按 Agent Profile 另建一个实例。
    settings 只要求具备用到的属性（鸭子类型）——application 层不依赖 config 模块。
    """
    thinking = {"disabled": {"type": "disabled"},
                "enabled": {"type": "enabled"}}.get(settings.agent_thinking)
    return DeepSeekLLMClient(
        api_key=settings.api_key,
        base_url=settings.base_url,
        model=settings.agent_model,       # 未单独设置时 load_settings 已回落到主模型
        temperature=settings.temperature,
        max_tokens=settings.max_tokens,
        timeout=settings.timeout,
        thinking=thinking,
        reasoning_effort=settings.agent_reasoning_effort,
    )
