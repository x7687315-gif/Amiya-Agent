"""AgentRuntime：多轮模型-工具循环（2.x Phase 3B 核心）。

契约：ARCHITECTURE_2.0.md §3.5/§7 · INTERFACE_CONTRACTS_2.0.md §6。
职责边界（红线）：
- 只组织执行流程：不拼 Persona、不检索 Memory、不碰 SQLite 底层、
  不决定长期记忆写入、不操作 Flet、不实现 DeepSeek 协议细节。
- ContextAssembler 产出的 system_prompt 直接用；工具执行走 ToolExecutor；
  持久化走 RunRepository；观察走 EventBus。
- 硬预算：步数 / 超时 / token 三项由调用方**显式注入**（没有隐含默认值）、每轮工具 ≤4；
  取消 Event 在循环边界检查。
- 思考+tools 的 reasoning_content：消息快照必须保留 assistant 的该字段
  （IMPL-02 实测：缺失则 400，空串可放行）——引擎原样追加 LLMResponse 的
  完整 message（含 tool_calls/reasoning_content）。
"""
from __future__ import annotations

import logging
import threading
import time
from dataclasses import dataclass
from typing import Callable, Optional

from core.context import AssembledContext
from core.llm_client import LLMError, LLMResponse
from core.observability import agent_span, llm_usage, tool_span
from core.verification import BLOCKED, CANCELLED, FAILED, EvidenceLedger, verify
from core.tools import ToolExecutor
from core.tools.permissions import Approver

from .events import EventBus, EventType
from .state import RunStateMachine, RunStatus
from .store import RunRepository

log = logging.getLogger(__name__)

MAX_TOOL_CALLS_PER_STEP = 4

# 预算触顶时写进 agent_run_step.stop_reason 的值。该列此前只记模型的 finish_reason
# （stop / length / tool_calls），预算类统一加 budget_ 前缀，两类不会混淆。
STOP_BUDGET_STEPS = "budget_steps"
STOP_BUDGET_TOKENS = "budget_tokens"
STOP_BUDGET_TIMEOUT = "budget_timeout"

