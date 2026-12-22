"""A 股多源 7×24 消息聚合与统一事件流服务（P1 核心能力）。

将分散在各个数据源的新闻、电报、公告统一归一化为结构化事件并持久化：

1. **多源并行采集**（不再互斥降级）：
   - 财联社 7×24 电报（T2-一线财经，含正文与精确时间戳）；
   - 巨潮/东财个股正式公告（T1-官方公告，否定语义感知利好/利空分类）；
   - 东财个股新闻（按媒体来源自动评定 T1–T4 权威度）；
   - 央视新闻联播宏观政策（T1-官方政策）。
2. **实体链接与行业映射**：从正文/标题提取 6 位 A 股代码、简称与行业/概念标签。
3. **跨源指纹去重与权威升级**：同一事件由多个渠道报道时自动合并，优先保留高权威信源。
4. **自选股 & 持仓统一事件时间轴**：聚合消息事件 + 盘中告警 + 未来事件日历。
"""

from __future__ import annotations

import logging
import re
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import timedelta
from typing import Any

import pandas as pd

from tradingagents.dataflows import akshare_adapter as adapter
from tradingagents.dataflows.ashare_rules import is_a_share_code, normalize_code
from tradingagents.dataflows.disclosure import classify_announcement, get_announcements
from tradingagents.storage.news_store import (
    list_news_events,
    news_stats,
    upsert_news_events,
)
from tradingagents.timeutil import now_cn, today_cn

logger = logging.getLogger(__name__)

_CODE_RE = re.compile(r"(?<!\d)((?:600|601|603|605|688|689|000|001|002|003|300|301|430|83\d|87\d|920)\d{3})(?!\d)")

_AUTHORITY_TIER_LABELS = {
    1: "T1-官方/公告/监管",
    2: "T2-一线财经电报",
    3: "T3-财经平台/机构",
    4: "T4-一般媒体/社媒",
}


def classify_source_authority(source_name: str, category: str = "news") -> tuple[int, str]:
    """根据信源名称与分类判定权威度等级（1–4）及默认核实状态。"""
    if category == "announcement":
        return 1, "official"
    text = str(source_name or "")
    if any(
        k in text
        for k in (
            "交易所",
            "巨潮",
            "证监会",
            "央行",
            "人民银行",
            "发改委",
            "国务院",
            "财政部",
            "工信部",
            "公告",
            "新华社",
            "央视",
            "CCTV",
        )
    ):
        return 1, "official"
    if any(
        k in text
        for k in (
            "财联社",
            "CLS",
            "证券时报",
            "上海证券报",
            "中国证券报",
            "证券日报",
            "第一财经",
            "界面",
            "澎湃",
            "华尔街见闻",
            "路透",
            "彭博",
        )
    ):
        return 2, "media_reported"
    if any(
        k in text
        for k in ("东方财富", "同花顺", "新浪", "每日经济", "21世纪", "券商", "研报", "互动易", "e互动")
    ):
        return 3, "media_reported"
    return 4, "rumor"


def extract_entities(
    title: str,
    content: str = "",
    hint_tickers: list[str] | None = None,
) -> tuple[list[str], list[str]]:
    """从标题与正文中提取关联 A 股代码与行业/概念标签。"""
    text = f"{title} {content}"
    tickers: set[str] = {
        normalize_code(t) for t in (hint_tickers or []) if is_a_share_code(normalize_code(t))
    }
    for match in _CODE_RE.findall(text):
        code = normalize_code(match)
        if is_a_share_code(code):
            tickers.add(code)

    # 通过内置简称映射补全常见重点标的（无需网络）
    name_map = getattr(adapter, "_CHINESE_NAME_MAP", {}) or {}
    for name, code in name_map.items():
        if len(name) >= 2 and name in text and is_a_share_code(code):
            tickers.add(code)

    sectors: set[str] = set()
    try:
        from tradingagents.services.sector_graph import detect_sectors_in_text

        sectors.update(detect_sectors_in_text(text))
    except Exception:
        pass
    return sorted(tickers), sorted(sectors)


