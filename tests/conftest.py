"""测试通用夹具。

隔离约定（Stage A，2026-12-12；技术债 H6）——单元测试的结果必须与「这台机器」无关：

1. 不读本机 .env。config.py 在模块导入时执行 load_dotenv()，所以本文件在**任何项目代码
   被导入之前**把 AMIYA_SKIP_DOTENV 置为 1；config.py 见到它就跳过加载。
2. 每条用例开始前清掉 config.py 会读取的环境变量：load_settings() 只能看到代码默认值，
   或本条用例自己用 monkeypatch 设的值（防止 shell 里 export 过的配置渗入）。
3. 不写真实运行日志。metrics / OTel span 重定向到会话级临时目录——过去一次全量测试会往
   logs/otel_genai.jsonl 写入几十条 model=fake 的假 span，污染真实观测数据。

真实 DeepSeek API 用例默认跳过，需显式 AMIYA_RUN_LIVE_API_TESTS=1
（见 tests/test_extraction_quality.py）。不变式由 tests/test_env_isolation.py 守护。
"""
from __future__ import annotations

import os
import sys

# 必须先于任何 `import config` / `import core.*`。pytest 在收集（导入）任何测试模块之前先
# 导入 conftest，所以放在模块顶部、项目代码导入之前。顺序若被破坏，下面的断言会让整个
# 测试会话立刻失败——宁可跑不起来，也不要悄悄跑在真实配置上。
os.environ["AMIYA_SKIP_DOTENV"] = "1"
assert "config" not in sys.modules, (
    "tests/conftest.py 必须先于 config 模块导入，否则本机 .env 已被加载，测试结果不可信"
)

import flet as ft  # noqa: E402
import pytest  # noqa: E402

# config.py 的 load_settings() 读取的全部环境变量。
# 新增配置项时必须同步这里——tests/test_env_isolation.py 会对照 config.py 源码检查漂移。
CONFIG_ENV_NAMES = (
    # 模型与生成参数
    "DEEPSEEK_API_KEY", "DEEPSEEK_BASE_URL", "DEEPSEEK_MODEL",
    "TEMPERATURE", "MAX_TOKENS", "TIMEOUT", "HISTORY_LIMIT",
    # 记忆 / 嵌入
    "MEMORY_ENABLED", "MEMORY_DB_PATH", "MEMORY_TOP_K", "MEMORY_MIN_VECTOR",
    "MEMORY_MIN_KEYWORD",
    "EMBEDDING_BACKEND", "EMBEDDING_MODEL", "EMBEDDING_DEVICE",
    # 知识检索
    "KNOWLEDGE_DIR", "KNOWLEDGE_TOP_K", "KNOWLEDGE_EXTRA_DIRS",
    "KNOWLEDGE_HYBRID", "ENABLE_HYDE_REQUERY",
    # 记忆抽取
    "EXTRACT_AUTO", "EXTRACT_JSON_MODE", "DEFAULT_EXTRACT_WINDOW", "MANUAL_EXTRACT_WINDOW",
    # 语音
    "TTS_VOICE", "TTS_TEXT_LANG", "TTS_ENABLED",
    # 界面
    "UI_SKIN", "UI_LAYOUT", "UI_LEFT_WIDTH", "UI_RIGHT_WIDTH",
    # 能力开关
    "RUNTIME_ENABLED", "WEB_TOOLS_ENABLED", "WEB_SEARCH_ENABLED", "URL_READING_ENABLED",
    "SCHEDULER_ENABLED", "SCHEDULER_INTERVAL_S", "SCHEDULER_AUTORUN",
    "SKILLS_ENABLED", "SKILLS_DIR",
    "ENABLE_OUTPUT_GUARD", "ENABLE_MONOTONIC_GUARD", "ENABLE_EVOLUTION_PROPOSALS",
    "ENABLE_CRAG_REQUERY", "ENABLE_STRICT_TRUTHFULNESS_GUARD",
    "PROMPT_PREFIX_FREEZE",
    # 三 Profile 与 Runtime 预算
    "CHAT_MODEL", "CHAT_THINKING",
    "AGENT_MODEL", "AGENT_THINKING", "AGENT_REASONING_EFFORT",
    "AGENT_MAX_STEPS", "AGENT_MAX_TIMEOUT_SECONDS", "AGENT_MAX_TOTAL_TOKENS",
    "RESEARCH_MODEL", "RESEARCH_THINKING",
    "RESEARCH_SESSION_ENABLED", "RESEARCH_SESSION_TTL_HOURS",
    "RESEARCH_SESSION_MAX_CHARS", "RESEARCH_SESSION_AUTO_RESTART",
)


@pytest.fixture
def config_env_names() -> tuple:
    """供漂移守卫测试（tests/test_env_isolation.py）对照 config.py 源码使用。"""
    return CONFIG_ENV_NAMES


@pytest.fixture(autouse=True)
def _pure_default_env(monkeypatch):
    """清掉 config.py 读取的环境变量：load_settings() 只看到代码默认值。"""
    for name in CONFIG_ENV_NAMES:
        monkeypatch.delenv(name, raising=False)


@pytest.fixture(scope="session", autouse=True)
def _isolate_runtime_logs(tmp_path_factory):
    """测试不写真实运行日志（logs/metrics.jsonl、logs/otel_genai.jsonl）。

    两个模块都在调用时查模块级路径常量，所以替换模块属性即可；个别用例自己
    monkeypatch 到 tmp_path 的行为不受影响（用例级覆盖在会话级之上）。
    """
    import core.llm_client as llm_client
    import core.observability as observability

    log_dir = tmp_path_factory.mktemp("runtime-logs")
    patch = pytest.MonkeyPatch()
    patch.setattr(llm_client, "_METRICS_PATH", log_dir / "metrics.jsonl")
    patch.setattr(
        observability, "_WRITER",
        observability.SpanWriter(str(log_dir / "otel_genai.jsonl")),
    )
    yield
    patch.undo()


@pytest.fixture(autouse=True)
def _noop_control_update(monkeypatch):
    monkeypatch.setattr(ft.Control, "update", lambda self, *a, **k: None)
