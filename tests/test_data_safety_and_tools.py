"""数据正确性与工具 Schema 回归测试（不访问网络）。"""

import unittest
from pathlib import Path
from unittest.mock import patch

import pandas as pd
from pydantic import ValidationError

from tradingagents.agents.utils.fundamental_data_tools import get_fundamentals
from tradingagents.agents.utils.news_data_tools import get_news
from tradingagents.dataflows import (
    akshare_adapter,
    baostock_adapter,
    cache_provider,
    interface,
)
from tradingagents.dataflows.akshare_adapter import get_akshare_news
from tradingagents.dataflows.config import set_config

REPO_ROOT = Path(__file__).resolve().parents[1]


class ToolSchemaConsistencyTests(unittest.TestCase):
    def test_get_news_uses_ticker_not_query(self):
        self.assertIn("ticker", get_news.args)
        self.assertNotIn("query", get_news.args)

        with self.assertRaises(ValidationError):
            get_news.invoke(
                {
                    "query": "AAPL news",
                    "start_date": "2024-01-01",
                    "end_date": "2024-01-05",
                }
            )

    def test_get_fundamentals_curr_date_is_optional(self):
        schema = get_fundamentals.args.get("curr_date", {})
        self.assertIsNone(schema.get("default"))

    def test_prompts_reference_ticker(self):
        for rel in (
            "tradingagents/agents/analysts/news_analyst.py",
            "tradingagents/agents/analysts/social_media_analyst.py",
        ):
            text = (REPO_ROOT / rel).read_text(encoding="utf-8")
            self.assertIn("get_news(ticker", text, rel)
            self.assertNotIn("get_news(query", text, rel)


class DataMappingTests(unittest.TestCase):
    def test_akshare_news_uses_real_column_names(self):
        frame = pd.DataFrame(
            [
                {
                    "关键词": "600519",
                    "新闻标题": "测试标题",
                    "新闻内容": "测试正文",
                    "发布时间": "2024-01-03 10:00:00",
                    "文章来源": "测试来源",
                    "新闻链接": "https://example.com/news",
                }
            ]
        )
        with patch.object(
            akshare_adapter.ak, "stock_news_em", return_value=frame
        ):
            output = get_akshare_news("600519", "2024-01-01", "2024-01-05")

        self.assertIn("测试标题", output)
        self.assertIn("测试正文", output)
        self.assertIn("测试来源", output)
        self.assertNotIn("No title", output)

    def test_alpha_vantage_indicator_uses_matching_signature(self):
        func = interface.VENDOR_METHODS["get_indicators"]["alpha_vantage"]
        self.assertEqual(func.__name__, "get_stockstats_indicator")

    def test_baostock_symbol_and_report_period(self):
        self.assertEqual(baostock_adapter._normalize("sh.600519"), "600519")
        self.assertEqual(baostock_adapter._normalize("sz.000001"), "000001")
        self.assertEqual(
            baostock_adapter._to_baostock_code("830799"), "bj.830799"
        )
        self.assertEqual(
            baostock_adapter._latest_report_period("2026-07-15"), (2026, 1)
        )
        # 2026-02-01 尚未到 2025 年报法定披露截止日（4-30），PIT 应回退至 2025 三季报
        self.assertEqual(
            baostock_adapter._latest_report_period("2026-02-01"), (2025, 3)
        )
        # 2026-08-15 尚未到 2026 中报法定披露截止日（8-31），仍取 2026 一季报
        self.assertEqual(
            baostock_adapter._latest_report_period("2026-08-15"), (2026, 1)
        )
        self.assertEqual(
            baostock_adapter._latest_report_period("2026-09-01"), (2026, 2)
        )


class SuspensionNoteTests(unittest.TestCase):
    def test_missing_trading_days_are_reported(self):
        with patch(
            "tradingagents.dataflows.trade_calendar.is_cn_trading_day",
            return_value=True,
        ):
            note = akshare_adapter._missing_trading_days_note(
                "2024-01-02",
                "2024-01-05",
                ["2024-01-02", "2024-01-03", "2024-01-05"],
            )
        self.assertIn("1/4", note)
        self.assertIn("停牌", note)

    def test_no_note_when_all_days_present(self):
        with patch(
            "tradingagents.dataflows.trade_calendar.is_cn_trading_day",
            return_value=True,
        ):
            note = akshare_adapter._missing_trading_days_note(
                "2024-01-02",
                "2024-01-03",
                ["2024-01-02", "2024-01-03"],
            )
        self.assertEqual(note, "")


