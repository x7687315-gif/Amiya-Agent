# 交接：证据卡 / 状态警示 / RRF / CRAG 有界重查

> 2026-11-30 · 674 passed / 5 skipped（新增 7 条）
> 开关：`ENABLE_HYBRID_RERANK`（默认 False）、`ENABLE_CRAG_REQUERY`（默认 False）

## 1. 三柱权限优先级（固化在注释与结构中）

`实时工具观测 > Knowledge（静态客观） > Memory（历史事实，受时间衰减） > Persona（零裁决权，只管风格）`

- Persona 不参与任何向量/关键词召回（`build_cards` 只接收 KB/MEM 命中）。
- 证据卡用 `来源:KB|MEM` 显式标注，避免模型把"设定"当"事实"。

## 2. 定性证据卡（`core/evidence.py`）

```
- [EVID-1 | 来源:KB | 文档/时间:IMPL_20.md | 状态:已确认] 正文……
- [EVID-2 | 来源:MEM | 文档/时间:2026-11-01 | 状态:历史推断] 正文……
```

铁律：**渲染文本不含任何相似度小数**；分数只留在 `RetrievalOutcome` 与 trace。
编号一旦生成即固定，供后置校验使用。

## 3. 低置信度锚点

`needs_warning()` 识别 `no_relevant_results / empty / low_confidence / degraded / failed`
（前两者语义等价），命中即注入：

```
[检索状态警示：……未获得高置信度支撑。涉及具体参数、设定或过往事实时，
严禁靠联想补全，必须坦诚告知暂无可靠记录。]
```

## 4. 混合召回（RRF）

- 知识侧已有 BM25 + RRF 实现（`core/knowledge/bm25.py::rrf_fuse`），由
  `ENABLE_HYBRID_RERANK` 统一开关接管（映射到 `KnowledgeManager(hybrid=...)`）。
- 记忆侧保留五通道（含 keyword），不重复造 BM25。
- 测试用确定性排名验证：向量盲区里的精确关键词命中，RRF 后能进前列。

## 5. CRAG 受控重查（`core/crag.py`）

模型可声明 `{used_evidence_ids, requery_request}`：

| 情况 | 动作 |
|---|---|
| 无 requery | accept |
| 首次 requery | requery（最多 1 次） |
| 第二次 requery | accept + `requery_exhausted`（不再重查） |
| 声明不存在的 EVID | **reject**（`unknown_evidence:...`） |

有界的原因：无限重查会让延迟与成本失控，且掩盖检索本身的问题。

## 6. 测试（7 条）

1. 证据卡渲染格式正确、卡片尾部无分数；
2. `degraded / no_relevant_results` 注入警示，`success` 不注入；
3. RRF 让关键词精确命中从末位进入前列；
4. `used_evidence_ids` 含伪造编号 → 校验失败；
5. 重查一次允许、第二次拒绝；
6. 伪造证据 + 重查 → reject；
7. 未声明时默认 accept。

## 7. 尚未接线（下一步）

- `build_cards` / `warning_block` 还没接进 `ContextAssembler`（会改变提示词字节，
  需要同步迁移 `test_system_prompt_byte_equivalent`）；开关已在 config 就位。
- CRAG 的 JSON 协议还没接入 `Agent.reply` 的生成循环；当前提供解析、判定与上限控制。
- `ENABLE_HYBRID_RERANK` 尚未在 `ui/app.py` 传给 `KnowledgeManager`（一行接线）。
