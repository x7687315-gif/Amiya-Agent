"""可观测性测试：GenAI 语义键、隐私脱敏、开关。"""
from __future__ import annotations

import json

import core.observability as obs


def _read(path):
    return [json.loads(l) for l in path.read_text(encoding="utf-8").splitlines() if l.strip()]


def test_agent_span_records_genai_attributes(tmp_path, monkeypatch):
    w = obs.SpanWriter(str(tmp_path / "otel.jsonl"))
    monkeypatch.setattr(obs, "_WRITER", w)

    with obs.agent_span("agent.step", text="很私密的一句话") as bag:
        obs.llm_usage(bag, model="deepseek-flash",
                      usage={"prompt_tokens": 10, "completion_tokens": 3,
                             "prompt_cache_hit_tokens": 8},
                      finish_reason="stop")

    rec = _read(tmp_path / "otel.jsonl")[0]
    attrs = rec["attributes"]
    assert rec["name"] == "invoke_agent"
    assert attrs["gen_ai.operation.name"] == "agent.step"
    assert attrs["gen_ai.request.model"] == "deepseek-flash"
    assert attrs["gen_ai.usage.input_tokens"] == 10
    assert attrs["gen_ai.usage.prompt_cache_hit_tokens"] == 8
    assert attrs["gen_ai.response.finish_reasons"] == "stop"


def test_span_does_not_store_raw_text(tmp_path, monkeypatch):
    w = obs.SpanWriter(str(tmp_path / "otel.jsonl"))
    monkeypatch.setattr(obs, "_WRITER", w)

    with obs.agent_span("chat", text="我的身份证号是 123456"):
        pass

    raw = (tmp_path / "otel.jsonl").read_text(encoding="utf-8")
    assert "身份证" not in raw and "123456" not in raw


def test_tool_span_records_names_not_values(tmp_path, monkeypatch):
    w = obs.SpanWriter(str(tmp_path / "otel.jsonl"))
    monkeypatch.setattr(obs, "_WRITER", w)

    with obs.tool_span("create_task", call_id="c1",
                       args={"title": "交实验报告", "due_at": "2026-12-01"}):
        pass

    attrs = _read(tmp_path / "otel.jsonl")[0]["attributes"]
    assert attrs["gen_ai.tool.name"] == "create_task"
    assert attrs["gen_ai.tool.call.id"] == "c1"
    assert "due_at" in attrs["gen_ai.tool.call.argument_names"]
    assert "交实验报告" not in json.dumps(attrs, ensure_ascii=False)


def test_disabled_writes_nothing(tmp_path, monkeypatch):
    w = obs.SpanWriter(str(tmp_path / "otel.jsonl"))
    monkeypatch.setattr(obs, "_WRITER", w)
    monkeypatch.setenv("OTEL_ENABLED", "0")

    with obs.agent_span("chat", text="x"):
        pass

    assert not (tmp_path / "otel.jsonl").exists()


def test_error_span_marks_status(tmp_path, monkeypatch):
    w = obs.SpanWriter(str(tmp_path / "otel.jsonl"))
    monkeypatch.setattr(obs, "_WRITER", w)

    try:
        with obs.tool_span("boom", call_id="c2", args={}):
            raise RuntimeError("x")
    except RuntimeError:
        pass

    assert _read(tmp_path / "otel.jsonl")[0]["status"] == "error"
