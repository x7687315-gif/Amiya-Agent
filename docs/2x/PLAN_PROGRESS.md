# 阶段进度总表（PLAN PROGRESS）

> 依据：`docs/2x/` 调研报告融合路线图。**任何阶段未达准出，不开启下一阶段。**
> 更新规则：每阶段结束追加一行 + 在本文件底部记录变更。

| 阶段 | 主题 | 状态 | 起止 | 提交 | 准出 |
|---|---|---|---|---|---|
| **Stage 0** | 可观测基线与协议纠偏 | ✅ 完成（4 项偏差见交接文档） | 2026-11-30 | `b9a7978` + 本轮 | 审计完成；P0 修复；评测集 40/50 建成；639 passed |
| Stage 1 | 双模式隔离与真实性边界 | ✅ 完成（缓存实测 67%，见交接 §5） | 2026-11-30 | 见下 | 机制全部落地；80% 目标需真实人格测量 |
| Stage 2 | 三库隔离检索与安全加固 | 🔄 进行中（拒答链路跑通，误拒待调） | 2026-11-30 | 见下 | 无答案拒答 1.00 / 误拒 0.267 / 非法引用 0 |
| Stage 3 | EmoWave 融合与双轨语音 | 🔁 推至下一期 | — | — | （本轮明确推迟） |
| Stage 4 | 本机工具扩展与离线蒸馏 | 🔁 推至下一期 | — | — | （本轮明确推迟） |
| **Stage A** | 固化 pytest 运行环境与测试隔离（开工前文档 H6 / H10） | ✅ 完成 | 2026-12-12 | `f3636dc`（本地提交，不 push） | 裸 `pytest -q`：707 passed / 9 skipped；外联 0 次 |
| **Stage B** | 高危逻辑缺陷 TDD 定点修复（开工前文档 H1 / H5 / H9 / M5 / H3） | ✅ 完成（已审核） | 2026-12-12 | `7d385b6`（与 C/C.5/Phase 0 同批本地提交，不 push） | 5 项均先红后绿；`pytest -q`：775 passed / 9 skipped；外联 0 次 |
| **Stage C** | 死配置瘦身、双模式客户端 / 预算真实接线与工具前缀冻结（H7 / N4 / N7 / N8 / N10 / M3 / M23） | ✅ 完成（已验收；报告 §6 七项已拍板） | 2026-12-12 | `7d385b6`（同上） | `pytest -q`：835 passed / 9 skipped；外联 0 次；死配置 0 |
| **Stage C.5** | Stage D 前置微补丁：修任务 / 联网路径动态上下文丢失（N15），收口 N16、N17 | ✅ 完成 | 2026-12-12 | `7d385b6`（同上） | `pytest -q`：851 passed / 9 skipped；外联 0 次；快路径请求体与 HEAD 逐字节相同 |
| **Phase 0** | N22 联网追问动态上下文修复与工作区收口（报告：`PHASE_0_REPORT_2026-12-19.md`） | ✅ 已本地提交 | 2026-12-19 | `7d385b6`（与 B/C/C.5 同批，不 push） | 代码与 3 条单测已落库；本地 `pytest` 结果待确认 |
| **Stage D** | 第一批：修复配对评测器虚高口径（H2）、补 `Pass^k` 与离线单测 + Holdout 基线（报告：`STAGE_D_REPORT_2026-12-19.md`） | ✅ 已实测并本地提交 | 2026-12-19 | `0fc5633`（本地提交，不 push） | `pytest -q`：**860 passed / 9 skipped**；holdout 无偏 `accuracy=0.600`（旧口径 `0.933` 虚高 +33.3pp）、`abs_rec=1.000`、真实虚假完成 `0/6`、`pass^3=0.533` |
| **Stage D2** | 第二批：消除 P34/P37/P39 判词误伤 + 收窄 N9 `web_research` 关键词（报告：`STAGE_D2_REPORT_2026-12-19.md`） | ✅ 已实测并本地提交 | 2026-12-19 | `7e8c9d4`（本地提交，不 push） | 定点 `22 passed`；全量 **`866 passed / 9 skipped`** |
| **Stage E1** | 修复审批弹窗生命周期（M12）+ 清理左栏假数据并留活态工作指示位（H4）（报告：`STAGE_E1_REPORT_2026-12-19.md`） | ✅ 已实测并本地提交 | 2026-12-19 | `0b8355e`（本地提交，不 push） | 定点 `13 passed`；全量 **`868 passed / 9 skipped`** |
| **Stage E2** | 活态工作指示器接线 + 检索降级外显 + 退出清理 `shutdown()`（N11）（报告：`STAGE_E2_REPORT_2026-12-19.md`） | ✅ 已实测并本地提交 | 2026-12-19 | `03cdee7`（本地提交，不 push） | 定点 `16 passed`；全量 **`871 passed / 9 skipped`**；`H8`/`M1`/`N13` 留待后续批次 |
| **Stage N13** | 任务确定性验收函数接线（`manage_task` / `delete_task` 回读数据库核验）（报告：`STAGE_N13_REPORT_2026-12-19.md`） | ✅ 已实测并本地提交 | 2026-12-19 | `80a6053`（本地提交，不 push） | 定点 `138 passed`；全量 **`878 passed / 9 skipped`** |
| **Stage M1** | `MonotonicSessionGuard` 收紧优先 + 独立 Run 级审批放行缓存（排除 `delete_task`）（报告：`STAGE_M1_REPORT_2026-12-19.md`） | ✅ 已实测并本地提交 | 2026-12-19 | `2cc01ca`（本地提交，不 push） | 定点 `48 passed`；全量 **`884 passed / 9 skipped`** |
| **Stage H8** | 抽离无界面组合根 `build_backend()`（报告：`STAGE_H8_REPORT_2026-12-19.md`） | ✅ 已实测并本地提交 | 2026-12-19 | `728059c`（本地提交，不 push） | 定点 `46 passed`；全量 **`887 passed / 9 skipped`** |
| **Stage M7+T2** | M7 跨会话历史隔离 + Tier 2 行为提案审阅卡片 + D2 holdout 复核命令（报告：`STAGE_M7_TIER2_REPORT_2026-12-19.md`） | 🟡 代码与单测已改，待本地验证与评测重跑 | 2026-12-19 | **未提交**（只 commit 不 push） | 未实跑 `pytest`（预期 891 passed / 9 skipped）与 holdout 评测 |

