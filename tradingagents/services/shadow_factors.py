"""Experimental shadow factor score (diagnostic only).

This module never feeds the existing rating, decision plan or position sizing.
It emits a versioned, self-describing cross-factor score alongside a report so
that the score can be evaluated later.  See the planning contract in
``.omc/plans/prd-stock-analysis-optimization.md`` for the normative rules.
"""

from __future__ import annotations

import hashlib
import json
import math
import unicodedata
from datetime import date, datetime, timezone
from typing import Any

import pandas as pd

from tradingagents.timeutil import as_cn

SCORE_VERSION = "shadow-v1"
SCHEMA_NAME = "shadow_factor_score"
FORMULA_IDS = {
    "market_environment": "breadth_midrank_v1",
    "industry": "industry_rotation_v1",
    "company": "screener_balanced_v1",
    "technical": "technical_net_strength_v1",
}
SCREENER_UNIVERSE_VERSION = "screener_balanced_v1"
COMPONENT_ORDER = ("market_environment", "industry", "company", "technical")
COMPOSITE_MIN_VALID = 3
COMPANY_MIN_COVERAGE = 0.50
QUOTE_MAX_AGE_SECONDS = 600
DISPLAY_LABEL = "实验性影子分（未验证，不参与评级/仓位）"
INDUSTRY_WEIGHTS = {
    "change_5d": 0.45,
    "main_net_ratio_5d": 0.35,
    "change_today": 0.20,
}
COMPANY_WEIGHTS = {
    "value": 0.20,
    "quality": 0.20,
    "growth": 0.15,
    "momentum": 0.20,
    "liquidity": 0.15,
    "capital": 0.10,
}


def canonical_json(value: Any) -> str:
    """Canonical JSON used for signatures and input hashes."""
    return json.dumps(
        _canonicalize(value),
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
        allow_nan=False,
    )


def sha256_canonical(value: Any) -> str:
    return hashlib.sha256(canonical_json(value).encode("utf-8")).hexdigest()


def _canonicalize(value: Any) -> Any:
    if isinstance(value, dict):
        return {
            str(key): _canonicalize(item)
            for key, item in sorted(value.items(), key=lambda pair: str(pair[0]))
        }
    if isinstance(value, (list, tuple)):
        return [_canonicalize(item) for item in value]
    if isinstance(value, datetime):
        if value.tzinfo is None:
            value = value.replace(tzinfo=timezone.utc)
        return value.astimezone(timezone.utc).isoformat()
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, bool) or value is None or isinstance(value, int):
        return value
    if isinstance(value, float):
        if not math.isfinite(value):
            return None
        return round(value, 8)
    if isinstance(value, str):
        return unicodedata.normalize("NFKC", value)
    try:
        if pd.isna(value):
            return None
    except Exception:
        pass
    return str(value)


def _round2(value: float) -> float:
    return round(float(value), 2)


def _finite(value: Any) -> float | None:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) else None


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


def _iso_utc(value: datetime | None) -> str:
    if value is None:
        return ""
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc).isoformat()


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


def normalize_text(value: Any) -> str:
    text = unicodedata.normalize("NFKC", str(value or ""))
    text = " ".join(text.split())
    return "".join(ch.upper() if "a" <= ch <= "z" else ch for ch in text)


def _score_band(score: float | None) -> str | None:
    if score is None or not math.isfinite(float(score)):
        return None
    value = float(score)
    if value < 40.0:
        return "0-39"
    if value < 60.0:
        return "40-59"
    return "60-100"


def _component(
    name: str,
    *,
    source_name: str,
    data_date: str | None,
    status: str,
    score: float | None = None,
    input_basis: dict[str, Any] | None = None,
    warnings: list[str] | None = None,
    fetch_completed_at: datetime | None = None,
    available_at: datetime | str | None = None,
    extra: dict[str, Any] | None = None,
) -> dict[str, Any]:
    basis = input_basis if isinstance(input_basis, dict) else {}
    avail_dt = _parse_dt(available_at)
    if avail_dt is not None:
        availability_basis = "upstream_available_at"
        source_time_unknown = False
    else:
        availability_basis = "local_fetch_time"
        source_time_unknown = True
    result: dict[str, Any] = {
        "status": status,
        "score": _round2(score) if score is not None and math.isfinite(float(score)) else None,
        "score_band": _score_band(score) if score is not None else None,
        "formula_id": FORMULA_IDS.get(name, ""),
        "source": {
            "name": source_name,
            "status": status,
            "data_date": data_date,
            "available_at": _iso_utc(avail_dt) if avail_dt is not None else None,
            "fetch_completed_at": _iso_utc(fetch_completed_at) if fetch_completed_at else "",
            "availability_basis": availability_basis,
            "source_time_unknown": source_time_unknown,
        },
        "input_basis": basis,
        "input_basis_hash": sha256_canonical(basis),
        "warnings": list(warnings or []),
    }
    if extra:
        result.update(extra)
    return result


