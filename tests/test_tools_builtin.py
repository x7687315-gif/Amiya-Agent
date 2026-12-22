"""Phase 2B 测试：三内置工具 + TaskRepository + schema v4 迁移。"""
import json
import os
import sqlite3
import subprocess
import sys
import time
from concurrent.futures import Future
from pathlib import Path

import pytest

from core.memory.store import SCHEMA_VERSION, SQLiteMemoryStore
from core.tasks.repository import TaskRepository
from core.tools import ToolExecutor, ToolRegistry
from core.tools.builtin import CalculatorTool, TaskDeleteTool, TaskTool, TimeTool


# ---------- schema v4 迁移 ----------

def test_schema_version_is_8():
    # v4 行动三表；v5 提醒水位；v6 研究会话；v7 LLM 可观测字段
    assert SCHEMA_VERSION == 8


def test_fresh_db_has_v4_tables(tmp_path):
    store = SQLiteMemoryStore(str(tmp_path / "fresh.db"))
    assert store._conn.execute("PRAGMA user_version").fetchone()[0] == SCHEMA_VERSION
    for table in ("agent_run", "agent_run_step", "assistant_task"):
        row = store._conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name=?", (table,)).fetchone()
        assert row is not None, table
    cols = [r["name"] for r in store._conn.execute(
        "PRAGMA table_info(assistant_task)").fetchall()]
    assert "notified_at" in cols  # v5
    store.close()


def test_v3_migration_preserves_old_data(tmp_path):
    """造 v3 库插旧数据，打开后断言零丢失 + 三表可用。"""
    db = str(tmp_path / "v3.db")
    conn = sqlite3.connect(db)
    conn.executescript("""
        CREATE TABLE conversation(id INTEGER PRIMARY KEY AUTOINCREMENT, ts TEXT NOT NULL,
          session_id TEXT NOT NULL, role TEXT NOT NULL, content TEXT NOT NULL);
        CREATE TABLE memory(id INTEGER PRIMARY KEY AUTOINCREMENT, type TEXT NOT NULL,
          content TEXT NOT NULL, confidence INTEGER DEFAULT 3, importance INTEGER DEFAULT 3,
          hits INTEGER DEFAULT 0, source_msg_id INTEGER, created_at TEXT NOT NULL,
          updated_at TEXT NOT NULL, embedding BLOB, decay_rate REAL DEFAULT 0.0,
          last_confirmed_at TEXT);
        CREATE TABLE user_profile(key TEXT PRIMARY KEY, value TEXT NOT NULL, updated_at TEXT NOT NULL);
        CREATE TABLE persona_state(id INTEGER PRIMARY KEY CHECK(id=1), trust INTEGER DEFAULT 70,
          companionship_seconds INTEGER DEFAULT 0, companionship_day TEXT DEFAULT '',
          emotion TEXT DEFAULT 'calm', total_turns INTEGER DEFAULT 0,
          last_extract_msg_id INTEGER DEFAULT 0, last_seen_at TEXT DEFAULT '');
        CREATE TABLE memory_blacklist(id INTEGER PRIMARY KEY AUTOINCREMENT, keyword TEXT NOT NULL UNIQUE,
          created_at TEXT NOT NULL);
        CREATE TABLE memory_candidate(id INTEGER PRIMARY KEY AUTOINCREMENT, type TEXT NOT NULL,
          content TEXT NOT NULL, confidence INTEGER DEFAULT 3, importance INTEGER DEFAULT 3,
          reason TEXT, source_msg_id INTEGER, status TEXT NOT NULL DEFAULT 'pending',
          created_at TEXT NOT NULL, decided_at TEXT, memory_id INTEGER);
        PRAGMA user_version=3;
    """)
    conn.execute("INSERT INTO conversation(ts,session_id,role,content) VALUES ('2026-01-01','s1','user','老数据')")
    conn.execute("INSERT INTO memory(type,content,created_at,updated_at) VALUES ('fact','旧记忆','2026-01-01','2026-01-01')")
    conn.commit()
    conn.close()

    store = SQLiteMemoryStore(db)
    assert store._conn.execute("PRAGMA user_version").fetchone()[0] == SCHEMA_VERSION
    assert store._conn.execute("SELECT content FROM conversation").fetchone()[0] == "老数据"
    assert store._conn.execute("SELECT content FROM memory").fetchone()[0] == "旧记忆"
    # 新表可写
    store._conn.execute("INSERT INTO assistant_task(task_id,title,created_at,updated_at) "
                        "VALUES ('t1','测试','now','now')")
    store._conn.commit()
    assert store._conn.execute("SELECT COUNT(*) FROM assistant_task").fetchone()[0] == 1
    store.close()


