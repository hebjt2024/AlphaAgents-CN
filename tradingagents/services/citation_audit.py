"""Source-category citation audit (warning-only).

This audit checks only whether a citation label's category has a matching,
usable provenance record from the same analysis run.  It does not verify the
semantic truth of any quoted statement.
"""

from __future__ import annotations

from datetime import date, datetime, time, timedelta, timezone
from typing import Any

from tradingagents.timeutil import CN_TZ, as_cn

AUDIT_VERSION = "citation-audit-v1"

# Order matters: more specific categories are checked before generic ones.
CATEGORY_RULES: tuple[tuple[str, tuple[str, ...], tuple[str, ...]], ...] = (
    (
        "announcement",
        ("公告", "announcement", "disclosure"),
        ("get_announcements",),
    ),
    (
        "research",
        ("研报", "研究", "consensus", "research"),
        ("get_research_consensus",),
    ),
    (
        "capital_flow",
        (
            "资金流",
            "资金",
            "主力",
            "北向",
            "龙虎榜",
            "两融",
            "融资",
            "etf",
            "capital",
            "northbound",
            "dragon",
            "margin",
            "flow",
        ),
        (
            "get_capital_flow",
            "get_northbound_flow",
            "get_dragon_tiger",
            "get_margin_snapshot",
            "get_etf_flows",
        ),
    ),
    (
        "social",
        ("社媒", "社交", "舆情", "sentiment", "social"),
        ("get_social_sentiment",),
    ),
    (
        "macro_industry",
        (
            "宏观",
            "行业",
            "轮动",
            "pmi",
            "cpi",
            "ppi",
            "m2",
            "lpr",
            "shibor",
            "国债",
            "macro",
            "industry",
            "rotation",
        ),
        ("get_macro_overview", "get_industry_rotation"),
    ),
    (
        "market_technical",
        (
            "行情",
            "价格",
            "技术",
            "k线",
            "均线",
            "macd",
            "rsi",
            "策略",
            "technical",
            "price",
            "quote",
        ),
        ("策略扫描", "行情(日线)", "get_stock_data", "get_indicators"),
    ),
)

_SOURCE_CATEGORY = {
    source: category
    for category, _, aliases in CATEGORY_RULES
    for source in aliases
}


def classify_citation_label(citation: str) -> tuple[str | None, tuple[str, ...]]:
    text = str(citation or "").lower()
    for category, keywords, aliases in CATEGORY_RULES:
        if any(keyword.lower() in text for keyword in keywords):
            return category, aliases
    return None, ()


def _parse_date(value: Any) -> date | None:
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    text = str(value or "").strip()[:10]
    if not text:
        return None
    try:
        return date.fromisoformat(text)
    except ValueError:
        return None


def _parse_dt(value: Any) -> datetime | None:
    if value is None or value == "":
        return None
    if isinstance(value, datetime):
        dt = value
    else:
        try:
            dt = datetime.fromisoformat(str(value))
        except ValueError:
            return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def _cutoff(trade_date: date, observed_at: datetime) -> tuple[datetime, str]:
    if trade_date == as_cn(observed_at).date():
        return observed_at.astimezone(timezone.utc), "current_observed_at"
    next_midnight = datetime.combine(
        trade_date + timedelta(days=1), time.min, tzinfo=CN_TZ
    )
    return next_midnight.astimezone(timezone.utc), "historical_next_day_midnight_cn"


def _usable_entries(
    entries: list[dict[str, Any]], aliases: tuple[str, ...], trade_date: date
) -> list[dict[str, Any]]:
    result: list[dict[str, Any]] = []
    for entry in entries:
        if not isinstance(entry, dict):
            continue
        if str(entry.get("source") or "") not in aliases:
            continue
        if str(entry.get("status") or "") != "ok":
            continue
        entry_date = _parse_date(entry.get("data_date"))
        if entry_date is None or entry_date > trade_date:
            continue
        result.append(entry)
    return result


