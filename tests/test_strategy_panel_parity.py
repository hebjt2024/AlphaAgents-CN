"""指标面板等价性回归测试（不访问网络）。

WHY 需要这些用例
----------------
``tradingagents/strategies/panel.py`` 用"整段算一次再截断到前缀长度"
替代"逐 bar 重算滚动指标"，把回测信号构建从 O(n²) 降到 O(n)。这个优化
**只有在结果逐点相等时才安全**：一旦不等价，回测结论就会与线上扫描
脱节，而这类偏差非常难靠肉眼发现。

因此这里逐策略、逐参数、逐 bar 比对：
  * 面板模式 vs 原始模式（无面板）的单次调用结果；
  * 面板模式 vs 原始模式重建的整条信号序列。
一旦不等价，用例立即失败。
"""

from __future__ import annotations

import math
import unittest

import pandas as pd

from tradingagents.services.strategy_backtest import (
    STRATEGY_MAP,
    TUNABLE_STRATEGY_KEYS,
    _build_signal_series,
)
from tradingagents.strategies.classic import ALL_STRATEGIES
from tradingagents.strategies.panel import IndicatorPanel, use_panel

BARS = 260


def _frame(kind: str = "trend", rows: int = BARS) -> pd.DataFrame:
    """构造几种形态的合成日线（触发不同策略分支）。"""
    dates = pd.bdate_range("2023-01-02", periods=rows)
    closes: list[float] = []
    price = 20.0
    for index in range(rows):
        if kind == "trend":
            price *= 1 + 0.0012
        elif kind == "wave":
            price *= 1 + 0.02 * math.sin(index / 6.0) / 10.0
        elif kind == "down":
            price *= 0.999
        else:  # noisy
            price *= 1 + 0.01 * math.sin(index / 3.0) + 0.003 * ((index % 7) - 3)
        closes.append(round(price, 4))
    volumes = [1000 + (index % 11) * 220 for index in range(rows)]
    return pd.DataFrame(
        {
            "Date": dates,
            "Open": [c * 0.998 for c in closes],
            "High": [c * 1.012 for c in closes],
            "Low": [c * 0.988 for c in closes],
            "Close": closes,
            "Volume": volumes,
        }
    )


class PanelParityTests(unittest.TestCase):
    """面板模式必须与原始模式逐点一致。"""

    def _assert_same(self, func, frame, params=None):
        legacy = func(frame, params=params) if params is not None else func(frame)
        with use_panel(IndicatorPanel(frame)):
            fast = func(frame, params=params) if params is not None else func(frame)
        self.assertEqual(
            legacy.to_dict(),
            fast.to_dict(),
            f"策略 {func.__name__} 在面板模式下结果不一致",
        )

    def test_all_strategies_match_on_multiple_shapes(self):
        for kind in ("trend", "wave", "down", "noisy"):
            frame = _frame(kind)
            for strategy in ALL_STRATEGIES:
                with self.subTest(shape=kind, strategy=strategy.__name__):
                    self._assert_same(strategy, frame)

    def test_tunable_strategies_match_with_parameters(self):
        frame = _frame("wave")
        cases = {
            "ma_golden_cross": {"fast": 8, "slow": 20, "long": 60, "max_bias": 0.1},
            "macd_cross": {"fast": 8, "slow": 21, "signal": 12, "confirm_days": 3},
            "volume_breakout": {"lookback": 40, "volume_min": 1.2},
            "shrink_pullback": {"ma_short": 5, "ma_long": 30, "volume_max": 1.0},
            "rsi_reversal": {"window": 6, "oversold": 25},
            "boll_rebound": {"window": 30, "num_std": 1.5},
        }
        for key, params in cases.items():
            with self.subTest(strategy=key):
                self._assert_same(STRATEGY_MAP[key], frame, params=params)

    def test_signal_series_match_bar_by_bar(self):
        """整条信号序列（触发/方向/分数）必须逐 bar 相同。"""
        frame = _frame("wave")
        for key in ("ma_golden_cross", "macd_cross", "rsi_reversal", "bull_trend"):
            with self.subTest(strategy=key):
                fast_series, _ = _build_signal_series(
                    frame, key, 0, panel=IndicatorPanel(frame)
                )
                legacy_series = self._legacy_series(frame, key)
                self.assertEqual(len(fast_series), len(legacy_series))
                self.assertEqual(fast_series, legacy_series)

    def _legacy_series(self, frame: pd.DataFrame, key: str) -> list[dict]:
        """不使用面板重建信号序列（等价于优化前的实现）。"""
        func = STRATEGY_MAP[key]
        tunable = key in TUNABLE_STRATEGY_KEYS
        series: list[dict] = []
        for index in range(len(frame)):
            chunk = frame.iloc[: index + 1]
            signal = func(chunk, params=None) if tunable else func(chunk)
            series.append(
                {
                    "index": index,
                    "date": frame["Date"].iloc[index].strftime("%Y-%m-%d"),
                    "triggered": bool(signal.triggered),
                    "direction": signal.direction,
                    "score": signal.score,
                }
            )
        return series

    def test_missing_high_low_behaves_identically(self):
        """只提供收盘价（无 High/Low）的行情也不能因为面板而改变行为。"""
        frame = _frame("trend")[["Date", "Close", "Volume"]].copy()
        for key in ("rsi_reversal", "bull_trend"):
            with self.subTest(strategy=key):
                self._assert_same(STRATEGY_MAP[key], frame)

    def test_panel_caches_are_reused(self):
        """同一窗口的指标只算一次（缓存命中返回同一对象）。"""
        panel = IndicatorPanel(_frame("trend"))
        self.assertIs(panel.ma(5), panel.ma(5))
        self.assertIs(panel.ema(12), panel.ema(12))
        self.assertIs(panel.rsi(14), panel.rsi(14))


