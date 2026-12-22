"""测试隔离的不变式（Stage A，2026-12-12；技术债 H6）。

这些用例守的是「测试基础设施」本身，而不是某个业务模块：

- 测试进程不加载本机 .env——否则本机 .env 里的 RUNTIME_ENABLED=1 之类会让结果因机而异；
- load_settings() 在测试里读到的是代码默认值，而不是本机配置；
- config.py 新增环境变量时，conftest 的清理清单必须同步（漂移守卫）；
- 测试不写仓库里的真实运行日志。

背景：2026-12-11 之前，本机 .env 配了 Key 之后，全量 pytest 每次都会真调 4 次 DeepSeek，
且一次全量运行往 logs/otel_genai.jsonl 写入几十条 model=fake 的假 span。
"""
from __future__ import annotations

import inspect
import os
import re
from pathlib import Path

import pytest

import config
from config import load_settings

_REPO_ROOT = Path(__file__).resolve().parents[1]
_ENV_READ = re.compile(r'(?:os\.getenv|_env_bool)\(\s*"([A-Z][A-Z0-9_]+)"')


def test_test_process_never_loads_the_local_env_file():
    """conftest 已置位跳过开关，且 Key 不在进程环境里（真实 Key 只经 live_api_key 夹具注入单条用例）。"""
    assert os.environ.get("AMIYA_SKIP_DOTENV") == "1"
    assert "DEEPSEEK_API_KEY" not in os.environ


def test_no_key_from_env_file_leaked_into_the_process_env(config_env_names):
    """仓库根 .env 里写过的配置键，一个都不该出现在测试进程的环境里（.env 不存在时跳过）。"""
    env_path = _REPO_ROOT / ".env"
    if not env_path.exists():
        pytest.skip("本机没有 .env，无可对照")
    from dotenv import dotenv_values

    # 只读成字典，不写 os.environ——这正是被测行为本身
    present = sorted(k for k in dotenv_values(env_path) if k in config_env_names)
    assert present, ".env 里没有任何配置键，无可对照"
    leaked = [k for k in present if k in os.environ]
    assert leaked == [], f"以下来自 .env 的键泄入了测试进程环境：{leaked}"


def test_settings_in_tests_are_code_defaults_not_local_config(monkeypatch):
    """本机 .env 把 RUNTIME_ENABLED / WEB_TOOLS_ENABLED 写成 1；测试里必须仍是代码默认值 False。"""
    monkeypatch.setenv("DEEPSEEK_API_KEY", "sk-test")
    s = load_settings()
    assert s.runtime_enabled is False
    assert s.web_tools_enabled is False
    assert s.model == "deepseek-flash"
    assert s.chat_model == "deepseek-flash"
    assert s.embedding_backend == "auto"


def test_conftest_env_list_covers_every_variable_config_reads(config_env_names):
    """漂移守卫：config.py 新增 os.getenv / _env_bool 读取项时，conftest 的清理清单必须同步。

    做法：从 config.py 源码里扫出所有读取的环境变量名，与清单做集合相等比较。
    """
    scanned = set(_ENV_READ.findall(inspect.getsource(config)))

    missing = sorted(scanned - set(config_env_names))    # 新增了配置但没进清单 → 会漏清
    stale = sorted(set(config_env_names) - scanned)      # 清单里有、config 已不读 → 可删
    assert not missing, f"config.py 新增了环境变量但 conftest.CONFIG_ENV_NAMES 未同步：{missing}"
    assert not stale, f"conftest.CONFIG_ENV_NAMES 里存在 config.py 已不读取的项：{stale}"


def test_runtime_logs_are_redirected_away_from_the_repo():
    """metrics / OTel span 必须写到临时目录，而不是仓库的 logs/。"""
    import core.llm_client as llm_client
    import core.observability as observability

    metrics = Path(llm_client._METRICS_PATH).resolve()
    otel = Path(observability._WRITER._path).resolve()

    assert not metrics.is_relative_to(_REPO_ROOT), f"metrics 仍指向仓库内：{metrics}"
    assert not otel.is_relative_to(_REPO_ROOT), f"OTel span 仍指向仓库内：{otel}"
    assert metrics.name == "metrics.jsonl" and otel.name == "otel_genai.jsonl"