def audit_citations(
    citations: list[Any] | None,
    provenance: list[dict[str, Any]] | None,
    trade_date: str,
    observed_at: datetime | None = None,
) -> dict[str, Any]:
    observed_at = observed_at or datetime.now(timezone.utc)
    if observed_at.tzinfo is None:
        observed_at = observed_at.replace(tzinfo=timezone.utc)
    observed_at = observed_at.astimezone(timezone.utc)
    td = _parse_date(trade_date)
    entries = provenance if isinstance(provenance, list) else []
    items: list[dict[str, Any]] = []
    counts = {"matched": 0, "unmatched": 0, "unmapped": 0}
    temporal_unverified = 0
    warnings: list[str] = []
    if td is None:
        return {
            "schema": "citation_audit",
            "version": AUDIT_VERSION,
            "success": False,
            "items": [],
            "summary": {**counts, "temporal_unverified": 0, "total": 0},
            "warnings": ["trade_date 无法解析"],
            "scope_note": "仅核对来源类别与实际取数，不验证引用语义真实性。",
        }
    cutoff, cutoff_basis = _cutoff(td, observed_at)
    for raw_citation in citations or []:
        citation = str(raw_citation or "").strip()
        if not citation:
            continue
        category, aliases = classify_citation_label(citation)
        if category is None:
            status = "unmapped"
            matched_sources: list[str] = []
            temporal_status = "not_applicable"
        else:
            usable = _usable_entries(entries, aliases, td)
            if usable:
                status = "matched"
                matched_sources = sorted(
                    {str(entry.get("source") or "") for entry in usable}
                )
                verified = False
                for entry in usable:
                    available = _parse_dt(entry.get("available_at"))
                    if available is not None and available <= cutoff:
                        verified = True
                        break
                temporal_status = "verified" if verified else "unverified"
            else:
                status = "unmatched"
                matched_sources = []
                temporal_status = "not_applicable"
        counts[status] += 1
        if temporal_status == "unverified":
            temporal_unverified += 1
        items.append(
            {
                "citation": citation,
                "category": category,
                "source_aliases": list(aliases),
                "status": status,
                "matched_sources": matched_sources,
                "temporal_status": temporal_status,
                "temporal_cutoff": cutoff.isoformat(),
                "temporal_cutoff_basis": cutoff_basis,
            }
        )
    if counts["unmatched"]:
        warnings.append(f"{counts['unmatched']} 条引用的来源类别在本次实际取数中找不到可用记录")
    if counts["unmapped"]:
        warnings.append(f"{counts['unmapped']} 条引用标签无法归类到已知来源类别")
    if temporal_unverified:
        warnings.append(
            f"{temporal_unverified} 条引用缺少提供方发布时间，时间性标记为 unverified"
        )
    return {
        "schema": "citation_audit",
        "version": AUDIT_VERSION,
        "success": True,
        "items": items,
        "summary": {
            **counts,
            "temporal_unverified": temporal_unverified,
            "total": len(items),
        },
        "warnings": warnings,
        "scope_note": "仅核对来源类别与实际取数是否一致，不验证引用语义真实性；时间性状态与来源类别匹配互相独立。",
    }


def format_citation_audit_markdown(audit: dict[str, Any] | None) -> str:
    if not isinstance(audit, dict) or not audit.get("items"):
        return ""
    summary = audit.get("summary") or {}
    lines = [
        "### 引用来源核验（仅类别一致性，不验证语义）",
        "",
        f"- 匹配 {summary.get('matched', 0)} / 未匹配 {summary.get('unmatched', 0)} /"
        f" 未归类 {summary.get('unmapped', 0)} / 时间性未验证 {summary.get('temporal_unverified', 0)}",
    ]
    for item in audit["items"][:12]:
        lines.append(
            f"- [{item.get('status')}] {item.get('category') or 'unknown'}："
            f"{str(item.get('citation') or '')[:80]}"
        )
    if audit.get("warnings"):
        lines.append("- 提示：" + "；".join(str(w) for w in audit["warnings"]))
    return "\n".join(lines) + "\n"


__all__ = [
    "AUDIT_VERSION",
    "CATEGORY_RULES",
    "classify_citation_label",
    "audit_citations",
    "format_citation_audit_markdown",
]
