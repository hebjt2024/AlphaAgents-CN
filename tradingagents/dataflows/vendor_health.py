"""数据源健康度：限流熔断与冷却。

WHY 需要这一层
--------------
东方财富（AkShare 背后的实际数据源）是按 **IP** 限流的。一旦触发，官方口径是
"等 5 分钟，反复触发可能要 40 分钟以上；等待期间不要重复调用，否则会延长限流"。

但本系统之前的做法恰好相反：每次取数都会连续重试 3 次（指数退避），4 个分析师
又会并行调用同一批接口 —— 于是一次限流会被放大成十几次请求，反过来延长封禁。

本模块提供一个**进程内的熔断器**：某个"数据源 + 数据项"被判定为限流后，
在冷却期内直接跳过，不再发起任何请求；冷却结束自动恢复（半开）。

设计取舍
--------
1. **按 (vendor, method) 隔离**：push2 被限流不代表 push2his 也被限流，
   按数据项隔离可以少误伤可用接口。
2. **进程内**：WebUI / 定时任务都在同一进程内跑分析，进程内状态已能覆盖。
   跨进程共享需要落库，属于后续优化，不在本模块范围内。
3. **不吞异常**：这里只决定"要不要跳过"，具体失败信息仍由路由层拼装。
"""

from __future__ import annotations

import logging
import os
import threading
import time
from typing import Any

logger = logging.getLogger(__name__)


def _env_float(name: str, default: float) -> float:
    raw = os.getenv(name)
    if raw is None or not str(raw).strip():
        return default
    try:
        value = float(str(raw).strip())
    except (TypeError, ValueError):
        return default
    return value if value >= 0 else default


def _env_bool(name: str, default: bool) -> bool:
    raw = os.getenv(name)
    if raw is None:
        return default
    return str(raw).strip().lower() in ("1", "true", "yes", "on")


#: 限流冷却时间（秒）。与东方财富官方提示的"约 5 分钟"对齐。
RATE_LIMIT_COOLDOWN = _env_float("DATA_VENDOR_COOLDOWN_SECONDS", 300.0)

#: 请求超时冷却时间（秒）。超时多为瞬时网络问题，短冷却即可。
TIMEOUT_COOLDOWN = _env_float("DATA_VENDOR_TIMEOUT_COOLDOWN_SECONDS", 60.0)

#: 其它硬错误冷却时间（秒）。
ERROR_COOLDOWN = _env_float("DATA_VENDOR_ERROR_COOLDOWN_SECONDS", 60.0)

#: 总开关：环境变量 DATA_VENDOR_BREAKER=0 可关闭熔断（排障时用）。
BREAKER_ENABLED = _env_bool("DATA_VENDOR_BREAKER", True)


#: 按域名分组的熔断映射（同域名的接口共享 IP 限流桶；不同域名互不误伤）。
_METHOD_DOMAIN: dict[tuple[str, str], str] = {
    ("akshare", "get_spot_snapshot"): "em_push2",
    ("akshare", "get_capital_flow"): "em_push2",
    ("akshare", "get_screener"): "em_push2",
    ("akshare", "get_stock_data"): "em_push2his",
    ("akshare", "get_indicators"): "em_push2his",
    ("akshare", "get_intraday_bars"): "em_push2his",
    ("akshare", "get_dragon_tiger"): "em_datacenter",
    ("akshare", "get_northbound_flow"): "em_datacenter",
    ("akshare", "get_insider_transactions"): "em_datacenter",
    ("akshare", "get_announcements"): "em_datacenter",
    ("akshare", "get_research_consensus"): "em_datacenter",
    ("akshare", "get_shareholders"): "em_datacenter",
    ("akshare", "get_news"): "em_news",
    ("eastmoney_direct", "get_capital_flow"): "em_push2his",
    ("eastmoney_direct", "get_dragon_tiger"): "em_datacenter",
}

#: 进程内健康度累计统计（供 /metrics 与可观测性使用）。
_stats_total: dict[str, int] = {
    "rate_limited": 0,
    "timeout": 0,
    "vendor_error": 0,
    "success": 0,
    "skipped_cooldown": 0,
}

#: 半开探针正在进行中的 key，防止冷却到期瞬间 thundering herd 并发冲击。
_half_open_probing: set[tuple[str, str]] = set()


class _VendorState:
    """单个 (vendor, method) 的熔断状态。"""

    __slots__ = ("until", "reason", "failures")

    def __init__(self) -> None:
        self.until: float = 0.0
        self.reason: str = ""
        self.failures: int = 0


_states: dict[tuple[str, str], _VendorState] = {}
_lock = threading.Lock()


def _key(vendor: str, method: str | None) -> tuple[str, str]:
    return (str(vendor or ""), str(method or ""))


def _domain_key(vendor: str, method: str | None) -> tuple[str, str] | None:
    domain = _METHOD_DOMAIN.get((str(vendor or ""), str(method or "")))
    if not domain:
        return None
    return (str(vendor or ""), f"__domain__:{domain}")


def _cooldown_for(reason: str) -> float:
    if reason == "rate_limited":
        return RATE_LIMIT_COOLDOWN
    if reason == "timeout":
        return TIMEOUT_COOLDOWN
    return ERROR_COOLDOWN


