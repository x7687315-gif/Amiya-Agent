"""ToolRegistry：注册 / 发现 / 白名单导出。

借鉴 harness（docs/41）：register 返回 disposer（为 Phase 6 MCP 动态卸载铺路）；
白名单导出只给模型 name/description/parameters（execute/permission/timeout 不外泄）。
"""
from __future__ import annotations

import threading
from typing import Callable, Dict, List, Optional

from .base import Tool, ToolSpec


class ToolRegistry:
    """线程安全的工具注册表。首版内置工具启动时静态注册。"""

    def __init__(self) -> None:
        self._tools: Dict[str, Tool] = {}
        self._lock = threading.RLock()

    def register(self, tool: Tool) -> Callable[[], None]:
        """注册工具，返回 disposer（调用后从注册表移除）。重复 name 拒绝。"""
        spec: ToolSpec = tool.spec
        with self._lock:
            if spec.name in self._tools:
                raise ValueError(f"工具已注册: {spec.name!r}")
            self._tools[spec.name] = tool

        def dispose() -> None:
            with self._lock:
                self._tools.pop(spec.name, None)

        return dispose

    def lookup(self, name: str) -> Optional[Tool]:
        with self._lock:
            return self._tools.get(name)

    def schemas(self) -> List[dict]:
        """白名单导出：只含 name/description/parameters（模型可见的安全面）。"""
        with self._lock:
            return [t.spec.white_listed_schema() for t in sorted(
                self._tools.values(), key=lambda x: x.spec.name)]

    def get_registered_capabilities(self) -> set:
        """当前 Runtime 真实注册的能力域（由工具名推导，不读配置）。"""
        from core.capabilities import domains_for_tools
        return domains_for_tools(self.names())

    def get_capability_manifest(self) -> str:
        """一行式能力清单，供提示词与观测使用。"""
        from core.capabilities import SUPPORTED_DOMAINS, UNSUPPORTED_DOMAINS
        have = sorted(self.get_registered_capabilities())
        return (f"supported={have}; declared={sorted(SUPPORTED_DOMAINS)}; "
                f"unsupported={sorted(UNSUPPORTED_DOMAINS)}")

    def names(self) -> List[str]:
        with self._lock:
            return sorted(self._tools)

    def __len__(self) -> int:
        with self._lock:
            return len(self._tools)