class HistoryNormalizationTests(unittest.TestCase):
    def test_finalize_hist_sorts_and_dedupes(self):
        frame = pd.DataFrame(
            {
                "日期": ["2024-01-03", "2024-01-02", "2024-01-03"],
                "开盘": [1, 1, 1],
                "最高": [3, 3, 3],
                "最低": [1, 1, 1],
                "收盘": ["3.0", "2.0", "3.0"],
                "成交量": ["100", "200", "100"],
            }
        )
        out = akshare_adapter._finalize_hist(frame)
        self.assertEqual(out["日期"].tolist(), ["2024-01-02", "2024-01-03"])
        self.assertEqual(out["收盘"].tolist(), [2.0, 3.0])
        self.assertEqual(out["成交量"].tolist(), [200, 100])

    def test_invalid_primary_rows_fall_back_to_sina(self):
        bad = pd.DataFrame(
            {
                "日期": ["2024-01-02"],
                "开盘": [1],
                "最高": [1],
                "最低": [1],
                "收盘": ["bad"],
                "成交量": [1],
            }
        )
        good = pd.DataFrame(
            {
                "date": ["2024-01-02"],
                "open": [1.0],
                "high": [3.0],
                "low": [1.0],
                "close": [2.0],
                "volume": [100],
            }
        )
        with (
            patch.object(
                akshare_adapter.ak, "stock_zh_a_hist", return_value=bad
            ),
            patch.object(
                akshare_adapter.ak, "stock_zh_a_daily", return_value=good
            ),
        ):
            out = akshare_adapter.get_stock_hist_with_fallback(
                "600519", "20240101", "20240110"
            )
        self.assertFalse(out.empty)
        self.assertEqual(out["收盘"].tolist(), [2.0])

    def test_bse_skips_unsupported_fallbacks(self):
        with (
            patch.object(
                akshare_adapter.ak,
                "stock_zh_a_hist",
                return_value=pd.DataFrame(),
            ),
            patch.object(
                akshare_adapter.ak,
                "stock_zh_a_daily",
                side_effect=AssertionError("sina should be skipped for BSE"),
            ),
            patch.object(
                akshare_adapter.ak,
                "stock_zh_a_hist_tx",
                side_effect=AssertionError("tencent should be skipped for BSE"),
            ),
        ):
            out = akshare_adapter.get_stock_hist_with_fallback(
                "920002", "20240101", "20240110"
            )
        self.assertTrue(out.empty)


class SyntheticDataGuardTests(unittest.TestCase):
    def setUp(self):
        self._original = interface.VENDOR_METHODS["get_indicators"]

    def tearDown(self):
        interface.VENDOR_METHODS["get_indicators"] = self._original
        set_config({"allow_synthetic_data": False})

    def test_synthetic_data_is_rejected_by_default(self):
        interface.VENDOR_METHODS["get_indicators"] = {
            "cache": lambda *args, **kwargs: "# simulated data for testing\n1,2,3"
        }
        set_config({"allow_synthetic_data": False})

        # NOTE：旧实现在这里抛 RuntimeError("No available vendor for ...")。
        # 该行为本身就是 FIX 5 要修的 bug（丢失了可执行的原始原因，
        # 让上层把"取不到数据"当成基础设施故障），因此改为断言
        # "返回一条明确的失败消息，且绝不把离线演示数据当作真实数据返回"。
        result = interface.route_to_vendor(
            "get_indicators", "600519", "rsi", "2024-01-01", 5
        )

        self.assertNotIn("1,2,3", result)
        failed, reason = interface.is_error_result(result)
        self.assertTrue(failed)
        self.assertIn("离线演示数据", result)

    def test_synthetic_data_is_marked_when_enabled(self):
        interface.VENDOR_METHODS["get_indicators"] = {
            "cache": lambda *args, **kwargs: "# simulated data for testing\n1,2,3"
        }
        set_config({"allow_synthetic_data": True})

        result = interface.route_to_vendor(
            "get_indicators", "600519", "rsi", "2024-01-01", 5
        )
        self.assertTrue(result.startswith("[SIMULATED DATA]"))

    def test_legitimate_payload_with_cached_marker_is_accepted(self):
        """真实数据里出现 "(cached)" 子串时不应被误判为伪造数据。

        WHY：旧实现靠字符串嗅探识别伪造数据，真实数据正文里只要出现
        "(cached)" 就会被丢弃。这里验证新实现不会再误伤。
        """
        payload = (
            "# Stock data for 600519 from 2024-01-01 to 2024-01-05\n"
            "Date,Open,High,Low,Close,Volume\n"
            "2024-01-02,1.0,1.1,0.9,1.05,100 (cached)\n"
        )
        original = interface.VENDOR_METHODS["get_indicators"]
        try:
            interface.VENDOR_METHODS["get_indicators"] = {
                "yfinance": lambda *args, **kwargs: payload
            }
            set_config({"allow_synthetic_data": False})
            # 降级链现在以 data_vendors 配置为白名单，显式指向被测实现
            with patch.object(interface, "get_vendor", return_value="yfinance"):
                result = interface.route_to_vendor(
                    "get_indicators", "600519", "rsi", "2024-01-01", 5
                )
        finally:
            interface.VENDOR_METHODS["get_indicators"] = original
            set_config({"allow_synthetic_data": False})

        self.assertEqual(result, payload)
        self.assertFalse(interface.is_error_result(result)[0])

    def test_synthetic_payload_type_is_detected(self):
        """cache_provider 的返回值必须带显式的合成数据标记。"""
        payload = cache_provider.get_cached_stock_data(
            "600519", "2024-01-01", "2024-01-05"
        )
        self.assertIsInstance(payload, cache_provider.SyntheticPayload)
        self.assertTrue(payload.is_synthetic)
        self.assertTrue(interface._is_synthetic_payload(payload))


if __name__ == "__main__":
    unittest.main()