def test_backup_created_on_v3_migration(tmp_path):
    db = str(tmp_path / "bk.db")
    conn = sqlite3.connect(db)
    conn.executescript("""
        CREATE TABLE conversation(id INTEGER PRIMARY KEY, ts TEXT, session_id TEXT, role TEXT, content TEXT);
        CREATE TABLE memory(id INTEGER PRIMARY KEY);
        CREATE TABLE user_profile(key TEXT PRIMARY KEY, value TEXT, updated_at TEXT);
        CREATE TABLE persona_state(id INTEGER PRIMARY KEY, trust INTEGER);
        CREATE TABLE memory_blacklist(id INTEGER PRIMARY KEY, keyword TEXT, created_at TEXT);
        CREATE TABLE memory_candidate(id INTEGER PRIMARY KEY);
        PRAGMA user_version=3;
    """)
    conn.close()
    store = SQLiteMemoryStore(db)
    store.close()
    backups = list(tmp_path.glob("bk.db.bak.*"))
    assert len(backups) == 1, backups


# ---------- TaskRepository ----------

def test_task_repository_crud(tmp_path):
    store = SQLiteMemoryStore(str(tmp_path / "task.db"))
    repo = TaskRepository(store)
    tid = repo.create("写周报", description="周五前", priority=3, due_at="2026-11-27T18:00")
    assert repo.get(tid).title == "写周报"
    assert len(repo.list()) == 1
    assert repo.update(tid, title="改标题")
    assert repo.get(tid).title == "改标题"
    assert repo.set_status(tid, "done")
    assert repo.get(tid).status == "done"
    assert len(repo.list(status="open")) == 0
    store.close()


def test_task_isolation_from_memory(tmp_path):
    """任务数据绝不写 memory/memory_candidate。"""
    store = SQLiteMemoryStore(str(tmp_path / "iso.db"))
    repo = TaskRepository(store)
    repo.create("隔离测试")
    assert store._conn.execute("SELECT COUNT(*) FROM memory").fetchone()[0] == 0
    assert store._conn.execute("SELECT COUNT(*) FROM memory_candidate").fetchone()[0] == 0
    store.close()


# ---------- 内置工具 ----------

def test_time_tool():
    r = TimeTool().execute({})
    assert r.ok and "2026" in r.content


def test_time_tool_bad_timezone():
    r = TimeTool().execute({"timezone": "Not/AZone"})
    assert not r.ok and r.error_code == "invalid_args"


@pytest.mark.parametrize("expr,expected", [
    ("1+2*3", "7"),
    ("(1+2)*3", "9"),
    ("2**10", "1024"),
    ("sqrt(16)", "4"),
    ("round(3.14159, 2)", "3.14"),
])
def test_calculator_valid(expr, expected):
    r = CalculatorTool().execute({"expression": expr})
    assert r.ok and r.content == expected, (expr, r.content)


@pytest.mark.parametrize("expr", [
    "__import__('os').system('echo hack')",
    "open('/etc/passwd').read()",
    "1; import os",
    "().__class__",
    "2**101",
    "1/0",
])
def test_calculator_rejects_dangerous(expr):
    r = CalculatorTool().execute({"expression": expr})
    assert not r.ok, expr


