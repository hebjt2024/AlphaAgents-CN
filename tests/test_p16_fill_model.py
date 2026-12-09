"""P16：撮合模型细化（部分成交 / 涨跌停排队 / 停牌复牌成交假设）。

覆盖的成交模型
--------------
* **流动性上限**：单笔订单最多占用当日成交量的 ``volume_participation``
  （默认 10%）。超出部分不是"买不到"，而是**排队**，在后续交易日继续尝试。
* **封板排队**：涨停/跌停时按 ``limit_queue_ratio``（默认 5%）给量——你在
  队尾，能拿到的远少于普通下单；设为 0 则退回"完全买不到"的旧行为。
* **停牌复牌**：缺口内不产生任何成交；复牌当日的跳空止损按复牌开盘价成交，
  且当日成交量（通常含积压委托）仍受流动性上限约束。
* 所有"没成交"与"只成交一部分"都必须被记录（notes / trades），不能静默吞掉。
"""

from __future__ import annotations

import unittest
from datetime import date, timedelta

import pandas as pd

from tradingagents.services.backtest_engine import (
    ExecutionRules,
    simulate_trades,
)


def _row(
    day: date, o: float, h: float, low: float, c: float, volume: float = 100
) -> dict:
    return {
        "Date": pd.Timestamp(day),
        "Open": o,
        "High": h,
        "Low": low,
        "Close": c,
        "Volume": volume,
    }


def _frame(rows: list[dict]) -> pd.DataFrame:
    return pd.DataFrame(rows)


def _lot_capacity(volume: float, ratio: float) -> int:
    """按模型算出某日的可成交股数上限（整手）。"""
    return (int(volume * 100 * ratio) // 100) * 100


class PartialFillTests(unittest.TestCase):
    """流动性上限：订单大于当日可成交量时只能部分成交。"""

    def test_large_order_is_partially_filled_and_queued(self):
        start = date(2025, 1, 1)
        rows = [
            _row(start, 10.0, 10.1, 9.9, 10.0),
            _row(start + timedelta(days=1), 10.0, 10.1, 9.9, 10.0),
            _row(start + timedelta(days=2), 10.0, 10.1, 9.9, 10.0),
            _row(start + timedelta(days=3), 10.0, 10.1, 9.9, 10.0),
        ]
        frame = _frame(rows)
        rules = ExecutionRules(risk_per_trade=0.0, max_position_pct=1.0)
        result = simulate_trades(
            frame,
            [1, 1, 0, 0],
            ticker="600519",
            initial_cash=1_000_000.0,
            rules=rules,
        )

        capacity = _lot_capacity(100, rules.volume_participation)
        self.assertGreater(capacity, 0)
        # 真实成交（不含期末清算）都不超过当日可成交量上限
        live_trades = [t for t in result.trades if not t.get("forced_liquidation")]
        self.assertTrue(live_trades)
        for trade in live_trades:
            self.assertLessEqual(trade["shares"], capacity)
        # 计划买入远大于当日可成交量 → 实际只拿到上限那部分
        self.assertLess(live_trades[0]["shares"], 50_000)
        # 超出的部分进入排队，必须有明确记录
        self.assertTrue(
            any("排队" in note for note in result.notes),
            f"部分成交必须记录排队情况：{result.notes}",
        )

    def test_participation_disabled_keeps_unlimited_fills(self):
        """participation=0 → 不限制成交（旧行为回归保护）。"""
        start = date(2025, 1, 1)
        rows = [
            _row(start, 10.0, 10.1, 9.9, 10.0),
            _row(start + timedelta(days=1), 10.0, 10.1, 9.9, 10.0),
        ]
        frame = _frame(rows)
        rules = ExecutionRules(
            risk_per_trade=0.0, max_position_pct=1.0, volume_participation=0.0
        )
        result = simulate_trades(
            frame,
            [1, 1],
            ticker="600519",
            initial_cash=1_000_000.0,
            rules=rules,
        )
        self.assertEqual(result.trade_count, 1)
        # 1,000,000 元 / 10 元 ≈ 99,900 股（整手）
        self.assertGreater(result.trades[0]["shares"], 90_000)
        self.assertEqual(result.fill_model["volume_participation"], 0.0)

    def test_queued_order_is_cancelled_when_signal_disappears(self):
        start = date(2025, 1, 1)
        rows = [
            _row(start, 10.0, 10.1, 9.9, 10.0),
            _row(start + timedelta(days=1), 10.0, 10.1, 9.9, 10.0),
            _row(start + timedelta(days=2), 10.0, 10.1, 9.9, 10.0),
        ]
        frame = _frame(rows)
        rules = ExecutionRules(risk_per_trade=0.0, max_position_pct=1.0)
        result = simulate_trades(
            frame,
            [1, 0, 0],
            ticker="600519",
            initial_cash=1_000_000.0,
            rules=rules,
        )
        self.assertTrue(
            any("撤销排队买单" in note for note in result.notes),
            f"信号消失必须撤销排队买单：{result.notes}",
        )

    def test_queued_order_expires_after_max_queue_days(self):
        start = date(2025, 1, 1)
        rows = [
            _row(start, 10.0, 10.1, 9.9, 10.0)
            for _ in range(8)
        ]
        frame = _frame(rows)
        rules = ExecutionRules(
            risk_per_trade=0.0, max_position_pct=1.0, max_queue_days=1
        )
        result = simulate_trades(
            frame,
            [1, 1, 1, 1, 1, 1, 1, 0],
            ticker="600519",
            initial_cash=1_000_000.0,
            rules=rules,
        )
        self.assertTrue(
            any("撤销剩余" in note for note in result.notes),
            f"排队超过 max_queue_days 必须撤销：{result.notes}",
        )


class ResumptionFillTests(unittest.TestCase):
    """停牌复牌：缺口内不成交，复牌跳空按开盘价成交。"""

    def test_gap_stop_fills_at_resumption_open(self):
        start = date(2025, 1, 1)
        rows = [
            _row(start, 10.0, 10.1, 9.9, 10.0, volume=100000),
            _row(start + timedelta(days=1), 10.0, 10.1, 9.9, 10.0, volume=100000),
            _row(start + timedelta(days=2), 10.0, 10.1, 9.9, 10.0, volume=100000),
            # 停牌 5 天后复牌，直接跳空到 8.5（跌破止损）
            _row(start + timedelta(days=8), 8.5, 8.6, 8.4, 8.5, volume=100000),
        ]
        frame = _frame(rows)
        result = simulate_trades(
            frame,
            [1, 1, 1, 1],
            ticker="600519",
            initial_cash=1_000_000.0,
            rules=ExecutionRules(risk_per_trade=0.0, max_position_pct=1.0),
        )
        self.assertGreaterEqual(result.trade_count, 1)
        trade = result.trades[0]
        # 跳空穿越止损 → 按复牌开盘价成交（不是止损价）
        self.assertAlmostEqual(trade["exit_price"], 8.5 * (1 - 0.001), places=3)
        self.assertEqual(trade["exit_reason"], "止损")


if __name__ == "__main__":
    unittest.main()

# pytest 标记：纳入口径回归流水线（``pytest -m regression``）
try:  # pragma: no cover - pytest 不在时退化为普通 unittest
    import pytest

    pytestmark = pytest.mark.regression
except ImportError:  # pragma: no cover
    pass
