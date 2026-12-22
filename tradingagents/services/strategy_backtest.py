"""策略信号回测（信号有效性 + 事件驱动净值模拟）。

方法：
  - 对每个交易日，用截至当日的历史窗口重新计算策略信号；
  - 统计信号触发后的 5/10/20 日前瞻收益与胜率；
  - 样本窗口与实时扫描（``strategies/scanner.py``）一致：500 自然日；
  - 评估窗口切分为样本内（前 60%）与样本外（后 40%），两者分别统计；
  - 净值模拟统一委托给 ``services/backtest_engine.py``，与单策略回测共用
    同一套成本模型、ATR 止损、整手、T+1 与涨跌停约束。

WHY 需要这么严格：此前这里对 15 个策略 × 3 个前瞻周期 = 45 个统计量，
不做任何多重检验校正，也不做样本外确认，还按**样本内**均值排序，
等于教科书式的数据挖掘（data snooping）。现在：
  - 排名优先用样本外前瞻均值，样本外样本不足的条目降级并显式标注；
  - 每个策略给出单样本 t 检验的 p 值（纯 Python 实现，无 scipy）；
  - 跨策略做 Benjamini-Hochberg FDR 校正，给出 ``p_value_adjusted``；
  - 报告**有效样本量**（重叠观测按周期折算），低于门槛的条目标记
    ``sample_insufficient``，不允许被当成性能指标渲染。

参数与规则均为简化模型，不构成投资建议。
"""

from __future__ import annotations

import logging
import math
from datetime import datetime, timedelta
from itertools import product
from typing import Any

import pandas as pd

from tradingagents.services.backtest_engine import (
    LIVE_SCAN_WINDOW_DAYS,
    MIN_EFFECTIVE_SAMPLE,
    MIN_SIGNAL_TEST_SAMPLE,
    CostModel,
    ExecutionRules,
    atr_series,
    benjamini_hochberg,
    buy_and_hold,
    detect_gaps,
    lower_confidence_mean,
    non_overlapping_points,
    non_overlapping_returns,
    one_sample_t_test,
    simulate_trades,
)
from tradingagents.strategies.classic import (
    ALL_STRATEGIES,
    DEFAULT_STRATEGY_KEYS,
    STRATEGY_META,
    TUNABLE_DEFAULT_PARAMS,
    TUNABLE_PARAM_GRIDS,
    TUNABLE_STRATEGY_KEYS,
    validate_strategy_params,
)
from tradingagents.strategies.panel import IndicatorPanel, use_panel

logger = logging.getLogger(__name__)

STRATEGY_MAP = {func.__name__: func for func in ALL_STRATEGIES}
META_MAP = {item["key"]: item for item in STRATEGY_META}

#: 前瞻周期（交易日）。
HORIZONS = (5, 10, 20)

#: 排名所用的前瞻周期（与旧实现保持一致：10 日）。
RANK_HORIZON = 10

#: 样本内占比，其余为样本外。
IN_SAMPLE_RATIO = 0.6

#: 净值/交易层面的最小样本量门槛（与共享引擎一致）。
MIN_EFFECTIVE_SAMPLE_SIZE = MIN_EFFECTIVE_SAMPLE

#: 信号显著性检验的最小**非重叠**样本量。
MIN_SIGNAL_EFFECTIVE_SAMPLE = MIN_SIGNAL_TEST_SAMPLE

#: 评估窗口（自然日），与实时扫描保持一致。
EVALUATION_WINDOW_DAYS = LIVE_SCAN_WINDOW_DAYS

#: 共享成本模型（与单策略回测一致）。
COST_MODEL = CostModel()

#: 共享撮合规则（与单策略回测一致）。
EXECUTION_RULES = ExecutionRules()


def _fill_model() -> dict[str, Any]:
    """本次回测使用的成交模型（流动性参与率 / 封板排队 / 排队上限）。"""
    return {
        "volume_participation": EXECUTION_RULES.volume_participation,
        "limit_queue_ratio": EXECUTION_RULES.limit_queue_ratio,
        "max_queue_days": EXECUTION_RULES.max_queue_days,
    }


def _parse_date(value: str | None) -> datetime:
    if value:
        try:
            return datetime.strptime(str(value)[:10], "%Y-%m-%d")
        except ValueError:
            pass
    from tradingagents.timeutil import now_cn

    return now_cn().replace(tzinfo=None)


def _load_frame(ticker: str, end_date: str | None, days: int = EVALUATION_WINDOW_DAYS) -> pd.DataFrame:
    """加载评估窗口内的行情。

    WHY 用 500 自然日：实时扫描用的是 ``end - timedelta(days=500)``，
    回测如果只用 180 根 bar，被验证的对象与被部署的对象就不是同一个。
    """
    from tradingagents.services.backtest import _load_prices

    end = _parse_date(end_date)
    start = end - timedelta(days=days)
    frame = _load_prices(
        ticker, start.strftime("%Y-%m-%d"), end.strftime("%Y-%m-%d")
    )
    if frame is None or len(frame) < 80:
        raise ValueError(f"行情数据不足，无法回测策略：{ticker}")
    if frame.attrs.get("warnings"):
        frame.attrs["warnings"] = list(frame.attrs["warnings"])
    return frame


def _pit_context(
    ticker: str, frame: pd.DataFrame, end_date: str | None, stock_name: str
) -> dict[str, Any]:
    """为策略回测生成 PIT/退市口径说明（网络默认关闭，见 TA_PIT_NETWORK）。"""
    from tradingagents.services.instrument_meta import (
        audit_backtest_sample,
        pit_network_enabled,
    )

    end = _parse_date(end_date)
    start = end - timedelta(days=EVALUATION_WINDOW_DAYS)
    return audit_backtest_sample(
        ticker,
        start.strftime("%Y-%m-%d"),
        end.strftime("%Y-%m-%d"),
        frame=frame,
        stock_name=stock_name,
        allow_network=pit_network_enabled(),
    )


_STOCK_NAME_CACHE: dict[str, str] = {}


