"""CalculatorTool（L0）：AST 白名单求值，绝不 eval/exec。

安全红线（TOOL_SYSTEM.md §5）：
- 只允许数字 / + - * / % // ** / 括号 / 一元正负 / 白名单 math 函数。
- 任何 Name / Call（白名单外）/ Attribute / 比较 / 布尔运算节点一律拒绝。
- 表达式 ≤200 字符、结果 |x|<1e15、幂指数 ≤100（防 CPU 炸弹）、除零明确报错。

幂运算的上限按**求值后**的底数与指数判定（2026-12-12，H9）：只检查 AST 字面量的话，
"指数不是字面量"的写法会全部绕过，而一条嵌套幂就能把整个进程冻住（见 _safe_pow）。

常量只认 int / float（bool 除外）：字符串 / 字节串 / 复数 / 布尔 / None 在节点白名单就拒绝
（2026-12-12，N7）。留到求值之后才拦的话，'a'*10**9 会先分配约 1GB 内存。
"""
from __future__ import annotations

import ast
import math
import operator

from ..base import PermissionLevel, ToolResult, ToolSpec

_MAX_EXPR = 200
_MAX_RESULT = 1e15
_MAX_POW = 100
# 单次幂运算结果的位宽上限（65536 bit ≈ 2 万位十进制）：远高于最终结果上限 1e15，
# 又能保证运算在毫秒级。只卡指数不够——每层指数都 ≤100 的嵌套幂同样能叠出巨数。
_MAX_POW_BITS = 1 << 16
_SAFE_FUNCS = {
    "abs": abs, "round": round,
    "sqrt": math.sqrt, "floor": math.floor, "ceil": math.ceil,
    "log": math.log, "log10": math.log10, "exp": math.exp,
    "sin": math.sin, "cos": math.cos, "tan": math.tan,
}

# 元组不在白名单（2026-12-12，N16）：(1,2)*N 会先真的做出 N 份元组，再被结果检查拒绝。
# 白名单函数没有一个接受元组，这个节点没有合法用途。
_ALLOWED_NODES = (
    ast.Expression, ast.BinOp, ast.UnaryOp, ast.Constant,
    ast.Add, ast.Sub, ast.Mult, ast.Div, ast.Mod, ast.FloorDiv, ast.Pow,
    ast.USub, ast.UAdd, ast.Call, ast.Name, ast.Load,
)


class _ExpressionLimit(Exception):
    """表达式超出安全上限（幂指数 / 结果规模）。由 execute 收敛为 invalid_args。"""


def _safe_pow(base, exp):
    """带硬上限的幂运算：先把底数与指数**算出来**，再决定能不能算。

    只检查 AST 字面量是不可靠的：9**9**9、2**(10*20)、(9**9)**9 的指数都不是字面量。
    而大整数幂在 C 层一次算完、期间不释放 GIL——一条表达式就能把整个进程冻住。
    """
    if not (isinstance(base, int) and base in (0, 1, -1)):
        # 整数 0 / ±1 作底数是常数时间，豁免；其余沿用"指数 ≤ 100"的既有约束
        if abs(exp) > _MAX_POW:
            raise _ExpressionLimit("幂指数超过 100")
        if isinstance(base, int) and isinstance(exp, int) and exp >= 0:
            # 只有「整数底数 + 非负整数指数」会产出超大整数；浮点幂恒为常数时间
            if exp * base.bit_length() > _MAX_POW_BITS:
                raise _ExpressionLimit("幂运算结果过大")
    return base ** exp


_UNARY_OPS = {ast.USub: operator.neg, ast.UAdd: operator.pos}
_BIN_OPS = {
    ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul,
    ast.Div: operator.truediv, ast.Mod: operator.mod,
    ast.FloorDiv: operator.floordiv, ast.Pow: _safe_pow,
}


