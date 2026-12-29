from __future__ import annotations

from datetime import datetime, timezone

import pandas as pd

from tradingagents.services import shadow_factors as sf


def _observed_for(trade_date: str) -> datetime:
    y, m, d = [int(p) for p in trade_date.split("-")]
    # 12:00 Asia/Shanghai == 04:00 UTC on the same date
    return datetime(y, m, d, 4, 0, tzinfo=timezone.utc)


def _component(name: str, score: float | None, *, status: str = "ok", data_date: str = "2026-12-29") -> dict:
    return sf._component(
        name,
        source_name="test_source",
        data_date=data_date,
        status=status,
        score=score,
        input_basis={"name": name, "score": score},
        warnings=[],
        fetch_completed_at=_observed_for(data_date),
    )


def test_canonical_json_and_signature_change_with_strategy_keys():
    first = {"b": 1.0 / 3.0, "a": "ＡＢＣ"}
    second = {"a": "ABC", "b": 1.0 / 3.0}
    assert sf.canonical_json(first) == sf.canonical_json(second)
    assert sf.sha256_canonical(first) == sf.sha256_canonical(second)

    sig1 = sf.score_config_signature(["m1", "m2"])
    sig2 = sf.score_config_signature(["m2", "m1"])
    sig3 = sf.score_config_signature(["m1"])
    assert sig1 == sig2
    assert sig1 != sig3
    assert len(sig1) == 64


def test_technical_golden_vectors_and_nonfinite_unavailable():
    assert sf.technical_score(0, 100) == 50.0
    assert sf.technical_score(50, 100) == 100.0
    assert sf.technical_score(-50, 100) == 0.0
    assert sf.technical_score(50, 50) == 75.0
    assert sf.technical_component({"success": True, "as_of": "2026-12-29", "summary": {"net_score": float("nan"), "strength": 100}}, "2026-12-29")["status"] == "unavailable"
    assert sf.technical_component({"success": False, "as_of": "2026-12-29"}, "2026-12-29")["status"] == "unavailable"


def test_environment_midrank_and_sample_gate():
    trade_date = "2026-12-29"
    series = []
    for index in range(20):
        day = pd.Timestamp("2026-12-01") + pd.Timedelta(days=index)
        series.append({"date": day.strftime("%Y-%m-%d"), "up_ratio": (index + 1) / 20.0})
    # 最新日期不等于交易日（最后一项未来/错位）时应不可用
    series_wrong_date = list(series[:-1]) + [{"date": trade_date, "up_ratio": 0.9}]
    history_wrong_date = {"series": [item for item in series_wrong_date if item["date"] <= trade_date][:-1], "reliable": True}
    assert sf.environment_component(history_wrong_date, trade_date)["status"] == "unavailable"

    history = {"series": [{"date": (pd.Timestamp("2026-12-29") - pd.Timedelta(days=19 - i)).strftime("%Y-%m-%d"), "up_ratio": (i + 1) / 20.0} for i in range(20)], "reliable": True}
    comp = sf.environment_component(history, trade_date)
    assert comp["status"] == "ok"
    assert comp["score"] == round(100.0 * (19 + 0.5) / 20, 2)
    assert comp["input_basis"]["below"] == 19
    assert comp["input_basis"]["equal"] == 1

    insufficient = {"series": history["series"][-19:], "reliable": True}
    assert sf.environment_component(insufficient, trade_date)["status"] == "unavailable"


def _industry_universe(session_date: str | None = "2026-12-29") -> dict:
    return {
        "success": True,
        "session_date": session_date,
        "rows": [
            {"name": "A行业", "change_5d": 1.0, "main_net_ratio_5d": 2.0, "change_today": 0.5},
            {"name": "B行业", "change_5d": 2.0, "main_net_ratio_5d": 4.0, "change_today": 1.0},
            {"name": "C行业", "change_5d": 3.0, "main_net_ratio_5d": 6.0, "change_today": 1.5},
        ],
        "warnings": [],
    }


