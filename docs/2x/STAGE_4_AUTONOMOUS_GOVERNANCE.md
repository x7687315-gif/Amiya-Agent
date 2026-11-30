# 交接：三层自治治理（Tier0/1/2）

> 2026-11-30 · 678 passed / 5 skipped（新增 4 条）· schema v8

## 1. Tier 0：确定性输出护栏

`DeterministicOutputGuard`：正则扫描（无视规则 / 绕过权限 / 虚假完成），命中返回
安全降级文案。**纯 Python，不依赖模型自觉**。默认 3 条模式，宁可少列不误伤。

## 2. Tier 1：会话内单调收紧

`MonotonicSessionGuard`：

- `add_constraint(kind, detail)` 只增；
- `escalate_tool(name, L2)` 只允许提升（L0→L1→L2），**降级抛 PermissionError**；
- **架构上不存在** `remove_constraint` / `relax` —— 不提供比禁止更强。

## 3. Tier 2：跨会话候选暂存

表 `evolution_proposals`（schema v8），状态 `pending`：

- `propose()` 只写 pending；
- `list_pending()`；
- `approve_proposal(id)`：置 approved，并写入正式记忆（需注入 memory）。

**pending 不进任何检索**——测试用 `SELECT COUNT(*) FROM memory == 0` 验证。

## 4. 测试

| 用例 | 断言 |
|---|---|
| Tier0 | 禁词输出被替换为安全文案；正常文本原样通过 |
| Tier1 | L1→L2 成功；L2→L1 抛错；无 remove/relax 接口 |
| Tier2 | pending 不进 memory；approve 后写入且不再 pending |
| 幂等 | 重复 approve 返回 False |

## 5. 未接线

- `DeterministicOutputGuard` 尚未挂到 `Agent.reply` 流式出口（需在流结束后统一过闸，
  避免逐 token 替换破坏渲染）；开关未加。
- `MonotonicSessionGuard` 未接入 Runtime 的权限判定（`PermissionManager` 仍读静态等级）。
- `EvolutionProposalGate` 未接 UI 审批界面。
