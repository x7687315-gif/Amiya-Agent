# Phase 0 阶段报告：N22 联网追问动态上下文修复与工作区收口准备（2026-12-19）

> 对应技术债：**N22**（联网研究追问 `continued` 分支未携带 `ctx.user_prefix` 动态上下文）
> 状态：**代码与测试已写入，待你在本地终端运行 `pytest` 验证并分笔提交**（本会话终端命令工具故障，未实际执行测试与 git 命令，详见 §3）

---

## 0. 结论

| 目标 | 状态 | 说明 |
|---|---|---|
| 核实 Stage C.5 既有改动现状 | ✅ 已核实（只读） | `core/agent.py:428-503` 已具备 `_with_user_prefix` 并覆盖 `begin_task` 三个返回点；`PLAN_PROGRESS.md` 记录 Stage C.5 基线为 851 passed / 9 skipped（未提交） |
| 修复 N22（联网追问丢失动态上下文） | ✅ 代码已改 | `core/application/research.py` `_prepare()` 的 `continued` 分支拼入 `ctx.user_prefix` |
| 补充 N22 回归单测 | ✅ 测试已写 | `tests/test_research_session.py` 新增 3 条用例（含防历史污染断言） |
| 运行 `pytest` 验证全量与新增用例 | ❌ **未执行** | 本会话 `client:run_command` 两次报错，无法运行终端命令，需本地验证 |
| 核对 `git status` 与分笔提交 | ❌ **未执行** | 同上，需你在本地终端执行 |

---

## 1. 做了什么

1. **修复 `core/application/research.py`（N22）**
   - 位置：`ResearchRunner._prepare()`（约第 258-267 行）的 `continued` 分支。
   - 根因：在 `PROMPT_PREFIX_FREEZE=1`（默认开启）时，时间、情绪、检索到的记忆与知识被挪出 `system_prompt`，放在 `ctx.user_prefix`。首次联网及 `restarted` / `blocked` 分支返回 `ctx.messages`（已在 Stage C.5 的 `Agent.begin_task` 中经 `_with_user_prefix` 拼接），但 `continued` 分支直接构造了 `{"role": "user", "content": user_text}`，导致追问时丢失动态上下文。
   - 改法：仅在发给 LLM 的 `history[-1]["content"]` 前拼接 `ctx.user_prefix`（通过 `getattr(ctx, "user_prefix", "") or ""` 读取，兼容无该字段的测试替身）；`_save_turn()` 仍传入原始 `user_text`，避免把动态上下文重复固化到 `research_session` 历史记录中。

2. **新增 `tests/test_research_session.py` 回归测试（3 条）**
   - `_PrefixAgent`：模拟带 `user_prefix` 的 `AssembledContext`。
   - `test_continued_turn_includes_user_prefix`：验证追问时 `sent[0]`（上一轮用户原话）保持纯净、`sent[1]` 保留 `server_tool_calls`、`sent[2]` 拼接了 `ctx.user_prefix`。
   - `test_continued_turn_does_not_persist_prefix_into_session_history`：验证落库的 `saved.last_user_text()` 仍为原始 `user_text`，无动态前缀污染。
   - `test_continued_turn_without_prefix_keeps_plain_user_text`：验证 `user_prefix` 为空时原样发送 `user_text`。

3. **同步进度文档**
   - 更新 `docs/2x/PLAN_PROGRESS.md`，新增 Phase 0 条目与变更记录，如实标注“待本地测试验证与提交”。

---

## 2. 改动文件清单与范围核对

| 文件 | 改动 | 范围边界 |
|---|---|---|
| `core/application/research.py` | `_prepare()` `continued` 分支 +3 / -1 行 | 未改 `RESEARCH_RULES`、未改 `_save_turn`、未改其他分支 |
| `tests/test_research_session.py` | 新增 `_PrefixAgent` 与 3 条单测 | 未修改既有测试与断言 |
| `docs/2x/PHASE_0_REPORT_2026-12-19.md` | 新建本阶段报告 | 文档 |
| `docs/2x/PLAN_PROGRESS.md` | 同步 Phase 0 行与变更记录 | 文档 |

**明确未触碰**：`core/agent.py`（快路径 `Agent.reply` 与 `begin_task` 零改动）、`core/prompt_builder.py`、`core/context.py`、`core/governance.py`、`core/application/router.py`、`config/persona/`、`ui/`。

---

## 3. 真实性说明：什么没有做

1. **未执行任何终端命令（`pytest` / `git`）**：
   本会话调用 `client:run_command` 两次（首次查目录与 git 日志，第二次仅查 `git status -s`）均被环境层拒绝并报错：
   `tool "client:run_command" failed: session.Run error: generic::invalid_argument: Unsupported any_proto_text type: type.googleapis.com/google.protobuf.Struct`
   因此：
   - **没有**跑过 `tests/test_research_session.py`；
   - **没有**跑过全量 `pytest -q`（因此**不宣称**当前通过数为 854 passed）；
   - **没有**实测验证快路径请求体 SHA-256；
   - **没有**检查 `git status` / `git diff`，也未执行任何 `git commit` 或 `git push`。
2. **未修复/未开启其他债务**：
   - 未触碰 **H2**（配对评测器，属 Stage D）、**N9**（关键词过宽，属 Stage D）、**N13**（确定性验收函数，属 Stage D）、**H4/H8/M1/M12/N11**（属 Stage E）、**M7**（跨会话历史恢复，属二期）。

---

## 4. 待你在本地终端执行的验收命令

```powershell
# 1. 定点验证 N22 回归
.venv\Scripts\python.exe -m pytest tests/test_research_session.py -v

# 2. 全量离线回归（预期 854 passed / 9 skipped，以实测为准）
.venv\Scripts\python.exe -m pytest -q

# 3. 查看未提交改动（含此前遗留的 Stage A / B+C / C.5 与本次 Phase 0）
git status -s
git diff core/application/research.py tests/test_research_session.py
```

验证全绿并完成本地分笔提交（Stage A → Stage B+C → Stage C.5 → Phase 0 N22）后，即可进入 **Stage D（修复 H2 配对评测器与无偏基线评测）**。
