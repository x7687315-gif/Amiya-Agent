# Stage A 技术报告：固化 pytest 运行环境与测试隔离（2026-12-12）

> 对应技术债：**H6**（测试读真实 `.env`；有 Key 时真调付费 API）、**H10**（依赖冲突使裸 `pytest` 启动崩溃，规避参数未固化）
> 代码基线：`master` @ `428ab94`。本阶段 11 个文件为暂存快照。我执行的三次 `git commit` 都被 Mimosa 提交前扫描拦截（既有代码里的高危项），未绕过；提交需由你在本地终端执行，提交号待回填。详见 `STAGE_B_REPORT_2026-12-12.md` §8。（本行于 2026-12-12 更正，原稿写的是"同批提交"。）
> 结果：`.venv\Scripts\python.exe -m pytest -q` → **707 passed, 9 skipped in 31.20s**，外联尝试 **0 次**。

---

## 0. 结论

| 目标 | 状态 | 证据 |
|---|---|---|
| 裸 `pytest` 可直接启动，不需手工拼参数 | 完成 | `pytest.ini`；原命令全量通过，退出码 0 |
| 测试不读本机 `.env` | 完成 | conftest 置 `AMIYA_SKIP_DOTENV=1` + 每条用例前清环境；`.env` 里的键 0 个泄入进程 |
| 测试中 `load_settings()` 读到代码默认值 | 完成 | `tests/test_env_isolation.py`：本机 `.env` 写 `RUNTIME_ENABLED=1`，测试里读到 `False` |
| 付费用例不自动执行 | 完成 | 4 条用例默认 skip，需 `AMIYA_RUN_LIVE_API_TESTS=1`；socket 层拦截证明外联 0 次 |
| 导入期端口探测清除 | 完成 | 全量 `--collect-only` 在「所有连接一律拦截」下 0.92s 收集完 716 条，0 次连接尝试 |
| antlr 冲突的最小处理方案 | 已确认并记录 | 禁用插件（已做）；venv 清理未执行，见 §2.6 |

**测试数变化**：旧基线 `706 passed / 5 skipped` → 新基线 `707 passed / 9 skipped`。

| | 旧 | 新 |
|---|---|---|
| 离线用例通过 | 702 | 702 |
| 真实 API 用例 | 4 条**真调 DeepSeek 并通过** | 4 条 skip（需 opt-in） |
| TTS 集成用例（9880 未开） | 5 条 skip | 5 条 skip |
| 新增隔离不变式测试 | — | 5 条通过 |
| 合计 | 711 | 716 |

---

## 1. 探查：与任务描述不一致的事实

动手前逐项核实，有四处和预期不同，其中两处涉及我自己之前的表述。

**1.1 那 4 条真实用例过去并不是"skipped"，而是在真跑。**
本机 `.env` 有真实 Key（`sk-` 开头、30+ 字符、非占位符），所以 `test_extraction_quality.py` 的
`HAS_KEY` 为真，4 条用例每次全量都执行并通过。旧基线的 5 个 skipped **全部**来自 TTS 文件。
我在开工前文档里写的"就是那 4 个 skipped 的来源"是错的，已更正（见 §7）。

**1.2 我 12 月 11 日的基线运行产生了副作用。**
`metrics.jsonl` 里没有 12-11 的真实调用记录，是因为旧路径 `chat()` 根本不记 metrics（`core/llm_client.py:299`），
不是因为没调用。按用例计数可以确定那次运行真调了 4 次 DeepSeek。量很小，但它发生了。
同一次运行还往真实日志写了 35 条假 span（23:42:05–23:42:44）和 1 条假用量记录。

**1.3 测试套件一直在污染真实运行日志。**

| 文件 | 规模 | 其中测试产物 |
|---|---|---|
| `logs/metrics.jsonl` | 261 条 | **29 条** `model='m'`（11-30：5，12-01：13，12-08：10，12-11：1） |
| `logs/otel_genai.jsonl` | 1257 条 | **222 条** `model='fake'`；没有任何一条带真实模型名 |

`'m'` 和 `'fake'` 是测试替身用的模型名，可以确定来自测试。OTel 里其余为空值的 span 无法区分来自测试还是 lab 脚本。
后果是成本统计和观测数据都掺了假数据。任务描述里没有这一条，属于同一类问题（测试碰了真实机器状态），本阶段一并处理（§2.5）。

