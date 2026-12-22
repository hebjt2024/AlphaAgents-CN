"""A 股 7x24 新闻 / 公告 / 突发事件持久化存储。

将原先"仅在 LLM 调用时临时抓取的 Markdown 文本"升级为一等公民事件库：
- 跨源指纹去重（``dedup_hash``），同源/转载新闻自动合并，并保留更高权威等级；
- 支持按标的、持仓列表、分类、权威度、影响级别、关键词与时间窗口检索；
- 记录 ``fetched_at`` / ``published_at``，供可观测性与新鲜度告警使用。
"""

from __future__ import annotations

import hashlib
import json
import re
from datetime import timedelta
from typing import Any

from tradingagents.timeutil import now_cn

from .report_store import _connect
from .schema import once_per_db

_CLEAN_RE = re.compile(r"[^\w\u4e00-\u9fff]+")


@once_per_db
def _init_news() -> None:
    with _connect() as conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS news_events (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                dedup_hash TEXT NOT NULL UNIQUE,
                source TEXT NOT NULL,
                source_name TEXT NOT NULL DEFAULT '',
                authority_tier INTEGER NOT NULL DEFAULT 3,
                category TEXT NOT NULL DEFAULT 'news',
                title TEXT NOT NULL,
                summary TEXT NOT NULL DEFAULT '',
                content TEXT NOT NULL DEFAULT '',
                url TEXT NOT NULL DEFAULT '',
                tickers_json TEXT NOT NULL DEFAULT '[]',
                sectors_json TEXT NOT NULL DEFAULT '[]',
                sentiment TEXT NOT NULL DEFAULT 'neutral',
                impact_level TEXT NOT NULL DEFAULT 'low',
                verified_status TEXT NOT NULL DEFAULT 'unverified',
                published_at TEXT NOT NULL,
                fetched_at TEXT NOT NULL,
                is_read INTEGER NOT NULL DEFAULT 0,
                meta_json TEXT NOT NULL DEFAULT '{}'
            )
            """
        )
        conn.execute(
            """
            CREATE INDEX IF NOT EXISTS idx_news_events_pub
            ON news_events(published_at DESC)
            """
        )
        conn.execute(
            """
            CREATE INDEX IF NOT EXISTS idx_news_events_cat_pub
            ON news_events(category, published_at DESC)
            """
        )
        conn.execute(
            """
            CREATE INDEX IF NOT EXISTS idx_news_events_impact_pub
            ON news_events(impact_level, published_at DESC)
            """
        )


def compute_dedup_hash(
    title: str,
    published_at: str = "",
    category: str = "",
) -> str:
    """生成跨源去重指纹：归一标题 + 发布日期（忽略标点空格与来源差异）。"""
    norm_title = _CLEAN_RE.sub("", str(title or "").strip().lower())
    day = str(published_at or "")[:10]
    raw = f"{category.strip().lower()}|{day}|{norm_title[:80]}"
    return hashlib.sha1(raw.encode("utf-8")).hexdigest()[:24]


def _row_to_dict(row) -> dict[str, Any]:
    if row is None:
        return {}
    try:
        tickers = json.loads(row["tickers_json"] or "[]")
    except Exception:
        tickers = []
    try:
        sectors = json.loads(row["sectors_json"] or "[]")
    except Exception:
        sectors = []
    try:
        meta = json.loads(row["meta_json"] or "{}")
    except Exception:
        meta = {}
    return {
        "id": int(row["id"]),
        "dedup_hash": row["dedup_hash"],
        "source": row["source"],
        "source_name": row["source_name"],
        "authority_tier": int(row["authority_tier"]),
        "category": row["category"],
        "title": row["title"],
        "summary": row["summary"],
        "content": row["content"],
        "url": row["url"],
        "tickers": tickers if isinstance(tickers, list) else [],
        "sectors": sectors if isinstance(sectors, list) else [],
        "sentiment": row["sentiment"],
        "impact_level": row["impact_level"],
        "verified_status": row["verified_status"],
        "published_at": row["published_at"],
        "fetched_at": row["fetched_at"],
        "is_read": bool(row["is_read"]),
        "meta": meta if isinstance(meta, dict) else {},
    }


def upsert_news_events(events: list[dict[str, Any]]) -> dict[str, int]:
    """批量写入新闻/公告事件；同指纹自动合并标的、板块与更高权威信源。"""
    _init_news()
    if not events:
        return {"inserted": 0, "deduplicated": 0, "total": 0}

    now_iso = now_cn().replace(tzinfo=None).isoformat(timespec="seconds")
    inserted = 0
    deduplicated = 0

    with _connect() as conn:
        for item in events:
            title = str(item.get("title") or "").strip()
            if not title:
                continue
            published_at = str(item.get("published_at") or now_iso).strip()
            category = str(item.get("category") or "news").strip()
            dedup_hash = str(
                item.get("dedup_hash")
                or compute_dedup_hash(title, published_at, category)
            )
            tickers = sorted(
                {str(t).strip() for t in (item.get("tickers") or []) if str(t).strip()}
            )
            sectors = sorted(
                {str(s).strip() for s in (item.get("sectors") or []) if str(s).strip()}
            )
            authority_tier = max(1, min(4, int(item.get("authority_tier") or 3)))
            source = str(item.get("source") or "unknown").strip()
            source_name = str(item.get("source_name") or source).strip()
            summary = str(item.get("summary") or "").strip()
            content = str(item.get("content") or "").strip()
            url = str(item.get("url") or "").strip()
            sentiment = str(item.get("sentiment") or "neutral").strip()
            impact_level = str(item.get("impact_level") or "low").strip()
            verified_status = str(item.get("verified_status") or "unverified").strip()
            meta = item.get("meta") if isinstance(item.get("meta"), dict) else {}

            existing = conn.execute(
                "SELECT * FROM news_events WHERE dedup_hash = ?", (dedup_hash,)
            ).fetchone()
            if existing is None:
                conn.execute(
                    """
                    INSERT INTO news_events
                        (dedup_hash, source, source_name, authority_tier, category,
                         title, summary, content, url, tickers_json, sectors_json,
                         sentiment, impact_level, verified_status, published_at,
                         fetched_at, is_read, meta_json)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0, ?)
                    """,
                    (
                        dedup_hash,
                        source,
                        source_name,
                        authority_tier,
                        category,
                        title,
                        summary,
                        content,
                        url,
                        json.dumps(tickers, ensure_ascii=False),
                        json.dumps(sectors, ensure_ascii=False),
                        sentiment,
                        impact_level,
                        verified_status,
                        published_at,
                        str(item.get("fetched_at") or now_iso),
                        json.dumps(meta, ensure_ascii=False),
                    ),
                )
                inserted += 1
            else:
                # 合并去重：合并关联标的/板块，若新来源更权威或正文更完整则升级
                deduplicated += 1
                old = _row_to_dict(existing)
                merged_tickers = sorted(set(old["tickers"]) | set(tickers))
                merged_sectors = sorted(set(old["sectors"]) | set(sectors))
                merged_meta = dict(old["meta"])
                merged_meta.update(meta)
                alt_sources = set(merged_meta.get("also_seen_in") or [])
                if source_name and source_name != old["source_name"]:
                    alt_sources.add(source_name)
                if alt_sources:
                    merged_meta["also_seen_in"] = sorted(alt_sources)

                upgrade_authority = authority_tier < old["authority_tier"]
                new_tier = min(authority_tier, old["authority_tier"])
                new_source = source if upgrade_authority else old["source"]
                new_source_name = source_name if upgrade_authority else old["source_name"]
                new_verified = verified_status if upgrade_authority else old["verified_status"]
                new_content = content if len(content) > len(old["content"]) else old["content"]
                new_summary = summary if len(summary) > len(old["summary"]) else old["summary"]
                new_url = url or old["url"]
                impact_rank = {"high": 3, "medium": 2, "low": 1}
                new_impact = (
                    impact_level
                    if impact_rank.get(impact_level, 1) > impact_rank.get(old["impact_level"], 1)
                    else old["impact_level"]
                )
                conn.execute(
                    """
                    UPDATE news_events
                    SET source = ?, source_name = ?, authority_tier = ?,
                        summary = ?, content = ?, url = ?,
                        tickers_json = ?, sectors_json = ?,
                        impact_level = ?, verified_status = ?,
                        fetched_at = ?, meta_json = ?
                    WHERE id = ?
                    """,
                    (
                        new_source,
                        new_source_name,
                        new_tier,
                        new_summary,
                        new_content,
                        new_url,
                        json.dumps(merged_tickers, ensure_ascii=False),
                        json.dumps(merged_sectors, ensure_ascii=False),
                        new_impact,
                        new_verified,
                        now_iso,
                        json.dumps(merged_meta, ensure_ascii=False),
                        old["id"],
                    ),
                )

    return {
        "inserted": inserted,
        "deduplicated": deduplicated,
        "total": inserted + deduplicated,
    }


def list_news_events(
    *,
    ticker: str | None = None,
    tickers: list[str] | None = None,
    category: str | None = None,
    source: str | None = None,
    impact_level: str | None = None,
    max_authority_tier: int | None = None,
    q: str | None = None,
    since: str | None = None,
    until: str | None = None,
    unread_only: bool = False,
    limit: int = 50,
    offset: int = 0,
) -> list[dict[str, Any]]:
    """按多维度筛选新闻/公告事件（时间倒序）。"""
    _init_news()
    clauses: list[str] = []
    params: list[Any] = []

    if ticker:
        clauses.append("tickers_json LIKE ?")
        params.append(f'%"{str(ticker).strip()}"%')
    if tickers:
        clean = [str(t).strip() for t in tickers if str(t).strip()]
        if clean:
            sub = " OR ".join("tickers_json LIKE ?" for _ in clean)
            clauses.append(f"({sub})")
            params.extend(f'%"{t}"%' for t in clean)
    if category:
        clauses.append("category = ?")
        params.append(str(category).strip())
    if source:
        clauses.append("source = ?")
        params.append(str(source).strip())
    if impact_level:
        clauses.append("impact_level = ?")
        params.append(str(impact_level).strip())
    if max_authority_tier is not None:
        clauses.append("authority_tier <= ?")
        params.append(int(max_authority_tier))
    if q:
        pattern = f"%{str(q).strip()}%"
        clauses.append("(title LIKE ? OR summary LIKE ? OR content LIKE ? OR sectors_json LIKE ?)")
        params.extend([pattern, pattern, pattern, pattern])
    if since:
        clauses.append("published_at >= ?")
        params.append(str(since).strip())
    if until:
        clauses.append("published_at <= ?")
        params.append(str(until).strip())
    if unread_only:
        clauses.append("is_read = 0")

    where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    limit = max(1, min(int(limit), 500))
    offset = max(0, int(offset))

    with _connect() as conn:
        rows = conn.execute(
            f"""
            SELECT * FROM news_events
            {where}
            ORDER BY published_at DESC, authority_tier ASC, id DESC
            LIMIT ? OFFSET ?
            """,
            (*params, limit, offset),
        ).fetchall()
    return [_row_to_dict(row) for row in rows]


def mark_news_read(event_id: int, is_read: bool = True) -> bool:
    _init_news()
    with _connect() as conn:
        cur = conn.execute(
            "UPDATE news_events SET is_read = ? WHERE id = ?",
            (1 if is_read else 0, int(event_id)),
        )
    return cur.rowcount > 0


def mark_all_news_read(ticker: str | None = None) -> int:
    _init_news()
    with _connect() as conn:
        if ticker:
            cur = conn.execute(
                "UPDATE news_events SET is_read = 1 WHERE is_read = 0 AND tickers_json LIKE ?",
                (f'%"{str(ticker).strip()}"%',),
            )
        else:
            cur = conn.execute(
                "UPDATE news_events SET is_read = 1 WHERE is_read = 0"
            )
    return int(cur.rowcount)


def news_stats() -> dict[str, Any]:
    """返回消息中心统计与最新采集时间戳（用于可观测性与新鲜度检查）。"""
    _init_news()
    with _connect() as conn:
        total = int(conn.execute("SELECT COUNT(*) FROM news_events").fetchone()[0])
        unread = int(
            conn.execute(
                "SELECT COUNT(*) FROM news_events WHERE is_read = 0"
            ).fetchone()[0]
        )
        high_impact = int(
            conn.execute(
                "SELECT COUNT(*) FROM news_events WHERE impact_level = 'high' AND is_read = 0"
            ).fetchone()[0]
        )
        latest = conn.execute(
            "SELECT MAX(published_at) AS latest_pub, MAX(fetched_at) AS latest_fetch FROM news_events"
        ).fetchone()
        cat_rows = conn.execute(
            "SELECT category, COUNT(*) AS cnt FROM news_events GROUP BY category"
        ).fetchall()
        tier_rows = conn.execute(
            "SELECT authority_tier, COUNT(*) AS cnt FROM news_events GROUP BY authority_tier"
        ).fetchall()
    return {
        "total": total,
        "unread": unread,
        "unread_high_impact": high_impact,
        "latest_published_at": latest["latest_pub"] if latest else None,
        "latest_fetched_at": latest["latest_fetch"] if latest else None,
        "by_category": {str(r["category"]): int(r["cnt"]) for r in cat_rows},
        "by_authority_tier": {str(r["authority_tier"]): int(r["cnt"]) for r in tier_rows},
    }


def purge_old_news(days: int = 30) -> int:
    """清理超过 N 天的旧消息，控制 SQLite 体积。"""
    _init_news()
    cutoff = (
        now_cn().replace(tzinfo=None) - timedelta(days=max(1, int(days)))
    ).isoformat(timespec="seconds")
    with _connect() as conn:
        cur = conn.execute(
            "DELETE FROM news_events WHERE published_at < ?", (cutoff,)
        )
    return int(cur.rowcount)


__all__ = [
    "compute_dedup_hash",
    "upsert_news_events",
    "list_news_events",
    "mark_news_read",
    "mark_all_news_read",
    "news_stats",
    "purge_old_news",
]
