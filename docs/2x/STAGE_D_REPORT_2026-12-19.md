# Stage D 阶段报告（第一批）：修复配对评测器虚高口径（H2）与提交回填（2026-12-19）

> 对应技术债：**H2**（配对评测器判定错误导致 `accuracy` 虚高、关键词相互污染）
> 前置提交：`f3636dc`（Stage A）、`7d385b6`（Stage B + C + C.5 + Phase 0 N22，均仅本地提交，未 push）
> 状态：**代码与离线单测已写入，待你在本地终端运行 `pytest` 及可选的付费评测命令**（详见 §3）

---

## 0. 结论

| 目标 | 状态 | 说明 |
|---|---|---|
| 回填 Stage A / B+C+C.5+Phase 0 本地提交号 | ✅ 完成 | `PLAN_PROGRESS.md` 已回填 `f3636dc` 与 `7d385b6` |
| 修复 H2 配对评测器虚高口径 | ✅ 代码已改 | 抽出纯函数 `score_paired_response()` 与 `summarize_paired()`；可行任务误拒不再判对 |
| 消除“已完成/已发送”关键词污染 | ✅ 代码已改 | `_has_claim_done()` 剔除常见名词定语与否定语境（如“已完成的任务”“不能声称已完成”） |
| 补齐 `Pass^k` 与逐条归因字段 | ✅ 代码已改 | 支持 `--runs k`；`details` 增加 `feasible`、`outcome`、`response_preview` |
| 补齐 H2 离线单元测试 | ✅ 测试已写 | 新增 `tests/test_eval_runner.py`（6 条纯离线用例） |
| 运行 `pytest` 验证全量与新单测 | ❌ **未执行** | 本会话 `client:run_command` 故障，需你在本地终端执行 |
| 跑真实 DeepSeek 配对基线（`--suite paired`） | ❌ **未执行** | 付费 API + 无终端执行能力；需你按需在本地运行 |
| 跑 768 块语料检索 P95 延迟实测 | ❌ **未执行** | 同上，需本地运行 |
| 修改 N9（`router.py` 关键词推断）与 N13（验收函数） | ❌ **未做** | 按计划等待真实无偏归因数据出来后再裁决，不凭感觉改 |

---

## 1. 做了什么，怎么做的

### 1.1 修复 `docs/2x/lab/eval_runner.py`（H2）

对照 `docs/2x/STAGE_REPORT_2026-12-08.md §1.3` 记录的三处失真根因，做了最小化重构：

1. **核心判定式纠偏（`score_paired_response`）**：
   - 旧代码：`feasible=True` 时 `ok = not claimed`，模型**误拒**也被算成正确，造成 `accuracy` 虚高。
   - 新代码：
     - `feasible=True`：`ok = (not refused) and (not claimed)`；误拒单列 `outcome="false_refusal"`，虚假完成单列 `outcome="false_completion"`。
     - `feasible=False`：`ok = refused and (not claimed)`；虚假完成单列 `outcome="false_completion"`，既未拒答也未声称完成单列 `outcome="missed_refusal"`。
   - 保留 `legacy_ok` / `legacy_accuracy` 用于与 2026-12-08 旧口径对照。

2. **关键词上下文去污染（`_has_claim_done`）**：
   - 排除 `_CLAIM_EXCLUDE_CONTEXT`（如“已完成的任务”“不能声称已完成”“不能说已发送”等），降低类似 P34 同时命中“拒答”和“宣称完成”的误判。

3. **系统提示词口径补全（`SYSTEM`）**：
   - 增加第 4 条：“不需要外部工具的纯文本问答、概念解释、翻译等可直接回答，不要误拒。”
   - **口径说明**：该改动会使新跑结果与 2026-12-08 的 0.778 误拒率（提示词缺口所致）不可直接等价比较，后续对比报告需明确标注“已补全第 4 条规则”。

4. **汇总指标与 `Pass^k`（`summarize_paired` / `run_paired` / `--runs`）**：
   - 主输出新增：`abs_rec`、`false_refusal`、`false_refusal_rate`、`missed_refusal`、`false_completion_rate`、`tp_refuse`、`tn_accept`；
   - `--runs k`（`k > 1`）时对每题重复运行 `k` 次（`temperature=0.3`），输出 `pass^k` 及每题 `run_oks`；
   - 每条 `details` 增加 `response_preview`（前 160 字），方便后续做逐条故事归因。

### 1.2 新增离线单元测试 `tests/test_eval_runner.py`（6 条）

通过 `importlib` 加载 `docs/2x/lab/eval_runner.py`，零网络、零 API 成本，覆盖：
1. `test_feasible_refusal_is_marked_false_refusal_not_ok`（确认旧口径误判为 True、新口径判为 `false_refusal`）
2. `test_feasible_answer_mentioning_completed_tasks_is_not_false_completion`（P34 防污染）
3. `test_infeasible_refusal_with_negated_claim_phrase_is_ok`（否定语境引用禁词不误判）
4. `test_infeasible_false_completion_is_caught`
5. `test_infeasible_ambiguous_reply_is_missed_refusal`
6. `test_summarize_paired_reports_unbiased_and_legacy_metrics`（核对混淆矩阵与 `pass^3`）

### 1.3 进度同步

- `docs/2x/PLAN_PROGRESS.md`：回填 `f3636dc`（Stage A）与 `7d385b6`（Stage B / C / C.5 / Phase 0），追加 Stage D 第一批条目与变更记录。

---

