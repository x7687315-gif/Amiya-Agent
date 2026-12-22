# Stage H8 报告：抽离无界面组合根 `build_backend()`（2026-12-19）

> 对应目标：收口 **H8**，将 `ui/app.py` 中 240+ 行的后端装配逻辑抽离到 `core/application/bootstrap.py`，彻底落实 `ui → application → agent/runtime → tools → storage` 单向依赖
> 前置提交：`2cc01ca`（Stage M1，仅本地提交，不 push）
> 状态：**代码与离线单测已写入，待你在本地终端运行 `pytest` 并仅本地提交**

---

## 0. 结论

| 目标 | 状态 | 说明 |
|---|---|---|
| 新增无界面组合根 `build_backend()` | ✅ 代码已写 | 新建 `core/application/bootstrap.py`（`BackendBundle` + `build_backend()`），零 Flet / UI 导入 |
| 导出组合根接口 | ✅ 代码已改 | `core/application/__init__.py` 导出 `BackendBundle`、`build_backend` |
| `ui/app.py` 瘦身委托 | ✅ 代码已改 | 删除约 220 行重复装配代码，改为调用 `build_backend()`；皮肤初始化、`TaskPanel`、`shutdown()` 原样保留 |
| 离线回归单测 | ✅ 测试已写 | 新增 `tests/test_bootstrap_backend.py`（3 条用例） |
| 运行 `pytest` 验证 | ❌ **未执行** | 本会话 `client:run_command` 不可用，需你在本地终端运行 |
| 桌面端 GUI 手工冒烟 | ❌ **未做** | 需你在本地启动 `python main.py` 肉眼确认 |

---

## 1. 做了什么，怎么做的

1. **`core/application/bootstrap.py`**
   - 定义 `BackendBundle` dataclass（承载 `memory` / `knowledge` / `health_checks` / `llm` / `research_llm` / `extractor` / `skills` / `agent` / `research_runner` / `runtime_stack` / `approval_bridge` / `task_runner` / `monotonic_guard` / `scheduler`）。
   - 定义 `build_backend(settings, persona, *, on_phase=None, on_retrieval=None, on_reply_complete=None, request_approval=None, on_task_due=None) -> BackendBundle`：
     - 与原 `ui/app.py` 装配顺序、默认开关、降级策略完全等价。
     - 只装配、不启动后台线程（调度器、TTS 探活、检索自检仍由调用方控制）。
     - 无任何 `flet` 或 `ui.*` 导入，后续 CLI / 评测 / 自动化测试可直接复用。

2. **`core/application/__init__.py`**
   - 导出 `BackendBundle` 与 `build_backend`。

3. **`ui/app.py`**
   - `run()` 中的后端装配块替换为单次 `build_backend(...)` 调用，并把 `backend.*` 绑定回既有实例属性，保证其余方法与测试替身零破坏。
   - 移除 `ApprovalBridge`、`TaskRunner`、`build_runtime_stack`、`build_task_llm` 等不再直接使用的导入。

4. **`tests/test_bootstrap_backend.py`（+3 条离线单测）**
   - `test_build_backend_headless_minimal_returns_bundle`
   - `test_build_backend_module_does_not_import_flet`
   - `test_build_backend_wires_runtime_and_monotonic_guard_with_memory`

---

## 2. 真实性说明：什么没有做

- **未实跑 `pytest`**：本会话 `client:run_command` 不可用，**不宣称**已通过或已达 887 passed，也**未执行** `git commit` / `git push`。
- **未做桌面端 GUI 手工冒烟**。
- **未改动**：`core/agent.py`、`Agent.reply` 快路径、`config.py`、各工具与权限实现。

---

## 3. 待你在本地终端执行的验证与提交命令（只 commit，不 push）

```cmd
cd /d C:\amiya-agent

:: 1. 定点验证 + 全量回归（预期 887 passed / 9 skipped，以实测为准）
.venv\Scripts\python.exe -m pytest tests/test_bootstrap_backend.py tests/test_ui_components.py tests/test_task_runner.py tests/test_hybrid_router.py -v
.venv\Scripts\python.exe -m pytest -q

:: 2. 确认无误后仅本地提交（不 push）
git add core/application/bootstrap.py core/application/__init__.py ui/app.py tests/test_bootstrap_backend.py docs/2x/STAGE_H8_REPORT_2026-12-19.md docs/2x/PLAN_PROGRESS.md
git commit -m "refactor(app): H8 extract headless build_backend composition root from ui/app.py"
```