def _resolve_stock_name(ticker: str) -> str:
    """解析股票名称（仅用于 ST 涨跌停判断），**不触发网络请求**。

    只读取已经加载过的名称缓存/内置映射；拿不到名称时返回空串，此时
    主板 ST 会按 10% 而非 5% 处理——可接受，但不会为了回测去拉一次全市场
    名称表。
    """
    code = str(ticker or "").strip()
    if code in _STOCK_NAME_CACHE:
        return _STOCK_NAME_CACHE[code]
    name = ""
    try:
        from tradingagents.dataflows import akshare_adapter as adapter
        from tradingagents.dataflows.ashare_rules import normalize_code

        normalized = normalize_code(code)
        candidates = getattr(adapter, "_name_cache", {}) or {}
        for candidate_name, mapped in candidates.items():
            if mapped == normalized:
                name = str(candidate_name)
                break
        if not name:
            for candidate_name, mapped in getattr(
                adapter, "_CHINESE_NAME_MAP", {}
            ).items():
                if mapped == normalized:
                    name = str(candidate_name)
                    break
    except Exception:
        name = ""
    _STOCK_NAME_CACHE[code] = name
    return name


#: 结构性策略（缠论/波浪）需要的最小历史长度（根 bar）。
STRUCTURAL_WARMUP_BARS = 90


def _warmup_note(frame_len: int, start: int) -> tuple[str, int]:
    """评估窗口起点处的"历史长度不足"提示。

    WHY 需要说明：线上扫描每次都用**固定 500 自然日窗口**（≈340 根 bar），
    而回测逐 bar 重建信号时用的是"从评估窗口起点开始的递增前缀"。因此评估
    窗口最前面的若干根 bar，策略拿到的历史比线上短：

    * 少于 ~90 根 bar 时，缠论/波浪等结构性策略的判定与线上**明确不同**；
    * 更靠后的 bar，滚动类指标（MA/布林/量比）结果一致，RSI/MACD 因平滑
      存在极小差异（<1e-3），一般不影响阈值判定。

    这里把影响范围显式写进结果，避免用户把窗口起点的信号当成线上结论。
    """
    affected = max(0, min(STRUCTURAL_WARMUP_BARS, frame_len) - start)
    if affected <= 0:
        return "", 0
    note = (
        f"评估窗口起点后的前 {affected} 根 bar，策略输入历史不足 "
        f"{STRUCTURAL_WARMUP_BARS} 根，结构性策略（缠论/波浪）在这些 bar 上的"
        "判定与线上扫描不同，请谨慎解读；其余 bar 的滚动类指标与线上一致。"
    )
    return note, affected


def _data_warnings(
    frame: pd.DataFrame,
    start: int,
    end: int,
) -> list[str]:
    """回测/扫描必须显式暴露的数据质量问题。"""
    warnings = list(frame.attrs.get("warnings") or [])
    try:
        from tradingagents.services.backtest_engine import detect_gaps

        window = frame.iloc[max(0, start) : min(len(frame), end)]
        gaps = detect_gaps(window)
        long_gaps = [item for item in gaps if item["missing_sessions"] >= 10]
        if long_gaps:
            warnings.append(
                f"评估区间内有 {len(long_gaps)} 段超过 10 个工作日的行情缺口"
                "（可能为长期停牌或数据缺失），均线/ATR/前瞻收益可能失真"
            )
    except Exception:
        pass
    return warnings


def _build_signal_series(
    frame: pd.DataFrame,
    key: str,
    start: int,
    params: dict[str, Any] | None = None,
    panel: IndicatorPanel | None = None,
) -> tuple[list[dict], list[str]]:
    """逐 bar 重建策略信号，返回 ``(series, errors)``。

    WHY 给策略**整段历史**而不是固定 180 根：实时扫描就是把整段窗口喂给
    策略函数，两者必须一致，否则回测验证的是一个线上不存在的对象。

    WHY 返回异常信息：旧实现把所有异常静默记为"未触发"，代码缺陷或数据
    异常会伪装成"策略没有信号"，系统性压低触发率且无从发现。

    ``panel``：指标面板。传入后 MA/EMA/RSI/ATR/布林等因果指标整段只算
    一次，逐 bar 复用（O(n²) → O(n)）。面板与逐 bar 重算逐点相等，由
    ``tests/test_strategy_panel_parity.py`` 保证。

    ``params`` 只对 ``TUNABLE_STRATEGY_KEYS`` 生效；其它策略仍按原签名调用，
    避免为了寻优把 15 个策略全部改成可变参数。
    """
    func = STRATEGY_MAP.get(key)
    if func is None:
        return [], [f"未知策略：{key}"]
    tunable = key in TUNABLE_STRATEGY_KEYS
    series: list[dict] = []
    errors: list[str] = []
    n = len(frame)
    panel = panel or IndicatorPanel(frame)
    with use_panel(panel):
        for i in range(start, n):
            chunk = frame.iloc[: i + 1]
            try:
                signal = func(chunk, params=params) if tunable else func(chunk)
                series.append(
                    {
                        "index": i,
                        "date": frame["Date"].iloc[i].strftime("%Y-%m-%d"),
                        "triggered": bool(signal.triggered),
                        "direction": signal.direction,
                        "score": signal.score,
                    }
                )
            except Exception as exc:
                if len(errors) < 5:
                    message = f"{type(exc).__name__}: {exc}"
                    if message not in errors:
                        errors.append(message)
                series.append(
                    {
                        "index": i,
                        "date": frame["Date"].iloc[i].strftime("%Y-%m-%d"),
                        "triggered": False,
                        "direction": "neutral",
                        "score": 0,
                    }
                )
    return series, errors


def _forward_observations(
    frame: pd.DataFrame,
    series: list[dict],
    begin: int,
    end: int,
    horizon: int,
) -> list[dict[str, Any]]:
    """区间 [begin, end) 内触发信号的前瞻观测（含区间下标）。

    WHY 保留毛收益：这里衡量的是**信号本身的预测力**；交易成本由净值
    模拟（``simulate_trades``）单独刻画，两者职责分开。

    WHY 带下标：重叠观测不能直接进 t 检验，需要按下标做区间调度挑出
    非重叠子样本（见 ``backtest_engine.non_overlapping_points``）。
    """
    n = len(frame)
    observations: list[dict[str, Any]] = []
    for point in series:
        if not point["triggered"]:
            continue
        index = point["index"]
        if index < begin or index >= end:
            continue
        entry_idx = index + 1
        exit_idx = index + horizon
        # 进出场都必须落在同一区间内，否则样本内外的边界会互相污染
        if entry_idx >= end or exit_idx >= end or exit_idx >= n:
            continue
        entry = float(frame["Open"].iloc[entry_idx])
        exit_price = float(frame["Close"].iloc[exit_idx])
        if entry <= 0 or exit_price <= 0:
            continue
        direction = str(point.get("direction") or "bullish")
        raw_ret = exit_price / entry - 1
        # 看空信号方向反转计分：下跌为正收益（避险/看空正确），上涨为负收益
        signed_ret = -raw_ret if direction == "bearish" else raw_ret
        observations.append(
            {
                "index": index,
                "entry_index": entry_idx,
                "exit_index": exit_idx,
                "direction": direction,
                "raw_return": raw_ret,
                "return": signed_ret,
            }
        )
    return observations


