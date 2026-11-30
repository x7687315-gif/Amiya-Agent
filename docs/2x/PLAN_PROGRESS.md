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

## 变更记录

- **2026-11-30**：Stage 0 完成。审计 11 条断言（4 条过时 / 7 条成立）；修复
  `reasoning_content` 空串、抽取书签误推进、`source_msg_id` 断链；默认模型迁至
  `deepseek-flash`；接入 OTel GenAI JSONL 追踪；建成 40 组配对任务 + 50 条知识查询 +
  3 个干扰项。测试 629 → **639 passed / 5 skipped**。
