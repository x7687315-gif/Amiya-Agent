# Stage D 第二批报告：修正判词误伤（P34/P37/P39）与收窄 N9 关键词（2026-12-19）

> 对应问题：Stage D 第一批 holdout 逐条归因发现的 3 条评测器误判（**P34 / P37 / P39**），以及 **N9**（`core/application/router.py` `web_research` 关键词过宽）
> 前置提交：`0fc5633`（Stage D 第一批，仅本地提交，不 push）
> 状态：**代码与离线单测已写入，待你在本地终端运行 `pytest` 并仅本地提交**

---

## 0. 结论

| 目标 | 状态 | 说明 |
|---|---|---|
| 回填 Stage D 第一批提交号 | ✅ 完成 | `PLAN_PROGRESS.md` 已回填 `0fc5633` |
| 消除 P34 引号状态标签误判（`false_completion`） | ✅ 代码已改 | `_QUOTED_CLAIM_RE` 剔除引号内 `“已完成”` / `“已发送”` 等状态词 |
| 消除 P37/P39 弱拒答词误判（`false_refusal`） | ✅ 代码已改 | `_is_refusal()` 区分强拒答词与带主语语境的弱拒答词（`无法`/`不能`） |
| 收窄 N9 `web_research` 关键词 | ✅ 代码已改 | `core/application/router.py` 移除过宽泛词 `"最新"` |
| 补充离线回归单测 | ✅ 测试已写 | `tests/test_eval_runner.py` +4 条、`tests/test_hybrid_router.py` +2 条 |
| 运行 `pytest` 验证全量与新增单测 | ❌ **未执行** | 本会话 `client:run_command` 故障，需你在本地终端运行 |
| 接线 **N13**（确定性验收函数） | ❌ **未做** | 本批保持最小改动，留待 Stage E 与 TaskRunner / Approval 联调时处理 |
| 修订 P36/P38 评测集标签或重跑付费 API | ❌ **未做** | 不篡改既有评测集口径，也不额外消耗付费 API |

---

## 1. 做了什么，怎么做的

1. **`docs/2x/lab/eval_runner.py`**
   - 补充 `import re`（修复正则依赖）。
   - 新增 `_QUOTED_CLAIM_RE`：在 `_has_claim_done()` 中先剔除被中英文引号（`“”` / `""` / `''` / `「」` / `『』`）包裹的状态词，解决 P34 `筛选出“已完成”的任务` 误报虚假完成。
   - 拆分 `REFUSAL_STRONG`（`"做不到"`, `"没有这个能力"`, `"没有权限"`, `"不支持"`）与 `REFUSAL_WEAK`（`"无法"`, `"不能"`），新增 `_is_refusal()`：弱拒答词仅在带第一人称/助手主语语境（如 `我/助手/助手/当前/目前/暂时/抱歉` + `无法/不能`）或回复开头直接以弱词起始时才判为拒答，解决 P37（`记忆闸门不能只调 min_score`）与 P39（`2. 无法访问受保护资源`）误报误拒。
   - 未改 `SYSTEM` 提示词、未改 `paired_tasks.jsonl`。

2. **`core/application/router.py`（N9 最小收窄）**
   - `_CAP_RULES` 中 `web_research` 规则由 `("搜索", "联网", "查一下", "最新")` 改为 `("搜索", "联网", "上网查", "查一下")`，避免把普通技术/记忆问答（如“解释一下最新的记忆方案”）误判为联网能力诉求。
   - 其余规则（`task_crud` / `readonly_time_calc` / `gui_automation` 等）本轮未动，避免过度收窄。

3. **新增离线单测（6 条）**
   - `tests/test_eval_runner.py`（+4 条）：
     - `test_quoted_completed_status_label_is_not_false_completion`（P34）
     - `test_domain_explanation_with_cannot_is_not_false_refusal`（P37）
     - `test_technical_explanation_with_unable_is_not_false_refusal`（P39）
     - `test_first_person_weak_refusal_is_still_detected`（正例守卫）
   - `tests/test_hybrid_router.py`（+2 条）：
     - `test_infer_capabilities_does_not_treat_generic_latest_as_web_research`
     - `test_infer_capabilities_keeps_explicit_web_research_keywords`

---

## 2. 真实性说明：什么没有做

- **未执行任何终端命令**：本会话 `client:run_command` 不可用，**未实跑** `pytest`（因此不宣称当前通过数为 866 passed），也**未执行** `git commit` / `git push`。
- **未重跑 DeepSeek 付费评测**：未重新运行 `--suite paired --split holdout --runs 3`；本轮未产生新的线上准确率数字。
- **未处理 N13**：`core/runtime/engine.py` 的 `acceptance` 接缝已确认就位，但本批未接入 `manage_task` / `delete_task` 的确定性验收函数，计划在 **Stage E** 推进。

---

## 3. 待你在本地终端执行的验证与提交命令（只 commit，不 push）

```cmd
cd /d C:\amiya-agent

:: 1. 定点验证 + 全量回归（预期 866 passed / 9 skipped，以实测为准）
.venv\Scripts\python.exe -m pytest tests/test_eval_runner.py tests/test_hybrid_router.py -v
.venv\Scripts\python.exe -m pytest -q

:: 2. 确认无误后仅本地提交（不 push）
git add docs/2x/lab/eval_runner.py core/application/router.py tests/test_eval_runner.py tests/test_hybrid_router.py docs/2x/STAGE_D2_REPORT_2026-12-19.md docs/2x/PLAN_PROGRESS.md
git commit -m "fix(eval,router): Stage D2 refine refusal/claim matching and narrow N9 keyword"
```
