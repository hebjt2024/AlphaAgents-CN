from __future__ import annotations

from datetime import datetime, timezone

import pandas as pd

from tradingagents.services.factor_evaluation import evaluate_shadow_scores


def _business_dates(start: str, periods: int) -> list[pd.Timestamp]:
    return list(pd.date_range(start, periods=periods, freq="B"))


def _frame_from_dates(dates: list[str], closes: list[float] | None = None) -> pd.DataFrame:
    closes = closes or [10.0 + i for i in range(len(dates))]
    return pd.DataFrame(
        {
            "Date": pd.to_datetime(dates),
            "Open": list(closes),
            "High": [value * 1.01 for value in closes],
            "Low": [value * 0.99 for value in closes],
            "Close": list(closes),
            "Volume": [1000] * len(dates),
        }
    )


def _shadow(score: float = 70.0, *, signature: str = "sigA", mask: str = "1111", trade_date: str = "2024-01-02") -> dict:
    components = {}
    for name in ("market_environment", "industry", "company", "technical"):
        components[name] = {
            "status": "ok",
            "score": score,
            "source": {
                "name": f"src_{name}",
                "status": "ok",
                "data_date": trade_date,
                "available_at": None,
                "fetch_completed_at": f"{trade_date}T01:00:00+00:00",
                "availability_basis": "local_fetch_time",
                "source_time_unknown": True,
            },
        }
    return {
        "schema": "shadow_factor_score",
        "score_version": "shadow-v1",
        "status": "ok",
        "trade_date": trade_date,
        "observed_at": f"{trade_date}T09:00:00+00:00",
        "score_config_signature": signature,
        "component_mask": mask,
        "composite_score": score,
        "components": components,
    }


def _report(report_id: int = 1, ticker: str = "000001", trade_date: str = "2024-01-02", *, shadow: dict | None = None, archived: bool = False) -> dict:
    return {
        "id": report_id,
        "ticker": ticker,
        "trade_date": trade_date,
        "decision": "BUY",
        "archived": archived,
        "meta": {"shadow_factor_score": shadow if shadow is not None else _shadow(trade_date=trade_date)},
    }


def _loader(frame: pd.DataFrame, *, adjust: str = "qfq", realtime: bool = False):
    def load(_ticker: str, _start: str, _end: str) -> pd.DataFrame:
        copy = frame.copy()
        copy.attrs["price_provenance"] = {
            "adjust_requested": "qfq",
            "adjust_used": adjust,
            "realtime_appended": realtime,
        }
        return copy

    return load


def _group(result: dict, factor: str = "composite", band: str | None = None, horizon: int | None = None) -> dict:
    for item in result["groups"]:
        if item["factor"] != factor:
            continue
        if band is not None and item["score_band"] != band:
            continue
        if horizon is not None and item["horizon"] != horizon:
            continue
        return item
    raise AssertionError(f"group not found: {factor} {band} {horizon}")


def test_next_open_entry_hth_close_exit_cost_and_positive_rate():
    dates = [d.strftime("%Y-%m-%d") for d in _business_dates("2024-01-02", 20)]
    closes = [10.0, 11.0, 12.0, 13.0, 14.0, 15.0] + [15.0] * 14
    frame = _frame_from_dates(dates, closes)
    report = _report()
    as_of = datetime(2024, 2, 1, 0, 0, tzinfo=timezone.utc)
    result = evaluate_shadow_scores(
        reports=[report],
        horizons=(5,),
        price_loader=_loader(frame),
        evaluation_as_of=as_of,
    )
    group = _group(result, "composite", "60-100", 5)
    # signal index 0 (Jan 2), entry Jan 3 open=11, exit Jan 9 close=15
    expected = round(15.0 / 11.0 - 1.0 - 0.0021, 6)
    assert group["effective_n"] == 1
    assert group["matured_count"] == 1
    assert group["mean_net_forward_return"] == expected
    assert group["net_positive_rate"] == 1.0
    assert group["sample_insufficient"] is True
    assert group["exploratory"] is True
    assert result["bar_completion_basis"] == "persisted_qfq_bar_strictly_before_eval_date"
    assert "000001" in result["price_windows"]
    assert result["price_windows"]["000001"]["rows"] == 20
    assert result["price_windows"]["000001"]["hash"]


