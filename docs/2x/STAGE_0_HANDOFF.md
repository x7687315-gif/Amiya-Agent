# Stage 0 交接文档：可观测基线与协议纠偏

> 日期：2026-11-30 · 状态：**完成**（除公开仓库 CI 收紧外）
> 依据：调研报告 §1.3（纠偏一/二/三）、§2.1（协议修复）、§3.2（配置即幻觉）、§3.3（可观测）、§5 Stage 0
> 基线：`f85100d`（629 passed）→ 本轮 `b9a7978` + 后续提交（**639 passed / 5 skipped**）

---

## 1. 本阶段做了什么（逐项）

### S0-1 只读差异审计

**做什么**：把报告里 11 条"已编写未接线"的断言逐条对照本机代码，区分"已修 / 未修 / 不适用"。

**怎么做**：不调 API、不改代码，直接在 `core/`、`ui/`、`config.py` 中检索实现与调用点；
对每条给出文件与行号。产物：`docs/2x/AUDIT_CC1A7AF_VS_LOCAL.md`。

**结论**：**4 条已过时**（thinking 透传、extract_json_mode、knowledge 配置、联网窗口归一化），
**7 条成立**（其中 3 条 P0/P1、2 条未实现、2 条设计缺口）。

---

### S0-2 `reasoning_content` 原样回传（P0）

**问题**：`core/runtime/engine.py` 在带工具轮次写入 `msg["reasoning_content"] = ""`，
只为"字段存在"。思考模式下服务端会把它视为篡改，直接 400。

**怎么做**：

- 删除空串占位；
- 改为 `if resp.reasoning_content is not None: msg["reasoning_content"] = resp.reasoning_content`；
- 位置从 `if resp.tool_calls:` 块**移到块外**——报告要求"含未触发工具调用的轮次"也要回传。

**证据**：`tests/test_stage0_protocol.py::test_reasoning_content_is_replayed_verbatim` /
`test_reasoning_content_absent_when_none`；`tests/test_runtime.py` 的断言从"字段必须存在"
改为"**不得为空串**"（旧断言锁的是错误行为）。

---

### S0-3 记忆抽取四态 + 书签不误推进（P0）

**问题**：`core/agent.py::_run_extraction()` 无论抽取成功与否都推进 `last_extract_msg_id`。
一次超时 / JSON 解析失败，那一批对话就**永久跳过**，且无任何告警。

**怎么做**：

1. `core/memory/extraction_engine.py` 新增 `ExtractionStatus`：
   `SUCCESS_WITH_CANDIDATES / SUCCESS_NO_CANDIDATES / FAILED_RETRYABLE / FAILED_PERMANENT`；
2. 新增 `extract_with_status()`，`extract()` 保留为薄包装（兼容既有调用方）；
3. `_run_extraction` 只在 `SUCCESS_*` 时推进书签；
4. 失败累计计数，**连续 3 次**进入"死信"：推进书签 + WARNING 日志，避免永久阻塞；
5. 失败计数存**实例属性**（`persona_state` 有字段白名单，写不进去——这一点在实现中被测试发现）。

**证据**：`test_failed_extraction_does_not_advance_bookmark`、
`test_three_failures_become_dead_letter`、`test_success_advances_and_passes_source_id`。

**偏差说明**：报告写"指数退避 + 死信队列"，当前实现是"下轮重试 + 3 次死信 + 日志"，
没有独立队列表。理由：Stage 0 不引入新表；死信持久化列入 Stage 2 的检索/安全治理。

---

### S0-4 `source_msg_id` 贯通（P1）

**问题**：抽取窗口只传 `{"role","content"}`，消息 id 在进入抽取前丢失，
`MemoryItem.source_msg_id` 恒为 `None`，记忆无法回溯到原始对话。

**怎么做**：`_run_extraction` 计算本批最后一条 user 的 id → 传给 `extract_with_status` →
引擎用 `dataclasses.replace()` 回填（`ExtractedMemory` 是 frozen dataclass，直接赋值会抛异常——
这个坑被 `test_agent_extraction_wiring` 立刻抓到）。

**证据**：`test_success_advances_and_passes_source_id` 断言传入的 id > 0。

---

### S0-5 模型迁移（配置即幻觉）

**做什么**：`deepseek-chat` / `deepseek-reasoner` 已于 **2026-07-24 15:59 UTC 停用**，
默认值改为 `deepseek-flash`；`.env.example` 同步。

**依据**：官方定价页（当日抓取）只列 `deepseek-flash`（V4.1-Flash-1017）与 `deepseek-v4-pro`。
三 Profile 的完整选型见 `docs/2x/MODEL_SELECTION.md`。