def technical_score(net_score: Any, strength: Any) -> float | None:
    net = _finite(net_score)
    cons = _finite(strength)
    if net is None or cons is None:
        return None
    scaled = max(-1.0, min(1.0, net / 50.0))
    weight = max(0.0, min(1.0, cons / 100.0))
    value = round(50.0 + 50.0 * scaled * weight)
    return max(0.0, min(100.0, float(value)))


def technical_component(
    strategy_result: dict[str, Any] | None,
    trade_date: str,
    *,
    fetch_completed_at: datetime | None = None,
) -> dict[str, Any]:
    result = strategy_result if isinstance(strategy_result, dict) else {}
    as_of = str(result.get("as_of") or "")[:10]
    if not result or not result.get("success", False):
        return _component(
            "technical",
            source_name="strategy_scan",
            data_date=as_of or None,
            status="unavailable",
            warnings=["策略扫描不可用或为空"],
            fetch_completed_at=fetch_completed_at,
        )
    if as_of != trade_date:
        return _component(
            "technical",
            source_name="strategy_scan",
            data_date=as_of or None,
            status="unavailable",
            warnings=["策略扫描日期与交易日不一致"],
            fetch_completed_at=fetch_completed_at,
        )
    summary = result.get("summary") or {}
    net = _finite(summary.get("net_score"))
    strength = _finite(summary.get("strength"))
    if net is None or strength is None:
        return _component(
            "technical",
            source_name="strategy_scan",
            data_date=as_of,
            status="unavailable",
            warnings=["策略净分或强度非有限值"],
            fetch_completed_at=fetch_completed_at,
        )
    selected = sorted({str(key) for key in (result.get("selected_strategies") or [])})
    score = technical_score(net, strength)
    basis = {
        "formula_id": FORMULA_IDS["technical"],
        "net_score": net,
        "strength": strength,
        "selected_strategy_keys": selected,
    }
    return _component(
        "technical",
        source_name="strategy_scan",
        data_date=as_of,
        status="ok",
        score=score,
        input_basis=basis,
        fetch_completed_at=fetch_completed_at,
    )


def environment_component(
    history: dict[str, Any] | None,
    trade_date: str,
    *,
    fetch_completed_at: datetime | None = None,
) -> dict[str, Any]:
    data = history if isinstance(history, dict) else {}
    series = data.get("series") if isinstance(data.get("series"), list) else []
    rows: list[tuple[date, float]] = []
    for item in series:
        if not isinstance(item, dict):
            continue
        item_date = _parse_date(item.get("date"))
        value = _finite(item.get("up_ratio"))
        if item_date is None or value is None:
            continue
        if item_date.isoformat() <= trade_date:
            rows.append((item_date, value))
    if not rows:
        return _component(
            "market_environment",
            source_name="get_sentiment_history",
            data_date=None,
            status="unavailable",
            warnings=["情绪历史为空或没有不晚于交易日的样本"],
            fetch_completed_at=fetch_completed_at,
        )
    rows.sort(key=lambda pair: pair[0])
    latest_date, latest_value = rows[-1]
    if latest_date.isoformat() != trade_date:
        return _component(
            "market_environment",
            source_name="get_sentiment_history",
            data_date=latest_date.isoformat(),
            status="unavailable",
            warnings=["情绪历史最新快照日期与交易日不一致"],
            fetch_completed_at=fetch_completed_at,
        )
    n = len(rows)
    reliable = bool(data.get("reliable")) and n >= 20
    if not reliable:
        return _component(
            "market_environment",
            source_name="get_sentiment_history",
            data_date=latest_date.isoformat(),
            status="unavailable",
            warnings=["情绪历史样本不足 20 天或未标记为可靠"],
            fetch_completed_at=fetch_completed_at,
        )
    values = [value for _, value in rows]
    below = sum(1 for value in values if value < latest_value - 1e-12)
    equal = sum(1 for value in values if abs(value - latest_value) <= 1e-12)
    score = _round2(100.0 * (below + 0.5 * equal) / n)
    basis = {
        "formula_id": FORMULA_IDS["market_environment"],
        "latest_date": latest_date.isoformat(),
        "latest_up_ratio": latest_value,
        "samples": n,
        "below": below,
        "equal": equal,
        "sample_start": rows[0][0].isoformat(),
        "sample_end": latest_date.isoformat(),
        "reliable": reliable,
    }
    return _component(
        "market_environment",
        source_name="get_sentiment_history",
        data_date=latest_date.isoformat(),
        status="ok",
        score=score,
        input_basis=basis,
        fetch_completed_at=fetch_completed_at,
    )


