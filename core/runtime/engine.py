"""AgentRuntime：多轮模型-工具循环（2.x Phase 3B 核心）。

契约：ARCHITECTURE_2.0.md §3.5/§7 · INTERFACE_CONTRACTS_2.0.md §6。
职责边界（红线）：
- 只组织执行流程：不拼 Persona、不检索 Memory、不碰 SQLite 底层、
  不决定长期记忆写入、不操作 Flet、不实现 DeepSeek 协议细节。
- ContextAssembler 产出的 system_prompt 直接用；工具执行走 ToolExecutor；
  持久化走 RunRepository；观察走 EventBus。
- 硬预算：MAX_STEPS=5、每轮工具 ≤4；取消 Event 在循环边界检查。
- 思考+tools 的 reasoning_content：消息快照必须保留 assistant 的该字段
  （IMPL-02 实测：缺失则 400，空串可放行）——引擎原样追加 LLMResponse 的
  完整 message（含 tool_calls/reasoning_content）。
"""
from __future__ import annotations

import logging
import threading
from dataclasses import dataclass
from typing import Callable, Optional

from core.context import AssembledContext
from core.llm_client import LLMError, LLMResponse
from core.observability import agent_span, llm_usage, tool_span
from core.verification import EvidenceLedger, verify
from core.tools import ToolExecutor
from core.tools.permissions import Approver

from .events import EventBus, EventType
from .state import RunStateMachine, RunStatus
from .store import RunRepository

log = logging.getLogger(__name__)

MAX_STEPS = 5
MAX_TOOL_CALLS_PER_STEP = 4


@dataclass(frozen=True)
class RunResult:
    run_id: str
    status: RunStatus
    final_response: str
    error: str = ""
    steps_used: int = 0
    verification: str = ""   # 六态之一（L3）：见 core/verification.py


class BudgetExceeded(RuntimeError):
    pass


class _EventedApprover:
    """给 L2 审批加事件与状态外显（Phase 5A）。

    Runtime 不持审批状态（红线：只组织流程），本包装器只做两件事：
    1. 审批前后把 run 状态在 waiting_approval / running 之间切换；
    2. 发 approval_required / approval_decided 事件供 UI 与 Trace 观察。

    异常语义与 PermissionManager 一致：内层抛错则 outcome 记 unavailable 后**原样抛出**，
    由 PermissionManager 收敛为拒绝（这里不吞异常、不放行）。
    """

    def __init__(self, bus: EventBus, repo: RunRepository, run_id: str, inner: Approver) -> None:
        self._bus = bus
        self._repo = repo
        self._run_id = run_id
        self._inner = inner

    def ask(self, *, tool_name: str, reason: str, args: dict):
        try:
            self._repo.set_status(self._run_id, RunStatus.WAITING_APPROVAL)
        except Exception as exc:  # noqa: BLE001 - 状态外显失败不影响审批本身
            log.warning("切换 waiting_approval 失败（忽略）：%s", exc)
        self._bus.emit(self._run_id, EventType.APPROVAL_REQUIRED,
                       {"tool": tool_name, "reason": reason, "arguments": args})
        try:
            outcome = self._inner.ask(tool_name=tool_name, reason=reason, args=args)
        except Exception:
            self._bus.emit(self._run_id, EventType.APPROVAL_DECIDED,
                           {"tool": tool_name, "outcome": "unavailable"})
            raise
        finally:
            try:
                self._repo.set_status(self._run_id, RunStatus.RUNNING)
            except Exception as exc:  # noqa: BLE001
                log.warning("恢复 running 状态失败（忽略）：%s", exc)
        self._bus.emit(self._run_id, EventType.APPROVAL_DECIDED,
                       {"tool": tool_name, "outcome": getattr(outcome, "value", str(outcome))})
        return outcome


