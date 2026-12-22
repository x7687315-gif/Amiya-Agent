"""记忆存储层：MemoryStore 协议 + SQLiteMemoryStore 实现。

Phase 2-A Step 2.1（架构已冻结，仅做存储层）：
- 统一 `memory` 表（type 维度：fact/preference/event/goal/relationship）
- 另含 `conversation`（原始对话）、`user_profile`（用户画像）、
  `persona_state`（Agent 自身状态，与用户记忆严格分表）、`memory_blacklist`（memory_control）
- 线程安全：单连接 + RLock + WAL；支持 ":memory:" 供测试
- 零外部依赖（sqlite3 为 stdlib）

Step 2.3 追加（schema v2）：
- `memory_candidate` 人工确认队列 + 记忆按 id 的改 / 删 / 确认
- 迁移改为版本链，已装机的 v1 库可平滑升级

Step 2.4 追加（schema v3）：
- `memory.embedding_model` / `embedding_dim`：向量的模型标记，跨模型不可比
- `retrieval_rows` / `memories_missing_vector` / `bump_hits`：检索取数与命中计数

预留但暂不参与逻辑的字段：
- `memory.decay_rate` / `last_confirmed_at`：记忆衰减（Phase 2-C 后实现）
"""
from __future__ import annotations

import array
import logging
import os
import sqlite3
import threading
from datetime import date, datetime
from typing import Dict, List, Optional, Protocol, Sequence, Tuple, runtime_checkable

logger = logging.getLogger(__name__)

MEMORY_TYPES = ("fact", "preference", "event", "goal", "relationship")
CANDIDATE_STATUSES = ("pending", "confirmed", "rejected")
SCHEMA_VERSION = 8

# persona_state 允许被 save_state 改写的字段（防止任意键写入）
_STATE_FIELDS = {
    "trust",
    "companionship_seconds",
    "companionship_day",
    "emotion",
    "total_turns",
    "last_extract_msg_id",
    "last_seen_at",
}


def _escape_like(keyword: str) -> str:
    """转义 SQL LIKE 通配符（配合 ``ESCAPE '\\'`` 使用）。

    用户的「遗忘关键词」是字面语义：内容里真实的 % / _ 与关键词里的
    % / _ 必须逐字符对应，否则 ``forget("%")`` 等于清空整张表。
    """
    return keyword.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


_SCHEMA_V1 = """
CREATE TABLE IF NOT EXISTS conversation(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  ts TEXT NOT NULL,
  session_id TEXT NOT NULL,
  role TEXT NOT NULL,
  content TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_conv_ts ON conversation(ts);
CREATE INDEX IF NOT EXISTS idx_conv_session ON conversation(session_id, id);

CREATE TABLE IF NOT EXISTS memory(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  type TEXT NOT NULL,
  content TEXT NOT NULL,
  confidence INTEGER DEFAULT 3,
  importance INTEGER DEFAULT 3,
  hits INTEGER DEFAULT 0,
  source_msg_id INTEGER,
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL,
  embedding BLOB,
  decay_rate REAL DEFAULT 0.0,
  last_confirmed_at TEXT,
  UNIQUE(type, content)
);
CREATE INDEX IF NOT EXISTS idx_mem_type ON memory(type, updated_at DESC);
CREATE INDEX IF NOT EXISTS idx_mem_imp ON memory(importance DESC, updated_at DESC);
CREATE INDEX IF NOT EXISTS idx_mem_conf ON memory(confidence DESC, updated_at DESC);

CREATE TABLE IF NOT EXISTS user_profile(
  key TEXT PRIMARY KEY,
  value TEXT NOT NULL,
  updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS persona_state(
  id INTEGER PRIMARY KEY CHECK(id=1),
  trust INTEGER DEFAULT 70,
  companionship_seconds INTEGER DEFAULT 0,
  companionship_day TEXT DEFAULT '',
  emotion TEXT DEFAULT 'calm',
  total_turns INTEGER DEFAULT 0,
  last_extract_msg_id INTEGER DEFAULT 0,
  last_seen_at TEXT DEFAULT ''
);
INSERT OR IGNORE INTO persona_state(id) VALUES(1);

CREATE TABLE IF NOT EXISTS memory_blacklist(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  keyword TEXT NOT NULL UNIQUE,
  created_at TEXT NOT NULL
);
"""

# v2（Step 2.3）：人工确认队列。
# 设计意图——长期陪伴 Agent 最大的风险不是"忘记"，而是"记错"。
# 任何记忆（含未来 LLM 抽取的）都先落候选，用户确认后才进 memory 正表。
_SCHEMA_V2 = """
CREATE TABLE IF NOT EXISTS memory_candidate(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  type TEXT NOT NULL,
  content TEXT NOT NULL,
  confidence INTEGER DEFAULT 3,
  importance INTEGER DEFAULT 3,
  reason TEXT,
  source_msg_id INTEGER,
  status TEXT NOT NULL DEFAULT 'pending',
  created_at TEXT NOT NULL,
  decided_at TEXT,
  memory_id INTEGER,
  UNIQUE(type, content)
);
CREATE INDEX IF NOT EXISTS idx_cand_status ON memory_candidate(status, id DESC);
"""