def _rank_pct_average(values: list[float], target: float) -> tuple[float, int, int, int]:
    """Pandas average-percentile rank of ``target`` in 0-100, plus counts."""
    if not values:
        return 0.0, 0, 0, 0
    series = pd.Series(values, dtype=float)
    rank = series.rank(pct=True, method="average")
    matches = [index for index, value in enumerate(values) if value == target]
    if not matches:
        return 0.0, 0, 0, len(values)
    score = float(rank.iloc[matches[0]]) * 100.0
    below = sum(1 for value in values if value < target - 1e-12)
    equal = sum(1 for value in values if abs(value - target) <= 1e-12)
    return score, below, equal, len(values)


def industry_component(
    universe: dict[str, Any] | None,
    industry: str | None,
    trade_date: str,
    *,
    fetch_completed_at: datetime | None = None,
) -> dict[str, Any]:
    data = universe if isinstance(universe, dict) else {}
    session_date = str(data.get("session_date") or "")[:10] or None
    rows = data.get("rows") if isinstance(data.get("rows"), list) else []
    if not data.get("success", False) or not rows:
        return _component(
            "industry",
            source_name="get_industry_rotation_universe",
            data_date=session_date,
            status="unavailable",
            warnings=list(data.get("warnings") or ["行业轮动横截面不可用"]),
            fetch_completed_at=fetch_completed_at,
        )
    if session_date is None:
        return _component(
            "industry",
            source_name="get_industry_rotation_universe",
            data_date=None,
            status="unavailable",
            warnings=["session_date_unknown：数据源未提供显式交易日，仅可作上下文"],
            fetch_completed_at=fetch_completed_at,
        )
    if session_date != trade_date:
        return _component(
            "industry",
            source_name="get_industry_rotation_universe",
            data_date=session_date,
            status="unavailable",
            warnings=["session_mismatch：数据源交易日与交易日不一致"],
            fetch_completed_at=fetch_completed_at,
        )
    target = normalize_text(industry)
    if not target:
        return _component(
            "industry",
            source_name="get_industry_rotation_universe",
            data_date=session_date,
            status="unavailable",
            warnings=["缺少目标行业"],
            fetch_completed_at=fetch_completed_at,
        )
    by_name: dict[str, list[dict[str, Any]]] = {}
    for row in rows:
        if not isinstance(row, dict):
            continue
        key = normalize_text(row.get("name"))
        if key:
            by_name.setdefault(key, []).append(row)
    matches = by_name.get(target) or []
    if not matches:
        return _component(
            "industry",
            source_name="get_industry_rotation_universe",
            data_date=session_date,
            status="unavailable",
            warnings=["目标行业在完整轮动横截面中没有精确匹配"],
            fetch_completed_at=fetch_completed_at,
        )
    if len(matches) > 1:
        return _component(
            "industry",
            source_name="get_industry_rotation_universe",
            data_date=session_date,
            status="unavailable",
            warnings=["ambiguous：规范化行业名匹配到多条记录"],
            fetch_completed_at=fetch_completed_at,
        )
    matched = matches[0]
    field_scores: list[dict[str, Any]] = []
    score_sum = 0.0
    weight_sum = 0.0
    for field, weight in INDUSTRY_WEIGHTS.items():
        values: list[float] = []
        for row in rows:
            if not isinstance(row, dict):
                continue
            value = _finite(row.get(field))
            if value is not None:
                values.append(value)
        target_value = _finite(matched.get(field))
        if target_value is None or not values:
            continue
        rank_score, below, equal, finite_n = _rank_pct_average(values, target_value)
        score_sum += rank_score * weight
        weight_sum += weight
        field_scores.append(
            {
                "field": field,
                "raw_value": target_value,
                "rank_direction": "higher_better",
                "score": _round2(rank_score),
                "below": below,
                "equal": equal,
                "finite_n": finite_n,
                "weight": weight,
            }
        )
    if weight_sum <= 0:
        return _component(
            "industry",
            source_name="get_industry_rotation_universe",
            data_date=session_date,
            status="unavailable",
            warnings=["行业字段全部缺失"],
            fetch_completed_at=fetch_completed_at,
        )
    score = _round2(score_sum / weight_sum)
    basis = {
        "formula_id": FORMULA_IDS["industry"],
        "session_date": session_date,
        "target_industry": normalize_text(industry),
        "matched_name": normalize_text(matched.get("name")),
        "fields": field_scores,
        "universe_rows": len(rows),
    }
    return _component(
        "industry",
        source_name="get_industry_rotation_universe",
        data_date=session_date,
        status="ok",
        score=score,
        input_basis=basis,
        fetch_completed_at=fetch_completed_at,
    )