### Stage 1 切片进度

| 切片 | 内容 | 状态 |
|---|---|---|
| 1 | 三 Profile 配置分离（Chat/Agent/Research 模型、thinking、effort） | ✅ 完成 |
| 2 | 静态前缀冻结 + 动态内容移入 user 标签 | ✅ 完成（默认开启） |
| 3 | TaskContract + CapabilityRegistry + 三态停止 + 熔断 | ✅ 完成（gate 已接 TaskRunner） |
| 4 | L3 EvidenceLedger + 六态交付 | ✅ 完成（写入 RunResult）；OS 弹窗复用既有审批桥 |

---

## Stage 0 交付索引

| 交付物 | 路径 |
|---|---|
| 差异审计 | `docs/2x/AUDIT_CC1A7AF_VS_LOCAL.md` |
| 模型选型 | `docs/2x/MODEL_SELECTION.md` |
| 阶段交接 | `docs/2x/STAGE_0_HANDOFF.md` |
| 配对任务集 | `docs/2x/eval/paired_tasks.jsonl`（40） |
| 知识查询集 | `docs/2x/eval/knowledge_queries.jsonl`（50） |
| 干扰语料 | `docs/2x/eval/distractors/`（3） |
| 评测集校验 | `docs/2x/lab/eval_stage0.py` |
| 可观测性 | `core/observability.py` + `tests/test_observability.py` |

## Stage 0 未完成项（带入下一阶段）

| 项 | 原因 | 归属 |
|---|---|---|
| 公开仓库 CI `pip check \|\| true` | 按要求本轮不 push | 下一个 PR |
| 基线指标计算（Pass^k / AbsRec@1） | 依赖 L3 验收器 | Stage 1 |
| 死信持久化 | 不引入新表 | Stage 2 |
| OTLP 导出 | 避免联网依赖 | Stage 2 |

---

## 补充任务：可观测 + 真实性基线（2026-11-30）

- schema v7：`agent_run_step` 增加 5 个可观测字段（cache 缺失存 NULL）。
- 成对数据集 12 组 / 24 条（A–D 四类），`tests/fixtures/truthfulness_pairs.json`。
- `tests/test_truthfulness_baseline.py` 6 条；全量 663 passed。
- 详见 `TASK_OBSERVABILITY_TRUTHFULNESS_HANDOFF.md`。

## 补充任务：Runtime 四道真实性护栏（2026-11-30）

- `ENABLE_STRICT_TRUTHFULNESS_GUARD`（默认 False）：预检 / 熔断 / 终局实证 / 能力清单。
- 新状态：`abstained_unsupported`、`abstained_blocked`。
- `tests/test_runtime_truthfulness.py` 4 条；全量 667 passed。
- 详见 `STAGE_2_TRUTHFULNESS_GUARD.md`。

