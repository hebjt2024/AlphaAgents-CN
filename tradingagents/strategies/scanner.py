"""策略扫描服务：加载行情、运行全部策略并生成汇总。"""

from __future__ import annotations

import os
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta

from tradingagents.timeutil import now_cn

from .base import (
    CONSENSUS_NET_THRESHOLD,
    LIVE_SCAN_WINDOW_DAYS,
    MIN_SIGNALS_FOR_FULL_STRENGTH,
    StrategySignal,
    atr,
    clamp,
    last,
    ma,
    rsi,
    volume_ratio,
)
from .classic import ALL_STRATEGIES, DEFAULT_STRATEGY_KEYS
from .families import aggregate_by_family, family_label, family_of
from .panel import IndicatorPanel, use_panel


def _select_strategies(strategy_keys: list[str] | None) -> tuple[list, list[str]]:
    func_map = {func.__name__: func for func in ALL_STRATEGIES}
    if strategy_keys:
        selected = [key for key in strategy_keys if key in func_map]
    else:
        # 默认只跑核心组合，避免每次分析执行全部策略
        selected = [key for key in DEFAULT_STRATEGY_KEYS if key in func_map]
    if not selected:
        selected = list(func_map.keys())
    return [func_map[key] for key in selected], selected


def _strength_from_scores(bull_score: float, bear_score: float, triggered: int) -> int:
    """计算共识强度。

    强度 = 方向一致度 × 样本充分度。

    旧实现只用 ``|net| / total``，当只有单边触发时该值恒等于 100%，
    使得"1 条弱规则"与"3 条强规则"得到同样的强度，置信度失去区分度。
    这里额外按触发数量做样本充分度折减。
    """
    net = bull_score - bear_score
    total = max(1, bull_score + bear_score)
    agreement = abs(net) / total
    sample_factor = min(1.0, max(0, triggered) / MIN_SIGNALS_FOR_FULL_STRENGTH)
    return clamp(agreement * sample_factor * 100)


