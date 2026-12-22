# Stage C 技术报告：死配置瘦身、双模式客户端 / 预算真实接线与工具前缀冻结（2026-12-12）

> 对应技术债：**H7**（死配置被当作可用能力）、**N4**（`chat()` 不记 metrics / span）、**M23**（密钥脱敏不一致）、
> **N7**（计算器常量类型）、**N8**（引擎预检不认能力名）、**N10**（非完成终态的 `verification` 为空）、
> **M3**（`_count_tokens` 重复定义）
> 代码基线：`master` @ `428ab94` + Stage A 暂存快照 + Stage B 未提交改动
> 结果：`.venv\Scripts\python.exe -m pytest -q` → **835 passed, 9 skipped in 40.91s**，退出码 0，外联尝试 **0 次**
> 提交状态（成文时）：**未提交、未 push、暂存区未动**。按你的指示，本阶段没有尝试 `git commit`。
> 验收后追加：按你的指示尝试提交 Stage A，被 Mimosa 第四次拦截（原因与前三次相同），仍未提交，见 §8。

---

## 0. 结论

| 目标 | 状态 | 证据 |
|---|---|---|
| 死配置数量归零 | 完成 | 附 A：60 个环境变量逐个列出真实消费方 |
| `AGENT_MODEL` / `AGENT_THINKING` / `AGENT_REASONING_EFFORT` / `AGENT_MAX_*` 真实接线 | 完成 | §2.1、§2.3 |
| `chat()` 补 metrics + span（N4）；错误分支统一脱敏（M23） | 完成 | §2.2 |
| 消除 `engine.py` 写死的 5 与 0；触顶写明确 `stop_reason` | 完成 | §2.3 |
| N8、N10、M3 | 完成 | §2.3 |
| 确认 tools 声明排序确定、交替请求字节一致 | 完成（生产代码无需改动） | §2.4 |
| N7：`'a'*10**9` 毫秒级拦截 | 完成 | §2.5，实测 0.099 ms |
| 快路径字节等价守护不被破坏 | 完成 | §4.3，含与 HEAD 的差分核对 |

**测试数变化**：`775 passed / 9 skipped` → `835 passed / 9 skipped`，新增 **60 条**。

| 项 | 内容 | 新增测试 | 旧代码上失败 | 该项完成后的全量 |
|---|---|---|---|---|
| 1 | H7 死配置清理 | 8 | 8 | 783 |
| 2 | N4 + M23 | 9 | 9 | 792 |
| 3-b | N10（7 条）+ N8（5 条） | 12 | 9 | — |
| 3-c | 硬预算 + M3 | 5 | 5 | 809 |
| 3-d | Agent Profile 客户端接线 + 配置活性守卫 | 5 | 5 | 814 |
| 4 | N7 | 18（10 条红灯用例 + 8 条防误拦护栏） | 10 | 832 |
| 4 | tools / 前缀确定性护栏 | 3 | 0（护栏，见 §1） | 835 |

**有 7 件事需要你拍板**，其中第 1 件比较要紧（§6.1）：默认配置下，任务模式和联网模式发给模型的请求里
**没有当前时间、情绪、检索到的记忆和知识**。这是读代码时发现、已实测坐实的既有缺陷，按红线本阶段没有修。

---

## 1. 证据的来源与局限（请先读）

1. **第 1–3 项的红灯只有条数，没有保留逐字输出。** 这几项是先写测试、跑出红灯、再改生产代码的，红灯
   当时确实出现过，条数记在工作记录里（上表）；但逐字的失败输出没有留存到本文。第 4 项（N7）的逐字
   红灯摘要在 §2.5。
2. **确定性护栏不是红灯用例。** tools 声明排序、请求前缀字节本来就是确定的，所以这 3 条测试在修复前后
   都通过。为了证明它们能发现问题，我在进程内打了三种临时补丁（不改任何文件），三种都被检出，见 §2.4。
3. **快路径差分核对的粒度是「Stage A + B + C 合起来」。** 比较的是已提交的 HEAD（三个阶段之前）与当前
   工作区；Stage B 与 Stage C 的改动都在未暂存的工作区里，git 无法把两者分开。
4. **服务端行为没有验证。** 外联 0 次，所以「这些字节发给 DeepSeek 之后前缀缓存是否命中」没有测。
   §2.4 验证的是客户端发出的字节。
5. **一次工具链拦截**，见 §9 第 2 条；没有绕过。

---

## 2. 逐项

### 2.1 第 1 项 · H7：死配置清理与 `AGENT_*` 接线

**移除的 8 个字段**（`config.py`，环境变量清单 `tests/conftest.py::CONFIG_ENV_NAMES` 68 → 60）：