## 补充任务：检索证据化（2026-11-30）

- 证据卡 / 状态警示 / RRF / CRAG 有界重查模块与测试；开关默认关。
- 全量 674 passed；详见 `STAGE_3_RETRIEVAL_GROUNDING.md`。

## 补充任务：三层自治治理（2026-11-30）

- Tier0 输出护栏 / Tier1 单调收紧 / Tier2 候选暂存（schema v8）。
- `tests/test_autonomous_governance.py` 4 条；全量 678 passed。
- 详见 `STAGE_4_AUTONOMOUS_GOVERNANCE.md`。

---

## 阶段：Stage A — 固化 pytest 运行环境与测试隔离（2026-12-12）

> 来源：`PREWORK_AUDIT_2026-12-11.md` 的技术债 H6、H10。报告：`STAGE_A_REPORT_2026-12-12.md`。

| 项 | 内容 | 状态 |
|---|---|---|
| `pytest.ini` | `testpaths = tests`；`-p no:hydra_pytest`（antlr 冲突致插件崩溃）+ `-p no:cacheprovider` | 完成 |
| 切断 `.env` | `config.py` 新增 `AMIYA_SKIP_DOTENV`；conftest 顶部启用并每条用例前清 68 个配置环境变量 | 完成 |
| 付费用例 | 4 条真实 DeepSeek 用例改为显式 `AMIYA_RUN_LIVE_API_TESTS=1`，默认 skip | 完成 |
| TTS 探测 | 9880 端口探测由导入期改为用例内、每会话一次 | 完成 |
| 隔离不变式 | 新增 `tests/test_env_isolation.py` 5 条（含清单漂移守卫） | 完成 |
| 步骤外同类问题 | 3 条测试隐式依赖真实 Key（已改显式）；测试写真实日志（已重定向） | 完成 |
| venv 孤儿包清理 | hydra-core 等 6 个包项目不用；pip 源当前不可达 | **待定** |
| 日志历史脏数据 | `metrics.jsonl` 29 条、`otel_genai.jsonl` 至少 222 条测试产物 | **待定** |

**基线**：`706 passed / 5 skipped`（含 4 条真打 API）→ `707 passed / 9 skipped`；全量耗时 46.7s → 31.2s。
**遗留新债**：真实用例在 API 失败时虚假通过（N3）；`chat()` 不记 metrics / span（N4）；本机 pip 源不可达（N5）。

## 阶段：Stage B — 高危逻辑缺陷 TDD 定点修复（2026-12-12）

> 来源：`PREWORK_AUDIT_2026-12-11.md` 的技术债 H1、H5、H9、M5、H3。报告：`STAGE_B_REPORT_2026-12-12.md`。
> 状态：完成，已审核（报告 §6 第 1–7 项取舍保留）；**未提交**，待你在本地终端分两笔提交（Stage B 报告 §8）。

| 项 | 债 | 修复 | 旧代码上失败 → 该项转绿后的全量 |
|---|---|---|---|
| 1 | H1 | 能力表 / 能力域表改用真实工具名；注册表同时给出能力与能力域；新增注册表一致性守卫 | 5 → 712 passed |
| 2 | H5 | `due_at` 非法值拒绝、空白表示清除；`status` 先校验后落库 | 10 → 723 passed |
| 3 | H9 | 计算器改用 AST 求值器，幂上限在求值时判定；线程池新增 `shutdown()` | 11 → 764 passed |
| 4 | M5 | 连续失败按 Run 计数；`verification` 带进 `RunResult`；新增 `acceptance` 接缝；幂等占坑后移 | 7 → 772 passed |
| 5 | H3 | 三个 worker 的 `finally` 先清忙碌标志，各项界面恢复独立防御 | 3 → 775 passed |

**基线**：`707 passed / 9 skipped` → `775 passed / 9 skipped`（新增 68 条回归测试）。
**范围外配套**：`docs/2x/lab/eval_runner.py` 两行（能力表值类型变更的必要同步；评测提示词里的能力清单字符串未变）。
**遗留新债**：N7–N14，见开工前文档"更正与状态更新"与 Stage B 报告 §7。
**审核结论（2026-12-12，你转来的拍板意见）**：§6 第 1–7 项取舍全部保留；第 8 项为本地终端分两笔提交，不 push。
**技术债分流**：
- 并入 Stage C：N7（计算器常量类型）、N8（引擎预检的能力名 / 域名失配）、N10（非完成终态的 `verification`）、
  N4（`chat()` 缺埋点）、M23（密钥脱敏一致性）。