**1.4 还有 3 条测试隐式依赖真实 Key。**
`test_config_defaults`、`test_default_profiles`、`test_profile_env_override` 调 `load_settings()` 却不设 Key，
过去能过只是因为真实 `.env` 提供了 Key。切断后它们会直接抛 `ConfigError`。

**1.5 "偶发启动崩溃"其实是确定性的。**
不带 `-p no:hydra_pytest` 跑任何测试文件都会崩（`--version` 不触发，所以容易误判为偶发）：

```
File "...\antlr4\atn\ATNDeserializer.py", line 50, in checkVersion
    raise Exception("Could not deserialize ATN with version {} (expected {}).".format(ord(version), SERIALIZED_VERSION))
Exception: Could not deserialize ATN with version 3 (expected 4).
```

---

## 2. 做了什么，怎么做的

### 2.1 `pytest.ini`（新增）

```ini
[pytest]
testpaths = tests
addopts = -p no:hydra_pytest -p no:cacheprovider
```

- `-p no:hydra_pytest`：不再加载 hydra 的 pytest 插件，崩溃消失。
- `-p no:cacheprovider`：不在仓库内写 `.pytest_cache`。**副作用**：`--lf` / `--ff` / `--sw` 不可用。
- 文件头注释写明了原因，避免后人看到 `-p no:` 不知所云。

### 2.2 切断对本机 `.env` 的依赖

**`config.py`（本轮唯一的非测试文件，按任务步骤 3 的要求修改）**

```python
if os.environ.get("AMIYA_SKIP_DOTENV") != "1":
    load_dotenv()
```

`+4 / −1`。运行时行为不变：不设这个变量时和原来完全一样。

**`tests/conftest.py`**（重写，10 行 → 105 行）做了三件事：

1. **模块顶部**置 `os.environ["AMIYA_SKIP_DOTENV"] = "1"`，早于任何项目代码导入。
   并断言 `"config" not in sys.modules`：若导入顺序被破坏，整个会话立刻失败，而不是悄悄跑在真实配置上。
2. **每条用例前清环境**（autouse 夹具）：把 `config.py` 会读取的 68 个环境变量逐个 `delenv`。
   这一步防的是另一条渗入通道——shell 里 `export` 过的配置。用例自己用 `monkeypatch.setenv` 设的值不受影响。
3. **日志重定向**（会话级 autouse 夹具）：把 `core.llm_client._METRICS_PATH` 和 `core.observability._WRITER`
   指向会话级临时目录。个别用例自己 monkeypatch 到 `tmp_path` 的行为不受影响。

**`tests/test_env_isolation.py`（新增，5 条）** 把上述约定固定成不变式：

| 用例 | 守的是什么 |
|---|---|
| `test_test_process_never_loads_the_local_env_file` | 跳过开关已置位，Key 不在进程环境里 |
| `test_no_key_from_env_file_leaked_into_the_process_env` | `.env` 里写过的配置键，一个都没进进程环境（无 `.env` 的机器上 skip） |
| `test_settings_in_tests_are_code_defaults_not_local_config` | 本机 `.env` 写 `RUNTIME_ENABLED=1`，测试里读到 `False` |
| `test_conftest_env_list_covers_every_variable_config_reads` | **漂移守卫**：扫 `config.py` 源码里所有 `os.getenv` / `_env_bool` 读取项，与 conftest 清单做集合相等 |
| `test_runtime_logs_are_redirected_away_from_the_repo` | metrics / OTel 路径不在仓库内 |

### 2.3 付费 API 用例改为显式 opt-in

`tests/test_extraction_quality.py`：

- 删除模块导入期的 `load_dotenv()`。
- 跳过条件改为 **`AMIYA_RUN_LIVE_API_TESTS=1` 且能拿到 Key**。未 opt-in 时连 `.env` 都不读。
- 新增 `live_api_key` 夹具：opt-in 时把 Key 注入**本条用例**的环境，用例结束即还原。
  这样即使开了 opt-in，其余 700 多条用例仍然跑在代码默认值上。
