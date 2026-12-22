# 开工前文档：项目现状与技术债（2026-12-11）

> 基线：`master` @ `428ab94`，154 次提交（2026-08-05 → 2026-12-08），工作区干净。
> 方法：只读。通读提交史、根文档与 `docs/2x` 阶段文档，逐文件读 `core/`、`ui/`、`tests/`、`tools/`。
> 未改动任何源码；本文档是唯一新增文件，未提交。
>
> **可信度标注**：`[实测]` = 本次在本机运行得到；`[读码]` = 从代码读出、未运行验证；
> `[文档]` = 仅见于项目文档、未对照代码。标 `[读码]` 的缺陷在动手修之前应先写一个失败测试复现。
>
> **2026-12-12 更正与状态更新**：H6、H10 已由 Stage A 处理，测试基线为 `707 passed / 9 skipped`。
> 本文有一处事实错误和若干遗漏，见文末「更正与状态更新」。Stage B、Stage C、Stage C.5 的更正与状态见文末对应小节；
> Stage C 之后测试基线为 `835 passed / 9 skipped`，Stage C.5 之后为 `851 passed / 9 skipped`。

---

## 0. 一页结论

**这个项目是什么。** 本地桌面陪伴智能体：Flet 桌面界面 + DeepSeek API + SQLite 长期记忆 + Markdown 知识库 RAG + GPT-SoVITS 语音。
人格 / 知识 / 记忆三柱分离；行动（任务、联网、提醒、技能）走独立于聊天的任务路径，带权限与审批。

**现状一句话。** 后端骨架完整、测试量大（706 通过）、设计纪律强（默认关闭、可回滚、用数据裁决）。
但 11 月下旬到 12 月的大量工作停在「模块 + 开关 + 单测」这一层：**开关默认关，关着的时候有两处逻辑是错的，开了会出问题**；
界面层从 9 月起只增不改，`ui/app.py` 已经是 1700 行的组合根；文档口径四处漂移。

**开工前必须知道的 10 件事**

| # | 事实 | 证据 |
|---|---|---|
| 1 | 测试基线是 **706 passed / 5 skipped**，不是 README 写的 629 | `[实测]` 46.7s，Python 3.13.14 |
| 2 | 严格真实性护栏**打开就会误拦合法任务**：能力表登记的工具名与实际注册的对不上 | `[读码]` `core/capabilities.py:13` vs `core/application/facade.py:57` |
| 3 | 任务路径**实际用的是聊天客户端**（思考关闭）；`AGENT_*`、预算上限等 **9 个配置项读进来了但没人用**〔2026-12-12 更正：实为 14 个字段；这两点均已由 Stage C 处理〕 | `[实测]` grep 仅命中 `config.py` |
| 4 | 左侧角色面板显示的信赖度 70 和三条「最近记忆」是**写死的假数据** | `[读码]` `ui/components/persona_status.py:47-53` |
| 5 | 聊天 worker 的 `finally` 里界面调用排在「解除忙碌」之前，**抛错会让应用永久卡在生成中** | `[读码]` `ui/app.py:1373-1378` |
| 6 | 任务的到期时间**不校验**：非法值 `False` 会直接存进 `due_at` | `[读码]` `core/tools/builtin/task_tool.py:58-60, 106-113` |
| 7 | 配对评测器的 accuracy（1.0 / 0.933）是**虚高值**，可行任务被拒答也算对 | `[文档]` `STAGE_REPORT §2.1`、`EVAL_HOLD_OUT_BASELINE §3` |
| 8 | 本机 `.env` 里 `RUNTIME_ENABLED=1`、`WEB_TOOLS_ENABLED=1`，**与代码默认值相反**，且测试会读这个文件 | `[实测]` |
| 9 | 本仓库**没有 remote、没有 CI 配置**；README 提到的 GitHub Actions 和脱敏脚本只存在于公开仓库 | `[实测]` |
| 10 | `pip check` 有 5 条依赖冲突，其中 antlr 冲突会让裸 `pytest` 启动崩溃 | `[实测]` |

---

## 1. 项目结构与规模

### 1.1 目录

```
amiya-agent/
├── main.py, ui/app.py        入口 + 组合根（Composition Root）
├── ui/            6.6k 行    表现层：app.py 1700 行 + components/ 19 个模块 + theme / layout_metrics / design
├── core/         10.2k 行    后端全部
│   ├── agent.py     508      认知层编排：reply / begin_task / finish_task / extract_now
│   ├── context.py   255      ContextAssembler（三种提示词布局）
│   ├── application/ 765      facade / router / runner / research / approval
│   ├── runtime/     771      engine / state / events / store（Run 仓储）
│   ├── tools/       777      registry / schema / validator / permissions / executor / builtin
│   ├── memory/     2563      store 1067 + manager 446 + retrieval 325 + embedder 322 + extraction 263 + extractor 88
│   ├── knowledge/    656     loader / retriever / bm25 / rerank / manager
│   ├── persona/      288     loader / persona / behavior_rules / relationship / persona_manager
│   ├── tasks/ skills/         任务仓储、SKILL.md 三级加载
│   ├── tts/         981      service / audio_utils / player / models
│   └── 其余单文件            llm_client 571、research_session、governance、crag、hyde、evidence、grounding、
│                              verification、capabilities、observability、scheduler、protocol_guard、emotion、proactive
├── config.py  267            Settings（约 70 个环境变量）+ 两个 persist_ui_* 写回 .env
├── config/persona/*.yaml     运行时人格（identity / behavior / relationship / speech）
├── knowledge/*.md   5 文件   角色知识语料（96 行）
├── skills/                   1 个示例技能 weekly-review
├── tests/        11.4k 行    69 个测试文件，697 个测试函数
├── docs/                   47 份编号文档（缺 35）
├── docs/2x/                63 项：设计稿、IMPL_01–24、阶段报告、lab/（17 个脚本）、eval/（评测集）
├── tools/                   8 个脚本，只有 tts_health.py 在用
├── tts_web/                 TTS 诊断台（已与产品链路脱节）
├── resources/skins/         6 套皮肤（角色图片，约 5.8MB）
└── 根目录                   README、ROADMAP、UI_DESIGN、BAT_DEBUG_REPORT、6 份 UI 重构计划
```

### 1.2 三条主路径与装配位置

组合根是 **`ui/app.py::AmiyaApp.run()`**（155–476 行，322 行同步执行），`core/application/facade.py` 只装配 Runtime 内层。

| 路径 | 入口 | 链路 | 状态 |
|---|---|---|---|
| 聊天快路径 | `_on_send` → `_worker` | `Agent.reply` → `ContextAssembler.assemble` → `stream_chat` → 落库 → 抽取钩子 | 主链路 |
| 任务路径 | ⚡ 开关 → `_task_worker` | `TaskRunner.run` →（可选能力门控）→ `Agent.begin_task` → `AgentRuntime.run` 循环调工具 → `verify` | 开关关（本机已开） |
| 联网路径 | 🌐 开关 → `_research_worker` | `ResearchRunner.run` → `begin_task` → `chat_with_server_tools` → 解析来源 | 开关关（本机已开） |