def test_dedup_archived_invalid_key_and_population_snapshot():
    frame = _frame_from_dates([d.strftime("%Y-%m-%d") for d in _business_dates("2024-01-02", 20)])
    reports = [
        _report(1),
        _report(2),
        _report(3, archived=True),
        {"id": "bad", "ticker": "000001", "trade_date": "2024-01-02", "meta": {}},
    ]
    result = evaluate_shadow_scores(
        reports=reports,
        horizons=(5,),
        price_loader=_loader(frame),
        evaluation_as_of=datetime(2024, 2, 1, tzinfo=timezone.utc),
    )
    assert result["population"]["input_count"] == 4
    assert result["population"]["excluded_reasons"] == {
        "invalid_report_key": 1,
        "archived": 1,
        "duplicate": 1,
    }
    group = _group(result, "composite", "60-100", 5)
    assert group["input_count"] == 1
    assert group["effective_n"] == 1
    # Invalid-key and archived/duplicate rows are report-level exclusions.
    assert result["factor_excluded_reasons"]["unavailable_score"]["composite"] == 0


def test_unadjusted_fallback_and_realtime_bar_are_excluded():
    frame = _frame_from_dates([d.strftime("%Y-%m-%d") for d in _business_dates("2024-01-02", 20)])
    for adjust, realtime, reason in (( "none", False, "unadjusted_price_fallback"), ("qfq", True, "realtime_bar")):
        result = evaluate_shadow_scores(
            reports=[_report()],
            horizons=(5,),
            price_loader=_loader(frame, adjust=adjust, realtime=realtime),
            evaluation_as_of=datetime(2024, 2, 1, tzinfo=timezone.utc),
        )
        group = _group(result, "composite", "60-100", 5)
        assert group["effective_n"] == 0
        assert group["excluded_reasons"][reason] == 1


def test_not_mature_and_untradable_limit_up():
    short_dates = [d.strftime("%Y-%m-%d") for d in _business_dates("2024-01-02", 3)]
    result = evaluate_shadow_scores(
        reports=[_report()],
        horizons=(5,),
        price_loader=_loader(_frame_from_dates(short_dates)),
        evaluation_as_of=datetime(2024, 2, 1, tzinfo=timezone.utc),
    )
    group = _group(result, "composite", "60-100", 5)
    assert group["effective_n"] == 0
    assert group["excluded_reasons"]["not_mature"] == 1

    dates = [d.strftime("%Y-%m-%d") for d in _business_dates("2024-01-02", 10)]
    closes = [10.0, 11.0, 11.0, 11.0, 11.0, 11.0, 11.0, 11.0, 11.0, 11.0]
    frame = _frame_from_dates(dates, closes)
    # Entry bar (index 1) is a one-word locked limit-up: all OHLC equal to 11 vs prev close 10.
    frame.iloc[1, frame.columns.get_loc("Open")] = 11.0
    frame.iloc[1, frame.columns.get_loc("High")] = 11.0
    frame.iloc[1, frame.columns.get_loc("Low")] = 11.0
    frame.iloc[1, frame.columns.get_loc("Close")] = 11.0
    result = evaluate_shadow_scores(
        reports=[_report()],
        horizons=(5,),
        price_loader=_loader(frame),
        evaluation_as_of=datetime(2024, 2, 1, tzinfo=timezone.utc),
    )
    group = _group(result, "composite", "60-100", 5)
    assert group["effective_n"] == 0
    assert group["excluded_reasons"]["untradable"] == 1


def test_fallback_entry_when_entry_open_missing():
    dates = [d.strftime("%Y-%m-%d") for d in _business_dates("2024-01-02", 10)]
    frame = _frame_from_dates(dates)
    frame.iloc[1, frame.columns.get_loc("Open")] = float("nan")
    result = evaluate_shadow_scores(
        reports=[_report()],
        horizons=(5,),
        price_loader=_loader(frame),
        evaluation_as_of=datetime(2024, 2, 1, tzinfo=timezone.utc),
    )
    group = _group(result, "composite", "60-100", 5)
    assert group["excluded_reasons"]["fallback_entry"] == 1


def test_non_overlap_scheduling_golden_case():
    frames = {
        "000001": _frame_from_dates(
            ["2023-12-29", "2024-01-02", "2024-01-03", "2024-01-04", "2024-01-05", "2024-01-10"],
            [10.0, 10.0, 10.0, 10.0, 10.0, 11.0],
        ),
        "000002": _frame_from_dates(
            ["2024-01-09", "2024-01-10", "2024-01-11", "2024-01-12", "2024-01-15", "2024-01-18"],
            [10.0, 10.0, 10.0, 10.0, 10.0, 10.5],
        ),
        "000003": _frame_from_dates(
            ["2024-01-10", "2024-01-11", "2024-01-12", "2024-01-15", "2024-01-16", "2024-01-19"],
            [10.0, 10.0, 10.0, 10.0, 10.0, 12.0],
        ),
        "000004": _frame_from_dates(
            ["2023-12-29", "2024-01-02", "2024-01-03", "2024-01-04", "2024-01-05", "2024-01-10"],
            [10.0, 10.0, 10.0, 10.0, 10.0, 13.0],
        ),
    }

    def loader(ticker: str, _start: str, _end: str) -> pd.DataFrame:
        copy = frames[ticker].copy()
        copy.attrs["price_provenance"] = {"adjust_requested": "qfq", "adjust_used": "qfq", "realtime_appended": False}
        return copy

    reports = [
        _report(1, "000001", "2023-12-29"),
        _report(2, "000002", "2024-01-09"),
        _report(3, "000003", "2024-01-10"),
        _report(4, "000004", "2023-12-29"),
    ]
    result = evaluate_shadow_scores(
        reports=reports,
        horizons=(5,),
        price_loader=loader,
        evaluation_as_of=datetime(2024, 2, 1, tzinfo=timezone.utc),
    )
    group = _group(result, "composite", "60-100", 5)
    assert group["matured_count"] == 4
    assert group["effective_n"] == 2
    assert group["overlap_excluded_count"] == 2
    net_a = 11.0 / 10.0 - 1.0 - 0.0021
    net_c = 12.0 / 10.0 - 1.0 - 0.0021
    assert group["mean_net_forward_return"] == round((net_a + net_c) / 2, 6)