def scan_all_strategies(
    ticker: str,
    end_date: str | None = None,
    strategy_keys: list[str] | None = None,
) -> dict:
    """对单只股票运行选中的策略（默认核心组合），返回结构化结果。"""
    from tradingagents.services.backtest import _load_prices

    end = now_cn()
    if end_date:
        try:
            end = datetime.strptime(str(end_date)[:10], "%Y-%m-%d")
        except ValueError:
            pass
    start = end - timedelta(days=LIVE_SCAN_WINDOW_DAYS)
    frame = _load_prices(
        ticker, start.strftime("%Y-%m-%d"), end.strftime("%Y-%m-%d")
    )
    if frame is None or len(frame) < 30:
        raise ValueError(f"行情数据不足，无法扫描策略：{ticker}")

    # 数据降级（例如只有不复权行情）必须随扫描结果一起交给调用方，
    # 否则 LLM 会把"跨除权日的不连续价格"当成真实走势。
    data_warnings = list(frame.attrs.get("warnings") or [])

    funcs, selected_keys = _select_strategies(strategy_keys)
    signals: list[StrategySignal] = []
    # 指标面板：多个策略共享同一份 MA/EMA/RSI/ATR，避免重复计算。
    panel = IndicatorPanel(frame)
    with use_panel(panel):
        for func in funcs:
            try:
                signals.append(func(frame))
            except Exception as exc:  # 单个策略异常不影响整体扫描
                signals.append(
                    StrategySignal(
                        key=getattr(func, "__name__", "unknown"),
                        name=getattr(func, "__name__", "unknown"),
                        category="unknown",
                        triggered=False,
                        direction="neutral",
                        score=0,
                        summary=f"策略计算失败：{type(exc).__name__}",
                        reasons=[str(exc)],
                        metrics={},
                    )
                )

    signals.sort(key=lambda s: (s.triggered, s.score), reverse=True)
    bullish = [
        s for s in signals if s.triggered and s.direction == "bullish"
    ]
    bearish = [
        s for s in signals if s.triggered and s.direction == "bearish"
    ]
    triggered_count = len(bullish) + len(bearish)

    # 族内去重：15 个策略并非 15 个独立假设，直接求和会把同一个假设
    # 数多遍。这里按策略族聚合（族内取最高分），再在族间求和。
    aggregate = aggregate_by_family(signals)
    bull_score = aggregate["bull_score"]
    bear_score = aggregate["bear_score"]
    net = aggregate["net_score"]
    total = max(1, bull_score + bear_score)
    family_count = aggregate["family_count"]

    strength = _strength_from_scores(bull_score, bear_score, family_count)
    agreement = abs(net) / total
    sample_factor = min(1.0, family_count / MIN_SIGNALS_FOR_FULL_STRENGTH)

    if net >= CONSENSUS_NET_THRESHOLD:
        consensus = "偏多"
    elif net <= -CONSENSUS_NET_THRESHOLD:
        consensus = "偏空"
    else:
        consensus = "中性"

    close = frame["Close"].astype(float)
    price = {
        "close": round(last(close), 2),
        "change_pct": round(
            (last(close) / float(close.iloc[-2]) - 1) * 100
            if len(close) > 1
            else 0.0,
            2,
        ),
        "ma5": round(last(ma(close, 5)), 2),
        "ma10": round(last(ma(close, 10)), 2),
        "ma20": round(last(ma(close, 20)), 2),
        "prev_close": round(float(close.iloc[-2]), 2) if len(close) >= 2 else None,
        "rsi": round(rsi(close), 1),
        "volume_ratio": round(volume_ratio(frame, 20), 2),
        "atr": round(atr(frame), 2),
        "recent_high20": round(float(frame["High"].iloc[-21:].max()), 2),
        "recent_low20": round(float(frame["Low"].iloc[-21:].min()), 2),
    }

    # 行情质量体检：检测 OHLC 不自洽 / 非正价 / 重复日期，供证据门禁拦截脏数据
    quality: dict | None = None
    try:
        from tradingagents.services.data_quality import check_frame

        quality = check_frame(frame)
    except Exception:  # pragma: no cover
        quality = None

    # 数据溯源：记录这次策略扫描用的行情截止日与启用的策略数
    try:
        from tradingagents.services.provenance import record

        record(
            "策略扫描",
            detail=f"{ticker} · {len(selected_keys)} 个策略",
            data_date=frame["Date"].iloc[-1].strftime("%Y-%m-%d"),
            rows=int(len(signals)),
            status="ok",
        )
    except Exception:  # pragma: no cover - 溯源失败不影响扫描
        pass

    return {
        "success": True,
        "ticker": ticker,
        "as_of": frame["Date"].iloc[-1].strftime("%Y-%m-%d"),
        "bars": len(frame),
        "price": price,
        "summary": {
            "consensus": consensus,
            # net_score 已是**族内去重**后的净分（一个族最多算一票）
            "net_score": round(net, 1),
            "strength": strength,
            "agreement": round(agreement, 3),
            "sample_factor": round(sample_factor, 3),
            "bullish": len(bullish),
            "bearish": len(bearish),
            "triggered": triggered_count,
            # 独立信号族数量 —— 这才是真正的"假设数量"
            "family_count": family_count,
            "families": aggregate["families"],
            "raw_net_score": aggregate["raw_net_score"],
            "total": len(signals),
        },
        "selected_strategies": selected_keys,
        "data_warnings": data_warnings,
        "data_quality": quality,
        "signals": [
            {**signal.to_dict(), "family": family_of(signal.key),
             "family_label": family_label(family_of(signal.key))}
            for signal in signals
        ],
    }


