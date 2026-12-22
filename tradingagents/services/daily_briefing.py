"""每日盘后投研简报：市场复盘 + 自选股策略预警。

把两个独立快照合并成一份可推送、可复制的 Markdown 简报。
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from tradingagents.timeutil import today_cn as _today_cn


def _top_name(items: list[dict[str, Any]] | None) -> str:
    if not items:
        return ""
    item = items[0] or {}
    name = str(item.get("name") or "")
    change = item.get("change_pct")
    if change is None:
        return name
    return f"{name}（{float(change):+.2f}%）"


def _recent_news_section(
    *,
    owner: str | None = None,
    account: str | None = None,
    hours: int = 24,
) -> dict[str, Any]:
    """从持久化消息中心提取近 N 小时重要快讯、自选/持仓公告与持仓冲击归因。"""
    try:
        from datetime import timedelta

        from tradingagents.services.news_aggregator import collect_user_tickers
        from tradingagents.services.sector_graph import portfolio_news_impact_report
        from tradingagents.storage.news_store import list_news_events
        from tradingagents.timeutil import now_cn

        since = (
            now_cn().replace(tzinfo=None) - timedelta(hours=max(1, int(hours)))
        ).isoformat(timespec="seconds")
        tickers, holdings = collect_user_tickers(owner=owner, account=account)
        macro_news = list_news_events(
            since=since, max_authority_tier=2, limit=8
        )
        watch_news = (
            list_news_events(tickers=tickers, since=since, limit=10)
            if tickers
            else []
        )
        portfolio_impact = portfolio_news_impact_report(
            account=account, owner=owner, days=max(1, hours // 24 or 1), limit=8
        )
        return {
            "macro_news": macro_news,
            "watchlist_news": watch_news,
            "portfolio_impact": portfolio_impact,
            "holdings": sorted(holdings),
        }
    except Exception:
        return {
            "macro_news": [],
            "watchlist_news": [],
            "portfolio_impact": {"items": [], "summary": ""},
            "holdings": [],
        }


def build_daily_briefing(
    date: str | None = None,
    *,
    owner: str | None = None,
    account: str | None = None,
) -> dict[str, Any]:
    """生成每日盘后简报（市场复盘 + 自选股策略预警 + 重要新闻公告 + 持仓冲击）。"""
    from tradingagents.services.market_review import build_market_review
    from tradingagents.services.strategy_alerts import build_strategy_alerts

    review = build_market_review(date)
    alerts = build_strategy_alerts(end_date=date, only_triggered=True)
    news_digest = _recent_news_section(owner=owner, account=account, hours=24)

    review_summary = review.get("summary") or {}
    breadth = review.get("breadth") or {}
    sectors = review.get("sectors") or {}
    concept = sectors.get("concept") or {}
    alert_summary = alerts.get("summary") or {}
    errors = alerts.get("errors") or []

    summary = {
        "tone": review_summary.get("tone") or "未知",
        "up": breadth.get("up", 0),
        "down": breadth.get("down", 0),
        "limit_up": breadth.get("limit_up", 0),
        "limit_down": breadth.get("limit_down", 0),
        "alerts": alert_summary.get("triggered", 0),
        "signals": alert_summary.get("signals", 0),
        "top_sector": _top_name(sectors.get("top")),
        "top_concept": _top_name(concept.get("top")),
        "top_inflow": review_summary.get("top_inflow", ""),
        "top_outflow": review_summary.get("top_outflow", ""),
    }
    success = bool(review.get("success") or alerts.get("items"))
    as_of = (
        review.get("as_of")
        or alerts.get("as_of")
        or _today_cn()
    )
    warnings = list(review.get("warnings") or [])
    if errors:
        warnings.append(f"自选股扫描失败 {len(errors)} 只")
    warnings.extend(alerts.get("warnings") or [])

    result = {
        "success": success,
        "as_of": as_of,
        "requested_date": date[:10] if date else "",
        "summary": summary,
        "review": review,
        "alerts": alerts,
        "news_digest": news_digest,
        "warnings": warnings,
        "generated_at": datetime.now().isoformat(timespec="seconds"),
        "disclaimer": "本简报由规则化策略与实时行情生成，仅供研究参考，不构成投资建议。",
    }
    result["markdown"] = format_daily_briefing_markdown(result)
    return result


def format_daily_briefing_markdown(briefing: dict[str, Any]) -> str:
    """把每日简报格式化为 Markdown。"""
    as_of = briefing.get("as_of") or _today_cn()
    summary = briefing.get("summary") or {}
    review = briefing.get("review") or {}
    alerts = briefing.get("alerts") or {}

    lines = [
        f"# 每日盘后投研简报 {as_of}",
        "",
        "## 今日概览",
        f"- 市场情绪：**{summary.get('tone', '未知')}**"
        f"（上涨 {summary.get('up', 0)} / 下跌 {summary.get('down', 0)}，"
        f"涨停 {summary.get('limit_up', 0)} / 跌停 {summary.get('limit_down', 0)}）",
    ]
    if summary.get("top_sector"):
        lines.append(f"- 行业领涨：{summary['top_sector']}")
    if summary.get("top_concept"):
        lines.append(f"- 概念领涨：{summary['top_concept']}")
    if summary.get("top_inflow"):
        lines.append(f"- 资金净流入：{summary['top_inflow']}")
    if summary.get("top_outflow"):
        lines.append(f"- 资金净流出：{summary['top_outflow']}")
    lines.append(
        f"- 自选股预警：{summary.get('alerts', 0)} 只触发，"
        f"{summary.get('signals', 0)} 个信号"
    )
    lines.append("")

    review_md = review.get("markdown") or ""
    if review_md:
        lines.extend([review_md, ""])

    alerts_md = alerts.get("markdown") or ""
    if not alerts_md:
        from tradingagents.services.strategy_alerts import (
            format_strategy_alerts_markdown,
        )

        alerts_md = format_strategy_alerts_markdown(alerts)
    if alerts_md:
        lines.extend([alerts_md, ""])

    news_digest = briefing.get("news_digest") or {}
    macro_news = news_digest.get("macro_news") or []
    watch_news = news_digest.get("watchlist_news") or []
    impact = news_digest.get("portfolio_impact") or {}
    impact_items = impact.get("items") or []
    if macro_news or watch_news or impact_items:
        lines.append("## 重要消息与公告摘要")
        if impact_items:
            lines.append(f"- **持仓冲击提示**：{impact.get('summary', '')}")
            for item in impact_items[:4]:
                lines.append(
                    f"  - [{item.get('source_name', '消息')}] {item.get('title', '')[:60]}（{item.get('summary', '')}）"
                )
        for item in watch_news[:5]:
            lines.append(
                f"- [自选/{item.get('source_name', '')}] {item.get('title', '')[:70]}（{str(item.get('published_at') or '')[:16]}）"
            )
        for item in macro_news[:5]:
            lines.append(
                f"- [宏观/{item.get('source_name', '')}] {item.get('title', '')[:70]}（{str(item.get('published_at') or '')[:16]}）"
            )
        lines.append("")

    lines.append("## 明日关注")
    items = alerts.get("items") or []
    if items:
        for item in items[:5]:
            signals = item.get("top_signals") or []
            names = "、".join(
                str(signal.get("name") or "") for signal in signals[:2]
            )
            lines.append(
                f"- {item.get('ticker', '')} {item.get('name', '')}"
                f"（{item.get('consensus', '中性')}）：{names or '触发策略信号'}"
            )
    else:
        lines.append("- 暂无自选股触发信号，继续观察。")
    lines.append("")

    warnings = briefing.get("warnings") or []
    if warnings:
        lines.append("## 数据提示")
        lines.extend(f"- {item}" for item in warnings)
        lines.append("")

    lines.append(f"> {briefing.get('disclaimer', '仅供研究参考。')}")
    return "\n".join(lines)


def archive_daily_briefing(
    date: str | None = None, source: str = "webui"
) -> dict[str, Any]:
    """生成并归档每日简报；同一天重复归档会覆盖。"""
    briefing = build_daily_briefing(date)
    if not briefing.get("success"):
        return briefing
    from tradingagents.storage import save_briefing

    briefing["briefing_id"] = save_briefing(briefing, source=source)
    return briefing


def send_daily_briefing(
    date: str | None = None, source: str = "scheduler"
) -> dict[str, Any]:
    """生成、归档并推送每日盘后简报。"""
    briefing = build_daily_briefing(date)
    if not briefing.get("success"):
        briefing["notify"] = {"skipped": "市场与自选股数据均不可用"}
        return briefing

    try:
        from tradingagents.storage import save_briefing

        briefing["briefing_id"] = save_briefing(briefing, source=source)
    except Exception as exc:
        briefing.setdefault("warnings", []).append(f"简报归档失败：{exc}")

    from tradingagents.notify import send_notification

    title = f"每日盘后简报 {briefing.get('as_of', '')}".strip()
    text = briefing.get("markdown") or format_daily_briefing_markdown(briefing)
    briefing["notify"] = send_notification(title, text)
    return briefing


def build_morning_briefing(
    date: str | None = None,
    *,
    owner: str | None = None,
    account: str | None = None,
) -> dict[str, Any]:
    """生成盘前早报（隔夜 7x24 快讯 + 盘前/隔夜自选与持仓公告 + 持仓冲击评估）。"""
    as_of = str(date or _today_cn().isoformat())[:10]
    digest = _recent_news_section(owner=owner, account=account, hours=18)
    macro_news = digest.get("macro_news") or []
    watch_news = digest.get("watchlist_news") or []
    impact = digest.get("portfolio_impact") or {}
    impact_items = impact.get("items") or []

    lines = [f"# A 股盘前投研早报 {as_of}", ""]
    lines.append("## 一、持仓相关突发与冲击提示")
    if impact_items:
        lines.append(f"- {impact.get('summary', '')}")
        for item in impact_items[:6]:
            lines.append(
                f"- **[{item.get('source_name', '')}]** {item.get('title', '')[:72]} — {item.get('summary', '')}"
            )
    else:
        lines.append("- 隔夜暂无直接命中当前持仓的高影响消息。")
    lines.append("")

    lines.append("## 二、自选股隔夜公告与新闻")
    if watch_news:
        for item in watch_news[:8]:
            lines.append(
                f"- [{item.get('source_name', '')}] {item.get('title', '')[:75]}（{str(item.get('published_at') or '')[:16]}）"
            )
    else:
        lines.append("- 暂无自选股隔夜新增消息。")
    lines.append("")

    lines.append("## 三、隔夜重要宏观与 7×24 快讯")
    if macro_news:
        for item in macro_news[:8]:
            lines.append(
                f"- [{item.get('source_name', '')}] {item.get('title', '')[:75]}（{str(item.get('published_at') or '')[:16]}）"
            )
    else:
        lines.append("- 暂无隔夜宏观快讯入库（可先触发消息中心刷新）。")
    lines.append("")
    lines.append("> 本早报基于公开公告与财经快讯自动汇总，仅供投研参考，不构成投资建议。")

    return {
        "success": True,
        "type": "morning",
        "as_of": as_of,
        "generated_at": datetime.now().isoformat(timespec="seconds"),
        "macro_count": len(macro_news),
        "watchlist_news_count": len(watch_news),
        "portfolio_impact_count": len(impact_items),
        "news_digest": digest,
        "markdown": "\n".join(lines),
        "disclaimer": "本早报基于公开公告与财经快讯自动汇总，仅供投研参考，不构成投资建议。",
    }