def test_band_boundaries_and_masks_never_pool():
    dates = [d.strftime("%Y-%m-%d") for d in _business_dates("2024-01-02", 20)]
    frame = _frame_from_dates(dates)
    reports = []
    for index, score in enumerate((39.99, 40.00, 59.99, 60.00, 100.00), start=1):
        reports.append(_report(index, f"00000{index}", "2024-01-02", shadow=_shadow(score=score)))
    reports.append(_report(6, "000006", "2024-01-02", shadow=_shadow(score=70.0, mask="1011")))
    result = evaluate_shadow_scores(
        reports=reports,
        horizons=(5,),
        price_loader=_loader(frame),
        evaluation_as_of=datetime(2024, 2, 1, tzinfo=timezone.utc),
    )
    bands = {group["score_band"] for group in result["groups"] if group["factor"] == "composite"}
    assert bands == {"0-39", "40-59", "60-100"}
    masks = {group["component_mask"] for group in result["groups"] if group["factor"] == "composite"}
    assert masks == {"1111", "1011"}
    low = _group(result, "composite", "0-39", 5)
    assert low["input_count"] == 1


def test_evaluation_date_cutoff_excludes_same_day_and_unavailable_source():
    dates = [d.strftime("%Y-%m-%d") for d in _business_dates("2024-01-02", 10)]
    frame = _frame_from_dates(dates)
    # Evaluate at 08:30 Shanghai on Jan 9: Jan 9 bar must be excluded, so 5-bar horizon is immature.
    as_of = datetime(2024, 1, 9, 0, 30, tzinfo=timezone.utc)
    result = evaluate_shadow_scores(
        reports=[_report()],
        horizons=(5,),
        price_loader=_loader(frame),
        evaluation_as_of=as_of,
    )
    window = result["price_windows"]["000001"]
    assert window["latest_bar_date"] == "2024-01-08"
    group = _group(result, "composite", "60-100", 5)
    assert group["excluded_reasons"]["not_mature"] == 1

    bad = _shadow()
    for component in bad["components"].values():
        component["source"]["status"] = "unavailable"
    result2 = evaluate_shadow_scores(
        reports=[_report(shadow=bad)],
        horizons=(5,),
        price_loader=_loader(frame),
        evaluation_as_of=datetime(2024, 2, 1, tzinfo=timezone.utc),
    )
    group2 = _group(result2, "composite", "60-100", 5)
    assert group2["excluded_reasons"]["unavailable_source"] == 1


def test_price_window_hash_stable_and_sensitive():
    dates = [d.strftime("%Y-%m-%d") for d in _business_dates("2024-01-02", 20)]
    frame_a = _frame_from_dates(dates)
    frame_b = _frame_from_dates(dates)  # 相同输入
    frame_c = _frame_from_dates(dates)
    frame_c.iloc[3, frame_c.columns.get_loc("Close")] = 99.0  # 改动一根收盘价

    def run(frame):
        result = evaluate_shadow_scores(
            reports=[_report()],
            horizons=(5,),
            price_loader=_loader(frame),
            evaluation_as_of=datetime(2024, 2, 1, tzinfo=timezone.utc),
        )
        return result

    hash_a = run(frame_a)["price_windows"]["000001"]["hash"]
    hash_b = run(frame_b)["price_windows"]["000001"]["hash"]
    hash_c = run(frame_c)["price_windows"]["000001"]["hash"]
    assert hash_a == hash_b
    assert hash_a != hash_c
    # 人口快照哈希对相同报告集合与评估时点保持稳定
    result_x = run(frame_a)
    result_y = run(frame_a)
    assert result_x["population"]["population_hash"] == result_y["population"]["population_hash"]
