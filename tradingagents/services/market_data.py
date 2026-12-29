"""本地优先的行情取数。

调用方（回测 / 评估 / K 线 / 模拟盘）只需要给日期区间：

1. 先读 ``storage/market_store.py`` 的本地 SQLite；
2. 只对缺失的首尾区间调用一次在线数据源；
3. 在线数据标准化后写回本地，再返回合并结果；
4. 在线失败但本地有历史数据时，**降级返回本地数据**并附带 warning，
   而不是让整个回测/评估失败。

这样同一份历史行情只会下载一次，回测可复现，离线也能工作。
"""

from __future__ import annotations

import logging
import os
from collections.abc import Callable
from datetime import date, timedelta
from typing import Any

import pandas as pd

from tradingagents.services.price_loader import normalize_price_frame
from tradingagents.storage.market_store import (
    covered_range,
    delete_market_data,
    get_sync_state,
    load_daily_bars,
    market_cache_enabled,
    market_stats,
    missing_ranges,
    save_daily_bars,
)

logger = logging.getLogger(__name__)

FetchText = Callable[[str, str, str], str]


def _has_weekday(start: str, end: str) -> bool:
    """区间内是否至少有一个工作日（周末不必打数据源）。"""
    try:
        current = date.fromisoformat(str(start)[:10])
        last = date.fromisoformat(str(end)[:10])
    except ValueError:
        return True
    while current <= last:
        if current.weekday() < 5:
            return True
        current += timedelta(days=1)
    return False


def _trim_to_trading_days(start: str, end: str) -> tuple[str, str] | None:
    """把请求区间收窄到真实交易日，避免为周末/节假日发请求。

    ``missing_ranges`` 只做日期比较，不知道 2026-01-01 是元旦、周六不是
    交易日；如果直接拿它去补洞，每次同步都会对假期发一次必然为空的请求。
    交易日历不可用时退化为工作日判断，仍比原始区间好。
    """
    try:
        from tradingagents.dataflows.trade_calendar import (
            is_cn_trading_day,
            next_cn_trading_day,
            previous_cn_trading_day,
        )

        if not is_cn_trading_day(start):
            start = next_cn_trading_day(start)
        if not is_cn_trading_day(end):
            end = previous_cn_trading_day(end)
    except Exception:
        # 日历加载失败：至少跳过纯周末区间
        if not _has_weekday(start, end):
            return None
    if start > end:
        return None
    return start, end


def _is_unadjusted(text: str) -> bool:
    """数据源是否明确声明“不复权”。

    东财限流时路由层会降级到腾讯（不复权）。不复权数据不能冒充 qfq 缓存，
    否则跨除权日会出现数倍甚至数十倍的虚假涨跌；但直接丢弃会让整段分析
    完全失去价格数据。因此改为按“不复权(none)”独立缓存，并显式标注警告。
    """
    return "不复权" in text or "未复权" in text


# 不复权行情的独立缓存口径，与 qfq 严格隔离，避免两种基准混用。
UNADJUSTED_ADJUST = "none"

#: 前复权漂移校验的重叠自然日数。qfq 是"按最新价回溯重算"的，发生分红/送转后
#: 整段历史都会平移；增量补洞若不校验，拼接处会出现人为跳空。
QFQ_OVERLAP_DAYS = int(os.getenv("TA_QFQ_OVERLAP_DAYS", "10") or 10)

#: 重叠区间收盘价的最大相对偏差；超过即判定基准漂移并整段重拉。
QFQ_DRIFT_TOLERANCE = float(os.getenv("TA_QFQ_DRIFT_TOLERANCE", "0.005") or 0.005)


def _fetch_frame(
    ticker: str,
    start: str,
    end: str,
    fetch: FetchText,
    adjust: str,
) -> tuple[pd.DataFrame, str]:
    """取数并标准化，返回 ``(frame, 实际缓存口径)``，不写库。"""
    text = fetch(ticker, start, end)
    actual_adjust = adjust
    if adjust == "qfq" and _is_unadjusted(text):
        actual_adjust = UNADJUSTED_ADJUST
    return normalize_price_frame(text), actual_adjust


def _store_frame(
    ticker: str,
    frame: pd.DataFrame,
    adjust: str,
    source: str,
) -> None:
    save_daily_bars(ticker, frame, adjust=adjust, source=source)
    if adjust == UNADJUSTED_ADJUST:
        frame.attrs["warnings"] = [
            "该区间仅获取到不复权行情，已按不复权口径单独缓存；"
            "跨除权日的涨跌幅与均线可能与前复权基准存在差异。"
        ]


