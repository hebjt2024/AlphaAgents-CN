"""Exploratory forward-return evaluation for experimental shadow factor scores.

This module is deliberately separate from the existing decision evaluation so
that adding shadow metrics cannot alter historical decision hit-rate tables.
"""

from __future__ import annotations

import logging
import math
from collections import defaultdict
from collections.abc import Callable, Sequence
from datetime import date, datetime, timedelta, timezone
from typing import Any

import pandas as pd

from tradingagents.services.backtest_engine import MIN_EFFECTIVE_SAMPLE
from tradingagents.services.evaluation import (
    DEFAULT_HORIZONS,
    ROUND_TRIP_COST_RATE,
    _normalize_frame,
    _parse_date,
)
from tradingagents.services.shadow_factors import (
    COMPONENT_ORDER,
    sha256_canonical,
)
from tradingagents.timeutil import as_cn

logger = logging.getLogger(__name__)

EXCLUDED_REASONS: tuple[str, ...] = (
    "invalid_report_key",
    "archived",
    "duplicate",
    "unavailable_score",
    "unavailable_source",
    "not_mature",
    "fallback_entry",
    "unadjusted_price_fallback",
    "realtime_bar",
    "invalid_interval",
    "untradable",
)

ROW_REASONS: tuple[str, ...] = (
    "unavailable_source",
    "not_mature",
    "fallback_entry",
    "unadjusted_price_fallback",
    "realtime_bar",
    "invalid_interval",
    "untradable",
)

RESIDUAL_RISK_WARNING = (
    "仅使用本地持久化的前复权日线与严格早于评估日上海日期的已收盘日线；"
    "daily_bars 没有完成标记，若曾有盘中写入且未刷新仍存在残余不完整风险。"
)


def _now_utc() -> datetime:
    return datetime.now(timezone.utc)


def _finite(value: Any) -> float | None:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) else None


def _round6(value: float | None) -> float | None:
    return round(float(value), 6) if value is not None else None


def _score_band(score: float) -> str:
    if score < 40:
        return "0-39"
    if score < 60:
        return "40-59"
    return "60-100"


def _default_price_loader(ticker: str, start: str, end: str) -> pd.DataFrame:
    from tradingagents.dataflows.interface import route_to_vendor
    from tradingagents.services.market_data import load_prices

    return load_prices(
        ticker,
        start,
        end,
        fetch=lambda code, s, e: route_to_vendor("get_stock_data", code, s, e),
        append_realtime=False,
    )


def _report_key_ok(report: dict[str, Any]) -> bool:
    raw_id = report.get("id")
    if isinstance(raw_id, bool) or not isinstance(raw_id, int) or raw_id <= 0:
        return False
    if not str(report.get("ticker") or "").strip():
        return False
    if _parse_date(report.get("trade_date")) is None:
        return False
    return True


def _shadow_of(report: dict[str, Any]) -> dict[str, Any] | None:
    meta = report.get("meta") if isinstance(report.get("meta"), dict) else {}
    shadow = meta.get("shadow_factor_score")
    if not isinstance(shadow, dict):
        shadow = report.get("shadow_factor_score")
    return shadow if isinstance(shadow, dict) and shadow else None


def _dedup_key(report: dict[str, Any], shadow: dict[str, Any] | None) -> tuple[Any, ...] | None:
    if not isinstance(shadow, dict):
        return None
    version = str(shadow.get("score_version") or "")
    signature = str(shadow.get("score_config_signature") or "")
    mask = str(shadow.get("component_mask") or "")
    if not version or not signature or not mask:
        return None
    return (
        str(report.get("ticker") or "").strip(),
        str(report.get("trade_date") or "")[:10],
        version,
        signature,
        mask,
    )


def _source_usable(source: Any, trade_date: date, observed_at: datetime | None) -> bool:
    if not isinstance(source, dict):
        return False
    if not str(source.get("name") or "").strip():
        return False
    if str(source.get("status") or "") != "ok":
        return False
    source_date = _parse_date(source.get("data_date"))
    if source_date is None or source_date > trade_date:
        return False
    available_raw = source.get("available_at")
    if available_raw:
        try:
            available = datetime.fromisoformat(str(available_raw))
        except ValueError:
            return False
        if available.tzinfo is None:
            available = available.replace(tzinfo=timezone.utc)
        if observed_at is not None and available.astimezone(timezone.utc) > observed_at:
            return False
    if str(source.get("availability_basis") or "") == "local_fetch_time":
        if source.get("source_time_unknown") is not True:
            return False
    return True