def _fetch_cls_telegraph(limit: int = 40) -> tuple[list[dict[str, Any]], str]:
    """拉取财联社 7×24 实时电报（含正文与精确时间）。"""
    try:
        adapter._require_akshare()
        cls_func = adapter._ak_func("stock_news_global_cls", "stock_info_global_cls")
        if cls_func is None:
            return [], "当前 AkShare 版本无财联社电报接口"
        df = adapter.retry_with_backoff(
            lambda: cls_func(),
            max_retries=1,
            base_delay=1.5,
            timeout=20,
            use_timeout=True,
        )
        if df is None or df.empty:
            return [], ""
        work = df.copy()
        date_col = next((c for c in ("发布日期", "日期", "date") if c in work.columns), None)
        time_col = next((c for c in ("发布时间", "时间", "time") if c in work.columns), None)
        title_col = next((c for c in ("标题", "title") if c in work.columns), None)
        content_col = next((c for c in ("内容", "content", "摘要") if c in work.columns), None)
        if date_col:
            raw = work[date_col].astype(str)
            if time_col:
                raw = raw + " " + work[time_col].astype(str)
            work["_dt"] = pd.to_datetime(raw, errors="coerce")
            work = work.dropna(subset=["_dt"]).sort_values("_dt", ascending=False)
        else:
            work["_dt"] = pd.Timestamp(now_cn().replace(tzinfo=None))

        events: list[dict[str, Any]] = []
        for _, row in work.head(max(1, int(limit))).iterrows():
            body = str(row.get(content_col, "") or "").strip() if content_col else ""
            title = str(row.get(title_col, "") or "").strip() if title_col else ""
            if not title and body:
                title = body[:64] + ("..." if len(body) > 64 else "")
            if not title:
                continue
            cls_info = classify_announcement(title, body[:200])
            tickers, sectors = extract_entities(title, body)
            pub_iso = pd.Timestamp(row["_dt"]).strftime("%Y-%m-%dT%H:%M:%S")
            events.append(
                {
                    "source": "cls_telegraph",
                    "source_name": "财联社电报",
                    "authority_tier": 2,
                    "category": "telegraph",
                    "title": title,
                    "summary": body[:240],
                    "content": body[:1500],
                    "url": "",
                    "tickers": tickers,
                    "sectors": sectors,
                    "sentiment": cls_info["impact"],
                    "impact_level": cls_info["level"],
                    "verified_status": "media_reported",
                    "published_at": pub_iso,
                    "meta": {"categories": cls_info["categories"]},
                }
            )
        return events, ""
    except Exception as exc:
        logger.warning("财联社电报采集失败: %s", exc)
        return [], f"财联社电报采集失败：{type(exc).__name__}: {exc}"


def _fetch_cctv_macro(limit: int = 12) -> tuple[list[dict[str, Any]], str]:
    """拉取央视新闻联播宏观政策要点。"""
    try:
        adapter._require_akshare()
        cctv_func = adapter._ak_func("alternative_news_cctv", "news_cctv")
        if cctv_func is None:
            return [], ""
        today_str = today_cn().strftime("%Y%m%d")

        def _call():
            try:
                return cctv_func(date=today_str)
            except TypeError:
                return cctv_func()

        df = adapter.retry_with_backoff(
            _call, max_retries=1, base_delay=1.5, timeout=25, use_timeout=True
        )
        if df is None or df.empty:
            return [], ""
        events: list[dict[str, Any]] = []
        date_col = next((c for c in ("date", "日期") if c in df.columns), None)
        for _, row in df.head(max(1, int(limit))).iterrows():
            title = str(row.get("title", row.get("标题", "")) or "").strip()
            body = str(row.get("content", row.get("内容", "")) or "").strip()
            if not title:
                continue
            pub_raw = str(row.get(date_col, "") or "") if date_col else today_cn().isoformat()
            try:
                pub_iso = pd.Timestamp(pub_raw).strftime("%Y-%m-%dT19:00:00")
            except Exception:
                pub_iso = f"{today_cn().isoformat()}T19:00:00"
            cls_info = classify_announcement(title, body[:200])
            tickers, sectors = extract_entities(title, body)
            events.append(
                {
                    "source": "cctv_news",
                    "source_name": "央视新闻联播",
                    "authority_tier": 1,
                    "category": "macro",
                    "title": title,
                    "summary": body[:240],
                    "content": body[:1500],
                    "url": "",
                    "tickers": tickers,
                    "sectors": sectors,
                    "sentiment": cls_info["impact"],
                    "impact_level": "medium" if cls_info["level"] == "low" else cls_info["level"],
                    "verified_status": "official",
                    "published_at": pub_iso,
                    "meta": {"categories": cls_info["categories"]},
                }
            )
        return events, ""
    except Exception as exc:
        logger.debug("央视新闻联播采集失败: %s", exc)
        return [], f"央视新闻联播采集失败：{type(exc).__name__}"