def _fetch_and_store(
    ticker: str,
    start: str,
    end: str,
    fetch: FetchText,
    adjust: str,
    source: str,
) -> pd.DataFrame:
    frame, actual_adjust = _fetch_frame(ticker, start, end, fetch, adjust)
    _store_frame(ticker, frame, actual_adjust, source)
    return frame


def _qfq_drift_exceeded(old: pd.DataFrame, new: pd.DataFrame) -> bool:
    """比较两次 qfq 下载在重叠日期的收盘价是否发生基准漂移。"""
    if old is None or old.empty or new is None or new.empty:
        return False
    left = old[["Date", "Close"]].copy()
    right = new[["Date", "Close"]].copy()
    left["Date"] = pd.to_datetime(left["Date"], errors="coerce")
    right["Date"] = pd.to_datetime(right["Date"], errors="coerce")
    left = left.dropna(subset=["Date", "Close"])
    right = right.dropna(subset=["Date", "Close"])
    merged = left.merge(right, on="Date", suffixes=("_old", "_new"))
    if merged.empty:
        return False
    ratio = (merged["Close_new"] / merged["Close_old"] - 1).abs()
    return bool((ratio > QFQ_DRIFT_TOLERANCE).any())


def _sync_range_with_drift_guard(
    ticker: str,
    start: str,
    end: str,
    fetch: FetchText,
    adjust: str,
    source: str,
) -> bool:
    """补洞一个区间；若 qfq 与缓存重叠段不一致，返回 True。

    返回 True 表示检测到前复权基准漂移，调用方应删除该标的缓存并整段重拉。

    WHY 头尾都要校验：qfq 是"按最新价回溯重算"的，发生分红/送转后**整段
    历史**都会平移。只校验尾部会漏掉"先发生除权、之后才补更早历史"的场景：
    那时新补的旧数据（新基准）与缓存里的新数据（旧基准）会在拼接处错位。
    """
    if adjust != "qfq":
        _fetch_and_store(ticker, start, end, fetch, adjust, source)
        return False

    covered = covered_range(ticker, adjust=adjust)
    if covered is None:
        # 首次同步：没有可比的重叠段。
        _fetch_and_store(ticker, start, end, fetch, adjust, source)
        return False

    covered_start, covered_end = covered
    overlap_days = max(1, QFQ_OVERLAP_DAYS)
    if start > covered_end:
        # 尾部追加：向前多取一段已缓存日期用于比对。
        fetch_start = (
            pd.Timestamp(covered_end) - timedelta(days=overlap_days)
        ).strftime("%Y-%m-%d")
        fetch_end = end
        compare_start, compare_end = fetch_start, covered_end
    elif end < covered_start:
        # 头部补洞：向后多取一段已缓存日期用于比对。
        fetch_start = start
        fetch_end = (
            pd.Timestamp(covered_start) + timedelta(days=overlap_days)
        ).strftime("%Y-%m-%d")
        compare_start, compare_end = covered_start, fetch_end
    else:
        # 请求区间完全落在已有覆盖范围内：没有可比较的重叠段。
        _fetch_and_store(ticker, start, end, fetch, adjust, source)
        return False

    frame, actual_adjust = _fetch_frame(
        ticker, fetch_start, fetch_end, fetch, adjust
    )
    if actual_adjust != adjust:
        # 数据源降级成不复权：按独立口径缓存，不参与 qfq 比较。
        _store_frame(ticker, frame, actual_adjust, source)
        return False

    old = load_daily_bars(ticker, compare_start, compare_end, adjust=adjust)
    if _qfq_drift_exceeded(old, frame):
        logger.warning(
            "检测到前复权基准漂移（%s，重叠段 %s~%s），清除本地缓存后整段重拉",
            ticker,
            compare_start,
            compare_end,
        )
        delete_market_data(ticker, adjust=adjust)
        return True

    _store_frame(ticker, frame, actual_adjust, source)
    return False


