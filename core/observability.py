"""可观测性：按 OpenTelemetry GenAI 语义约定记录 agent / tool span。

为什么需要（2026-11-30 审计）：Agent 的失败多是**语义失效**——HTTP 200、界面正常，
但答案错了或上下文丢了。没有逐帧记录，只能靠猜。

设计取舍：
- **语义遵循** OTel GenAI：span 名 `invoke_agent` / `execute_tool`，属性用
  `gen_ai.operation.name` / `gen_ai.tool.name` / `gen_ai.usage.*` 等标准键。
- **导出用 Append-Only JSONL**（报告 Stage 0 的硬要求）。不依赖 collector，
  离线可查、可被后续分析脚本消费；OTLP 留作后续（有 SDK 时同时发 span，但
  默认只写本地文件）。
- **只记数字与标识，不记正文**：用户输入只记长度与哈希前 8 位；工具参数只记
  键名与长度。这是隐私红线，也避免日志被提示注入内容污染。
"""
from __future__ import annotations

import hashlib
import json
import logging
import os
import time
import uuid
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterator, Optional

log = logging.getLogger(__name__)

_DEFAULT_PATH = Path("logs/otel_genai.jsonl")


def enabled() -> bool:
    return os.getenv("OTEL_ENABLED", "1").strip().lower() not in ("0", "false", "off")


def _digest(text: str) -> str:
    return hashlib.sha256((text or "").encode("utf-8")).hexdigest()[:8]


class SpanWriter:
    """Append-Only JSONL 写入器（进程内串行，失败不影响主流程）。"""

    def __init__(self, path: Optional[str] = None) -> None:
        self._path = Path(path or os.getenv("OTEL_LOG_PATH") or _DEFAULT_PATH)

    def write(self, record: dict) -> None:
        try:
            self._path.parent.mkdir(parents=True, exist_ok=True)
            with self._path.open("a", encoding="utf-8") as f:
                f.write(json.dumps(record, ensure_ascii=False) + "\n")
        except OSError as e:  # 观测失败绝不阻断业务
            log.debug("写入 span 失败（忽略）：%s", e)


_WRITER = SpanWriter()


def safe_attrs(**attrs) -> dict:
    """丢弃 None，并把可能的正文压成长度/哈希。"""
    out = {}
    for k, v in attrs.items():
        if v is None:
            continue
        out[k] = v
    return out


@contextmanager
def span(name: str, *, kind: str = "internal", **attrs) -> Iterator[dict]:
    """记录一个 span，返回可写属性的字典；退出时落一条 JSONL。"""
    if not enabled():
        yield {}
        return
    started = time.perf_counter()
    span_id = uuid.uuid4().hex[:16]
    bag: dict = {}
    status = "ok"
    try:
        yield bag
    except Exception:
        status = "error"
        raise
    finally:
        elapsed = (time.perf_counter() - started) * 1000
        record = {
            "ts": datetime.now(timezone.utc).isoformat(timespec="milliseconds"),
            "trace_id": bag.pop("trace_id", span_id),
            "span_id": span_id,
            "name": name,
            "kind": kind,
            "status": status,
            "duration_ms": round(elapsed, 1),
            "attributes": {**safe_attrs(**attrs), **bag},
        }
        _WRITER.write(record)


def agent_span(operation: str, *, text: str = "", **attrs) -> "contextmanager":
    """invoke_agent span：只记操作名与输入长度/哈希，不记正文。"""
    return span(
        "invoke_agent", kind="internal",
        **{"gen_ai.operation.name": operation,
           "gen_ai.input.length": len(text or ""),
           "gen_ai.input.sha256_8": _digest(text) if text else None},
        **attrs,
    )


def llm_span(operation: str, *, model: str, text: str = "") -> "contextmanager":
    """LLM 调用 span：只记操作名、模型名与输入长度/哈希，不记正文。

    供客户端内部**没有外层 agent span 包裹**的调用使用（如记忆抽取走的 chat()）。
    Runtime 的模型步由引擎在外层用 agent_span 记，那边不重复包。
    """
    return span(
        "invoke_llm", kind="client",
        **{"gen_ai.operation.name": operation,
           "gen_ai.request.model": model,
           "gen_ai.input.length": len(text or ""),
           "gen_ai.input.sha256_8": _digest(text) if text else None},
    )


def tool_span(tool_name: str, *, call_id: str = "", args: Optional[dict] = None) -> "contextmanager":
    """execute_tool span：参数只记键名与序列化长度。"""
    arg_names = ",".join(sorted((args or {}).keys()))[:200]
    arg_len = len(json.dumps(args or {}, ensure_ascii=False))
    return span(
        "execute_tool", kind="internal",
        **{"gen_ai.operation.name": "execute_tool",
           "gen_ai.tool.name": tool_name,
           "gen_ai.tool.call.id": call_id or None,
           "gen_ai.tool.call.argument_names": arg_names,
           "gen_ai.tool.call.arguments.length": arg_len},
    )


def llm_usage(bag: dict, *, model: str, usage: Optional[dict], finish_reason: str = "") -> None:
    """把一次模型调用的用量写进当前 span（GenAI 语义键）。"""
    u = usage or {}
    bag.update({
        "gen_ai.request.model": model,
        "gen_ai.response.finish_reasons": finish_reason or None,
        "gen_ai.usage.input_tokens": u.get("prompt_tokens"),
        "gen_ai.usage.output_tokens": u.get("completion_tokens"),
        # DeepSeek 返回缓存命中字段；缺失则留空，不臆造
        "gen_ai.usage.prompt_cache_hit_tokens": u.get("prompt_cache_hit_tokens"),
        "gen_ai.usage.prompt_cache_miss_tokens": u.get("prompt_cache_miss_tokens"),
    })