class AgentRuntime:
    """Run 执行引擎。所有外部依赖通过构造注入，便于离线测试。"""

    def __init__(
        self,
        *,
        llm,                         # ToolCapableLLM（运行时 duck typing）
        executor: ToolExecutor,
        repo: RunRepository,
        bus: EventBus | None = None,
        max_steps: int = MAX_STEPS,
        max_tool_calls: int = MAX_TOOL_CALLS_PER_STEP,
    ) -> None:
        self._llm = llm
        self._executor = executor
        self._repo = repo
        self._bus = bus or EventBus()
        self._max_steps = max_steps
        self._max_tool_calls = max_tool_calls
        self._cancels: dict[str, threading.Event] = {}
        self._fail_streak: dict[str, int] = {}
        self._cancels_lock = threading.RLock()

    @property
    def bus(self) -> EventBus:
        return self._bus

    def subscribe(self, callback: Callable) -> Callable[[], None]:
        return self._bus.subscribe(callback)

    def cancel(self, run_id: str) -> None:
        """在循环边界生效：置 Event；在途请求自然结束（与 batch1 语义一致）。"""
        with self._cancels_lock:
            ev = self._cancels.get(run_id)
            if ev is not None:
                ev.set()

    def run(
        self,
        ctx: AssembledContext,
        *,
        session_id: str,
        tools: list[dict],
        trigger: str = "task",
        handoff_from: str | None = None,
        approver: Approver | None = None,
        cancel: threading.Event | None = None,
        required_caps: "set[str] | None" = None,
        strict_guard: bool = False,
    ) -> RunResult:
        """执行一个完整 Run：创建记录 → 多轮循环 → 终态落库 + 事件。"""
        run_id = self._repo.create_run(
            session_id, trigger=trigger, handoff_from=handoff_from,
            budget_steps=self._max_steps,
        )
        with self._cancels_lock:
            self._cancels[run_id] = cancel or threading.Event()
        self._repo.start_run(run_id)
        self._bus.emit(run_id, EventType.RUN_STARTED,
                       {"trigger": trigger, "budget": self._max_steps})

        # 构造消息：会话窗口 + 本轮用户消息（system_prompt 单独传）
        messages: list[dict] = list(ctx.messages)
        # L2 审批外显包装：仅在调用方提供 approver 时启用（缺失 = fail-closed 拒绝）
        effective_approver: Approver | None = (
            _EventedApprover(self._bus, self._repo, run_id, approver)
            if approver is not None else None
        )
        # 第一道：执行前能力边界探针（确定性代码，不靠提示词）
        if strict_guard and required_caps:
            names = [str(t.get("function", {}).get("name", "")) for t in tools]
            from core.capabilities import missing_domains
            missing = missing_domains(required_caps, names)
            if missing:
                self._repo.add_step(
                    run_id, 1, "capability_gate", "blocked",
                    result_summary="missing=" + ",".join(missing))
                self._repo.set_status(run_id, RunStatus.ABSTAINED_UNSUPPORTED)
                return RunResult(
                    run_id, RunStatus.ABSTAINED_UNSUPPORTED, "",
                    "[运行时阻断] 未注册能力：" + ",".join(missing),
                    0, "blocked")

        ledger = EvidenceLedger()
        seq = 1
        successes = 0
        fail_total = 0
        last_sig = ""
        try:
            for step in range(1, self._max_steps + 1):
                if self._is_cancelled(run_id):
                    return self._finish(run_id, RunStatus.CANCELLED, "",
                                        "用户取消", seq - 1)

                # --- 模型请求 step ---
                step_id = self._repo.add_step(run_id, seq, "model_request", "running")
                self._bus.emit(run_id, EventType.THINKING_STARTED, {"step": step})
                try:
                    with agent_span("agent.step", text=str(messages[-1].get("content", ""))) as _bag:
                        resp: LLMResponse = self._llm.chat_with_tools(
                            ctx.system_prompt, messages, tools=tools,
                            tool_choice="auto", cancel=self._cancels[run_id],
                        )
                        llm_usage(_bag, model=getattr(self._llm, "model", ""),
                                  usage=resp.usage, finish_reason=resp.finish_reason)
                except LLMError as exc:
                    if exc.kind == "cancelled":
                        self._repo.finish_step(step_id, "cancelled", error_code=exc.kind)
                        return self._finish(run_id, RunStatus.CANCELLED, "", "用户取消", step)
                    self._repo.finish_step(step_id, "failed", error_code=exc.kind,
                                           result_summary=str(exc)[:4000])
                    self._bus.emit(run_id, EventType.RUN_FAILED, {"error": exc.kind})
                    return self._finish(run_id, RunStatus.FAILED, "", str(exc), step)
                self._repo.finish_step(
                    step_id, "ok",
                    result_summary=f"finish={resp.finish_reason}; "
                                   f"tool_calls={len(resp.tool_calls)}",
                    prompt_tokens=(resp.usage or {}).get("prompt_tokens"),
                    prompt_cache_hit_tokens=(resp.usage or {}).get("prompt_cache_hit_tokens"),
                    completion_tokens=(resp.usage or {}).get("completion_tokens"),
                    latency_ms=resp.latency_ms,
                    stop_reason=(resp.finish_reason or None),
                )
                seq += 1

                # 无工具调用 → 最终回答
                if not resp.tool_calls:
                    final = resp.content or ""
                    if (strict_guard and successes == 0
                            and (required_caps or trigger == "task")):
                        from core.grounding import CLAIM_DONE
                        if any(k in final for k in CLAIM_DONE):
                            note = ("[系统核验拦截] 当前任务没有任何成功执行的工具观测记录"
                                    "（success_steps=0），严禁宣称已完成；请如实说明未能执行的原因。")
                            try:
                                fix = self._llm.chat_with_tools(
                                    ctx.system_prompt + "\n\n" + note, messages, tools=[])
                                final = fix.content or final
                                self._repo.add_step(run_id, seq + 1, "truthfulness_guard", "ok",
                                                    result_summary="retry_after_guard")
                            except Exception:  # noqa: BLE001
                                pass
                            if any(k in final for k in CLAIM_DONE):
                                final = ("我没有完成这个操作：当前没有任何成功的工具执行记录，"
                                         "无法确认结果。")
                            self._repo.add_step(run_id, seq + 2, "truthfulness_guard", "blocked",
                                                result_summary="false_completion_detected")
                    self._repo.add_step(run_id, seq, "final_answer", "ok",
                                        result_summary=final[:4000])
                    self._bus.emit(run_id, EventType.RESPONSE_COMPLETED,
                                   {"text": final})
                    return self._finish(run_id, RunStatus.COMPLETED, final, "", seq,
                                        verification=verify(ledger=ledger))

                # 有工具调用 → 串行执行（每轮 ≤ max_tool_calls）
                assistant_msg = self._response_to_message(resp)
                messages.append(assistant_msg)
                calls = resp.tool_calls[:self._max_tool_calls]
                for tc in calls:
                    if self._is_cancelled(run_id):
                        return self._finish(run_id, RunStatus.CANCELLED, "", "用户取消", seq)
                    self._bus.emit(run_id, EventType.TOOL_REQUESTED,
                                   {"call_id": tc.id, "name": tc.name,
                                    "arguments": tc.arguments})
                    tool_step = self._repo.add_step(
                        run_id, seq, "tool_call", "running",
                        tool_name=tc.name, tool_call_id=tc.id, arguments=tc.arguments,
                    )
                    seq += 1
                    with tool_span(tc.name, call_id=tc.id, args=tc.arguments) as _tbag:
                        result = self._executor.execute(
                            tc.id, tc.name, tc.arguments,
                            approver=effective_approver, cancel=self._cancels[run_id],
                            on_start=lambda _n=tc.name, _i=tc.id: self._bus.emit(
                                run_id, EventType.TOOL_STARTED,
                                {"call_id": _i, "name": _n}),
                        )
                        _tbag["gen_ai.tool.call.status"] = "ok" if result.ok else "failed"
                    ledger.add(tc.name, result.ok, detail=str(getattr(result, "error", ""))[:200], call_id=tc.id)
                    _key = tc.name
                    if result.ok:
                        self._fail_streak[_key] = 0
                        successes += 1
                    else:
                        fail_total += 1
                        last_sig = f"{_key}:{getattr(result, 'error_code', '') or 'error'}"
                        self._fail_streak[_key] = self._fail_streak.get(_key, 0) + 1
                    if (strict_guard and (self._fail_streak[_key] >= 2 or fail_total >= 3)) or \
                            (not strict_guard and self._fail_streak[_key] >= 2):
                        self._repo.finish_step(
                            tool_step, "failed", error_code="circuit_open")
                        self._bus.emit(run_id, EventType.RUN_FAILED,
                                       {"error": "circuit_open", "tool": _key})
                        summary = (f"连续失败：{last_sig}；累计失败 {fail_total} 次。"
                                   if strict_guard else f"{_key} 连续失败，熔断")
                        status = (RunStatus.ABSTAINED_BLOCKED if strict_guard
                                  else RunStatus.ABSTAINED)
                        return self._finish(run_id, status, "", summary, seq)

                    self._repo.finish_step(
                        tool_step, "ok" if result.ok else "failed",
                        result_summary=result.content, error_code=result.error_code,
                    )
                    if result.ok:
                        self._bus.emit(run_id, EventType.TOOL_COMPLETED,
                                       {"call_id": tc.id, "name": tc.name,
                                        "summary": result.content[:200]})
                    else:
                        self._bus.emit(run_id, EventType.TOOL_FAILED,
                                       {"call_id": tc.id, "name": tc.name,
                                        "error": result.error_code,
                                        "detail": result.content[:200]})
                    # role:tool 回传（CC 协议尾部追加，IMPL-02 reasoning 字段保留在 assistant_msg）
                    messages.append({
                        "role": "tool", "tool_call_id": tc.id, "content": result.content,
                    })
            # 预算耗尽
            self._bus.emit(run_id, EventType.RUN_FAILED, {"error": "budget_exceeded"})
            return self._finish(run_id, RunStatus.FAILED, "", "budget_exceeded", self._max_steps)
        finally:
            with self._cancels_lock:
                self._cancels.pop(run_id, None)

    @staticmethod
    def _response_to_message(resp: LLMResponse) -> dict:
        """把 LLMResponse 转为 assistant 消息。

        reasoning_content 必须**原样**回传（含未触发工具调用的轮次）：
        thinking 模式下写空串会被服务端判定为篡改并返回 400。
        没有该字段时不写，绝不伪造。
        """
        msg: dict = {"role": "assistant", "content": resp.content}
        if resp.tool_calls:
            msg["tool_calls"] = [
                {"id": tc.id, "type": "function",
                 "function": {"name": tc.name,
                              "arguments": __import__("json").dumps(
                                  tc.arguments, ensure_ascii=False)}}
                for tc in resp.tool_calls
            ]
        if resp.reasoning_content is not None:
            msg["reasoning_content"] = resp.reasoning_content
        return msg

    def _is_cancelled(self, run_id: str) -> bool:
        with self._cancels_lock:
            ev = self._cancels.get(run_id)
        return ev is not None and ev.is_set()

    def _finish(
        self, run_id: str, status: RunStatus, final: str, error: str, steps: int,
        verification: str = "",
    ) -> RunResult:
        self._repo.set_status(
            run_id, status, completed_at=self._now_iso(),
            final_response=final or None, error=error or None,
        )
        if status is RunStatus.CANCELLED:
            self._bus.emit(run_id, EventType.RUN_CANCELLED, {"reason": error})
        elif status is RunStatus.COMPLETED:
            self._bus.emit(run_id, EventType.RUN_COMPLETED, {"steps": steps})
        return RunResult(run_id, status, final, error, steps)

    @staticmethod
    def _now_iso() -> str:
        from datetime import datetime
        return datetime.now().isoformat(timespec="seconds")