def _append_realtime_bar(
    frame: pd.DataFrame,
    ticker: str,
    end: str,
) -> pd.DataFrame:
    """当日日线尚未更新时，用收盘快照补一根**临时** bar（不写库）。

    具体判定与除权保护在 ``dataflows/realtime_bar.py``（LLM 工具出口共用同一
    套逻辑）。这里只负责把结果合并进本地行情 frame。
    """
    try:
        from tradingagents.dataflows.realtime_bar import append_realtime_bar

        return append_realtime_bar(frame, ticker, end)
    except Exception as exc:  # 快照失败不能影响主流程
        logger.debug("实时快照补当日 bar 失败：%s", exc)
        return frame


def load_prices(
    ticker: str,
    start_date: str,
    end_date: str,
    *,
    fetch: FetchText,
    adjust: str = "qfq",
    source: str = "akshare",
    use_cache: bool | None = None,
    append_realtime: bool = True,
) -> pd.DataFrame:
    """本地优先读取行情；缺失区间用 ``fetch`` 补齐。

    参数
    ----
    fetch:
        在线取数函数，签名 ``(ticker, start, end) -> CSV 文本``。
        测试可以注入合成数据；生产由 ``backtest._load_prices`` 传
        ``route_to_vendor``。
    use_cache:
        ``None`` 时读取 ``TA_MARKET_CACHE``（默认开启）。
    """
    code = str(ticker or "").strip()
    start = str(start_date)[:10]
    end = str(end_date)[:10]
    if not code or not start or not end:
        raise ValueError("ticker / start_date / end_date 不能为空")

    enabled = market_cache_enabled() if use_cache is None else bool(use_cache)
    if not enabled:
        frame = normalize_price_frame(fetch(code, start, end))
        before_rows = len(frame)
        if append_realtime:
            frame = _append_realtime_bar(frame, code, end)
        frame.attrs["price_provenance"] = {
            "adjust_requested": adjust,
            "adjust_used": adjust,
            "realtime_appended": bool(len(frame) > before_rows),
        }
        return frame

    warnings: list[str] = []
    used_unadjusted = False
    ranges = missing_ranges(code, start, end, adjust=adjust)
    drift_detected = False
    for range_start, range_end in ranges:
        trimmed = _trim_to_trading_days(range_start, range_end)
        if trimmed is None:
            continue
        range_start, range_end = trimmed
        # 收窄后可能已经落在本地覆盖范围内（例如区间首尾是假期）
        if not missing_ranges(code, range_start, range_end, adjust=adjust):
            continue
        try:
            if _sync_range_with_drift_guard(
                code, range_start, range_end, fetch, adjust, source
            ):
                drift_detected = True
                break
        except Exception as exc:
            warnings.append(
                f"在线补洞失败（{range_start}~{range_end}）：{type(exc).__name__}: {exc}"
            )
            logger.warning("行情补洞失败 %s %s~%s: %s", code, range_start, range_end, exc)

    if drift_detected:
        # 前复权基准发生变化，缓存中所有历史行都不可信：整段重拉。
        try:
            _fetch_and_store(code, start, end, fetch, adjust, source)
            warnings.append(
                "检测到前复权基准漂移（可能发生分红/送转），已清除本地缓存并重新下载整段行情。"
            )
        except Exception as exc:
            warnings.append(
                f"前复权基准漂移后整段重拉失败（{start}~{end}）："
                f"{type(exc).__name__}: {exc}"
            )
            logger.warning("整段重拉失败 %s %s~%s: %s", code, start, end, exc)

    frame = load_daily_bars(code, start, end, adjust=adjust)
    if not frame.empty:
        # 数据溯源：记录本次行情的真实覆盖区间与条数，报告里可核对
        try:
            from tradingagents.services.provenance import record

            record(
                "行情(日线)",
                detail=f"{code} {start}~{end}",
                data_date=str(pd.Timestamp(frame["Date"].iloc[-1]).date()),
                rows=int(len(frame)),
                status="ok",
            )
        except Exception:  # pragma: no cover - 溯源失败不影响取数
            pass
    if frame.empty and adjust != UNADJUSTED_ADJUST:
        # qfq 拿不到时，允许降级使用已缓存的不复权行情，但必须显式告知调用方。
        fallback = load_daily_bars(code, start, end, adjust=UNADJUSTED_ADJUST)
        if not fallback.empty:
            frame = fallback
            used_unadjusted = True
            warnings.append(
                "本地仅有不复权行情：跨除权日的价格与涨跌幅可能与前复权基准不一致，"
                "涉及复权比较时请以正式前复权数据复核。"
            )
    if frame.empty:
        # 本地完全没有这段数据（例如首次请求且补洞失败）：再尝试一次整段，
        # 这样错误信息仍然来自数据源，而不是伪装成"本地为空"。
        try:
            _fetch_and_store(code, start, end, fetch, adjust, source)
        except Exception as exc:
            warnings.append(
                f"整段取数失败：{type(exc).__name__}: {exc}"
            )
            logger.warning("行情整段取数失败 %s %s~%s: %s", code, start, end, exc)
        frame = load_daily_bars(code, start, end, adjust=adjust)
        if frame.empty and adjust != UNADJUSTED_ADJUST:
            fallback = load_daily_bars(
                code, start, end, adjust=UNADJUSTED_ADJUST
            )
            if not fallback.empty:
                frame = fallback
                used_unadjusted = True
                warnings.append(
                    "本地仅有不复权行情：跨除权日的价格与涨跌幅可能与前复权基准不一致，"
                    "涉及复权比较时请以正式前复权数据复核。"
                )
    if warnings:
        frame.attrs["warnings"] = warnings
    # 收盘后日线源滞后：用实时快照补当日临时 bar（不写库、仅内存）。
    before_rows = len(frame)
    if append_realtime:
        frame = _append_realtime_bar(frame, code, end)
    realtime_appended = len(frame) > before_rows
    if warnings:
        frame.attrs["warnings"] = warnings
    frame.attrs["price_provenance"] = {
        "adjust_requested": adjust,
        "adjust_used": UNADJUSTED_ADJUST if used_unadjusted else adjust,
        "realtime_appended": bool(realtime_appended),
    }
    return frame