- 留待 Stage D 用数据裁决：N9（关键词推断过宽）。
- 延后至 Stage E：N11（`shutdown()` 接退出路径）、N12（忙碌态残余窗口）。N13（确定性验收函数）待 Stage D 基线后排期。

## 阶段：Stage C — 死配置瘦身、双模式客户端 / 预算真实接线与工具前缀冻结（2026-12-12）

> 来源：`PREWORK_AUDIT_2026-12-11.md` 的技术债 H7，Stage B 分流过来的 N4、N7、N8、N10、M23，以及既有债 M3。
> 报告：`STAGE_C_REPORT_2026-12-12.md`。
> 状态：完成，已验收（2026-12-12）；报告 §6 的七项已拍板：N15、N16、N17 并入 Stage C.5，步数耗尽的终态保持现状，
> 预算默认值先作基线。**未提交**——按你的选择，本阶段直接开在 Stage B 未提交的工作区上，两者的改动已混在一起。

| 项 | 内容 | 结果 |
|---|---|---|
| 1 | H7 死配置清理 | 删 8 个字段（清单 68 → 60）；`AGENT_MODEL` / `AGENT_THINKING` / `AGENT_REASONING_EFFORT` / `AGENT_MAX_*` 接线；死配置 0。两处与任务原文不一致，待你确认 |
| 2 | N4 + M23 | `chat()` 走 `_post_chat`，记 usage 与 span；错误分支统一「先脱敏、再截断」 |
| 3 | 独立客户端 / 硬预算 / M3 / N8 / N10 | 任务路径专用客户端；三项预算必填，触顶走同一个出口并写 `stop_reason`；引擎预检认能力名；非完成终态补 `verification` |
| 4 | 确定性 + N7 | tools 声明按名字排序、请求前缀字节稳定（生产代码无需改动；3 条护栏，3 种变异都被检出）；计算器拒绝非数字常量，`'a'*10**9` 在 0.099 ms 被拒 |

**基线**：`775 passed / 9 skipped` → `835 passed / 9 skipped`（新增 60 条）；外联 0 次。
**快路径**：请求体与 HEAD（三个阶段之前）逐字节相同（冻结 / 未冻结各 2 轮）。
**需要你拍板**：7 件，见 Stage C 报告 §6。最要紧的是 N15——默认配置下，任务模式和联网模式发给模型的请求里
没有时间、情绪、记忆、知识（既有缺陷，本阶段发现并实测，按红线没有修）。
**新发现的技术债**：N15–N21，见开工前文档「更正与状态更新 · Stage C」。
**提交说明**：暂存区仍是 Stage A 的快照；Stage B 与 Stage C 的改动无法再干净地分成两笔。

## 阶段：Stage C.5 — 修任务 / 联网路径动态上下文丢失（N15），收口 N16、N17（2026-12-12）

> 来源：Stage C 报告 §6 的拍板。状态：完成，待你验收；**未提交**。
> **门禁未过。** C.5 要求「工作区干净、Stage A 与 Stage B+C 均已提交」，实际两笔都还没落库
> （Stage A 的提交第四次被 Mimosa 拦截）。你说「继续」之后，我直接开在未提交的工作区上。
> 改动前的快照留在仓库外（`%TEMP%\amiya_stage_a_guard\pre_c5`），B+C 与 C.5 仍可分开提交。

| 项 | 债 | 修复 | 红灯 | 该项完成后的全量 |
|---|---|---|---|---|
| 1 | N15 | `Agent.begin_task` 的三个返回点（正常 / HyDE 融合 / CRAG 重查）统一走新加的 `_with_user_prefix`，规则与 `reply` 相同；`reply` 一行未动 | 9 条红 → 绿 | 844 |
| 2 | N16 | 计算器节点白名单移除 `ast.Tuple`；核对列表 / 集合 / 字典不在白名单 | 3 条红（另 3 条护栏本就绿）→ 绿 | 851 |
| 3 | N17 | 删 `tests/test_wiring_stage34.py` 末尾的整块重复（187 → 131 行） | 收集数不变（被覆盖的那份本来就不执行） | 851 |

**基线**：`835 passed / 9 skipped` → `851 passed / 9 skipped`（新增 16 条）；外联 0 次。
**快路径**：`Agent.reply` 发出的请求体与 HEAD 逐字节相同（四个 SHA-256 与 Stage C 验收时一致）。
**新发现、未修**：N22——联网**追问**（延续上次研究会话）仍然不带动态上下文，
`ResearchRunner._prepare` 在那个分支里不用 `ctx.messages`。已实测，待你拍板。