# v3（Step 2.4）：给向量打上「产出它的模型」标记。
#
# 为什么必须记模型：嵌入向量只在同一模型内可比。哈希回退是 256 维、
# bge-small-zh-v1.5 是 512 维，用户换 EMBEDDING_BACKEND 之后，
# 库里会同时存在两种向量。若不标记，检索要么维度对不上直接崩，
# 要么（更糟）在同维度不同模型间算出一个看似正常、实则毫无意义的余弦值。
# 有了标记，检索只认当前模型的向量，其余交给 reindex() 重算。
_SCHEMA_V3 = """
ALTER TABLE memory ADD COLUMN embedding_model TEXT;
ALTER TABLE memory ADD COLUMN embedding_dim INTEGER;
CREATE INDEX IF NOT EXISTS idx_mem_embmodel ON memory(embedding_model);
"""

# v4（2.x Phase 2B）：任务执行与持久化三表。
# 设计稿见 docs/2x/DATA_MODEL_2.0.md；全部 CREATE TABLE IF NOT EXISTS（幂等）。
# 红线：三表与 conversation/memory 逻辑隔离，不建 FK/触发器；
#       工具中间结果只进 agent_run_step，绝不写 memory 正表。
_SCHEMA_V4 = """
CREATE TABLE IF NOT EXISTS agent_run (
  run_id           TEXT PRIMARY KEY,
  session_id       TEXT NOT NULL,
  status           TEXT NOT NULL,
  trigger          TEXT NOT NULL DEFAULT 'chat',
  handoff_from     TEXT,
  created_at       TEXT NOT NULL,
  started_at       TEXT,
  completed_at     TEXT,
  final_response   TEXT,
  error            TEXT,
  budget_steps     INTEGER NOT NULL DEFAULT 5,
  total_tokens     INTEGER DEFAULT 0
);
CREATE TABLE IF NOT EXISTS agent_run_step (
  step_id          INTEGER PRIMARY KEY AUTOINCREMENT,
  run_id           TEXT NOT NULL,
  sequence         INTEGER NOT NULL,
  step_type        TEXT NOT NULL,
  tool_name        TEXT,
  tool_call_id     TEXT,
  arguments_json   TEXT,
  result_summary   TEXT,
  status           TEXT NOT NULL,
  error_code       TEXT,
  approval_outcome TEXT,
  started_at       TEXT,
  completed_at     TEXT,
  UNIQUE(run_id, sequence)
);
CREATE TABLE IF NOT EXISTS assistant_task (
  task_id      TEXT PRIMARY KEY,
  title        TEXT NOT NULL,
  description  TEXT,
  due_at       TEXT,
  priority     INTEGER DEFAULT 5,
  status       TEXT NOT NULL DEFAULT 'open',
  created_at   TEXT NOT NULL,
  updated_at   TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_step_run ON agent_run_step(run_id, sequence);
CREATE INDEX IF NOT EXISTS idx_task_status ON assistant_task(status);
"""

# v5（2.x Phase 7）：任务到期提醒的「已触发」水位。
# 为什么要落库而不是内存集合：进程重启后内存集合会清空，所有过期任务会被
# 重复提醒（打扰用户）。列 + 索引让提醒在重启后仍保持 at-most-once。
# 与 v3 同理用 ALTER：不能把该列写进 _SCHEMA_V4 的 CREATE（会与 ALTER 撞车）。
_SCHEMA_V5 = """
ALTER TABLE assistant_task ADD COLUMN notified_at TEXT;
CREATE INDEX IF NOT EXISTS idx_task_due ON assistant_task(status, due_at);
"""

# v6：联网研究会话的协议状态（Phase 9）。
# protocol_json 原样存服务端返回的 assistant 消息——协议字段可能变，
# 解析后再存会随版本漂移；原样存最保守。**不存网页正文**（本来就在加密的
# signature 里，我们也解不开）。
_SCHEMA_V6 = """
CREATE TABLE IF NOT EXISTS research_session (
  session_id      TEXT PRIMARY KEY,
  conversation_id TEXT,
  status          TEXT NOT NULL,
  created_at      TEXT NOT NULL,
  updated_at      TEXT NOT NULL,
  turn_count      INTEGER NOT NULL DEFAULT 0,
  total_chars     INTEGER NOT NULL DEFAULT 0,
  protocol_json   TEXT,
  sources_json    TEXT,
  expires_at      TEXT
);
CREATE INDEX IF NOT EXISTS idx_research_session_status
  ON research_session(status, updated_at);
"""

# v7：LLM 调用的可观测字段（Stage 1 任务）。cache_hit 缺失时必须存 NULL，
# 不能写 0——0 表示"确定没命中"，NULL 表示"服务端没返回"，语义不同。
_SCHEMA_V7 = """
ALTER TABLE agent_run_step ADD COLUMN prompt_tokens INTEGER;
ALTER TABLE agent_run_step ADD COLUMN prompt_cache_hit_tokens INTEGER;
ALTER TABLE agent_run_step ADD COLUMN completion_tokens INTEGER;
ALTER TABLE agent_run_step ADD COLUMN latency_ms REAL;
ALTER TABLE agent_run_step ADD COLUMN stop_reason TEXT;
"""

# v8：Tier2 演化候选（pending 不进检索，人工批准后才写正式记忆）
_SCHEMA_V8 = """
CREATE TABLE IF NOT EXISTS evolution_proposals (
  proposal_id       TEXT PRIMARY KEY,
  proposal_type     TEXT NOT NULL,
  content           TEXT NOT NULL,
  evidence_turn_ids TEXT,
  status            TEXT NOT NULL DEFAULT 'pending',
  created_at        TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_evo_status ON evolution_proposals(status, created_at);
"""