| 环境变量 | 字段 | 移除理由 |
|---|---|---|
| `KNOWLEDGE_RERANK` | `knowledge_rerank` | 无任何代码读取；精排器在生产中从未被构造 |
| `RERANK_LOW_CONFIDENCE_THRESHOLD` | `rerank_low_confidence_threshold` | 同上 |
| `ENABLE_HYBRID_RERANK` | `enable_hybrid_rerank` | 无任何代码读取；混合召回另有活的开关 `KNOWLEDGE_HYBRID` |
| `ENABLE_STATIC_PREFIX_CACHE` | `enable_static_prefix_cache` | 无任何代码读取；前缀冻结由 `PROMPT_PREFIX_FREEZE` 控制 |
| `DEEPSEEK_THINKING` | `deepseek_thinking` | 无任何代码读取；思考模式由三个 Profile 的 `*_THINKING` 控制 |
| `CHAT_MODEL_REASONING_EFFORT` | `chat_reasoning_effort` | 见下方偏差 2 |
| `AGENT_PLAN_REASONING_EFFORT` | `agent_plan_reasoning_effort` | 见下方偏差 2 |
| `AGENT_SUMMARY_REASONING_EFFORT` | `agent_summary_reasoning_effort` | 见下方偏差 2 |

**保留并接线的 6 个字段**：

| 环境变量 | 字段 | 接线后的消费方 |
|---|---|---|
| `AGENT_MODEL` | `agent_model` | `core/application/facade.py:93` → 任务路径专用客户端 |
| `AGENT_THINKING` | `agent_thinking` | `core/application/facade.py:89` |
| `AGENT_REASONING_EFFORT` | `agent_reasoning_effort` | `core/application/facade.py:98` |
| `AGENT_MAX_STEPS` | `agent_max_steps` | `ui/app.py:364` → `facade.py` → `engine.py:124` |
| `AGENT_MAX_TIMEOUT_SECONDS` | `agent_max_timeout_seconds` | `ui/app.py:365` → `engine.py:126` |
| `AGENT_MAX_TOTAL_TOKENS` | `agent_max_total_tokens` | `ui/app.py:366` → `engine.py:127` |

**两处与任务原文不一致，需要你确认：**

- **偏差 1：`ENABLE_HYDE_REQUERY` 没有删。** 任务原文把它列进了清理清单，但它是活的：
  `ui/app.py:296` 读取后传给 `Agent(hyde_requery=…)`，在 `core/agent.py:453` 决定是否走 HyDE 分支；
  开工前文档 §2.1 也把它列为活开关。删掉它等于删掉 HyDE 的闸门，踩「不改 HyDE 逻辑」的红线，所以保留。
- **偏差 2：三个分步 / 聊天 effort 配置删了。** 任务原文是「保留并接线……及必要的分步 / 聊天 effort 配置」，
  我判断它们不是必要的：客户端只有实例级的 `reasoning_effort`；聊天 Profile 的思考是关闭的，effort 没有
  意义；引擎只有一条模型请求路径，没有独立的「规划 / 总结」请求可以挂这两个值。如果你想保留，
  恢复需要约 9 行（`config.py` 三个字段与读取、清单三个名字）。

**守卫：**

- `tests/test_config.py::test_retired_settings_fields_stay_removed`（8 条）：8 个退役字段不得回到 `Settings`。
- `tests/test_config_liveness.py`（2 条）：用 AST 扫 `core/`、`ui/`、`main.py`，`Settings` 的每个字段都必须有
  属性读取或 `getattr(obj, "字段名", …)` 读取。以后再有人加「读进来但没人用」的配置，这条会红。
- 既有的 `tests/test_env_isolation.py::test_conftest_env_list_covers_every_variable_config_reads` 不用改：
  它拿 `config.py` 的读取项与清单做集合相等比较，清单已同步，断言通过。

**文档同步：**

- `.env.example`：删 `DEEPSEEK_THINKING` 段；新增预算三项及说明（它们自本阶段起才真正生效）。
- `README.md`：§14 删 `DEEPSEEK_THINKING=off`；§16.0 的「精排」「混合召回 RRF」两行由「已实现，默认关」
  改为「代码在库，未接线（开关从未生效，2026-12-12 移除）」。README 其余未动。
- **没有改的**：`docs/` 下还有 11 份设计 / 交接文档仍把这些名字当现行配置写，其中回滚说明
  「把 `DEEPSEEK_THINKING` 设为 `default`」已经失效。改写它们不在本阶段任务范围内，记为 N21（§7）。

---

### 2.2 第 2 项 · N4 + M23：`chat()` 可观测、错误分支统一脱敏

改动都在 `core/llm_client.py`：

| 位置 | 旧 | 新 |
|---|---|---|
| `chat()`（`:312`） | 自己拼请求、自己 `requests.post`；不记 metrics、不记 span；失败把整个响应对象拼进异常文本 | 走 `_post_chat`（与 `chat_with_tools` 同一条请求层）；包 `llm_span("chat")`；记 usage 与 metrics |
| `_redact()`（`:175`） | 无 | 统一的密钥替换：`text.replace(secret, "***")`，密钥为空时原样返回 |
| `_stream_once` 非 200（`:291`） | `resp.text[:500]`，截断但不脱敏 | 先脱敏、再截断 500 字符 |
| `_post_chat` 非 200（`:534`） | 先截断再脱敏：截断处可能留下半截密钥 | 先脱敏、再截断 500 字符 |
| `_post_chat` 200 错误体（`:559`） | `str(obj["error"])[:300]`，只截断、不脱敏 | 先脱敏、再截断 300 字符 |
| `_extract_choice`（`:574`） | `str(obj)[:200]`，截断但不脱敏 | 先脱敏、再截断 200 字符；`message` 不是字典时同样报协议错误 |

`core/observability.py` 新增 `llm_span()`（`:110`），span 名 `invoke_llm`，只带输入长度与哈希，不带正文
（隐私口径与 `agent_span` 一致）。