**README 说有 Router，实际路由是界面上的两个布尔开关**（`_use_web_path` / `_use_task_path`，`app.py:1297-1317`）。
`RequestRouter.decide` 在产品里只有一个调用方（调度器自动执行），且传入固定来源；设计中的「快路径 → Runtime 交接」从未实现 `[读码]`。

### 1.3 依赖方向

`ui → application → agent / runtime → tools → storage`，**没有发现 `core` 反向 import `ui` 或 `flet`** `[读码]`。
但有三种「绕过封装」的访问：
- `core/governance.py`、`core/research_session.py` 是顶层模块，直接用 `store._conn` / `store._lock` 写裸 SQL；
- `runtime/store.py`、`tasks/repository.py` 也读 store 的私有属性；
- 组合根直接改私有字段：`extractor._proposal_gate = EvolutionProposalGate(memory._store, memory)`（`app.py:259-262`）。

---

## 2. 开关清单（哪些是活的、哪些是死的）

默认值在 `config.py:105-187`。「本机」列是 `.env` 实际值 `[实测]`。

### 2.1 活的开关

| 开关 | 代码默认 | 本机 | 说明 |
|---|---|---|---|
| `PROMPT_PREFIX_FREEZE` | 开 | — | 开启后 system 只含身份/价值观/关系/行为/技能/风格；时间、情绪、记忆、知识移入 user 前缀 |
| `RUNTIME_ENABLED` | 关 | **开** | 任务模式 |
| `WEB_TOOLS_ENABLED` | 关 | **开** | 联网；其下 `WEB_SEARCH_ENABLED` / `URL_READING_ENABLED` 默认开 |
| `SCHEDULER_ENABLED` | 关 | — | 到期提醒；`SCHEDULER_AUTORUN` 默认关 |
| `SKILLS_ENABLED` | 关 | — | 技能目录；唯一的技能 weekly-review 无真实使用者 |
| `RESEARCH_SESSION_ENABLED` | 开 | — | 研究会话 |
| `OTEL_ENABLED` | 开 | — | 只写 JSONL，没有 exporter |
| `EXTRACT_AUTO` / `EXTRACT_JSON_MODE` | 关 / 关 | — | 自动抽取 |
| `KNOWLEDGE_HYBRID` | 关 | — | BM25+RRF；评测无净收益 |
| `ENABLE_OUTPUT_GUARD` | 关 | — | Tier0 输出护栏 |
| `ENABLE_MONOTONIC_GUARD` | 关 | — | Tier1；已装配但**空转**：没有任何代码调用 `add_constraint` / `escalate_tool` |
| `ENABLE_EVOLUTION_PROPOSALS` | 关 | — | Tier2；只攒候选，`approve_proposal` 无调用方，没有审批界面 |
| `ENABLE_CRAG_REQUERY` | 关 | — | 任务路径单次重查；仅 CRAG 开时 HyDE 才可达 |
| `ENABLE_HYDE_REQUERY` | 关 | — | 负结果 |
| `ENABLE_STRICT_TRUTHFULNESS_GUARD` | 关 | — | **一开就误拦，见 §3.1** |
| `evidence_cards`（构造参数） | 关 | — | 组合根从不传 |

### 2.2 死配置（读进 `Settings`，无任何使用方）`[实测]`

`KNOWLEDGE_RERANK`、`RERANK_LOW_CONFIDENCE_THRESHOLD`、`ENABLE_HYBRID_RERANK`、`ENABLE_STATIC_PREFIX_CACHE`、
`AGENT_MAX_STEPS`、`AGENT_MAX_TIMEOUT_SECONDS`、`AGENT_MAX_TOTAL_TOKENS`、`AGENT_MODEL`、`AGENT_THINKING`、
`AGENT_REASONING_EFFORT`、`CHAT_MODEL_REASONING_EFFORT`、`AGENT_PLAN_/SUMMARY_REASONING_EFFORT`、`DEEPSEEK_THINKING`。

**2026-12-12（Stage C）已处理。** 上面这份清单实为 **14 个字段**，不是 9 个：5 个开关与 3 个 effort 配置移除，
6 个 `AGENT_*` 接线，死配置归零（清单 68 → 60 个环境变量）。逐项核查表见 `STAGE_C_REPORT_2026-12-12.md` 附 A。

后果（以下为 12-11 的状态。前两条 Stage C 之后已不成立；第三条只处理了 README 与 `.env.example`，
`docs/` 下另有 11 份文档仍把这些名字当现行配置写，见文末 Stage C 小节的 N21）：
- 任务路径拿到的是聊天客户端（`app.py:358`），步数上限是 `engine.py:35` 硬编码的 5，token 预算 0（不限）。
- `CrossEncoderReranker`（`core/knowledge/rerank.py`）在生产中从未被构造。〔Stage C 后仍是如此：精排代码在库、未接线，开关已移除〕
- `.env.example` 和 README §16 的能力矩阵把这些当成可用能力来写。〔Stage C：README §16 的精排 / 混合召回两行已改为「未接线」，`.env.example` 已删 `DEEPSEEK_THINKING`〕

### 2.3 有代码无调用方的模块 `[读码]`

`proactive.py` 全部；`crag.decide / parse_declaration / GroundingDecision`；`grounding.verify_grounding / classify / citation_coverage`；
`evidence.EvidenceCard / build_cards`；`router.Handoff`；`runtime.state.RunStateMachine`；`persona_manager.values_block`；
`RelationshipManager.bump_companionship`；`thinking_indicator.py`；`tools/registry.get_capability_manifest`。

其中 `RunStateMachine` 的迁移表缺四个 `ABSTAINED*` 状态，与它「非法迁移抛错」的 docstring 矛盾——幸好没人用它。

---

## 3. 缺陷：开关一开就会出问题的

### 3.1 严格护栏误拦合法任务 `[读码]`

`capabilities.py:13-20` 的 `TOOL_CAPABILITY` 登记 `create_task / list_tasks / update_task / cancel_task`；
`facade.py:57-62` 实际注册的是 `get_time / calculate / manage_task / delete_task`。
结果所有 `task.*` 能力被判为不可用，推断出任务契约的请求在调用模型之前就返回 `ABSTAINED_UNSUPPORTED`。

### 3.2 `due_at` 不校验 `[读码]`

`_validate_due` 对非法值返回 `False`（`task_tool.py:106-113`），调用方判断的是 `is None`（`:58-60`、`:84-88`）。
报错分支不可达，`False` 被存为到期时间。另：`manage_task` 的 schema 声明了 `status`，更新时被忽略。

### 3.3 CRAG 触发过宽 `[读码]`

`should_requery` 在 `no_relevant_results` 时触发（`crag.py:55`），而这是日常闲聊的常态；任务路径会多做一轮检索。
HyDE 的融合只在已有知识命中时生效（`context.py:124`），与它「空/低置信才触发」的门控自相矛盾。

### 3.4 熔断跨 Run 泄漏、终态永远到不了 verified `[读码]`

- `_fail_streak` 按工具名累加、只在成功时清零（`engine.py:117, 299-304`）：两个 Run 各失败一次就触发「连续失败」。
- `verify(ledger=ledger)` 不传 `acceptance_met`（`engine.py:270`），上限是 `completed_unverified`。
- 幂等标记在校验和权限判定**之前**打（`executor.py:73-77`）：被拒的调用换个场景会被报成重复。

