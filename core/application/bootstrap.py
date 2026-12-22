"""Backend Bootstrap（H8）：从 ui/app.py 抽离的无界面组合根。

职责边界：
- 单向依赖：`ui → application → agent/runtime → tools → storage`；
- 绝不导入 Flet 或任何 UI 组件，供桌面端、CLI、评测与离线测试共用；
- 只装配、不启动后台线程（调度器启动、TTS 探活、检索自检仍由调用方控制）；
- 各子系统保持与原组合根完全一致的降级策略（失败记日志、不崩聊天闭环）。
"""
from __future__ import annotations

import logging
from dataclasses import dataclass, field
from typing import Callable, List, Optional, Tuple

from core.agent import Agent
from core.governance import (
    DeterministicOutputGuard,
    EvolutionProposalGate,
    MonotonicSessionGuard,
)
from core.knowledge import build_knowledge_manager
from core.llm_client import DeepSeekLLMClient, server_tool_declarations
from core.memory import (
    ExtractionEngine,
    MemoryExtractor,
    MemoryManager,
    SQLiteMemoryStore,
    get_embedder,
)
from core.scheduler import TaskScheduler
from core.skills import SkillRegistry
from core.tasks import TaskRepository

from .approval import ApprovalBridge
from .facade import RuntimeStack, build_runtime_stack, build_task_llm
from .research import ResearchRunner
from .runner import TaskRunner

logger = logging.getLogger(__name__)


@dataclass
class BackendBundle:
    """装配完成的无界面后端集合。"""

    memory: Optional[MemoryManager]
    knowledge: object
    health_checks: List[Tuple[str, Callable]] = field(default_factory=list)
    llm: Optional[DeepSeekLLMClient] = None
    research_llm: Optional[DeepSeekLLMClient] = None
    extractor: Optional[ExtractionEngine] = None
    skills: Optional[SkillRegistry] = None
    agent: Optional[Agent] = None
    research_runner: Optional[ResearchRunner] = None
    runtime_stack: Optional[RuntimeStack] = None
    approval_bridge: Optional[ApprovalBridge] = None
    task_runner: Optional[TaskRunner] = None
    monotonic_guard: Optional[MonotonicSessionGuard] = None
    scheduler: Optional[TaskScheduler] = None