**附带的行为变化**（都是让 `chat()` 向 `chat_with_tools` 看齐）：重试策略是旧的超集（网络 / 超时 / 429 / 5xx
退避重试 2 次，可被取消打断）；异常类型是 `LLMError`，它是 `RuntimeError` 的子类，调用方的 `except` 不用改。

**没做**：`stream_chat`（快路径）仍然不记 usage。要拿到流式的 usage 得在请求里加
`stream_options: {"include_usage": true}`，那会改变快路径的请求字节，与「快路径逐字不动」冲突。见 §7。

---

### 2.3 第 3 项 · 独立客户端、硬预算、M3、N8、N10

**任务路径专用客户端。** `core/application/facade.py:81` 新增 `build_task_llm(settings)`，按 Agent Profile
建客户端（`agent_model`、`agent_thinking`、`agent_reasoning_effort`）；`ui/app.py:361` 的组合根用它装配
任务栈，不再把聊天客户端拿去用。`settings` 是鸭子类型，application 层不依赖 `config` 模块。

**硬预算。** 三项预算改成**必填**，没有默认值：

- `build_runtime_stack(…, max_steps, max_timeout_s, max_total_tokens)`（`facade.py:48-50`）
- `AgentRuntime(…, max_steps, max_timeout_s, max_total_tokens)`（`engine.py:124-127`）
- 删除了 `MAX_STEPS = 5`。隐含默认值正是配置失效的成因，所以不留。

触顶只有**一个出口** `_trip_budget_fuse`（`engine.py:427`）：落一条 `budget_fuse` 步骤（状态 `blocked`），
`stop_reason` 写 `budget_steps` / `budget_tokens` / `budget_timeout`，步骤摘要里有触顶时的 token 数、耗时和
三项上限。此前 token / 超时只落一条摘要为 `tokens=N` 的步骤（看不出是超时），步数耗尽则一条步骤都不落。

| 预算 | 检查时机 | 终态 | `error` | `verification` |
|---|---|---|---|---|
| 步数 | 连续 `max_steps` 轮都在调工具 | `failed` | `budget_exceeded` | `blocked` |
| token | 每次模型请求之后，以及下一轮循环开头 | `abstained_budget_exceeded` | 「预算超限（tokens N，上限 M），已停止」 | `blocked` |
| 超时 | 每轮循环开头 | `abstained_budget_exceeded` | 「预算超限（耗时 X s，上限 Y s），已停止」 | `blocked` |

**N10。** `_finish`（`engine.py:457`）按状态补 `verification`：取消 → `cancelled`；模型请求出错 → `failed`；
熔断 / 能力阻断 / 预算触顶 → `blocked`。`completed` 不在这张表里，仍由 `verify()` 按证据账本判定。
`TaskRunner` 的 L1 门（`runner.py:92`）和单飞拒绝（`runner.py:96`）也补上了 `verification`。

**N8。** 引擎预检（`engine.py:197`）改用与 L1 门同一把尺子：`gate(TaskContract(…), build_registry(names))`，
显式能力名（`task.create`）和能力域名（`task_crud`）都能过。

**M3。** 重复的 `_count_tokens` 删掉一份，只剩 `engine.py:398`。`AgentRuntime.run` 的长度没动。

**测试构造点同步**：预算改成必填后，13 处测试里的 `AgentRuntime(...)` / `build_runtime_stack(...)` 都补了
显式预算。生产代码只有组合根一处调用，已接线。

---

### 2.4 第 4 项（上）· tools 声明与请求前缀的确定性

**结论：生产代码无需改动。** `ToolRegistry.schemas()` 本来就按工具名排序（`core/tools/registry.py`），
与注册顺序无关。

用 3 条测试把现状钉住：

| 测试 | 断言 |
|---|---|
| `tests/test_tools.py::test_registry_schema_order_is_independent_of_registration_order` | 4 种注册顺序导出的字节完全相同，且等于按名字排序 |
| `tests/test_tools.py::test_builtin_tools_declaration_bytes_are_identical_across_stacks` | 两次独立装配的栈，tools 声明是同一串字节；顺序固定为 `calculate, delete_task, get_time, manage_task` |
| `tests/test_prefix_freeze.py::test_static_prefix_is_the_same_bytes_across_alternating_chat_and_task` | 对话 → 任务 → 对话 → 任务四次请求：静态前缀是同一串字节；快路径的动态块只进本轮最后一条 user 消息；任务路径的 tools 声明每次是同一串字节并原样嵌在请求体里 |

最后一条走的是真实链路（`Agent.reply` → `stream_chat`；`begin_task` → `AgentRuntime.run` → `chat_with_tools`），
传输层用替身，请求体用 requests 自己的序列化得到，不手拼。

**变异检验**（证明护栏能发现问题；只在进程内打临时补丁，不改文件）：

| 变异 | 预期 | 结果 |
|---|---|---|
| `schemas()` 改成按注册顺序导出 | 两条注册表护栏都失败 | 检出：`导出顺序随注册顺序变了`；`['get_time', …] == ['calculate', …]` 不成立 |
| `assemble` 每次给 system 追加一个递增序号 | 交替请求护栏失败 | 检出：四次请求的静态前缀有 4 种（`len(heads) == 1` 不成立） |
| tools 声明每次导出都不同 | 交替请求护栏失败 | 检出：两次任务请求的 tools 字节有 2 种（`len(tools_bytes) == 1` 不成立） |

