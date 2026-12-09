"""按 key 的进程内单飞（single-flight）锁。

WHY：全市场快照、名称表、历史行情等缓存都是"先查后取"，并行分析师会
同时看到 miss，然后各自发起同一份慢请求（全市场快照内部还会翻页几十次）。
这里给每个 key 一把锁：第一个调用者取数，其余调用者在锁上等待并复用结果，
而不是重复打数据源——重复请求正是触发东方财富 IP 限流的主要原因。

锁泄漏风险：``_locks`` 会随 key 增长；对行情 key（ticker/日期/复权）而言
数量有界，和进程内缓存同量级。需要更严格的回收时可在空闲时清理。
"""

from __future__ import annotations

import threading
from collections.abc import Iterator
from contextlib import contextmanager


class SingleFlight:
    """按 key 串行化的锁表。"""

    def __init__(self) -> None:
        self._guard = threading.Lock()
        self._locks: dict[object, threading.Lock] = {}

    def lock_for(self, key: object) -> threading.Lock:
        with self._guard:
            lock = self._locks.get(key)
            if lock is None:
                lock = threading.Lock()
                self._locks[key] = lock
            return lock

    @contextmanager
    def key(self, key: object) -> Iterator[None]:
        lock = self.lock_for(key)
        with lock:
            yield


#: 历史行情/指标缓存共用的一把单飞锁表。
HISTORY_FLIGHTS = SingleFlight()

__all__ = ["SingleFlight", "HISTORY_FLIGHTS"]
