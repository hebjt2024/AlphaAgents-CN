"""PIT（point-in-time）与退市样本口径测试。"""

import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import pandas as pd

from tradingagents.services import instrument_meta


def _frame(start: str = "2024-01-01", periods: int = 140) -> pd.DataFrame:
    dates = pd.bdate_range(start, periods=periods)
    closes = [10 + index * 0.02 for index in range(periods)]
    return pd.DataFrame(
        {
            "Date": dates,
            "Open": closes,
            "High": [value + 0.2 for value in closes],
            "Low": [value - 0.2 for value in closes],
            "Close": closes,
            "Volume": [1_000_000] * periods,
        }
    )


class PitMetaTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.env = patch.dict(
            os.environ,
            {
                "TA_MARKET_DB": str(Path(self.tmp.name) / "market.db"),
                "TA_PIT_NETWORK": "0",
            },
        )
        self.env.start()
        instrument_meta._SCHEMA_READY.clear()

    def tearDown(self):
        self.env.stop()
        self.tmp.cleanup()

    def test_status_respects_listing_and_delisting_dates(self):
        instrument_meta.upsert_instrument_meta(
            "600001",
            name="测试股",
            list_date="2020-01-02",
            delist_date="2022-06-01",
            source="manual",
        )
        before = instrument_meta.instrument_status("600001", "2019-12-31")
        self.assertFalse(before["listed"])
        self.assertIn("not_listed_yet", before["reasons"])

        during = instrument_meta.instrument_status("600001", "2021-01-04")
        self.assertTrue(during["listed"])

        after = instrument_meta.instrument_status("600001", "2022-06-02")
        self.assertFalse(after["listed"])
        self.assertIn("delisted", after["reasons"])

    def test_audit_flags_late_listing_and_delisting(self):
        instrument_meta.upsert_instrument_meta(
            "600001",
            name="测试股",
            list_date="2024-03-01",
            delist_date="2024-05-01",
            source="manual",
        )
        frame = _frame(periods=80)
        pit = instrument_meta.audit_backtest_sample(
            "600001",
            "2024-01-01",
            "2024-12-31",
            frame=frame,
            stock_name="测试股",
            allow_network=False,
        )
        self.assertFalse(pit["listed_at_start"])
        self.assertTrue(pit["delisted_during_window"])
        text = " ".join(pit["warnings"])
        self.assertIn("早于上市日", text)
        self.assertIn("回测期内退市", text)
        self.assertTrue(pit["survivorship_bias"])
        self.assertFalse(pit["historical_st_available"])

    def test_inferred_listing_date_is_not_treated_as_not_listed(self):
        instrument_meta.upsert_instrument_meta(
            "000001",
            list_date="2025-07-28",
            source="bars_inferred",
        )
        status = instrument_meta.instrument_status("000001", "2024-01-02")
        self.assertTrue(status["listed"])
        self.assertIn("listing_date_unverified", status["reasons"])
        text = " ".join(status["warnings"])
        self.assertIn("无法确认", text)

    def test_bulk_listing_frame_parses_exchange_columns(self):
        frame = pd.DataFrame(
            {
                "证券代码": ["600519"],
                "证券简称": ["贵州茅台"],
                "上市日期": ["2001-08-27"],
            }
        )
        count = instrument_meta._upsert_listing_frame(frame, "sse_main")
        self.assertEqual(count, 1)
        meta = instrument_meta.get_instrument_meta("600519")
        self.assertEqual(meta["list_date"], "2001-08-27")
        self.assertEqual(meta["source"], "sse_main")

    def test_refresh_does_not_downgrade_authoritative_meta(self):
        instrument_meta.upsert_instrument_meta(
            "600519",
            name="贵州茅台",
            list_date="2001-08-27",
            source="sse_main",
        )
        with patch.object(
            instrument_meta, "_fetch_individual_meta", return_value={}
        ):
            meta = instrument_meta.refresh_instrument_meta("600519", force=True)
        self.assertEqual(meta["source"], "sse_main")
        self.assertEqual(meta["list_date"], "2001-08-27")

    def test_pit_universe_keeps_only_listed_names(self):
        instrument_meta.upsert_instrument_meta(
            "600001", list_date="2020-01-01", source="manual"
        )
        instrument_meta.upsert_instrument_meta(
            "600002",
            list_date="2020-01-01",
            delist_date="2023-01-01",
            source="manual",
        )
        result = instrument_meta.pit_universe(
            "2022-01-01", ["600001", "600002"], allow_network=False
        )
        self.assertEqual(result["count"], 2)
        result = instrument_meta.pit_universe(
            "2024-01-01", ["600001", "600002"], allow_network=False
        )
        self.assertEqual(result["count"], 1)
        self.assertEqual(result["items"][0]["ticker"], "600001")


class PitBacktestWiringTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.env = patch.dict(
            os.environ,
            {
                "TA_MARKET_DB": str(Path(self.tmp.name) / "market.db"),
                "TA_PIT_NETWORK": "0",
            },
        )
        self.env.start()
        instrument_meta._SCHEMA_READY.clear()
        instrument_meta.upsert_instrument_meta(
            "600519",
            name="贵州茅台",
            list_date="2001-08-27",
            source="manual",
        )

    def tearDown(self):
        self.env.stop()
        self.tmp.cleanup()

    def test_run_backtest_returns_pit_context(self):
        from tradingagents.services.backtest import run_backtest

        frame = _frame("2024-01-01", 140)
        with patch(
            "tradingagents.services.backtest._load_prices", return_value=frame
        ):
            result = run_backtest(
                "600519", "2024-01-02", "2024-06-30", strategy="ma_cross"
            )
        self.assertIn("pit", result)
        self.assertEqual(result["pit"]["ticker"], "600519")
        self.assertTrue(result["pit"]["listed_at_start"])
        self.assertTrue(result["pit"]["survivorship_bias"])
        self.assertTrue(result["warnings"])

    def test_strategy_backtest_returns_pit_context(self):
        from tradingagents.services import strategy_backtest

        frame = _frame("2024-01-01", 140)
        with patch.object(strategy_backtest, "_load_frame", return_value=frame):
            result = strategy_backtest.run_strategy_backtest(
                "600519",
                "2024-06-30",
                strategy_keys=["bull_trend"],
                days=100,
                stock_name="贵州茅台",
            )
        self.assertIn("pit", result)
        self.assertEqual(result["pit"]["ticker"], "600519")
        self.assertTrue(result["pit"]["warnings"])


if __name__ == "__main__":
    unittest.main()