def _frame_digest(frame: pd.DataFrame, columns: list[str]) -> str:
    if frame is None or frame.empty:
        return sha256_canonical({"rows": 0})
    present = [column for column in columns if column in frame.columns]
    data = frame[present].copy()
    records: list[list[Any]] = []
    for _, row in data.iterrows():
        item: list[Any] = []
        for column in present:
            value = row.get(column)
            if isinstance(value, (pd.Timestamp, datetime)):
                item.append(value.date().isoformat() if hasattr(value, "date") else str(value))
            elif isinstance(value, date):
                item.append(value.isoformat())
            elif value is None or (isinstance(value, float) and not math.isfinite(value)):
                item.append(None)
            else:
                try:
                    if pd.isna(value):
                        item.append(None)
                        continue
                except Exception:
                    pass
                if isinstance(value, (int, float, bool, str)):
                    item.append(value)
                else:
                    item.append(str(value))
        records.append(item)
    records.sort(key=lambda row: [str(item) for item in row])
    return sha256_canonical({"columns": present, "rows": records})


def _filter_financials_for_shadow(
    financials: pd.DataFrame | None, trade_date: date
) -> tuple[pd.DataFrame, list[str]]:
    warnings: list[str] = []
    if financials is None or financials.empty:
        return pd.DataFrame(), ["财务快照为空"]
    frame = financials.copy()
    if "announce_date" not in frame.columns:
        return pd.DataFrame(), ["财务快照缺少公告日，无法证明可用时点，已全部剔除"]
    announced = pd.to_datetime(frame["announce_date"], errors="coerce")
    unknown = announced.isna()
    if bool(unknown.any()):
        warnings.append(f"{int(unknown.sum())} 条财务记录缺少公告日，已剔除")
    frame["_announce_sort"] = announced
    frame = frame[(~unknown) & (announced.dt.date <= trade_date)].copy()
    if frame.empty:
        return frame, warnings + ["没有公告日不晚于交易日的财务记录"]
    frame = frame.sort_values("_announce_sort").drop_duplicates(
        subset=["code"], keep="last"
    )
    return frame.drop(columns=["_announce_sort"]).reset_index(drop=True), warnings