**三点需要知道的边界：**

- **对话与任务之间的前缀缓存命中不了，是固有的。** 只有任务路径声明 tools；快路径不声明。要共用前缀就得给
  快路径加上 tools，那会改变它的请求字节。两条路径只在 system 消息结束之前共用前缀。
- **静态前缀相同的前提是两个 Profile 的模型名相同。** 默认都是 `deepseek-flash`。如果 `AGENT_MODEL` 与
  `CHAT_MODEL` 设成不同的模型，请求体从 `model` 字段起就不同（不同模型的缓存本来也是分开的）。
- 开启技能会在排序后的列表中间插入 `load_skill`（`get_time` 与 `manage_task` 之间）。这是配置级的变化，
  不是每请求的变化。

---

### 2.5 第 4 项（下）· N7：计算器常量类型

**旧代码实测**（修复前，经执行器公开管线）：

| 表达式 | 旧结果 |
|---|---|
| `'a'*3`、`1j*3`、`None`、`...` | `execution_error`「结果不是实数」——已经求值之后才拒 |
| `"abc"+1` | `execution_error`「计算失败：TypeError」——同样先求值 |
| `True*3` / `False` | **被接受**，返回 `3` / `0` |
| `'a'*10**9`、`b'x'*10**9` | `execution_error`——先分配约 1 GB，再被拒 |

**红灯**（生产代码未动时，`-k "non_numeric_constants or string_repetition_bomb or numeric_literal_forms"`）：
`10 failed, 8 passed`。10 条失败的原因分布：7 条是 `execution_error` 而不是 `invalid_args`；2 条
（`True*3`、`False`）是被直接接受（`ok=True`，内容 `3` / `0`）；1 条字符串炸弹是求值之后才拒。
通过的 8 条是「数字字面量的各种写法不许被误拦」的护栏，修复前后都应通过。

**修复**（`core/tools/builtin/calculator_tool.py:132`）：节点白名单循环里新增一个分支，`ast.Constant` 的值
不是 `int` / `float`、或者是 `bool`，就在求值**之前**以 `invalid_args` 拒绝。bool 是 int 的子类，所以单独排除。

**转绿**：该文件 `89 passed`（原 71 + 新增 18）。拦截耗时（计时只包住工具调用，不含解释器启动）：

| 表达式 | 结果 | 耗时 |
|---|---|---|
| `'a'*10**9` | `invalid_args`「不允许的常量：'a'（只支持数字）」 | 0.099 ms |
| `b'x'*10**9` | `invalid_args` | 0.049 ms |

**同族的另一个口子没有修**（不在 N7 字面范围内，见 §7 的 N16）：元组重复 `(1,2)*(10**7)` 实测同样是
先求值再拒；换成 `10**8` 就是约 1.6 GB。

---

## 3. 范围核对

| 红线 | 结果 |
|---|---|
| 不改检索算法（BM25 / Reranker / CRAG / HyDE） | `core/knowledge`、`core/hybrid.py`、`core/hyde.py`、`core/crag.py` 相对 HEAD 零改动 |
| 不改提示词内容 | `core/prompt_builder.py`、`core/context.py`、`core/agent.py`、`config/persona/`、`knowledge/`、`core/memory/` 相对 HEAD 零改动；快路径请求体与 HEAD 逐字节相同（§4.3） |
| 不改 TTS | `core/tts/` 零改动 |
| 不改 `router.py:75` | `core/application/router.py` 零改动 |
| 不编造方法名躲扫描 | 没有做 |
| 不 commit、不 push | 没有做；暂存区仍是 Stage A 的 11 个文件（1088 / 45） |

任务清单之外，我**没有**顺手修的东西：N9、N11、N12、N13（按分流留待后续阶段），以及本阶段新发现的
N15–N21（§7）。

---

## 4. 验收证据

### 4.1 全量测试（验收命令原样）

```
> .venv\Scripts\python.exe -m pytest -q
........................................................................ [  8%]
...............................................................ssss..... [ 17%]
........................................................................ [ 25%]
........................................................................ [ 34%]
........................................................................ [ 42%]
........................................................................ [ 51%]
........................................................................ [ 59%]
........................................................................ [ 68%]
........................................................................ [ 76%]
........................................................................ [ 85%]
...............................................................ssss.s... [ 93%]
....................................................                     [100%]
835 passed, 9 skipped in 40.91s
```

退出码 0；skipped 仍是 9（4 条付费用例需 opt-in + 5 条 TTS），与 Stage A / B 相同。
这是文档全部改完之后、在最终状态上跑的结果；此前一次同命令的运行是 `39.81s`，条数相同。

### 4.2 外联

socket 层拦截下跑全量：连接尝试 **0 次**（含回环），非回环 **0 次**。只收集不执行：收集 844 条，
连接尝试 0 次。

### 4.3 快路径字节未被破坏

