"""H8 回归测试：无界面组合根 build_backend()（离线，零 Flet 依赖）。"""
from __future__ import annotations

import sys
from types import SimpleNamespace

from core.application import BackendBundle, build_backend
from core.persona import load_persona


def _minimal_settings(**overrides):
    base = dict(
        api_key="test-key",
        base_url="https://example.invalid/v1",
        model="deepseek-chat",
        chat_model="deepseek-chat",
        chat_thinking="disabled",
        research_model="deepseek-chat",
        research_thinking="disabled",
        agent_model="deepseek-chat",
        agent_thinking="disabled",
        agent_reasoning_effort=None,
        temperature=0.7,
        max_tokens=512,
        timeout=10.0,
        memory_enabled=False,
        memory_db_path=":memory:",
        embedding_backend="stub",
        embedding_model="stub",
        embedding_device="cpu",
        memory_min_vector=0.0,
        memory_min_keyword=0.0,
        memory_top_k=4,
        knowledge_dir="__nonexistent_knowledge_dir__",
        knowledge_extra_dirs=(),
        knowledge_top_k=4,
        knowledge_hybrid=False,
        extract_json_mode=False,
        enable_evolution_proposals=False,
        skills_enabled=False,
        skills_dir="__nonexistent_skills_dir__",
        history_limit=10,
        prompt_prefix_freeze=True,
        enable_crag_requery=False,
        enable_hyde_requery=False,
        enable_output_guard=False,
        extract_auto=False,
        default_extract_window=10,
        manual_extract_window=20,
        web_tools_enabled=False,
        web_search_enabled=False,
        url_reading_enabled=False,
        research_session_enabled=False,
        research_session_ttl_hours=24,
        research_session_max_chars=4000,
        research_session_auto_restart=False,
        runtime_enabled=False,
        enable_monotonic_guard=False,
        agent_max_steps=5,
        agent_max_timeout_seconds=30.0,
        agent_max_total_tokens=0,
        enable_strict_truthfulness_guard=False,
        scheduler_enabled=False,
        scheduler_interval_s=60.0,
        scheduler_autorun=False,
    )
    base.update(overrides)
    return SimpleNamespace(**base)


def test_build_backend_headless_minimal_returns_bundle():
    persona = load_persona()
    settings = _minimal_settings()
    bundle = build_backend(settings, persona)

    assert isinstance(bundle, BackendBundle)
    assert bundle.agent is not None
    assert bundle.llm is not None
    assert bundle.research_llm is not None
    assert bundle.memory is None
    assert bundle.research_runner is None
    assert bundle.runtime_stack is None
    assert bundle.task_runner is None
    assert bundle.scheduler is None
    assert bundle.monotonic_guard is None


def test_build_backend_module_does_not_import_flet():
    import core.application.bootstrap as bootstrap_mod

    assert "flet" not in bootstrap_mod.__dict__
    assert bootstrap_mod.__name__ == "core.application.bootstrap"
    # 确保没有通过 bootstrap 隐式引入 ui 包
    assert not any(
        getattr(v, "__module__", "").startswith("ui.")
        for v in bootstrap_mod.__dict__.values()
    )


def test_build_backend_wires_runtime_and_monotonic_guard_with_memory():
    persona = load_persona()
    settings = _minimal_settings(
        memory_enabled=True,
        runtime_enabled=True,
        enable_monotonic_guard=True,
        scheduler_enabled=True,
    )
    bundle = build_backend(
        settings,
        persona,
        request_approval=lambda req, cb: None,
        on_task_due=lambda task: None,
    )
    try:
        assert bundle.memory is not None
        assert bundle.runtime_stack is not None
        assert bundle.task_runner is not None
        assert bundle.approval_bridge is not None
        assert bundle.monotonic_guard is not None
        assert bundle.scheduler is not None
        assert bundle.health_checks
    finally:
        if bundle.approval_bridge is not None:
            bundle.approval_bridge.close()
        if bundle.runtime_stack is not None:
            bundle.runtime_stack.executor.shutdown()