def company_component(
    ticker: str,
    trade_date: str,
    snapshot: pd.DataFrame | None,
    financials: pd.DataFrame | None,
    *,
    fetch_completed_at: datetime | None = None,
) -> dict[str, Any]:
    from tradingagents.dataflows.ashare_rules import normalize_code
    from tradingagents.services.screener import (
        SCREENER_STYLES,
        _apply_filters,
        _composite,
        _factor_scores,
    )

    td = _parse_date(trade_date)
    if td is None:
        return _component(
            "company",
            source_name="get_universe_snapshot+get_financial_snapshot",
            data_date=None,
            status="unavailable",
            warnings=["交易日无法解析"],
            fetch_completed_at=fetch_completed_at,
        )
    if snapshot is None or snapshot.empty:
        return _component(
            "company",
            source_name="get_universe_snapshot+get_financial_snapshot",
            data_date=trade_date,
            status="unavailable",
            warnings=list(getattr(snapshot, "attrs", {}).get("warnings") or [])
            + ["全市场快照为空"],
            fetch_completed_at=fetch_completed_at,
        )
    fin_filtered, fin_warnings = _filter_financials_for_shadow(financials, td)
    warnings: list[str] = list(getattr(snapshot, "attrs", {}).get("warnings") or [])
    warnings.extend(fin_warnings)
    frame = snapshot.copy()
    if not fin_filtered.empty:
        frame = frame.merge(fin_filtered, on="code", how="left", suffixes=("", "_fin"))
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
    try:
        filtered, counts = _apply_filters(frame, params)
    except Exception as exc:
        return _component(
            "company",
            source_name="get_universe_snapshot+get_financial_snapshot",
            data_date=trade_date,
            status="unavailable",
            warnings=warnings + [f"默认选股过滤失败：{type(exc).__name__}: {exc}"],
            fetch_completed_at=fetch_completed_at,
        )
    if filtered.empty:
        return _component(
            "company",
            source_name="get_universe_snapshot+get_financial_snapshot",
            data_date=trade_date,
            status="unavailable",
            warnings=warnings + ["过滤后候选池为空"],
            fetch_completed_at=fetch_completed_at,
        )
    filtered = filtered.reset_index(drop=True)
    factors = _factor_scores(filtered)
    composite, coverage = _composite(factors, "balanced")
    codes = filtered.get("code")
    code = normalize_code(ticker)
    mask = (
        codes.astype(str).map(normalize_code) == code
        if codes is not None
        else pd.Series(False, index=filtered.index)
    )
    if bool(mask.sum()) != 1:
        return _component(
            "company",
            source_name="get_universe_snapshot+get_financial_snapshot",
            data_date=trade_date,
            status="unavailable",
            warnings=warnings + ["目标标的不在默认过滤后的候选池内"],
            fetch_completed_at=fetch_completed_at,
        )
    index = int(mask[mask].index[0])
    target_coverage = float(coverage.iloc[index]) if len(coverage) else 0.0
    factor_scores: dict[str, Any] = {}
    for factor in COMPANY_WEIGHTS:
        if factor in factors.columns:
            value = _finite(factors[factor].iloc[index])
            factor_scores[factor] = _round2(value) if value is not None else None
        else:
            factor_scores[factor] = None
    composite_value = _finite(composite.iloc[index])
    snapshot_digest = _frame_digest(
        snapshot,
        [
            "code",
            "name",
            "price",
            "change_pct",
            "amount",
            "volume_ratio",
            "turnover",
            "pe_ttm",
            "pb",
            "market_cap",
            "change_60d",
            "change_ytd",
        ],
    )
    financial_digest = _frame_digest(
        fin_filtered,
        [
            "code",
            "roe",
            "gross_margin",
            "ocf_ps",
            "revenue_growth",
            "profit_growth",
            "announce_date",
            "industry",
        ],
    )
    basis = {
        "formula_id": FORMULA_IDS["company"],
        "screener_universe_version": SCREENER_UNIVERSE_VERSION,
        "ticker": code,
        "target_coverage": _round2(target_coverage),
        "factor_scores": factor_scores,
        "weights": dict(SCREENER_STYLES["balanced"]["weights"]),
        "filter_params": params,
        "counts": counts,
        "universe_rows": int(len(snapshot)),
        "filtered_rows": int(len(filtered)),
        "financial_rows": int(len(fin_filtered)),
        "snapshot_digest": snapshot_digest,
        "financial_digest": financial_digest,
    }
    if composite_value is None or target_coverage < COMPANY_MIN_COVERAGE:
        return _component(
            "company",
            source_name="get_universe_snapshot+get_financial_snapshot",
            data_date=trade_date,
            status="unavailable",
            score=None,
            input_basis=basis,
            warnings=warnings
            + [f"公司因子覆盖度不足（{target_coverage:.2f} < {COMPANY_MIN_COVERAGE}）"],
            fetch_completed_at=fetch_completed_at,
        )
    return _component(
        "company",
        source_name="get_universe_snapshot+get_financial_snapshot",
        data_date=trade_date,
        status="ok",
        score=_round2(composite_value),
        input_basis=basis,
        warnings=warnings,
        fetch_completed_at=fetch_completed_at,
    )


def score_config_signature(
    selected_strategy_keys: list[str] | tuple[str, ...] | None,
) -> str:
    payload = {
        "score_version": SCORE_VERSION,
        "formula_ids": dict(FORMULA_IDS),
        "sorted_strategy_keys": sorted({str(key) for key in (selected_strategy_keys or [])}),
        "screener_universe_version": SCREENER_UNIVERSE_VERSION,
    }
    return sha256_canonical(payload)


def component_mask(components: dict[str, dict[str, Any]]) -> str:
    bits = []
    for name in COMPONENT_ORDER:
        component = components.get(name) or {}
        score = component.get("score")
        ok = component.get("status") == "ok" and _finite(score) is not None
        bits.append("1" if ok else "0")
    return "".join(bits)


def _empty_components(reason: str) -> dict[str, dict[str, Any]]:
    result: dict[str, dict[str, Any]] = {}
    for name in COMPONENT_ORDER:
        result[name] = _component(
            name,
            source_name={
                "market_environment": "get_sentiment_history",
                "industry": "get_industry_rotation_universe",
                "company": "get_universe_snapshot+get_financial_snapshot",
                "technical": "strategy_scan",
            }[name],
            data_date=None,
            status="unavailable",
            warnings=[reason],
        )
    return result