- 两种跳过理由可区分：未 opt-in / 已 opt-in 但找不到 Key。
- 直跑入口 `python tests/test_extraction_quality.py` 保留，那里才显式读 `.env`（直跑本身就是真实调用）。

### 2.4 TTS 导入期探测改为延迟探测

`tests/test_tts_service.py`：删除模块级的 `SERVER_UP = _tts_server_up()`，改为两个夹具。

- `tts_server_up`（会话级）：结果按会话缓存，整个会话最多探测一次。
- `live_service`：5 条依赖 9880 的用例改用它；服务没开就 skip。

只跑离线用例、或 `--collect-only` 时，不再发生任何网络动作。全量运行仍会探测一次
（9880 没开时约等 1.5 秒超时）——这一点和过去相同，省下的只是"不相关场景也要等"。

### 2.5 步骤之外的同类问题（已处理）

| 问题 | 处理 |
|---|---|
| 3 条测试隐式依赖真实 Key | 各加一行 `monkeypatch.setenv("DEEPSEEK_API_KEY", "sk-test")`，把隐式依赖变成显式 |
| 测试往真实日志写假数据 | conftest 日志重定向（§2.2 第 3 点）+ 一条不变式测试 |

这两项不在任务的 5 个步骤里。纳入的理由：都属于"测试结果取决于这台机器"的同一类问题，且改动只在测试文件内。
如果认为超出范围，日志重定向那一块可以单独撤掉（删掉 conftest 里的 `_isolate_runtime_logs` 和对应的一条测试），不影响其余部分。

### 2.6 antlr 冲突：确认的最小处理方案

**事实**

| 项 | 内容 |
|---|---|
| 谁需要 antlr 4.9.* | `hydra-core 1.3.2`、`omegaconf 2.3.0`（仅此二者） |
| 谁需要 hydra-core / hyperpyyaml / gdown | **没有任何已安装的包**（反向依赖为空） |
| 仓库代码是否 import 它们 | 否（`core` / `ui` / `tools` / `tts_web` / `tests` / `docs/2x/lab` 全部无命中） |
| 安装时间 | hydra / omegaconf / gdown / hyperpyyaml / ruamel：**2026-09-22 21:57–23:18** 同一会话；antlr 4.13.2：**2026-12-01 12:50** |
| 来源 | 无法确认。`funasr` 已不在 venv，`install.log` 是 8 月的且无相关记录 |

antlr 晚于 omegaconf 两个多月才被换成 4.13.2，这解释了为什么 12 月初的文档开始出现"pytest 启动崩溃"。

**方案与状态**