### 3.5 历史恢复不分会话 `[读码]`

`recent_messages` 没有会话过滤（`store.py:446-454`）。「新对话」后重启，上一个会话的尾巴会被恢复进空聊天；抽取用的 `messages_since` 同样跨会话。

### 3.6 计算器可被卡死 `[读码]`

幂指数上限只检查字面量（`calculator_tool.py:68`），`9**9**9` 会真算；工具超时只是放弃等待、不停线程；线程池只有 2 个 worker 且没有 shutdown（`executor.py:49`）。

---

## 4. 界面层技术债

### 4.1 `ui/app.py` 是 1700 行的上帝对象

一个 `AmiyaApp` 类，20 多项职责：配置读写、全部子系统的装配与降级策略、启动时删历史数据、健康探针、窗口与布局、
皮肤生命周期与整页重建、控件树构建（含壁纸栈）、三个 worker、审批弹窗、调度回调、TTS 管线、时间轴浏览、trace 渲染、诊断钩子。
**`AmiyaApp.run()` 和 `_build_ui` 没有任何测试**；其余界面测试直接调私有方法、往实例上塞 `_Fake*` 对象（14 个测试文件 import `ui.app`）。
这条债在 `docs/19`、`docs/23` 就登记过，当时 700–840 行，现在 1700 行。

### 4.2 线程纪律

| 问题 | 位置 | 严重度 |
|---|---|---|
| worker 的 `finally` 里 4 次界面调用在 `_generating = False` 之前，抛错则永久忙碌 | `app.py:1373-1378`（三个 worker 同构） | 高 |
| worker 线程直接 `control.update()` / `page.update()`，与代码自己的注释（`app.py:1199-1201`「主线程才能动控件」）矛盾 | `memory_panel.py:440-620`、`task_panel.py:236`、TTS 横幅 | 中 |
| 换肤重建 `page.clean()` 前不退订 `mute_state` / `tts_state`，每次换肤泄漏一批闭包 | `app.py:1155` | 中 |
| 换肤重建失败只记日志，可能留下空白页 | `app.py:1155-1167` | 中 |
| 审批弹窗追加到 `page.overlay` 后不移除，没有关闭处理；点掉弹窗可能让 worker 等满 120 秒 | `app.py:1578-1609` | 中 |
| 流式输出每个增量都 `update()` + 滚动，没有节流 | `chat_area.py:187-191` | 中 |
| `page.run_thread` 起的线程不存句柄，退出和重建时都不 join | 全局 | 中 |
| `_speak`、`_probe_retrieval` 作为线程目标没有顶层 try | `app.py:849, 1639` | 低 |
| `_tick_companionship` 永久循环 | `app.py:804-812` | 低 |

「忙碌标志可能卡死」正是计划一 §7.6 点名要修的，当时没做 `[文档]`。

### 4.3 Flet 0.86.5 耦合

- 没有用下划线私有 API；但版本钉死，代码里有 17 处注释绑定 0.86 的具体行为。
- 靠 workaround 绕过的崩溃：`TextButton.bgcolor` 导致白屏（`header.py:229-251`）、回调抛异常会带崩 Flutter 视图（所以 `_apply_layout` 整体包 `try`）、
  点击回调里同步 `page.clean()` 会杀会话、ListView 高度估算错误（所以用 `Column`，`chat_area.py:53-63`）。
- 弹窗机制来回换过（`7bc4fdd` → `fab1304`），现在 `show_dialog` 和 `overlay.append` 两套并存。
- `ui/` 约 100 处 `except Exception`，多数是静默 `pass`；「安全更新」辅助函数有 **8 份拷贝**。
- 两个入口：`ui/app.py:1700` 的 `ft.app(target=…)` 和 `main.py:12` 的 `ft.run(…)`；启动脚本走前者。

### 4.4 UI 重构计划的落实情况

| 计划 | 状态 |
|---|---|
| 计划一（布局外壳、生命周期） | 基本完成，新布局已是默认；§7.6 忙碌标志修复未做 |
| 计划二（视觉系统） | 部分完成；hover/pressed/focus token 定义了没用，正文字号仍是 14 而非 16 |
| 计划三（记忆管理） | 未开始；`memory_panel.py` 还是 8 月的设计，无待确认角标、编辑走弹窗、遗忘无二次确认 |
| 计划四（角色、语音、设置） | 基本未做；无设置页，「在线」是静态文字，假信赖度和假记忆仍在显示 |
| 计划五（流式节流、启动加载、换肤过渡） | 未开始 |

9 月 16 日之后 UI 的提交只是在既有外壳上挂 2.x 功能入口（联网、任务、调度、trace）。

### 4.5 后端已有、界面没有 `[文档]`

检索状态（界面只显示「参考 N 条」）、证据卡与 CRAG 触发标记、研究会话三态的「重新检索」按钮、任务历史、知识库管理、Tier2 审批入口。

---

## 5. 语音（TTS）

- 架构：`TTSService` POST 到本机 GPT-SoVITS `127.0.0.1:9880/tts`；`AudioPlayer` 用 `winsound` 同步播放，**仅 Windows**。
- **当前生效的**：客户端 `_split_balanced` 分块 → 服务端 `cut3` → 逐块合成 → FIFO 播放不拼接；语速超 5.5 字/秒换 seed 重试；空响应重试 5 次。
- **配置是死的**：`amiya.yaml:36-40` 写 `cut0` 且注释说 cut3 已放弃，代码硬编码发 `cut3`（`service.py:234`），YAML 这个键从不读取。
- **两个修复实际没生效**：括号旁白剥离、静音压缩对应的 import 在 `service.py:25-32` 引入后未使用，所以（…）里的旁白会被念出来。
- 每次合成都把 WAV 写进 `logs/tts_archive`（注释写「问题解决后移除」，仍开着）。
- 空响应重试最坏可占住全局朗读锁 5×120s+30s。
- `synthesize()` 兼容接口只返回第一段，长文本静默截断（`tools/diagnose_voice.py` 在用）。
- 主机与端口定义在 **5 个地方**；`reference.wav` 不入库且客户端不检查是否存在。
- 9 月有 24 个 TTS 提交、5 次 revert，best_of_n 和 ASR 选优代码已全部撤掉；遗留 464MB 的 `models/faster-whisper-small` 和产物存档。
- `tts_web` 诊断台用的是旧参考文本（`tts_web.py:74`）、cut0、流式拼接，与产品链路不一致，结果不具代表性。
- 启动脚本第 82-83 行声称 TTS 未就绪时进入「纯文本模式」，实际没有传任何参数给应用，该说法不成立。

---

## 6. 测试

**结构**
- 69 个文件、697 个测试函数、11.4k 行；`conftest.py` 只有 10 行（把 `ft.Control.update` 桩成空操作）。
- 没有共享替身：`FakeLLM` 至少有 6 个变体分散在各文件；`store` 夹具、`_FakeTTS` / `_FakePlayer` 各有多份。`docs/43` 记过一次因产品加接口导致替身集体欠账的事故。

**会让结果不可信的地方**

