"""P19：收盘后日线源滞后时，用实时快照补当日临时 bar。

背景
----
东方财富的日线接口在收盘后可能滞后数小时，而实时快照在收盘时已是最终价。
此前页面和分析会一直显示**上一交易日**的收盘价（例如 12-09 显示 12-08
的 5.73，而当日实际收盘 5.56），用户会认为"数据不对"。

规则：
* 只在请求结束日 = 今天、今天已收盘、本地最后一根日线早于今天、
  且能拿到有效实时快照时补；
* 只在内存中补，不写入本地行情库；
* 结果带 `realtime_bar=True` 与明确告警，前端标注"实时快照"。
"""

from __future__ import annotations

import os
import tempfile
import unittest
from datetime import date
from pathlib import Path
from unittest.mock import patch

import pandas as pd

from tradingagents.services.market_data import (
    _append_realtime_bar,
    load_prices,
)

TODAY = date(2026, 12, 9)
QUOTE = {
    "ticker": "601118",
    "price": 5.56,
    "open": 5.70,
    "high": 5.77,
    "low": 5.52,
    "volume": 878765.0,
    "prev_close": 5.73,
}


def _frame_through_1208() -> pd.DataFrame:
    return pd.DataFrame(
        {
            "Date": pd.to_datetime(["2026-12-07", "2026-12-08"]),
            "Open": [5.50, 5.70],
            "High": [5.60, 5.77],
            "Low": [5.45, 5.69],
            "Close": [5.57, 5.73],
            "Volume": [939963.0, 878765.0],
            "Amount": [None, None],
        }
    )


class OverlayUnitTests(unittest.TestCase):
    def test_appends_today_bar_when_after_close(self):
        with (
            patch("tradingagents.timeutil.today_cn", return_value=TODAY),
            patch(
                "tradingagents.dataflows.trade_calendar.is_cn_trading_day",
                return_value=True,
            ),
            patch(
                "tradingagents.dataflows.realtime.market_session",
                return_value={"status": "closed"},
            ),
            patch(
                "tradingagents.dataflows.realtime.get_realtime_quote",
                return_value=QUOTE,
            ),
        ):
            merged = _append_realtime_bar(
                _frame_through_1208(), "601118", "2026-12-09"
            )

        self.assertEqual(len(merged), 3)
        last = merged.iloc[-1]
        self.assertEqual(pd.Timestamp(last["Date"]).date(), TODAY)
        self.assertAlmostEqual(float(last["Close"]), 5.56)
        self.assertTrue(merged.attrs.get("realtime_bar"))
        self.assertTrue(
            any("快照" in item for item in merged.attrs.get("warnings", []))
        )

    def test_no_overlay_before_close(self):
        with (
            patch("tradingagents.timeutil.today_cn", return_value=TODAY),
            patch(
                "tradingagents.dataflows.trade_calendar.is_cn_trading_day",
                return_value=True,
            ),
            patch(
                "tradingagents.dataflows.realtime.market_session",
                return_value={"status": "open"},
            ),
            patch(
                "tradingagents.dataflows.realtime.get_realtime_quote",
                return_value=QUOTE,
            ),
        ):
            merged = _append_realtime_bar(
                _frame_through_1208(), "601118", "2026-12-09"
            )
        self.assertEqual(len(merged), 2)
        self.assertFalse(merged.attrs.get("realtime_bar"))

    def test_no_overlay_for_historical_end_date(self):
        with (
            patch("tradingagents.timeutil.today_cn", return_value=TODAY),
            patch(
                "tradingagents.dataflows.trade_calendar.is_cn_trading_day",
                return_value=True,
            ),
            patch(
                "tradingagents.dataflows.realtime.market_session",
                return_value={"status": "closed"},
            ),
            patch(
                "tradingagents.dataflows.realtime.get_realtime_quote",
                return_value=QUOTE,
            ),
        ):
            merged = _append_realtime_bar(
                _frame_through_1208(), "601118", "2026-12-08"
            )
        self.assertEqual(len(merged), 2)

    def test_no_overlay_when_prev_close_mismatch(self):
        """除权日：快照昨收与缓存收盘差异过大时拒绝补 bar，避免假暴跌。"""
        bad_quote = dict(QUOTE, prev_close=5.50)  # 与缓存 5.73 差 4%
        with (
            patch("tradingagents.timeutil.today_cn", return_value=TODAY),
            patch(
                "tradingagents.dataflows.trade_calendar.is_cn_trading_day",
                return_value=True,
            ),
            patch(
                "tradingagents.dataflows.realtime.market_session",
                return_value={"status": "closed"},
            ),
            patch(
                "tradingagents.dataflows.realtime.get_realtime_quote",
                return_value=bad_quote,
            ),
        ):
            merged = _append_realtime_bar(
                _frame_through_1208(), "601118", "2026-12-09"
            )
        self.assertEqual(len(merged), 2)
        self.assertFalse(merged.attrs.get("realtime_bar"))
        self.assertTrue(
            any("除权" in item or "差异过大" in item for item in merged.attrs.get("warnings", []))
        )

    def test_no_overlay_without_quote(self):
        with (
            patch("tradingagents.timeutil.today_cn", return_value=TODAY),
            patch(
                "tradingagents.dataflows.trade_calendar.is_cn_trading_day",
                return_value=True,
            ),
            patch(
                "tradingagents.dataflows.realtime.market_session",
                return_value={"status": "closed"},
            ),
            patch(
                "tradingagents.dataflows.realtime.get_realtime_quote",
                return_value=None,
            ),
        ):
            merged = _append_realtime_bar(
                _frame_through_1208(), "601118", "2026-12-09"
            )
        self.assertEqual(len(merged), 2)


