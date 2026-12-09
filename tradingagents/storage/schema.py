"""存储层建表去重：每个数据库路径只执行一次 schema 初始化。

WHY：各 ``_init_*`` 原本在每次读写前都执行 ``CREATE TABLE IF NOT EXISTS`` +
``PRAGMA table_info``。在 SQLite DELETE 日志模式下，这些 DDL 会反复争抢写锁，
而鉴权/任务轮询/自选股列表等路径每请求都会触发。路径键保证测试切换
``TA_DB_PATH`` 时仍能正确初始化新库。
"""

from __future__ import annotations

import threading
from collections.abc import Callable
from functools import wraps
from typing import Any


def once_per_db(func: Callable[..., Any]) -> Callable[..., Any]:
    """把无参的 schema 初始化函数包装成"每个 DB 路径只执行一次"。"""
    initialized: set[str] = set()
    lock = threading.Lock()

    @wraps(func)
    def wrapper(*args: Any, **kwargs: Any) -> Any:
        from .report_store import db_path

        key = str(db_path())
        if key in initialized:
            return None
        with lock:
            if key in initialized:
                return None
            result = func(*args, **kwargs)
            initialized.add(key)
            return result

    return wrapper


__all__ = ["once_per_db"]
