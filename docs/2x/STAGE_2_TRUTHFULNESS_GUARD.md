# 交接：Runtime 四道确定性真实性护栏

> 2026-11-30 · 完成 · 667 passed / 5 skipped（新增 4 条）
> 开关：`ENABLE_STRICT_TRUTHFULNESS_GUARD`（默认 False，关闭时行为零变化）

## 1. 四道护栏

| 道 | 位置 | 触发 | 处置 |
|---|---|---|---|
| 能力边界（预检） | `AgentRuntime.run` 循环前 | `required_caps - registered_caps ≠ ∅` | 不进入循环，`abstained_unsupported`，记录缺失能力 |
| 连续失败熔断 | 工具执行后 | 同签名连续 2 次 **或** 累计 3 次 | `abstained_blocked`，返回失败摘要 |
| 终局实证校验 | 无 tool_calls 收尾时 | 行动类任务 `successes == 0` 且不属 abstained/failed | 纠偏一次；仍宣称完成 → 确定性模板 |
| 能力清单 | `ToolRegistry` | 随时 | `get_registered_capabilities()` / `get_capability_manifest()` |

## 2. 能力域

- 已支持：`readonly_time_calc`、`task_crud`、`reminder`、`web_research`
- 显式不支持（黑名单）：`gui_automation`、`arbitrary_shell_exec`、`system_registry_write`

映射表在 `core/capabilities.py::TOOL_DOMAIN`，由工具名推导，不读配置。

## 3. 接口变化

```python
runtime.run(..., required_caps={"task_crud"}, strict_guard=True)
TaskRunner(..., strict_guard=settings.enable_strict_truthfulness_guard)
task_runner.run(text, contract=TaskContract(...))  # required → required_caps
```

## 4. 测试

| 用例 | 断言 |
|---|---|
| 缺失能力 | `abstained_unsupported`，LLM 与工具调用次数均为 0 |
| 连续 2 次失败 | `abstained_blocked`，执行 2 次后停止 |
| 0 成功却宣称完成 | 纠偏一次（LLM 共 2 次），仍违规则返回模板含"没有完成" |
| 开关关闭 | 原样返回模型回答，只调用 1 次 |

## 5. 已知偏差

1. **预检依赖调用方传 `required_caps`**：Router 尚未产出能力域，目前由 `TaskContract.required` 映射。
   没有契约的任务不做预检（避免误拦聊天）。
2. **累计 3 次失败**按"工具报错次数"计，不含模型侧 400。
3. 终局校验只识别关键词宣称（`CLAIM_DONE`），不判断语义——与 L5 一致，宁可少拦不误拦。