def test_industry_ranks_scaled_and_session_date_gate():
    trade_date = "2026-12-29"
    universe = _industry_universe()
    comp = sf.industry_component(universe, " b行业 ", trade_date)
    assert comp["status"] == "ok"
    # 3 values: ranks 33.333, 66.667, 100 for each field => weighted = 66.67 for B
    assert comp["score"] == round(100.0 * 2 / 3, 2)
    assert comp["source"]["data_date"] == trade_date

    unknown = _industry_universe(session_date=None)
    missing = sf.industry_component(unknown, "B行业", trade_date)
    assert missing["status"] == "unavailable"
    assert any("session_date_unknown" in w for w in missing["warnings"])

    mismatch = sf.industry_component(_industry_universe("2026-12-28"), "B行业", trade_date)
    assert mismatch["status"] == "unavailable"

    duplicate = _industry_universe()
    duplicate["rows"].append({"name": "B行业", "change_5d": 9.0, "main_net_ratio_5d": 9.0, "change_today": 9.0})
    assert sf.industry_component(duplicate, "B行业", trade_date)["status"] == "unavailable"
    assert sf.industry_component(universe, "不存在行业", trade_date)["status"] == "unavailable"

    # missing-field weight renormalization
    partial = {
        "success": True,
        "session_date": trade_date,
        "rows": [
            {"name": "A行业", "change_5d": 1.0, "change_today": 1.0},
            {"name": "B行业", "change_5d": 2.0, "change_today": 2.0},
            {"name": "C行业", "change_5d": 3.0, "change_today": 3.0},
        ],
        "warnings": [],
    }
    comp_partial = sf.industry_component(partial, "B行业", trade_date)
    assert comp_partial["status"] == "ok"
    assert comp_partial["score"] == round(100.0 * 2 / 3, 2)


def _snapshot_and_financials():
    snapshot = pd.DataFrame(
        [
            {"code": "000001", "name": "平安银行", "price": 10.0, "change_pct": 1.0, "amount": 5e8, "market_cap": 1e11, "volume_ratio": 1.2, "turnover": 2.0, "pe_ttm": 8.0, "pb": 1.0, "change_60d": 5.0, "change_ytd": 8.0},
            {"code": "000002", "name": "万科A", "price": 8.0, "change_pct": -1.0, "amount": 3e8, "market_cap": 5e10, "volume_ratio": 0.9, "turnover": 1.5, "pe_ttm": -5.0, "pb": 0.8, "change_60d": -3.0, "change_ytd": -5.0},
            {"code": "000003", "name": "国华网安", "price": 12.0, "change_pct": 0.2, "amount": 2e8, "market_cap": 4e10, "volume_ratio": 1.0, "turnover": 1.0, "pe_ttm": 20.0, "pb": 2.0, "change_60d": 2.0, "change_ytd": 3.0},
        ]
    )
    financials = pd.DataFrame(
        [
            {"code": "000001", "name_fin": "平安银行", "roe": 12.0, "gross_margin": 30.0, "ocf_ps": 2.0, "revenue_growth": 10.0, "profit_growth": 12.0, "announce_date": "2026-10-25", "industry": "银行"},
            {"code": "000002", "name_fin": "万科A", "roe": 2.0, "gross_margin": 20.0, "ocf_ps": 0.5, "revenue_growth": -5.0, "profit_growth": -10.0, "announce_date": "2026-10-25", "industry": "房地产"},
            {"code": "000003", "name_fin": "国华网安", "roe": 8.0, "gross_margin": 40.0, "ocf_ps": 1.0, "revenue_growth": 5.0, "profit_growth": 6.0, "announce_date": "2026-12-30", "industry": "软件"},
        ]
    )
    return snapshot, financials


def test_company_reuses_screener_semantics_and_coverage():
    from tradingagents.services.screener import (
        _apply_filters,
        _composite,
        _factor_scores,
    )

    snapshot, financials = _snapshot_and_financials()
    trade_date = "2026-12-29"
    comp = sf.company_component("000001", trade_date, snapshot, financials)
    assert comp["status"] == "ok"
    params = {
        "min_amount_yi": 1.0,
        "min_market_cap_yi": 30.0,
        "max_market_cap_yi": None,
        "exclude_st": True,
        "exclude_limit": True,
        "exclude_loss": False,
        "boards": ["all"],
        "include_financials": True,
        "include_fund_flow": False,
        "industry_neutral": False,
    }
    filtered, _ = _apply_filters(snapshot.merge(financials[financials["announce_date"] <= trade_date], on="code", how="left", suffixes=("", "_fin")), params)
    filtered = filtered.reset_index(drop=True)
    factors = _factor_scores(filtered)
    composite, coverage = _composite(factors, "balanced")
    idx = int(filtered.index[filtered["code"] == "000001"][0])
    assert comp["score"] == round(float(composite.iloc[idx]), 2)
    assert comp["input_basis"]["target_coverage"] == round(float(coverage.iloc[idx]), 2)
    # Future-announced financial row (000003 announce_date > trade_date) must be dropped.
    assert comp["input_basis"]["financial_rows"] == 2
    idx_future = int(filtered.index[filtered["code"] == "000003"][0])
    assert pd.isna(factors["quality"].iloc[idx_future])
    # Loss-making company (PE<=0) gets value=0, even if PB is present.
    idx2 = int(filtered.index[filtered["code"] == "000002"][0])
    assert float(factors["value"].iloc[idx2]) == 0.0


