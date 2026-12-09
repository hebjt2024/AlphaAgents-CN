"""口径回归流水线：把"结论会静默失真"的四类修复固化成一条独立流水线。

覆盖的口径
----------
1. **qfq 拼接**：前复权是"按最新价回溯重算"的，发生分红/送转后整段历史
   都会平移；增量补洞必须做重叠校验，否则拼接处会出现人为跳空。
2. **入场价**：决策在收盘后形成，只能按**次日开盘**成交；用决策日收盘价
   入场等于假设"看到收盘价后还能按该价买入"，会系统性高估命中率。
3. **显著性**：10 日前瞻窗口彼此重叠，重叠观测不能整体进入 t 检验；
   有效样本量必须按非重叠子集统计。
4. **量纲**：备选数据源（新浪成交量=股、腾讯成交额=万元、市值=亿元）
   必须与主数据源（东财）同口径，否则量比、资金流告警、市值展示全错。

运行方式：``pytest -m regression tests/``（CI 里单独跑一遍，秒级）。
这些用例不联网、不写仓库数据。
"""

from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import pandas as pd


def _market_db_env(testcase: unittest.TestCase) -> None:
    """把行情库指向临时文件，避免污染仓库与其它用例。"""
    tmp = tempfile.TemporaryDirectory()
    testcase.addCleanup(tmp.cleanup)
    old_db = os.environ.get("TA_MARKET_DB")
    old_cache = os.environ.get("TA_MARKET_CACHE")
    os.environ["TA_MARKET_DB"] = str(Path(tmp.name) / "market.db")
    os.environ["TA_MARKET_CACHE"] = "1"
    testcase.addCleanup(
        lambda: os.environ.__setitem__("TA_MARKET_DB", old_db)
        if old_db is not None
        else os.environ.pop("TA_MARKET_DB", None)
    )
    testcase.addCleanup(
        lambda: os.environ.__setitem__("TA_MARKET_CACHE", old_cache)
        if old_cache is not None
        else os.environ.pop("TA_MARKET_CACHE", None)
    )


class QfqJoinGuardTests(unittest.TestCase):
    """口径 1：前复权增量拼接不得产生基准错位。"""

    def test_tail_append_detects_drift_and_refetches(self):
        from tradingagents.services.market_data import load_prices
        from tradingagents.storage.market_store import (
            delete_market_data,
            load_daily_bars,
            save_daily_bars,
        )

        _market_db_env(self)
        delete_market_data()

        base = pd.DataFrame(
            {
                "Date": pd.bdate_range("2024-01-02", periods=5),
                "Open": [10.0, 10.1, 10.2, 10.3, 10.4],
                "High": [10.5, 10.6, 10.7, 10.8, 10.9],
                "Low": [9.8, 9.9, 10.0, 10.1, 10.2],
                "Close": [10.0, 10.1, 10.2, 10.3, 10.4],
                "Volume": [1000] * 5,
            }
        )
        save_daily_bars("600519", base, adjust="qfq", source="test")

        def drifted(code, start, end):
            dates = pd.bdate_range(start, end)
            frame = pd.DataFrame(
                {
                    "Date": dates,
                    "Open": [9.0] * len(dates),
                    "High": [9.5] * len(dates),
                    "Low": [8.8] * len(dates),
                    "Close": [9.0] * len(dates),
                    "Volume": [1000] * len(dates),
                }
            )
            return frame.to_csv(index=False)

        frame = load_prices("600519", "2024-01-02", "2024-01-31", fetch=drifted)
        self.assertTrue(
            any("基准漂移" in item for item in frame.attrs.get("warnings", [])),
            "前复权基准漂移必须被识别并告警",
        )
        stored = load_daily_bars(
            "600519", "2024-01-02", "2024-01-31", adjust="qfq"
        )
        self.assertFalse(stored.empty, "漂移后必须重拉整段行情")
        # 重拉后的缓存必须是**新基准**（9.0），不能残留旧基准（10.x）
        self.assertAlmostEqual(float(stored["Close"].iloc[0]), 9.0, places=6)
        self.assertTrue(
            bool((stored["Close"] - 9.0).abs().max() < 1e-6),
            "缓存中不能残留旧基准的行情",
        )


