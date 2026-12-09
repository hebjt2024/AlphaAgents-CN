"""指标面板：一次算完全部因果指标，逐 bar 复用。

WHY 需要这一层
--------------
回测逐 bar 重建策略信号时，旧实现每根 bar 都对"前缀"重算一遍
rolling / ewm / RSI / ATR。340 根 bar × 15 个策略 = 上万次 pandas 滚动
计算，整体是 O(n²)（实测单策略 220ms，全量寻优十几秒）。

关键性质：**这些指标都是因果的**（第 j 个值只依赖 j 之前的数据），因此

    "整段算一次，再截断到前缀长度"  ==  "对前缀单独算一遍"

两者逐点相等。于是可以把昂贵的滚动计算从"每 bar 一次"降到"每帧一次"，
而策略逻辑、评分、理由一个字都不用改——底层的 ``ma/ema/rsi/boll/atr``
在检测到面板时会改从面板取数。

等价性由 ``tests/test_strategy_panel_parity.py`` 逐策略、逐参数、逐 bar
比对（面板模式 vs 原始模式）保证：一旦不等价，测试立即失败。

线程安全
--------
面板通过 ``ContextVar`` 绑定：每个线程有自己的上下文，线程池里的
并发分析互不干扰。
"""

from __future__ import annotations

import contextvars
from collections.abc import Iterator
from contextlib import contextmanager

import pandas as pd

_ACTIVE_PANEL: contextvars.ContextVar[IndicatorPanel | None] = (
    contextvars.ContextVar("ta_indicator_panel", default=None)
)


def active_panel() -> IndicatorPanel | None:
    """返回当前上下文绑定的指标面板（没有则为 None）。"""
    return _ACTIVE_PANEL.get()


@contextmanager
def use_panel(panel: IndicatorPanel | None) -> Iterator[None]:
    """在代码块内启用指标面板。"""
    token = _ACTIVE_PANEL.set(panel)
    try:
        yield
    finally:
        _ACTIVE_PANEL.reset(token)


class _FractalTracker:
    """增量维护"前缀分型"。

    WHY 需要增量：分型判定依赖 ``[i-w, i+w]`` 的极值。回测逐 bar 重建信号时，
    若每次都从头扫一遍前缀，复杂度是 O(n²)——缠论/波浪两个策略因此成为
    整条链路上最慢的部分。

    关键性质：前缀每增长一根 bar，**只有**新出现的候选下标需要判定
    （下标 i 的右侧窗口在 bar i+w 出现时才完整），其余候选的判定结果不会变。
    于是每个候选只需判定一次，整体降到 O(n·w)。

    语义与"对前缀重新扫描"完全一致（见 ``tests/test_strategy_panel_parity.py``
    里逐前缀比对的参考实现）。
    """

    def __init__(
        self,
        highs,
        lows,
        dates,
        window: int,
    ) -> None:
        self.highs = highs
        self.lows = lows
        self.dates = dates
        self.window = int(window)
        self.points: list[dict] = []
        self.next_index = int(window)
        self.computed_length = 0

    def _classify(self, index: int) -> dict | None:
        window = self.window
        highs = self.highs
        lows = self.lows
        left_high = float(highs[index - window : index].max())
        right_high = float(highs[index + 1 : index + window + 1].max())
        if highs[index] >= left_high and highs[index] >= right_high:
            return {
                "index": index,
                "date": str(self.dates[index]),
                "price": float(highs[index]),
                "type": "high",
            }
        left_low = float(lows[index - window : index].min())
        right_low = float(lows[index + 1 : index + window + 1].min())
        if lows[index] <= left_low and lows[index] <= right_low:
            return {
                "index": index,
                "date": str(self.dates[index]),
                "price": float(lows[index]),
                "type": "low",
            }
        return None

    def fractals_upto(self, length: int) -> list[dict]:
        """返回前缀长度 ``length`` 时的分型列表。"""
        window = self.window
        if length < self.computed_length:
            # 长度回退（少见）：重建，保证与"重新扫描前缀"一致
            self.points = []
            self.next_index = window
            self.computed_length = 0
        target = length - window
        while self.next_index < target:
            index = self.next_index
            self.next_index += 1
            point = self._classify(index)
            if point is not None:
                self.points.append(point)
        self.computed_length = max(self.computed_length, length)
        return list(self.points)