class FractalParityTests(unittest.TestCase):
    """向量化分型识别必须与逐根扫描的参考实现完全一致。"""

    @staticmethod
    def _reference_find_fractals(frame: pd.DataFrame, window: int = 2) -> list[dict]:
        """旧实现（逐根 Python 扫描）的参考版本。"""
        points: list[dict] = []
        highs = frame["High"].astype(float).tolist()
        lows = frame["Low"].astype(float).tolist()
        dates = frame["Date"].dt.strftime("%Y-%m-%d").tolist()
        n = len(frame)
        for i in range(window, n - window):
            left = highs[i - window : i]
            right = highs[i + 1 : i + 1 + window]
            if highs[i] >= max(left) and highs[i] >= max(right):
                points.append(
                    {"index": i, "date": dates[i], "price": highs[i], "type": "high"}
                )
                continue
            left_low = lows[i - window : i]
            right_low = lows[i + 1 : i + 1 + window]
            if lows[i] <= min(left_low) and lows[i] <= min(right_low):
                points.append(
                    {"index": i, "date": dates[i], "price": lows[i], "type": "low"}
                )
        return points

    def test_vectorized_matches_reference(self):
        from tradingagents.strategies.base import find_fractals

        for kind in ("wave", "noisy", "trend"):
            frame = _frame(kind)
            for window in (2, 3):
                with self.subTest(shape=kind, window=window):
                    self.assertEqual(
                        find_fractals(frame, window),
                        self._reference_find_fractals(frame, window),
                    )

    def test_incremental_fractals_match_prefix_scan(self):
        """增量分型维护必须与"对每个前缀重新扫描"逐点一致。"""
        from tradingagents.strategies.base import find_fractals

        frame = _frame("wave")
        with use_panel(IndicatorPanel(frame)):
            for length in range(12, len(frame) + 1, 7):
                chunk = frame.iloc[:length]
                self.assertEqual(
                    find_fractals(chunk, 2),
                    self._reference_find_fractals(chunk, 2),
                    f"前缀长度 {length} 的分型结果不一致",
                )

    def test_vectorized_matches_reference_with_panel(self):
        from tradingagents.strategies.base import find_fractals

        frame = _frame("wave")
        with use_panel(IndicatorPanel(frame)):
            fast = find_fractals(frame, 2)
        self.assertEqual(fast, self._reference_find_fractals(frame, 2))


class AccessorTests(unittest.TestCase):
    """``last`` / ``prev`` 改成 numpy 取值后，语义必须保持不变。"""

    def test_last_and_prev_values(self):
        from tradingagents.strategies.base import last, prev

        series = pd.Series([1.0, 2.0, 3.0], name="Close")
        self.assertEqual(last(series), 3.0)
        self.assertEqual(prev(series), 2.0)
        self.assertEqual(prev(series, 2), 1.0)

    def test_last_and_prev_defaults(self):
        from tradingagents.strategies.base import last, prev

        series = pd.Series([1.0, float("nan")], name="Close")
        self.assertEqual(last(series), 0.0)
        self.assertEqual(last(series, default=-1.0), -1.0)
        self.assertEqual(prev(series, 5), 0.0)
        self.assertEqual(prev(pd.Series(dtype=float), default=7.0), 7.0)


if __name__ == "__main__":
    unittest.main()