| 问题 | 位置 | 影响 |
|---|---|---|
| **整个套件读真实 `.env`** | `config.py:15` 导入即 `load_dotenv()` | 本机 `RUNTIME_ENABLED=1`、`WEB_TOOLS_ENABLED=1`，与代码默认相反；`load_settings()` 相关测试的结果取决于本机配置 |
| **有 key 时真调付费 API** | `tests/test_extraction_quality.py` | 本机有真实 Key，所以 4 个用例每次全量跑都**真调 DeepSeek 并通过**。〔2026-12-12 更正：原文写"就是那 4 个 skipped 的来源"，错了——旧基线的 5 个 skipped 全部来自 TTS 文件〕 |
| **另有 3 条测试隐式依赖真实 Key** | `test_cache_and_mode_routing.py:92`、`test_profiles.py:7,19` | 调 `load_settings()` 却不设 Key，能过只是因为 `.env` 提供了〔2026-12-12 补〕 |
| **测试写真实运行日志** | `core/llm_client.py:46`、`core/observability.py:56` | `metrics.jsonl` 261 条里 29 条 `model='m'`；`otel_genai.jsonl` 1257 条里 222 条 `model='fake'`，且无一带真实模型名〔2026-12-12 补〕 |
| 导入期探测本地 9880 端口 | `tests/test_tts_service.py` | 最多 1.5s，行为随环境变 |
| 伪等价测试 | `tests/test_context_assembler.py:67` | 对照实现是测试内重写的 `_legacy_assemble`，产品旧实现已删，实际是测试自己等于自己 |
| 源码文本守卫 | `test_extraction_engine.py:130`、`test_memory_gate.py:123` | 读 `.py` 文件查字符串；前者用相对路径，换 cwd 即失效 |
| 硬编码版本号 | `test_tools_builtin.py:16` `SCHEMA_VERSION == 8` | 公开仓库 CI 就是这条没同步才红的 |
| 数据形状锁 | `test_truthfulness_baseline.py:32-45` | 数据集必须恰好 12 对、4 类各 3 |

**回归堆 vs 行为规格**：`test_audit_fixes`、`test_tts_fixes`、`test_scroll_and_wallpaper_fix`、`test_p1_*` / `p2_*` / `p3_*`、`test_m4_launch`、`test_wiring_stage34` 是按「修复」和「阶段」命名的回归堆；
`test_skin_manager.py` 一个文件混了 7 个主题。

**没有覆盖的**：`AmiyaApp.run()`、`_build_ui`、`_on_send`、`main.py`；调度线程只有一条测试；`tools/` 下 8 个脚本有 7 个无测试；`docs/2x/lab` 无测试。

**运行方式**（没有 `pytest.ini` 固化，workaround 只存在于文档里）：

```bat
.venv\Scripts\python.exe -m pytest -q -p no:hydra_pytest -p no:cacheprovider --basetemp=<仓库外目录>
```

---

## 7. 环境与仓库卫生 `[实测]`

| 项 | 现状 |
|---|---|
| Python / venv | 3.13.14，`.venv` 1.6GB |
| `pip check` | 5 条冲突：`gdown` 缺 beautifulsoup4；`pooch` 缺 platformdirs；`hydra-core` / `omegaconf` 要 antlr 4.9.*，装的是 4.13.2；`hyperpyyaml` 要 ruamel.yaml <0.19，装的是 0.19.1 |
| 依赖声明 | `requirements.txt` 只有 7 个包，仅 `flet` 钉版本；`sentence-transformers`（默认后端要用）、`jieba`、`PyQt5`（两个工具脚本）都没列；`opentelemetry-sdk` 列了但只写 JSONL |
| 工程配置 | 无 `pyproject.toml` / `pytest.ini` / lint 配置；分层规则没有工具保障 |
| git | 无 remote；只有 `master`；一个停在 11-22（`2ef3912`）的 WorkBuddy worktree |
| CI | 本仓库无 `.github/`；README §12 描述的 CI 在公开仓库 `Amiya-Agent`，据文档当前是红的 |
| 公开仓库同步 | 手工挑文件；`TECHNICAL_REPORT.md` 提到的 `scripts/sanitize_public.py` 本地不存在；两边测试数 706 对 361 |
| 残留物 | 70+ 个 `.pytest_tmp_*`（约 166MB）、`.tmp/` 下的扫描报告、`models/` 464MB、`tts_web/outputs` 27MB |
| 密钥 | `.env` 和 `.env.bak.20261123` 都在仓库目录内（已忽略）；审计曾建议把 `.bak` 移出，未做 |
| 根目录杂项 | `BAT_DEBUG_REPORT.md` 被跟踪且结论与当前 bat 编码规则相反；6 份 UI 计划文档放在根目录（一份是 `.txt`，文件名含全角括号）；`.zcode/plans/*.md` 是已执行完的会话计划；`tools/_skin_mockups/` 3 张图被跟踪 |

**版权提示**：`knowledge/`、`resources/skins/`、`resources/avatar/` 是明日方舟角色素材和同人设定。代码标 MIT，素材标「版权归原作者」；推公开仓库前需单独确认。

---

## 8. 安全与隐私 `[读码]`

- **SQL**：全部参数化；动态部分只有代码内白名单的列名；LIKE 有转义。未发现注入路径。
- **代码执行**：`core` 里没有 `subprocess` / `os.system`。计算器的 `eval` 有 AST 白名单（缺陷见 §3.6）。
- **密钥回显**：`_post_chat` 会脱敏回显的 key（`llm_client.py:526`），但 `stream_chat` / `chat` 不会，且 `chat` 把整个响应对象写进异常文本（`:349`）。〔2026-12-12：Stage C 已处理，五个错误分支统一为「先脱敏、再截断」。另更正一处：`_post_chat` 原本是**先截断再脱敏**，200 错误体（`:551`）根本没有脱敏〕
- **提示词注入面**：知识块、记忆、技能 frontmatter 原样进 system prompt——任何放进 `skills/` 或 `knowledge/` 的文件都是系统级指令。联网正文在服务端处理，不进本地提示词（只保留来源元数据）。
- **默认语料包含仓库自己的 `README.md` / `ROADMAP.md`**（`core/knowledge/manager.py:29-31`，12-08 的「根文档入索引」改动）。
- **明文且永不清理的数据**：`agent_run_step` 存完整工具参数与结果、`agent_run.final_response` 存最终回答、`research_session.protocol_json` 存协议 blob 和用户问题。三个月滚动清理只覆盖 `conversation` 表。
- **路径依赖 CWD**：`knowledge_dir`、`skills_dir`、OTEL 日志路径相对于进程工作目录，`metrics.jsonl` 相对于项目根；换目录启动会把库和日志写到别处。

---

## 9. 文档口径漂移