def format_strategy_report(result: dict) -> str:
    """把扫描结果格式化为适合 LLM 阅读的 Markdown。"""
    summary = result.get("summary", {})
    price = result.get("price", {})
    selected = result.get("selected_strategies") or []
    lines = [
        f"## 策略扫描 {result.get('ticker', '')} ({result.get('as_of', '')})",
        f"启用策略：{'、'.join(selected) if selected else '全部'}",
        "",
        f"- 共识：**{summary.get('consensus', '中性')}**（强度 {summary.get('strength', 0)}%）",
        f"- 触发信号：{summary.get('triggered', 0)} 个"
        f"（多 {summary.get('bullish', 0)} / 空 {summary.get('bearish', 0)}）",
        f"- 独立信号族：{summary.get('family_count', 0)} 个"
        f"（族内去重后净分 {summary.get('net_score', 0)}，原始求和 {summary.get('raw_net_score', 0)}）",
        f"- 参考价：{price.get('close', '-')}（{price.get('change_pct', 0)}%）"
        f" · MA5 {price.get('ma5', '-')} / MA10 {price.get('ma10', '-')} / MA20 {price.get('ma20', '-')}"
        f" · RSI {price.get('rsi', '-')} · 量比 {price.get('volume_ratio', '-')}",
        "",
    ]
    data_warnings = result.get("data_warnings") or []
    if data_warnings:
        lines.append("### 数据质量提示")
        lines.extend(f"- {item}" for item in data_warnings)
        lines.append("")

    triggered = [s for s in result.get("signals", []) if s.get("triggered")]
    watch = [s for s in result.get("signals", []) if not s.get("triggered")][:5]

    if triggered:
        lines.append("### 触发信号")
        for signal in triggered:
            direction = "多" if signal.get("direction") == "bullish" else "空"
            lines.append(
                f"- **{signal.get('name')}**（{direction}，{signal.get('score')} 分）：{signal.get('summary')}"
            )
            for reason in (signal.get("reasons") or [])[:3]:
                lines.append(f"  - {reason}")
        lines.append("")

    if watch:
        lines.append("### 观察信号（未触发但值得关注）")
        for signal in watch:
            lines.append(
                f"- {signal.get('name')}（{signal.get('score')} 分）：{signal.get('summary')}"
            )
        lines.append("")

    lines.append(
        "> 策略信号为规则化近似，缠论/波浪为简化实现，仅供研究参考，不构成投资建议。"
    )
    return "\n".join(lines)


def _scan_one(
    ticker: str,
    end_date: str | None,
    strategy_keys: list[str] | None,
) -> dict:
    """扫描单只股票；异常转成结构化错误，不中断整批。"""
    try:
        result = scan_all_strategies(ticker, end_date, strategy_keys)
        summary = result["summary"]
        triggered_signals = [
            s for s in result["signals"] if s["triggered"]
        ]
        return {
            "ticker": ticker,
            "as_of": result["as_of"],
            "close": result["price"]["close"],
            "change_pct": result["price"]["change_pct"],
            "consensus": summary["consensus"],
            "strength": summary["strength"],
            "triggered": summary["triggered"],
            "family_count": summary.get("family_count", 0),
            "bullish": summary["bullish"],
            "bearish": summary["bearish"],
            "data_warnings": result.get("data_warnings") or [],
            "top": [s["name"] for s in triggered_signals][:3],
            "top_signals": [
                {
                    "key": s.get("key"),
                    "name": s.get("name"),
                    "family": s.get("family"),
                    "family_label": s.get("family_label"),
                    "direction": s.get("direction"),
                    "score": s.get("score"),
                    "summary": s.get("summary"),
                    "reasons": (s.get("reasons") or [])[:2],
                }
                for s in triggered_signals[:3]
            ],
        }
    except Exception as exc:
        return {
            "ticker": ticker,
            "error": f"{type(exc).__name__}: {exc}",
        }


def scan_watchlist(
    tickers: list[str],
    end_date: str | None = None,
    strategy_keys: list[str] | None = None,
) -> list[dict]:
    """批量扫描自选股，返回每只股票的简要结果。

    WHY 并行：单只股票默认策略约 1s，50 只串行要 50s+，而瓶颈是取数
    （本地 SQLite / 网络）与 pandas 计算，适合有界线程池。并发度可用
    ``WATCHLIST_SCAN_WORKERS`` 调整（默认 4），避免打爆数据源。
    """
    symbols = [str(ticker) for ticker in tickers or [] if ticker]
    if not symbols:
        return []
    try:
        workers = max(1, int(os.getenv("WATCHLIST_SCAN_WORKERS", "4")))
    except ValueError:
        workers = 4
    workers = min(workers, len(symbols))
    if workers == 1:
        results = [_scan_one(t, end_date, strategy_keys) for t in symbols]
    else:
        with ThreadPoolExecutor(max_workers=workers) as pool:
            results = list(
                pool.map(
                    lambda ticker: _scan_one(ticker, end_date, strategy_keys),
                    symbols,
                )
            )
    results.sort(
        key=lambda r: (
            r.get("consensus") == "偏多",
            r.get("strength", 0),
        ),
        reverse=True,
    )
    return results
