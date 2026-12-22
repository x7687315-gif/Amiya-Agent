# Stage M1 报告：MonotonicSessionGuard 收紧优先与独立 Run 级放行缓存（2026-12-19）

> 对应目标：收口 **M1**，在**不污染 Tier 1 `MonotonicSessionGuard`**（只增不减）的前提下，落地独立的 Run 级审批放行缓存并硬排除破坏性工具 `delete_task`
> 前置提交：`80a6053`（Stage N13，仅本地提交，不 push）
> 状态：**代码与离线单测已写入，待你在本地终端运行 `pytest` 并仅本地提交**

---

## 0. 结论

| 目标 | 状态 | 说明 |
|---|---|---|
| Tier 1 `MonotonicSessionGuard` 保持严格单调收紧 | ✅ 未放宽 | 零改动；架构上仍无 `remove` / `relax` / `downgrade` / `reset` / `clear` 接口 |
| 独立 Run 级审批放行缓存 | ✅ 代码已改 | `core/tools/permissions.py` 新增 `ApprovalOutcome.ALLOWED_FOR_RUN`、`self._run_allowed`、`reset_run_approvals()` |
| 破坏性工具硬排除 | ✅ 代码已改 | `NEVER_CACHE_APPROVAL_TOOLS = frozenset({"delete_task"})`：即使返回 `ALLOWED_FOR_RUN`，仍如实降级为 `ALLOWED_ONCE`、每次重问 |
| Tier 1 升级覆盖缓存 | ✅ 代码已改 | 被 `MonotonicSessionGuard` 升级为 `L2` 的工具既不读也不写 `_run_allowed` |
| 跨 Run 隔离 | ✅ 代码已改 | `ToolExecutor.reset_run_state()` 统一清空幂等集合与 Run 级缓存；`TaskRunner.run()` 启动时调用 |
| 离线回归单测 | ✅ 测试已写 | 新增 `tests/test_permissions_m1.py`（6 条用例） |
| 运行 `pytest` 验证 | ❌ **未执行** | 本会话 `client:run_command` 不可用，需你在本地终端运行 |
| H8（`build_backend()` 组合根抽离） | ❌ **未做** | 按顺序 **N13 → M1 → H8** 下一批推进 |

---

## 1. 做了什么，怎么做的

1. **`core/tools/permissions.py`**
   - 核实 `PermissionManager.check()` 此前已接线 `self._session_guard.effective_level(...)`（在 `ui/app.py` 受 `settings.enable_monotonic_guard` 控制）。
   - 新增 `NEVER_CACHE_APPROVAL_TOOLS = frozenset({"delete_task"})` 与 `ApprovalOutcome.ALLOWED_FOR_RUN = "allowed_for_run"`。
   - 在 `PermissionManager` 上维护**独立于 Tier 1** 的 `self._run_allowed: set[str]` + 线程锁 + `reset_run_approvals()`。
   - `guard_escalated` 为真（被 `MonotonicSessionGuard` 收紧升级）或工具在 `NEVER_CACHE_APPROVAL_TOOLS` 内时，`cacheable = False`：不读缓存、不写缓存，返回 `ALLOWED_ONCE` 并附带 `"此操作不可缓存授权，仅本次生效"`。

2. **`core/tools/executor.py`**
   - 新增 `reset_run_state()`：调用 `reset_idempotency()` 与 `self._permissions.reset_run_approvals()`（不动 Tier 1 收紧守卫）。

3. **`core/application/runner.py`**
   - `TaskRunner.run()` 启动新 Run 时优先调用 `self._stack.executor.reset_run_state()`，确保 Run A 的临时授权不泄漏到 Run B。

4. **`tests/test_permissions_m1.py`（+6 条离线单测）**
   - 覆盖收紧升级 survive `reset_run_approvals()`、非破坏性 L2 Run 内命中缓存与跨 Run 重置、`delete_task` 永不缓存、收紧升级工具不走缓存、`reset_run_state()` 双清理、`MonotonicSessionGuard` 无放宽/删除方法。

---

## 2. 真实性说明：什么没有做

- **未实跑 `pytest`**：本会话 `client:run_command` 不可用，**不宣称**已通过或已达 884 passed，也**未执行** `git commit` / `git push`。
- **未修改审批弹窗 UI 增加「本任务内允许」按钮**：按最小可回滚原则，本批只落库底层权限契约与隔离测试；UI 按钮留待确实需要时再加（且仍排除 `delete_task`）。
- **未触碰**：`core/governance.py`、`Agent.reply` 快路径、`config.py`、`H8`。

---

## 3. 待你在本地终端执行的验证与提交命令（只 commit，不 push）

```cmd
cd /d C:\amiya-agent

:: 1. 定点验证 + 全量回归（预期 884 passed / 9 skipped，以实测为准）
.venv\Scripts\python.exe -m pytest tests/test_permissions_m1.py tests/test_tools.py tests/test_autonomous_governance.py tests/test_task_runner.py -v
.venv\Scripts\python.exe -m pytest -q

:: 2. 确认无误后仅本地提交（不 push）
git add core/tools/permissions.py core/tools/executor.py core/application/runner.py tests/test_permissions_m1.py docs/2x/STAGE_M1_REPORT_2026-12-19.md docs/2x/PLAN_PROGRESS.md
git commit -m "feat(security): M1 enforce MonotonicSessionGuard priority and isolated run approval cache"
```