| 位置 | 写的是 | 实际 |
|---|---|---|
| README 徽章、§12 | 629 passed / 55 文件 / 10.1k 行 | 706 / 69 / 11.4k |
| README §8、§17、§6.2 | schema v6 | v8 |
| README §14 | `MODEL=deepseek-chat` | `DEEPSEEK_MODEL=deepseek-flash` |
| README §14 | 「能力开关默认全关」 | 前缀冻结、研究会话、联网子开关、OTEL、TTS 默认开 |
| README §4.1 | 九段顺序「身份→关系→行为→情绪→记忆→知识→技能→时间→输出约束」，由字节测试锁死 | 默认模式下时间/情绪/记忆/知识在 user 前缀；system 实际顺序是身份→价值观→关系→行为→技能→语言风格→护盾→few-shot；`test_system_prompt_byte_equivalent` 是伪等价 |
| README §10.2 | 检索「四态」 | 枚举五态（多了 `LOW_CONFIDENCE`，仅 reranker 产出，而 reranker 未接线）+ 一个伪状态 `"skipped"` |
| README §5.2 | 建任务是 L2 需审批、删除是 L3 | `manage_task` 是 L1 自动执行；`delete_task` 是 L2 |
| README §12 | GitHub Actions CI | 本仓库没有 |
| README §8 | `scripts/sanitize_public.py` | 不存在 |
| README §16 | holdout R@5 0.615 | 12-08 根文档入索引后是 0.923（语料修复，不是算法变强） |
| ROADMAP.md | 尾部「最后更新 2026-08-12」、143 tests；§3 把 Emotion、Knowledge 提交列为待做；§4.3 说「schema v4 迁移」 | 均已落地或被占用；整份是 8 月视角 |
| PLAN_PROGRESS.md | 阶段表停在 11-30，Stage 3/4 标「推迟」 | 与 ROADMAP §2.5 的阶段编号是两套不同体系 |
| TECHNICAL_REPORT / TECH_AUDIT | 治理与证据卡「未接线」 | 12-01 至 12-08 已接线（默认关） |
| `.env.example` | 列了约 25 个开关 | 代码读约 70 个环境变量；`ENABLE_*` 全家、预算、三档 reasoning effort、`UI_*_WIDTH`、`HF_*` 都没列 |

**重复 / 被取代的文档**：`ARCHITECTURE_2` vs `2.0`、`DEVELOPMENT_ROADMAP_2` vs `MIGRATION_PLAN_2.0`、`00_TASK_BOOK` vs `docs/39`、
两轮 Phase 0 交接（`docs/39–43` 与 `docs/2x/P0_*`）、三份路线图、四份重叠的 backlog（`docs/19`、`docs/23`、README §16、`STAGE_REPORT §2`）。

**仍然值得读的**：`STAGE_REPORT_2026-12-08`（最新单一入口）、`EVAL_HOLD_OUT_BASELINE`、`TECHNICAL_REPORT`（ADR 与故障定位方法）、
`docs/38`（Flet 坑表、bat 编码）、`IMPL_01–24`（按需查）、`P0_MODULE_DISPOSITION`（处置表，行号已过期）。

---

## 10. 技术债总表

严重度：**高** = 会产生错误结果 / 错误结论 / 卡死；**中** = 影响可维护性或有条件触发；**低** = 卫生。

### 高

| # | 债 | 类型 | 位置 |
|---|---|---|---|
| H1 | 严格护栏工具名不匹配，开启即误拦 —— **Stage B 已处理（2026-12-12）**；实为三层问题，见文末更正 | 缺陷 | `capabilities.py:13` ↔ `facade.py:57` |
| H2 | 配对评测器判定错误，accuracy 虚高 | 评测 | `docs/2x/lab/eval_runner.py`；`STAGE_REPORT §2.1` |
| H3 | worker `finally` 顺序错误，可能永久忙碌 —— **Stage B 已处理（2026-12-12）**；残余窗口见文末 N12 | 缺陷 | `app.py:1373-1378, 1410-1415, 1455-1460` |
| H4 | 角色面板显示假信赖度与假记忆 | 缺陷 | `persona_status.py:47-53` |
| H5 | `due_at` 不校验 —— **Stage B 已处理（2026-12-12）** | 缺陷 | `task_tool.py:58-60, 106-113` |
| H6 | 测试读真实 `.env`；有 key 时真调 API —— **Stage A 已处理（2026-12-12）** | 测试 | `config.py:15`；`test_extraction_quality.py` |
| H7 | 9 个死配置被当作可用能力写进文档 —— **Stage C 已处理（2026-12-12）**：代码与 README / `.env.example` 已清；实为 14 个字段而非 9 个；其余文档的残留记为 N21 | 文档/代码 | `config.py` |
| H8 | `AmiyaApp.run()` 组合根零测试，`app.py` 1700 行 | 结构 | `ui/app.py` |
| H9 | 计算器幂运算可卡死工具线程池 —— **Stage B 已处理（2026-12-12）**；实际后果是整个进程冻住，见文末更正 | 缺陷 | `calculator_tool.py:68`；`executor.py:49` |
| H10 | antlr 等依赖冲突，pytest 启动崩溃的 workaround 没固化 —— **Stage A 已处理**（`pytest.ini` 禁用插件）；venv 清理待定 | 环境 | venv |

### 中

| # | 债 | 位置 |
|---|---|---|
| M1 | Tier1 空转、Tier2 只攒不审；`approve_proposal` 绕过候选队列直写记忆 | `governance.py:153-155` |
| M2 | 三个仓储直接用 `store._conn`；`store.py` 1067 行管七个领域 | `store.py`、`governance.py`、`research_session.py` |
| M3 | `AgentRuntime.run` 约 200 行管预算/循环/熔断/护栏/持久化；`_count_tokens` 定义两遍 —— 重复的 `_count_tokens` 已由 Stage C 删除（2026-12-12）；`run` 的长度未动 | `engine.py:134-339, 363, 379` |
| M4 | 三套引用校验器、三种 ID 方案；两套 RRF；两套 single-flight；两套 tokenizer | `evidence` / `grounding` / `crag`；`bm25` / `hyde` |
| M5 | 熔断跨 Run；终态到不了 verified；幂等标记过早 —— **Stage B 已处理（2026-12-12）**；验收接缝未接线，见文末 N13 | `engine.py`、`executor.py` |
| M6 | CRAG 触发过宽；HyDE 门控自相矛盾 | `crag.py:55`、`context.py:124` |
| M7 | 历史恢复不分会话 | `store.py:446` |
| M8 | 研究会话不跨重启（`_active_id` 在内存，启动时不查库）；联网不可取消 | `research.py:199, 288` |
| M9 | `agent_run*` / `research_session` 明文且不清理；备份不清理、连接未关闭 | `runtime/store.py:124-134`；`store.py:402` |
| M10 | worker 线程直接改控件，与自身约定矛盾 | `memory_panel.py`、`task_panel.py` |
| M11 | 换肤重建泄漏订阅者、失败留白页 | `app.py:1155-1167` |
| M12 | 审批弹窗不移除、无关闭处理 | `app.py:1578-1609` |
| M13 | 流式无节流；启动全程同步无加载界面 | `chat_area.py:187`；`app.py:155-476` |
| M14 | TTS 切分方式配置失效；旁白剥离与静音压缩未生效；每次合成落盘存档 | `service.py:25-32, 234` |
| M15 | `tts_web` 与产品链路脱节 | `tts_web/tts_web.py` |
| M16 | 启动脚本硬编码本机路径，声称的纯文本模式不存在 | `start_amiya.bat:20-23, 82-83` |
| M17 | `tools/memory_inspector.py` 带文档建议的参数会写真实库；`quality_probe.py` 调真实 API | `tools/` |
| M18 | 伪等价与源码文本测试；替身重复；回归堆按修复命名 | `tests/` |
| M19 | 后端有、界面无：检索状态、证据卡、任务历史、知识库管理、Tier2 审批 | — |
| M20 | UI 计划三、四、五未开始 | 根目录计划文档 |
| M21 | 8 份安全更新辅助函数；`ui/` 约 100 处宽捕获；`core/` 约 50 处 | 全局 |
| M22 | README / ROADMAP 口径漂移；无 remote、无 CI、公开仓库手工同步 | 文档 |
| M23 | 密钥回显脱敏不一致 —— **Stage C 已处理（2026-12-12）** | `llm_client.py:279, 341, 349, 526` |
| M24 | 路径依赖 CWD | `config.py:122-136`；`observability.py:30` |

