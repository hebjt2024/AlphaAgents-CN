"""基于 SQLite 的报告存储。

不引入额外依赖，使用 Python 标准库 sqlite3。
数据库路径可通过环境变量 TA_DB_PATH 覆盖，默认 <repo>/data/tradingagents.db。
"""

from __future__ import annotations

import json
import os
import sqlite3
import threading
import time
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path
from typing import Any


def db_path() -> Path:
    override = os.getenv("TA_DB_PATH")
    if override:
        return Path(override).expanduser().resolve()
    # 默认放在当前工作目录下的 data/，与 CLI 的 eval_results 行为保持一致。
    return Path.cwd() / "data" / "tradingagents.db"


@contextmanager
def _connect():
    path = db_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = None
    last_error: Exception | None = None
    # Windows 绑定挂载（G:\ -> /app/data）上 SQLite 的 WAL/-shm 会随机报
    # "disk I/O error"，甚至导致普通读接口失败。这里统一用 DELETE 日志模式，
    # 牺牲一点并发性能换取稳定；小范围自用完全够用。
    for attempt in range(3):
        try:
            conn = sqlite3.connect(path, timeout=30)
            conn.row_factory = sqlite3.Row
            conn.execute("PRAGMA journal_mode=DELETE")
            conn.execute("PRAGMA synchronous=NORMAL")
            break
        except sqlite3.OperationalError as exc:
            last_error = exc
            if conn is not None:
                try:
                    conn.close()
                except Exception:
                    pass
                conn = None
            time.sleep(0.2 * (attempt + 1))
    if conn is None:
        raise last_error from None
    try:
        yield conn
        conn.commit()
    finally:
        conn.close()


_INIT_LOCK = threading.Lock()
_INITIALIZED_DBS: set[str] = set()


def init_db() -> None:
    """建表（每个数据库路径只执行一次）。

    WHY 缓存：此前每个存储调用都会 ``CREATE TABLE IF NOT EXISTS`` +
    ``PRAGMA table_info``；鉴权、报告列表等高频路径每个请求都会触发，
    在 DELETE 日志模式下还会反复争抢写锁。
    """
    path = str(db_path())
    if path in _INITIALIZED_DBS:
        return
    with _INIT_LOCK:
        if path in _INITIALIZED_DBS:
            return
        _initialize_schema()
        _INITIALIZED_DBS.add(path)