def _forward_returns(
    frame: pd.DataFrame,
    series: list[dict],
    begin: int,
    end: int,
    horizon: int,
) -> list[float]:
    """区间 [begin, end) 内触发信号的前瞻收益（毛收益，未扣交易成本）。"""
    return [
        float(item["return"])
        for item in _forward_observations(frame, series, begin, end, horizon)
    ]


def _forward_stats(
    frame: pd.DataFrame,
    series: list[dict],
    begin: int,
    end: int,
) -> dict[str, dict[str, Any]]:
    """按周期统计前瞻收益，并给出**非重叠**有效样本量。

    WHY 非重叠：同一只股票上相隔 <h 日的触发样本彼此共享同一段行情，
    原始观测数会严重高估统计强度。这里用区间调度取最大非重叠子集，
    而不是简单的 ``count / h``。
    """
    result: dict[str, dict[str, Any]] = {}
    for horizon in HORIZONS:
        observations = _forward_observations(
            frame, series, begin, end, horizon
        )
        stats = _returns_stats(observations, horizon)
        stats["raw_count"] = stats["count"]
        result[str(horizon)] = stats
    return result


def _max_drawdown(equity: list[float]) -> float:
    """保留旧接口：列表净值的最大回撤。"""
    if not equity:
        return 0.0
    peak = equity[0]
    worst = 0.0
    for value in equity:
        peak = max(peak, value)
        if peak > 0:
            worst = min(worst, value / peak - 1)
    return worst


def _simulate(
    frame: pd.DataFrame,
    series: list[dict],
    start: int,
    mode: str,
    ticker: str = "",
    stock_name: str = "",
    cost_model: CostModel | None = None,
    rules: ExecutionRules | None = None,
    atr_values: list[float] | None = None,
    gap_map: dict[int, dict] | None = None,
) -> dict[str, Any]:
    """用共享引擎模拟策略净值。

    WHY 不再自建撮合：此前这条路径的成本模型、止损口径与单策略回测不同
    （固定 8% 止损、无滑点、无整手），两条路径的结论不可比。
    """
    cost_model = cost_model or COST_MODEL
    rules = rules or EXECUTION_RULES
    n = len(frame)
    signal_map = {point["index"]: point for point in series}

    signals = [0] * n
    for index in range(n):
        point = signal_map.get(index)
        triggered = bool(point and point.get("triggered"))
        direction = point.get("direction", "neutral") if point else "neutral"
        if mode == "avoid":
            # 看空/避险：只有出现看空信号才空仓，否则一直持有
            signals[index] = 0 if (triggered and direction == "bearish") else 1
        else:
            # 多头事件信号：1=触发买入，-1=明确看空离场，0=无信号继续持有至止损/止盈/最长持有期
            if triggered and direction == "bullish":
                signals[index] = 1
            elif triggered and direction == "bearish":
                signals[index] = -1
            else:
                signals[index] = 0

    result = simulate_trades(
        frame,
        signals,
        cost_model=cost_model,
        rules=rules,
        initial_cash=100000.0,
        ticker=ticker,
        stock_name=stock_name,
        start_index=min(start, max(0, n - 1)),
        atr_values=atr_values,
        gap_map=gap_map,
        hold_until_exit=(mode != "avoid"),
    )
    summary = result.summary(100000.0)
    summary["type"] = mode
    return summary