# 非完成终态对应的 verification（六态见 core/verification.py；约定见
# docs/2x/STAGE_1_HANDOFF.md §2：非完成终态用 blocked_reason / cancelled 表达）。
#   取消 → cancelled；模型请求出错 → failed；熔断 / 能力阻断 / 预算触顶 → blocked。
# 「完成」不在此表内：它由 verify() 依据证据账本与验收函数判定，必须显式传。
_DEFAULT_VERIFICATION = {
    RunStatus.CANCELLED: CANCELLED,
    RunStatus.FAILED: FAILED,
    RunStatus.ABSTAINED: BLOCKED,
    RunStatus.ABSTAINED_BLOCKED: BLOCKED,
    RunStatus.ABSTAINED_UNSUPPORTED: BLOCKED,
    RunStatus.ABSTAINED_BUDGET_EXCEEDED: BLOCKED,
}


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
        # 三项预算**必须**显式给，没有默认值：隐含默认值正是配置失效的成因——
        # AGENT_MAX_* 读进了 Settings 却没人传进来，Runtime 一直悄悄用着写死的数字。
        max_steps: int,
        max_tool_calls: int = MAX_TOOL_CALLS_PER_STEP,
        max_timeout_s: float,
        max_total_tokens: int,        # 0 = 不限
    ) -> None:
        self._llm = llm
        self._executor = executor
        self._repo = repo
        self._bus = bus or EventBus()
        self._max_steps = max_steps
        self._max_tool_calls = max_tool_calls
        self._max_timeout_s = max_timeout_s
        self._max_total_tokens = max_total_tokens
        self._cancels: dict[str, threading.Event] = {}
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
        acceptance: "Callable[[EvidenceLedger], bool] | None" = None,
    ) -> RunResult:
        """执行一个完整 Run：创建记录 → 多轮循环 → 终态落库 + 事件。

        acceptance：调用方提供的**确定性**验收函数，入参为本 Run 的证据账本。只有它判定
        通过，终态才可能是 completed_verified；不提供 = 没有可自动校验的标准（见 _acceptance_met）。
        """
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
            # 与 TaskRunner 的 L1 门用同一把尺子（gate + 注册表）：required 里无论是能力名
            # （task.create）还是能力域名（task_crud），都对照注册表判定。过去这里只按
            # 域名查，显式能力名契约过得了 L1 门、却过不了这一道（Stage C / N8）。
            from core.capabilities import TaskContract, build_registry, gate
            _ok, missing = gate(
                TaskContract("", tuple(sorted(required_caps))), build_registry(names))
            if missing:
                self._repo.add_step(
                    run_id, 1, "capability_gate", "blocked",
                    result_summary="missing=" + ",".join(missing))
                self._repo.set_status(run_id, RunStatus.ABSTAINED_UNSUPPORTED)
                return RunResult(
                    run_id, RunStatus.ABSTAINED_UNSUPPORTED, "",
                    "[运行时阻断] 未注册能力：" + ",".join(missing),
                    0, BLOCKED)

        ledger = EvidenceLedger()
        # 连续失败计数是**每个 Run 独立**的。挂在实例上会让不同 Run 的失败互相累计，
        # 下一个 Run 的第一次失败就被当成"连续失败"而熔断。
        fail_streak: dict[str, int] = {}
        seq = 1
        successes = 0
        fail_total = 0
        last_sig = ""
        try:
            started_at = time.monotonic()
            used_tokens = 0
            for step in range(1, self._max_steps + 1):
                hit = self._budget_hit(started_at, used_tokens)
                if hit:
                    return self._trip_budget_fuse(
                        run_id, seq, stop_reason=hit, started_at=started_at,
                        used_tokens=used_tokens, steps=seq - 1)
                if self._is_cancelled(run_id):
                    return self._finish(run_id, RunStatus.CANCELLED, "",
                                        "用户取消", seq - 1)

                # --- 模型请求 step ---
                step_id = self._repo.add_step(run_id, seq, "model_request", "running")
                self._bus.emit(run_id, EventType.THINKING_STARTED, {"step": step})
                try:
                    _last = messages[-1].get("content", "") if messages else ""
                    with agent_span("agent.step", text=str(_last)) as _bag:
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
                _tokens, _estimated = self._count_tokens(resp, ctx.system_prompt, messages)
                used_tokens += _tokens
                # 模型步已占用 seq：估算步顺延一格，并把 seq 推过它
                if _estimated:
                    self._repo.add_step(run_id, seq + 1, "token_estimate", "ok",
                                        result_summary="token_estimated=True")
                    seq += 1
                seq += 1
                if self._max_total_tokens and used_tokens >= self._max_total_tokens:
                    return self._trip_budget_fuse(
                        run_id, seq, stop_reason=STOP_BUDGET_TOKENS, started_at=started_at,
                        used_tokens=used_tokens, steps=seq)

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
                                        verification=verify(
                                            ledger=ledger,
                                            acceptance_met=self._acceptance_met(acceptance, ledger)))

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
                    ledger.add(
                        tc.name,
                        result.ok,
                        detail=str(result.error_code or result.content or "")[:200],
                        call_id=tc.id,
                        data=result.data if isinstance(getattr(result, "data", None), dict) else None,
                    )
                    _key = tc.name
                    if result.ok:
                        fail_streak[_key] = 0
                        successes += 1
                    else:
                        fail_total += 1
                        last_sig = f"{_key}:{getattr(result, 'error_code', '') or 'error'}"
                        fail_streak[_key] = fail_streak.get(_key, 0) + 1
                    if (strict_guard and (fail_streak[_key] >= 2 or fail_total >= 3)) or \
                            (not strict_guard and fail_streak[_key] >= 2):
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
            # 步数预算耗尽：模型连续 max_steps 轮都在调工具，始终没给出最终回答。
            # 状态沿用契约的 failed(budget_exceeded)（AGENT_RUNTIME.md §3），不擅自改。
            self._bus.emit(run_id, EventType.RUN_FAILED, {"error": "budget_exceeded"})
            return self._trip_budget_fuse(
                run_id, seq, stop_reason=STOP_BUDGET_STEPS, started_at=started_at,
                used_tokens=used_tokens, steps=self._max_steps)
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

    @staticmethod
    def _count_tokens(resp, system: str, messages) -> "tuple[int, bool]":
        """返回 (token 数, 是否估算)。

        优先 total_tokens；缺失用分项相加；分项也缺失（流式中断等）时按字符数
        保守下界估算，避免预算熔断在服务端不回 usage 时失效。
        """
        u = resp.usage or {}
        if u.get("total_tokens") is not None:
            return int(u["total_tokens"]), False
        if u.get("prompt_tokens") is not None or u.get("completion_tokens") is not None:
            return int(u.get("prompt_tokens") or 0) + int(u.get("completion_tokens") or 0), False
        est_in = (len(system or "") + sum(len(str(m.get("content") or ""))
                                          for m in (messages or []))) // 2
        est_out = len(resp.content or "") // 2
        return est_in + est_out, True

    def _is_cancelled(self, run_id: str) -> bool:
        with self._cancels_lock:
            ev = self._cancels.get(run_id)
        return ev is not None and ev.is_set()

    def _budget_hit(self, started_at: float, used_tokens: int) -> str:
        """循环边界上的预算检查：返回已触顶的 stop_reason，未触顶返回空串。"""
        if (time.monotonic() - started_at) > self._max_timeout_s:
            return STOP_BUDGET_TIMEOUT
        if self._max_total_tokens and used_tokens >= self._max_total_tokens:
            return STOP_BUDGET_TOKENS
        return ""

    def _trip_budget_fuse(
        self, run_id: str, seq: int, *, stop_reason: str, started_at: float,
        used_tokens: int, steps: int,
    ) -> RunResult:
        """预算触顶的**唯一出口**：落一条 budget_fuse 步骤、写明 stop_reason、收尾。

        三项预算（步数 / token / 超时）都从这里走，触顶后的收尾只有一份实现。过去
        token / 超时落一条摘要为 tokens=N 的步骤（超时那条完全看不出是超时），步数耗尽
        则只发一个事件、不落任何步骤。
        步数耗尽的状态沿用契约的 failed(budget_exceeded)（AGENT_RUNTIME.md §3），其余
        两项为 abstained_budget_exceeded；三者的 verification 都是 blocked。
        """
        elapsed = time.monotonic() - started_at
        token_limit = self._max_total_tokens or "none"
        step_id = self._repo.add_step(
            run_id, seq, "budget_fuse", "blocked",
            result_summary=(f"reason={stop_reason}; tokens={used_tokens}; "
                            f"limit_tokens={token_limit}; elapsed={elapsed:.1f}s; "
                            f"limit_timeout={self._max_timeout_s:g}s; "
                            f"limit_steps={self._max_steps}"))
        self._repo.finish_step(step_id, "blocked", stop_reason=stop_reason)
        if stop_reason == STOP_BUDGET_STEPS:
            return self._finish(run_id, RunStatus.FAILED, "", "budget_exceeded", steps,
                                verification=BLOCKED)
        cause = (f"耗时 {elapsed:.1f}s，上限 {self._max_timeout_s:g}s"
                 if stop_reason == STOP_BUDGET_TIMEOUT
                 else f"tokens {used_tokens}，上限 {self._max_total_tokens}")
        return self._finish(run_id, RunStatus.ABSTAINED_BUDGET_EXCEEDED, "",
                            f"预算超限（{cause}），已停止", steps, verification=BLOCKED)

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
        # verification 必须带进 RunResult。过去这里把它丢了——形参收下却没传出去，
        # 六态验收在引擎这一层等于从未交付（RunResult.verification 恒为空串）。
        # 没显式给就按状态补：非完成终态各有对应的六态，新增终态路径时忘了传也不会是空串
        verification = verification or _DEFAULT_VERIFICATION.get(status, "")
        return RunResult(run_id, status, final, error, steps, verification)

    @staticmethod
    def _acceptance_met(
        acceptance: "Callable[[EvidenceLedger], bool] | None", ledger: EvidenceLedger,
    ) -> "bool | None":
        """验收函数由调用方提供（确定性代码），不读自然语言的"验收标准"。

        没有验收函数 = 没有可自动校验的标准 → None，verify() 最多给 completed_unverified。
        验收函数自己出错同样按"没验过"处理：既不能伪装成"已验证"，也不能中断 Run。
        """
        if acceptance is None:
            return None
        try:
            res = acceptance(ledger)
            return None if res is None else bool(res)
        except Exception as exc:  # noqa: BLE001
            log.warning("验收函数异常，按未验证处理：%s", exc)
            return None

    @staticmethod
    def _now_iso() -> str:
        from datetime import datetime
        return datetime.now().isoformat(timespec="seconds")