def build_backend(
    settings,
    persona,
    *,
    on_phase: Optional[Callable] = None,
    on_retrieval: Optional[Callable] = None,
    on_reply_complete: Optional[Callable] = None,
    request_approval: Optional[Callable] = None,
    on_task_due: Optional[Callable] = None,
) -> BackendBundle:
    """装配完整的无界面后端（Memory / Knowledge / LLM / Agent / Research / Runtime / Scheduler）。"""
    # 1. 记忆系统（MEMORY_ENABLED=1 时启用；失败降级为纯内存）
    memory = None
    if settings.memory_enabled:
        try:
            store = SQLiteMemoryStore(settings.memory_db_path)
            embedder = get_embedder(
                backend=settings.embedding_backend,
                model_name=settings.embedding_model,
                device=settings.embedding_device,
            )
            memory = MemoryManager(
                store,
                embedder=embedder,
                min_vector=settings.memory_min_vector,
                min_keyword=settings.memory_min_keyword,
            )
            memory.reindex()
        except Exception:  # noqa: BLE001
            logger.exception("记忆系统初始化失败，助手将以纯内存模式运行")
            memory = None

    # 2. 角色知识库（与记忆完全独立）
    knowledge = None
    try:
        knowledge = build_knowledge_manager(
            settings.knowledge_dir,
            backend=settings.embedding_backend,
            model_name=settings.embedding_model,
            device=settings.embedding_device,
            top_k=settings.knowledge_top_k,
            extra_dirs=settings.knowledge_extra_dirs,
            hybrid=settings.knowledge_hybrid,
        )
    except Exception:  # noqa: BLE001
        logger.exception("知识库初始化失败，助手将以无知识库模式运行")
        knowledge = None

    # 3. 检索自检目标（仅登记，不在此启动线程）
    health_checks: List[Tuple[str, Callable]] = []
    if memory is not None:
        health_checks.append(("记忆", memory.health_check))
    if knowledge is not None:
        health_checks.append(("知识", knowledge.health_check))

    # 4. 三 Profile 客户端（Chat / Research；Agent 在下方 Runtime 装配处按需创建）
    _thinking = {
        "disabled": {"type": "disabled"},
        "enabled": {"type": "enabled"},
    }.get(settings.chat_thinking)
    llm = DeepSeekLLMClient(
        api_key=settings.api_key,
        base_url=settings.base_url,
        model=settings.chat_model,
        temperature=settings.temperature,
        max_tokens=settings.max_tokens,
        timeout=settings.timeout,
        thinking=_thinking,
    )
    research_llm = DeepSeekLLMClient(
        api_key=settings.api_key,
        base_url=settings.base_url,
        model=settings.research_model,
        temperature=settings.temperature,
        max_tokens=settings.max_tokens,
        timeout=settings.timeout,
        thinking={"type": "enabled"} if settings.research_thinking == "enabled" else None,
    )

    # 5. 记忆抽取引擎
    extractor = None
    if memory is not None:
        try:
            extractor = ExtractionEngine(
                MemoryExtractor(memory), llm, json_mode=settings.extract_json_mode
            )
            if settings.enable_evolution_proposals:
                extractor._proposal_gate = EvolutionProposalGate(memory._store, memory)
        except Exception:  # noqa: BLE001
            logger.exception("抽取引擎初始化失败，自动记忆整理将不可用")
            extractor = None

    # 6. 技能目录（只读文本）
    skills = None
    if settings.skills_enabled:
        try:
            skills = SkillRegistry.from_dir(settings.skills_dir)
            if skills:
                logger.info("已加载 %d 个技能：%s", len(skills), "、".join(skills.names))
            else:
                logger.warning("SKILLS_ENABLED=1 但 %s 下没有可用技能", settings.skills_dir)
        except Exception:  # noqa: BLE001
            logger.exception("技能加载失败（忽略，按无技能运行）")
            skills = None

    # 7. Agent
    agent = Agent(
        persona=persona,
        llm=llm,
        history_limit=settings.history_limit,
        on_phase=on_phase,
        memory=memory,
        on_retrieval=on_retrieval,
        memory_top_k=settings.memory_top_k,
        knowledge=knowledge,
        knowledge_top_k=settings.knowledge_top_k,
        prefix_freeze=settings.prompt_prefix_freeze,
        crag_requery=settings.enable_crag_requery,
        hyde_requery=settings.enable_hyde_requery,
        output_guard=(
            DeterministicOutputGuard() if settings.enable_output_guard else None
        ),
        extractor=extractor,
        extract_auto=settings.extract_auto,
        default_extract_window=settings.default_extract_window,
        manual_extract_window=settings.manual_extract_window,
        on_reply_complete=on_reply_complete,
        skills=skills,
    )

    # 8. 联网能力（DeepSeek 服务端工具）
    research_runner = None
    if settings.web_tools_enabled:
        try:
            decls = server_tool_declarations(
                web_search=settings.web_search_enabled,
                read_url=settings.url_reading_enabled,
            )
            if decls:
                sessions = None
                if settings.research_session_enabled and memory is not None:
                    try:
                        from core.research_session import ResearchSessionRepository

                        sessions = ResearchSessionRepository(
                            memory.store,
                            ttl_hours=settings.research_session_ttl_hours,
                            max_chars=settings.research_session_max_chars,
                        )
                        sessions.cleanup()
                    except Exception:  # noqa: BLE001
                        logger.exception("研究会话初始化失败（降级为单轮联网）")
                        sessions = None
                research_runner = ResearchRunner(
                    agent=agent,
                    llm=research_llm,
                    tools=decls,
                    sessions=sessions,
                    conversation_id=memory.session_id if memory is not None else "",
                    auto_restart=settings.research_session_auto_restart,
                )
                logger.info("联网能力已启用：%s", [d["type"] for d in decls])
            else:
                logger.warning("WEB_TOOLS_ENABLED=1 但搜索/读链接都关闭，联网模式不可用")
        except Exception:  # noqa: BLE001
            logger.exception("联网能力装配失败，联网模式不可用")
            research_runner = None

    # 9. 行动系统（Hybrid 任务路径）
    runtime_stack = None
    task_runner = None
    approval_bridge = None
    monotonic_guard = None
    if settings.runtime_enabled and memory is not None:
        try:
            _perm = None
            if settings.enable_monotonic_guard:
                from core.tools.permissions import PermissionManager

                monotonic_guard = MonotonicSessionGuard()
                _perm = PermissionManager(session_guard=monotonic_guard)
            runtime_stack = build_runtime_stack(
                llm=build_task_llm(settings),
                store=memory._store,
                skills=skills,
                permissions=_perm,
                max_steps=settings.agent_max_steps,
                max_timeout_s=settings.agent_max_timeout_seconds,
                max_total_tokens=settings.agent_max_total_tokens,
            )
            if request_approval is not None:
                approval_bridge = ApprovalBridge(request_approval)
            task_runner = TaskRunner(
                agent=agent,
                stack=runtime_stack,
                approver=approval_bridge,
                strict_guard=settings.enable_strict_truthfulness_guard,
            )
            logger.info("Agent Runtime 栈已装配（RUNTIME_ENABLED=1，任务模式可用）")
        except Exception:  # noqa: BLE001
            logger.exception("Agent Runtime 栈装配失败，继续以快路径运行")
            runtime_stack = None
            task_runner = None
            approval_bridge = None

    # 10. 到期任务提醒（只构造不启动）
    scheduler = None
    if settings.scheduler_enabled and memory is not None and on_task_due is not None:
        try:
            task_repo = (
                runtime_stack.tasks if runtime_stack is not None else TaskRepository(memory._store)
            )
            scheduler = TaskScheduler(
                task_repo, on_task_due, interval_s=settings.scheduler_interval_s
            )
            logger.info(
                "任务调度已就绪：每 %.0fs 检查（autorun=%s）",
                settings.scheduler_interval_s,
                settings.scheduler_autorun,
            )
        except Exception:  # noqa: BLE001
            logger.exception("任务调度构造失败（忽略，聊天不受影响）")
            scheduler = None

    logger.info(
        "能力开关：任务=%s 联网=%s 技能=%s 提醒=%s 模型=%s",
        "on" if task_runner is not None else "off",
        "on" if research_runner is not None else "off",
        "on" if skills else "off",
        "on" if scheduler is not None else "off",
        settings.model,
    )

    return BackendBundle(
        memory=memory,
        knowledge=knowledge,
        health_checks=health_checks,
        llm=llm,
        research_llm=research_llm,
        extractor=extractor,
        skills=skills,
        agent=agent,
        research_runner=research_runner,
        runtime_stack=runtime_stack,
        approval_bridge=approval_bridge,
        task_runner=task_runner,
        monotonic_guard=monotonic_guard,
        scheduler=scheduler,
    )
