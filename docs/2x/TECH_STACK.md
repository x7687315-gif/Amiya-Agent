# Amiya Agent 技术栈清单（截至 2026-11-30）

> 用途：给评审/同学快速看清"用了什么、为什么用、边界在哪"。
> 对应提交：`9570376`（Stage 0–4 全部落地；Stage 5 未提交）

## 1. 运行形态

| 项 | 选择 |
|---|---|
| 语言 | Python 3.13（本机）/ 3.10+ 兼容 |
| 桌面 UI | Flet 0.86.5 |
| 存储 | 单文件 SQLite（WAL），schema **v8** |
| 模型 | DeepSeek `deepseek-flash`（V4.1-Flash-1017），HTTP API |
| 嵌入 | `BAAI/bge-small-zh-v1.5`（512 维，CPU） |
| 精排（可选） | `BAAI/bge-reranker-base`（默认关） |
| 观测 | 自建 Append-Only JSONL，字段遵循 OTel GenAI 语义 |

## 2. 分层与依赖

```
ui/                表现层：只发意图、渲染结果
core/application/  应用层：Facade / Router / Runner / 审批桥
core/agent.py      认知层：检索 → 组装 → 生成 → 落库
core/runtime/      运行时：状态机 / 事件 / Run 仓储
core/tools/        工具层：协议 / 校验 / 权限 / 执行
core/memory, knowledge, persona …   领域层
```

单向：`ui → application → agent/runtime → tools → storage`；`core/` 不 import `ui`。

## 3. 子系统一览

| 子系统 | 关键实现 | 状态 |
|---|---|---|
| 上下文组装 | `ContextAssembler` 九段提示词（顺序有字节级测试） | 稳定 |
| 前缀缓存 | 静态 system + `<turn_context>` 前缀（`PROMPT_PREFIX_FREEZE`） | 已开，实测命中 384 tok |
| 记忆 | 五通道打分 + 证据闸门（vector≥0.50 或 keyword≥0.20） | 稳定 |
| 知识 | 向量召回 + 可选 BM25/RRF + 可选精排 | 混合默认关 |
| 检索状态 | 四态 `success/no_relevant/degraded/failed` + trace | 稳定 |
| 行动 | Runtime 状态机 + 步/工具预算 + 审批（fail-closed） | 稳定 |
| 真实性护栏 | 能力预检 / 熔断 / 终局实证（`ENABLE_STRICT_TRUTHFULNESS_GUARD`） | 默认关 |
| 证据化 | 证据卡 `EVID-n` + 状态警示 + CRAG 有界重查 | 模块就绪，未接线 |
| 治理 | Tier0 输出护栏 / Tier1 单调收紧 / Tier2 候选暂存 | 模块就绪，未接线 |
| 联网 | 服务端 web tools + 研究会话（schema v6） | 可用 |
| 可观测 | `agent.step` / `execute_tool` span，5 个指标落库 | 可用 |

## 4. 数据模型（v8）

| 表 | 用途 |
|---|---|
| conversation / memory / memory_candidate | 对话、长期记忆、候选 |
| user_profile / persona_state / memory_blacklist | 画像、关系状态、禁记词 |
| agent_run / agent_run_step | 任务运行与逐步观测（v7 加 5 个 token/latency 字段） |
| assistant_task | 任务与提醒水位 |
| research_session | 联网协议状态 |
| evolution_proposals | 跨会话演化候选（v8，pending 不进检索） |

## 5. 明确不用的技术（及理由）

| 不用 | 理由 |
|---|---|
| 向量数据库（FAISS/Qdrant） | 千级记忆、百级知识，暴力余弦足够；替换点收敛在 `_vector_scores()` |
| ORM | 表少、查询简单；ORM 会隐藏迁移顺序与事务边界 |
| 微服务 / 消息队列 | 单用户桌面应用，引入运维成本无收益 |
| DI 框架 | Composition Root 在 `ui/app.py` 手工装配，可读性更好 |
| 自训 Reranker | 先用公开 cross-encoder 验证可分性，无净收益就关闭（已记录负结果） |

## 6. 配置矩阵（节选）

| 开关 | 默认 | 作用 |
|---|---|---|
| `PROMPT_PREFIX_FREEZE` | 1 | 静态前缀冻结 |
| `KNOWLEDGE_HYBRID` | 0 | BM25+RRF |
| `KNOWLEDGE_RERANK` | 0 | cross-encoder 精排 |
| `ENABLE_STRICT_TRUTHFULNESS_GUARD` | 0 | 三道真实性护栏 |
| `ENABLE_HYBRID_RERANK` | 0 | 混合召回统一开关 |
| `ENABLE_CRAG_REQUERY` | 0 | 受控二次重查 |
| `OTEL_ENABLED` | 1 | span 落盘 |

## 7. 测试与评测

- 单元/集成/UI/协议/迁移五层，**678 passed / 5 skipped**（HEAD）。
- 评测集：40 组配对任务 + 50 条知识查询 + 3 个干扰项（dev/holdout 分离）。
- 指标：知识 R@5 0.90、MRR 0.643、无答案误召回 1.00；拒答三态后误拒 0.167。