# 版本链：按序执行所有「库版本 < 目标版本」的脚本。
# 已装机的 v1 库再次打开时只会跑 v2/v3，不会重放 v1。
# 注意 v3 用的是 ALTER（非幂等），因此绝不能把这两列补进 _SCHEMA_V1——
# 那样全新库建表时已有该列，v3 会因重复列名而失败。
_MIGRATIONS: Tuple[Tuple[int, str], ...] = (
    (1, _SCHEMA_V1),
    (2, _SCHEMA_V2),
    (3, _SCHEMA_V3),
    (4, _SCHEMA_V4),
    (5, _SCHEMA_V5),
    (6, _SCHEMA_V6),
    (7, _SCHEMA_V7),
    (8, _SCHEMA_V8),
)

# PRAGMA 不支持参数绑定；为满足「SQL 必须为字面量」的安全约束，
# 每个版本写一条字面量语句。用表驱动而非 if/elif 链：新增迁移只需加一行，
# 漏配会在迁移时 KeyError 立即暴露，不会静默跳版本。
_VERSION_PRAGMAS: dict = {
    1: "PRAGMA user_version=1",
    2: "PRAGMA user_version=2",
    3: "PRAGMA user_version=3",
    4: "PRAGMA user_version=4",
    5: "PRAGMA user_version=5",
    6: "PRAGMA user_version=6",
    7: "PRAGMA user_version=7",
    8: "PRAGMA user_version=8",
}


@runtime_checkable
class MemoryStore(Protocol):
    """上层（MemoryManager / Agent）只依赖这个协议。"""

    def add_message(self, role: str, content: str, session_id: str) -> int: ...
    def recent_messages(
        self, limit: int = 40, *, session_id: Optional[str] = None
    ) -> List[Dict[str, str]]: ...
    def messages_since(self, msg_id: int, limit: int = 200) -> List[Dict[str, object]]: ...
    def messages_on_day(self, day: str) -> List[Dict[str, object]]: ...
    def days_with_messages(self, limit: int = 92) -> List[str]: ...
    def purge_before(self, day: str) -> int: ...
    def upsert_memory(
        self,
        type: str,
        content: str,
        *,
        confidence: int = 3,
        importance: int = 3,
        source_msg_id: Optional[int] = None,
    ) -> int: ...
    def set_profile(self, key: str, value: str) -> None: ...
    def get_profile(self, key: str) -> Optional[str]: ...
    def memories(
        self, types: Sequence[str] = MEMORY_TYPES, limit: int = 8
    ) -> List[Dict[str, object]]: ...
    def memory(self, mem_id: int) -> Optional[Dict[str, object]]: ...
    def update_memory(
        self,
        mem_id: int,
        *,
        content: Optional[str] = None,
        importance: Optional[int] = None,
        confidence: Optional[int] = None,
        type: Optional[str] = None,
    ) -> bool: ...
    def delete_memory(self, mem_id: int) -> bool: ...
    def confirm_memory(self, mem_id: int) -> bool: ...
    def events(self, limit: int = 8) -> List[Tuple[str, str]]: ...
    def goals(self, limit: int = 8) -> List[str]: ...
    def add_candidate(
        self,
        type: str,
        content: str,
        *,
        confidence: int = 3,
        importance: int = 3,
        reason: Optional[str] = None,
        source_msg_id: Optional[int] = None,
    ) -> int: ...
    def pending_candidates(self, limit: int = 20) -> List[Dict[str, object]]: ...
    def candidate(self, cand_id: int) -> Optional[Dict[str, object]]: ...
    def confirm_candidate(self, cand_id: int) -> int: ...
    def reject_candidate(self, cand_id: int) -> bool: ...
    def update_candidate(
        self,
        cand_id: int,
        *,
        type: Optional[str] = None,
        content: Optional[str] = None,
        importance: Optional[int] = None,
        confidence: Optional[int] = None,
    ) -> bool: ...
    def purge_candidates_by_keyword(self, keyword: str) -> int: ...
    def load_state(self) -> Dict[str, object]: ...
    def save_state(self, **fields) -> None: ...
    def bump_turns(self, n: int = 1) -> int: ...
    def bump_companionship(self, seconds: int) -> int: ...
    def save_vector(self, mem_id: int, model: str, vec: Sequence[float]) -> None: ...
    def vector_of(self, mem_id: int) -> Optional[List[float]]: ...
    def retrieval_rows(
        self,
        types: Sequence[str] = MEMORY_TYPES,
        limit: int = 500,
        model: Optional[str] = None,
    ) -> List[Dict[str, object]]: ...
    def memories_missing_vector(
        self, model: str, limit: int = 200
    ) -> List[Dict[str, object]]: ...
    def bump_hits(self, mem_ids: Sequence[int]) -> None: ...
    def add_blacklist(self, keyword: str) -> None: ...
    def is_blacklisted(self, text: str) -> bool: ...
    def delete_by_keyword(self, keyword: str) -> int: ...
    def blacklist(self) -> List[str]: ...
    def close(self) -> None: ...