class AdapterOverlayTests(unittest.TestCase):
    """LLM 工具出口（AkShare 适配器）也必须看到当日收盘。"""

    def test_stock_hist_appends_today_and_marks_note(self):
        from tradingagents.dataflows import akshare_adapter

        em = pd.DataFrame(
            {
                "日期": ["2026-12-07", "2026-12-08"],
                "开盘": [5.50, 5.70],
                "最高": [5.60, 5.77],
                "最低": [5.45, 5.69],
                "收盘": [5.57, 5.73],
                "成交量": [939963.0, 878765.0],
            }
        )
        with (
            patch.object(
                akshare_adapter.ak, "stock_zh_a_hist", return_value=em
            ),
            patch("tradingagents.timeutil.today_cn", return_value=TODAY),
            patch(
                "tradingagents.dataflows.trade_calendar.is_cn_trading_day",
                return_value=True,
            ),
            patch(
                "tradingagents.dataflows.realtime.market_session",
                return_value={"status": "closed"},
            ),
            patch(
                "tradingagents.dataflows.realtime.get_realtime_quote",
                return_value=QUOTE,
            ),
        ):
            out = akshare_adapter.get_stock_hist_with_fallback(
                "601118", "20261201", "20261209"
            )

        self.assertEqual(str(out["日期"].iloc[-1]), "2026-12-09")
        self.assertAlmostEqual(float(out["收盘"].iloc[-1]), 5.56)
        notes = akshare_adapter._get_source_notes(out)
        self.assertIn("快照", notes)


class KlineApiTests(unittest.TestCase):
    """K 线接口必须把"含实时快照"透出给前端。"""

    def test_kline_response_marks_realtime_bar(self):
        from fastapi.testclient import TestClient

        from webui.backend import server

        with (
            patch("tradingagents.timeutil.today_cn", return_value=TODAY),
            patch(
                "tradingagents.dataflows.trade_calendar.is_cn_trading_day",
                return_value=True,
            ),
            patch(
                "tradingagents.dataflows.realtime.market_session",
                return_value={"status": "closed"},
            ),
            patch(
                "tradingagents.dataflows.realtime.get_realtime_quote",
                return_value=QUOTE,
            ),
        ):
            merged = _append_realtime_bar(
                _frame_through_1208(), "601118", "2026-12-09"
            )

        client = TestClient(server.create_app())
        with patch.object(server, "_load_prices", return_value=merged):
            resp = client.get(
                "/api/market/kline",
                params={"ticker": "601118", "range": "1m", "end_date": "2026-12-09"},
            )
        data = resp.json()
        self.assertTrue(data["success"])
        self.assertTrue(data["realtime_bar"])
        self.assertAlmostEqual(data["items"][-1]["close"], 5.56)


class OverlayIntegrationTests(unittest.TestCase):
    """走 load_prices 全链路：本地缓存到 12-08、在线源也只给到 12-08。"""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.env = patch.dict(
            os.environ,
            {
                "TA_MARKET_DB": str(Path(self.tmp.name) / "market.db"),
                "TA_MARKET_CACHE": "1",
            },
        )
        self.env.start()
        self.addCleanup(self.env.stop)
        from tradingagents.storage.market_store import delete_market_data

        delete_market_data()

    def test_load_prices_appends_snapshot_bar(self):
        from tradingagents.storage.market_store import save_daily_bars

        save_daily_bars(
            "601118", _frame_through_1208(), adjust="qfq", source="test"
        )

        csv = _frame_through_1208().to_csv(index=False)

        def fetch(code, start, end):
            return csv

        with (
            patch("tradingagents.timeutil.today_cn", return_value=TODAY),
            patch(
                "tradingagents.dataflows.trade_calendar.is_cn_trading_day",
                return_value=True,
            ),
            patch(
                "tradingagents.dataflows.realtime.market_session",
                return_value={"status": "closed"},
            ),
            patch(
                "tradingagents.dataflows.realtime.get_realtime_quote",
                return_value=QUOTE,
            ),
        ):
            frame = load_prices(
                "601118", "2026-12-01", "2026-12-09", fetch=fetch
            )

        self.assertEqual(pd.Timestamp(frame["Date"].iloc[-1]).date(), TODAY)
        self.assertAlmostEqual(float(frame["Close"].iloc[-1]), 5.56)
        self.assertTrue(frame.attrs.get("realtime_bar"))

        # 临时 bar 不得写入本地库
        from tradingagents.storage.market_store import load_daily_bars

        stored = load_daily_bars("601118", "2026-12-01", "2026-12-09")
        self.assertEqual(
            pd.Timestamp(stored["Date"].iloc[-1]).date(), date(2026, 12, 8)
        )


if __name__ == "__main__":
    unittest.main()
