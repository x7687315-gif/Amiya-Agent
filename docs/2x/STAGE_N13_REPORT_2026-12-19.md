# Stage N13 报告：任务确定性验收函数接线（2026-12-19）

> 对应目标：收口 **N13**，为 `manage_task` / `delete_task` 接通确定性验收函数，补齐 Stage B 预留的 `acceptance` 接缝
> 前置提交：`03cdee7`（Stage E2，仅本地提交，不 push）
> 状态：**代码与离线单测已写入，待你在本地终端运行 `pytest` 并仅本地提交**

---

## 0. 结论

| 目标 | 状态 | 说明 |
|---|---|---|
| `EvidenceLedger` 支持结构化 `data` | ✅ 代码已改 | `core/verification.py` 为 `Evidence` 与 `add()` 增加可选 `data: Optional[dict] = None` |
| `manage_task` / `delete_task` 返回结构化元数据 | ✅ 代码已改 | `core/tools/builtin/task_tool.py` 在 `ToolResult.data` 写入 `action` / `task_id` / `status`（不进模型请求体） |
| `AgentRuntime` 正确记录证据与保留 `None` 语义 | ✅ 代码已改 | `core/runtime/engine.py` 传入真实 `error_code/content` 与 `data`；`_acceptance_met()` 保留 `None` |
| `TaskRunner` 接入 `verify_task_ledger()` | ✅ 代码已改 | `core/application/runner.py` 新增纯函数并接入 `runtime.run(..., acceptance=...)` |
| 离线回归单测 | ✅ 测试已写 | 新增 `tests/test_task_acceptance.py`（7 条用例） |
| 运行 `pytest` 验证 | ❌ **未执行** | 本会话 `client:run_command` 不可用，需你在本地终端运行 |
| M1（`MonotonicSessionGuard` 接线）、H8（`build_backend()` 抽离） | ❌ **未做** | 按你指定的顺序 **N13 → M1 → H8** 后续逐批推进 |

---

## 1. 做了什么，怎么做的

1. **`core/verification.py`**
   - `Evidence` 新增可选字段 `data: Optional[dict] = None`（默认值保持完全向后兼容）。
   - `EvidenceLedger.add()` 新增可选参数 `data: Optional[dict] = None`。

2. **`core/tools/builtin/task_tool.py`**
   - `manage_task`：`create` 返回 `{"action": "create", "task_id": tid, "status": "open"}`；`list` 返回 `{"action": "list", "tasks": [...]}`；`update` 返回 `{"action": "update", "task_id": tid}`（若更新了 `status` 则附带 `"status"`）；`complete` 返回 `{"action": "complete", "task_id": tid, "status": "done"}`。
   - `delete_task`：返回 `{"action": "cancel", "task_id": tid, "status": "cancelled"}`。
   - `ToolResult.data` 契约上**不进模型**，快路径与任务路径发给模型的请求体字节不变。

3. **`core/runtime/engine.py`**
   - 记录工具证据时，修复此前 `getattr(result, "error", "")` 恒为空串的小缺陷，改为 `str(result.error_code or result.content or "")[:200]` 并透传 `result.data`。
   - `_acceptance_met()` 保留 `acceptance(ledger)` 返回的 `None`（区分“没有可自动校验的标准”与显式 `False`）。

4. **`core/application/runner.py`**
   - 新增模块级纯函数 `verify_task_ledger(repo, ledger) -> Optional[bool]`：
     - 无任何 `manage_task` / `delete_task` 调用 → `None`（维持 `completed_unverified`）。
     - 有写操作 → 按 `task_id` 取最后一次写入的预期状态，逐一回读 `repo.get(task_id)` 核验存在性与 `status`；缺少 `task_id`、记录不存在或状态不符 → `False`。
     - 仅含成功的 `list` 只读调用 → `True`。
     - 缺少结构化元数据的任务调用 → `None`（不冒充 `completed_verified`）。
   - `TaskRunner.run()` 在 `self._stack.tasks` 可用时传入该 `acceptance` 回调。

5. **`tests/test_task_acceptance.py`（+7 条离线单测）**
   - 覆盖 `create → complete` 连续写校验、`delete_task` 校验与篡改回退、缺失记录与缺失 `task_id`、无任务调用/缺元数据返回 `None`、纯 `list` 返回 `True`、无状态 `update` 校验存在性、`_acceptance_met` 保留 `None`。

---

## 2. 真实性说明：什么没有做

- **未实跑 `pytest`**：本会话 `client:run_command` 不可用，**不宣称**已通过或已达 878 passed，也**未执行** `git commit` / `git push`。
- **未触碰**：`M1`、`H8`、`Agent.reply` 快路径、`config.py`。

---

## 3. 待你在本地终端执行的验证与提交命令（只 commit，不 push）

```cmd
cd /d C:\amiya-agent

:: 1. 定点验证 + 全量回归（预期 878 passed / 9 skipped，以实测为准）
.venv\Scripts\python.exe -m pytest tests/test_task_acceptance.py tests/test_task_runner.py tests/test_runtime.py tests/test_tools_builtin.py -v
.venv\Scripts\python.exe -m pytest -q

:: 2. 确认无误后仅本地提交（不 push）
git add core/verification.py core/tools/builtin/task_tool.py core/runtime/engine.py core/application/runner.py tests/test_task_acceptance.py docs/2x/STAGE_N13_REPORT_2026-12-19.md docs/2x/PLAN_PROGRESS.md
git commit -m "feat(runtime): N13 wire deterministic task acceptance verification"
```
