from __future__ import annotations

from datetime import datetime, timezone

from tradingagents.services.citation_audit import audit_citations


def _entry(source: str, *, data_date: str = "2026-12-29", status: str = "ok", available_at: str | None = None) -> dict:
    item = {"source": source, "status": status, "data_date": data_date}
    if available_at is not None:
        item["available_at"] = available_at
    return item


def test_category_aliases_and_matched_unmatched_unmapped():
    observed = datetime(2026, 12, 29, 4, 0, tzinfo=timezone.utc)
    provenance = [
        _entry("get_announcements"),
        _entry("策略扫描"),
        _entry("行情(日线)"),
    ]
    citations = [
        "[公告] 公司发布业绩预增公告",
        "策略扫描显示均线多头",
        "研报观点乐观",
        "完全无法归类的引用",
    ]
    result = audit_citations(citations, provenance, "2026-12-29", observed_at=observed)
    statuses = [item["status"] for item in result["items"]]
    assert statuses == ["matched", "matched", "unmatched", "unmapped"]
    assert result["summary"]["matched"] == 2
    assert result["summary"]["unmatched"] == 1
    assert result["summary"]["unmapped"] == 1
    assert result["summary"]["temporal_unverified"] == 2
    # Aliases map only to their allow-listed provenance sources.
    market_item = result["items"][1]
    assert market_item["category"] == "market_technical"
    assert "策略扫描" in market_item["matched_sources"]
    assert market_item["temporal_status"] == "unverified"
    assert "不验证" in result["scope_note"]


def test_unusable_status_or_future_data_date_is_unmatched():
    observed = datetime(2026, 12, 29, 4, 0, tzinfo=timezone.utc)
    citations = ["公告显示业绩增长", "研报给出目标价"]
    provenance = [
        _entry("get_announcements", status="error"),
        _entry("get_research_consensus", data_date="2026-12-30"),
    ]
    result = audit_citations(citations, provenance, "2026-12-29", observed_at=observed)
    assert [item["status"] for item in result["items"]] == ["unmatched", "unmatched"]
    assert result["summary"]["temporal_unverified"] == 0


def test_temporal_cutoff_current_and_historical():
    observed = datetime(2026, 12, 29, 4, 0, tzinfo=timezone.utc)
    current = audit_citations(
        ["[公告] 今日公告"],
        [_entry("get_announcements", data_date="2026-12-29", available_at="2026-12-29T03:00:00+00:00")],
        "2026-12-29",
        observed_at=observed,
    )
    item = current["items"][0]
    assert item["temporal_status"] == "verified"
    assert item["temporal_cutoff_basis"] == "current_observed_at"
    assert item["temporal_cutoff"] == "2026-12-29T04:00:00+00:00"

    # Historical cutoff is 00:00 Asia/Shanghai on the day after trade_date (16:00 UTC).
    historical = audit_citations(
        ["[公告] 当日公告", "行情(日线) 数据"],
        [
            _entry("get_announcements", data_date="2024-01-02", available_at="2024-01-02T15:00:00+00:00"),
            _entry("行情(日线)", data_date="2024-01-02", available_at="2024-01-03T01:00:00+00:00"),
        ],
        "2024-01-02",
        observed_at=observed,
    )
    assert historical["items"][0]["temporal_status"] == "verified"
    assert historical["items"][0]["temporal_cutoff"] == "2024-01-02T16:00:00+00:00"
    assert historical["items"][1]["temporal_status"] == "unverified"
    assert historical["items"][1]["temporal_cutoff_basis"] == "historical_next_day_midnight_cn"
    # Without a real provider availability timestamp, temporal status stays unverified.
    no_time = audit_citations(
        ["公告"], [_entry("get_announcements", data_date="2026-12-29")], "2026-12-29", observed_at=observed
    )
    assert no_time["items"][0]["temporal_status"] == "unverified"

    # Source-type match remains separate from temporal status.
    unavailable_time = audit_citations(
        ["公告"], [_entry("get_announcements", status="error", data_date="2026-12-29")], "2026-12-29", observed_at=observed
    )
    assert unavailable_time["items"][0]["status"] == "unmatched"
    assert unavailable_time["items"][0]["temporal_status"] == "not_applicable"