## 变更记录

- **2026-12-19（Stage D 第一批）**：回填本地提交号 `f3636dc`（Stage A）与 `7d385b6`（Stage B / C / C.5 / Phase 0，均仅本地提交、不 push）。修复 H2（`docs/2x/lab/eval_runner.py` 抽出纯函数、纠偏可行任务误拒判定、消除关键词污染、补 `SYSTEM` 第 4 条、新增 `--runs` / `Pass^k` 与归因预览字段），新增 `tests/test_eval_runner.py`（6 条离线单测），报告：`docs/2x/STAGE_D_REPORT_2026-12-19.md`。未实跑 `pytest` 与付费评测，未改 N9 / N13。
- **2026-12-19**：Phase 0 代码与单测已改（后随 `7d385b6` 本地提交），报告：`docs/2x/PHASE_0_REPORT_2026-12-19.md`。修 N22（`core/application/research.py` `_prepare()` 的 `continued` 分支在发送前拼入 `ctx.user_prefix`，不污染 `_save_turn` 落库原文），并在 `tests/test_research_session.py` 新增 3 条回归单测。
- **2026-12-12**：Stage C.5 完成（待验收，未提交）。修 N15（任务 / 联网路径丢失动态上下文：
  `begin_task` 三个返回点统一拼上 `ctx.user_prefix`）、N16（计算器白名单移除 `ast.Tuple`）、
  N17（删除重复定义的测试）。测试 835 → **851 passed / 9 skipped**，外联 0 次，快路径请求体字节未变。
  开工时门禁未过（两笔提交仍未落库），按你的「继续」直接在未提交的工作区上做，改动前快照留在仓库外。
  新发现 N22（联网追问仍不带动态块），未修，待拍板。
- **2026-12-12（验收后）**：Stage C 验收通过，报告 §6 七项已拍板。按指示提交 Stage A 时，`git commit`
  第四次被 Mimosa 提交前扫描拦截（与前三次相同的 5 个既有 SSRF 项，未绕过），两笔提交都没有生成。
  待你在本地终端执行：第一笔只提交暂存区（Stage A），第二笔提交 Stage B+C。
- **2026-12-12**：Stage C 完成（待审核，未提交）。按你的选择直接开在 Stage B 未提交的工作区上。
  清理死配置并把 `AGENT_*` 与三项预算真正接线（死配置 0）；`chat()` 补埋点、错误分支统一脱敏；
  任务路径改用独立客户端；修 N7、N8、N10、M3。测试 775 → **835 passed / 9 skipped**，外联 0 次。
  快路径请求体与三个阶段之前的 HEAD 逐字节相同。新发现 N15–N21，其中 N15（任务 / 联网路径丢失
  时间、情绪、记忆、知识）建议在 Stage D 基线之前处理，待你拍板。
- **2026-12-12（审核后）**：Stage B 审核通过，报告 §6 第 1–7 项取舍保留。按指示提交时，Stage A 的 `git commit`
  第二次被 Mimosa 提交前扫描拦截（既有代码 5 个 SSRF 高危项，未绕过），两笔提交都没有生成；
  随后又按指示重试一次，同样被拦（合计三次）。待你在本地终端执行。技术债分流已记入上方 Stage B 小节。
- **2026-12-12**：Stage B 完成（待审核，未提交）。按 TDD 逐项修复 H1、H5、H9、M5、H3，
  每一项都有旧代码上的红灯证据。测试 707 → **775 passed / 9 skipped**，外联 0 次。
  同日更正：Stage A 的提交**并未完成**——`git commit` 被提交前扫描拦截，只有暂存快照
  （总表原先记的是"待回填"）。
- **2026-12-12**：Stage A 完成。固化 pytest 运行环境并隔离测试与本机环境：
  裸 `python -m pytest -q` 可直接运行；测试不再读 `.env`、不再真调付费 API、不再写真实日志。
  测试 706 → **707 passed / 9 skipped**（4 条付费用例由"真跑"变为"需 opt-in"，新增 5 条隔离测试）。
  更正：此前记录的 706 passed 里有 4 条是靠真打 DeepSeek 通过的。
- **2026-11-30**：Stage 0 完成。审计 11 条断言（4 条过时 / 7 条成立）；修复
  `reasoning_content` 空串、抽取书签误推进、`source_msg_id` 断链；默认模型迁至
  `deepseek-flash`；接入 OTel GenAI JSONL 追踪；建成 40 组配对任务 + 50 条知识查询 +
  3 个干扰项。测试 629 → **639 passed / 5 skipped**。
