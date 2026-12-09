"""性能护栏：防止"逐 bar 重算"这类 O(n²) 回退悄悄回来。

WHY 需要护栏
------------
策略信号曾按"每根 bar 对前缀重算一遍滚动指标"实现，340 根 bar 就要上万次
pandas 滚动计算（单策略 ~220ms，全量寻优十几秒）。后来改成"整段算一次再
截断"（``strategies/panel.py``），快了 10 倍。

但这类性能回退**不会让任何功能测试变红**：结果依然正确，只是慢了 10 倍。
因此这里加一条宽松的时间预算——阈值远高于当前实测值（本地约 1.1s，阈值 8s），
既能容忍 CI 机器的 2~3 倍差异，又能在 O(n²) 回退时（本地 >11s）立刻失败。
"""

from __future__ import annotations

import time
import unittest
from unittest.mock import patch

import numpy as np
import pandas as pd

from tradingagents.services.strategy_backtest import (
    optimize_strategy,
    run_strategy_backtest,
    walk_forward_strategy,
)

#: 时间预算（秒）。当前实测：回测 ~0.6s / 寻优 ~1.1s / 滚动验证 ~1.1s。
BUDGET_SECONDS = {
    "backtest": 5.0,
    "optimize": 8.0,
    "walk_forward": 8.0,
}


def _frame(rows: int = 340) -> pd.DataFrame:
    rng = np.random.default_rng(42)
    close = 20 * np.cumprod(1 + rng.normal(0.0004, 0.018, rows))
    return pd.DataFrame(
        {
            "Date": pd.bdate_range("2024-01-01", periods=rows),
            "Open": close * 0.998,
            "High": close * 1.012,
            "Low": close * 0.988,
            "Close": close,
            "Volume": rng.integers(1_000_000, 10_000_000, rows),
        }
    )


class PerformanceGuardTests(unittest.TestCase):
    def _timed(self, func, *args, **kwargs) -> float:
        started = time.perf_counter()
        func(*args, **kwargs)
        return time.perf_counter() - started

    def test_backtest_within_budget(self):
        frame = _frame()
        with patch(
            "tradingagents.services.backtest._load_prices",
            return_value=frame,
        ):
            elapsed = self._timed(run_strategy_backtest, "600519", "2025-01-01")
        self.assertLess(elapsed, BUDGET_SECONDS["backtest"], f"回测耗时 {elapsed:.1f}s")

    def test_optimize_within_budget(self):
        frame = _frame()
        with patch(
            "tradingagents.services.backtest._load_prices",
            return_value=frame,
        ):
            elapsed = self._timed(
                optimize_strategy, "600519", "ma_golden_cross", "2025-01-01"
            )
        self.assertLess(
            elapsed, BUDGET_SECONDS["optimize"], f"参数寻优耗时 {elapsed:.1f}s"
        )

    def test_walk_forward_within_budget(self):
        frame = _frame()
        with patch(
            "tradingagents.services.backtest._load_prices",
            return_value=frame,
        ):
            elapsed = self._timed(
                walk_forward_strategy, "600519", "ma_golden_cross", "2025-01-01"
            )
        self.assertLess(
            elapsed, BUDGET_SECONDS["walk_forward"], f"滚动验证耗时 {elapsed:.1f}s"
        )


if __name__ == "__main__":
    unittest.main()