**注意**：旧名仍可用（服务端路由到 Flash），所以迁移不会立刻报错——
这正是"配置即幻觉"的典型：看起来没事，行为不可控。

---

### S0-6 OTel GenAI 追踪（P0）

**做什么**：新增 `core/observability.py`，按 GenAI 语义约定记录 span。

**怎么做**：

| 决策 | 理由 |
|---|---|
| span 名 `invoke_agent` / `execute_tool` | 与 OTel GenAI 约定一致 |
| 属性用 `gen_ai.*` 标准键 | 便于将来接 OTLP/后端 |
| **导出为 Append-Only JSONL** | 报告 Stage 0 硬要求；不依赖 collector，离线可查 |
| 只记长度与 SHA256 前 8 位 | 隐私红线；也避免日志被提示注入内容污染 |
| 工具参数只记**键名**与序列化长度 | 同上 |
| `OTEL_ENABLED=0` 全关 | 故障时可立即降噪 |

**接线点**：`AgentRuntime` 的每次模型请求（`agent.step` + `llm_usage` 写入
`input/output/cache_hit/tokens`）与每次工具执行（`execute_tool` + 调用状态）。

**证据**：`tests/test_observability.py` 5 条（语义键、无原文、参数脱敏、开关、错误状态）。

---

### S0-7 评测集（P0）

**做什么**：建立无泄漏的基线数据集，开发集与留出集分离。

| 数据集 | 数量 | 构成 |
|---|---|---|
| `docs/2x/eval/paired_tasks.jsonl` | **40** | 可行 24 / 不可行 16；dev 25 / holdout 15 |
| `docs/2x/eval/knowledge_queries.jsonl` | **50** | 可答 43 / 不可答 7；dev 30 / holdout 20 |
| `docs/2x/eval/distractors/*.md` | 3 | 过期阈值 / 旧 schema / 过期模型，用于抗误导测试 |

**设计要点**：

- 配对任务覆盖"能做"与"不能做"两类，`required_capabilities` 与 `acceptance` 明确，
  可直接对照 CapabilityRegistry（Stage 1）；
- 知识查询包含 7 条**库里没有答案**的问题（Qdrant/K8s/OAuth 等），用于测"合法拒答"；
- 干扰项是**貌似可信的过期参数**，专门测"高相似度但错误"的检索；
- `docs/2x/lab/eval_stage0.py --strict` 做结构校验（字段、数量、切分、gold 一致性）。

**当前未做**：跑基线指标（Pass^k / AbsRec@1）。原因：这些指标需要"执行器 + 判定器"，
属于 Stage 1 的 L3 验收器；Stage 0 只负责把"尺子"造出来并校验。

---

## 2. 准出对照

| 报告准出标准 | 结果 |
|---|---|
| 真实 API 多轮 Thinking+Tools 零 400 | **代码已修**（空串不再写入）；真实冒烟属于手动执行，未在本轮跑（避免消耗额度） |
| 配置全链路校验零静默丢失 | 审计完成：报告列的 3 项已透传；新增模型名迁移 |
| 记录基线（缓存命中率/Pass^k/AbsRec@1） | **部分**：数据与埋点就绪，指标计算待 Stage 1 验收器 |
| 评估集 40–60 + 50–80，开发/留出分离 | 完成 |

---

## 3. 与报告的偏差（必须记录）

1. **死信队列**：实现为"计数 + 3 次跳过 + 日志"，未建表。
2. **OTLP 导出**：仅本地 JSONL；SDK 已装但未配 exporter（避免联网依赖）。
3. **公开仓库 CI `pip check || true`**：未修，需单独 PR（本轮按要求不 push）。
4. **真实 API 冒烟未跑**：代码改动有单测覆盖，但"零 400"的最终确认需要一次真实调用。

---

## 4. 给 Stage 1 的接口约定

```python
# 抽取：书签只认 SUCCESS_*
status, ids = engine.extract_with_status(window, source_msg_id=msg_id)

# 可观测：任何新的模型/工具调用都应包一层
with agent_span("agent.step", text=...) as bag: llm_usage(bag, model=..., usage=resp.usage)
with tool_span(name, call_id=..., args=...) as bag: ...

# 评测：数据文件是唯一真相，改题目必须走 eval_stage0.py --strict
```

**Stage 1 必须继承的三条**：

1. `reasoning_content` 永不伪造；无值不写字段。
2. 任何"失败但可重试"的路径，不得推进进度游标。
3. 所有对外部能力的判断，先查 CapabilityRegistry，再决定是否进入工具循环。