def is_available(vendor: str, method: str | None = None) -> bool:
    """当前是否允许调用该数据源（冷却期内返回 False）。"""
    if not BREAKER_ENABLED:
        return True
    key = _key(vendor, method)
    dkey = _domain_key(vendor, method)
    now = time.time()
    with _lock:
        for check_key in (key, dkey):
            if check_key is None:
                continue
            state = _states.get(check_key)
            if state is None:
                continue
            if state.until <= now:
                # 冷却结束：允许单探针进入半开恢复，阻止并发惊群
                if check_key in _half_open_probing:
                    _stats_total["skipped_cooldown"] += 1
                    return False
                _states.pop(check_key, None)
                _half_open_probing.add(check_key)
                continue
            _stats_total["skipped_cooldown"] += 1
            return False
        return True


def cooldown_remaining(vendor: str, method: str | None = None) -> float:
    """剩余冷却秒数（未熔断返回 0）。"""
    key = _key(vendor, method)
    dkey = _domain_key(vendor, method)
    now = time.time()
    remaining = 0.0
    with _lock:
        for check_key in (key, dkey):
            if check_key is None:
                continue
            state = _states.get(check_key)
            if state is not None and state.until > now:
                remaining = max(remaining, state.until - now)
    return round(remaining, 1)


def mark_failure(vendor: str, method: str | None, reason: str) -> float:
    """记录一次失败，并按原因开启冷却。

    返回本次采用的冷却秒数（0 表示未开启冷却）。
    """
    if not BREAKER_ENABLED:
        return 0.0
    cooldown = _cooldown_for(reason)
    if cooldown <= 0:
        return 0.0
    key = _key(vendor, method)
    dkey = _domain_key(vendor, method)
    now = time.time()
    with _lock:
        _half_open_probing.discard(key)
        if dkey is not None:
            _half_open_probing.discard(dkey)
        stat_key = reason if reason in _stats_total else "vendor_error"
        _stats_total[stat_key] = _stats_total.get(stat_key, 0) + 1

        state = _states.get(key) or _VendorState()
        # 已有更长冷却时不要缩短
        if state.until > now:
            return round(state.until - now, 1)
        state.failures += 1
        state.until = now + cooldown
        state.reason = reason
        _states[key] = state
        failures = state.failures

        # 限流按域名联动：同域名其它接口一并进入冷却，避免继续请求延长封禁
        if reason == "rate_limited" and dkey is not None:
            dstate = _states.get(dkey) or _VendorState()
            if dstate.until <= now:
                dstate.failures += 1
                dstate.until = now + cooldown
                dstate.reason = reason
                _states[dkey] = dstate
    # 预期内的限流用 INFO：这不是故障，只是需要等待。
    # 真正"整条链路都失败"才由路由层打 WARNING。
    if reason == "rate_limited":
        logger.info(
            "数据源 %s(%s) 触发限流，冷却 %.0fs 内跳过（第 %d 次）",
            vendor,
            method or "-",
            cooldown,
            failures,
        )
    else:
        logger.info(
            "数据源 %s(%s) 失败（%s），冷却 %.0fs 内跳过",
            vendor,
            method or "-",
            reason,
            cooldown,
        )
    return cooldown


def mark_success(vendor: str, method: str | None = None) -> None:
    """记录一次成功，清除该数据项及所属域名的熔断状态。"""
    key = _key(vendor, method)
    dkey = _domain_key(vendor, method)
    with _lock:
        _states.pop(key, None)
        _half_open_probing.discard(key)
        if dkey is not None:
            _states.pop(dkey, None)
            _half_open_probing.discard(dkey)
        _stats_total["success"] = _stats_total.get("success", 0) + 1


def reset() -> None:
    """清空全部熔断状态（测试用）。"""
    with _lock:
        _states.clear()
        _half_open_probing.clear()


def stats() -> dict[str, Any]:
    """返回熔断与调用统计，供 Prometheus /metrics 与健康检查展示。"""
    now = time.time()
    with _lock:
        active = sum(
            1
            for (vendor, method), state in _states.items()
            if state.until > now and not method.startswith("__domain__:")
        )
        active_domains = sum(
            1
            for (vendor, method), state in _states.items()
            if state.until > now and method.startswith("__domain__:")
        )
        return {
            "active_breakers": active,
            "active_domain_breakers": active_domains,
            "totals": dict(_stats_total),
        }


def snapshot() -> dict[str, dict[str, Any]]:
    """返回当前熔断快照，供健康检查/接口展示。"""
    now = time.time()
    with _lock:
        return {
            f"{vendor}::{method or '-'}": {
                "remaining": round(max(0.0, state.until - now), 1),
                "reason": state.reason,
                "failures": state.failures,
            }
            for (vendor, method), state in _states.items()
            if state.until > now
        }


__all__ = [
    "BREAKER_ENABLED",
    "RATE_LIMIT_COOLDOWN",
    "TIMEOUT_COOLDOWN",
    "ERROR_COOLDOWN",
    "cooldown_remaining",
    "is_available",
    "mark_failure",
    "mark_success",
    "reset",
    "snapshot",
    "stats",
]