def test_company_financial_missing_announce_date_excluded_and_insufficient_coverage_unavailable():
    snapshot, _ = _snapshot_and_financials()
    financials = pd.DataFrame(
        [
            {"code": "000001", "roe": 10.0, "gross_margin": 30.0, "ocf_ps": 2.0, "revenue_growth": 10.0, "profit_growth": 12.0, "industry": "银行"},
        ]
    )
    # all quality/growth submetrics on target are missing -> coverage from value/momentum/liquidity/capital only
    comp = sf.company_component("000001", "2026-12-29", snapshot, financials)
    assert comp["status"] == "ok"
    assert comp["input_basis"]["financial_rows"] == 0
    # A target with no snapshot factors at all should fail the 0.50 coverage gate.
    empty_fin = pd.DataFrame(
        [
            {"code": code, "roe": None, "gross_margin": None, "ocf_ps": None, "revenue_growth": None, "profit_growth": None, "announce_date": "2026-10-25", "industry": "x"}
            for code in snapshot["code"]
        ]
    )
    minimal_snapshot = snapshot.copy()
    for column in ("pe_ttm", "pb", "change_60d", "change_ytd", "change_pct", "amount", "turnover", "volume_ratio"):
        minimal_snapshot[column] = None
    comp2 = sf.company_component("000001", "2026-12-29", minimal_snapshot, empty_fin)
    assert comp2["status"] == "unavailable"


def test_composite_golden_vector_and_mask_order():
    observed = _observed_for("2026-12-29")
    strategy = {"success": True, "as_of": "2026-12-29", "summary": {"net_score": 50, "strength": 50}, "selected_strategies": ["m2", "m1"]}
    components = {
        "market_environment": _component("market_environment", 80.0),
        "industry": _component("industry", None, status="unavailable"),
        "company": _component("company", 60.0),
        "technical": sf.technical_component(strategy, "2026-12-29", fetch_completed_at=observed),
    }
    shadow = sf.assemble_shadow_score("000001", "2026-12-29", strategy, components, observed_at=observed)
    assert shadow["component_mask"] == "1011"
    assert shadow["component_coverage"] == 0.75
    # technical=75, env=80, company=60 => mean=71.67
    assert shadow["components"]["technical"]["score"] == 75.0
    assert shadow["composite_score"] == round((80.0 + 60.0 + 75.0) / 3, 2)
    assert shadow["status"] == "partial"
    assert shadow["experimental"] is True
    assert "不参与评级" in shadow["display_label"]
    assert shadow["selected_strategy_keys"] == ["m1", "m2"]

    golden = sf.assemble_shadow_score(
        "000001",
        "2026-12-29",
        strategy,
        {
            "market_environment": _component("market_environment", 80.0),
            "industry": _component("industry", None, status="unavailable"),
            "company": _component("company", 60.0),
            "technical": _component("technical", 40.0),
        },
        observed_at=observed,
    )
    assert golden["component_mask"] == "1011"
    assert golden["component_coverage"] == 0.75
    assert golden["composite_score"] == 60.0


