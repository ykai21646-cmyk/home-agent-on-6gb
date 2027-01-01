"""数据库连接与表结构。

开发和测试用 SQLite（Python 自带，不新增依赖），生产换 MySQL，Redis 做会话缓存。
表结构按 MySQL 能直接迁移的方式设计，
所以这里只用两边都有的能力：主键、唯一索引、条件 UPDATE、INSERT 冲突忽略。

几个约定：
- 时间一律存墙上时间 time.time()（秒，浮点）。time.monotonic() 重启后从头计，落库后就没意义了。
- 连接用 autocommit（isolation_level=None）：每条语句自己就是一个事务。
  我们的并发正确性靠“单条条件 UPDATE”和“唯一索引”，不靠长事务。
- check_same_thread=False：FastAPI 的测试客户端会在另一个线程里跑应用。
  生产上 MySQL 用连接池，每个请求借一个连接，不会共享。
"""

from __future__ import annotations

import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS sessions (
    id           TEXT PRIMARY KEY,
    user_id      TEXT NOT NULL,
    app_id       TEXT NOT NULL,
    created_at   REAL NOT NULL,
    last_active  REAL NOT NULL
);

-- 一行 = 一轮对话。messages 是这一轮发给模型的消息（JSON 数组，ChatMessage.to_dict 格式）：
-- user → [assistant(tool_calls) → tool …]* → assistant(最终回复)
-- 按“轮”存，裁剪历史时才能整轮丢弃，不会把 tool_calls 和对应的 tool 结果拆开。
CREATE TABLE IF NOT EXISTS turns (
    session_id   TEXT NOT NULL,
    turn_no      INTEGER NOT NULL,
    messages     TEXT NOT NULL,
    created_at   REAL NOT NULL,
    PRIMARY KEY (session_id, turn_no)
);

CREATE TABLE IF NOT EXISTS operations (
    operation_id  TEXT PRIMARY KEY,
    card_id       TEXT NOT NULL UNIQUE,
    user_id       TEXT NOT NULL,
    app_id        TEXT NOT NULL,
    lang          TEXT NOT NULL,
    device_id     TEXT NOT NULL,
    props         TEXT NOT NULL,              -- JSON：ref -> 物模型值
    summary       TEXT NOT NULL DEFAULT '',   -- 给通知用的一句话，如“书房门锁的提示音音量 → 3”
    status        TEXT NOT NULL,
    message_key   TEXT NOT NULL DEFAULT '',
    request_id    TEXT,
    report_seq    INTEGER NOT NULL DEFAULT 0,
    created_at    REAL NOT NULL,
    expires_at    REAL NOT NULL,              -- 卡片确认的截止时间
    dispatched_at REAL,                       -- 下发时间，pending_wake 超时从这里算
    updated_at    REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_operations_device_status ON operations (device_id, status);

-- 幂等记录：同一张卡片、同一个 key 只保留第一次的结果
CREATE TABLE IF NOT EXISTS action_responses (
    card_id          TEXT NOT NULL,
    idempotency_key  TEXT NOT NULL,
    response         TEXT NOT NULL,           -- ActionResponse JSON
    created_at       REAL NOT NULL,
    PRIMARY KEY (card_id, idempotency_key)
);

-- 通知收件箱。dedupe_key 唯一 = “同一个操作的同一种结果只通知一次”，靠索引保证，不靠调用方小心
CREATE TABLE IF NOT EXISTS notifications (
    seq              INTEGER PRIMARY KEY AUTOINCREMENT,
    notification_id  TEXT NOT NULL UNIQUE,
    dedupe_key       TEXT NOT NULL UNIQUE,
    user_id          TEXT NOT NULL,
    app_id           TEXT NOT NULL,
    kind             TEXT NOT NULL,
    operation_id     TEXT NOT NULL,
    card_id          TEXT NOT NULL,
    device_id        TEXT NOT NULL,
    title            TEXT NOT NULL,
    body             TEXT NOT NULL,
    created_at       REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_notifications_user_seq ON notifications (user_id, seq);
"""


def connect(path: str = ":memory:") -> sqlite3.Connection:
    """打开数据库并建表（幂等）。path=":memory:" 时是进程内的临时库，测试用。"""
    if path != ":memory:":
        Path(path).parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path, check_same_thread=False, isolation_level=None)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA busy_timeout = 5000")
    if path != ":memory:":
        conn.execute("PRAGMA journal_mode = WAL")  # 多个连接（模拟多实例）读写同一个文件
    conn.executescript(SCHEMA)
    return conn


@contextmanager
def transaction(conn: sqlite3.Connection) -> Iterator[None]:
    """把多条写放进同一个事务：全部成功才提交，任何一条失败全部回滚。

    BEGIN IMMEDIATE 一开始就拿写锁，避免两个连接都读到旧状态再先后写入。
    已经在事务里时直接复用外层事务（嵌套调用不会提前提交）。
    MySQL 对应：START TRANSACTION … COMMIT / ROLLBACK。
    """
    if conn.in_transaction:
        yield
        return
    conn.execute("BEGIN IMMEDIATE")
    try:
        yield
    except BaseException:
        conn.execute("ROLLBACK")
        raise
    conn.execute("COMMIT")
