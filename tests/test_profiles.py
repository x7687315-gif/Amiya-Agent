"""Stage 1 切片 1：三 Profile 配置分离（Chat / Agent / Research）。"""
from __future__ import annotations

from config import load_settings


def test_default_profiles(monkeypatch):
    monkeypatch.setenv("DEEPSEEK_API_KEY", "sk-test")  # 测试进程不读本机 .env（Stage A）
    monkeypatch.delenv("CHAT_MODEL", raising=False)
    monkeypatch.delenv("AGENT_MODEL", raising=False)
    monkeypatch.delenv("RESEARCH_MODEL", raising=False)
    s = load_settings()
    assert s.chat_model == "deepseek-flash"
    assert s.chat_thinking == "disabled"      # 关闭思考才能调 temperature
    assert s.agent_thinking == "enabled"
    assert s.agent_reasoning_effort == "high"
    assert s.research_thinking == "enabled"   # 联网深度搜索需要思考


def test_profile_env_override(monkeypatch):
    monkeypatch.setenv("DEEPSEEK_API_KEY", "sk-test")  # 测试进程不读本机 .env（Stage A）
    monkeypatch.setenv("CHAT_MODEL", "deepseek-v4-pro")
    monkeypatch.setenv("AGENT_REASONING_EFFORT", "low")
    s = load_settings()
    assert s.chat_model == "deepseek-v4-pro"
    assert s.agent_reasoning_effort == "low"
    # 未覆盖的 Profile 不受影响
    assert s.agent_model in ("deepseek-flash", "deepseek-v4-pro")


# ---------------------------------------------------------------------------
# Stage C（2026-12-12）：任务路径的 Agent Profile 真正接线
#
# 此前任务路径直接拿聊天客户端用：thinking 被显式关闭，AGENT_MODEL / AGENT_THINKING /
# AGENT_REASONING_EFFORT 读进了 Settings 却没有任何消费方——配置即幻觉（开工前文档 H7）。
# ---------------------------------------------------------------------------


def _settings(monkeypatch, **env):
    monkeypatch.setenv("DEEPSEEK_API_KEY", "sk-test")
    for name, value in env.items():
        monkeypatch.setenv(name, value)
    return load_settings()


def test_task_path_gets_its_own_agent_profile_client(monkeypatch):
    from core.application import build_task_llm

    llm = build_task_llm(_settings(
        monkeypatch, AGENT_MODEL="deepseek-v4-pro", AGENT_REASONING_EFFORT="low"))
    assert llm.model == "deepseek-v4-pro"
    assert llm.thinking == {"type": "enabled"}        # AGENT_THINKING 默认 enabled
    assert llm.reasoning_effort == "low"


def test_task_llm_falls_back_to_main_model_when_not_set(monkeypatch):
    from core.application import build_task_llm

    monkeypatch.delenv("AGENT_MODEL", raising=False)
    llm = build_task_llm(_settings(monkeypatch, DEEPSEEK_MODEL="deepseek-chat"))
    assert llm.model == "deepseek-chat"


def test_task_llm_disables_thinking_explicitly_when_asked(monkeypatch):
    """AGENT_THINKING=disabled 必须显式发 {"type": "disabled"}，不能靠「不发字段」——
    那等于交给服务端默认，而默认可能是开思考。"""
    from core.application import build_task_llm

    llm = build_task_llm(_settings(monkeypatch, AGENT_THINKING="disabled"))
    assert llm.thinking == {"type": "disabled"}