def test_task_tool_via_executor(tmp_path):
    store = SQLiteMemoryStore(str(tmp_path / "tt.db"))
    repo = TaskRepository(store)
    registry = ToolRegistry()
    registry.register(TaskTool(repo))
    ex = ToolExecutor(registry)
    r = ex.execute("c1", "manage_task", {"action": "create", "title": "测试任务"})
    assert r.ok and "task_id" in (r.data or {})
    tid = r.data["task_id"]
    r2 = ex.execute("c2", "manage_task", {"action": "complete", "task_id": tid})
    assert r2.ok
    assert repo.get(tid).status == "done"
    store.close()


def test_task_delete_requires_approval(tmp_path):
    store = SQLiteMemoryStore(str(tmp_path / "td.db"))
    repo = TaskRepository(store)
    tid = repo.create("待删除")
    registry = ToolRegistry()
    registry.register(TaskDeleteTool(repo))
    ex = ToolExecutor(registry)
    # L2 无审批器 → 拒绝
    r = ex.execute("c1", "delete_task", {"task_id": tid})
    assert not r.ok and r.error_code == "permission_denied"
    assert repo.get(tid).status == "open"  # 未被删除
    store.close()


# ---------------------------------------------------------------------------
# Stage B / H5（2026-12-12）：due_at 校验与 status 更新
#
# 背景：_validate_due 对非法值返回 False，而调用方判断的是 `is None`。于是
# create / update 两个分支都把"非法字符串"当合法值写进库（SQLite 里是 0），
# update 分支反而把"合法的空值"当非法拒绝；update 还静默忽略 schema 里声明的
# status，却回报"任务已更新"。
# ---------------------------------------------------------------------------


def _task_executor(tmp_path):
    store = SQLiteMemoryStore(str(tmp_path / "h5.db"))
    repo = TaskRepository(store)
    registry = ToolRegistry()
    registry.register(TaskTool(repo))
    return store, repo, ToolExecutor(registry)


@pytest.mark.parametrize("bad", ["明天下午三点", "2026-13-45", "next friday"])
def test_create_rejects_invalid_due_at(tmp_path, bad):
    store, repo, ex = _task_executor(tmp_path)
    try:
        r = ex.execute("c1", "manage_task",
                       {"action": "create", "title": "开会", "due_at": bad})
        assert not r.ok and r.error_code == "invalid_args", (r.ok, r.error_code, r.content)
        assert repo.list() == []                       # 没有留下带非法截止时间的半截任务
    finally:
        store.close()


def test_update_rejects_invalid_due_at_and_keeps_old_value(tmp_path):
    store, repo, ex = _task_executor(tmp_path)
    try:
        tid = repo.create("开会", due_at="2026-12-20T15:00")
        r = ex.execute("c1", "manage_task",
                       {"action": "update", "task_id": tid, "due_at": "下周五"})
        assert not r.ok and r.error_code == "invalid_args", (r.ok, r.error_code, r.content)
        assert repo.get(tid).due_at == "2026-12-20T15:00"
    finally:
        store.close()


@pytest.mark.parametrize("blank", ["", "   "])
def test_update_can_clear_due_at(tmp_path, blank):
    """空串是 schema 允许的字符串，语义是"清除截止时间"——过去被当成格式错误拒绝。"""
    store, repo, ex = _task_executor(tmp_path)
    try:
        tid = repo.create("开会", due_at="2026-12-20T15:00")
        r = ex.execute("c1", "manage_task",
                       {"action": "update", "task_id": tid, "due_at": blank})
        assert r.ok, r.content
        assert repo.get(tid).due_at is None
    finally:
        store.close()


def test_update_applies_status(tmp_path):
    """schema 声明了 status，更新就必须生效——过去被静默忽略却回报"任务已更新"。"""
    store, repo, ex = _task_executor(tmp_path)
    try:
        tid = repo.create("开会")
        r = ex.execute("c1", "manage_task",
                       {"action": "update", "task_id": tid, "status": "done"})
        assert r.ok, r.content
        assert repo.get(tid).status == "done"
        r2 = ex.execute("c2", "manage_task",
                        {"action": "update", "task_id": tid, "status": "open"})
        assert r2.ok and repo.get(tid).status == "open"
    finally:
        store.close()


