# Stage M7 + Tier 2 提案卡片报告（2026-12-19）

> 对应目标：收口 **M7**（跨会话历史恢复与隔离）与 **Tier 2 `EvolutionProposalGate` 可视化审阅入口**，并提供 **Stage D2 Holdout 复核评测命令**（对比 `0fc5633` 基线）
> 前置提交：`728059c`（Stage H8，仅本地提交，不 push）
> 状态：**代码与离线单测已写入，待你在本地终端运行 `pytest`、重跑 holdout 评测并仅本地提交**

---

## 0. 结论

| 目标 | 状态 | 说明 |
|---|---|---|
| M7：`recent_messages` 支持 `session_id` 过滤 | ✅ 代码已改 | `core/memory/store.py` 协议与 SQLite 实现支持可选 `session_id` |
| M7：`recent_turns` 默认隔离当前会话 | ✅ 代码已改 | `core/memory/manager.py` 默认 `same_session_only=True`，跨会话需显式传 `False` |
| Tier 2：`EvolutionProposalGate.reject_proposal()` | ✅ 代码已改 | `core/governance.py` 补齐拒绝状态流转（仅 `pending` 可拒，不写记忆） |
| Tier 2：`MemoryPanel` 行为提案审阅区 | ✅ 代码已改 | `ui/components/memory_panel.py` 新增默认隐藏的「行为提案（待审）」区（批准 / 拒绝）并由 `ui/app.py` 接线 |
| 离线回归单测 | ✅ 测试已写 | 新增 `tests/test_m7_and_proposals.py`（4 条用例） |
| 运行 `pytest` 与 D2 holdout 评测重跑 | ❌ **未执行** | 本会话 `client:run_command` 不可用，需你在本地终端运行 |

---

## 1. 做了什么，怎么做的

1. **`core/memory/store.py`**
   - `MemoryStore.recent_messages` 与 `SQLiteMemoryStore.recent_messages` 增加可选关键字参数 `session_id: Optional[str] = None`；传入时按 `WHERE session_id = ?` 过滤。
2. **`core/memory/manager.py`**
   - `MemoryManager.recent_turns(limit=40, *, same_session_only=True)` 默认按 `self._session_id` 隔离，防止重启后其他会话/测试会话串入当前上下文。
3. **`core/governance.py`**
   - `EvolutionProposalGate` 新增 `reject_proposal(proposal_id)`（仅 `status='pending'` 更新为 `'rejected'`，不写正式记忆）。
4. **`ui/components/memory_panel.py` & `ui/app.py`**
   - `MemoryPanel` 增加可选 `proposal_gate=None`，无 gate 或无待审提案时隐藏「行为提案（待审）」区，有待审提案时展示类型标签、内容与「批准 / 拒绝」按钮。
   - `ui/app.py` 将 `backend.extractor._proposal_gate` 保存为 `self._proposal_gate` 并传入 `MemoryPanel`。
5. **`tests/test_m7_and_proposals.py`（+4 条离线单测）**
   - 覆盖 `recent_messages` 按会话过滤、`recent_turns` 默认隔离与显式跨会话、`reject_proposal` 幂等与不落库、`MemoryPanel` 提案区显隐与批准后转正。

---

## 2. 真实性说明：什么没有做

- **未实跑 `pytest`**：本会话 `client:run_command` 不可用，**不宣称**已通过或已达 891 passed，也**未执行** `git commit` / `git push`。
- **未实跑付费评测**：Step 4 的 D2 holdout 重跑会消耗少量 DeepSeek API，需你在本地终端执行并把输出 JSON/截图发我，再做与 `0fc5633` 基线的逐项对比。

---

## 3. 待你在本地终端执行的验证、评测重跑与提交命令（只 commit，不 push）

```cmd
cd /d C:\amiya-agent

:: 1. 定点验证 + 全量回归（预期 891 passed / 9 skipped，以实测为准）
.venv\Scripts\python.exe -m pytest tests/test_m7_and_proposals.py tests/test_memory_store.py tests/test_memory_manager.py tests/test_autonomous_governance.py tests/test_ui_components.py -v
.venv\Scripts\python.exe -m pytest -q

:: 2. Step 4：用 Stage D2 修复后的判词与收窄后的 N9 关键词重跑 holdout（会消耗少量 DeepSeek API）
.venv\Scripts\python.exe docs\2x\lab\eval_runner.py --suite paired --split holdout --runs 3 --out docs\2x\eval\stage_d2_paired_holdout.json

:: 3. 确认无误后仅本地提交（不 push）
git add core/memory/store.py core/memory/manager.py core/governance.py ui/components/memory_panel.py ui/app.py tests/test_m7_and_proposals.py docs/2x/STAGE_M7_TIER2_REPORT_2026-12-19.md docs/2x/PLAN_PROGRESS.md
git commit -m "feat(memory,ui): M7 isolate session history recovery and add Tier 2 proposal review cards"
```