def run_strategy_backtest(
    ticker: str,
    end_date: str | None = None,
    strategy_keys: list[str] | None = None,
    days: int | None = None,
    stock_name: str | None = None,
) -> dict[str, Any]:
    """对选中的策略做信号有效性回测（含样本内/样本外切分与统计检验）。

    参数
    ----
    days:
        评估窗口长度（**bar** 数）。``None`` 表示使用与实时扫描一致的
        完整窗口（500 自然日 ≈ 340 根 bar）。显式传入的数值是对完整窗口
        的**收窄**，会同时压缩样本内外的样本量。
    stock_name:
        股票名称（用于识别 ST 的 5% 涨跌停限制）。为空时只读取本地已有
        的名称缓存，不触发网络请求。
    """
    frame = _load_frame(ticker, end_date)
    n = len(frame)
    resolved_name = (
        str(stock_name).strip() if stock_name else _resolve_stock_name(ticker)
    )
    data_warnings = _data_warnings(frame, 0, n)
    pit = _pit_context(ticker, frame, end_date, resolved_name)
    data_warnings = list(data_warnings) + list(pit.get("warnings") or [])
    # ATR 与缺口只依赖行情：多策略回测只算一次，供所有模拟共享。
    atr_cache = atr_series(frame, EXECUTION_RULES.atr_window).tolist()
    gap_cache = {item["index"]: item for item in detect_gaps(frame)}
    # 指标面板：所有策略、所有参数共享同一份滚动指标。
    panel = IndicatorPanel(frame)

    if days is None:
        start = 0
    else:
        days = max(60, min(int(days), 400))
        start = max(0, n - days)
    if start >= n:
        start = max(0, n // 2)
    warmup_note, warmup_bars = _warmup_note(n, start)

    if strategy_keys:
        selected = [key for key in strategy_keys if key in STRATEGY_MAP]
    else:
        selected = [key for key in DEFAULT_STRATEGY_KEYS if key in STRATEGY_MAP]
    if not selected:
        selected = list(STRATEGY_MAP.keys())

    # 样本内 / 样本外切分（前 60% / 后 40%）
    evaluation_bars = n - start
    in_sample_end = start + max(1, int(evaluation_bars * IN_SAMPLE_RATIO))

    benchmark = (
        float(frame["Close"].iloc[-1]) / float(frame["Open"].iloc[start]) - 1
        if start < n
        else 0.0
    )
    # 买入持有基准：用同一套成本模型跑一遍，便于判断策略是否真的跑赢指数。
    benchmark_result = buy_and_hold(
        frame,
        cost_model=COST_MODEL,
        rules=EXECUTION_RULES,
        initial_cash=100000.0,
        ticker=ticker,
        stock_name=resolved_name,
        start_index=min(start, max(0, n - 1)),
        atr_values=atr_cache,
        gap_map=gap_cache,
    )

    results: list[dict[str, Any]] = []
    for key in selected:
        meta = META_MAP.get(key, {"key": key, "name": key, "category": "", "description": ""})
        series, signal_errors = _build_signal_series(
            frame, key, start, panel=panel
        )
        forward = _forward_stats(frame, series, start, n)
        forward_in_sample = _forward_stats(frame, series, start, in_sample_end)
        forward_out_of_sample = _forward_stats(frame, series, in_sample_end, n)
        direction = series[-1]["direction"] if series else "neutral"
        triggered_points = [point for point in series if point["triggered"]]
        triggered_count = len(triggered_points)
        triggered_directions = {point["direction"] for point in triggered_points}
        recent_direction = (
            triggered_points[-1]["direction"] if triggered_points else "neutral"
        )

        mode = None
        if "bullish" in triggered_directions:
            # 多头信号：触发买入，止损/最长持有/看空信号退出
            mode = "long"
        elif "bearish" in triggered_directions:
            mode = "avoid"
        equity = (
            _simulate(
                frame,
                series,
                start,
                mode,
                ticker=ticker,
                stock_name=resolved_name,
                atr_values=atr_cache,
                gap_map=gap_cache,
            )
            if mode
            else None
        )
        # 单策略条目与 ``run_backtest`` 的顶层保持同一套 key，
        # 便于前端用同一段代码渲染两种回测结果。
        item_metrics = {
            "total_return": equity["total_return"] if equity else 0.0,
            "max_drawdown": equity["max_drawdown"] if equity else 0.0,
            "sharpe": equity["sharpe"] if equity else 0.0,
            "win_rate": equity["win_rate"] if equity else 0.0,
            "trade_count": equity["trade_count"] if equity else 0,
            "equity_curve": equity["equity_curve"] if equity else [],
        }

        # —— 统计显著性：排名周期上的单样本 t 检验 ——
        # 注意：只在**非重叠**子样本上做检验。重叠的前瞻收益彼此高度相关，
        # 直接当独立样本会把 t 值放大数倍、p 值压得过小。
        oos_observations = _forward_observations(
            frame, series, in_sample_end, n, RANK_HORIZON
        )
        is_observations = _forward_observations(
            frame, series, start, in_sample_end, RANK_HORIZON
        )
        oos_effective = len(non_overlapping_points(oos_observations, RANK_HORIZON))
        is_effective = len(non_overlapping_points(is_observations, RANK_HORIZON))
        oos_qualified = oos_effective >= MIN_SIGNAL_EFFECTIVE_SAMPLE
        if oos_qualified:
            basis_observations = oos_observations
            basis = "out_of_sample"
        else:
            basis_observations = is_observations
            basis = "in_sample_only"
        basis_returns = non_overlapping_returns(
            basis_observations, RANK_HORIZON
        )
        t_stat, p_value = one_sample_t_test(basis_returns)

        results.append(
            {
                "key": key,
                "name": meta["name"],
                "category": meta.get("category", ""),
                "description": meta.get("description", ""),
                "direction": direction,
                "recent_direction": recent_direction,
                "signal_count": triggered_count,
                # —— 保留旧 key ——
                "forward": forward,
                "equity": equity,
                **item_metrics,
                # —— 新增：样本内/样本外、统计量与排名依据 ——
                "forward_in_sample": forward_in_sample,
                "forward_out_of_sample": forward_out_of_sample,
                "ranking_basis": (
                    f"out_of_sample_forward_{RANK_HORIZON}d"
                    if oos_qualified
                    else "in_sample_only"
                ),
                "effective_sample_size": len(basis_returns),
                "raw_sample_size": len(basis_observations),
                "test_sample_size": len(basis_returns),
                "sample_insufficient": not oos_qualified,
                "p_value": round(p_value, 6),
                "p_value_adjusted": 1.0,
                "t_stat": round(t_stat, 4),
                "in_sample_effective_sample_size": is_effective,
                "out_of_sample_effective_sample_size": oos_effective,
                "signal_error_count": len(signal_errors),
                "signal_errors": signal_errors,
                "note": (
                    ""
                    if oos_qualified and not signal_errors
                    else (
                        (
                            f"样本外有效样本量（非重叠）{oos_effective} 低于门槛 "
                            f"{MIN_SIGNAL_EFFECTIVE_SAMPLE}，仅有样本内统计，"
                            "不可作为性能结论；"
                        )
                        if not oos_qualified
                        else ""
                    )
                    + (
                        f"有 {len(signal_errors)} 类策略计算异常被记为未触发，"
                        "触发率可能被低估"
                        if signal_errors
                        else ""
                    )
                ).rstrip("；"),
                "_basis_key": basis,
            }
        )

    # —— 多重检验校正 ——
    # 分组做 BH：样本外合格组与样本内-only 组各自成族，避免把不同来源的
    # p 值混在一起校正（统计上不严谨）。
    for basis_key in ("out_of_sample", "in_sample_only"):
        group = [item for item in results if item["_basis_key"] == basis_key]
        if not group:
            continue
        adjusted = benjamini_hochberg([item["p_value"] for item in group])
        for item, value in zip(group, adjusted, strict=False):
            item["p_value_adjusted"] = round(value, 6)

    # —— 排名 ——
    # 样本外合格条目在前（按样本外前瞻 "均值 - 0.5×标准差" 排），样本外样本
    # 不足的条目降级，只能按样本内保守下界排，并显式标注 ranking_basis。
    # WHY 不用裸均值：从多个策略/参数里取最大均值，天然偏向高方差噪声。
    def _rank_key(item: dict[str, Any]) -> tuple[int, float]:
        horizon = str(RANK_HORIZON)
        if item["ranking_basis"].startswith("out_of_sample"):
            value = item["forward_out_of_sample"].get(horizon, {}).get("lcb", 0.0)
            return (1, value)
        value = item["forward_in_sample"].get(horizon, {}).get("lcb", 0.0)
        return (0, value)

    results.sort(key=_rank_key, reverse=True)
    for position, item in enumerate(results, start=1):
        item["rank"] = position
        item.pop("_basis_key", None)
        item.pop("_basis_returns", None)

    qualified = [item for item in results if not item["sample_insufficient"]]
    return {
        "success": True,
        "ticker": ticker,
        "start_date": frame["Date"].iloc[start].strftime("%Y-%m-%d"),
        "end_date": frame["Date"].iloc[-1].strftime("%Y-%m-%d"),
        "bars": n - start,
        "benchmark_return": round(benchmark, 4),
        # —— 新增 ——
        "benchmark": {
            "total_return": round(benchmark_result.total_return, 4),
            "max_drawdown": round(benchmark_result.max_drawdown, 4),
            "sharpe": round(benchmark_result.sharpe, 4),
            "final_equity": round(benchmark_result.final_equity, 2),
            "trade_count": benchmark_result.trade_count,
        },
        "ranking_basis": (
            f"out_of_sample_forward_{RANK_HORIZON}d"
            if qualified
            else "in_sample_only"
        ),
        "sample_insufficient": len(qualified) < len(results),
        "qualified_count": len(qualified),
        "min_effective_sample_size": MIN_SIGNAL_EFFECTIVE_SAMPLE,
        "data_warnings": data_warnings,
        "pit": pit,
        "warmup_note": warmup_note,
        "warmup_affected_bars": warmup_bars,
        "fill_model": _fill_model(),
        "in_sample_end": frame["Date"].iloc[in_sample_end - 1].strftime("%Y-%m-%d"),
        "strategies": results,
    }


# ---------------------------------------------------------------------------
# 参数寻优与 Walk-forward
# ---------------------------------------------------------------------------

#: 单次寻优允许的最大参数组合数。组合越多，样本内"挑到噪声"的概率越高，
#: 计算量也会随组合数线性增长。
MAX_GRID_COMBOS = 200

#: 默认参数寻优候选返回数（完整候选集仍可通过 candidate_count 得知）。
DEFAULT_MAX_CANDIDATES = 50


def _returns_stats(
    observations: list[dict[str, Any]],
    horizon: int,
) -> dict[str, Any]:
    """与 ``_forward_stats`` 同口径的单周期统计。

    ``count`` / ``avg`` 用全部触发观测（重叠只降低精度、不改变均值），
    但有效样本量与显著性检验使用**非重叠**子集。
    """
    returns = [
        float(item["return"])
        for item in observations
        if item.get("return") is not None
    ]
    count = len(returns)
    effective = len(non_overlapping_points(observations, horizon))
    if count:
        avg = sum(returns) / count
        win_rate = sum(1 for value in returns if value > 0) / count
        best = max(returns)
        worst = min(returns)
        variance = (
            sum((value - avg) ** 2 for value in returns) / (count - 1)
            if count > 1
            else 0.0
        )
        std = math.sqrt(variance)
    else:
        avg = win_rate = best = worst = std = 0.0
    return {
        "count": count,
        "avg": round(avg, 4),
        "win_rate": round(win_rate, 4),
        "best": round(best, 4),
        "worst": round(worst, 4),
        "std": round(std, 4),
        # 保守下界：用于参数寻优排序，避免挑到高方差噪声
        "lcb": round(lower_confidence_mean(returns), 4),
        "effective_count": effective,
        "test_sample_size": effective,
        "sample_insufficient": effective < MIN_SIGNAL_TEST_SAMPLE,
    }


def _expand_param_grid(
    strategy_key: str,
    param_grid: dict[str, list[Any]] | None,
) -> tuple[list[dict[str, Any]], int]:
    """把参数网格展开成合法组合。

    返回 ``(combos, rejected_count)``；非法组合（例如 fast >= slow）会被
    剔除并计数，而不是静默跑出一个无意义的策略。
    """
    if strategy_key not in TUNABLE_STRATEGY_KEYS:
        raise ValueError(
            f"策略 {strategy_key} 不支持参数寻优；可选：{', '.join(TUNABLE_STRATEGY_KEYS)}"
        )
    defaults = dict(TUNABLE_DEFAULT_PARAMS[strategy_key])
    if param_grid is None:
        grid = {
            name: list(values)
            for name, values in TUNABLE_PARAM_GRIDS[strategy_key].items()
        }
    else:
        if not isinstance(param_grid, dict):
            raise ValueError("param_grid 必须是 {参数名: [候选值]} 结构")
        unknown = sorted(set(param_grid) - set(defaults))
        if unknown:
            raise ValueError(
                f"未知参数: {', '.join(unknown)}；"
                f"可选：{', '.join(sorted(defaults))}"
            )
        grid = {}
        for name, values in param_grid.items():
            if values is None:
                values = [defaults[name]]
            elif not isinstance(values, (list, tuple, set)):
                values = [values]
            candidates = list(values)
            if not candidates:
                raise ValueError(f"参数 {name} 的候选值为空")
            grid[name] = candidates

    names = list(grid)
    size = 1
    for values in grid.values():
        size *= len(values)
    if size > MAX_GRID_COMBOS:
        raise ValueError(
            f"参数组合数 {size} 超过上限 {MAX_GRID_COMBOS}，请缩小子网格"
        )

    combos: list[dict[str, Any]] = []
    rejected = 0
    for values in product(*(grid[name] for name in names)):
        candidate = dict(defaults)
        candidate.update(dict(zip(names, values, strict=False)))
        if validate_strategy_params(strategy_key, candidate):
            combos.append(candidate)
        else:
            rejected += 1
    if not combos:
        raise ValueError("参数网格没有合法组合（请检查 fast/slow/long 等约束）")
    return combos, rejected


def _params_equal(left: dict[str, Any], right: dict[str, Any]) -> bool:
    """参数相等比较（网格值可能来自 JSON，统一按字符串/数值比较）。"""
    if set(left) != set(right):
        return False
    for key, value in left.items():
        other = right[key]
        if isinstance(value, (int, float)) and isinstance(other, (int, float)):
            if float(value) != float(other):
                return False
        elif value != other:
            return False
    return True


def _params_signature(params: dict[str, Any]) -> str:
    """稳定、可读的参数指纹，用于统计 Walk-forward 的参数选择频率。"""
    return ", ".join(
        f"{name}={params[name]}" for name in sorted(params)
    )


def _equity_for(
    frame: pd.DataFrame,
    series: list[dict],
    start: int,
    ticker: str,
    stock_name: str = "",
) -> dict[str, Any] | None:
    """用共享撮合引擎跑一遍净值；没有方向性信号时返回 ``None``。"""
    triggered = [point for point in series if point.get("triggered")]
    directions = {point.get("direction") for point in triggered}
    if "bullish" in directions:
        mode = "long"
    elif "bearish" in directions:
        mode = "avoid"
    else:
        return None
    return _simulate(
        frame, series, start, mode, ticker=ticker, stock_name=stock_name
    )


def optimize_strategy(
    ticker: str,
    strategy_key: str,
    end_date: str | None = None,
    param_grid: dict[str, list[Any]] | None = None,
    days: int | None = None,
    horizon: int = RANK_HORIZON,
    max_candidates: int = DEFAULT_MAX_CANDIDATES,
    stock_name: str | None = None,
) -> dict[str, Any]:
    """在**样本内**做参数网格寻优，用**样本外**做一次留出确认。

    WHY 不能用样本外挑参数：那等于把留出集也拿来调参，样本外就失去了
    "确认"的意义。这里的排序依据固定为样本内前瞻均值，样本外仅用于报告
    最优参数是否延续，以及和各候选一起做 BH 校正。

    返回结构刻意保留"默认参数"基线（``baseline``），否则用户无法判断
    寻优结果是真的更好，还是只是把噪声拟合进去了。
    """
    ticker = str(ticker)
    horizon = int(horizon)
    if horizon <= 0:
        raise ValueError("horizon 必须为正整数")
    combos, rejected = _expand_param_grid(strategy_key, param_grid)

    frame = _load_frame(ticker, end_date)
    n = len(frame)
    resolved_name = (
        str(stock_name).strip() if stock_name else _resolve_stock_name(ticker)
    )
    data_warnings = _data_warnings(frame, 0, n)
    pit = _pit_context(ticker, frame, end_date, resolved_name)
    data_warnings = list(data_warnings) + list(pit.get("warnings") or [])
    if days is None:
        start = 0
    else:
        days = max(60, min(int(days), 400))
        start = max(0, n - days)
    evaluation_bars = n - start
    if evaluation_bars < 80:
        raise ValueError(f"行情数据不足，无法寻优：{ticker}")
    in_sample_end = start + max(1, int(evaluation_bars * IN_SAMPLE_RATIO))
    warmup_note, warmup_bars = _warmup_note(n, start)

    meta = META_MAP.get(
        strategy_key,
        {"key": strategy_key, "name": strategy_key, "category": "", "description": ""},
    )
    defaults = dict(TUNABLE_DEFAULT_PARAMS[strategy_key])

    candidates: list[dict[str, Any]] = []
    all_signal_errors: list[str] = []
    panel = IndicatorPanel(frame)
    for params in combos:
        series, signal_errors = _build_signal_series(
            frame, strategy_key, start, params=params, panel=panel
        )
        for message in signal_errors:
            if message not in all_signal_errors and len(all_signal_errors) < 5:
                all_signal_errors.append(message)
        is_observations = _forward_observations(
            frame, series, start, in_sample_end, horizon
        )
        oos_observations = _forward_observations(
            frame, series, in_sample_end, n, horizon
        )
        is_stats = _returns_stats(is_observations, horizon)
        oos_stats = _returns_stats(oos_observations, horizon)
        t_stat, p_value = one_sample_t_test(
            non_overlapping_returns(is_observations, horizon)
        )
        candidates.append(
            {
                "params": params,
                "is_default": _params_equal(params, defaults),
                "in_sample": is_stats,
                "out_of_sample": oos_stats,
                "p_value": round(p_value, 6),
                "p_value_adjusted": 1.0,
                "t_stat": round(t_stat, 4),
                "qualified": not is_stats["sample_insufficient"],
                "_series": series,
                "_signal_errors": signal_errors,
            }
        )

    adjusted = benjamini_hochberg([item["p_value"] for item in candidates])
    for item, value in zip(candidates, adjusted, strict=False):
        item["p_value_adjusted"] = round(value, 6)

    # 排序：先看样本内样本量是否达标，再看样本内**保守下界**
    # （mean - 0.5*std），最后用样本外下界和校正后 p 值打破平局。
    # 不用裸均值：在 10~20 个组合里取最大均值，天然偏向高方差噪声。
    candidates.sort(
        key=lambda item: (
            1 if item["qualified"] else 0,
            item["in_sample"]["lcb"],
            item["out_of_sample"]["lcb"],
            -item["p_value_adjusted"],
        ),
        reverse=True,
    )
    for position, item in enumerate(candidates, start=1):
        item["rank"] = position

    best = candidates[0]
    qualified_count = sum(1 for item in candidates if item["qualified"])
    baseline = next(
        (item for item in candidates if item["is_default"]),
        None,
    )
    if baseline is None:
        # 用户自定义网格未包含默认值时，单独补一条基线，便于对比。
        series, baseline_errors = _build_signal_series(
            frame, strategy_key, start, params=defaults, panel=panel
        )
        baseline_is_obs = _forward_observations(
            frame, series, start, in_sample_end, horizon
        )
        baseline_oos_obs = _forward_observations(
            frame, series, in_sample_end, n, horizon
        )
        base_t, base_p = one_sample_t_test(
            non_overlapping_returns(baseline_is_obs, horizon)
        )
        baseline_stats = _returns_stats(baseline_is_obs, horizon)
        baseline = {
            "params": defaults,
            "is_default": True,
            "in_sample": baseline_stats,
            "out_of_sample": _returns_stats(baseline_oos_obs, horizon),
            "p_value": round(base_p, 6),
            "p_value_adjusted": round(base_p, 6),
            "t_stat": round(base_t, 4),
            "qualified": not baseline_stats["sample_insufficient"],
            "_series": series,
            "_signal_errors": baseline_errors,
        }

    best_equity = _equity_for(
        frame, best["_series"], start, ticker, stock_name=resolved_name
    )
    baseline_equity = _equity_for(
        frame, baseline["_series"], start, ticker, stock_name=resolved_name
    )

    def _clean(item: dict[str, Any]) -> dict[str, Any]:
        return {
            key: value
            for key, value in item.items()
            if not key.startswith("_") and key != "qualified"
        }

    warnings: list[str] = []
    if qualified_count == 0:
        warnings.append(
            "所有参数组合的样本内非重叠样本量都低于门槛，排名不可作为性能结论"
        )
    if not best["qualified"]:
        warnings.append("最优组合样本内样本量不足，建议扩大评估窗口或降低参数维度")
    if baseline and best["is_default"]:
        warnings.append("默认参数已是样本内最优；网格搜索没有带来改进")
    if best["out_of_sample"]["sample_insufficient"]:
        warnings.append(
            "最优参数的样本外非重叠样本量不足，留出确认不成立"
        )
    if data_warnings:
        warnings.append("行情数据存在质量问题，见 data_warnings")
    if warmup_note:
        warnings.append(warmup_note)
    if all_signal_errors:
        warnings.append("部分参数组合出现策略计算异常，触发率可能被低估")
    warnings.append(
        "参数寻优在样本内选择、样本外仅做一次留出确认；"
        "跨股票/跨区间重复使用同一组最优参数仍需谨慎"
    )

    top = candidates[: max(1, int(max_candidates))]
    return {
        "success": True,
        "ticker": ticker,
        "strategy": {
            "key": strategy_key,
            "name": meta.get("name", strategy_key),
            "category": meta.get("category", ""),
        },
        "window": {
            "start_date": frame["Date"].iloc[start].strftime("%Y-%m-%d"),
            "in_sample_end": frame["Date"].iloc[in_sample_end - 1].strftime("%Y-%m-%d"),
            "end_date": frame["Date"].iloc[-1].strftime("%Y-%m-%d"),
            "bars": evaluation_bars,
        },
        "horizon": horizon,
        "selection_basis": f"in_sample_forward_{horizon}d",
        "confirmation_basis": f"out_of_sample_forward_{horizon}d",
        "min_effective_sample_size": MIN_SIGNAL_EFFECTIVE_SAMPLE,
        "data_warnings": data_warnings,
        "pit": pit,
        "warmup_note": warmup_note,
        "warmup_affected_bars": warmup_bars,
        "signal_error_count": len(all_signal_errors),
        "signal_errors": all_signal_errors,
        "fill_model": _fill_model(),
        "candidate_count": len(candidates),
        "qualified_count": qualified_count,
        "rejected_count": rejected,
        "best": {**_clean(best), "equity": best_equity},
        "baseline": {**_clean(baseline), "equity": baseline_equity},
        "candidates": [_clean(item) for item in top],
        "warnings": warnings,
    }


def walk_forward_strategy(
    ticker: str,
    strategy_key: str,
    end_date: str | None = None,
    param_grid: dict[str, list[Any]] | None = None,
    days: int | None = None,
    train_bars: int = 120,
    test_bars: int = 40,
    step_bars: int | None = None,
    horizon: int = RANK_HORIZON,
    stock_name: str | None = None,
) -> dict[str, Any]:
    """滚动 Walk-forward：每个窗口在训练段选参，在紧随其后的测试段验证。

    WHY 需要滚动而不是一次切分：单次 60/40 切分只有一个样本外区间，
    结论对该区间的行情风格高度敏感。滚动窗口至少能回答"参数选择是否稳定"，
    以及把各测试段拼接成一条更接近真实使用的净值曲线。

    WHY 每个参数组合只算一次信号：第 i 根 bar 的信号只取决于截至 i 的
    历史，与窗口无关。旧实现让每个窗口都从 train_start 重算一遍，5 个窗口
    × 12 个组合实际只需 12 次全量计算，耗时从 10s+ 降到 ~2s。
    """
    ticker = str(ticker)
    horizon = int(horizon)
    if horizon <= 0:
        raise ValueError("horizon 必须为正整数")
    combos, rejected = _expand_param_grid(strategy_key, param_grid)

    frame = _load_frame(ticker, end_date)
    n = len(frame)
    resolved_name = (
        str(stock_name).strip() if stock_name else _resolve_stock_name(ticker)
    )
    data_warnings = _data_warnings(frame, 0, n)
    pit = _pit_context(ticker, frame, end_date, resolved_name)
    data_warnings = list(data_warnings) + list(pit.get("warnings") or [])
    if days is None:
        start = 0
    else:
        days = max(60, min(int(days), 400))
        start = max(0, n - days)

    train_bars = max(60, int(train_bars))
    test_bars = max(10, int(test_bars))
    step_bars = max(1, int(step_bars or test_bars))
    warmup_note, warmup_bars = _warmup_note(n, start)
    if start + train_bars + test_bars > n:
        raise ValueError(
            f"行情不足以做 Walk-forward：需要至少 {train_bars + test_bars} 根 bar，"
            f"当前只有 {n - start} 根"
        )

    meta = META_MAP.get(
        strategy_key,
        {"key": strategy_key, "name": strategy_key, "category": "", "description": ""},
    )

    # —— 每个参数组合只构建一次完整信号序列（窗口无关） ——
    all_signal_errors: list[str] = []
    series_cache: list[list[dict]] = []
    panel = IndicatorPanel(frame)
    for params in combos:
        series, errors = _build_signal_series(
            frame, strategy_key, start, params=params, panel=panel
        )
        series_cache.append(series)
        for message in errors:
            if message not in all_signal_errors and len(all_signal_errors) < 5:
                all_signal_errors.append(message)

    windows: list[dict[str, Any]] = []
    oos_observations_all: list[dict[str, Any]] = []
    selected_signatures: list[str] = []
    chosen_params_list: list[dict[str, Any]] = []
    param_counts: dict[str, dict[Any, int]] = {
        name: {} for name in TUNABLE_DEFAULT_PARAMS[strategy_key]
    }
    window_index = 0
    cursor = start
    while cursor + train_bars + test_bars <= n:
        window_index += 1
        train_start = cursor
        train_end = cursor + train_bars
        test_start = train_end
        test_end = min(test_start + test_bars, n)
        cursor += step_bars

        evaluated: list[dict[str, Any]] = []
        for combo_index, params in enumerate(combos):
            observations = _forward_observations(
                frame,
                series_cache[combo_index],
                train_start,
                train_end,
                horizon,
            )
            stats = _returns_stats(observations, horizon)
            t_stat, p_value = one_sample_t_test(
                non_overlapping_returns(observations, horizon)
            )
            evaluated.append(
                {
                    "params": params,
                    "in_sample": stats,
                    "p_value": round(p_value, 6),
                    "t_stat": round(t_stat, 4),
                    "qualified": not stats["sample_insufficient"],
                    "_combo_index": combo_index,
                }
            )
        evaluated.sort(
            key=lambda item: (
                1 if item["qualified"] else 0,
                item["in_sample"]["lcb"],
                -item["p_value"],
            ),
            reverse=True,
        )
        chosen = evaluated[0]
        chosen_params = dict(chosen["params"])
        chosen_series = series_cache[int(chosen["_combo_index"])]
        chosen_params_list.append(chosen_params)

        test_observations = _forward_observations(
            frame, chosen_series, test_start, test_end, horizon
        )
        oos_observations_all.extend(test_observations)
        signature = _params_signature(chosen_params)
        selected_signatures.append(signature)
        for name, value in chosen_params.items():
            bucket = param_counts.setdefault(name, {})
            bucket[value] = bucket.get(value, 0) + 1

        test_series = [
            point
            for point in chosen_series
            if test_start <= point["index"] < test_end
        ]
        windows.append(
            {
                "index": window_index,
                "train": {
                    "start_date": frame["Date"].iloc[train_start].strftime("%Y-%m-%d"),
                    "end_date": frame["Date"].iloc[train_end - 1].strftime("%Y-%m-%d"),
                    "bars": train_end - train_start,
                },
                "test": {
                    "start_date": frame["Date"].iloc[test_start].strftime("%Y-%m-%d"),
                    "end_date": frame["Date"].iloc[test_end - 1].strftime("%Y-%m-%d"),
                    "bars": test_end - test_start,
                },
                "selected_params": chosen_params,
                "in_sample": chosen["in_sample"],
                "out_of_sample": _returns_stats(test_observations, horizon),
                "sample_insufficient": not chosen["qualified"],
                "_test_series": test_series,
            }
        )

    if not windows:
        raise ValueError("无法生成 Walk-forward 窗口")

    # —— 把各测试段的信号拼接起来，跑一条带交易成本的连续净值 ——
    first_test_start = start + train_bars
    last_test_end = min(
        start + train_bars + (len(windows) - 1) * step_bars + test_bars,
        n,
    )
    combined: dict[int, dict] = {}
    for window in windows:
        for point in window["_test_series"]:
            if first_test_start <= point["index"] < last_test_end:
                combined[point["index"]] = point
    combined_series = []
    for index in range(first_test_start, last_test_end):
        point = combined.get(index)
        combined_series.append(
            {
                "index": index,
                "date": frame["Date"].iloc[index].strftime("%Y-%m-%d"),
                "triggered": bool(point and point.get("triggered")),
                "direction": point.get("direction", "neutral") if point else "neutral",
                "score": point.get("score", 0) if point else 0,
            }
        )
    walk_forward_equity = _equity_for(
        frame,
        combined_series,
        first_test_start,
        ticker,
        stock_name=resolved_name,
    )
    benchmark_result = buy_and_hold(
        frame,
        cost_model=COST_MODEL,
        rules=EXECUTION_RULES,
        initial_cash=100000.0,
        ticker=ticker,
        stock_name=resolved_name,
        start_index=min(first_test_start, max(0, n - 1)),
    )

    aggregate = _returns_stats(oos_observations_all, horizon)
    t_stat, p_value = one_sample_t_test(
        non_overlapping_returns(oos_observations_all, horizon)
    )

    # 每个参数取出现次数最多的值；平票时保持窗口顺序中先出现的值。
    recommended: dict[str, Any] = {}
    stability: dict[str, dict[str, int]] = {}
    for name, counts in param_counts.items():
        if not counts:
            recommended[name] = TUNABLE_DEFAULT_PARAMS[strategy_key][name]
            stability[name] = {}
            continue
        best_value = max(counts.items(), key=lambda item: item[1])[0]
        recommended[name] = best_value
        stability[name] = {
            str(value): count for value, count in sorted(counts.items(), key=lambda kv: str(kv[0]))
        }

    # 逐参数取众数可能拼出一个从未被联合选中的组合（例如 fast/slow 顺序
    # 冲突）。校验失败时退回"最常被选择的完整组合"。
    if not validate_strategy_params(strategy_key, recommended):
        recommended = dict(
            max(
                chosen_params_list,
                key=lambda params: selected_signatures.count(
                    _params_signature(params)
                ),
            )
        )

    unique_params = len(set(selected_signatures))
    warnings: list[str] = []
    if len(windows) < 3:
        warnings.append(
            f"仅生成 {len(windows)} 个窗口，Walk-forward 结论稳定性有限"
        )
    if unique_params > 1:
        warnings.append(
            f"不同窗口选出了 {unique_params} 组不同参数，说明参数选择对区间敏感"
        )
    if aggregate["sample_insufficient"]:
        warnings.append(
            "拼接后的样本外非重叠样本量不足，不能把净值曲线当作稳健性证据"
        )
    if step_bars != test_bars:
        warnings.append(
            "测试窗口存在重叠（step_bars != test_bars）；聚合统计已按非重叠"
            "子集选取，但同一段行情仍可能被多个窗口使用，解释需谨慎"
        )
    if data_warnings:
        warnings.append("行情数据存在质量问题，见 data_warnings")
    if warmup_note:
        warnings.append(warmup_note)
    if all_signal_errors:
        warnings.append("部分参数组合出现策略计算异常，触发率可能被低估")
    warnings.append(
        "Walk-forward 只覆盖已加载的历史区间；参数稳定性≠未来收益保证"
    )

    return {
        "success": True,
        "ticker": ticker,
        "strategy": {
            "key": strategy_key,
            "name": meta.get("name", strategy_key),
            "category": meta.get("category", ""),
        },
        "config": {
            "train_bars": train_bars,
            "test_bars": test_bars,
            "step_bars": step_bars,
            "horizon": horizon,
            "candidate_count": len(combos),
            "rejected_count": rejected,
        },
        "min_effective_sample_size": MIN_SIGNAL_EFFECTIVE_SAMPLE,
        "data_warnings": data_warnings,
        "pit": pit,
        "warmup_note": warmup_note,
        "warmup_affected_bars": warmup_bars,
        "signal_error_count": len(all_signal_errors),
        "signal_errors": all_signal_errors,
        "fill_model": _fill_model(),
        "window_count": len(windows),
        "windows": [
            {key: value for key, value in window.items() if not key.startswith("_")}
            for window in windows
        ],
        "selected_params_sequence": selected_signatures,
        "recommended_params": recommended,
        "param_stability": stability,
        "aggregate_out_of_sample": {
            **aggregate,
            "p_value": round(p_value, 6),
            "t_stat": round(t_stat, 4),
        },
        "equity": walk_forward_equity,
        "benchmark": {
            "total_return": round(benchmark_result.total_return, 4),
            "max_drawdown": round(benchmark_result.max_drawdown, 4),
            "sharpe": round(benchmark_result.sharpe, 4),
            "final_equity": round(benchmark_result.final_equity, 2),
            "trade_count": benchmark_result.trade_count,
        },
        "warnings": warnings,
    }