def _factor_candidates(shadow: dict[str, Any]) -> list[dict[str, Any]]:
    signature = str(shadow.get("score_config_signature") or "")
    mask = str(shadow.get("component_mask") or "")
    observed_at = None
    if shadow.get("observed_at"):
        try:
            observed_at = datetime.fromisoformat(str(shadow["observed_at"]))
            if observed_at.tzinfo is None:
                observed_at = observed_at.replace(tzinfo=timezone.utc)
            observed_at = observed_at.astimezone(timezone.utc)
        except ValueError:
            observed_at = None
    components = shadow.get("components") if isinstance(shadow.get("components"), dict) else {}
    result: list[dict[str, Any]] = []
    composite = _finite(shadow.get("composite_score"))
    composite_usable = False
    if composite is not None:
        usable_count = 0
        for name in COMPONENT_ORDER:
            component = components.get(name)
            if not isinstance(component, dict):
                continue
            comp_score = _finite(component.get("score"))
            if comp_score is None:
                continue
            if _source_usable(component.get("source"), _parse_date(shadow.get("trade_date")) or date.min, observed_at):
                usable_count += 1
        composite_usable = usable_count >= 3
    result.append(
        {
            "factor": "composite",
            "score": composite,
            "component_mask": mask or None,
            "signature": signature,
            "source_usable": composite_usable,
        }
    )
    for name in COMPONENT_ORDER:
        component = components.get(name) if isinstance(components, dict) else None
        comp = component if isinstance(component, dict) else {}
        score = _finite(comp.get("score"))
        result.append(
            {
                "factor": name,
                "score": score,
                "component_mask": None,
                "signature": signature,
                "source_usable": _source_usable(
                    comp.get("source"),
                    _parse_date(shadow.get("trade_date")) or date.min,
                    observed_at,
                ),
            }
        )
    return result


def _normalize_price_frame(
    frame: pd.DataFrame,
    *,
    evaluation_date: date,
) -> tuple[pd.DataFrame, dict[str, Any], list[str]]:
    warnings: list[str] = []
    if frame is None or len(frame) == 0:
        return pd.DataFrame(columns=["Date", "Close"]), {}, warnings
    provenance = dict(getattr(frame, "attrs", {}).get("price_provenance") or {})
    data = _normalize_frame(frame)
    for column in ("Open", "High", "Low"):
        if column in data.columns:
            data[column] = pd.to_numeric(data[column], errors="coerce")
    if "Volume" in data.columns:
        data["Volume"] = pd.to_numeric(data["Volume"], errors="coerce")
    else:
        data["Volume"] = float("nan")
    if not data.empty:
        data = data[data["Date"].dt.date < evaluation_date]
        data = data.sort_values("Date").reset_index(drop=True)
    return data, provenance, warnings


def _window_digest(frame: pd.DataFrame) -> str:
    rows: list[dict[str, Any]] = []
    for _, row in frame.iterrows():
        rows.append(
            {
                "date": row["Date"].date().isoformat(),
                "open": _finite(row.get("Open")),
                "high": _finite(row.get("High")),
                "low": _finite(row.get("Low")),
                "close": _finite(row.get("Close")),
                "volume": _finite(row.get("Volume")),
            }
        )
    return sha256_canonical({"rows": rows})


def _limit_up_locked(ticker: str, entry: pd.Series, prev_close: float | None) -> bool:
    if prev_close is None or prev_close <= 0:
        return False
    from tradingagents.dataflows.ashare_rules import price_limit_pct

    values = [_finite(entry.get(column)) for column in ("Open", "High", "Low", "Close")]
    if any(value is None for value in values):
        return False
    open_p, high_p, low_p, close_p = values  # type: ignore[misc]
    assert open_p is not None and high_p is not None and low_p is not None and close_p is not None
    if max(open_p, high_p, low_p, close_p) - min(open_p, high_p, low_p, close_p) > 1e-4:
        return False
    if close_p <= prev_close:
        return False
    threshold = float(price_limit_pct(ticker)) - 0.002
    return (close_p / prev_close - 1.0) >= threshold