- 既有守护全过：`tests/test_prefix_freeze.py`（原 3 条 + 新增 1 条）、`tests/test_context_assembler.py` 等。
- **差分核对**：`git archive HEAD` 把已提交的树导出到仓库外，与当前工作区用同一份输入各跑两遍
  （冻结时钟、固定记忆与两轮提问，经真实的 `Agent.reply` → `stream_chat`，传输层替身）。请求体的
  SHA-256 **全部相同**：

  | 布局 | 轮次 | 字节数 | SHA-256 |
  |---|---|---|---|
  | 前缀冻结（默认） | 1 | 13423 | `65b62de1994d4cbafeac9b0f8bb31db8d14692929d78e50298613b57f62f4630` |
  | 前缀冻结（默认） | 2 | 13554 | `ef204a2a3c944560be538a1d84a628644635d8794139be37284acf149cb82553` |
  | 未冻结 | 1 | 13373 | `bb7b8a2db983432865a73a1453ff2e2460dd79712cece1dd9e4323c572995909` |
  | 未冻结 | 2 | 13504 | `f6a04542895698bc92874e2236c421f3e091136339f100df5a038df0532896f0` |

  对照：两棵树里 `core/llm_client.py`、`core/runtime/engine.py`、`calculator_tool.py` 的哈希不同
  （证明比的确实是两棵不同的树）；快路径经过的 `agent.py`、`context.py`、`prompt_builder.py` 哈希相同。
  `persona.py`、`persona_manager.py` 在两棵树里哈希不同，**差异只在换行符**（导出树 CRLF、工作区 LF，
  去掉回车后哈希相同，git 眼中无改动）。核对期间仓库的 `logs/` 没有被写入。

### 4.4 死配置核查

AST 扫描 `core/`、`ui/`、`main.py`：`Settings` 60 个字段、60 个环境变量读取项，**无消费方的字段 0 个**。
逐项见附 A。同一结论由 `tests/test_config_liveness.py` 在每次全量里守着。

---

## 5. 改动清单

分类依据是我的工作记录——git 无法区分 Stage B 与 Stage C（都在未暂存的工作区里）。

**Stage C 独有的生产代码**

| 文件 | 改了什么 |
|---|---|
| `config.py`（A∩C） | 删 8 个字段；保留字段未动 |
| `.env.example` | 见 §2.1 |
| `README.md` | 见 §2.1 |
| `core/llm_client.py` | `chat()` 重写、`_redact`、`_extract_choice` |
| `core/observability.py` | `llm_span` |
| `core/application/facade.py` | `build_task_llm`；`build_runtime_stack` 预算必填 |
| `core/application/__init__.py` | 导出 `build_task_llm` |
| `core/application/runner.py` | 两处补 `verification` |

**Stage B 与 Stage C 都改过的生产代码**

| 文件 | Stage C 改了什么 |
|---|---|
| `core/runtime/engine.py` | 预算必填、`_trip_budget_fuse`、`_DEFAULT_VERIFICATION`、N8 预检、删重复 `_count_tokens` |
| `ui/app.py` | 组合根用 `build_task_llm` 并传三项预算 |
| `core/tools/builtin/calculator_tool.py` | N7 常量分支 |

**Stage C 独有的测试**：`tests/test_config.py`、`tests/test_llm_tools.py`、`tests/test_audit_fixes.py`、
`tests/test_task_runner.py`、`tests/test_hybrid_router.py`、`tests/test_truthfulness_baseline.py`、
`tests/test_wiring_stage34.py`、`tests/test_skills.py`、`tests/test_prefix_freeze.py`、
`tests/test_config_liveness.py`（新文件）。

**Stage B 与 Stage C 都改过的测试**：`tests/test_capabilities_verification.py`、`tests/test_runtime.py`、
`tests/test_runtime_truthfulness.py`、`tests/test_tools.py`、`tests/test_tools_builtin.py`。

**与 Stage A 的暂存快照重叠（A∩C）**：`config.py`、`tests/conftest.py`（清单 68 → 60）、
`tests/test_cache_and_mode_routing.py`、`tests/test_profiles.py`。

**文档**：本报告（新文件）；`docs/2x/PLAN_PROGRESS.md`、`docs/2x/PREWORK_AUDIT_2026-12-11.md`（状态同步）。

工作区相对暂存区合计：36 个文件，+2094 / −247（含 Stage B；文档改完后测得）；未跟踪 3 个文件
（Stage B 报告、本报告、`tests/test_config_liveness.py`）。

---

## 6. 需要你拍板

### 6.1 N15：任务模式与联网模式的请求里没有动态上下文（建议优先处理）

**现象**（实测，探针在仓库外）：默认配置（`PROMPT_PREFIX_FREEZE=1`）下，同一条记忆、同一个问题——

| 前缀冻结 | 路径 | 检索命中 | 模型看得到记忆 |
|---|---|---|---|
| 关 | 对话（`reply`） | 1 | 是 |
| 关 | 任务（`begin_task`） | 1 | 是 |
| **开（默认）** | 对话（`reply`） | 1 | 是 |
| **开（默认）** | 任务（`begin_task`） | 1 | **否** |

**原因**：前缀冻结把时间 / 情绪 / 记忆 / 知识挪进了 `ctx.user_prefix`。对话路径 `Agent.reply`
（`core/agent.py:320-325`）会把它拼到最后一条 user 消息前；任务与联网共用的 `Agent.begin_task`
（`core/agent.py:428-480`）从来不拼。检索照常执行，结果却没有送到模型面前。