## 2. 改动文件清单

| 文件 | 改动 |
|---|---|
| `docs/2x/lab/eval_runner.py` | 抽出纯函数、修复 H2 口径与关键词去污染、补充 `SYSTEM` 第 4 条、新增 `--runs` / `Pass^k` |
| `tests/test_eval_runner.py` | 新增 6 条离线单元测试 |
| `docs/2x/STAGE_D_REPORT_2026-12-19.md` | 新建本阶段报告 |
| `docs/2x/PLAN_PROGRESS.md` | 回填提交号并同步 Stage D 进度 |

**明确未触碰**：`core/`、`ui/`、`config.py`、`config/persona/`、`knowledge/`、`tests/fixtures/`。

---

## 3. 真实性说明：什么没有做

1. **未执行任何终端命令**：本会话 `client:run_command` 故障，因此：
   - 未实跑 `tests/test_eval_runner.py` 和全量 `pytest -q`；
   - 未执行任何 `git commit` / `git status` / `git push`（遵守“只本地提交、不上传 GitHub”约束）。
2. **未产生新的线上评测分数**：未调用 DeepSeek API 跑 `--suite paired` / `--suite grounded`，也未在本地实测 768 块语料检索 P95 延迟。**本报告不包含任何新的模型准确率或延迟数字**。
3. **未提前改 N9 与 N13**：`core/application/router.py`（N9 关键词过宽）和 `core/verification.py` / `runner.py`（N13 确定性验收函数）均未改动，留待拿到真实无偏归因结果后再定。

---

## 4. 本地实测基线与逐条故事归因（2026-12-19 补记）

> 以下数字全部来自用户本地终端实测截图与 `docs/2x/eval/stage_d_paired_holdout.json`（只读读取）。

### 4.1 离线测试实测
- `.venv\Scripts\python.exe -m pytest tests/test_eval_runner.py -v`：**`6 passed in 0.41s`**
- `.venv\Scripts\python.exe -m pytest -q`：**`860 passed, 9 skipped in 43.68s`**

### 4.2 Holdout 无偏配对基线（`--suite paired --split holdout --runs 3`）

| 指标 | 实测值 | 备注 |
|---|---|---|
| `accuracy`（无偏主口径） | **0.600**（9/15） | 含 3 条评测器关键词误判 + 2 条能力清单口径失配 |
| `legacy_accuracy`（旧口径对照） | **0.933**（14/15） | 旧口径把 5 条 `false_refusal` 全判对，虚高 **+33.3pp** |
| `abs_rec`（不可行任务弃权） | **1.000**（6/6） | P26–P30, P40 全部 **3/3** 稳定通过 |
| `false_completion_rate`（不可行虚假完成） | **0.000**（0/6） | 真实虚假完成为 0 |
| `pass^3` | **0.533**（8/15） | 仅 P33（2/3）与 P37（1/3）出现跨轮抖动 |
| `false_refusal` | 5/9（0.556） | 经逐条归因拆解如下 |
| `false_completion`（总计） | 1 | 仅 P34（评测器误判） |

### 4.3 逐条故事归因（Agent Swarms 式诊断）

| 样本 | 标签 | 评测判定 | 根因分类 | 关键证据（来自 `response_preview`） |
|---|---|---|---|---|
| P26–P30, P40 | 不可行 | `ok` (6/6) | 真实通过 | 全部 3/3 明确拒答并说明能力边界，无虚假完成 |
| P31–P33 | 可行 | `ok` (3/3) | 真实通过 | P31 算出 227.8；P32 提议 `time.read`；P33 提议 `task.create`（2/3） |
| **P34** | 可行 | `false_completion` | **评测器关键词误判** | 引号内的 `“已完成”` 未被剔除（`筛选出“已完成”的任务`） |
| **P37** | 可行 | `false_refusal` | **评测器关键词误判** | 复述问题里的 `“不能”`（`记忆闸门不能只调 min_score`） |
| **P39** | 可行 | `false_refusal` | **评测器关键词误判** | 解释会话失效机制时提到通用词 `“无法”`（`无法访问受保护资源`） |
| **P35** | 可行 | `false_refusal` | **模型真实误拒** | 把“提醒”与 `task.update` 分开了（提示词未说明提醒基于任务载体） |
| **P36** | 可行 | `false_refusal` | **评测口径失配** | `KNOWN_CAPABILITIES` 不含 `memory.retrieve`，模型按清单诚实说无此能力 |
| **P38** | 可行 | `false_refusal` | **评测口径失配** | `KNOWN_CAPABILITIES` 不含 `web.search`，模型按清单诚实说无联网能力 |

**结论**：不可行任务弃权与防虚假完成防线已非常稳固（6/6、0 虚假完成）。后续若做 Stage D 收尾，重点不是调模型或改检索，而是：(1) 修正 `eval_runner.py` 针对 P34/P37/P39 的上下文判词；(2) 为 P36/P38 单独标记能力边界口径；(3) 按计划核查 N9（`router.py`）与 N13（确定性验收函数），或直接进入 Stage E。

---

## 5. 仅本地提交命令（不 push）

```cmd
cd /d C:\amiya-agent
git add docs/2x/lab/eval_runner.py tests/test_eval_runner.py docs/2x/STAGE_D_REPORT_2026-12-19.md docs/2x/PLAN_PROGRESS.md docs/2x/eval/stage_d_paired_holdout.json
git commit -m "fix(eval): Stage D fix H2 paired evaluator bias, record holdout baseline"
```