def sync_symbol(
    ticker: str,
    start_date: str,
    end_date: str,
    *,
    fetch: FetchText,
    adjust: str = "qfq",
    source: str = "akshare",
    force: bool = False,
) -> dict[str, Any]:
    """显式同步某个标的，返回同步前后的覆盖范围与写入行数。"""
    code = str(ticker or "").strip()
    before = covered_range(code, adjust=adjust)
    warnings: list[str] = []
    written = 0
    ranges = [(str(start_date)[:10], str(end_date)[:10])]
    if not force:
        ranges = missing_ranges(code, start_date, end_date, adjust=adjust)
    drift_detected = False
    for range_start, range_end in ranges:
        trimmed = _trim_to_trading_days(range_start, range_end)
        if trimmed is None:
            continue
        range_start, range_end = trimmed
        if not force and not missing_ranges(
            code, range_start, range_end, adjust=adjust
        ):
            continue
        try:
            if force:
                frame = _fetch_and_store(
                    code, range_start, range_end, fetch, adjust, source
                )
                written += len(frame)
            elif _sync_range_with_drift_guard(
                code, range_start, range_end, fetch, adjust, source
            ):
                drift_detected = True
                break
            else:
                written += len(
                    load_daily_bars(
                        code, range_start, range_end, adjust=adjust
                    )
                )
        except Exception as exc:
            warnings.append(
                f"{range_start}~{range_end}: {type(exc).__name__}: {exc}"
            )
            logger.warning("显式同步失败 %s: %s", code, exc)
    if drift_detected:
        try:
            start_text, end_text = str(start_date)[:10], str(end_date)[:10]
            frame = _fetch_and_store(
                code, start_text, end_text, fetch, adjust, source
            )
            written += len(frame)
            warnings.append(
                "检测到前复权基准漂移（可能发生分红/送转），已清除本地缓存并重新下载整段行情。"
            )
        except Exception as exc:
            warnings.append(
                f"前复权基准漂移后整段重拉失败：{type(exc).__name__}: {exc}"
            )
            logger.warning("显式同步整段重拉失败 %s: %s", code, exc)
    after = covered_range(code, adjust=adjust)
    return {
        "ticker": code,
        "adjust": adjust,
        "before": before,
        "after": after,
        "written": written,
        "warnings": warnings,
        "sync_state": get_sync_state(code, adjust=adjust),
    }


def coverage(ticker: str, *, adjust: str = "qfq") -> dict[str, Any]:
    """返回本地覆盖范围与同步状态。"""
    code = str(ticker or "").strip()
    covered = covered_range(code, adjust=adjust)
    return {
        "ticker": code,
        "adjust": adjust,
        "first_date": covered[0] if covered else "",
        "last_date": covered[1] if covered else "",
        "sync_state": get_sync_state(code, adjust=adjust),
    }


__all__ = [
    "load_prices",
    "sync_symbol",
    "coverage",
    "market_stats",
]