class EntryPriceGuardTests(unittest.TestCase):
    """口径 2：决策评估必须按次日开盘入场。"""

    def test_entry_uses_next_open(self):
        from tradingagents.services.evaluation import evaluate_decision

        closes = [100 * (1.01**index) for index in range(30)]
        frame = pd.DataFrame(
            {
                "Date": pd.bdate_range("2024-01-02", periods=30),
                "Open": closes,
                "High": [c * 1.01 for c in closes],
                "Low": [c * 0.99 for c in closes],
                "Close": closes,
                "Volume": [1000] * 30,
            }
        )
        row = evaluate_decision(
            ticker="600519",
            decision="买入",
            entry_date="2024-01-02",
            horizons=(5,),
            frame=frame,
        )
        self.assertEqual(row["entry_rule"], "next_open")
        self.assertAlmostEqual(row["entry_price"], 100 * 1.01, places=6)


class SignificanceGuardTests(unittest.TestCase):
    """口径 3：重叠前瞻观测不得整体进入显著性检验。"""

    def test_overlapping_observations_are_reduced(self):
        from tradingagents.services.backtest_engine import (
            non_overlapping_points,
            non_overlapping_returns,
        )

        points = [{"index": index, "return": 0.01} for index in (0, 2, 5, 8)]
        selected = non_overlapping_points(points, 5)
        self.assertEqual(len(selected), 2)
        self.assertEqual(len(non_overlapping_returns(points, 5)), 2)

    def test_reported_sample_size_is_non_overlapping(self):
        from tradingagents.services.strategy_backtest import run_strategy_backtest

        frame = pd.DataFrame(
            {
                "Date": pd.date_range("2024-01-01", periods=300, freq="D"),
                "Open": [10.0 + index * 0.01 for index in range(300)],
                "High": [10.5 + index * 0.01 for index in range(300)],
                "Low": [9.5 + index * 0.01 for index in range(300)],
                "Close": [10.0 + index * 0.01 for index in range(300)],
                "Volume": [1000] * 300,
            }
        )
        with patch(
            "tradingagents.services.backtest._load_prices",
            return_value=frame,
        ):
            result = run_strategy_backtest(
                "600519", "2025-01-01", ["ma_golden_cross"], days=200
            )
        item = result["strategies"][0]
        self.assertEqual(item["test_sample_size"], item["effective_sample_size"])
        self.assertLessEqual(
            item["test_sample_size"],
            item["raw_sample_size"],
            "显著性检验样本量不得超过原始观测数",
        )


class UnitGuardTests(unittest.TestCase):
    """口径 4：备选数据源的量纲必须与主源一致。"""

    def test_sina_volume_converted_to_lots(self):
        from tradingagents.dataflows import akshare_adapter

        sina = pd.DataFrame(
            {
                "date": ["2024-01-02", "2024-01-03"],
                "open": [10.0, 10.2],
                "high": [10.6, 10.5],
                "low": [9.9, 10.1],
                "close": [10.5, 10.4],
                "volume": [100_000.0, 120_000.0],
            }
        )
        with (
            patch.object(
                akshare_adapter.ak, "stock_zh_a_hist", return_value=pd.DataFrame()
            ),
            patch.object(
                akshare_adapter.ak, "stock_zh_a_daily", return_value=sina
            ),
            patch.object(
                akshare_adapter.ak,
                "stock_zh_a_hist_tx",
                return_value=pd.DataFrame(),
            ),
        ):
            out = akshare_adapter.get_stock_hist_with_fallback(
                "600519", "20240101", "20240110"
            )
        self.assertEqual(out["成交量"].tolist(), [1000.0, 1200.0])

    def test_tencent_quote_units_normalized(self):
        from tradingagents.dataflows.direct_sources import _parse_tencent_line

        fields = [""] * 50
        fields[1] = "贵州茅台"
        fields[2] = "600519"
        fields[3] = "1700"
        fields[4] = "1690"
        fields[5] = "1695"
        fields[6] = "12345"
        fields[31] = "10"
        fields[32] = "0.59"
        fields[33] = "1710"
        fields[34] = "1680"
        fields[37] = "1000"
        fields[38] = "1.2"
        fields[39] = "25"
        fields[43] = "2"
        fields[44] = "20000"
        fields[45] = "30000"
        fields[46] = "8"
        quote = _parse_tencent_line('v_sh600519="' + "~".join(fields) + '";')
        self.assertIsNotNone(quote)
        self.assertAlmostEqual(quote["amount"], 1000 * 1e4)
        self.assertAlmostEqual(quote["float_market_cap"], 20000 * 1e8)
        self.assertAlmostEqual(quote["market_cap"], 30000 * 1e8)


# pytest 标记：允许 ``pytest -m regression`` 单独运行这条流水线。
try:  # pragma: no cover - pytest 不在时退化为普通 unittest
    import pytest

    pytestmark = pytest.mark.regression
except ImportError:  # pragma: no cover
    pass


if __name__ == "__main__":
    unittest.main()
