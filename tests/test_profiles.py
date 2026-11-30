"""Stage 1 切片 1：三 Profile 配置分离（Chat / Agent / Research）。"""
from __future__ import annotations

from config import load_settings


def test_default_profiles(monkeypatch):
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
    monkeypatch.setenv("CHAT_MODEL", "deepseek-v4-pro")
    monkeypatch.setenv("AGENT_REASONING_EFFORT", "low")
    s = load_settings()
    assert s.chat_model == "deepseek-v4-pro"
    assert s.agent_reasoning_effort == "low"
    # 未覆盖的 Profile 不受影响
    assert s.agent_model in ("deepseek-flash", "deepseek-v4-pro")