**影响范围**：`core/application/runner.py:108`（任务）与 `core/application/research.py:212`（联网）。
丢掉的内容：当前时间、当前情绪、检索到的用户记忆（这三项实测，探针打印出了被丢弃的整段原文）；
知识库有命中时还包括知识块（这一项是按 `build_dynamic_block` 的代码读出的，探针没有配知识库）。

**为什么本阶段没修**：修法会改变任务路径发给模型的提示内容，踩「不改提示词内容」的红线，并且会改变
Stage D 基线的行为。

**建议**：在 Stage D 跑基线**之前**修，否则基线量到的是一条缺了记忆和时间的任务路径。修法很小——
`begin_task` 返回前照 `reply` 的做法，把 `ctx.user_prefix` 拼到最后一条 user 消息前（我估计连测试
十几行以内，没有实际试过）。请你定：修，还是先记债。

### 6.2 `ENABLE_HYDE_REQUERY`：保留（偏差 1）

理由见 §2.1。如果你的本意确实是连 HyDE 的开关一起删，请明确授权我动 HyDE 闸门。

### 6.3 三个分步 / 聊天 effort 配置：已删（偏差 2）

理由见 §2.1。要恢复的话约 9 行。

### 6.4 步数耗尽的终态与另两项预算不一致

| 预算 | 终态 |
|---|---|
| 步数 | `failed` / `budget_exceeded`（沿用 `AGENT_RUNTIME.md` §3 的契约） |
| token、超时 | `abstained_budget_exceeded` |

三者都是预算触顶，`verification` 都是 `blocked`。我没有擅自改契约。要不要统一成 `abstained_budget_exceeded`？

### 6.5 N16：计算器的元组重复

`(1,2)*(10**8)` 与 N7 是同一类问题（非数值得以进入求值）。两种修法：

- **窄修**：把 `ast.Tuple` 移出白名单。元组在白名单函数里本来就没有合法用途。一行，`error_code` 从
  `execution_error` 变成 `invalid_args`。
- **宽修**：求值时检查每个操作数必须是实数。更稳健（以后新增语法也挡得住），但改动面大一些。

我倾向窄修。请定。

### 6.6 预算的三个默认值：8 步 / 120 秒 / 60000 token

这三个值以前不生效，现在生效了。实际含义是：任务模式的每次模型请求默认打开思考（Agent Profile），
预计比以前慢、也比以前贵（这是推断，没有实测）；一个任务超过 120 秒会被切断并明确告知。值是否合适，
建议 Stage D 用数据看。

### 6.7 提交

三个阶段的改动都还没有提交。暂存区是 Stage A 的快照，我没有动过。提交方式见 §8。

---

## 7. 没做的、做不了的、新发现的技术债

### 新发现（本阶段未修）

| # | 债 | 位置 | 说明 |
|---|---|---|---|
| N15 | 任务 / 联网路径丢失动态上下文（时间、情绪、记忆、知识） | `core/agent.py:428-480` ↔ `:320-325` | 见 §6.1。`begin_task` 加于 2026-11-23（`5a920cb`），`user_prefix` 加于 2026-11-30（`3e178b9`），此后默认配置下一直如此 |
| N16 | 计算器元组重复先求值再拒 | `calculator_tool.py` 白名单里的 `ast.Tuple` | 见 §6.5 |
| N17 | `tests/test_wiring_stage34.py` 有两个测试名各定义了两遍 | 第 78 / 134 行、第 111 / 167 行 | 两份逐字相同；靠前的一份永远不会执行。无害，但容易让人以为改了就生效 |
| N18 | `missing_domains` 在 N8 之后没有生产调用方 | `core/capabilities.py:87` | 只剩一条测试在调用 |
| N19 | `chat_with_tools`、`chat_with_server_tools` 里 `reasoning_effort` 的写入块各重复了一遍 | `core/llm_client.py:403, 406, 462, 465` | HEAD 里就有；幂等，无行为影响 |
| N20 | `stream_chat` 不记 usage，快路径在 metrics 里不可见 | `core/llm_client.py:256` | 要拿到 usage 需改请求字节，与快路径冻结冲突；需要你定是否接受 |
| N21 | 文档漂移：11 份文档仍把已移除的配置当现行配置写 | `docs/2x/TECH_STACK.md`（配置表）、`LLM_INTEGRATION.md`、`MIGRATION_PLAN_2.0.md`、`IMPL_01`、`IMPL_02`、`STAGE_3_RETRIEVAL_GROUNDING.md`、`RERANKER_AND_ABSTENTION.md`、`AUDIT_CC1A7AF_VS_LOCAL.md`、`docs/44`、`docs/46`、`docs/47` | 其中回滚说明 `DEEPSEEK_THINKING=default` 已失效；本阶段未改 |

### 顺带观察（不构成债，供参考）

- `DEEPSEEK_MODEL` 字段的直接读取点只有 `ui/app.py:413` 的一行状态输出；它的主要作用是三个 Profile
  未单独设置时的回落值（在 `load_settings` 内完成）。有消费方，不算死配置。
- `RunRepository.create_run` 与 `RunRecord` 的 `budget_steps` 默认值仍是 5（`store.py:29, 56`）。引擎现在总是
  显式传入，这个默认值从引擎路径已不可达，我没有动。