def test_update_applies_fields_and_status_together(tmp_path):
    store, repo, ex = _task_executor(tmp_path)
    try:
        tid = repo.create("开会")
        r = ex.execute("c1", "manage_task", {"action": "update", "task_id": tid,
                                             "title": "周会", "status": "done"})
        assert r.ok, r.content
        task = repo.get(tid)
        assert task.title == "周会" and task.status == "done"
    finally:
        store.close()


def test_update_rejects_cancelled_and_points_to_delete_task(tmp_path):
    """取消任务必须走 L2 的 delete_task（需审批）；L1 的 update 不能成为绕过审批的后门。

    "cancelled" 在 schema 的 enum 里，能穿过参数校验器到达工具——拦住它只能是工具自己的责任。
    """
    store, repo, ex = _task_executor(tmp_path)
    try:
        tid = repo.create("开会")
        r = ex.execute("c1", "manage_task",
                       {"action": "update", "task_id": tid, "status": "cancelled"})
        assert not r.ok and r.error_code == "invalid_args", (r.ok, r.error_code, r.content)
        assert "delete_task" in r.content
        assert repo.get(tid).status == "open"
    finally:
        store.close()


class _NoValidator:
    """放行一切的校验器替身：模拟参数校验被绕过，用来验证工具自身的防线。"""

    def validate_or_result(self, schema, args):
        return None


def test_update_rejects_unknown_status_even_without_schema_validation(tmp_path):
    store = SQLiteMemoryStore(str(tmp_path / "h5s.db"))
    try:
        repo = TaskRepository(store)
        tid = repo.create("开会")
        registry = ToolRegistry()
        registry.register(TaskTool(repo))
        ex = ToolExecutor(registry, validator=_NoValidator())
        r = ex.execute("c1", "manage_task",
                       {"action": "update", "task_id": tid, "status": "finished"})
        assert not r.ok and r.error_code == "invalid_args", (r.ok, r.error_code, r.content)
        assert repo.get(tid).status == "open"
    finally:
        store.close()


def test_update_status_only_on_missing_task_fails(tmp_path):
    """只改 status、不带其他字段时，任务不存在也必须如实报错（不能因为"无字段可更新"而误判）。"""
    store, repo, ex = _task_executor(tmp_path)
    try:
        r = ex.execute("c1", "manage_task",
                       {"action": "update", "task_id": "nope", "status": "done"})
        assert not r.ok and r.error_code == "execution_error"
        assert repo.list() == []
    finally:
        store.close()


# ---------------------------------------------------------------------------
# Stage B / H9（2026-12-12）：嵌套幂的 CPU 炸弹
#
# 背景：幂指数上限只做静态检查——右操作数是字面量才比大小。9**9**9（右结合，即
# 9**(9**9)）的外层指数是个 BinOp，检查直接跳过，于是真的去算一个约 3.7 亿位的数。
# 工具超时只是放弃等待、停不掉线程；线程池只有 2 个 worker。
#
# 真实后果比"占住一个 worker"严重得多：大整数幂在 C 层一次算完、期间不释放 GIL，一条
# 这样的表达式就能把**整个进程**冻住（包括 Flet 界面），与它跑在哪个线程无关。
# 实测：守护线程里算 2**(2**28) 耗时 1257ms，主线程 1258ms 拿不回 GIL。
#
# 所以"炸弹"用例必须放进**可杀掉的子进程**（_calc_in_subprocess）；普通用例在进程内
# 经 ToolExecutor 的公开管线调用（模型实际走的路径），不直接调工具。
# ---------------------------------------------------------------------------

_REPO_ROOT = Path(__file__).resolve().parents[1]


class _InlinePool:
    """同步执行的线程池替身：submit 即在当前线程运行，返回已完成的 Future。

    只给**不含炸弹**的普通用例用：省掉线程切换，也不给每个用例留一个真实线程池。
    """

    def submit(self, fn, *args, **kwargs):
        future = Future()
        try:
            future.set_result(fn(*args, **kwargs))
        except BaseException as exc:  # noqa: BLE001 - 原样交给 future.result()
            future.set_exception(exc)
        return future

    def shutdown(self, wait=False, cancel_futures=False):
        pass


