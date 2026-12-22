# Stage E 第二批报告：活态工作指示器接线、检索降级外显与退出清理 N11（2026-12-19）

> 对应目标：把 Stage E1 预留的 `PersonaStatusPanel.set_activity()` 接通真实运行态与检索状态，并收口 **N11**（`ToolExecutor.shutdown()` 接应用退出路径）
> 前置提交：`0b8355e`（Stage E1，仅本地提交，不 push）
> 状态：**代码与离线单测已写入，待你在本地终端运行 `pytest` 并仅本地提交**

---

## 0. 结论

| 目标 | 状态 | 说明 |
|---|---|---|
| 回填 Stage E1 提交号 | ✅ 完成 | `PLAN_PROGRESS.md` 已回填 `0b8355e` |
| 聊天阶段驱动活态状态位 | ✅ 代码已改 | `ui/app.py` `_on_phase()` 同步调用 `persona_status.set_activity()` |
| Runtime 事件流驱动活态状态位 | ✅ 代码已改 | `ui/app.py` `_handle_task_event()` → `_sync_activity_from_event()` 映射 `EventType` |
| 检索降级/失败外显 | ✅ 代码已改 | `ui/app.py` `_show_retrieval_trace()` 读取 `agent.last_retrieval_status` 区分无命中与 `degraded`/`failed` |
| 退出路径清理（N11） | ✅ 代码已改 | 新增幂等 `AmiyaApp.shutdown()`，挂接 `page.on_disconnect`，依次关闭 `ApprovalBridge`、`ToolExecutor.shutdown()`、`TaskScheduler` |
| 补充回归单测 | ✅ 测试已写 | `tests/test_ui_components.py` 新增 3 条用例 |
| 运行 `pytest` 验证全量与新增单测 | ❌ **未执行** | 本会话 `client:run_command` 故障，需你在本地终端运行 |
| 抽离 `build_backend()` 组合根（H8）、接 `MonotonicSessionGuard`（M1）、接 `N13` 验收函数 | ❌ **未做** | 保持单批改动小而可回滚，留待后续批次 |

---

## 1. 做了什么，怎么做的

1. **`ui/app.py`**
   - `run()` 开头通过 `try/except` 挂接 `page.on_disconnect = lambda _e: self.shutdown()`（兼容无此属性的测试替身）。
   - `_on_phase()`：`retrieving` → `正在检索记忆与知识…`（`active`）；`reasoning` → `正在思考…`（`active`）。
   - `_handle_task_event()` + 新增 `_sync_activity_from_event()`：将 `RUN_STARTED`、`THINKING_STARTED`、`TOOL_STARTED`、`APPROVAL_REQUIRED`、`TOOL_FAILED`、`RUN_FAILED`、`RUN_COMPLETED`、`RUN_CANCELLED` 实时投影到左栏状态条。
   - `_show_retrieval_trace()`：不再只依赖 `chat_area` 是否存在；先读 `agent.last_retrieval_status`，有 `failed` 置 `error`、有 `degraded` 置 `degraded` 并写明具体哪一路异常，全部正常则回到 `空闲`（`idle`）。
   - 新增幂等 `shutdown()` 方法：依次安全调用 `self._approval_bridge.close()`、`stack.executor.shutdown()`、`self._scheduler.stop()`。

2. **`tests/test_ui_components.py`（+3 条离线单测）**
   - `test_on_phase_and_retrieval_status_drive_activity_indicator`
   - `test_handle_task_event_updates_activity_indicator`
   - `test_app_shutdown_closes_bridge_executor_and_scheduler`

---

## 2. 真实性说明：什么没有做

- **未执行任何终端命令**：本会话 `client:run_command` 故障，**未实跑** `pytest`（不宣称当前已达 871 passed），也**未执行** `git commit` / `git push`。
- **未进行桌面端 GUI 手工冒烟**：未启动 `python main.py` 肉眼检查 Flet 窗口渲染与 `on_disconnect` 实际触发时机。
- **未触碰**：`H8`（`build_backend()` 抽离）、`M1`（`MonotonicSessionGuard` 接线）、`N13`（确定性验收函数）、`M7`（跨会话历史恢复）、`core/`、`config.py`。

---

## 3. 待你在本地终端执行的验证与提交命令（只 commit，不 push）

```cmd
cd /d C:\amiya-agent

:: 1. 定点验证 + 全量回归（预期 871 passed / 9 skipped，以实测为准）
.venv\Scripts\python.exe -m pytest tests/test_ui_components.py -v
.venv\Scripts\python.exe -m pytest -q

:: 2. 确认无误后仅本地提交（不 push）
git add ui/app.py tests/test_ui_components.py docs/2x/STAGE_E2_REPORT_2026-12-19.md docs/2x/PLAN_PROGRESS.md
git commit -m "feat(ui): Stage E2 wire live activity indicator, retrieval degraded status, and N11 shutdown"
```