### 低

- 约 30 个硬编码阈值不在配置里（`MAX_STEPS`、审批超时 120s、记忆权重与半衰期、知识检索权重、抽取上限、trace 缓冲 200、保留 3 个月、LLM 重试次数等）。
- `theme.py` 多个 token 定义未用；多处硬编码尺寸违反它自己的「禁止硬编码」规则；`apply_skin` 的 docstring 说「每会话只调一次」，实际运行时反复调用，import 时捕获的颜色默认值会过期。
- 皮肤选择器实现两遍；`_sync_chat_width` 绕过 `LayoutSnapshot`；`CHAT_LIST_PADDING = 32` 已过期；窗口缩放后气泡宽度与创建时不一致。
- `speech.yaml` 的 `pacing`、`vocabulary.avoid` 从不被读取。
- 过期 docstring：`core/memory/__init__.py`、`proactive.py:4`（提到不存在的开关）、`task_tool.py:16-19`、`state.py:1`、`persona_drawer.py:8`、`service.py:186`。
- 仓库卫生：见 §7「残留物」「根目录杂项」。
- `knowledge/` 与 `config/persona/` 主题重叠（关系规则、说话风格各写两遍）。

---

## 11. 评测现状（动检索之前先读这段）

| 口径 | R@5 | 说明 |
|---|---|---|
| dev | 0.900 → 0.933 | 35 条查询；括号后为根文档入索引后 |
| holdout v2 | 0.615 | 20 条查询；其中 3 条的目标文档根本不在索引里 |
| holdout v3 | **0.923** | 修的是语料缺口，不是检索算法；语料块 24 → 768 |

**已确认的负结果，不要重做**：BM25+RRF 混合召回无净收益；过滤式 reranker 把误召回压到 0.20 但 Recall 0.9→0.7；知识侧相关性阈值不可分；HyDE 0/5。

**未做**：配对评测器修正；Pass^k（k=3）；768 块下的检索延迟 P95；v3 语料上的 grounded 重跑；tools 声明冻结（对话↔任务交替时缓存命中 82.5% → 77.2%）。〔2026-12-12，Stage C 核实最后一项：tools 声明本来就按名字排序，客户端发出的字节是稳定的，不需要「冻结」；跨模式命中下降源于只有任务路径声明 tools，属固有差异——给快路径补 tools 会改变它的请求字节。服务端是否命中没有测（外联 0 次）。见 Stage C 报告 §2.4〕

---

## 12. 建议的开工顺序

这份顺序的原则是**先让尺子准，再动被测的东西**。

1. **固化环境**（半天内，低风险）：加 `pytest.ini`（`-p no:hydra_pytest`、`testpaths = tests`）；修 antlr 冲突；让测试不再读真实 `.env`（测试内置空的 `load_dotenv` 或覆盖 `load_settings`）；付费 API 用例改成需显式 opt-in。做完这步，后面每一步的「706 passed」才可信。
2. **修文档口径**：README 徽章 / 版本号 / 模型名 / 九段顺序 / 权限示例；给 ROADMAP 和 PLAN_PROGRESS 加「已被取代」抬头并指向本文档；删掉 9 个死配置或接上它们。
3. **给三个「开关一开就错」的缺陷各补一个失败测试再修**：H1 能力表、H5 `due_at`、H3 worker `finally` 顺序。都是小改动。
4. **H4 假数据**：要么接真值，要么从界面移除。
5. **修配对评测器**并重跑 grounded + paired，再跑 Pass^k——在此之前不要对检索做任何「优化」。
6. **然后才进入功能开发**。届时第一个结构性任务应是拆 `ui/app.py`：先把组合根（`run()` 里的装配段）抽成不依赖 Flet 的纯函数并补测试，再谈界面重做。

**动手时需要遵守的既有红线**（来自设计文档与提交历史，仍然有效）：快路径提示词有字节级测试守护；新能力默认关闭、可回滚；不换滚动容器、不改 8px 底部判定、不动 Memory Gate；不引入向量数据库；真实 API 测试不进常规套件。

---

## 附：本文档没有覆盖的

- 没有启动应用做实机验证，所有界面缺陷均为读码结论。
- `docs/2x/lab` 下 17 个脚本只读了用途，没有运行；评测数字全部转录自文档。
- `previews/*.html`、`docs/01–37` 的多数历史报告只按标题归类，未逐篇核对内容。
- `docs/2x` 的 61 份文档里，标「仍然值得读」的几份读了全文或主要章节，其余按标题和文件头分类。
- 没有读 `.env` 的密钥行，也没有访问公开仓库；公开仓库的 CI 状态来自 12-01 的文档。

---

## 更正与状态更新（2026-12-12）

Stage A（固化 pytest 运行环境与测试隔离）过程中发现本文有误或有遗漏，逐条记录。详见 `STAGE_A_REPORT_2026-12-12.md`。

### 更正

| 本文原表述 | 事实 |
|---|---|
| §6："4 个用例每次全量跑都请求 DeepSeek（就是那 4 个 skipped 的来源）" | 4 个真实用例不 skip、真跑并通过。§0 写的"706 passed"里包含这 4 条；5 个 skipped 全部来自 `test_tts_service.py` |
| §0 第 1 条把 706 当作基线 | 706 里有 4 条是靠真打 API 通过的。离线基线应为 702 |
| "pytest 偶发启动崩溃"（转录自 `STAGE_REPORT`） | 确定性崩溃：不带 `-p no:hydra_pytest` 跑任何测试文件都会崩；`--version` 不触发 |
| 12-11 的基线运行被当作只读 | 真调了 4 次 DeepSeek，并往真实日志写入 35 条假 span 和 1 条假用量记录 |

### 补入的技术债

