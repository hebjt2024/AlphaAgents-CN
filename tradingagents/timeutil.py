"""A 股口径的日期时间工具（Asia/Shanghai）。

WHY 需要单独一层：交易时段判断、交易日校验、"今天是否已收盘"、缓存键都
必须使用**中国市场时间**。宿主机（尤其是容器）默认可能是 UTC——16:00 UTC
已经是北京时间次日，会把当天误判成"未来日期"，或让盘中告警在真实交易时段
之外静默失效。Docker 里虽然设置了 ``TZ``，但本机/自建部署不一定。

所有交易相关代码应使用 ``now_cn`` / ``today_cn``，而不是裸
``datetime.now()`` / ``date.today()``。
"""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone

try:  # Python 3.9+
    from zoneinfo import ZoneInfo

    CN_TZ = ZoneInfo("Asia/Shanghai")
except Exception:  # pragma: no cover - 缺少 tzdata 时退化为固定 +08:00
    CN_TZ = timezone(timedelta(hours=8), name="Asia/Shanghai")


def now_cn() -> datetime:
    """当前中国市场时间（带时区）。"""
    return datetime.now(CN_TZ)


def today_cn() -> date:
    """当前中国市场日期。"""
    return now_cn().date()


def today_cn_str() -> str:
    """当前中国市场日期（``YYYY-MM-DD``）。"""
    return today_cn().isoformat()


def as_cn(dt: datetime) -> datetime:
    """把 naive 时间视为中国市场时间，aware 时间转换到中国市场时间。"""
    if dt.tzinfo is None:
        return dt.replace(tzinfo=CN_TZ)
    return dt.astimezone(CN_TZ)


__all__ = ["CN_TZ", "now_cn", "today_cn", "today_cn_str", "as_cn"]