def _calc_executor():
    registry = ToolRegistry()
    registry.register(CalculatorTool())
    ex = ToolExecutor(registry)
    ex._pool = _InlinePool()        # 真实线程池此刻还没起任何线程，直接替换不留残余
    return ex


def _calc(expr):
    """进程内算一条**普通**表达式（炸弹请走 _calc_in_subprocess）。"""
    return _calc_executor().execute("c1", "calculate", {"expression": expr})


# 每一条都绕过了"右操作数是字面量才比大小"的静态检查
_POWER_BOMBS = [
    "9**9**9",              # 右结合：9**(9**9)，约 3.7 亿位十进制
    "2**2**30",
    "(2**2)**(2**30)",      # 底数与指数都是算出来的；外层指数 2**30 远超 100
    "-9**(9**9)",
    "2**(10*20)",           # 炸弹的同族形态：指数不是字面量，算出来是 200
]
_WIDTH_BOMB = "((10**100)**50)**50"    # 每层指数都 ≤ 100，仍然叠出 10^250000


def _calc_in_subprocess(exprs, timeout=5.0):
    """在**可杀掉的子进程**里经执行器算一批表达式；子进程超时被杀则返回 None。

    为什么必须是子进程：大整数幂期间不释放 GIL，在进程内放进任何线程都会把整个
    pytest 进程冻住——2026-12-12 写这组用例时实测挂死过两次。
    入口是本文件底部的 ``python -m tests.test_tools_builtin --calc-probe``。
    """
    env = dict(os.environ, AMIYA_SKIP_DOTENV="1", PYTHONIOENCODING="utf-8")
    try:
        proc = subprocess.run(
            [sys.executable, "-m", "tests.test_tools_builtin", "--calc-probe"],
            input=json.dumps(exprs), capture_output=True, text=True, encoding="utf-8",
            timeout=timeout, cwd=_REPO_ROOT, env=env,
        )
    except subprocess.TimeoutExpired:
        return None
    assert proc.returncode == 0, f"计算器子进程异常退出：{proc.stderr[-600:]}"
    return {row["expr"]: row for row in json.loads(proc.stdout)}


@pytest.fixture(scope="module")
def isolated_calc_rows():
    """整批只起一次子进程；返回 {表达式: 结果字典}，子进程被杀则为 None。"""
    return _calc_in_subprocess(_POWER_BOMBS + [_WIDTH_BOMB])


@pytest.mark.parametrize("expr", _POWER_BOMBS)
def test_power_limits_judge_evaluated_operands(expr, isolated_calc_rows):
    """H9 主回归：上限必须按**求值后**的底数与指数判定——炸弹在毫秒内被拒，而不是真的去算。"""
    assert isolated_calc_rows is not None, (
        f"{expr!r}：子进程 5 秒内未返回，没有被在求值前拦截")
    r = isolated_calc_rows[expr]
    assert not r["ok"] and r["error_code"] == "invalid_args", (expr, r)


def test_power_result_width_is_capped_before_computing(isolated_calc_rows):
    """每层指数都 ≤ 100 也能叠出巨数。必须在算之前按结果位宽拒绝。"""
    assert isolated_calc_rows is not None, "子进程 5 秒内未返回，没有被在求值前拦截"
    r = isolated_calc_rows[_WIDTH_BOMB]
    assert not r["ok"] and r["error_code"] == "invalid_args", r
    assert "过大" in r["content"]


def test_computed_base_with_small_exponent_is_not_mistaken_for_a_bomb():
    """(9**9)**9 只是 9^81（括号让它不再右结合）：应当照常算出来，再由结果上限拒绝，
    而不是被幂运算规则误拦。写这组用例时我曾把它误当成炸弹。"""
    r = _calc("(9**9)**9")
    assert not r.ok and r.error_code == "execution_error", (r.ok, r.error_code, r.content)
    assert "1e15" in r.content