| # | 债 | 位置 | 状态 |
|---|---|---|---|
| H6 | 测试读真实 `.env`、有 Key 时真调 API | `config.py:15`；`test_extraction_quality.py` | Stage A 已处理 |
| H10 | 依赖冲突使裸 `pytest` 崩溃、规避参数未固化 | venv | Stage A 已处理（禁用插件）；venv 清理待定 |
| N1 | 3 条测试隐式依赖真实 Key | `test_cache_and_mode_routing.py:92`、`test_profiles.py:7,19` | Stage A 已处理 |
| N2 | 测试往真实运行日志写假数据 | `core/llm_client.py:46`、`core/observability.py:56` | Stage A 已隔离；**历史脏数据未清** |
| N3 | 真实抽取用例在 API 失败时虚假通过（Case 2/3/4） | `tests/test_extraction_quality.py` | 未处理 |
| N4 | 旧路径 `chat()` 不记 metrics 也不记 span，抽取调用不可见 | `core/llm_client.py:299` | Stage C 已处理 |
| N5 | 本机 pip 源不可达，需要装包的环境修复做不了 | venv | 未处理 |
| N6 | 工作区行尾不统一：328 个文本文件中 242 LF / 80 CRLF / 5 混合（既有状态；git 索引一律 LF，不影响提交） | `tests/test_grounding.py`、根目录 4 份 UI 计划文档为混合 | 未处理 |

### 基线变化

| | 12-11 | 12-12（Stage A 后） |
|---|---|---|
| 通过 | 706（含 4 条真打 API） | 707（含 5 条新增隔离测试） |
| 跳过 | 5 | 9（4 条付费用例需 opt-in + 5 条 TTS） |
| 命令 | 需手工加 `-p no:hydra_pytest` 等 | `.venv\Scripts\python.exe -m pytest -q` |

---

## 更正与状态更新 · Stage B（2026-12-12）

Stage B（高危逻辑缺陷 TDD 定点修复：H1、H5、H9、M5、H3）过程中发现本文有误或有遗漏，逐条记录。
详见 `STAGE_B_REPORT_2026-12-12.md`。Stage B 已审核（报告 §6 第 1–7 项取舍保留）；
**改动尚未提交**——Agent 侧的提交被拦截，待你在本地终端执行。

### 更正

| 本文原表述 | 事实 |
|---|---|
| §3.1 / H1：`TOOL_CAPABILITY` 一张表的工具名不匹配 | 三层问题：`TOOL_CAPABILITY` 键过期；`TOOL_DOMAIN` 键同样过期；能力名与能力域两套词表在 `build_registry` 会合不上，推断路径被整体误拦 |
| §3.6 / H9："计算器可被卡死……卡死工具线程池"；"工具超时只是放弃等待、不停线程" | 严重度低估。大整数幂在 C 层计算期间不释放 GIL，冻住的是**整个进程**（含 Flet 界面），与线程无关。实测 `2**(2**28)`：后台线程算 1257 ms，主线程 1258 ms 后才拿回 GIL |
| §3.4 / M5："`verify(ledger=ledger)` 不传 `acceptance_met`，上限是 `completed_unverified`" | 漏了一层：`_finish` 构造 `RunResult` 时把 `verification` 整个丢弃，连 `completed_unverified` 也到不了调用方，`RunResult.verification` 恒为空串 |
| §3.2 / H5（补充） | 另有：update 无法用空值清除截止时间（被当成格式错误拒绝） |
| §4.2 线程纪律表第 1 行 | 修复后该行已不成立；同一张表里其余各行未处理 |

### Stage B 处理的状态

| # | 债 | 状态 |
|---|---|---|
| H1 | 严格护栏工具名不匹配 | 已处理。遗留：显式契约仍过不了引擎预检（N8）、关键词推断过宽（N9） |
| H3 | worker `finally` 顺序错误 | 已处理。遗留：两个残余窗口（N12） |
| H5 | `due_at` 不校验、`status` 被忽略 | 已处理。两个取舍待拍板（Stage B 报告 §6 第 1、2 条） |
| H9 | 计算器幂运算 | 已处理。遗留：`shutdown()` 未接退出路径（N11）、常量类型未校验（N7） |
| M5 | 熔断跨 Run / 幂等过早 / verified 不可达 | 已处理。遗留：验收接缝未接线（N13）、非完成终态的 `verification` 仍为空串（N10） |

### 补入的技术债

| # | 债 | 位置 | 状态 |
|---|---|---|---|
| N7 | 计算器白名单不检查常量类型：字符串常量能走到求值，`'a'*10**9` 会先分配约 1 GB 再被拒（旧 `eval` 版同样存在；实测 `'a'*3` 返回"结果不是实数"，即确实求值了） | `core/tools/builtin/calculator_tool.py` 节点白名单循环 | Stage C 已处理。遗留：元组重复是同族口子（N16） |
| N8 | 显式能力名契约过得了 `gate()`，过不了引擎预检（预检把能力名当域名查） | `core/runtime/engine.py:173`；`core/application/runner.py:115` | Stage C 已处理 |
| N9 | 关键词能力推断过宽：`搜索 / 联网 / 查一下 / 最新` 都推断为 `web_research` | `core/application/router.py:75` | 未处理 |
| N10 | `RunResult.verification` 在非完成终态（取消 / 失败 / 阻断 / 熔断 / 预算）上仍是空串 | `core/runtime/engine.py:200-345` | Stage C 已处理 |
| N11 | `ToolExecutor.shutdown()` 已实现并测试，但没有生产调用方 | `core/tools/executor.py`；`ui/app.py` 退出路径 | 未处理，待拍板 |
| N12 | H3 残余：(a) `_begin_busy()` 置位后 `page.run_thread` 抛异常则无人复位；(b) 忙碌标志先清、输入条后恢复之间的外观窗口 | `ui/app.py:1273-1280, 1544-1545` | 未处理 |
| N13 | 验收接缝（`AgentRuntime.run(acceptance=…)`）未接到任何生产调用方，产品路径上 `verified` 仍不可达（有意为之） | `core/application/runner.py` | 未处理，需先设计确定性验收函数 |
| N14 | Mimosa 钩子误报与提交拦截（工具链）：把非 SQL 代码判为"SQL 注入 / high"；Bash 写文件被拦；Stage A 的提交四次被拦（既有代码 5 个 SSRF 项，位置见 Stage B 报告 §8） | `.mimosa/`（gitignored） | 未处理；提交需你在本地终端执行，Mimosa 配置待你检查 |

既有债 M3 的 `_count_tokens` 仍定义两遍（`engine.py:372, 389`），Stage B 未动。（Stage C 已删掉重复的一份。）

### 基线变化

| | 12-12（Stage A 后） | 12-12（Stage B 后） |
|---|---|---|
| 通过 | 707 | 775（新增 68 条回归测试） |
| 跳过 | 9 | 9（无新增） |
| 外联尝试 | 0 | 0 |

---

## 更正与状态更新 · Stage C（2026-12-12）

Stage C（死配置瘦身、双模式客户端 / 预算真实接线与工具前缀冻结）过程中发现本文有误或有遗漏，逐条记录。
详见 `STAGE_C_REPORT_2026-12-12.md`。Stage C 完成待审核；**改动尚未提交**，按指示本阶段没有尝试提交。
Stage B 与 Stage C 的改动都在未暂存的工作区里。

### 更正