class IndicatorPanel:
    """一段行情的指标面板：所有需要的因果指标只算一次。"""

    def __init__(self, frame: pd.DataFrame) -> None:
        self.frame = frame
        self.close = frame["Close"].astype(float)
        self._close_values = self.close.to_numpy()
        # High/Low 可能缺失（例如只提供收盘价的合成行情）：面板不能因此
        # 构造失败——缺失列的行为交给真正用到它的指标（atr）去抛错，
        # 与原始实现保持一致。
        self._has_high_low = "High" in frame.columns and "Low" in frame.columns
        if self._has_high_low:
            self.high = frame["High"].astype(float)
            self.low = frame["Low"].astype(float)
        else:
            self.high = pd.Series(float("nan"), index=frame.index)
            self.low = pd.Series(float("nan"), index=frame.index)
        self.open = (
            frame["Open"].astype(float) if "Open" in frame.columns else None
        )
        self.volume = (
            frame["Volume"].astype(float) if "Volume" in frame.columns else None
        )
        # 预格式化日期：逐 bar 重建信号时 ``df["Date"].dt.strftime`` 每次都要
        # 重新格式化整段前缀（O(n) 拷贝），这里一次算好、切片复用。
        self.date_text = (
            frame["Date"].dt.strftime("%Y-%m-%d")
            if "Date" in frame.columns
            else None
        )
        self._ma: dict[int, pd.Series] = {}
        self._ema: dict[int, pd.Series] = {}
        self._rsi: dict[int, pd.Series] = {}
        self._boll: dict[tuple[int, float], tuple[pd.Series, pd.Series, pd.Series]] = {}
        self._atr: dict[int, pd.Series] = {}
        self._vol_prev: dict[int, pd.Series] = {}
        self._macd: dict[tuple[int, int, int], tuple[pd.Series, pd.Series]] = {}
        self._fractal_trackers: dict[int, _FractalTracker] = {}

    # ------------------------------------------------------------------
    # 指标（全部因果，可安全截断）
    # ------------------------------------------------------------------
    def ma(self, window: int) -> pd.Series:
        """简单移动平均（min_periods=1，与 ``strategies.base.ma`` 同口径）。"""
        cached = self._ma.get(window)
        if cached is None:
            cached = self.close.rolling(window, min_periods=1).mean()
            self._ma[window] = cached
        return cached

    def ema(self, span: int) -> pd.Series:
        """指数移动平均（adjust=False，与 ``strategies.base.ema`` 同口径）。"""
        cached = self._ema.get(span)
        if cached is None:
            cached = self.close.ewm(span=span, adjust=False).mean()
            self._ema[span] = cached
        return cached

    def rsi(self, window: int) -> pd.Series:
        """RSI 序列（与 ``strategies.base.rsi_series`` 同口径）。"""
        cached = self._rsi.get(window)
        if cached is None:
            change = self.close.diff()
            change.iloc[0] = 0.0
            close_pm = (change + change.abs()) / 2
            close_nm = (-change + change.abs()) / 2
            p_ema = close_pm.ewm(
                ignore_na=False, alpha=1.0 / window, min_periods=0, adjust=True
            ).mean()
            n_ema = close_nm.ewm(
                ignore_na=False, alpha=1.0 / window, min_periods=0, adjust=True
            ).mean()
            rs = p_ema / n_ema
            values = 100 - (100 / (1.0 + rs))
            cached = pd.to_numeric(values, errors="coerce").fillna(50.0)
            self._rsi[window] = cached
        return cached

    def boll(
        self, window: int, num_std: float
    ) -> tuple[pd.Series, pd.Series, pd.Series]:
        """布林带（中轨/上轨/下轨），与 ``strategies.base.bollinger`` 同口径。"""
        key = (window, float(num_std))
        cached = self._boll.get(key)
        if cached is None:
            mid = self.close.rolling(window).mean()
            std = self.close.rolling(window).std()
            cached = (mid, mid + num_std * std, mid - num_std * std)
            self._boll[key] = cached
        return cached

    def atr(self, window: int) -> pd.Series:
        """Wilder ATR 序列（与 ``strategies.base.atr`` 同口径）。"""
        cached = self._atr.get(window)
        if cached is None:
            if not self._has_high_low:
                # 与原始实现一致：缺 High/Low 时直接抛 KeyError，
                # 而不是悄悄返回 0。
                raise KeyError("High")
            prev_close = self.close.shift(1)
            true_range = pd.concat(
                [
                    self.high - self.low,
                    (self.high - prev_close).abs(),
                    (self.low - prev_close).abs(),
                ],
                axis=1,
            ).max(axis=1)
            true_range = true_range.fillna(self.high - self.low)
            cached = true_range.ewm(
                ignore_na=False,
                alpha=1.0 / window,
                min_periods=0,
                adjust=True,
            ).mean()
            self._atr[window] = cached
        return cached

    def vol_prev_mean(self, window: int) -> pd.Series:
        """当日之前 window 根 bar 的成交量均值。

        与 ``strategies.base.volume_ratio`` 的切片口径一致：
        ``iloc[-1-window:-1].mean()`` 在第 i 根 bar 上等于
        ``rolling(window, min_periods=1).mean()`` 在第 i-1 根 bar 上的值。
        """
        cached = self._vol_prev.get(window)
        if cached is None:
            if self.volume is None:
                cached = pd.Series(float("nan"), index=self.close.index)
            else:
                cached = self.volume.rolling(window, min_periods=1).mean().shift(1)
            self._vol_prev[window] = cached
        return cached

    def macd(
        self, fast: int, slow: int, signal: int
    ) -> tuple[pd.Series, pd.Series]:
        """MACD 线与信号线（与 ``ema(fast) - ema(slow)`` / ``ema(line, signal)`` 同口径）。"""
        key = (int(fast), int(slow), int(signal))
        cached = self._macd.get(key)
        if cached is None:
            line = self.ema(fast) - self.ema(slow)
            sig = line.ewm(span=signal, adjust=False).mean()
            cached = (line, sig)
            self._macd[key] = cached
        return cached

    # ------------------------------------------------------------------
    # 取列（面板内的原始列，切片后不复制数据）
    # ------------------------------------------------------------------
    def column(self, name: str) -> pd.Series | None:
        """返回面板内该列的 float 序列（不存在则 None）。"""
        return {
            "Close": self.close,
            "Open": self.open,
            "High": self.high,
            "Low": self.low,
            "Volume": self.volume,
        }.get(name)

    # ------------------------------------------------------------------
    # 分型（增量维护）
    # ------------------------------------------------------------------
    def fractals(self, length: int, window: int) -> list[dict]:
        """返回"前缀长度 ``length``"下的分型列表（增量维护，与逐根扫描等价）。"""
        if self.date_text is None or not self._has_high_low:
            return []
        tracker = self._fractal_trackers.get(int(window))
        if tracker is None:
            tracker = _FractalTracker(
                self.high.to_numpy(),
                self.low.to_numpy(),
                self.date_text.to_numpy(),
                int(window),
            )
            self._fractal_trackers[int(window)] = tracker
        return tracker.fractals_upto(int(length))

    # ------------------------------------------------------------------
    # 匹配：判断传入的序列/数据框是不是本面板的"前缀"
    # ------------------------------------------------------------------
    def match_series(self, series: object) -> int | None:
        """若 ``series`` 是本面板收盘序列的前缀，返回其长度；否则 None。"""
        try:
            length = len(series)  # type: ignore[arg-type]
        except TypeError:
            return None
        if length <= 0 or length > len(self.close):
            return None
        if getattr(series, "name", None) != "Close":
            return None
        try:
            values = series.to_numpy()  # type: ignore[attr-defined]
            if float(values[0]) != float(self._close_values[0]):
                return None
            if float(values[-1]) != float(self._close_values[length - 1]):
                return None
        except Exception:
            return None
        return length

    def match_frame(self, frame: object) -> int | None:
        """若 ``frame`` 是本面板行情的前缀，返回其长度；否则 None。"""
        try:
            length = len(frame)  # type: ignore[arg-type]
        except TypeError:
            return None
        if length <= 0 or length > len(self.frame):
            return None
        if "Close" not in getattr(frame, "columns", []):  # type: ignore[operator]
            return None
        try:
            values = frame["Close"].to_numpy()  # type: ignore[index]
            if float(values[0]) != float(self._close_values[0]):
                return None
            if float(values[-1]) != float(self._close_values[length - 1]):
                return None
        except Exception:
            return None
        return length


__all__ = ["IndicatorPanel", "active_panel", "use_panel"]
