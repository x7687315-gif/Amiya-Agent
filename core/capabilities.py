"""能力目录与任务契约：执行前的 L1 静态门控。

为什么需要：模型会答应"我帮你读 D 盘文件"，而系统根本没有文件读取能力。
等它尝试、失败、再道歉，是最差体验；正确做法是**在执行前**用确定性代码判定
"这事能不能做"，做不到就直接给出诚实拒绝（报告 §2.2 L1）。
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict, Iterable, List, Tuple

# 工具名 → 能力名（内置工具的固定映射；新增工具必须在此登记）
TOOL_CAPABILITY = {
    "get_time": "time.read",
    "calculate": "calc.basic",
    "create_task": "task.create",
    "list_tasks": "task.list",
    "update_task": "task.update",
    "cancel_task": "task.cancel",
}


@dataclass(frozen=True)
class Capability:
    name: str
    available: bool
    reason: str = ""


@dataclass(frozen=True)
class TaskContract:
    """一次任务的"事前承诺"：目标、必需能力、验收标准。"""

    goal: str
    required: Tuple[str, ...] = ()
    acceptance: str = ""
    metadata: Dict[str, str] = field(default_factory=dict)


def build_registry(tool_names: Iterable[str]) -> Dict[str, Capability]:
    """由真实注册的工具推导能力表；未登记的能力一律视为不可用。"""
    names = set(TOOL_CAPABILITY.get(t, t) for t in tool_names)
    known = set(TOOL_CAPABILITY.values())
    reg = {cap: Capability(cap, cap in names) for cap in known}
    for cap in names - known:  # 未在映射表里的工具，按原名视为可用
        reg[cap] = Capability(cap, True)
    return reg


def gate(contract: TaskContract, registry: Dict[str, Capability]) -> Tuple[bool, List[str]]:
    """返回 (是否放行, 缺失能力列表)。缺任何一个都不放行。"""
    missing = [c for c in contract.required
               if not registry.get(c, Capability(c, False)).available]
    return (not missing), missing


# ── 能力域（Stage 2）：把工具名聚合为可判定的域 ──
TOOL_DOMAIN = {
    "get_time": "readonly_time_calc",
    "calculate": "readonly_time_calc",
    "create_task": "task_crud",
    "list_tasks": "task_crud",
    "update_task": "task_crud",
    "cancel_task": "task_crud",
}
SUPPORTED_DOMAINS = {"readonly_time_calc", "task_crud", "reminder", "web_research"}
UNSUPPORTED_DOMAINS = {"gui_automation", "arbitrary_shell_exec", "system_registry_write"}


def domains_for_tools(tool_names) -> set:
    return {TOOL_DOMAIN.get(n, n) for n in tool_names}


def missing_domains(required, tool_names) -> list:
    """required 为 None/空表示没有显式诉求，不做拦截。"""
    if not required:
        return []
    have = domains_for_tools(tool_names) | {"reminder"}
    return sorted(set(required) - have)