| 本文原表述 | 事实 |
|---|---|
| §0 第 3 件事 / §2.2 / H7：死配置"9 个" | 实为 14 个字段（5 个开关、`DEEPSEEK_THINKING`、6 个 `AGENT_*`、3 个 effort 配置） |
| §8："`_post_chat` 会脱敏回显的 key" | 原本是先截断再脱敏，截断处可能留下半截密钥；200 错误体（`llm_client.py:551`）根本没有脱敏 |
| §11 把"tools 声明冻结"列为未做 | 不需要做：声明本来就按名字排序，客户端字节稳定；跨模式命中下降是固有差异（只有任务路径声明 tools） |
| §1.2 路径表描述了任务 / 联网路径经过 `begin_task`，没有指出上下文缺失 | 默认配置下这两条路径的请求里没有时间、情绪、记忆、知识（N15），见下 |

### Stage C 处理的状态

| # | 债 | 状态 |
|---|---|---|
| H7 | 死配置被当作可用能力 | 代码清零；README 与 `.env.example` 已改。遗留：11 份文档仍把已移除的配置当现行配置写（N21）；两处与任务原文不一致，待你确认（`ENABLE_HYDE_REQUERY` 保留；三个 effort 配置移除） |
| M3 | `_count_tokens` 重复定义 | 已处理。`run` 的长度未动 |
| M23 | 密钥回显脱敏不一致 | 已处理。遗留：`stream_chat` 仍不记 usage（N20） |
| N4 | `chat()` 不记 metrics / span | 已处理 |
| N7 | 计算器常量类型 | 已处理。遗留：元组重复是同族口子（N16） |
| N8 | 引擎预检不认能力名 | 已处理。遗留：`missing_domains` 已无生产调用方（N18） |
| N10 | 非完成终态 `verification` 为空 | 已处理。遗留：步数耗尽与另两项预算的终态不一致，待拍板 |

### 补入的技术债

| # | 债 | 位置 | 状态 |
|---|---|---|---|
| N15 | 任务 / 联网路径丢失动态上下文：前缀冻结把时间 / 情绪 / 记忆 / 知识挪进 `ctx.user_prefix`，对话路径会把它拼进最后一条 user 消息，`begin_task` 从来不拼。检索照常执行，结果没有送到模型面前 | `core/agent.py:428-480` ↔ `:320-325`；调用方 `core/application/runner.py:108`、`core/application/research.py:212` | Stage C.5 已处理（2026-12-12）：`begin_task` 三个返回点都拼上动态块。遗留：联网追问（延续研究会话）仍不带（N22） |
| N16 | 计算器元组重复先求值再拒：`(1,2)*(10**7)` 实测已求值；换成 `10**8` 约 1.6 GB。与 N7 同族，N7 的修复没有覆盖它 | `core/tools/builtin/calculator_tool.py` 白名单里的 `ast.Tuple` | Stage C.5 已处理（2026-12-12，窄修） |
| N17 | `tests/test_wiring_stage34.py` 两个测试名各定义了两遍（两份逐字相同，靠前的一份永远不执行） | 第 78 / 134 行、第 111 / 167 行 | Stage C.5 已处理（2026-12-12） |
| N18 | `missing_domains` 在 N8 之后没有生产调用方，只剩一条测试在用 | `core/capabilities.py:87` | 未处理 |
| N19 | `reasoning_effort` 的写入块在两个方法里各重复一遍（HEAD 里就有，幂等） | `core/llm_client.py:403, 406, 462, 465` | 未处理 |
| N20 | `stream_chat` 不记 usage，快路径在 metrics 里不可见。要拿到 usage 需在请求里加 `stream_options`，会改变快路径的请求字节 | `core/llm_client.py:256` | 未处理，需你定是否接受改字节 |
| N21 | 文档漂移：11 份文档仍把已移除的配置当现行配置写，其中回滚说明 `DEEPSEEK_THINKING=default` 已失效 | `docs/2x/TECH_STACK.md`（配置表）、`LLM_INTEGRATION.md`、`MIGRATION_PLAN_2.0.md`、`IMPL_01_MODEL_CONFIG_ALIGN.md`、`IMPL_02_REASONING_REPLAY_TEST.md`、`STAGE_3_RETRIEVAL_GROUNDING.md`、`RERANKER_AND_ABSTENTION.md`、`AUDIT_CC1A7AF_VS_LOCAL.md`、`docs/44`、`docs/46`、`docs/47` | 未处理 |

顺带核对、未改动的事实：`DEEPSEEK_MODEL` 字段的直接读取点只有 `ui/app.py:413` 的一行状态输出
（它的主要作用是三个 Profile 的回落值，不算死配置）；`create_run` 与 `RunRecord` 的 `budget_steps`
默认值仍是 5，引擎现在总是显式传入。

### 基线变化

| | 12-12（Stage B 后） | 12-12（Stage C 后） |
|---|---|---|
| 通过 | 775 | 835（新增 60 条） |
| 跳过 | 9 | 9（无新增） |
| 外联尝试 | 0 | 0 |
| `Settings` 里无消费方的字段 | 14 | 0 |

---

## 更正与状态更新 · Stage C.5（2026-12-12）

Stage C.5（Stage D 前置微补丁：修 N15，收口 N16、N17）的状态。详见 `PLAN_PROGRESS.md` 的 Stage C.5 小节。
**改动尚未提交**。开工时门禁未过——两笔提交都还没落库（Stage A 的提交第四次被 Mimosa 拦截），
按你的「继续」直接开在未提交的工作区上；改动前的快照留在仓库外。

### Stage C.5 处理的状态

| # | 债 | 状态 |
|---|---|---|
| N15 | 任务 / 联网路径丢失动态上下文 | 已处理。`Agent.begin_task` 的三个返回点（正常 / HyDE 融合 / CRAG 重查）统一走 `_with_user_prefix`，规则与 `reply` 相同；`reply` 与 `stream_chat` 未动，快路径请求体与 HEAD 逐字节相同。遗留：联网追问仍不带（N22） |
| N16 | 计算器元组重复先求值再拒 | 已处理（窄修：白名单移除 `ast.Tuple`）。`(1,2)*(10**8)` 实测 0.158 ms 被拒 |
| N17 | `tests/test_wiring_stage34.py` 两个测试名各定义两遍 | 已处理（删除末尾的整块重复，187 → 131 行；全 `tests/` 重复测试名 0 处） |

### 补入的技术债

| # | 债 | 位置 | 状态 |
|---|---|---|---|
| N22 | 联网**追问**不带动态上下文：延续上次研究会话时，`_prepare` 不用 `ctx.messages`，而是用保存的上一问和协议消息重新拼出 `[上一问, 协议消息, 本问]`。实测（N15 修复后的代码）：第一问带动态块，追问不带，而且也没有会话窗口 | `core/application/research.py:253-265` | 未处理（不在 C.5 批准的范围内）。修法约一行：给重新拼出的本问前面加上 `ctx.user_prefix` |

顺带核对、未改动的事实：N16 之后 `calculator_tool.py` 的 `_evaluate` 里那个 `ast.Tuple` 分支已不可达
（白名单在它之前就拒了元组），3 行死代码，留着不影响行为；`begin_task` 现在位于 `core/agent.py` 的 449–503 行。

### 基线变化

| | 12-12（Stage C 后） | 12-12（Stage C.5 后） |
|---|---|---|
| 通过 | 835 | 851（新增 16 条） |
| 跳过 | 9 | 9（无新增） |
| 外联尝试 | 0 | 0 |
