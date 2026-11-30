# 模型选型（基于官方文档，2026-11-30）

> 结论：**三个 Profile 全部默认 `deepseek-flash`**，`deepseek-v4-pro` 只作为"证据驱动"的备选。
> 依据：`api-docs.deepseek.com/quick_start/pricing`（当日抓取）+ 官方 V4.1-Flash 公告。

---

## 1. 当前可用模型只有两个

| 项 | `deepseek-flash` | `deepseek-v4-pro` |
|---|---|---|
| 版本 | DeepSeek-V4.1-Flash-1017 | DeepSeek-V4-Pro-0813 |
| 上下文 | 1M | 1M |
| 最大输出 | 384K | 384K |
| 思考模式 | 双模（默认开） | 双模（默认开） |
| 视觉 | **支持** | 不支持 |
| 并发上限 | 2500 | 500 |
| 缓存命中（谷时） | $0.003 / 1M | $0.022 / 1M |
| 缓存未命中（谷时） | $0.15 / 1M | $0.66 / 1M |
| 输出（谷时） | $0.6 / 1M | $1.98 / 1M |

**`deepseek-chat` / `deepseek-reasoner` 已于 2026-07-24 15:59 UTC 停用**，当前请求路由到 Flash。
本仓库 `MODEL=deepseek-chat` 属于历史遗留，应迁移到 `deepseek-flash`。

---

## 2. 三个 Profile 的映射

| Profile | 模型 | thinking | 关键参数 | 理由 |
|---|---|---|---|---|
| **Chat（陪伴）** | `deepseek-flash` | **disabled** | temperature 可调（0.7–0.9） | thinking 下 temperature/penalty 静默失效；关闭后才拿回表达控制，同时压低 TTFT |
| **Agent（任务）** | `deepseek-flash` | enabled + `reasoning_effort=high` | 复杂长程可切 `deepseek-v4-pro` | 官方称 V4.1-Flash 在多数 agent 任务上已超过 V4-Pro，且便宜 10 倍 |
| **Research（联网）** | `deepseek-flash` | enabled | 必须用 Flash | `deepseek_web_search` / `deepseek_read_url` 绑定 Flash；且 thinking + web_search 会进入深度搜索 |
| **Memory 抽取** | `deepseek-flash` | disabled + JSON Output | temperature=0 | 结构化抽取，不需要思考；成本敏感（每轮一次） |
| **Reranker（未来）** | 暂不引入 | — | — | 先用离线实验证明可分性（见 `KNOWLEDGE_RETRIEVAL_CALIBRATION.md`） |

---

## 3. 为什么不让 Pro 做默认

1. **价格**：输入贵 4.4×、输出贵 3.3×；缓存命中贵 7.3×。
2. **官方口径**：V4.1-Flash 公告称其在多数指标上超过 V4-Pro，且 V4-Pro 有分阶段下线计划。
3. **并发**：2500 vs 500，桌面端虽用不上，但反映定位。
4. **无视觉**：Pro 不支持图片输入，未来多模态要拆两套。

**升级到 Pro 的条件**（必须同时满足）：留出集上 Agent 任务成功率显著优于 Flash（McNemar p<0.05），
且单任务成本在预算内。否则不进默认路径。

---

## 4. 需要同步的改动（Stage 0 范围）

| 位置 | 现状 | 改为 |
|---|---|---|
| `config.py` `MODEL` 默认值 | `deepseek-chat`（已停用） | `deepseek-flash` |
| `.env.example` | `MODEL=deepseek-chat` | `MODEL=deepseek-flash` |
| Chat 路径 `thinking` | 已传 `off` → `{"type":"disabled"}` | 保持 |
| Agent 路径 `reasoning_effort` | 未传 | Stage 1 随 Runtime 一起加 |

> 注：`deepseek-chat` 目前仍可用（服务端路由到 Flash 非思考模式），所以不迁移也不会立刻报错——
> 但版本行为不可控，属于"配置即幻觉"的一种，建议尽快改掉。