- README §14 仍写着 `MODEL=deepseek-chat`（开工前文档 §9 已登记的漂移），本阶段没有顺手改。
- 超时预算只在循环边界检查，在途的模型请求不会被中断；单次请求的上限由客户端的 `TIMEOUT`（默认 30 秒）约束。

### 仍然留给后续阶段的既有债

N9（Stage D 用数据裁决）、N11 / N12（Stage E）、N13（Stage D 基线之后）。

---

## 8. 提交状态

- **没有提交，没有 push，暂存区没有动。** `HEAD` 仍是 `428ab94`；暂存区仍是 Stage A 的 11 个文件
  （1088 / 45）；仓库没有配置远端。
- 本阶段进行中没有尝试 `git commit`。验收之后（2026-12-12），按你的指示提交 Stage A：执行前核对了
  `HEAD` 与暂存区未变，只提交暂存区、没有先 `git add`，结果被 Mimosa 的提交前扫描拦截——这是第四次，
  拦截信息与前三次相同（5 个既有 SSRF 项，位置见 Stage B 报告 §8）。没有重试、没有绕过；拦截后复核，
  `HEAD`、暂存区、工作区、未跟踪文件均与尝试之前一致，没有残留锁文件。只要这 5 个项还在，
  Agent 侧的每一次提交都会被同样拦下；提交需要你在本地终端执行，或者由你调整 Mimosa 配置。
- Stage B 与 Stage C 的改动混在同一个未暂存的工作区里，**没法再干净地分成两笔提交**（你选择「直接开始
  Stage C」时已经知道这一点）。可行的做法是合成一笔，或者由你在本地终端按文件挑选。

---

## 9. 本阶段我自己的失误

1. **红灯输出没有留档。** 第 1–3 项做完就接着做了下一项，逐字的失败输出没有存下来，报告里只能给条数。
2. **一次工具链拦截。** 我用 Bash heredoc 往仓库外写一个探针脚本，被 Mimosa 拦下，理由是源码要走
   Write / Edit 以便提交前扫描，并写明「请改用 Write 提交同一内容」。我没有改走内联脚本或别的办法绕开，
   按它指定的通道原样提交，通过了。如果那次也被拦，我会按「双错即停」停下来汇报。
3. **探针里按猜测写了取值方式。** `last_retrieval["memory"]` 我当成列表写了 `len()`，实际是计数。
   运行前对照源码发现并改正，没有造成错误结论。
4. **若干当场改正的小错**：`_finish` 里一度写出了一个无意义的判断（立刻替换成正确实现）；活性守卫的
   自检期望值写错（把对象名也算进去了）；一个测试漏了 `ToolCall` 的导入；`runner.py` 一处导入后没用上。

---

## 附 A：死配置清零核查表（60 项）

判定方式：AST 扫描 `core/`、`ui/`、`main.py`，找 `Settings` 字段的属性读取或 `getattr(obj, "字段名", …)`。
`config` 只在组合根 `ui/app.py` 被 import，所以绝大多数读取点都在那里。

