"""收盘后日线源滞后：用实时快照补一根当日临时 bar。

WHY
---
东方财富的日线接口（``stock_zh_a_hist``）在收盘后可能滞后数小时，而实时
快照（``stock_zh_a_spot_em`` / 腾讯行情）在收盘时已是最终价。此前收盘后的
页面、策略扫描和 LLM 的日线/指标工具都会停在**上一交易日**，看起来就是
"数据不对"（例如 12-09 显示 12-08 的收盘价）。

本模块把"要不要补、补什么"收敛到一处，供两个出口共用：

* ``services.market_data.load_prices``（本地行情库 → 页面/策略/回测）；
* ``dataflows.akshare_adapter.get_stock_hist_with_fallback``（LLM 工具 → 日线/指标）。

规则
----
只在 **请求结束日 = 今天、今天是交易日、已收盘、本地最后一根日线早于今天、
快照有有效价格与成交量** 时补；盘中不补（避免把未完成的分时当成日线）。
补出来的 bar 只存在于内存，不写入本地行情库。

除权保护：qfq 序列在除权日会整段平移。若快照"昨收"与缓存最后一根收盘
差异超过 ``TA_REALTIME_BAR_MAX_GAP``（默认 1%），拒绝补 bar——否则会凭空
造出一根暴跌。
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from typing import Any

import pandas as pd

from tradingagents import timeutil

from . import realtime, trade_calendar

#: 开关：0 关闭补 bar。
OVERLAY_ENV = "TA_REALTIME_BAR_OVERLAY"
#: 允许的快照昨收 / 缓存收盘最大偏差。
MAX_GAP_ENV = "TA_REALTIME_BAR_MAX_GAP"


def _enabled() -> bool:
    return os.getenv(OVERLAY_ENV, "1").strip().lower() in (
        "1",
        "true",
        "yes",
        "on",
    )


def _max_gap() -> float:
    try:
        value = float(os.getenv(MAX_GAP_ENV, "0.01") or 0.01)
    except ValueError:
        return 0.01
    return value if value > 0 else 0.01


@dataclass(frozen=True)
class OverlayResult:
    """一次"是否补 bar"的判定结果。

    status:
      - ``appended``：需要补，且已生成 row；
      - ``stale``：确实缺当日日线、但快照不可用/不可信，应提示"数据截至某日"；
      - ``skipped``：不适用（历史日期、盘中、已有当日等），无需提示。
    """

    status: str
    row: dict[str, Any] | None = None
    reason: str = ""


def decide_overlay(
    ticker: str,
    end_date: str,
    *,
    last_date: str | None = None,
    last_close: float | None = None,
) -> OverlayResult:
    """判断是否需要补当日 bar，并在需要时生成 row。"""
    if not _enabled():
        return OverlayResult("skipped")
    today = timeutil.today_cn().isoformat()
    if str(end_date)[:10] != today:
        return OverlayResult("skipped")
    if not trade_calendar.is_cn_trading_day(today):
        return OverlayResult("skipped")
    if last_date is not None and str(last_date)[:10] >= today:
        return OverlayResult("skipped")
    if realtime.market_session().get("status") != "closed":
        return OverlayResult("skipped")

    # 收盘补 bar 必须请求最新快照（跳过 5 分钟东财旧缓存），防止 15:01 读到 14:56 盘中价
    try:
        quote = realtime.get_realtime_quote(ticker, fresh=True)
    except TypeError:
        quote = realtime.get_realtime_quote(ticker)
    if not quote:
        return OverlayResult("stale", reason="实时快照也不可用")
    price = float(quote.get("price") or 0)
    if price <= 0:
        return OverlayResult("stale", reason="实时快照无有效价格")
    volume = float(quote.get("volume") or 0)
    if volume <= 0:
        return OverlayResult("stale", reason="当日无成交量（停牌或休市）")

    prev_close = float(quote.get("prev_close") or 0)
    if (
        prev_close > 0
        and last_close is not None
        and float(last_close) > 0
        and abs(prev_close / float(last_close) - 1.0) > _max_gap()
    ):
        return OverlayResult(
            "stale",
            reason="快照昨收与缓存收盘差异过大（可能除权/复权基准漂移）",
        )

    open_price = float(quote.get("open") or price)
    high_price = float(quote.get("high") or price)
    low_price = float(quote.get("low") or price)
    row = {
        "Date": pd.Timestamp(today),
        "Open": open_price,
        "High": max(high_price, open_price, price),
        "Low": min(low_price, open_price, price),
        "Close": price,
        "Volume": volume,
        "Amount": float(quote.get("amount") or 0) or None,
    }
    return OverlayResult("appended", row=row)


#: 英文列名 → 兼容中文列名（AkShare 适配器内部使用中文列）。
_COLUMN_ALIASES = {
    "Date": "日期",
    "Open": "开盘",
    "High": "最高",
    "Low": "最低",
    "Close": "收盘",
    "Volume": "成交量",
    "Amount": "成交额",
}


def append_realtime_bar(
    frame: pd.DataFrame,
    ticker: str,
    end_date: str,
) -> pd.DataFrame:
    """按 :func:`decide_overlay` 的判定，把临时 bar 追加到 frame（内存）。

    同时兼容 ``Date/Close``（本地库/服务层）与 ``日期/收盘``（AkShare 适配器）
    两种列名。
    """
    if frame is None or frame.empty:
        return frame
    date_col = "Date" if "Date" in frame.columns else "日期"
    close_col = "Close" if "Close" in frame.columns else "收盘"
    if date_col not in frame.columns or close_col not in frame.columns:
        return frame
    last_date = pd.Timestamp(frame[date_col].iloc[-1]).date().isoformat()
    last_close = float(frame[close_col].iloc[-1])
    result = decide_overlay(
        ticker, end_date, last_date=last_date, last_close=last_close
    )
    if result.status == "skipped":
        return frame
    if result.status == "stale":
        warnings = list(frame.attrs.get("warnings") or [])
        warnings.append(
            f"当日（{str(end_date)[:10]}）日线源尚未更新，{result.reason}；"
            f"当前数据截至 {last_date}"
        )
        frame.attrs["warnings"] = warnings
        return frame
    if result.row is None:
        return frame

    # 日期类型必须与现有列一致：本地库是 datetime，AkShare 适配器是字符串。
    # 混用会让列变成 object，导出 CSV 时出现 "2026-12-09 00:00:00"。
    date_value: Any = (
        pd.Timestamp(str(end_date)[:10])
        if pd.api.types.is_datetime64_any_dtype(frame[date_col])
        else str(end_date)[:10]
    )
    raw_row = dict(result.row)
    raw_row["Date"] = date_value
    # 不凭空增加列：沿用 frame 的列名（英文或中文）。
    row = {
        _COLUMN_ALIASES.get(key, key) if key not in frame.columns else key: value
        for key, value in raw_row.items()
    }
    row = {key: value for key, value in row.items() if key in frame.columns}
    merged = pd.concat([frame, pd.DataFrame([row])], ignore_index=True)
    warnings = list(frame.attrs.get("warnings") or [])
    warnings.append(
        f"当日（{str(end_date)[:10]}）日线源尚未更新，已用收盘快照补一根临时 bar"
        "（仅本次使用，不写入本地行情库）"
    )
    merged.attrs["warnings"] = warnings
    merged.attrs["realtime_bar"] = True
    return merged


__all__ = ["OverlayResult", "decide_overlay", "append_realtime_bar"]