def _initialize_schema() -> None:
    with _connect() as conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS reports (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                ticker TEXT NOT NULL,
                trade_date TEXT NOT NULL,
                decision TEXT,
                decision_text TEXT,
                reports_json TEXT NOT NULL,
                meta_json TEXT,
                source TEXT DEFAULT 'unknown',
                owner TEXT NOT NULL DEFAULT '',
                created_at TEXT NOT NULL
            )
            """
        )
        columns = {row["name"] for row in conn.execute("PRAGMA table_info(reports)")}
        if "owner" not in columns:
            conn.execute(
                "ALTER TABLE reports ADD COLUMN owner TEXT NOT NULL DEFAULT ''"
            )
        if "archived" not in columns:
            conn.execute(
                "ALTER TABLE reports ADD COLUMN archived INTEGER NOT NULL DEFAULT 0"
            )
        if "is_live_call" not in columns:
            conn.execute(
                "ALTER TABLE reports ADD COLUMN is_live_call INTEGER NOT NULL DEFAULT 1"
            )
        conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_reports_ticker_date "
            "ON reports(ticker, trade_date DESC)"
        )


def _row_to_dict(row: sqlite3.Row) -> dict[str, Any]:
    reports = {}
    try:
        reports = json.loads(row["reports_json"] or "{}")
    except Exception:
        reports = {}
    meta = {}
    try:
        meta = json.loads(row["meta_json"] or "{}")
    except Exception:
        meta = {}
    keys = row.keys()
    return {
        "id": row["id"],
        "ticker": row["ticker"],
        "trade_date": row["trade_date"],
        "decision": row["decision"],
        "decision_text": row["decision_text"],
        "reports": reports,
        "meta": meta,
        "source": row["source"],
        "owner": row["owner"] if "owner" in keys else "",
        "archived": bool(row["archived"]) if "archived" in keys else False,
        "is_live_call": bool(row["is_live_call"]) if "is_live_call" in keys else True,
        "created_at": row["created_at"],
    }


def save_report(
    ticker: str,
    trade_date: str,
    decision: str,
    decision_text: str,
    reports: dict[str, Any],
    source: str = "unknown",
    meta: dict[str, Any] | None = None,
    owner: str = "",
) -> int:
    init_db()
    from tradingagents.timeutil import today_cn

    now = datetime.now().isoformat(timespec="seconds")
    today_iso = today_cn().isoformat()
    # 区分"实时前瞻推荐"（trade_date >= 当天）与"历史回测补跑"（防幸存者/事后美化）
    is_live_call = 1 if str(trade_date or "")[:10] >= today_iso else 0
    with _connect() as conn:
        cursor = conn.execute(
            """
            INSERT INTO reports
                (ticker, trade_date, decision, decision_text, reports_json,
                 meta_json, source, owner, archived, is_live_call, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, 0, ?, ?)
            """,
            (
                ticker,
                trade_date,
                decision,
                decision_text,
                json.dumps(reports, ensure_ascii=False),
                json.dumps(meta or {}, ensure_ascii=False),
                source,
                str(owner or ""),
                is_live_call,
                now,
            ),
        )
        return int(cursor.lastrowid)


def archive_report(report_id: int, reason: str = "") -> bool:
    """软归档报告（防篡改历史战绩：保留审计痕迹而非物理删除）。"""
    init_db()
    with _connect() as conn:
        row = conn.execute(
            "SELECT meta_json FROM reports WHERE id = ?", (int(report_id),)
        ).fetchone()
        if not row:
            return False
        try:
            meta = json.loads(row["meta_json"] or "{}")
        except Exception:
            meta = {}
        meta["archived_at"] = datetime.now().isoformat(timespec="seconds")
        if reason:
            meta["archive_reason"] = str(reason)
        cursor = conn.execute(
            "UPDATE reports SET archived = 1, meta_json = ? WHERE id = ?",
            (json.dumps(meta, ensure_ascii=False), int(report_id)),
        )
    return cursor.rowcount > 0


def list_reports(
    ticker: str | None = None,
    limit: int = 50,
    offset: int = 0,
    owner: str | None = None,
) -> list[dict[str, Any]]:
    init_db()
    limit = max(1, min(int(limit), 200))
    offset = max(0, int(offset))
    clauses = []
    params: list[Any] = []
    if ticker:
        clauses.append("ticker = ?")
        params.append(ticker)
    if owner is not None:
        clauses.append("owner = ?")
        params.append(str(owner))
    sql = "SELECT * FROM reports"
    if clauses:
        sql += " WHERE " + " AND ".join(clauses)
    sql += " ORDER BY created_at DESC, id DESC LIMIT ? OFFSET ?"
    params.extend([limit, offset])
    with _connect() as conn:
        rows = conn.execute(sql, params).fetchall()
    return [_row_to_dict(row) for row in rows]


def list_report_summaries(
    ticker: str | None = None,
    limit: int = 50,
    offset: int = 0,
    owner: str | None = None,
) -> list[dict[str, Any]]:
    """报告列表的轻量查询：不读取/解析 reports_json 与 meta_json。

    WHY：``list_reports`` 每个请求都会 ``SELECT *`` 并把最多 200 条报告的
    完整正文 JSON 解析一遍，返回体可达数 MB；列表页只需要元信息。
    """
    init_db()
    limit = max(1, min(int(limit), 200))
    offset = max(0, int(offset))
    clauses = []
    params: list[Any] = []
    if ticker:
        clauses.append("ticker = ?")
        params.append(ticker)
    if owner is not None:
        clauses.append("owner = ?")
        params.append(str(owner))
    sql = (
        "SELECT id, ticker, trade_date, decision, "
        "SUBSTR(COALESCE(decision_text, ''), 1, 500) AS decision_text, "
        "source, owner, created_at FROM reports"
    )
    if clauses:
        sql += " WHERE " + " AND ".join(clauses)
    sql += " ORDER BY created_at DESC, id DESC LIMIT ? OFFSET ?"
    params.extend([limit, offset])
    with _connect() as conn:
        rows = conn.execute(sql, params).fetchall()
    return [dict(row) for row in rows]


def get_report(
    report_id: int, owner: str | None = None
) -> dict[str, Any] | None:
    init_db()
    with _connect() as conn:
        if owner is None:
            row = conn.execute(
                "SELECT * FROM reports WHERE id = ?", (int(report_id),)
            ).fetchone()
        else:
            row = conn.execute(
                "SELECT * FROM reports WHERE id = ? AND owner = ?",
                (int(report_id), str(owner)),
            ).fetchone()
    return _row_to_dict(row) if row else None


def delete_report(report_id: int, owner: str | None = None) -> bool:
    init_db()
    with _connect() as conn:
        if owner is None:
            cursor = conn.execute(
                "DELETE FROM reports WHERE id = ?", (int(report_id),)
            )
        else:
            cursor = conn.execute(
                "DELETE FROM reports WHERE id = ? AND owner = ?",
                (int(report_id), str(owner)),
            )
        return cursor.rowcount > 0
