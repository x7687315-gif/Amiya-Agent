# Stage 1 交接文档：双模式隔离与真实性边界

> 日期：2026-11-30 · 状态：**完成**（649 passed；缓存实测见 §5）
> 依据：报告 §2.1（双 Profile/缓存）、§2.2（L1–L4）、§5 Stage 1
> 测试：641 → **649 passed / 5 skipped**

## 1. 已完成

### 切片 1：三 Profile 分离
- `config.py`：`CHAT_/AGENT_/RESEARCH_MODEL`、`CHAT_THINKING`、`AGENT_THINKING`、
  `AGENT_REASONING_EFFORT`、`RESEARCH_THINKING`、`PROMPT_PREFIX_FREEZE`。
- `ui/app.py`：Chat 客户端 thinking 显式 disabled（否则 temperature 失效）；
  Research 使用**独立客户端**（enabled + flash）。
- 测试：`tests/test_profiles.py`。

### 切片 2：静态前缀冻结
- `PromptBuilder.freeze_dynamic` + `build_dynamic_block()`；
- `ContextAssembler.freeze_prefix` → `system_prompt` 只含静态段，动态内容进 `user_prefix`；
- `Agent.reply` 把前缀拼到**本次请求**最后一条 user，不写历史；
- 默认开启（`PROMPT_PREFIX_FREEZE=1`）；旧布局仍可用（关闭开关）。
- 测试：`tests/test_prefix_freeze.py`（system 逐字节相等）。

### 切片 3：L1 门控 + L2 熔断
- `core/capabilities.py`：`Capability` / `TaskContract` / `build_registry` / `gate`；
  未登记能力一律视为不可用。
- `RunStatus.ABSTAINED`；`AgentRuntime` 同一工具连续失败 **2 次** → 熔断并停止。
- 测试：`tests/test_capabilities_verification.py`（5 条）。

### 切片 4：L3 验收（纯逻辑）
- `core/verification.py`：`EvidenceLedger` + `verify()` 六态
  （verified / unverified / partial / blocked / failed / cancelled）。
- 规则：**没有验收标准时最多给 `completed_unverified`**，不允许把"没验过"说成"已验证"。

## 2. 关键约定（Stage 2 继承）

```python
ok, missing = gate(TaskContract(goal, required=("files.read",)), registry)
if not ok: return blocked(missing)          # 不进工具循环

status = verify(ledger=ledger, blocked_reason=..., cancelled=..., acceptance_met=...)
```

## 3. 设计取舍

- 熔断阈值 2 次：报告要求"同一工具或同类故障连续失败达阈值即 Abstain"，取 2 避免空转。
- 熔断**优先于**步数预算（`test_runtime_budget_exceeded` 已按此更新）。
- 前缀冻结默认开：`system` 逐字节稳定是缓存命中的前提；关闭时退回九段布局。

## 4. 收尾三步（已完成）

| 步骤 | 实现 | 验证 |
|---|---|---|
| ① L1 门控接入 TaskRunner | `run(..., contract=)` 启动前 `gate()`，缺能力直接返回 `verification="blocked"`，不进工具循环 | 全量回归 649 passed |
| ② Engine 接入 L3 | 每步 `ledger.add()`；`COMPLETED` 时用 `verify()` 产出六态并写入 `RunResult.verification` | `test_runtime.py` 9 条通过 |
| ③ 缓存实测 | `docs/2x/lab/protocol/cache_probe.py`（同 system 连发 3 次） | 见 §5 |

## 5. 缓存实测数据（真实 API，2026-11-30）

| 轮次 | total tokens | cache hit | miss | 命中率 |
|---|---|---|---|---|
| 1 | 553 | 0 | 553 | 0%（首次必然） |
| 2 | 566 | **384** | 182 | **67.8%** |
| 3 | 579 | **384** | 195 | **66.3%** |

**结论**：冻结生效——第 2、3 轮稳定命中 384 tokens（正是静态前缀的规模）。
但**未达报告要求的 80%**，原因是探针的 system 仅 553 tokens、每轮还新增历史；
命中率取决于"静态前缀 : 总输入"的比例，不是单靠冻结就能到 80%。

**这也是一条需要记录的边界**：80% 是产品级目标，必须以**真实人格提示词长度 + 实际对话轮数**测量，
不能用合成探针代替。AbsRec@1 同理，需要 L3 判定器跑留出集。

## 6. 仍未做（超出 Stage 1）

- 真实留出集指标（Pass^k / AbsRec@1 / 虚假完成率）：需要执行器 + 判定器跑 40 组任务；
- 幂等键持久化：当前 `executor.reset_idempotency()` 只保证同 Run 内；
- OS 级审批弹窗：已有 ApprovalBridge（fail-closed），未做系统级确认框。
