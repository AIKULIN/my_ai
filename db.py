import os
import sqlite3
from datetime import datetime
from typing import List, Dict, Any, Optional, Tuple

import redis as redislib

def _ensure_dir(path: str):
    d = os.path.dirname(os.path.abspath(path))
    if d and not os.path.exists(d):
        os.makedirs(d, exist_ok=True)


def get_sqlite_conn() -> sqlite3.Connection:
    db_path = os.getenv("SQLITE_PATH", "./chat_memory.db")
    _ensure_dir(db_path)
    conn = sqlite3.connect(db_path, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL;")
    conn.execute("PRAGMA synchronous=NORMAL;")
    return conn


SQL_INIT = """
CREATE TABLE IF NOT EXISTS conversations (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    title TEXT,
    summary TEXT DEFAULT '',
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS messages (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    conversation_id INTEGER NOT NULL,
    role TEXT NOT NULL CHECK(role IN ('system','user','assistant')),
    content TEXT NOT NULL,
    created_at TEXT NOT NULL,
    FOREIGN KEY(conversation_id) REFERENCES conversations(id)
);

CREATE INDEX IF NOT EXISTS idx_messages_conv_created ON messages(conversation_id, created_at);
"""


class DB:
    def __init__(self):
        self.conn = get_sqlite_conn()
        with self.conn:
            self.conn.executescript(SQL_INIT)

    def create_conversation(self, title: str = "新對話") -> int:
        now = datetime.utcnow().isoformat()
        with self.conn:
            cur = self.conn.execute(
                "INSERT INTO conversations(title, summary, created_at) VALUES (?, '', ?)",
                (title, now),
            )
        return cur.lastrowid

    def list_conversations(self, limit: int = 50) -> List[Dict[str, Any]]:
        cur = self.conn.execute(
            "SELECT id, title, substr(summary,1,120) AS summary, created_at FROM conversations ORDER BY id DESC LIMIT ?",
            (limit,),
        )
        return [dict(r) for r in cur.fetchall()]

    def get_conversation(self, cid: int) -> Optional[Dict[str, Any]]:
        cur = self.conn.execute(
            "SELECT id, title, summary, created_at FROM conversations WHERE id=?",
            (cid,),
        )
        row = cur.fetchone()
        return dict(row) if row else None

    def rename_conversation(self, cid: int, title: str):
        with self.conn:
            self.conn.execute("UPDATE conversations SET title=? WHERE id=?", (title, cid))

    def update_summary(self, cid: int, summary: str):
        with self.conn:
            self.conn.execute("UPDATE conversations SET summary=? WHERE id=?", (summary, cid))

    def add_message(self, cid: int, role: str, content: str) -> int:
        now = datetime.utcnow().isoformat()
        with self.conn:
            cur = self.conn.execute(
                "INSERT INTO messages(conversation_id, role, content, created_at) VALUES (?,?,?,?)",
                (cid, role, content, now),
            )
        return cur.lastrowid

    def get_messages(self, cid: int, limit: int = 2000) -> List[Dict[str, Any]]:
        cur = self.conn.execute(
            "SELECT id, role, content, created_at FROM messages WHERE conversation_id=? ORDER BY id ASC LIMIT ?",
            (cid, limit),
        )
        return [dict(r) for r in cur.fetchall()]


class RDS:
    def __init__(self):
        url = os.getenv("REDIS_URL")
        self.enabled = False
        self.r: Optional[redislib.Redis] = None
        if url:
            self.r = redislib.from_url(url, decode_responses=True)
            try:
                self.r.ping()
                self.enabled = True
            except Exception:
                self.enabled = False

    def ratelimit_ok(self, key: str, qps: int = 3) -> bool:
        if not self.enabled:
            return True
        bucket = f"rl:{key}"
        with self.r.pipeline() as p:
            p.incr(bucket, 1)
            p.expire(bucket, 1)
            count, _ = p.execute()
        return int(count) <= qps

    def cache_recent(self, cid: int, role: str, content: str, keep: int = 40):
        if not self.enabled:
            return
        key = f"conv:{cid}:recent"
        self.r.lpush(key, f"{role}|\n{content}")
        self.r.ltrim(key, 0, keep - 1)

    def get_recent(self, cid: int, count: int = 40) -> List[Tuple[str, str]]:
        if not self.enabled:
            return []
        key = f"conv:{cid}:recent"
        vals = self.r.lrange(key, 0, count - 1)
        out = []
        for v in reversed(vals):
            try:
                role, content = v.split("|\n", 1)
                out.append((role, content))
            except Exception:
                pass
        return out