def _not_point_in_time_safe_result(
    ticker: str,
    trade_date: str,
    observed_at: datetime,
    strategy_result: dict[str, Any] | None,
) -> dict[str, Any]:
    selected = sorted(
        {str(key) for key in ((strategy_result or {}).get("selected_strategies") or [])}
    )
    components = _empty_components("not_point_in_time_safe")
    return {
        "schema": SCHEMA_NAME,
        "score_version": SCORE_VERSION,
        "status": "not_point_in_time_safe",
        "experimental": True,
        "display_label": DISPLAY_LABEL,
        "ticker": str(ticker or ""),
        "trade_date": str(trade_date or ""),
        "observed_at": _iso_utc(observed_at),
        "formula_ids": dict(FORMULA_IDS),
        "screener_universe_version": SCREENER_UNIVERSE_VERSION,
        "selected_strategy_keys": selected,
        "score_config_signature": score_config_signature(selected),
        "components": components,
        "component_mask": "0000",
        "component_coverage": 0.0,
        "composite_score": None,
        "composite_score_band": None,
        "warnings": ["历史日期或策略日期不匹配：影子分不可用（非 point-in-time）"],
    }


def assemble_shadow_score(
    ticker: str,
    trade_date: str,
    strategy_result: dict[str, Any] | None,
    components: dict[str, dict[str, Any]],
    *,
    observed_at: datetime,
    selected_strategy_keys: list[str] | tuple[str, ...] | None = None,
) -> dict[str, Any]:
    """Validate component sources/timestamps and build the final shadow payload."""
    if observed_at.tzinfo is None:
        observed_at = observed_at.replace(tzinfo=timezone.utc)
    observed_at = observed_at.astimezone(timezone.utc)
    td = _parse_date(trade_date)
    strategy_as_of = str((strategy_result or {}).get("as_of") or "")[:10]
    if (
        td is None
        or td != as_cn(observed_at).date()
        or strategy_as_of != td.isoformat()
    ):
        return _not_point_in_time_safe_result(
            ticker, trade_date, observed_at, strategy_result
        )
    selected = sorted(
        {
            str(key)
            for key in (
                selected_strategy_keys
                if selected_strategy_keys is not None
                else ((strategy_result or {}).get("selected_strategies") or [])
            )
        }
    )
    normalized: dict[str, dict[str, Any]] = {}
    for name in COMPONENT_ORDER:
        raw = components.get(name)
        component = dict(raw) if isinstance(raw, dict) else {}
        source = dict(component.get("source") or {})
        warnings = list(component.get("warnings") or [])
        fetch_dt = _parse_dt(source.get("fetch_completed_at"))
        if fetch_dt is not None and fetch_dt > observed_at:
            warnings.append("fetch_completed_at 晚于 observed_at，来源无效")
            component["status"] = "unavailable"
            component["score"] = None
        avail_dt = _parse_dt(source.get("available_at"))
        if avail_dt is not None and avail_dt > observed_at:
            warnings.append("available_at 晚于 observed_at，来源无效")
            component["status"] = "unavailable"
            component["score"] = None
        if (
            name == "company"
            and component.get("status") == "ok"
            and fetch_dt is not None
        ):
            # 本地行情快照取数距 observed_at 的间隔只代表请求/缓存新鲜度，
            # 不代表提供方发布时间；超过 600 秒视为过期，公司分量不可用。
            age_seconds = (observed_at - fetch_dt).total_seconds()
            if age_seconds > QUOTE_MAX_AGE_SECONDS:
                warnings.append(
                    f"行情快照取数距 observed_at {int(age_seconds)} 秒，"
                    f"超过 {QUOTE_MAX_AGE_SECONDS} 秒上限，公司分量不可用"
                )
                component["status"] = "unavailable"
                component["score"] = None
        score = _finite(component.get("score"))
        if component.get("status") == "ok" and score is None:
            component["status"] = "unavailable"
            warnings.append("分量状态为 ok 但缺少有限分数")
        if component.get("status") == "ok" and score is not None:
            score = _round2(score)
            component["score"] = score
            component["score_band"] = _score_band(score)
        else:
            component["score"] = None
            component["score_band"] = None
            component["status"] = "unavailable"
        component["warnings"] = warnings
        component.setdefault("formula_id", FORMULA_IDS[name])
        normalized[name] = component

    mask = component_mask(normalized)
    valid_scores = [
        normalized[name]["score"]
        for name in COMPONENT_ORDER
        if mask[COMPONENT_ORDER.index(name)] == "1"
    ]
    valid_count = len(valid_scores)
    composite: float | None = None
    if valid_count >= COMPOSITE_MIN_VALID:
        composite = _round2(sum(valid_scores) / valid_count)
    coverage = round(valid_count / 4.0, 2)
    warnings: list[str] = []
    for name in COMPONENT_ORDER:
        warnings.extend(normalized[name].get("warnings") or [])
    status = (
        "ok"
        if valid_count == 4
        else ("partial" if valid_count > 0 else "unavailable")
    )
    return {
        "schema": SCHEMA_NAME,
        "score_version": SCORE_VERSION,
        "status": status,
        "experimental": True,
        "display_label": DISPLAY_LABEL,
        "ticker": str(ticker or ""),
        "trade_date": str(trade_date or ""),
        "observed_at": _iso_utc(observed_at),
        "formula_ids": dict(FORMULA_IDS),
        "screener_universe_version": SCREENER_UNIVERSE_VERSION,
        "selected_strategy_keys": selected,
        "score_config_signature": score_config_signature(selected),
        "components": normalized,
        "component_mask": mask,
        "component_coverage": coverage,
        "composite_score": composite,
        "composite_score_band": _score_band(composite),
        "warnings": list(dict.fromkeys(warnings)),
    }