def _fetch_ticker_announcements(
    ticker: str, days: int = 14, limit: int = 20
) -> tuple[list[dict[str, Any]], str]:
    """拉取单只股票正式公告并转为统一事件。"""
    code = normalize_code(ticker)
    if not is_a_share_code(code):
        return [], ""
    res = get_announcements(code, days=days, limit=limit)
    if not res.get("success"):
        return [], str(res.get("message") or "")
    events: list[dict[str, Any]] = []
    for item in res.get("items") or []:
        title = str(item.get("title") or "").strip()
        if not title:
            continue
        pub_date = str(item.get("date") or today_cn().isoformat())[:10]
        tickers, sectors = extract_entities(title, str(item.get("type") or ""), [code])
        events.append(
            {
                "source": "cninfo_announcement",
                "source_name": "交易所/巨潮公告",
                "authority_tier": 1,
                "category": "announcement",
                "title": title,
                "summary": f"[{item.get('type') or '公告'}] {title}",
                "content": f"公告类型：{item.get('type') or '-'}；分类：{'/'.join(item.get('categories') or [])}",
                "url": str(item.get("url") or ""),
                "tickers": tickers,
                "sectors": sectors,
                "sentiment": str(item.get("impact") or "neutral"),
                "impact_level": str(item.get("level") or "low"),
                "verified_status": "official",
                "published_at": f"{pub_date}T17:30:00",
                "meta": {
                    "announcement_type": item.get("type") or "",
                    "categories": item.get("categories") or [],
                    "stock_name": item.get("name") or "",
                },
            }
        )
    return events, ""


def _fetch_ticker_stock_news(
    ticker: str, limit: int = 15
) -> tuple[list[dict[str, Any]], str]:
    """拉取单只股票东财个股新闻并转为带时间戳、权威分级的统一事件。"""
    code = normalize_code(ticker)
    if not is_a_share_code(code):
        return [], ""
    try:
        adapter._require_akshare()
        df = adapter.retry_with_backoff(
            lambda: adapter.ak.stock_news_em(symbol=code),
            max_retries=1,
            base_delay=1.5,
        )
        if df is None or df.empty:
            return [], ""
        work = df.copy()
        time_col = "发布时间" if "发布时间" in work.columns else ("日期" if "日期" in work.columns else None)
        if time_col:
            work["_dt"] = pd.to_datetime(work[time_col], errors="coerce")
            work = work.dropna(subset=["_dt"]).sort_values("_dt", ascending=False)
        else:
            work["_dt"] = pd.Timestamp(now_cn().replace(tzinfo=None))

        events: list[dict[str, Any]] = []
        for _, row in work.head(max(1, int(limit))).iterrows():
            title = str(row.get("新闻标题", row.get("标题", "")) or "").strip()
            if not title:
                continue
            body = str(row.get("新闻内容", row.get("内容", "")) or "").strip()
            src_name = str(row.get("文章来源", row.get("source", "东方财富")) or "东方财富").strip()
            url = str(row.get("新闻链接", row.get("url", "")) or "").strip()
            tier, verified = classify_source_authority(src_name, "stock_news")
            cls_info = classify_announcement(title, body[:200])
            tickers, sectors = extract_entities(title, body, [code])
            pub_iso = pd.Timestamp(row["_dt"]).strftime("%Y-%m-%dT%H:%M:%S")
            events.append(
                {
                    "source": "eastmoney_news",
                    "source_name": src_name,
                    "authority_tier": tier,
                    "category": "stock_news",
                    "title": title,
                    "summary": body[:240],
                    "content": body[:1500],
                    "url": url,
                    "tickers": tickers,
                    "sectors": sectors,
                    "sentiment": cls_info["impact"],
                    "impact_level": cls_info["level"],
                    "verified_status": verified,
                    "published_at": pub_iso,
                    "meta": {"categories": cls_info["categories"]},
                }
            )
        return events, ""
    except Exception as exc:
        logger.debug("个股新闻采集失败 %s: %s", code, exc)
        return [], f"个股新闻采集失败({code})：{type(exc).__name__}"


