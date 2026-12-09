"""策略信号的基础数据结构和通用指标。"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field

import pandas as pd

from .panel import active_panel

# ---------------------------------------------------------------------------
# 共识强度与仓位门槛（集中定义，避免各处出现魔数）
# ---------------------------------------------------------------------------

#: 达到"满强度"所需的最小触发信号数量。
#: 少于该数量时共识强度按比例衰减，避免"仅 1 条规则触发 = 强度 100%"。
MIN_SIGNALS_FOR_FULL_STRENGTH = 3

#: 允许给出建议仓位的最小触发信号数量。
#: 单条规则信号不足以支撑仓位建议（15 个策略中多数互为子集）。
MIN_TRIGGERED_FOR_POSITION = 2

#: 净分超过该阈值即视为策略共识成立（与"偏多/偏空"判定一致）。
CONSENSUS_NET_THRESHOLD = 12

#: 实盘扫描与回测必须使用**同一个**行情窗口，
#: 否则"被验证的对象"与"被部署的对象"不是同一个策略。
#: tradingagents/services/backtest_engine.py 也引用此常量。
LIVE_SCAN_WINDOW_DAYS = 500


@dataclass
class StrategySignal:
    key: str
    name: str
    category: str
    triggered: bool
    direction: str  # bullish / bearish / neutral
    score: int
    summary: str
    reasons: list[str] = field(default_factory=list)
    metrics: dict = field(default_factory=dict)

    def to_dict(self) -> dict:
        return asdict(self)


def clamp(value: float, low: float = 0.0, high: float = 100.0) -> int:
    return int(max(low, min(high, round(value))))


def last(series: pd.Series, default: float = 0.0) -> float:
    """序列最后一个有效值。

    WHY 用 numpy 取值：``.iloc[-1]`` 每次要穿过 pandas 的索引层，回测里
    每根 bar 会调用几十次，是逐 bar 重建信号的主要开销（实测占比过半）。
    ``to_numpy()`` 对 float64 不复制底层数组，取值等价。
    """
    try:
        values = series.to_numpy()
        value = float(values[-1])
        return default if value != value else value
    except Exception:
        return default


def prev(series: pd.Series, offset: int = 1, default: float = 0.0) -> float:
    """序列倒数第 ``offset + 1`` 个值（offset=1 表示倒数第二个）。"""
    try:
        values = series.to_numpy()
        index = -1 - int(offset)
        if index < -len(values):
            return default
        value = float(values[index])
        return default if value != value else value
    except Exception:
        return default


def pct(a: float, b: float) -> float:
    return (a / b - 1) if b else 0.0


def ma(series: pd.Series, window: int) -> pd.Series:
    """简单移动平均。

    WHY 面板感知：这些指标都是因果的，"整段算一次再截断"与"对前缀单独算"
    逐点相等。面板模式下省掉每根 bar 一次的 rolling 计算（O(n²) → O(n)）。
    """
    panel = active_panel()
    if panel is not None:
        length = panel.match_series(series)
        if length is not None:
            return panel.ma(window).iloc[:length]
    return series.rolling(window, min_periods=1).mean()


def ema(series: pd.Series, span: int) -> pd.Series:
    """指数移动平均（adjust=False）。"""
    panel = active_panel()
    if panel is not None:
        length = panel.match_series(series)
        if length is not None:
            return panel.ema(span).iloc[:length]
    return series.ewm(span=span, adjust=False).mean()


def volume_ratio(df: pd.DataFrame, window: int = 5) -> float:
    """当日成交量 / 前 window 日均量。"""
    if "Volume" not in df.columns or len(df) < 2:
        return 1.0
    panel = active_panel()
    if panel is not None:
        length = panel.match_frame(df)
        if length is not None:
            base_value = panel.vol_prev_mean(window).iloc[:length].iloc[-1]
            if pd.isna(base_value):
                return 1.0
            base = float(base_value)
            return (float(df["Volume"].iloc[-1]) / base) if base > 0 else 1.0
    base = float(df["Volume"].iloc[-1 - window : -1].mean())
    return (float(df["Volume"].iloc[-1]) / base) if base > 0 else 1.0


def smma(series: pd.Series, window: int) -> pd.Series:
    """平滑移动平均，参数与 stockstats ``smma`` 完全一致。

    ``ewm(ignore_na=False, alpha=1/window, min_periods=0, adjust=True)``

    规则层与 LLM 工具层（stockstats）必须使用同一套平滑口径，否则同一份
    报告里会出现互相矛盾的 RSI / ATR 判定。
    """
    return series.ewm(
        ignore_na=False,
        alpha=1.0 / window,
        min_periods=0,
        adjust=True,
    ).mean()


def rsi_series(close: pd.Series, window: int = 14) -> pd.Series:
    """RSI，公式与 stockstats ``_rsi`` 逐点一致。

    注意 stockstats 的两处细节：``change.iloc[0] = 0``（首根不算涨跌），
    以及 ``smma`` 使用 ``adjust=True``。二者都会影响暖机期数值。
    """
    if len(close) < window + 1:
        return pd.Series([50.0] * len(close), index=close.index)
    panel = active_panel()
    if panel is not None:
        length = panel.match_series(close)
        if length is not None:
            return panel.rsi(window).iloc[:length]
    change = close.diff()
    change.iloc[0] = 0.0
    close_pm = (change + change.abs()) / 2
    close_nm = (-change + change.abs()) / 2
    p_ema = smma(close_pm, window)
    n_ema = smma(close_nm, window)
    rs = p_ema / n_ema
    values = 100 - (100 / (1.0 + rs))
    return pd.to_numeric(values, errors="coerce").fillna(50.0)


def rsi(close: pd.Series, window: int = 14) -> float:
    return last(rsi_series(close, window))


def macd_series(
    close: pd.Series,
    fast: int = 12,
    slow: int = 26,
    signal: int = 9,
) -> tuple[pd.Series, pd.Series]:
    """MACD 线与信号线（面板感知，供可调参数的策略使用）。"""
    panel = active_panel()
    if panel is not None:
        length = panel.match_series(close)
        if length is not None:
            line, sig = panel.macd(fast, slow, signal)
            return line.iloc[:length], sig.iloc[:length]
    macd_line = ema(close, fast) - ema(close, slow)
    return macd_line, ema(macd_line, signal)


def macd_values(close: pd.Series) -> tuple[float, float, float]:
    if len(close) < 35:
        return 0.0, 0.0, 0.0
    panel = active_panel()
    if panel is not None:
        length = panel.match_series(close)
        if length is not None:
            line, sig = panel.macd(12, 26, 9)
            line = line.iloc[:length]
            sig = sig.iloc[:length]
            return last(line), last(sig), last(line - sig)
    macd_line = ema(close, 12) - ema(close, 26)
    signal_line = ema(macd_line, 9)
    hist = macd_line - signal_line
    return last(macd_line), last(signal_line), last(hist)


def bollinger(
    close: pd.Series,
    window: int = 20,
    num_std: float = 2.0,
) -> tuple[float, float, float]:
    """布林带（中轨 / 上轨 / 下轨）。

    ``num_std`` 可调，供参数寻优使用；默认 2 倍标准差与历史行为一致。
    """
    if len(close) < window:
        value = last(close)
        return value, value, value
    panel = active_panel()
    if panel is not None:
        length = panel.match_series(close)
        if length is not None:
            mid, upper, lower = panel.boll(window, num_std)
            return (
                last(mid.iloc[:length]),
                last(upper.iloc[:length]),
                last(lower.iloc[:length]),
            )
    mid = close.rolling(window).mean()
    std = close.rolling(window).std()
    return (
        last(mid),
        last(mid + num_std * std),
        last(mid - num_std * std),
    )


def atr(df: pd.DataFrame, window: int = 14) -> float:
    """Wilder ATR（真实波幅的 RMA 平滑）。

    与 stockstats 的 ``atr_14`` 口径一致；此处此前使用简单平均，
    会让规则层的止损距离与 LLM 看到的 ATR 不一致。
    """
    if len(df) < 2:
        return 0.0
    panel = active_panel()
    if panel is not None:
        length = panel.match_frame(df)
        if length is not None:
            value = panel.atr(window).iloc[:length].iloc[-1]
            return float(value) if not pd.isna(value) else 0.0
    high = df["High"].astype(float)
    low = df["Low"].astype(float)
    close = df["Close"].astype(float)
    tr = pd.concat(
        [
            high - low,
            (high - close.shift()).abs(),
            (low - close.shift()).abs(),
        ],
        axis=1,
    ).max(axis=1)
    value = smma(tr, window).iloc[-1]
    return float(value) if not pd.isna(value) else 0.0


def bias(close: float, value: float) -> float:
    return pct(close, value)


def column_series(df: pd.DataFrame, name: str) -> pd.Series:
    """取某一列的 float 序列（面板感知：命中面板时返回切片视图，不复制数据）。

    WHY：逐 bar 重建信号时，``df["Close"].astype(float)`` 每次都会把整段
    前缀复制一份（O(n) 拷贝 / 每 bar），340 根 bar 就是 O(n²) 的内存搬运。
    面板已经把整段算好了，直接切片即可（``iloc[:n]`` 是视图，不复制）。
    """
    panel = active_panel()
    if panel is not None:
        length = panel.match_frame(df)
        if length is not None:
            source = panel.column(name)
            if source is not None:
                return source.iloc[:length]
    return df[name].astype(float)


def find_fractals(df: pd.DataFrame, window: int = 2) -> list[dict]:
    """识别顶/底分型（简化缠论）。

    WHY 面板增量：分型判定依赖 ``[i-window, i+window]`` 的极值。逐 bar 重建
    信号时若每次都重扫整段前缀，复杂度是 O(n²)——缠论/波浪因此成为整条链路
    上最慢的两个策略。面板按"前缀增量"维护分型：每个候选下标只判定一次，
    整体降到 O(n·window)，且与"对前缀重新扫描"逐点等价
    （见 ``tests/test_strategy_panel_parity.py`` 的逐前缀比对）。

    无面板时退回逐根扫描（每个候选在本次调用内只判一次）。
    """
    panel = active_panel()
    if panel is not None:
        length = panel.match_frame(df)
        if length is not None:
            return panel.fractals(length, window)

    points: list[dict] = []
    highs = df["High"].astype(float).tolist()
    lows = df["Low"].astype(float).tolist()
    dates = df["Date"].dt.strftime("%Y-%m-%d").tolist()
    n = len(df)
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


def build_swings(points: list[dict], min_gap: int = 4) -> list[dict]:
    """把分型合并成交替的笔/波段端点。"""
    swings: list[dict] = []
    for point in points:
        if not swings:
            swings.append(dict(point))
            continue
        previous = swings[-1]
        if point["type"] == previous["type"]:
            # 同向分型：保留更极端的那个
            if (point["type"] == "high" and point["price"] > previous["price"]) or (
                point["type"] == "low" and point["price"] < previous["price"]
            ):
                swings[-1] = dict(point)
            continue
        if point["index"] - previous["index"] >= min_gap:
            swings.append(dict(point))
    return swings
