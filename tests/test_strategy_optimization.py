"""策略参数寻优 / Walk-forward 测试（不访问网络）。"""

import math
import unittest
from unittest.mock import patch

import pandas as pd

from tradingagents.services.strategy_backtest import (
    optimize_strategy,
    walk_forward_strategy,
)
from tradingagents.strategies.classic import (
    ALL_STRATEGIES,
    TUNABLE_DEFAULT_PARAMS,
    TUNABLE_STRATEGY_KEYS,
    validate_strategy_params,
)

STRATEGY_MAP = {func.__name__: func for func in ALL_STRATEGIES}


def make_frame(rows: int = 320) -> pd.DataFrame:
    """带周期波动的上涨行情，保证均线/RSI 类策略会周期性触发。"""
    dates = pd.date_range("2024-01-01", periods=rows, freq="D")
    closes = []
    price = 10.0
    for i in range(rows):
        price *= 1 + 0.0015 + 0.02 * math.sin(i / 6.0) / 10.0
        closes.append(price)
    return pd.DataFrame(
        {
            "Date": dates,
            "Open": [c * 0.998 for c in closes],
            "High": [c * 1.01 for c in closes],
            "Low": [c * 0.99 for c in closes],
            "Close": closes,
            "Volume": [1000 + (i % 11) * 220 for i in range(rows)],
        }
    )


class ParameterizedStrategyTests(unittest.TestCase):
    def test_default_params_preserve_behavior(self):
        """不传参数与显式传默认参数必须得到同一个信号。"""
        frame = make_frame()
        for key in TUNABLE_STRATEGY_KEYS:
            func = STRATEGY_MAP[key]
            plain = func(frame).to_dict()
            explicit = func(frame, params=dict(TUNABLE_DEFAULT_PARAMS[key])).to_dict()
            self.assertEqual(plain, explicit, f"{key} 默认参数行为发生变化")

    def test_unknown_param_is_rejected(self):
        frame = make_frame()
        for key in TUNABLE_STRATEGY_KEYS:
            with self.assertRaises(ValueError):
                STRATEGY_MAP[key](frame, params={"not_a_param": 1})

    def test_default_params_are_valid(self):
        for key in TUNABLE_STRATEGY_KEYS:
            self.assertTrue(
                validate_strategy_params(key, TUNABLE_DEFAULT_PARAMS[key]),
                f"{key} 默认参数未通过校验",
            )


class OptimizeStrategyTests(unittest.TestCase):
    def test_optimize_returns_best_and_baseline(self):
        frame = make_frame()
        with patch(
            "tradingagents.services.backtest._load_prices",
            return_value=frame,
        ):
            result = optimize_strategy("600519", "ma_golden_cross", "2025-01-01")

        self.assertTrue(result["success"])
        self.assertEqual(result["strategy"]["key"], "ma_golden_cross")
        self.assertGreater(result["candidate_count"], 1)
        self.assertIn("best", result)
        self.assertIn("baseline", result)
        self.assertTrue(result["baseline"]["is_default"])
        self.assertTrue(
            validate_strategy_params("ma_golden_cross", result["best"]["params"])
        )
        self.assertEqual(
            result["selection_basis"], f"in_sample_forward_{result['horizon']}d"
        )
        for item in (result["best"], result["baseline"]):
            for section in ("in_sample", "out_of_sample"):
                self.assertIn("effective_count", item[section])
                self.assertIn("sample_insufficient", item[section])
            self.assertLessEqual(item["p_value_adjusted"], 1.0)

    def test_custom_grid_only_varies_given_keys(self):
        frame = make_frame()
        with patch(
            "tradingagents.services.backtest._load_prices",
            return_value=frame,
        ):
            result = optimize_strategy(
                "600519",
                "ma_golden_cross",
                "2025-01-01",
                param_grid={"fast": [5, 8]},
            )
        self.assertEqual(result["candidate_count"], 2)
        self.assertTrue(result["baseline"]["is_default"])

    def test_rejects_untunable_strategy(self):
        with self.assertRaises(ValueError):
            optimize_strategy("600519", "bull_trend")

    def test_rejects_unknown_param_name(self):
        with self.assertRaises(ValueError):
            optimize_strategy(
                "600519",
                "ma_golden_cross",
                param_grid={"nope": [1, 2]},
            )

    def test_rejects_oversized_grid(self):
        with self.assertRaises(ValueError):
            optimize_strategy(
                "600519",
                "volume_breakout",
                param_grid={
                    "lookback": list(range(2, 22)),
                    "volume_min": [1 + i / 10 for i in range(20)],
                },
            )

class WalkForwardTests(unittest.TestCase):
    def test_walk_forward_builds_rolling_windows(self):
        frame = make_frame()
        with patch(
            "tradingagents.services.backtest._load_prices",
            return_value=frame,
        ):
            result = walk_forward_strategy(
                "600519",
                "ma_golden_cross",
                "2025-01-01",
                train_bars=120,
                test_bars=40,
            )

        self.assertTrue(result["success"])
        self.assertGreaterEqual(result["window_count"], 2)
        self.assertEqual(len(result["windows"]), result["window_count"])
        defaults = TUNABLE_DEFAULT_PARAMS["ma_golden_cross"]
        for window in result["windows"]:
            self.assertEqual(set(window["selected_params"]), set(defaults))
            self.assertIn("train", window)
            self.assertIn("test", window)
            self.assertIn("out_of_sample", window)
        self.assertEqual(set(result["recommended_params"]), set(defaults))
        self.assertIn("param_stability", result)
        self.assertIn("aggregate_out_of_sample", result)
        self.assertIn("equity", result)
        self.assertIn("warnings", result)

    def test_walk_forward_rejects_insufficient_history(self):
        frame = make_frame(rows=150)
        with patch(
            "tradingagents.services.backtest._load_prices",
            return_value=frame,
        ):
            with self.assertRaises(ValueError):
                walk_forward_strategy(
                    "600519",
                    "ma_golden_cross",
                    "2025-01-01",
                    train_bars=120,
                    test_bars=40,
                )


if __name__ == "__main__":
    unittest.main()