def ingest_news_batch(
    *,
    tickers: list[str] | None = None,
    include_cls: bool = True,
    include_cctv: bool = False,
    include_announcements: bool = True,
    include_stock_news: bool = True,
    max_tickers: int = 12,
) -> dict[str, Any]:
    """并行从多渠道拉取新闻/电报/公告，去重入库并返回统计。"""
    clean_tickers: list[str] = []
    for t in tickers or []:
        code = normalize_code(str(t))
        if is_a_share_code(code) and code not in clean_tickers:
            clean_tickers.append(code)
    clean_tickers = clean_tickers[: max(0, int(max_tickers))]

    tasks: list[tuple[str, Any]] = []
    if include_cls:
        tasks.append(("cls_telegraph", lambda: _fetch_cls_telegraph(limit=40)))
    if include_cctv:
        tasks.append(("cctv_news", lambda: _fetch_cctv_macro(limit=12)))
    for code in clean_tickers:
        if include_announcements:
            tasks.append(
                (f"announcement:{code}", lambda c=code: _fetch_ticker_announcements(c))
            )
        if include_stock_news:
            tasks.append(
                (f"stock_news:{code}", lambda c=code: _fetch_ticker_stock_news(c))
            )

    all_events: list[dict[str, Any]] = []
    warnings: list[str] = []
    sources_ok: list[str] = []

    if tasks:
        with ThreadPoolExecutor(max_workers=min(6, len(tasks))) as pool:
            fmap = {pool.submit(fn): label for label, fn in tasks}
            for future in as_completed(fmap):
                label = fmap[future]
                try:
                    evts, warn = future.result()
                    if evts:
                        all_events.extend(evts)
                        sources_ok.append(label)
                    if warn:
                        warnings.append(warn)
                except Exception as exc:
                    warnings.append(f"{label} 采集异常：{type(exc).__name__}: {exc}")

    counts = upsert_news_events(all_events)
    return {
        "success": bool(sources_ok or counts["total"] > 0 or not warnings),
        "fetched_at": now_cn().replace(tzinfo=None).isoformat(timespec="seconds"),
        "sources_ok": sources_ok,
        "tickers": clean_tickers,
        **counts,
        "warnings": warnings,
    }


def collect_user_tickers(owner: str | None = None, account: str | None = None) -> tuple[list[str], set[str]]:
    """收集用户的自选股与持仓代码，返回 ``(all_tickers, holding_tickers)``。"""
    from tradingagents.storage import list_positions, list_watchlist

    watchlist_codes = [
        normalize_code(str(item.get("ticker") or ""))
        for item in (list_watchlist(owner) or [])
    ]
    acc_name = account or (f"默认账户@{owner}" if owner else "默认账户")
    try:
        holding_codes = [
            normalize_code(str(pos.get("ticker") or ""))
            for pos in (list_positions(acc_name) or [])
            if float(pos.get("quantity") or 0) > 0
        ]
    except Exception:
        holding_codes = []

    holdings = {c for c in holding_codes if is_a_share_code(c)}
    combined = sorted(
        {c for c in watchlist_codes if is_a_share_code(c)} | holdings
    )
    return combined, holdings