def build_shadow_factor_score(
    ticker: str,
    trade_date: str,
    strategy_result: dict[str, Any] | None,
    industry: str | None = None,
    *,
    observed_at: datetime | None = None,
    sentiment_history: dict[str, Any] | None = None,
    industry_universe: dict[str, Any] | None = None,
    universe_snapshot: pd.DataFrame | None = None,
    financial_snapshot: pd.DataFrame | None = None,
    fetch_completed_at: dict[str, datetime] | None = None,
) -> dict[str, Any]:
    observed_at = observed_at or datetime.now(timezone.utc)
    if observed_at.tzinfo is None:
        observed_at = observed_at.replace(tzinfo=timezone.utc)
    observed_at = observed_at.astimezone(timezone.utc)
    td = _parse_date(trade_date)
    strategy_as_of = str((strategy_result or {}).get("as_of") or "")[:10]
    if (
        td is None
        or td != as_cn(observed_at).date()
        or strategy_as_of != td.isoformat()
    ):
        return _not_point_in_time_safe_result(
            ticker, trade_date, observed_at, strategy_result
        )
    times = fetch_completed_at or {}
    components: dict[str, dict[str, Any]] = {}
    for name, builder in (
        (
            "market_environment",
            lambda: environment_component(
                sentiment_history,
                td.isoformat(),
                fetch_completed_at=times.get("market_environment"),
            ),
        ),
        (
            "industry",
            lambda: industry_component(
                industry_universe,
                industry,
                td.isoformat(),
                fetch_completed_at=times.get("industry"),
            ),
        ),
        (
            "company",
            lambda: company_component(
                ticker,
                td.isoformat(),
                universe_snapshot,
                financial_snapshot,
                fetch_completed_at=times.get("company"),
            ),
        ),
        (
            "technical",
            lambda: technical_component(
                strategy_result,
                td.isoformat(),
                fetch_completed_at=times.get("technical"),
            ),
        ),
    ):
        try:
            components[name] = builder()
        except Exception as exc:
            source_name = {
                "market_environment": "get_sentiment_history",
                "industry": "get_industry_rotation_universe",
                "company": "get_universe_snapshot+get_financial_snapshot",
                "technical": "strategy_scan",
            }[name]
            components[name] = _component(
                name,
                source_name=source_name,
                data_date=None,
                status="unavailable",
                warnings=[f"{name} 计算异常：{type(exc).__name__}: {exc}"],
                fetch_completed_at=times.get(name),
            )
    return assemble_shadow_score(
        ticker,
        td.isoformat(),
        strategy_result,
        components,
        observed_at=observed_at,
    )


def _industry_from_financials(
    ticker: str, financials: pd.DataFrame | None, trade_date: date
) -> str | None:
    from tradingagents.dataflows.ashare_rules import normalize_code

    filtered, _ = _filter_financials_for_shadow(financials, trade_date)
    if filtered.empty or "industry" not in filtered.columns:
        return None
    code = normalize_code(ticker)
    matches = filtered[filtered["code"].astype(str).map(normalize_code) == code]
    if matches.empty:
        return None
    value = matches.iloc[-1].get("industry")
    try:
        if value is None or pd.isna(value):
            return None
    except Exception:
        return None
    text = str(value).strip()
    return text or None


