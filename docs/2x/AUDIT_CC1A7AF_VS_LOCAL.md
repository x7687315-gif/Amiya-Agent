# 只读差异审计：调研报告声称的 P0/P1 vs 本机现状

> 日期：2026-11-30 · 性质：**只读**（未修改任何生产代码）
> 对照基线：报告基于公开仓库 `cc1a7af`（199 文件）；本机已推进到 `f85100d` 之后
> 方法：对报告中每一条"已编写未接线"的断言，在当前代码里直接检索实现与调用点

---

## 1. 结论总表

| # | 报告断言 | 本机现状 | 判定 |
|---|---|---|---|
| 1 | `ui/app.py` 未向 `DeepSeekLLMClient` 传 `thinking` | `ui/app.py:240` 已有 `thinking=_thinking` | **不成立**（已修） |
| 2 | `extract_json_mode` 配置未接线 | `ui/app.py:248` 已传 `json_mode=settings.extract_json_mode` | **不成立**（已修） |
| 3 | `knowledge_hybrid` / `knowledge_extra_dirs` 未传递 | `ui/app.py:215-216` 已传 | **不成立**（已修） |
| 4 | `_response_to_message()` 写入 `reasoning_content = ""` | `core/runtime/engine.py:256` **确实写入空串** | **成立（P0）** |
| 5 | 抽取异常仍推进 `last_extract_msg_id` | `core/agent.py:240-249` 失败也推进，注释明写"与是否产出无关" | **成立（P0）** |
| 6 | 抽取丢消息 ID，`source_msg_id` 断链 | `window` 只传 `role/content`（`agent.py:238`），`extractor` 字段永远为 None | **成立（P1）** |
| 7 | `AgentRuntime` 无 tool_calls 即 `COMPLETED` | `engine.py:189-191` 直接 `_finish(COMPLETED)` | **成立（设计缺陷）** |
| 8 | 缺 CapabilityRegistry / TaskContract / EvidenceLedger | 全仓检索无命中 | **成立（未实现）** |
| 9 | 缺 OTel GenAI 追踪 | 全仓检索无 `opentelemetry` / `gen_ai.*` | **成立（未实现）** |
| 10 | CI 用 `pip check \|\| true` 静默放行 | 公开仓库 `.github/workflows/ci.yml:37` 确实如此 | **成立（P1）** |
| 11 | 窗口切在一轮中间导致联网 400 | `Agent._window()` 已实现并经四组实测 | **不成立**（已修） |

**汇总：11 条断言中 4 条已过时、7 条成立。**

---

## 2. 已成立问题的精确定位

### P0-1：`reasoning_content` 回传空串

```python
# core/runtime/engine.py:246-256
msg: dict = {"role": "assistant", "content": resp.content}
if resp.tool_calls:
    ...
    msg["reasoning_content"] = ""   # ← 字段存在性（IMPL-02）
```

只写了"字段存在"，没有回传真实值。仅当 `LLMResponse.reasoning_content` 存在时才应写入，
且必须是**原文**。当前 `LLMResponse` 已有该字段，但 `_response_to_message` 未使用。

**触发条件**：`DEEPSEEK_THINKING=enabled` + 带工具的任务路径 → 第二轮 400。
**当前是否已发生**：默认 `thinking=off`，所以潜伏；一旦打开思考模式即复现。

### P0-2：抽取失败仍推进书签

```python
# core/agent.py:239-249
try:
    ids = self._extractor.extract(window)
except Exception:
    ids = []                       # 失败被吞
...
save_state(last_extract_msg_id=max(int(t["id"]) for t in turns))  # 无论成败都推进
```

后果：LLM 超时 / JSON 解析失败的那一批对话**永远不会被再次抽取**，记忆永久缺失且无告警。

### P1-3：`source_msg_id` 断链

`window` 只保留 `{"role","content"}`，消息 id 在进入抽取前就丢了。
`MemoryItem.source_msg_id` 字段存在但恒为 `None`——记忆无法回溯到原始对话。

### 设计缺陷-4：Runtime 把"模型停止行动"当成"任务完成"

报告引用的 NeurIPS 2026 数据（AbsRec@1 最佳 26.7%）说明：模型停手 ≠ 目标达成。
本地代码直接把 `no tool_calls` 映射为 `COMPLETED`，没有任何验收环节。

---

## 3. 报告已过时条目的说明

报告基于公开仓库的静态快照，而本机在 2026-11-27 之后完成了：
联网 400 的窗口归一化、`thinking` 透传、知识配置接线、检索四态与 trace、研究会话。
因此 Stage 0 的"协议纠偏"实际只剩 **P0-1 / P0-2 / P1-3** 三项（外加 CI 收紧）。

---

## 4. 未实现项（不是 bug，是缺口）

| 缺口 | 影响 | 归属 |
|---|---|---|
| CapabilityRegistry / TaskContract | 无法在执行前判定"这事能不能做" | Stage 1 |
| EvidenceLedger / L3 验收 | 无实证也能报"完成" | Stage 1 |
| OTel GenAI 追踪 | 无法逐帧复盘一次异常 | Stage 0（本轮） |
| 成对任务集 / 知识查询集 | 无基线，无法量化改进 | Stage 0（本轮） |

---

## 5. 本轮（Stage 0）建议的最小改动集

1. `_response_to_message`：回传真实 `reasoning_content`，缺失才写 `None` 而不是 `""`；
2. `_run_extraction`：改成四态返回，失败不推进书签；
3. 抽取窗口携带 `id`，贯通 `source_msg_id`；
4. CI 的 `pip check || true` 改为硬失败（或白名单化）。

第 5 项（OTel）与第 6 项（评测集）体量较大，建议紧随其后，不与 P0 混在一个提交里。
