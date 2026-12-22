# 调研简报：概念型查询检索失败（github-preflight）

> 2026-12-08 · 快速核查模式 · 问题：中文技术文档 RAG 中「为什么/机制」类查询检索失败
> 现状数据：holdout R@5 **0.615**，5 条未命中全部为概念解释题；参数/表名类查询命中良好。

## 0. 检索台账（真实 query + 命中）

| # | 查询 | 来源 | 命中 |
|---|---|---|---|
| 1 | `q=hyde+retrieval+rag`（仓库语义） | GitHub Repo Search | texttron/hyde 583★ · EasyRAG 643★ |
| 2 | `q=texttron/hyde` | GitHub Repo Search | https://github.com/texttron/hyde (583★) |
| 3 | `q=RAG-Fusion` | GitHub Repo Search | https://github.com/Raudaschl/rag-fusion (960★) |
| 4 | `q=contextual+retrieval+rag` | GitHub Repo Search | umbertogriffo/rag-chatbot 442★ |
| 5 | `HyDE repo:run-llama/llama_index` | GitHub Issue/PR Search | 32 条，命中 docs 修正 PR #24273 |
| 6 | `MultiQueryRetriever repo:langchain-ai/langchain` | GitHub Issue/PR Search | 58 条；issue #42210（wrapper 丢弃 kwargs）|
| 7 | `query+rewriting+chinese+rag` | GitHub Issue/PR Search | 334 条，中文相关 PR 质量低（未采用） |

> 未做代码搜索面（grep.app/Sourcegraph）：本轮未执行，标注为覆盖缺口。

## 1. 结论（按与本问题的相关性排序）

### 1.1 HyDE 正对"概念题"这个失败模式

`texttron/hyde`（583★）的做法：让 LLM 先写一段"假设性答案"，再拿这段答案去检索，
而不是拿问题本身去检索。

- **为什么对我们有效**：我们的失败样本是「为什么人格不参与检索排序」「confidence 通道
  解决什么问题」——问题本身是短问句，与文档里"陈述式解释"的用词距离远；假设答案的
  用词更像文档正文（"排序权重""先验通道"），能显著缩短 query-doc 语义距离。
- **代价**：每次检索多一次 LLM 调用（延迟 + 成本），且假设答案可能编造。
- **必须加的约束**：只在低置信/未命中时才触发（我们已有 `low_confidence` 状态可作门控），
  否则每次检索都多一次调用，得不偿失。

### 1.2 RAG-Fusion：多查询 + RRF

`Raudaschl/rag-fusion`（960★）：让 LLM 生成 3–4 个改写查询，分别检索后用 RRF 融合。

- 我们**已有 RRF 实现**（`core/knowledge/bm25.py::rrf_fuse`），复用它即可，不需要引新依赖。
- 相比 HyDE，改写查询的成本更低（短输出），但对"概念题"的收益可能不如 HyDE——
  因为改写后的查询仍然是"问句形态"，没解决"问答词汇不匹配"的根因。

### 1.3 LangChain 的已知坑（对我们有直接警示）

issue #42210：`MultiQueryRetriever` 作为 wrapper 会**静默丢弃 invoke 时传入的 kwargs**。
说明封装层"看起来支持参数、实际没透传"是这类组件的常见缺陷——与我们此前
"配置项写了没人读"的漂移是同一类问题。若引入现成组件，必须做**参数透传测试**。

### 1.4 chunk 标题增强（无 LLM 成本）

`umbertogriffo/rag-chatbot`（442★）展示的做法是把文档标题/小节标题拼进每个 chunk 的正文。
我们当前 `KnowledgeChunk.text` 已含标题（loader 注释写明"含标题，便于检索带上下文"），
所以这条**我们已经在做**，收益空间有限。

## 2. 可选方向（等拍板）

| 方向 | 做法 | 成本 | 预期 |
|---|---|---|---|
| **A. 低置信触发 HyDE** | 首轮 `low_confidence`/`empty` 时，用 LLM 生成假设答案再检索一次 | 1 次 LLM 调用/失败轮 | 最可能命中概念题；与已有 CRAG 单次重查天然复用 |
| **B. 多查询 + RRF** | 生成 3 个改写查询，检索后 RRF 融合 | 1 次短调用 | 中等；复用现有 RRF |
| **C. 章节级重切块** | 把 `docs/2x` 按小节合并成更大 chunk | 零调用 | 概念题常跨段，合并后语义更完整；但会让 chunk 变长、稀释关键词 |
| **D. 不做检索侧** | 承认概念题靠模型常识回答，只强化拒答 | 零 | 与"拒答 7/7"现状一致，但放弃 R@5 提升 |

## 3. 已知坑（带来源）

1. **HyDE 的假设答案会编造事实**（texttron/hyde README 明确说明其为"zero-shot dense retrieval"，
   不保证事实性）→ 只能用于**检索**，绝不能把假设答案喂给用户。
2. **每次检索都 HyDE = 成本翻倍** → 必须用状态门控（我们已有 `low_confidence`）。
3. **组件参数不透传**（LangChain #42210）→ 引入任何 wrapper 都要加透传测试。
4. **中文场景**：上述实现多为英文语料验证；中文 HyDE 需用中文模型（我们可直接用 DeepSeek），
   但改写质量未经验证 → 属于"待验证"。

## 4. 建议

优先 **A（低置信触发 HyDE）**，理由：

- 与已实现的 CRAG 单次重查共用同一个门控点（`begin_task` 里的 `should_requery`），
  改造面最小；
- 只对失败轮付一次调用成本，正常轮零影响；
- 可直接用现有 holdout 的 5 条未命中做定向验证，**不需要重跑全量**。

若 A 在 5 条上仍不命中，再上 C（章节重切块）——那是零调用方案，属于结构性修复。

## 5. 未覆盖 / 待验证

- 代码搜索面（grep.app / Sourcegraph）未执行；
- 中文 HyDE 的实际改写质量未测；
- 未找到"中文技术文档 + 概念题检索"的公开基准，无法引用同类数据对比。