def test_historical_gate_and_source_time_validation():
    observed = _observed_for("2026-12-29")
    strategy = {"success": True, "as_of": "2026-12-28", "summary": {"net_score": 50, "strength": 100}}
    # Historical trade date relative to observed_at -> fail closed with no component values.
    components = {name: _component(name, 80.0, data_date="2026-12-28") for name in sf.COMPONENT_ORDER}
    shadow = sf.assemble_shadow_score(
        "000001", "2026-12-28", {"success": True, "as_of": "2026-12-28", "summary": {"net_score": 50, "strength": 100}},
        components, observed_at=observed,
    )
    assert shadow["status"] == "not_point_in_time_safe"
    assert shadow["composite_score"] is None
    assert shadow["component_mask"] == "0000"
    assert all(comp["score"] is None for comp in shadow["components"].values())

    # Strategy-bar mismatch on the current date also suppresses all shadow values.
    mismatch = sf.build_shadow_factor_score(
        "000001", "2026-12-29", strategy, "银行", observed_at=observed
    )
    assert mismatch["status"] == "not_point_in_time_safe"
    assert mismatch["composite_score"] is None

    # Explicit available_at after observed_at invalidates the component.
    late = _component("market_environment", 80.0)
    late["source"]["available_at"] = "2026-12-29T05:00:00+00:00"
    assembled = sf.assemble_shadow_score(
        "000001",
        "2026-12-29",
        {"success": True, "as_of": "2026-12-29", "summary": {"net_score": 50, "strength": 100}},
        {"market_environment": late, "industry": _component("industry", 50.0), "company": _component("company", 60.0), "technical": _component("technical", 40.0)},
        observed_at=observed,
    )
    assert assembled["components"]["market_environment"]["status"] == "unavailable"
    assert assembled["component_mask"] == "0111"
    assert assembled["composite_score"] == 50.0
    # source_time_unknown + local_fetch_time is valid and retained
    assert assembled["components"]["company"]["source"]["source_time_unknown"] is True
    assert assembled["components"]["company"]["source"]["availability_basis"] == "local_fetch_time"


def test_company_quote_fetch_age_gate_600_seconds():
    from datetime import timedelta

    observed = _observed_for("2026-12-29")
    strategy = {"success": True, "as_of": "2026-12-29", "summary": {"net_score": 50, "strength": 100}}
    stale = _component("company", 60.0)
    stale["source"]["fetch_completed_at"] = (observed - timedelta(seconds=700)).isoformat()
    fresh = _component("company", 60.0)
    fresh["source"]["fetch_completed_at"] = (observed - timedelta(seconds=300)).isoformat()

    base = {
        "market_environment": _component("market_environment", 80.0),
        "industry": _component("industry", 50.0),
        "technical": _component("technical", 40.0),
    }
    stale_shadow = sf.assemble_shadow_score(
        "000001", "2026-12-29", strategy,
        {**base, "company": stale}, observed_at=observed,
    )
    assert stale_shadow["components"]["company"]["status"] == "unavailable"
    assert stale_shadow["component_mask"] == "1101"
    assert any("600" in w for w in stale_shadow["components"]["company"]["warnings"])
    # 覆盖度仍为 3/4，综合分按有效分量均值计算（缺失不是 0）。
    assert stale_shadow["composite_score"] == round((80.0 + 50.0 + 40.0) / 3, 2)

    fresh_shadow = sf.assemble_shadow_score(
        "000001", "2026-12-29", strategy,
        {**base, "company": fresh}, observed_at=observed,
    )
    assert fresh_shadow["components"]["company"]["status"] == "ok"
    assert fresh_shadow["component_mask"] == "1111"


def test_format_shadow_factor_markdown_labels_and_not_pit():
    observed = _observed_for("2026-12-29")
    strategy = {"success": True, "as_of": "2026-12-29", "summary": {"net_score": 50, "strength": 100}}
    shadow = sf.assemble_shadow_score(
        "000001", "2026-12-29", strategy,
        {
            "market_environment": _component("market_environment", 80.0),
            "industry": _component("industry", None, status="unavailable"),
            "company": _component("company", 60.0),
            "technical": _component("technical", 40.0),
        },
        observed_at=observed,
    )
    markdown = sf.format_shadow_factor_markdown(shadow)
    assert "实验性影子因子分" in markdown
    assert "不参与评级/仓位" in markdown
    assert "60.0" in markdown  # composite 60
    assert "市场环境" in markdown and "行业" in markdown

    not_pit = sf.format_shadow_factor_markdown(
        {"status": "not_point_in_time_safe", "score_version": "shadow-v1"}
    )
    assert "不可用" in not_pit
    assert "point-in-time" in not_pit
    assert sf.format_shadow_factor_markdown(None) == ""