| # | 环境变量 | 字段 | 真实消费方 |
|---|---|---|---|
| 1 | `DEEPSEEK_API_KEY` | `api_key` | `ui/app.py:238,247`；`facade.py:91` |
| 2 | `DEEPSEEK_BASE_URL` | `base_url` | `ui/app.py:239,248`；`facade.py:92` |
| 3 | `DEEPSEEK_MODEL` | `model` | `ui/app.py:413`；并作为三个 Profile 的回落值 |
| 4 | `TEMPERATURE` | `temperature` | `ui/app.py:241,250`；`facade.py:94` |
| 5 | `MAX_TOKENS` | `max_tokens` | `ui/app.py:242,251`；`facade.py:95` |
| 6 | `TIMEOUT` | `timeout` | `ui/app.py:243,252`；`facade.py:96` |
| 7 | `HISTORY_LIMIT` | `history_limit` | `ui/app.py:287` |
| 8 | `MEMORY_ENABLED` | `memory_enabled` | `ui/app.py:174` |
| 9 | `MEMORY_DB_PATH` | `memory_db_path` | `ui/app.py:176` |
| 10 | `EMBEDDING_BACKEND` | `embedding_backend` | `ui/app.py:178,213` |
| 11 | `EMBEDDING_MODEL` | `embedding_model` | `ui/app.py:179,214` |
| 12 | `EMBEDDING_DEVICE` | `embedding_device` | `ui/app.py:180,215` |
| 13 | `MEMORY_TOP_K` | `memory_top_k` | `ui/app.py:291` |
| 14 | `MEMORY_MIN_VECTOR` | `memory_min_vector` | `ui/app.py:184` |
| 15 | `MEMORY_MIN_KEYWORD` | `memory_min_keyword` | `ui/app.py:185` |
| 16 | `KNOWLEDGE_DIR` | `knowledge_dir` | `ui/app.py:212` |
| 17 | `KNOWLEDGE_TOP_K` | `knowledge_top_k` | `ui/app.py:216,293` |
| 18 | `KNOWLEDGE_EXTRA_DIRS` | `knowledge_extra_dirs` | `ui/app.py:217` |
| 19 | `KNOWLEDGE_HYBRID` | `knowledge_hybrid` | `ui/app.py:218` |
| 20 | `EXTRACT_AUTO` | `extract_auto` | `ui/app.py:300` |
| 21 | `DEFAULT_EXTRACT_WINDOW` | `default_extract_window` | `ui/app.py:301` |
| 22 | `MANUAL_EXTRACT_WINDOW` | `manual_extract_window` | `ui/app.py:302` |
| 23 | `EXTRACT_JSON_MODE` | `extract_json_mode` | `ui/app.py:261` |
| 24 | `TTS_VOICE` | `tts_voice` | `ui/app.py:431` |
| 25 | `TTS_TEXT_LANG` | `tts_text_lang` | `ui/app.py:432` |
| 26 | `TTS_ENABLED` | `tts_enabled` | `ui/app.py:427,428` |
| 27 | `UI_SKIN` | `ui_skin` | `ui/app.py:657,681`（`getattr`） |
| 28 | `UI_LEFT_WIDTH` | `ui_left_width` | `ui/app.py:439` |
| 29 | `UI_RIGHT_WIDTH` | `ui_right_width` | `ui/app.py:440` |
| 30 | `UI_LAYOUT` | `ui_layout` | `ui/app.py:446` |
| 31 | `RUNTIME_ENABLED` | `runtime_enabled` | `ui/app.py:351,386` |
| 32 | `ENABLE_OUTPUT_GUARD` | `enable_output_guard` | `ui/app.py:298` |
| 33 | `ENABLE_MONOTONIC_GUARD` | `enable_monotonic_guard` | `ui/app.py:354` |
| 34 | `ENABLE_EVOLUTION_PROPOSALS` | `enable_evolution_proposals` | `ui/app.py:262` |
| 35 | `AGENT_MAX_STEPS` | `agent_max_steps` | `ui/app.py:364` → `engine.py:124`（本阶段接线） |
| 36 | `AGENT_MAX_TIMEOUT_SECONDS` | `agent_max_timeout_seconds` | `ui/app.py:365` → `engine.py:126`（本阶段接线） |
| 37 | `AGENT_MAX_TOTAL_TOKENS` | `agent_max_total_tokens` | `ui/app.py:366` → `engine.py:127`（本阶段接线） |
| 38 | `ENABLE_HYDE_REQUERY` | `enable_hyde_requery` | `ui/app.py:296` → `core/agent.py:453` |
| 39 | `ENABLE_CRAG_REQUERY` | `enable_crag_requery` | `ui/app.py:295` |
| 40 | `ENABLE_STRICT_TRUTHFULNESS_GUARD` | `enable_strict_truthfulness_guard` | `ui/app.py:375` |
| 41 | `PROMPT_PREFIX_FREEZE` | `prompt_prefix_freeze` | `ui/app.py:294` |
| 42 | `CHAT_MODEL` | `chat_model` | `ui/app.py:240` |
| 43 | `CHAT_THINKING` | `chat_thinking` | `ui/app.py:236` |
| 44 | `AGENT_MODEL` | `agent_model` | `facade.py:93`（本阶段接线） |
| 45 | `AGENT_THINKING` | `agent_thinking` | `facade.py:89`（本阶段接线） |
| 46 | `AGENT_REASONING_EFFORT` | `agent_reasoning_effort` | `facade.py:98`（本阶段接线） |
| 47 | `RESEARCH_MODEL` | `research_model` | `ui/app.py:249` |
| 48 | `RESEARCH_THINKING` | `research_thinking` | `ui/app.py:253` |
| 49 | `RESEARCH_SESSION_ENABLED` | `research_session_enabled` | `ui/app.py:318` |
| 50 | `RESEARCH_SESSION_TTL_HOURS` | `research_session_ttl_hours` | `ui/app.py:323` |
| 51 | `RESEARCH_SESSION_MAX_CHARS` | `research_session_max_chars` | `ui/app.py:324` |
| 52 | `RESEARCH_SESSION_AUTO_RESTART` | `research_session_auto_restart` | `ui/app.py:334` |
| 53 | `WEB_TOOLS_ENABLED` | `web_tools_enabled` | `ui/app.py:310` |
| 54 | `WEB_SEARCH_ENABLED` | `web_search_enabled` | `ui/app.py:313` |
| 55 | `URL_READING_ENABLED` | `url_reading_enabled` | `ui/app.py:314` |
| 56 | `SCHEDULER_ENABLED` | `scheduler_enabled` | `ui/app.py:392` |
| 57 | `SCHEDULER_INTERVAL_S` | `scheduler_interval_s` | `ui/app.py:398,401` |
| 58 | `SCHEDULER_AUTORUN` | `scheduler_autorun` | `ui/app.py:401` |
| 59 | `SKILLS_ENABLED` | `skills_enabled` | `ui/app.py:271` |
| 60 | `SKILLS_DIR` | `skills_dir` | `ui/app.py:273,279` |

无消费方的字段：**0**。

## 附 B：复现

```bat
.venv\Scripts\python.exe -m pytest -q
.venv\Scripts\python.exe -m pytest -q tests/test_tools_builtin.py -k "non_numeric_constants or string_repetition_bomb or numeric_literal_forms"
.venv\Scripts\python.exe -m pytest -q tests/test_prefix_freeze.py tests/test_tools.py
```

N15 的探针与快路径差分的探针都是仓库外的一次性脚本，没有入库；需要的话我可以把它们整理进 `docs/2x/lab/`。