def build_unified_timeline(
    *,
    owner: str | None = None,
    account: str | None = None,
    tickers: list[str] | None = None,
    days: int = 7,
    limit: int = 80,
    include_macro: bool = True,
    include_alerts: bool = True,
    only_high_impact: bool = False,
) -> dict[str, Any]:
    """构建自选股 + 持仓的统一事件时间轴（新闻/公告/告警聚合、标明持仓归属）。"""
    user_tickers, holdings = collect_user_tickers(owner=owner, account=account)
    target_tickers = (
        sorted({normalize_code(t) for t in tickers if is_a_share_code(normalize_code(t))})
        if tickers
        else user_tickers
    )
    since = (
        now_cn().replace(tzinfo=None) - timedelta(days=max(1, int(days)))
    ).isoformat(timespec="seconds")

    timeline: list[dict[str, Any]] = []
    seen_ids: set[int] = set()

    # 1) 关联自选/持仓的新闻与公告
    if target_tickers:
        for ev in list_news_events(
            tickers=target_tickers,
            since=since,
            impact_level="high" if only_high_impact else None,
            limit=limit,
        ):
            seen_ids.add(ev["id"])
            matched_holdings = sorted(set(ev["tickers"]) & holdings)
            timeline.append(
                {
                    **ev,
                    "event_kind": "news",
                    "authority_label": _AUTHORITY_TIER_LABELS.get(
                        ev["authority_tier"], "T3"
                    ),
                    "affects_holdings": bool(matched_holdings),
                    "affected_holdings": matched_holdings,
                }
            )

    # 2) 宏观/7×24 重要快讯
    if include_macro:
        for ev in list_news_events(
            since=since,
            max_authority_tier=2,
            impact_level="high" if only_high_impact else None,
            limit=min(30, limit),
        ):
            if ev["id"] in seen_ids:
                continue
            if ev["category"] not in ("telegraph", "macro") and target_tickers:
                continue
            seen_ids.add(ev["id"])
            matched_holdings = sorted(set(ev["tickers"]) & holdings)
            timeline.append(
                {
                    **ev,
                    "event_kind": "news",
                    "authority_label": _AUTHORITY_TIER_LABELS.get(
                        ev["authority_tier"], "T2"
                    ),
                    "affects_holdings": bool(matched_holdings),
                    "affected_holdings": matched_holdings,
                }
            )

    # 3) 盘中/持仓告警事件
    if include_alerts:
        try:
            from tradingagents.storage.alert_store import list_alert_events

            alerts = list_alert_events(limit=min(40, limit), owner=owner)
            for al in alerts:
                code = normalize_code(str(al.get("ticker") or ""))
                if target_tickers and code not in target_tickers:
                    continue
                created = str(al.get("created_at") or "")
                if created and created < since:
                    continue
                level = "high" if al.get("level") == "danger" else "medium"
                if only_high_impact and level != "high":
                    continue
                timeline.append(
                    {
                        "id": f"alert-{al.get('id')}",
                        "event_kind": "alert",
                        "source": "alert_engine",
                        "source_name": "盘中告警",
                        "authority_tier": 1,
                        "authority_label": "系统实时告警",
                        "category": str(al.get("rule_type") or "alert"),
                        "title": str(al.get("message") or ""),
                        "summary": str(al.get("message") or ""),
                        "content": "",
                        "url": "",
                        "tickers": [code] if code else [],
                        "sectors": [],
                        "sentiment": "negative" if al.get("level") == "danger" else "neutral",
                        "impact_level": level,
                        "verified_status": "official",
                        "published_at": created,
                        "is_read": bool(al.get("acknowledged")),
                        "affects_holdings": code in holdings,
                        "affected_holdings": [code] if code in holdings else [],
                    }
                )
        except Exception as exc:
            logger.debug("加载告警时间轴失败: %s", exc)

    timeline.sort(
        key=lambda item: (
            str(item.get("published_at") or ""),
            1 if item.get("affects_holdings") else 0,
            -int(item.get("authority_tier") or 3),
        ),
        reverse=True,
    )
    timeline = timeline[: max(1, int(limit))]
    return {
        "success": True,
        "generated_at": now_cn().replace(tzinfo=None).isoformat(timespec="seconds"),
        "tickers": target_tickers,
        "holdings": sorted(holdings),
        "total": len(timeline),
        "holdings_related_count": sum(
            1 for item in timeline if item.get("affects_holdings")
        ),
        "items": timeline,
        "stats": news_stats(),
    }


def get_news_freshness() -> dict[str, Any]:
    """返回消息库新鲜度指标（供 /readyz 与 /metrics 暴露）。"""
    st = news_stats()
    latest_fetch = st.get("latest_fetched_at")
    lag_seconds: float | None = None
    if latest_fetch:
        try:
            delta = now_cn().replace(tzinfo=None) - pd.Timestamp(latest_fetch).to_pydatetime()
            lag_seconds = max(0.0, round(delta.total_seconds(), 1))
        except Exception:
            lag_seconds = None
    return {
        **st,
        "fetch_lag_seconds": lag_seconds,
        "stale": bool(lag_seconds is not None and lag_seconds > 3600),
    }


__all__ = [
    "classify_source_authority",
    "extract_entities",
    "ingest_news_batch",
    "collect_user_tickers",
    "build_unified_timeline",
    "get_news_freshness",
]
