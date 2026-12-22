"""TaskRunner：把一次「显式任务」封装成可观察、可取消的执行（2.x Phase 5A）。

职责边界：
- 只做**编排与收尾**：取上下文（Agent）→ 调 Runtime → 把最终回答交还 Agent 持久化；
- 不拼提示词、不碰 SQLite 细节、不操作 Flet（UI 通过 on_event 订阅）；
- 事件订阅是「观察」，任何订阅者异常由 EventBus 吞掉，不影响 Run。

为什么需要它而不是 UI 直接调 runtime.run：
1. 上下文与持久化都在 Agent 一侧（认知/记忆边界不越层）；
2. 取消要同时作用于「Runtime 循环」与「待决审批」，否则 worker 卡在对话框上；
3. 单飞约束（同一时刻只跑一个任务）与幂等集合重置需要一处集中判定。
"""
from __future__ import annotations

import logging
import threading
from typing import Callable, Optional

from core.agent import Agent
from core.runtime import RunResult, RunStatus
from core.tools.permissions import Approver
from core.verification import BLOCKED, FAILED

from .facade import RuntimeStack

log = logging.getLogger(__name__)

_TASK_WRITE_ACTIONS = ("create", "update", "complete", "cancel")


def verify_task_ledger(repo, ledger) -> Optional[bool]:
    """N13 确定性任务验收函数：核对本 Run 中 manage_task / delete_task 的真实库状态。

    - 无任何任务工具调用 → 返回 None（没有可自动校验的标准 → completed_unverified）。
    - 有任务写操作：按 task_id 取最后一次写入的预期状态，逐一回读数据库核验；
      任一写入缺少 task_id、记录不存在或状态不符 → 返回 False。
    - 仅含成功的 list 只读调用 → 返回 True。
    """
    task_entries = [
        e for e in getattr(ledger, "entries", ())
        if e.tool in ("manage_task", "delete_task")
    ]
    if not task_entries:
        return None

    writes: dict[str, Optional[str]] = {}
    saw_read_ok = False
    for e in task_entries:
        if not e.ok:
            return False
        data = e.data if isinstance(getattr(e, "data", None), dict) else {}
        action = data.get("action")
        if action in _TASK_WRITE_ACTIONS:
            tid = str(data.get("task_id") or "").strip()
            if not tid:
                return False
            expected_status = data.get("status")
            if expected_status is not None:
                writes[tid] = str(expected_status)
            else:
                writes.setdefault(tid, None)
        elif action == "list":
            saw_read_ok = True
        else:
            # 未知/无结构化元数据的任务调用不冒充已验证
            return None

    if not writes:
        return True if saw_read_ok else None

    for tid, expected_status in writes.items():
        task = repo.get(tid)
        if task is None:
            return False
        if expected_status is not None and task.status != expected_status:
            return False
    return True


class TaskRunner:
    """显式任务执行器（单飞；线程安全）。"""

    def __init__(
        self,
        *,
        agent: Agent,
        stack: RuntimeStack,
        approver: Optional[Approver] = None,
        strict_guard: bool = False,
    ) -> None:
        self._agent = agent
        self._stack = stack
        self._approver = approver
        self._strict_guard = strict_guard
        self._lock = threading.RLock()
        self._cancel: Optional[threading.Event] = None
        self._running = False
        self._current_run_id = ""

    # ----- 状态 -----
    @property
    def is_running(self) -> bool:
        with self._lock:
            return self._running

    @property
    def current_run_id(self) -> str:
        with self._lock:
            return self._current_run_id

    # ----- 执行 -----
    def run(
        self,
        user_text: str,
        *,
        on_event: Optional[Callable] = None,
        trigger: str = "task",
        contract=None,
    ) -> RunResult:
        """执行一次任务。返回 RunResult；错误已被 Runtime 收敛，不向 UI 抛异常。

        trigger 写入 `agent_run.trigger`：`task`（用户显式）/ `scheduler`（到期
        任务自动触发）。两者执行流程完全相同，只在审计上可区分来源。

        并发调用直接返回一个 FAILED 结果而不是阻塞——UI 侧本来就有 busy 态，
        这里只是不让第二个调用把第一个的取消 Event 覆盖掉。
        """
        # L1 静态门控：有契约按契约；无契约时由 Router 从文本推断（Q21）
        if contract is None and self._strict_guard:
            from core.application.router import infer_capabilities
            inferred = infer_capabilities(user_text)
            if inferred:
                from core.capabilities import TaskContract
                contract = TaskContract(user_text, tuple(inferred))
        if contract is not None:
            from core.capabilities import build_registry, gate
            names = [s.get("function", {}).get("name", "")
                     for s in self._stack.registry.schemas()]
            ok, missing = gate(contract, build_registry(names))
            if not ok:
                return RunResult("", RunStatus.ABSTAINED_UNSUPPORTED, "",
                                 "缺少能力：" + ",".join(missing),
                                 verification=BLOCKED)

        with self._lock:
            if self._running:
                return RunResult("", RunStatus.FAILED, "", "已有任务在执行", verification=FAILED)
            self._running = True
            cancel = threading.Event()
            self._cancel = cancel

        dispose = None
        try:
            if on_event is not None:
                dispose = self._stack.bus.subscribe(on_event)
            # 跨 Run 的 tool_call_id 可能重复，且 Run 级临时放行缓存不得跨 Run 泄漏；
            # Tier 1 MonotonicSessionGuard 保持单调收紧，不受 reset_run_state 影响。
            reset_run = getattr(self._stack.executor, "reset_run_state", None)
            if callable(reset_run):
                reset_run()
            else:
                self._stack.executor.reset_idempotency()
            ctx = self._agent.begin_task(user_text)
            tasks_repo = getattr(self._stack, "tasks", None)
            acceptance = (
                (lambda ledger: verify_task_ledger(tasks_repo, ledger))
                if tasks_repo is not None else None
            )
            result = self._stack.runtime.run(
                ctx,
                session_id=self._agent.session_id or "local",
                tools=self._stack.registry.schemas(),
                trigger=trigger,
                approver=self._approver,
                cancel=cancel,
                required_caps=set(contract.required) if contract is not None else None,
                strict_guard=self._strict_guard,
                acceptance=acceptance,
            )
            with self._lock:
                self._current_run_id = result.run_id
            # 收尾与快路径等价：落 assistant 消息 + 入窗口 + 情绪持久化 + 完成通知
            self._agent.finish_task(result.final_response, emotion=ctx.emotion)
            return result
        finally:
            if dispose is not None:
                try:
                    dispose()
                except Exception as e:  # noqa: BLE001
                    log.warning("事件退订失败（忽略）：%s", e)
            with self._lock:
                self._running = False
                self._cancel = None

    # ----- 取消 -----
    def cancel(self) -> bool:
        """请求取消：置 Runtime 的 cancel Event，并立即拒绝所有待决审批。

        只置 Event 不够——worker 此时可能正阻塞在审批对话框上，不 reject_all
        就要等满审批超时才会回到循环边界。
        """
        with self._lock:
            cancel = self._cancel
        if cancel is None:
            return False
        cancel.set()
        reject_all = getattr(self._approver, "reject_all", None)
        if callable(reject_all):
            try:
                reject_all()
            except Exception as e:  # noqa: BLE001 - 取消失败不阻断调用方
                log.warning("拒绝待决审批失败（忽略）：%s", e)
        return True