@pytest.mark.parametrize("expr,expected", [
    ("2**10", "1024"),
    ("2**3**2", "512"),                 # 右结合，与 Python 一致
    ("1**(9**9)", "1"),                 # 整数底数 0 / ±1：常数时间，豁免指数上限
    ("-1**(9**9)", "-1"),               # = -(1**(9**9))
    ("(-1)**(9**9)", "-1"),             # 387420489 是奇数
    ("0**(9**9)", "0"),
    ("1**101", "1"),                    # 过去被字面量静态检查误拒
    ("(-1)**101", "-1"),
    ("0**101", "0"),
    ("(10**100)%97", "9"),              # 大中间量 + 取模：合法，必须仍然可算
    ("(2**100)//(2**95)", "32"),
    ("(10**100)/(10**99)", "10"),
    ("(2**12)**100//(2**12)**99", "4096"),
])
def test_calculator_power_boundaries(expr, expected):
    r = _calc(expr)
    assert r.ok, (expr, r.content)
    assert r.content == expected, expr


@pytest.mark.parametrize("expr,expected", [
    ("(1+2)*3", "9"),
    ("7//2", "3"),
    ("7%3", "1"),
    ("2**-1", "0.5"),
    ("1/3", "0.3333333333"),
    ("round(2.675,2)", "2.67"),
    ("abs(-3.5)", "3.5"),
    ("sqrt(2)*sqrt(2)", "2"),
    ("-(3+4)", "-7"),
    ("+5", "5"),
    ("10/4", "2.5"),
    ("9**0.5", "3"),
    ("-8**2", "-64"),
    ("(-8)**2", "64"),
    ("log(10)", "2.302585093"),
    ("exp(0)", "1"),
    ("floor(-2.5)", "-3"),
    ("ceil(-2.5)", "-2"),
    ("sin(0)", "0"),
])
def test_calculator_matches_python_arithmetic(expr, expected):
    """求值器必须与 Python 运算语义逐项一致（优先级、整除/取模、浮点格式化、白名单函数）。"""
    r = _calc(expr)
    assert r.ok and r.content == expected, (expr, r.content)


# ---------------------------------------------------------------------------
# Stage C / N7（2026-12-12）：常量必须是数字
#
# 背景：节点白名单放行整个 ast.Constant——字符串 / 字节串 / 复数 / 布尔 / None 全都进了求值器，
# 要等算完才由「结果不是实数」拒绝。于是 'a'*10**9 是先真的分配约 1GB、再被拒（与 H9 的
# 幂炸弹同类：检查落在求值之后）；True*3 与 False 更是被当成合法算式接受，返回 3 和 0。
#
# 炸弹用例同样放进可杀掉的子进程（见 H9 一节的说明）；子进程回传的 ms 只包住工具调用本身，
# 不含解释器启动，所以可以拿来断言「求值前拦截」。
# ---------------------------------------------------------------------------

# 每条都含非数字常量。单独算都无害（进程内安全），要断言的是拒绝**发生的时机与口径**：
# 旧代码里前几条是算完才报 execution_error，True*3 / False 则直接算成功。
_NON_NUMERIC_CONSTANTS = [
    "'a'*3",
    "'abc'+1",
    "b'x'*3",
    "1j*3",
    "2**1j",
    "True*3",
    "False",
    "None",
    "...",
]


@pytest.mark.parametrize("expr", _NON_NUMERIC_CONSTANTS)
def test_calculator_rejects_non_numeric_constants_before_evaluating(expr):
    r = _calc(expr)
    assert not r.ok, (expr, r.content)
    assert r.error_code == "invalid_args", (expr, r.error_code, r.content)
    assert "数字" in r.content, (expr, r.content)


_STRING_BOMBS = ["'a'*10**9", "b'x'*10**9"]      # 各约 1GB：旧代码先分配、再拒绝


