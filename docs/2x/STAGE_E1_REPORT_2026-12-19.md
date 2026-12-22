# Stage E 第一批报告：修复审批弹窗生命周期（M12）与左栏假数据清零（H4）（2026-12-19）

> 对应技术债：**M12**（审批弹窗追加进 `page.overlay` 后不移除且缺 `on_dismiss`，关闭可能导致 worker 卡满 120s）、**H4**（左栏 `persona_status.py` 写死信赖度 70 与三条占位假记忆）
> 前置提交：`7e8c9d4`（Stage D 第二批，仅本地提交，不 push）
> 状态：**代码与离线单测已写入，待你在本地终端运行 `pytest` 并仅本地提交**

---

## 0. 结论

| 目标 | 状态 | 说明 |
|---|---|---|
| 回填 Stage D2 提交号 | ✅ 完成 | `PLAN_PROGRESS.md` 已回填 `7e8c9d4` |
| 修复 M12 审批弹窗泄漏与关闭假死 | ✅ 代码已改 | `ui/app.py` `_show_approval_dialog()` 增加 `page.overlay.remove(dialog)` 与 `on_dismiss` 立即拒绝 |
| 清理 H4 左栏假数据并留活态工作指示位 | ✅ 代码已改 | `ui/components/persona_status.py` 信赖度默认 `None`/`—`、最近记忆默认空态，新增 `set_activity()` |
| 补充回归单测 | ✅ 测试已写 | `tests/test_ui_components.py` 新增 2 条用例（H4 + M12） |
| 运行 `pytest` 验证全量与新增单测 | ❌ **未执行** | 本会话 `client:run_command` 故障，需你在本地终端运行 |
| 抽离 `build_backend()` 组合根（H8）、接 `shutdown()`（N11）、接 `MonotonicSessionGuard`（M1） | ❌ **未做** | 规划为 **Stage E 第二批**，保持单批改动可回滚 |

---

## 1. 做了什么，怎么做的

1. **`ui/app.py`（M12）**
   - `_decide()` 在 `dialog.open = False` 后增加 `if dialog in page.overlay: page.overlay.remove(dialog)`，防止反复审批泄漏 overlay 控件。
   - `ft.AlertDialog` 绑定 `on_dismiss=lambda _e: _decide(ApprovalOutcome.REJECTED)`：按 Esc 或点击遮罩关闭时立即唤醒 worker 并按拒绝处理，不再干等 120 秒超时。
   - 保持冷静技术风文案（`工具：{tool_name}`、参数 JSON、明确提示“仅本次有效，不会记住你的选择；关闭弹窗视同拒绝”），**不**加“总是允许”。

2. **`ui/components/persona_status.py`（H4 + 活态状态位接缝）**
   - 删除硬编码的 `self._trust = 70` 与三条占位记忆（`"用户完成了助手架构设计"` / `"正在调整作息"` / `"计划香港旅行"`）。
   - 未注入真实值前：`self._trust = None`、进度条 `0.0`、文案 `"—"`；`self._recent = []`、空态文案 `"暂无最近记忆"`。
   - 保留 `set_trust()` / `set_recent_memories()` / `set_companionship_minutes()` / `set_state()` 全部签名，完全兼容既有测试与后续真实数据源接入。
   - 在 `identity` 下方新增简洁的活态工作指示条与 `set_activity(label, level="idle")` 接口（支持 `idle` / `active` / `degraded` / `error`），供 **Stage E2** 直接接入 `EventBus` 与 `last_retrieval_status`。

3. **`tests/test_ui_components.py`（+2 条离线单测）**
   - `test_persona_status_panel_has_no_placeholder_fake_data`
   - `test_approval_dialog_cleans_overlay_and_rejects_on_dismiss`

---

## 2. 真实性说明：什么没有做

- **未执行任何终端命令**：本会话 `client:run_command` 故障，**未实跑** `pytest`（不宣称当前已达 868 passed），也**未执行** `git commit` / `git push`。
- **尚未把 `set_activity()` 接到 `ui/app.py` 的真实事件流**：本批只完成了 `PersonaStatusPanel` 控件与接缝（清掉假数据）；接入 `EventBus`、`agent_run_step` 与 `last_retrieval_status` 以及桌面端肉眼冒烟验证留待 **Stage E2**。
- **未触碰**：`core/`、`config.py`、`config/persona/`、`knowledge/`、`H8`、`N11`、`M1`、`N13`。

---

## 3. 待你在本地终端执行的验证与提交命令（只 commit，不 push）

```cmd
cd /d C:\amiya-agent

:: 1. 定点验证 + 全量回归（预期 868 passed / 9 skipped，以实测为准）
.venv\Scripts\python.exe -m pytest tests/test_ui_components.py -v
.venv\Scripts\python.exe -m pytest -q

:: 2. 确认无误后仅本地提交（不 push）
git add ui/app.py ui/components/persona_status.py tests/test_ui_components.py docs/2x/STAGE_E1_REPORT_2026-12-19.md docs/2x/PLAN_PROGRESS.md
git commit -m "fix(ui): Stage E1 fix M12 approval dialog cleanup and H4 fake placeholders"
```
