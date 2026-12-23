"""轻量启动器 launcher.py 单元测试（路径解析、探活与优雅降级）。"""
from __future__ import annotations

import socket
from pathlib import Path

import launcher


def test_resolve_agent_dir_finds_project_root():
    root = launcher.resolve_agent_dir(Path(__file__).resolve().parent)
    assert (root / "main.py").is_file()
    assert (root / "ui" / "app.py").is_file()


def test_resolve_config_reads_defaults_and_avatar():
    cfg = launcher.resolve_config(Path(__file__).resolve().parent.parent)
    assert cfg.agent_entry.name == "main.py"
    assert cfg.tts_port > 0
    assert cfg.tts_wait_sec >= 0
    assert cfg.avatar_path is not None and cfg.avatar_path.is_file()


def test_probe_tts_returns_false_on_unused_port():
    # 绑定一个临时端口随即关闭，确保连接被拒绝时返回 False（不抛异常）
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.bind(("127.0.0.1", 0))
    port = sock.getsockname()[1]
    sock.close()
    assert launcher.probe_tts("127.0.0.1", port, timeout=0.2) is False


def test_has_gpt_sovits_gracefully_returns_false_for_missing_dir(tmp_path: Path):
    cfg = launcher.resolve_config(Path(__file__).resolve().parent.parent)
    missing_cfg = launcher.LauncherConfig(
        agent_dir=cfg.agent_dir,
        agent_pythonw=cfg.agent_pythonw,
        agent_python=cfg.agent_python,
        agent_entry=cfg.agent_entry,
        gpt_dir=tmp_path / "nonexistent_tts",
        gpt_python=tmp_path / "nonexistent_tts" / "runtime" / "python.exe",
        gpt_entry=tmp_path / "nonexistent_tts" / "api_v2.py",
        gpt_cfg=cfg.gpt_cfg,
        tts_host="127.0.0.1",
        tts_port=9880,
        tts_wait_sec=5,
        avatar_path=cfg.avatar_path,
    )
    assert launcher.has_gpt_sovits(missing_cfg) is False
