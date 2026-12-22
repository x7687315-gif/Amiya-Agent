"""能力目录与任务契约：执行前的 L1 静态门控。

为什么需要：模型会答应"我帮你读 D 盘文件"，而系统根本没有文件读取能力。
等它尝试、失败、再道歉，是最差体验；正确做法是**在执行前**用确定性代码判定
"这事能不能做"，做不到就直接给出诚实拒绝（报告 §2.2 L1）。
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict, Iterable, List, Tuple

# 内置工具名 → 它提供的能力（一个工具可以覆盖多项能力）。
# 键必须与 core/application/facade.py 实际注册的内置工具名一致——
# tests/test_capabilities_verification.py 有一致性守卫，改了工具名漏同步会立刻报错。
#
# 能力名是对外词表（显式契约、docs/2x/lab/eval_runner.py 的配对评测提示词都在用），
# 不要随手改：改词表等于改评测口径。
TOOL_CAPABILITY = {
    "get_time": ("time.read",),
    "calculate": ("calc.basic",),
    "manage_task": ("task.create", "task.list", "task.update"),  # create / list / update / complete
    "delete_task": ("task.cancel",),                              # 状态置 cancelled，不物理删
}
KNOWN_CAPABILITIES = frozenset(c for caps in TOOL_CAPABILITY.values() for c in caps)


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
    """由真实注册的工具推导能力表；未登记的能力一律视为不可用。

    除了能力名，也给出**能力域**条目（readonly_time_calc / task_crud / …）：
    自由文本推断（router.infer_capabilities）产出的就是能力域名，并且直接被当作
    契约的 required 交给 gate()。两张词表若在这里会合不上，推断路径会被整体误拦。
    """
    names = set(tool_names)
    provided = {cap for t in names for cap in TOOL_CAPABILITY.get(t, (t,))}
    reg = {cap: Capability(cap, cap in provided) for cap in KNOWN_CAPABILITIES}
    for cap in provided - KNOWN_CAPABILITIES:  # 未在映射表里的工具，按原名视为可用
        reg[cap] = Capability(cap, True)
    have_domains = domains_for_tools(names) | _ALWAYS_AVAILABLE_DOMAINS
    for dom in SUPPORTED_DOMAINS:
        reg[dom] = Capability(dom, dom in have_domains)
    return reg


def gate(contract: TaskContract, registry: Dict[str, Capability]) -> Tuple[bool, List[str]]:
    """返回 (是否放行, 缺失能力列表)。缺任何一个都不放行。"""
    missing = [c for c in contract.required
               if not registry.get(c, Capability(c, False)).available]
    return (not missing), missing


# ── 能力域（Stage 2）：把工具名聚合为可判定的域 ──
# 键同样必须与 facade 实际注册的内置工具名一致（一致性守卫同上）。
TOOL_DOMAIN = {
    "get_time": "readonly_time_calc",
    "calculate": "readonly_time_calc",
    "manage_task": "task_crud",
    "delete_task": "task_crud",
}
SUPPORTED_DOMAINS = {"readonly_time_calc", "task_crud", "reminder", "web_research"}
UNSUPPORTED_DOMAINS = {"gui_automation", "arbitrary_shell_exec", "system_registry_write"}
# 不依赖任何工具、系统天然具备的域（到期提醒由 Scheduler 在本地完成）
_ALWAYS_AVAILABLE_DOMAINS = frozenset({"reminder"})


def domains_for_tools(tool_names) -> set:
    return {TOOL_DOMAIN.get(n, n) for n in tool_names}


def missing_domains(required, tool_names) -> list:
    """required 为 None/空表示没有显式诉求，不做拦截。"""
    if not required:
        return []
    have = domains_for_tools(tool_names) | _ALWAYS_AVAILABLE_DOMAINS
    return sorted(set(required) - have)