def test_string_repetition_bomb_is_rejected_before_allocating():
    rows = _calc_in_subprocess(_STRING_BOMBS)
    assert rows is not None, "子进程 5 秒内未返回，没有被在求值前拦截"
    for expr, r in rows.items():
        assert not r["ok"] and r["error_code"] == "invalid_args", (expr, r)
        assert r["ms"] < 50, (expr, r)


# 下面这组在修复前后都应当通过：它们是「数字字面量的各种写法不许被误拦」的护栏，
# 不是红灯用例（科学计数法 / 下划线 / 进制前缀解析出来都是 int 或 float 的 Constant）。
@pytest.mark.parametrize("expr,expected", [
    ("1e3", "1000"),
    (".5", "0.5"),
    ("1e-3", "0.001"),
    ("2.5e4", "25000"),
    ("1_000", "1000"),
    ("0x10", "16"),
    ("0o17", "15"),
    ("0b101", "5"),
])
def test_calculator_numeric_literal_forms_stay_allowed(expr, expected):
    r = _calc(expr)
    assert r.ok and r.content == expected, (expr, r.ok, r.error_code, r.content)


# ---------------------------------------------------------------------------
# Stage C.5 / N16（2026-12-12）：元组不在白名单
#
# N7 修的是「常量必须是数字」，漏了同族的另一条路：ast.Tuple 在白名单里，(1,2)*N 会先真的
# 做出 N 份元组，再由结果检查拒绝——与 'a'*10**9 是同一类问题（检查落在求值之后）。
# 元组在白名单函数里没有合法用途，所以直接不认这个节点。
# ---------------------------------------------------------------------------

# (表达式, 应当被拒的语法节点)。元组三条是红灯用例：旧代码先求值、再报 execution_error。
# 列表 / 集合 / 字典三条是护栏：它们本来就不在白名单里，核对没有顺手放进来。
@pytest.mark.parametrize("expr,node", [
    ("(1,2)*3", "Tuple"),
    ("(1,2)", "Tuple"),
    ("(1,2)+(3,4)", "Tuple"),
    ("[1,2]*3", "List"),
    ("{1,2}", "Set"),
    ("{'a':1}", "Dict"),
])
def test_calculator_rejects_container_nodes_before_evaluating(expr, node):
    r = _calc(expr)
    assert not r.ok, (expr, r.content)
    assert r.error_code == "invalid_args", (expr, r.error_code, r.content)
    assert node in r.content, (expr, r.content)


_TUPLE_BOMB = ["(1,2)*(10**8)"]       # 约 1.6 GB：修复前会先真的分配


def test_tuple_repetition_bomb_is_rejected_before_allocating():
    """这条只在修复之后跑：修复前它会真的分配约 1.6 GB，所以没有红灯记录——
    红灯由上面 (1,2)*3 那组确认（同一个白名单分支）。"""
    rows = _calc_in_subprocess(_TUPLE_BOMB)
    assert rows is not None, "子进程 5 秒内未返回，没有被在求值前拦截"
    r = rows[_TUPLE_BOMB[0]]
    assert not r["ok"] and r["error_code"] == "invalid_args", r
    assert r["ms"] < 50, r


# ---------------------------------------------------------------------------
# 子进程探针入口：供上面「必须隔离运行」的用例使用
#   python -m tests.test_tools_builtin --calc-probe   （表达式以 JSON 数组从 stdin 读入）
# ---------------------------------------------------------------------------

if __name__ == "__main__" and len(sys.argv) > 1 and sys.argv[1] == "--calc-probe":
    _probe = _calc_executor()
    _rows = []
    for _expr in json.loads(sys.stdin.read()):
        _probe.reset_idempotency()
        _t0 = time.perf_counter()
        _r = _probe.execute("c1", "calculate", {"expression": _expr})
        _rows.append({"expr": _expr, "ok": _r.ok, "error_code": _r.error_code,
                      "content": _r.content,
                      "ms": round((time.perf_counter() - _t0) * 1000, 3)})
    json.dump(_rows, sys.stdout, ensure_ascii=True)
    raise SystemExit(0)