def collect_shadow_factor_score(
    ticker: str,
    trade_date: str,
    strategy_result: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Collect real current-date sources and build the shadow score.

    Historical dates and strategy-bar mismatches return immediately before any
    live source is fetched.
    """
    from tradingagents.dataflows.macro_data import get_industry_rotation_universe
    from tradingagents.dataflows.screener_data import (
        get_financial_snapshot,
        get_universe_snapshot,
    )
    from tradingagents.services.market_sentiment import get_sentiment_history

    now = datetime.now(timezone.utc)
    td = _parse_date(trade_date)
    strategy_as_of = str((strategy_result or {}).get("as_of") or "")[:10]
    if td is None or td != as_cn(now).date() or strategy_as_of != td.isoformat():
        return _not_point_in_time_safe_result(ticker, trade_date, now, strategy_result)

    times: dict[str, datetime] = {}
    errors: list[str] = []

    def timed(key: str, fn: Any) -> Any:
        try:
            value = fn()
        except Exception as exc:  # pragma: no cover - optional source failure
            errors.append(f"{key} 获取失败：{type(exc).__name__}: {exc}")
            value = None
        finally:
            times[key] = datetime.now(timezone.utc)
        return value

    snapshot = timed("company_snapshot", get_universe_snapshot)
    financials = timed("company_financials", lambda: get_financial_snapshot(td))
    industry = _industry_from_financials(ticker, financials, td)
    sentiment = timed("market_environment", lambda: get_sentiment_history(days=60))
    rotation = timed("industry", get_industry_rotation_universe)
    observed_at = datetime.now(timezone.utc)
    fetch_times = {
        "company": times.get("company_financials") or times.get("company_snapshot"),
        "market_environment": times.get("market_environment"),
        "industry": times.get("industry"),
        "technical": observed_at,
    }
    result = build_shadow_factor_score(
        ticker,
        td.isoformat(),
        strategy_result,
        industry,
        observed_at=observed_at,
        sentiment_history=sentiment,
        industry_universe=rotation,
        universe_snapshot=snapshot,
        financial_snapshot=financials,
        fetch_completed_at=fetch_times,
    )
    if errors:
        result["warnings"] = list(dict.fromkeys(list(result.get("warnings") or []) + errors))
    return result


def format_shadow_factor_markdown(shadow: dict[str, Any] | None) -> str:
    if not isinstance(shadow, dict) or not shadow:
        return ""
    lines = [
        "### 实验性影子因子分（仅诊断，不参与评级/仓位）",
        "",
        f"- 状态：`{shadow.get('status', '')}`；版本：`{shadow.get('score_version', '')}`",
    ]
    if shadow.get("status") == "not_point_in_time_safe":
        lines.append("- 历史日期或策略日期不匹配：影子分不可用（非 point-in-time）。")
        return "\n".join(lines) + "\n"
    composite = shadow.get("composite_score")
    mask = shadow.get("component_mask", "")
    coverage = shadow.get("component_coverage")
    lines.append(
        f"- 影子综合分：{composite if composite is not None else '不可用'}"
        f"（覆盖 {coverage}，mask `{mask}`，实验性/未验证）"
    )
    labels = {
        "market_environment": "市场环境",
        "industry": "行业",
        "company": "公司",
        "technical": "技术",
    }
    for name in COMPONENT_ORDER:
        comp = (shadow.get("components") or {}).get(name) or {}
        score = comp.get("score")
        status = comp.get("status")
        source = comp.get("source") or {}
        lines.append(
            f"- {labels[name]}：{score if score is not None else '不可用'}"
            f"（状态 {status}，来源 {source.get('name', '')}，日期 {source.get('data_date') or '-'}）"
        )
    if shadow.get("warnings"):
        lines.append("- 提示：" + "；".join(str(item) for item in shadow["warnings"][:6]))
    return "\n".join(lines) + "\n"


__all__ = [
    "SCORE_VERSION",
    "SCREENER_UNIVERSE_VERSION",
    "FORMULA_IDS",
    "COMPONENT_ORDER",
    "DISPLAY_LABEL",
    "canonical_json",
    "sha256_canonical",
    "technical_score",
    "technical_component",
    "environment_component",
    "industry_component",
    "company_component",
    "score_config_signature",
    "component_mask",
    "assemble_shadow_score",
    "build_shadow_factor_score",
    "collect_shadow_factor_score",
    "format_shadow_factor_markdown",
]