class SQLiteMemoryStore:
    """基于 stdlib sqlite3 的 MemoryStore 实现。

    线程安全：所有读写都在 RLock 内；单连接 `check_same_thread=False`，
    配合 WAL 以支撑后台抽取线程与 UI 线程并发。
    """

    def __init__(self, db_path: str = "data/assistant.db") -> None:
        self._db_path = db_path
        if db_path != ":memory:":
            parent = os.path.dirname(db_path)
            if parent:
                os.makedirs(parent, exist_ok=True)
        self._conn = sqlite3.connect(db_path, check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        if db_path != ":memory:":
            try:
                self._conn.execute("PRAGMA journal_mode=WAL")
            except sqlite3.OperationalError:  # pragma: no cover - 极少数平台不支持
                pass
        self._conn.execute("PRAGMA foreign_keys=ON")
        self._lock = threading.RLock()
        self._migrate()

    # ----- 迁移 -----
    def _backup_before_migration(self) -> None:
        """把 db 复制为 assistant.db.bak.<timestamp>（仅迁移前一次）。

        用 sqlite3 官方 backup() API 而非 shutil.copy：WAL 模式下
        直接拷文件可能漏掉未 checkpoint 的帧，backup() 保证快照一致。
        备份失败只警告不阻断（避免备份权限问题拖垮启动）。
        """
        import datetime
        import sqlite3 as _sqlite3

        stamp = datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
        backup_path = f"{self._db_path}.bak.{stamp}"
        try:
            with _sqlite3.connect(backup_path) as dst:
                self._conn.backup(dst)
            logger.info("迁移前备份完成：%s", backup_path)
        except Exception as exc:  # noqa: BLE001 - 备份失败不阻断启动
            logger.warning("迁移前备份失败（不阻断）：%s：%s", backup_path, exc)

    def _migrate(self) -> None:
        """按版本链增量升级，每步单独提交并推进 user_version。

        逐版本推进（而非一次性跳到最新）保证中途失败时库不会停在
        「表建了一半但版本号已是最新」的不可修复状态。
        """
        with self._lock:
            cur = self._conn.execute("PRAGMA user_version").fetchone()
            version = cur[0] if cur else 0
            # 迁移前备份（用户保护性策略）：仅当确实需要升级且是文件库时。
            # 失败不阻断迁移（备份是保险，不是前提）；日志留痕。
            # 只备份"已有内容的旧库"：全新文件库的 version=0 也会进这个分支，
            # 但备份一个空库只会留下垃圾文件（2026-11-28 由迁移测试发现）。
            has_tables = self._conn.execute(
                "SELECT COUNT(*) FROM sqlite_master WHERE type='table'").fetchone()[0] > 0
            if version < SCHEMA_VERSION and self._db_path != ":memory:" and has_tables:
                self._backup_before_migration()
            for target, script in _MIGRATIONS:
                if version < target:
                    self._conn.executescript(script)
                    pragma = _VERSION_PRAGMAS.get(target)
                    if pragma is None:  # pragma: no cover
                        raise KeyError(f"缺少 user_version 语句: {target}")
                    self._conn.execute(pragma)
                    self._conn.commit()
                    version = target

    # ----- 对话 -----
    def add_message(self, role: str, content: str, session_id: str) -> int:
        now = datetime.now().isoformat()
        with self._lock:
            cur = self._conn.execute(
                "INSERT INTO conversation(ts, session_id, role, content) VALUES(?,?,?,?)",
                (now, session_id, role, content),
            )
            self._conn.commit()
            return cur.lastrowid

    def recent_messages(
        self, limit: int = 40, *, session_id: Optional[str] = None
    ) -> List[Dict[str, str]]:
        with self._lock:
            if session_id is not None:
                rows = self._conn.execute(
                    "SELECT role, content FROM conversation"
                    " WHERE session_id = ? ORDER BY id DESC LIMIT ?",
                    (session_id, limit),
                ).fetchall()
            else:
                rows = self._conn.execute(
                    "SELECT role, content FROM conversation ORDER BY id DESC LIMIT ?",
                    (limit,),
                ).fetchall()
        return [
            {"role": r["role"], "content": r["content"]} for r in reversed(rows)
        ]

    def messages_since(self, msg_id: int, limit: int = 200) -> List[Dict[str, object]]:
        # 回传 id：供抽取书签（last_extract_msg_id）推进——调用方据此得知"已处理到哪条"。
        with self._lock:
            rows = self._conn.execute(
                "SELECT id, role, content FROM conversation WHERE id > ? "
                "ORDER BY id ASC LIMIT ?",
                (msg_id, limit),
            ).fetchall()
        return [
            {"id": r["id"], "role": r["role"], "content": r["content"]} for r in rows
        ]

    def messages_on_day(self, day: str) -> List[Dict[str, object]]:
        """取某一天（本地时间）的全部对话，时间正序。day 格式 'YYYY-MM-DD'。

        ts 由 add_message 以 datetime.now().isoformat() 写入（形如
        '2026-08-16T14:30:00.123'），前缀 LIKE 'YYYY-MM-DD%' 恰好按天过滤，
        且可走 idx_conv_ts 索引。供 UI「按日期浏览历史对话」使用。
        """
        with self._lock:
            rows = self._conn.execute(
                "SELECT id, ts, role, content FROM conversation "
                "WHERE ts LIKE ? ORDER BY id ASC",
                (day + "%",),
            ).fetchall()
        return [
            {"id": r["id"], "ts": r["ts"], "role": r["role"], "content": r["content"]}
            for r in rows
        ]

    def days_with_messages(self, limit: int = 92) -> List[str]:
        """有对话记录的日期列表（'YYYY-MM-DD'，新→旧），供日期导航下拉。"""
        with self._lock:
            rows = self._conn.execute(
                "SELECT DISTINCT substr(ts, 1, 10) AS d FROM conversation "
                "ORDER BY d DESC LIMIT ?",
                (limit,),
            ).fetchall()
        return [r["d"] for r in rows]

    def purge_before(self, day: str) -> int:
        """删除 day（'YYYY-MM-DD'，不含）之前的全部对话，返回删除行数。

        滚动窗口治理用：只清 conversation（原始对话），长期记忆 / 候选 /
        用户画像不动——那些是压缩后的资产，体积小且有独立生命周期。
        """
        with self._lock:
            cur = self._conn.execute(
                "DELETE FROM conversation WHERE ts < ?",
                (day + "T",),
            )
            self._conn.commit()
            return cur.rowcount

    # ----- 记忆 -----
    def upsert_memory(
        self,
        type: str,
        content: str,
        *,
        confidence: int = 3,
        importance: int = 3,
        source_msg_id: Optional[int] = None,
    ) -> int:
        now = datetime.now().isoformat()
        with self._lock:
            cur = self._conn.execute(
                "INSERT INTO memory(type, content, confidence, importance, "
                "source_msg_id, created_at, updated_at) VALUES(?,?,?,?,?,?,?) "
                "ON CONFLICT(type, content) DO UPDATE SET "
                "confidence=excluded.confidence, "
                "importance=excluded.importance, "
                "updated_at=excluded.updated_at",
                (type, content, confidence, importance, source_msg_id, now, now),
            )
            if cur.lastrowid:
                mem_id = cur.lastrowid
            else:
                mem_id = self._conn.execute(
                    "SELECT id FROM memory WHERE type=? AND content=?",
                    (type, content),
                ).fetchone()[0]
            self._conn.commit()
            return mem_id

    def memories(
        self, types: Sequence[str] = MEMORY_TYPES, limit: int = 8
    ) -> List[Dict[str, object]]:
        placeholders = ",".join("?" * len(types))
        with self._lock:
            rows = self._conn.execute(
                f"SELECT id, type, content, confidence, importance FROM memory "
                f"WHERE type IN ({placeholders}) "
                f"ORDER BY importance DESC, updated_at DESC LIMIT ?",
                (*types, limit),
            ).fetchall()
        return [
            {
                "id": r["id"],
                "type": r["type"],
                "content": r["content"],
                "confidence": r["confidence"],
                "importance": r["importance"],
            }
            for r in rows
        ]

    def memory(self, mem_id: int) -> Optional[Dict[str, object]]:
        with self._lock:
            row = self._conn.execute(
                "SELECT id, type, content, confidence, importance, hits, "
                "created_at, updated_at, last_confirmed_at FROM memory WHERE id=?",
                (mem_id,),
            ).fetchone()
        return dict(row) if row else None

    def update_memory(
        self,
        mem_id: int,
        *,
        content: Optional[str] = None,
        importance: Optional[int] = None,
        confidence: Optional[int] = None,
        type: Optional[str] = None,
    ) -> bool:
        """按 id 修改记忆，返回是否命中。None 的字段保持原值。

        用户能改错记忆，是长期陪伴 Agent 的必要能力——"记错"比"忘记"更伤。
        """
        fields = {
            "type": type,
            "content": content,
            "importance": importance,
            "confidence": confidence,
        }
        pairs = [(k, v) for k, v in fields.items() if v is not None]
        if not pairs:
            return False
        sets = ", ".join(f"{k}=?" for k, _ in pairs)
        # 正文一改，旧向量描述的就是旧内容了。留着它会让检索按「用户已经改掉的
        # 说法」去匹配，且完全静默。这里直接作废，交给 reindex() 重算。
        if content is not None:
            sets += ", embedding=NULL, embedding_model=NULL, embedding_dim=NULL"
        now = datetime.now().isoformat()
        with self._lock:
            cur = self._conn.execute(
                f"UPDATE memory SET {sets}, updated_at=? WHERE id=?",
                [v for _, v in pairs] + [now, mem_id],
            )
            self._conn.commit()
            return cur.rowcount > 0

    def delete_memory(self, mem_id: int) -> bool:
        """按 id 精确删除。与 delete_by_keyword 不同，不写黑名单——
        用户删单条记忆未必想永久屏蔽该主题。"""
        with self._lock:
            cur = self._conn.execute("DELETE FROM memory WHERE id=?", (mem_id,))
            self._conn.commit()
            return cur.rowcount > 0

    def confirm_memory(self, mem_id: int) -> bool:
        """用户确认「这条仍然成立」，刷新 last_confirmed_at。

        为 Phase 2-C 的记忆衰减留下真实时间锚点：越久没被确认的记忆，
        有效重要度越低。本步只记录，不参与排序。
        """
        now = datetime.now().isoformat()
        with self._lock:
            cur = self._conn.execute(
                "UPDATE memory SET last_confirmed_at=?, updated_at=? WHERE id=?",
                (now, now, mem_id),
            )
            self._conn.commit()
            return cur.rowcount > 0

    def events(self, limit: int = 8) -> List[Tuple[str, str]]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT created_at, content FROM memory WHERE type='event' "
                "ORDER BY created_at DESC, updated_at DESC LIMIT ?",
                (limit,),
            ).fetchall()
        return [(r["created_at"], r["content"]) for r in rows]

    def goals(self, limit: int = 8) -> List[str]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT content FROM memory WHERE type='goal' "
                "ORDER BY updated_at DESC LIMIT ?",
                (limit,),
            ).fetchall()
        return [r["content"] for r in rows]

    # ----- 候选队列（人工确认闸门） -----
    def add_candidate(
        self,
        type: str,
        content: str,
        *,
        confidence: int = 3,
        importance: int = 3,
        reason: Optional[str] = None,
        source_msg_id: Optional[int] = None,
    ) -> int:
        """提交一条待确认候选，返回候选 id；被用户否决过的内容返回 0。

        `status='rejected'` 的记录**不会**被重新唤醒为 pending——
        否则用户每拒绝一次，助手下轮又问一遍，等于骚扰。
        pending 状态下重复提交则更新权重（同一件事反复提到，说明更重要）。
        """
        now = datetime.now().isoformat()
        with self._lock:
            row = self._conn.execute(
                "SELECT id, status FROM memory_candidate WHERE type=? AND content=?",
                (type, content),
            ).fetchone()
            if row is not None:
                if row["status"] != "pending":
                    return 0  # 已确认或已否决，不重复打扰
                self._conn.execute(
                    "UPDATE memory_candidate SET importance=?, confidence=?, "
                    "reason=COALESCE(?, reason) WHERE id=?",
                    (importance, confidence, reason, row["id"]),
                )
                self._conn.commit()
                return row["id"]
            cur = self._conn.execute(
                "INSERT INTO memory_candidate(type, content, confidence, importance, "
                "reason, source_msg_id, status, created_at) VALUES(?,?,?,?,?,?, 'pending', ?)",
                (type, content, confidence, importance, reason, source_msg_id, now),
            )
            self._conn.commit()
            return cur.lastrowid

    def pending_candidates(self, limit: int = 20) -> List[Dict[str, object]]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT id, type, content, confidence, importance, reason, "
                "source_msg_id, created_at FROM memory_candidate "
                "WHERE status='pending' ORDER BY importance DESC, id ASC LIMIT ?",
                (limit,),
            ).fetchall()
        return [dict(r) for r in rows]

    def candidate(self, cand_id: int) -> Optional[Dict[str, object]]:
        with self._lock:
            row = self._conn.execute(
                "SELECT id, type, content, confidence, importance, reason, "
                "source_msg_id, status, created_at, decided_at, memory_id "
                "FROM memory_candidate WHERE id=?",
                (cand_id,),
            ).fetchone()
        return dict(row) if row else None

    def confirm_candidate(self, cand_id: int) -> int:
        """确认候选 → 写入 memory 正表，返回 memory id（无效/已决策返回 0）。

        写正表与改候选状态必须在同一把锁内完成，否则并发确认会写出两条记忆。
        """
        now = datetime.now().isoformat()
        with self._lock:
            row = self._conn.execute(
                "SELECT type, content, confidence, importance, source_msg_id, status "
                "FROM memory_candidate WHERE id=?",
                (cand_id,),
            ).fetchone()
            if row is None or row["status"] != "pending":
                return 0
            cur = self._conn.execute(
                "INSERT INTO memory(type, content, confidence, importance, "
                "source_msg_id, created_at, updated_at, last_confirmed_at) "
                "VALUES(?,?,?,?,?,?,?,?) "
                "ON CONFLICT(type, content) DO UPDATE SET "
                "confidence=excluded.confidence, importance=excluded.importance, "
                "updated_at=excluded.updated_at, "
                "last_confirmed_at=excluded.last_confirmed_at",
                (
                    row["type"],
                    row["content"],
                    row["confidence"],
                    row["importance"],
                    row["source_msg_id"],
                    now,
                    now,
                    now,
                ),
            )
            mem_id = cur.lastrowid or self._conn.execute(
                "SELECT id FROM memory WHERE type=? AND content=?",
                (row["type"], row["content"]),
            ).fetchone()[0]
            self._conn.execute(
                "UPDATE memory_candidate SET status='confirmed', decided_at=?, "
                "memory_id=? WHERE id=?",
                (now, mem_id, cand_id),
            )
            self._conn.commit()
            return mem_id

    def reject_candidate(self, cand_id: int) -> bool:
        now = datetime.now().isoformat()
        with self._lock:
            cur = self._conn.execute(
                "UPDATE memory_candidate SET status='rejected', decided_at=? "
                "WHERE id=? AND status='pending'",
                (now, cand_id),
            )
            self._conn.commit()
            return cur.rowcount > 0

    def update_candidate(
        self,
        cand_id: int,
        *,
        type: Optional[str] = None,
        content: Optional[str] = None,
        importance: Optional[int] = None,
        confidence: Optional[int] = None,
    ) -> bool:
        """人修改一条待确认候选（AI 的草稿由人定稿）。仅 pending 可改，改完仍 pending。

        M3.2 的「修改」操作落点：与 confirm/reject 正交——修改不转正、不丢弃，
        只是让人把 AI 的提议改到满意，再决定确认或拒绝。

        UNIQUE(type, content) 冲突（改成已存在的同 type+content）时回滚并返回 False，
        不改任何字段；越界类型/权重在此不校验（交由 MemoryManager 层钳制）。
        """
        fields = {
            "type": type,
            "content": content,
            "importance": importance,
            "confidence": confidence,
        }
        pairs = [(k, v) for k, v in fields.items() if v is not None]
        if not pairs:
            return False
        sets = ", ".join(f"{k}=?" for k, _ in pairs)
        with self._lock:
            try:
                cur = self._conn.execute(
                    f"UPDATE memory_candidate SET {sets} "
                    f"WHERE id=? AND status='pending'",
                    [v for _, v in pairs] + [cand_id],
                )
                self._conn.commit()
                return cur.rowcount > 0
            except sqlite3.IntegrityError:  # UNIQUE(type, content) 冲突
                self._conn.rollback()
                return False

    def purge_candidates_by_keyword(self, keyword: str) -> int:
        """清掉候选队列里匹配关键词的待确认项，返回清理条数。

        与 delete_by_keyword 配套：用户说「别记这个」时，若只删正表不清队列，
        同一条内容会从候选里再冒出来问一次。

        LIKE 通配符按字面匹配（ESCAPE）：关键词里的 % / _ 不展开——
        否则 forget("%") 会清空整个候选队列（2026-09-06 审查修复）。
        """
        escaped = _escape_like(keyword)
        with self._lock:
            cur = self._conn.execute(
                "DELETE FROM memory_candidate WHERE status='pending' AND content LIKE ? ESCAPE '\\'",
                (f"%{escaped}%",),
            )
            self._conn.commit()
            return cur.rowcount

    # ----- 用户画像 -----
    def set_profile(self, key: str, value: str) -> None:
        now = datetime.now().isoformat()
        with self._lock:
            self._conn.execute(
                "INSERT INTO user_profile(key, value, updated_at) VALUES(?,?,?) "
                "ON CONFLICT(key) DO UPDATE SET value=excluded.value, "
                "updated_at=excluded.updated_at",
                (key, value, now),
            )
            self._conn.commit()

    def get_profile(self, key: str) -> Optional[str]:
        with self._lock:
            row = self._conn.execute(
                "SELECT value FROM user_profile WHERE key=?", (key,)
            ).fetchone()
        return row["value"] if row else None

    # ----- Agent 状态 -----
    def load_state(self) -> Dict[str, object]:
        with self._lock:
            row = self._conn.execute(
                "SELECT trust, companionship_seconds, companionship_day, emotion, "
                "total_turns, last_extract_msg_id, last_seen_at FROM persona_state "
                "WHERE id=1"
            ).fetchone()
        if row is None:
            # 种子行缺失 = 库被外部破坏（v1 起由 INSERT OR IGNORE 保证存在）。
            # 返回与 schema DEFAULT 一致的缺省值，而不是在 reply() 链路里裸抛
            # TypeError（2026-09-06 审查修复）。默认值须与上方建表 DEFAULT 同步。
            return {
                "trust": 70,
                "companionship_seconds": 0,
                "companionship_day": "",
                "emotion": "calm",
                "total_turns": 0,
                "last_extract_msg_id": 0,
                "last_seen_at": "",
            }
        return {
            "trust": row["trust"],
            "companionship_seconds": row["companionship_seconds"],
            "companionship_day": row["companionship_day"],
            "emotion": row["emotion"],
            "total_turns": row["total_turns"],
            "last_extract_msg_id": row["last_extract_msg_id"],
            "last_seen_at": row["last_seen_at"],
        }

    def save_state(self, **fields) -> None:
        pairs = [(k, fields[k]) for k in fields if k in _STATE_FIELDS]
        if not pairs:
            return
        sets = ", ".join(f"{k}=?" for k, _ in pairs)
        with self._lock:
            self._conn.execute(
                f"UPDATE persona_state SET {sets} WHERE id=1",
                [v for _, v in pairs],
            )
            self._conn.commit()

    def bump_turns(self, n: int = 1) -> int:
        """原子累加对话轮次并刷新 last_seen_at，返回累加后的总轮次。

        必须在锁内一次完成读改写：MemoryManager 若用 load_state + save_state
        两步实现，后台抽取线程与 UI 线程并发时会丢计数。
        """
        now = datetime.now().isoformat()
        with self._lock:
            self._conn.execute(
                "UPDATE persona_state SET total_turns=total_turns+?, last_seen_at=? "
                "WHERE id=1",
                (n, now),
            )
            row = self._conn.execute(
                "SELECT total_turns FROM persona_state WHERE id=1"
            ).fetchone()
            self._conn.commit()
            return row["total_turns"]

    def bump_companionship(self, seconds: int) -> int:
        today = date.today().isoformat()
        with self._lock:
            row = self._conn.execute(
                "SELECT companionship_seconds, companionship_day FROM persona_state "
                "WHERE id=1"
            ).fetchone()
            current, day = row["companionship_seconds"], row["companionship_day"]
            if day != today:  # 跨天：陪伴时长归零后续算
                current = 0
            current += seconds
            self._conn.execute(
                "UPDATE persona_state SET companionship_seconds=?, companionship_day=? "
                "WHERE id=1",
                (current, today),
            )
            self._conn.commit()
            return current

    # ----- 向量（直写 BLOB + 模型标记） -----
    def save_vector(self, mem_id: int, model: str, vec: Sequence[float]) -> None:
        """写入向量并记录产出它的模型与维度。

        单表 BLOB 而非独立 vectors 表：个人陪伴场景记忆量在千级，
        一行一向量足够，且省掉一次 JOIN 与一致性维护。若将来要支持
        「同一条记忆并存多模型向量」，再拆表并把本方法改为 upsert。
        """
        blob = array.array("f", vec).tobytes()
        with self._lock:
            self._conn.execute(
                "UPDATE memory SET embedding=?, embedding_model=?, embedding_dim=? "
                "WHERE id=?",
                (blob, model, len(blob) // 4, mem_id),
            )
            self._conn.commit()

    def vector_of(self, mem_id: int) -> Optional[List[float]]:
        with self._lock:
            row = self._conn.execute(
                "SELECT embedding FROM memory WHERE id=?", (mem_id,)
            ).fetchone()
        if not row or row["embedding"] is None:
            return None
        return list(array.array("f", row["embedding"]))

    def retrieval_rows(
        self,
        types: Sequence[str] = MEMORY_TYPES,
        limit: int = 500,
        model: Optional[str] = None,
    ) -> List[Dict[str, object]]:
        """取候选集供检索层打分：正文 + 权重 + 时间 + （当前模型的）向量。

        `model` 用于筛掉其它模型产出的向量：命中则返回浮点列表，
        不命中则 vector=None，该条只走关键词 / 时间 / 权重通道，
        不会因为维度不同而算出一个假的相似度。
        """
        if not types:
            return []
        placeholders = ",".join("?" * len(types))
        with self._lock:
            rows = self._conn.execute(
                f"SELECT id, type, content, confidence, importance, hits, "
                f"created_at, updated_at, embedding, embedding_model FROM memory "
                f"WHERE type IN ({placeholders}) "
                f"ORDER BY importance DESC, updated_at DESC LIMIT ?",
                (*types, limit),
            ).fetchall()
        out: List[Dict[str, object]] = []
        for r in rows:
            blob = r["embedding"]
            usable = blob is not None and (model is None or r["embedding_model"] == model)
            out.append(
                {
                    "id": r["id"],
                    "type": r["type"],
                    "content": r["content"],
                    "confidence": r["confidence"],
                    "importance": r["importance"],
                    "hits": r["hits"],
                    "created_at": r["created_at"],
                    "updated_at": r["updated_at"],
                    "vector": list(array.array("f", blob)) if usable else None,
                }
            )
        return out

    def memories_missing_vector(
        self, model: str, limit: int = 200
    ) -> List[Dict[str, object]]:
        """列出当前模型下尚无可用向量的记忆（新写入的 + 换模型后作废的）。"""
        with self._lock:
            rows = self._conn.execute(
                "SELECT id, content FROM memory "
                "WHERE embedding IS NULL OR embedding_model IS NULL "
                "   OR embedding_model <> ? "
                "ORDER BY importance DESC, updated_at DESC LIMIT ?",
                (model, limit),
            ).fetchall()
        return [{"id": r["id"], "content": r["content"]} for r in rows]

    def bump_hits(self, mem_ids: Sequence[int]) -> None:
        """累加命中次数。

        只更新 hits，**不碰 updated_at**——被检索到不等于内容发生变化，
        否则「最近更新」会被检索行为污染，recency 通道随即失真。
        """
        ids = [int(i) for i in mem_ids]
        if not ids:
            return
        placeholders = ",".join("?" * len(ids))
        with self._lock:
            self._conn.execute(
                f"UPDATE memory SET hits=hits+1 WHERE id IN ({placeholders})", ids
            )
            self._conn.commit()

    # ----- memory_control -----
    def add_blacklist(self, keyword: str) -> None:
        now = datetime.now().isoformat()
        with self._lock:
            self._conn.execute(
                "INSERT OR IGNORE INTO memory_blacklist(keyword, created_at) VALUES(?,?)",
                (keyword, now),
            )
            self._conn.commit()

    def is_blacklisted(self, text: str) -> bool:
        with self._lock:
            rows = self._conn.execute(
                "SELECT keyword FROM memory_blacklist"
            ).fetchall()
        return any(kw in text for (kw,) in rows)

    def delete_by_keyword(self, keyword: str) -> int:
        now = datetime.now().isoformat()
        # LIKE 通配符按字面匹配（ESCAPE）：关键词里的 % / _ 不展开——
        # 否则用户误输入 "%" 会一次性清空全部记忆（2026-09-06 审查修复）
        escaped = _escape_like(keyword)
        with self._lock:
            cur = self._conn.execute(
                "DELETE FROM memory WHERE content LIKE ? ESCAPE '\\'",
                (f"%{escaped}%",),
            )
            deleted = cur.rowcount
            self._conn.execute(
                "INSERT OR IGNORE INTO memory_blacklist(keyword, created_at) VALUES(?,?)",
                (keyword, now),
            )
            self._conn.commit()
            return deleted

    def blacklist(self) -> List[str]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT keyword FROM memory_blacklist ORDER BY id"
            ).fetchall()
        return [r["keyword"] for r in rows]

    # ----- 生命周期 -----
    def close(self) -> None:
        with self._lock:
            self._conn.close()