def _evaluate(node):
    """在**已通过节点白名单**的 AST 上求值。不使用 eval：每一步求值都由这里的代码
    决定，所以幂运算的上限才能落在"求值时"而不是"语法检查时"。"""
    if isinstance(node, ast.Expression):
        return _evaluate(node.body)
    if isinstance(node, ast.Constant):
        return node.value
    if isinstance(node, ast.Name):
        func = _SAFE_FUNCS.get(node.id)
        if func is None:
            raise _ExpressionLimit(f"不允许的标识符：{node.id!r}")
        return func                    # 裸函数名：由 execute 的结果检查报"结果不是实数"
    if isinstance(node, ast.UnaryOp):
        return _UNARY_OPS[type(node.op)](_evaluate(node.operand))
    if isinstance(node, ast.BinOp):
        return _BIN_OPS[type(node.op)](_evaluate(node.left), _evaluate(node.right))
    if isinstance(node, ast.Call):
        func = _SAFE_FUNCS.get(node.func.id) if isinstance(node.func, ast.Name) else None
        if func is None:
            raise _ExpressionLimit("不允许的函数调用")
        operands = [_evaluate(item) for item in node.args]
        return func(*operands)
    if isinstance(node, ast.Tuple):
        return tuple(_evaluate(elt) for elt in node.elts)
    raise _ExpressionLimit(f"不支持的表达式：{type(node).__name__}")


class CalculatorTool:
    spec = ToolSpec(
        name="calculate",
        description="安全计算数学表达式，支持 + - * / % // ** 与 abs/round/sqrt/floor/ceil/log/exp/sin/cos/tan。不支持变量或函数调用（白名单外）。",
        parameters={
            "type": "object",
            "properties": {
                "expression": {"type": "string", "minLength": 1, "maxLength": _MAX_EXPR}
            },
            "required": ["expression"],
            "additionalProperties": False,
        },
        permission=PermissionLevel.L0,
        timeout_s=5.0,
    )

    def execute(self, args: dict, *, cancel=None) -> ToolResult:
        expr = args.get("expression") or ""
        if not isinstance(expr, str) or len(expr) > _MAX_EXPR:
            return ToolResult.fail("invalid_args", "表达式非法或超过 200 字符")
        try:
            tree = ast.parse(expr, mode="eval")
        except SyntaxError:
            return ToolResult.fail("invalid_args", "表达式语法错误")
        # 1. 节点白名单
        for node in ast.walk(tree):
            if isinstance(node, ast.Name):
                if node.id not in _SAFE_FUNCS:
                    return ToolResult.fail("invalid_args", f"不允许的标识符：{node.id!r}")
            elif isinstance(node, ast.Call):
                if not isinstance(node.func, ast.Name) or node.func.id not in _SAFE_FUNCS:
                    return ToolResult.fail("invalid_args", "不允许的函数调用")
                if node.keywords:
                    return ToolResult.fail("invalid_args", "不支持关键字参数")
            elif isinstance(node, ast.Constant):
                # 常量只认 int / float。bool 是 int 的子类，但 True*3 之类的不是算式，一并排除。
                # 必须在求值**前**拦：'a'*10**9 会先真的分配约 1GB 内存，才轮到结果检查（N7）。
                if isinstance(node.value, bool) or not isinstance(node.value, (int, float)):
                    return ToolResult.fail("invalid_args",
                                           f"不允许的常量：{node.value!r}（只支持数字）")
            elif not isinstance(node, _ALLOWED_NODES):
                return ToolResult.fail("invalid_args",
                                       f"不允许的语法节点：{type(node).__name__}")
        # 2. 幂运算上限不在这里做静态判断：指数是不是字面量并不可靠，统一在求值时判定
        #    （见 _safe_pow）。
        try:
            value = _evaluate(tree)
        except _ExpressionLimit as exc:
            return ToolResult.fail("invalid_args", str(exc))
        except ZeroDivisionError:
            return ToolResult.fail("execution_error", "除数不能为零")
        except (ValueError, OverflowError) as exc:
            return ToolResult.fail("execution_error", f"计算错误：{exc}")
        except Exception as exc:  # noqa: BLE001
            return ToolResult.fail("execution_error", f"计算失败：{type(exc).__name__}")
        if isinstance(value, complex) or not isinstance(value, (int, float)):
            return ToolResult.fail("execution_error", "结果不是实数")
        if abs(value) >= _MAX_RESULT:
            return ToolResult.fail("execution_error", "结果绝对值超过 1e15")
        text = str(int(value)) if float(value).is_integer() else f"{value:.10g}"
        return ToolResult.success(text, data={"value": value})