def _entry_untradable(
    ticker: str,
    entry: pd.Series,
    prev_close: float | None,
) -> tuple[bool, str]:
    open_p = _finite(entry.get("Open"))
    high_p = _finite(entry.get("High"))
    low_p = _finite(entry.get("Low"))
    close_p = _finite(entry.get("Close"))
    volume = _finite(entry.get("Volume"))
    if any(value is None or value <= 0 for value in (open_p, high_p, low_p, close_p)):
        return True, "入场日 OHLC 缺失或非正"
    if volume is None or volume <= 0:
        return True, "入场日成交量为 0 或缺失"
    if _limit_up_locked(ticker, entry, prev_close):
        return True, "入场日一字涨停封板"
    return False, ""


def _exclude(
    group_excluded: dict[str, dict[str, int]],
    group_key: tuple[Any, ...],
    reason: str,
) -> None:
    group_excluded[group_key][reason] = group_excluded[group_key].get(reason, 0) + 1


def evaluate_shadow_scores(
    ticker: str | None = None,
    limit: int = 200,
    horizons: Sequence[int] = DEFAULT_HORIZONS,
    *,
    owner: str | None = None,
    price_loader: Callable[[str, str, str], pd.DataFrame] | None = None,
    evaluation_as_of: datetime | None = None,
    reports: Sequence[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Evaluate stored shadow scores against mature forward returns.

    One ``list_reports`` SELECT defines the immutable population.  All results
    are exploratory bucket summaries; no weights are updated.
    """
    horizons = tuple(int(item) for item in (horizons or DEFAULT_HORIZONS))
    if reports is None:
        from tradingagents.storage.report_store import list_reports

        evaluation_as_of = evaluation_as_of or _now_utc()
        reports_list = list_reports(ticker=ticker, limit=limit, owner=owner)
    else:
        evaluation_as_of = evaluation_as_of or _now_utc()
        reports_list = list(reports)
    if evaluation_as_of.tzinfo is None:
        evaluation_as_of = evaluation_as_of.replace(tzinfo=timezone.utc)
    evaluation_as_of = evaluation_as_of.astimezone(timezone.utc)
    evaluation_date_sh = as_cn(evaluation_as_of).date()

    population_reasons = {"invalid_report_key": 0, "archived": 0, "duplicate": 0}
    valid_records: list[dict[str, Any]] = []
    for report in reports_list:
        if not isinstance(report, dict) or not _report_key_ok(report):
            population_reasons["invalid_report_key"] += 1
            continue
        if bool(report.get("archived")):
            population_reasons["archived"] += 1
            continue
        valid_records.append(report)

    # Deduplicate reports that carry a complete shadow identity key.
    by_key: dict[tuple[Any, ...], list[dict[str, Any]]] = defaultdict(list)
    for report in valid_records:
        shadow = _shadow_of(report)
        key = _dedup_key(report, shadow)
        if key is not None:
            by_key[key].append(report)
    duplicate_ids: set[int] = set()
    for entries in by_key.values():
        if len(entries) <= 1:
            continue
        winner = max(entries, key=lambda r: int(r["id"]))
        for entry in entries:
            if entry is not winner:
                duplicate_ids.add(int(entry["id"]))
    population_records = [
        report for report in valid_records if int(report["id"]) not in duplicate_ids
    ]
    population_reasons["duplicate"] = len(duplicate_ids)

    warnings: list[str] = []
    factor_unavailable_score: dict[str, int] = {"composite": 0, **{n: 0 for n in COMPONENT_ORDER}}

    # Price window prefetch for records with usable keys.
    loader = price_loader or _default_price_loader
    trade_dates: dict[str, list[date]] = defaultdict(list)
    for report in population_records:
        code = str(report.get("ticker") or "").strip()
        td = _parse_date(report.get("trade_date"))
        if code and td is not None:
            trade_dates[code].append(td)
    max_horizon = max(horizons) if horizons else 20
    frames: dict[str, pd.DataFrame] = {}
    provenance_by_ticker: dict[str, dict[str, Any]] = {}
    for code, dates in trade_dates.items():
        start = min(dates) - timedelta(days=10)
        end = max(dates) + timedelta(days=int(max_horizon * 1.6) + 30)
        try:
            raw = loader(code, start.isoformat(), end.isoformat())
        except Exception as exc:
            warnings.append(f"{code} 行情获取失败：{type(exc).__name__}: {exc}")
            raw = None
        data, provenance, frame_warnings = _normalize_price_frame(
            raw, evaluation_date=evaluation_date_sh
        )
        frames[code] = data
        provenance_by_ticker[code] = provenance
        warnings.extend(f"{code}: {item}" for item in frame_warnings)
    price_windows = {
        code: {
            "latest_bar_date": (
                frame["Date"].iloc[-1].date().isoformat() if not frame.empty else None
            ),
            "rows": int(len(frame)),
            "hash": _window_digest(frame),
            "provenance": provenance_by_ticker.get(code) or {},
        }
        for code, frame in frames.items()
    }

    group_excluded: dict[tuple[Any, ...], dict[str, int]] = defaultdict(
        lambda: {reason: 0 for reason in ROW_REASONS}
    )
    group_input_counts: dict[tuple[Any, ...], int] = defaultdict(int)
    group_matured: dict[tuple[Any, ...], list[dict[str, Any]]] = defaultdict(list)
    group_gap_warnings: dict[tuple[Any, ...], int] = defaultdict(int)
    all_candidates: dict[tuple[Any, ...], dict[str, Any]] = {}

    for report in population_records:
        code = str(report.get("ticker") or "").strip()
        td = _parse_date(report.get("trade_date"))
        report_id = int(report["id"])
        shadow = _shadow_of(report)
        if shadow is None or td is None:
            factor_unavailable_score["composite"] += 1
            continue
        frame = frames.get(code)
        if frame is None:
            frame = pd.DataFrame(columns=["Date", "Close"])
        provenance = provenance_by_ticker.get(code) or {}
        adjust_used = str(provenance.get("adjust_used") or "qfq")
        realtime_flag = bool(provenance.get("realtime_appended"))
        if not shadow.get("trade_date"):
            shadow = dict(shadow)
            shadow["trade_date"] = td.isoformat()
        candidates = _factor_candidates(shadow)
        for candidate in candidates:
            factor = candidate["factor"]
            score = candidate["score"]
            if score is None:
                factor_unavailable_score[factor] += 1
                continue
            signature = candidate["signature"]
            band = _score_band(round(float(score), 2))
            for horizon in horizons:
                group_key = (
                    factor,
                    signature,
                    candidate.get("component_mask"),
                    band,
                    horizon,
                )
                all_candidates[group_key] = {
                    "factor": factor,
                    "score_config_signature": signature,
                    "component_mask": candidate.get("component_mask"),
                    "score_band": band,
                    "horizon": horizon,
                }
                group_input_counts[group_key] += 1
                if not signature:
                    _exclude(group_excluded, group_key, "unavailable_source")
                    continue
                if not candidate["source_usable"]:
                    _exclude(group_excluded, group_key, "unavailable_source")
                    continue
                # Find signal index (last bar <= signal/trade date).
                if frame.empty:
                    _exclude(group_excluded, group_key, "not_mature")
                    continue
                stamps = frame["Date"].dt.date
                signal_positions = [i for i, d in enumerate(stamps) if d <= td]
                if not signal_positions:
                    _exclude(group_excluded, group_key, "not_mature")
                    continue
                signal_index = signal_positions[-1]
                entry_index = signal_index + 1
                exit_index = signal_index + horizon
                if (
                    horizon <= 0
                    or entry_index >= len(frame)
                    or exit_index >= len(frame)
                    or entry_index > exit_index
                ):
                    _exclude(group_excluded, group_key, "not_mature")
                    continue
                if adjust_used != "qfq":
                    _exclude(group_excluded, group_key, "unadjusted_price_fallback")
                    continue
                if realtime_flag:
                    _exclude(group_excluded, group_key, "realtime_bar")
                    continue
                entry_bar = frame.iloc[entry_index]
                exit_bar = frame.iloc[exit_index]
                entry_open = _finite(entry_bar.get("Open"))
                if entry_open is None or entry_open <= 0:
                    _exclude(group_excluded, group_key, "fallback_entry")
                    continue
                entry_date = frame["Date"].iloc[entry_index].date()
                exit_date = frame["Date"].iloc[exit_index].date()
                if entry_date > exit_date:
                    _exclude(group_excluded, group_key, "invalid_interval")
                    continue
                prev_close = _finite(frame["Close"].iloc[signal_index])
                untradable, _ = _entry_untradable(code, entry_bar, prev_close)
                if untradable:
                    _exclude(group_excluded, group_key, "untradable")
                    continue
                exit_close = _finite(exit_bar.get("Close"))
                if exit_close is None or exit_close <= 0:
                    _exclude(group_excluded, group_key, "not_mature")
                    continue
                gross = exit_close / entry_open - 1.0
                net = gross - ROUND_TRIP_COST_RATE
                signal_date = frame["Date"].iloc[signal_index].date()
                if (exit_date - signal_date).days > horizon * 1.7 + 10:
                    group_gap_warnings[group_key] += 1
                group_matured[group_key].append(
                    {
                        "ticker": code,
                        "report_id": report_id,
                        "entry_date": entry_date,
                        "exit_date": exit_date,
                        "gross_return": gross,
                        "net_return": net,
                    }
                )

    groups: list[dict[str, Any]] = []
    for group_key, meta in sorted(
        all_candidates.items(),
        key=lambda pair: (
            str(pair[1]["factor"]),
            str(pair[1]["score_config_signature"]),
            str(pair[1]["component_mask"] or ""),
            str(pair[1]["score_band"]),
            int(pair[1]["horizon"]),
        ),
    ):
        ordered = sorted(
            group_matured.get(group_key, []),
            key=lambda row: (
                row["exit_date"],
                row["entry_date"],
                row["ticker"],
                row["report_id"],
            ),
        )
        selected: list[dict[str, Any]] = []
        last_selected_exit: date | None = None
        for row in ordered:
            if last_selected_exit is not None and row["entry_date"] <= last_selected_exit:
                continue
            selected.append(row)
            last_selected_exit = row["exit_date"]
        effective_n = len(selected)
        matured_count = len(ordered)
        mean_net = (
            _round6(sum(row["net_return"] for row in selected) / effective_n)
            if effective_n
            else None
        )
        positive_rate = (
            round(sum(1 for row in selected if row["net_return"] > 0) / effective_n, 6)
            if effective_n
            else None
        )
        excluded = {
            reason: int(group_excluded[group_key].get(reason, 0))
            for reason in ROW_REASONS
        }
        excluded["duplicate"] = 0
        groups.append(
            {
                "factor": meta["factor"],
                "score_config_signature": meta["score_config_signature"],
                "component_mask": meta["component_mask"],
                "score_band": meta["score_band"],
                "horizon": int(meta["horizon"]),
                "input_count": int(group_input_counts[group_key]),
                "matured_count": int(matured_count),
                "excluded_count": int(sum(excluded.values())),
                "excluded_reasons": {
                    reason: int(excluded.get(reason, 0)) for reason in EXCLUDED_REASONS
                },
                "overlap_excluded_count": int(matured_count - effective_n),
                "effective_n": int(effective_n),
                "mean_net_forward_return": mean_net,
                "net_positive_rate": positive_rate,
                "sample_insufficient": bool(effective_n < MIN_EFFECTIVE_SAMPLE),
                "min_effective_sample": MIN_EFFECTIVE_SAMPLE,
                "gap_warning_count": int(group_gap_warnings.get(group_key, 0)),
                "exploratory": True,
                "label": "探索性统计：样本不足时不具备结论意义，不代表预测能力",
            }
        )

    population_ids = sorted(
        int(report["id"])
        for report in reports_list
        if isinstance(report, dict) and _report_key_ok(report)
    )
    population_hash = sha256_canonical(
        {
            "report_ids": population_ids,
            "evaluation_as_of": evaluation_as_of.isoformat(),
        }
    )
    return {
        "success": True,
        "evaluation_as_of": evaluation_as_of.isoformat(),
        "evaluation_timezone": "UTC",
        "evaluation_date_shanghai": evaluation_date_sh.isoformat(),
        "population": {
            "input_count": len(reports_list),
            "valid_key_count": len(population_ids),
            "report_ids": population_ids,
            "population_hash": population_hash,
            "excluded_reasons": population_reasons,
        },
        "factor_excluded_reasons": {
            "unavailable_score": factor_unavailable_score,
        },
        "bar_completion_basis": "persisted_qfq_bar_strictly_before_eval_date",
        "residual_risk_warning": RESIDUAL_RISK_WARNING,
        "horizons": list(horizons),
        "min_effective_sample": MIN_EFFECTIVE_SAMPLE,
        "groups": groups,
        "price_windows": price_windows,
        "warnings": list(dict.fromkeys(warnings + [RESIDUAL_RISK_WARNING])),
        "exploratory": True,
    }


__all__ = [
    "EXCLUDED_REASONS",
    "RESIDUAL_RISK_WARNING",
    "evaluate_shadow_scores",
]