| 方案 | 效果 | 状态 |
|---|---|---|
| (A) `pytest.ini` 里 `-p no:hydra_pytest` | pytest 不再加载坏掉的插件；不依赖网络；对项目零风险 | **已做** |
| (B) 卸载 6 个孤儿包：`hydra-core omegaconf antlr4-python3-runtime hyperpyyaml ruamel.yaml gdown` | `pip check` 5 条消掉 4 条；离线可执行 | **未执行**，需你确认 |
| (B') 补装 `platformdirs` | 消掉最后 1 条（`pooch` 被 librosa / scipy / scikit-learn 依赖，不能卸） | **未执行**，当前网络下做不了 |
| (C) 降级 antlr 到 4.9.3 | 只消 2 条；让没人用的 hydra 恢复可导入 | 不推荐 |

**本机 pip 源当前不可达**：`--dry-run` 连 `platformdirs` 都报 `from versions: none`，应视为源不通而非包不存在。
所以 (B') 和 (C) 在本机当前网络下既执行不了也验证不了。我没有改动 venv（antlr 仍是 4.13.2）。

**建议**：(A) 已足以消除这个问题对测试的全部影响。是否做 (B) 取决于你是否在意 `pip check` 的输出——
这几个包项目不用，但我也无法确认你在本仓库之外是否用这个 venv 跑别的东西。

---

## 3. 验收证据

**3.1 原命令输出（原样）**

在本机存在 `.env` 且含 API Key 的环境下，仓库根目录执行 `.venv\Scripts\python.exe -m pytest -q`：

```
........................................................................ [ 10%]
........................................ssss............................ [ 20%]
........................................................................ [ 30%]
........................................................................ [ 40%]
........................................................................ [ 50%]
........................................................................ [ 60%]
........................................................................ [ 70%]
........................................................................ [ 80%]
........................................................................ [ 90%]
..........ssss.s....................................................     [100%]
707 passed, 9 skipped in 31.20s
```

退出码 0。9 个 skipped 的构成（`-rs`）：4 条 `test_extraction_quality.py`（需 opt-in）+ 5 条 `test_tts_service.py`（9880 未开）。

**3.2 逐项核对**

| 验收项 | 方法 | 结果 |
|---|---|---|
| 零失败 | 原命令 | 707 passed，0 failed |
| 无真实 API 请求 | 在 socket 层拦截全部非回环连接后跑全量 | **外联尝试 0 次**，结果不变（707 / 9） |
| 无真实 API 请求（间接） | 运行前后比对两份日志的 SHA-256 | 完全一致（261 行 / 1257 行） |
| 导入期无网络副作用 | 拦截**全部**连接（含回环）后 `--collect-only` | 716 条 0.92s 收集完，0 次尝试 |
| 读到代码默认值 | `test_env_isolation.py` 5 条 | 全部通过 |
| opt-in 路径未被改坏 | `AMIYA_RUN_LIVE_API_TESTS=1` + 假 Key + 拦截外联 | 4 条用例不再 skip，各尝试 12 次连接，全部被拦截 |
| 跳过理由正确 | 仅导入模块、不执行用例 | 未 opt-in / 已 opt-in 无 Key 两种理由均正确 |
| 其他启动方式 | `pytest.exe` 控制台脚本；从 `tests/` 目录运行 | 均通过 |
| 仓库内无新增残留 | `git status` | 只有预期的改动；未新写 `.pytest_cache` |

耗时从 46.7s 降到 31.2s。主要原因应是去掉了 4 次真实 API 调用，但我没有逐项计时，这只是推断。

---

## 4. 改动清单

| 文件 | 性质 | 规模 | 内容 |
|---|---|---|---|
| `pytest.ini` | 新增 | 15 行 | `testpaths` + `addopts` |
| `config.py` | **修改（非测试文件）** | +4 / −1 | `AMIYA_SKIP_DOTENV` 开关 |
| `tests/conftest.py` | 重写 | +98 / −3（10 → 105 行） | 跳过开关、清环境、日志重定向 |
| `tests/test_env_isolation.py` | 新增 | 83 行 | 5 条隔离不变式 |
| `tests/test_extraction_quality.py` | 修改 | +51 / −15 | opt-in 守卫、`live_api_key` 夹具 |
| `tests/test_tts_service.py` | 修改 | +32 / −25 | 延迟探测夹具 |
| `tests/test_profiles.py` | 修改 | +2 | 显式假 Key |
| `tests/test_cache_and_mode_routing.py` | 修改 | +3 / −1 | 显式假 Key |

合计：6 个已跟踪文件修改（+190 / −45），2 个新文件。**没有改动任何业务功能代码、检索算法或 UI 布局。**

---

## 5. 没做的、做不了的、新发现的技术债

**未做（不在本阶段范围）**

1. **历史脏数据没有清理。** `metrics.jsonl` 里 29 条、`otel_genai.jsonl` 里至少 222 条测试产物还在。
   清理是删用户数据，需要你决定。隔离只能保证以后不再写入。
2. **README 未更新。** 徽章和 §12 仍写 629 passed / 55 文件；现在是 707 / 70。
3. **公开仓库未同步。** 本地没有 remote。`pytest.ini`、conftest、两个新文件都需要手工带过去。
   那边 CI 用 `hashing` 嵌入后端、没有 `.env`，按代码逻辑兼容（无 `.env` 时一条测试会 skip），**但未实测**。
4. **没有加常驻的 socket 拦截。** 本次的外联检查是一次性探针，脚本在仓库外，没有入库。
   结构上的保证是：Key 不在环境里，请求发不出去。但将来若有人新增一条不需要 Key 的联网用例，不会有东西拦它。

**已知局限**

5. 清环境是一份**显式清单**（68 项）。漂移守卫只认 `os.getenv("…")` / `_env_bool("…")` 两种字面量写法；
   换别的读取方式会漏。`config.py` 之外读的环境变量（`OTEL_*`、`HF_*`、`AMIYA_DEBUG_TOGGLE` 等）不在清理范围内。
6. `-p no:cacheprovider` 使 `--lf` / `--ff` 不可用。

**新发现的技术债**

7. **真实用例在 API 失败时会虚假通过。** opt-in 探针里连接被拦，Case 2 / 3 / 4 因为"没有候选"而通过，只有 Case 1 失败。
    这 3 条用例应先断言"LLM 调用成功"再检查候选，否则网络一断它们就变成永远通过的空测试。
8. **旧路径 `chat()` 不记 metrics 也不记 span**（`core/llm_client.py:299`）。抽取走的正是这条路，所以真实抽取调用在日志里完全不可见。
    这就是 1.2 里"日志查不到"的原因。
9. **pip 源在本机不可达**，任何需要装包的环境修复当前都做不了。
10. **仓库工作区的行尾本来就不统一**（既有状态，非本阶段造成）：328 个文本文件里 242 个 LF、80 个 CRLF、5 个混合。
    git 索引一律存 LF（`core.autocrlf=true`），不影响提交内容和测试。5 个混合行尾文件未处理，属卫生问题：
    `tests/test_grounding.py` 和根目录 4 份 UI 计划文档。

---

## 6. 需要你拍板

1. 是否卸载 6 个孤儿包（方案 B）？见 §2.6。
2. 是否清理日志里的历史脏数据？范围见 §5 第 1 条。
3. 是否把"步骤外"的日志重定向保留下来？见 §2.5，可单独撤。

**提交状态（2026-12-12 更正）**：按指示执行了 `git commit`，被 Mimosa 提交前扫描拦截，**没有生成提交**；
审核后又重试两次，均被拦截（剩 5 个既有代码里的 SSRF 项）。我没有绕过。Stage A 的 11 个文件以暂存快照的形式
留在索引里；截至本行写成时，`master` 仍指向 `428ab94`，没有 push。待你在本地终端提交。
详见 `STAGE_B_REPORT_2026-12-12.md` §8。

---

## 7. 本阶段对自身表述的更正

如实记录，不回避：

| 原表述 | 事实 | 处理 |
|---|---|---|
| 开工前文档 §6："4 个用例每次全量跑都请求 DeepSeek（就是那 4 个 skipped 的来源）" | 4 个用例不 skip、真跑并通过；5 个 skipped 全部来自 TTS | 已更正该行，并在文末加了更正说明 |
| 开工前文档称 antlr 冲突导致"偶发启动崩溃"（转录自阶段报告） | 确定性崩溃 | 已在 §2.6 写明 |
| 12-11 的基线运行被我当作"只读" | 真调了 4 次 DeepSeek，写入 35 条假 span 和 1 条假用量记录 | 无法撤回；在本报告记录。本阶段之后不会再发生 |
| 开工前文档的技术债表只登记了"读 `.env`"和"真调 API" | 还有 3 条测试隐式依赖 Key、测试写真实日志 | 已补入 |
| 过程中我曾向用户报告"被修改的测试文件行尾变成了 LF，工作区其余是 CRLF" | 工作区本来就不统一（242 LF / 80 CRLF），那 4 个文件改动前就是 LF | 已在 §5 第 10 条改为事实表述 |
| 本报告原稿："本阶段改动与报告同批提交""提交本身已按指示在本地完成，未 push"（Stage B 期间发现） | `git commit` 被 Mimosa pre-commit 钩子拦截，没有生成提交；只有暂存快照 | 已更正第 4 行与 §6 末尾的提交状态 |

---

## 附：复现与日常用法

```bat
:: 日常全量（在仓库根目录；不需要任何额外参数）
.venv\Scripts\python.exe -m pytest -q

:: 查看跳过原因
.venv\Scripts\python.exe -m pytest -q -rs

:: 真的要跑那 4 条付费用例时（按 token 计费）
set AMIYA_RUN_LIVE_API_TESTS=1
.venv\Scripts\python.exe -m pytest tests/test_extraction_quality.py -v

:: 只验证隔离本身
.venv\Scripts\python.exe -m pytest tests/test_env_isolation.py -v
```

旧的写法 `-m pytest -q -p no:hydra_pytest` 仍然可用，只是参数已经冗余。
`docs/2x/TECHNICAL_REPORT.md` §10 复现指南里的长命令可以照抄，不必改。
