"""标的上市/退市元数据与 PIT（point-in-time）校验。

WHY 需要这一层：
  - 回测最容易犯的“口径错误”不是成本模型，而是**样本选择**。如果只拿
    今天还在交易的股票回测过去，就天然排除了退市/长期停牌样本，收益会
    系统性偏高（生存者偏差）。
  - 单票回测也有时点问题：回测起点可能早于上市日，或标的在窗口内退市；
    此时“期末按最后价格清算”必须显式标注，不能伪装成正常卖出。
  - A 股没有稳定的免费历史 ST/名称序列，因此历史 ST 状态只能明确标注
    “不可得”，不能假装知道。

本模块只做三件事：
  1. 维护 ``market.db`` 里的 ``instrument_meta`` 表（上市日/退市日/来源）；
  2. 给出某个日期上的标的状态（上市/未上市/已退市）；
  3. 为回测生成可追溯的 PIT 告警。

数据来源：
  - ``ak.stock_individual_info_em``：当前股票的上市时间/简称；
  - ``ak.stock_info_sh_delist`` / ``ak.stock_info_sz_delist``：退市名单；
  - 本地行情首日：网络不可用时的降级推断（来源会标注 bars_inferred）。

网络开关：``TA_PIT_NETWORK=1`` 才允许回测路径自动拉取元数据；默认关闭，
避免测试/离线环境被外部接口拖慢。批量刷新请用 CLI/API 显式触发。
"""

from __future__ import annotations

import logging
import os
import sqlite3
import threading
from contextlib import contextmanager
from datetime import date, datetime
from typing import Any

from tradingagents.dataflows.ashare_rules import exchange_of, normalize_code
from tradingagents.storage.market_store import market_db_path

logger = logging.getLogger(__name__)

#: 元数据缓存有效期（天）。上市日/退市日变化不频繁。
META_TTL_DAYS = 7
#: 退市名单批量刷新间隔（小时）。
CATALOG_TTL_HOURS = 24

_SCHEMA_LOCK = threading.Lock()
_SCHEMA_READY: set[str] = set()
_CATALOG_LOCK = threading.Lock()

_SCHEMA = """
CREATE TABLE IF NOT EXISTS instrument_meta (
    ticker TEXT PRIMARY KEY,
    name TEXT,
    exchange TEXT,
    board TEXT,
    list_date TEXT,
    delist_date TEXT,
    is_st INTEGER NOT NULL DEFAULT 0,
    status TEXT NOT NULL DEFAULT 'unknown',
    source TEXT,
    updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_instrument_meta_list
    ON instrument_meta(list_date);
CREATE INDEX IF NOT EXISTS idx_instrument_meta_delist
    ON instrument_meta(delist_date);
CREATE TABLE IF NOT EXISTS instrument_meta_state (
    key TEXT PRIMARY KEY,
    value TEXT
);
"""


def _now_text() -> str:
    return datetime.now().isoformat(timespec="seconds")


def _parse_date(value: Any) -> str | None:
    """把交易所/接口里的日期统一成 ``YYYY-MM-DD``；无效值返回 ``None``。"""
    if value is None:
        return None
    if isinstance(value, datetime):
        return value.strftime("%Y-%m-%d")
    if isinstance(value, date):
        return value.isoformat()
    text = str(value).strip()
    if not text or text.lower() in {"nan", "none", "nat", "-", "--"}:
        return None
    for fmt in ("%Y-%m-%d", "%Y/%m/%d", "%Y%m%d"):
        try:
            return datetime.strptime(text[:10], fmt).strftime("%Y-%m-%d")
        except ValueError:
            continue
    try:
        import pandas as pd

        stamp = pd.Timestamp(text)
        if pd.isna(stamp):
            return None
        return stamp.strftime("%Y-%m-%d")
    except Exception:  # noqa: BLE001 - 日期解析失败不应中断调用方
        return None


def _today() -> str:
    return datetime.now().strftime("%Y-%m-%d")


@contextmanager
def _connect():
    path = market_db_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path, timeout=30)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=DELETE")
    conn.execute("PRAGMA synchronous=NORMAL")
    try:
        yield conn
        conn.commit()
    finally:
        conn.close()


def _ensure_schema() -> None:
    path = str(market_db_path())
    if path in _SCHEMA_READY:
        return
    with _SCHEMA_LOCK:
        if path in _SCHEMA_READY:
            return
        with _connect() as conn:
            conn.executescript(_SCHEMA)
        _SCHEMA_READY.add(path)


def _row_to_meta(row: sqlite3.Row | None) -> dict[str, Any]:
    if row is None:
        return {}
    return {
        "ticker": row["ticker"],
        "name": row["name"] or "",
        "exchange": row["exchange"] or "",
        "board": row["board"] or "",
        "list_date": row["list_date"] or "",
        "delist_date": row["delist_date"] or "",
        "is_st": bool(row["is_st"]),
        "status": row["status"] or "unknown",
        "source": row["source"] or "",
        "updated_at": row["updated_at"] or "",
    }


def get_instrument_meta(ticker: str) -> dict[str, Any]:
    """读取本地元数据；**不触发网络**。"""
    code = normalize_code(str(ticker or ""))
    if not code:
        return {}
    _ensure_schema()
    with _connect() as conn:
        row = conn.execute(
            "SELECT * FROM instrument_meta WHERE ticker = ?", (code,)
        ).fetchone()
    return _row_to_meta(row)


def upsert_instrument_meta(ticker_value: str, **fields: Any) -> dict[str, Any]:
    """写入/更新一只标的的元数据，返回更新后的行。

    第一个参数命名为 ``ticker_value``，是为了允许调用方直接传入包含
    ``ticker`` 键的字典（例如行情推断结果），避免 ``ticker`` 参数重复。
    """
    code = normalize_code(str(ticker_value or ""))
    if not code:
        return {}
    _ensure_schema()
    fields = dict(fields)
    fields.pop("ticker", None)
    current = get_instrument_meta(code)
    merged = {**current, **{key: value for key, value in fields.items() if value is not None}}
    merged["ticker"] = code
    merged.setdefault("name", "")
    merged.setdefault("exchange", exchange_of(code))
    merged.setdefault("board", "")
    merged["list_date"] = _parse_date(merged.get("list_date")) or ""
    merged["delist_date"] = _parse_date(merged.get("delist_date")) or ""
    merged["is_st"] = 1 if merged.get("is_st") else 0
    merged["status"] = _status_from_dates(
        merged["list_date"], merged["delist_date"]
    )
    merged["source"] = merged.get("source") or "manual"
    merged["updated_at"] = _now_text()
    with _connect() as conn:
        conn.execute(
            """
            INSERT INTO instrument_meta
                (ticker, name, exchange, board, list_date, delist_date,
                 is_st, status, source, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(ticker) DO UPDATE SET
                name=excluded.name,
                exchange=excluded.exchange,
                board=excluded.board,
                list_date=excluded.list_date,
                delist_date=excluded.delist_date,
                is_st=excluded.is_st,
                status=excluded.status,
                source=excluded.source,
                updated_at=excluded.updated_at
            """,
            (
                code,
                merged.get("name") or "",
                merged.get("exchange") or "",
                merged.get("board") or "",
                merged.get("list_date") or "",
                merged.get("delist_date") or "",
                merged.get("is_st") or 0,
                merged.get("status") or "unknown",
                merged.get("source") or "manual",
                merged.get("updated_at") or _now_text(),
            ),
        )
    return get_instrument_meta(code)


def _bulk_upsert(rows: list[dict[str, Any]], source: str) -> int:
    """批量写入元数据：一次读取已有行 + 一次 executemany。

    WHY：上市/退市名单动辄数千行，逐行调用 ``upsert_instrument_meta`` 会
    为每行打开两次 SQLite 连接（读一次、写一次），在 Windows 上足以把一次
    刷新拖到几分钟。这里把连接数压到常数。
    """
    by_code: dict[str, dict[str, Any]] = {}
    for row in rows:
        code = normalize_code(str(row.get("ticker") or ""))
        if code:
            by_code[code] = {**row, "ticker": code}
    if not by_code:
        return 0
    _ensure_schema()
    now = _now_text()
    with _connect() as conn:
        existing: dict[str, dict[str, Any]] = {}
        codes = list(by_code)
        for offset in range(0, len(codes), 800):
            chunk = codes[offset:offset + 800]
            placeholders = ",".join("?" for _ in chunk)
            for row in conn.execute(
                f"SELECT * FROM instrument_meta WHERE ticker IN ({placeholders})",
                chunk,
            ):
                existing[row["ticker"]] = _row_to_meta(row)
        records = []
        for code, row in by_code.items():
            current = existing.get(code, {})
            list_date = _parse_date(row.get("list_date")) or current.get("list_date") or ""
            delist_date = _parse_date(row.get("delist_date")) or current.get("delist_date") or ""
            name = str(row.get("name") or current.get("name") or "").strip()
            if "is_st" in row:
                is_st = 1 if row.get("is_st") else 0
            else:
                is_st = 1 if (current.get("is_st") or "ST" in name.upper()) else 0
            records.append(
                (
                    code,
                    name,
                    str(row.get("exchange") or current.get("exchange") or exchange_of(code)),
                    str(row.get("board") or current.get("board") or ""),
                    list_date,
                    delist_date,
                    is_st,
                    _status_from_dates(list_date, delist_date),
                    source,
                    now,
                )
            )
        conn.executemany(
            """
            INSERT INTO instrument_meta
                (ticker, name, exchange, board, list_date, delist_date,
                 is_st, status, source, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(ticker) DO UPDATE SET
                name=excluded.name,
                exchange=excluded.exchange,
                board=excluded.board,
                list_date=excluded.list_date,
                delist_date=excluded.delist_date,
                is_st=excluded.is_st,
                status=excluded.status,
                source=excluded.source,
                updated_at=excluded.updated_at
            """,
            records,
        )
    return len(records)


def _status_from_dates(list_date: str | None, delist_date: str | None) -> str:
    today = _today()
    if list_date and today < list_date:
        return "not_listed_yet"
    if delist_date and today >= delist_date:
        return "delisted"
    if list_date:
        return "listed"
    return "unknown"


def pit_network_enabled() -> bool:
    """回测路径是否允许自动联网补元数据；默认关闭。"""
    return os.getenv("TA_PIT_NETWORK", "0").strip().lower() in {
        "1",
        "true",
        "yes",
        "on",
    }


def _fetch_individual_meta(ticker: str) -> dict[str, Any]:
    """从 AkShare 拉取单只股票的简称/上市日期；失败返回 ``{}``。"""
    code = normalize_code(str(ticker or ""))
    if not code:
        return {}
    try:
        import akshare as ak
    except ImportError:  # pragma: no cover - 运行环境通常已安装
        return {}
    from tradingagents.dataflows.akshare_adapter import (
        AKSHARE_BASE_DELAY,
        AKSHARE_MAX_RETRIES,
        retry_with_backoff,
    )

    try:
        frame = retry_with_backoff(
            lambda: ak.stock_individual_info_em(symbol=code),
            max_retries=AKSHARE_MAX_RETRIES,
            base_delay=AKSHARE_BASE_DELAY,
        )
    except Exception as exc:  # noqa: BLE001 - 外部接口失败只降级
        logger.info("上市信息获取失败 %s: %s", code, exc)
        return {}
    if frame is None or getattr(frame, "empty", True):
        return {}
    if not {"item", "value"}.issubset(set(frame.columns)):
        return {}
    info: dict[str, Any] = {}
    for _, row in frame.iterrows():
        info[str(row["item"]).strip()] = row["value"]
    name = str(info.get("股票简称") or info.get("名称") or "").strip()
    list_date = _parse_date(info.get("上市时间"))
    return {
        "ticker": code,
        "name": name,
        "exchange": exchange_of(code),
        "list_date": list_date or "",
        "is_st": 1 if ("ST" in name.upper()) else 0,
        "source": "akshare_individual",
    }


def _infer_meta_from_bars(ticker: str) -> dict[str, Any]:
    """用本地行情首日推断上市日；明确标注这是推断值。"""
    from tradingagents.storage.market_store import covered_range

    code = normalize_code(str(ticker or ""))
    if not code:
        return {}
    covered = covered_range(code)
    if not covered:
        return {}
    first_date, last_date = covered
    return {
        "ticker": code,
        "exchange": exchange_of(code),
        "list_date": first_date,
        "source": "bars_inferred",
        "status": "listed",
        "notes": f"上市日由本地行情首日 {first_date} 推断，可能晚于真实上市日；最后行情 {last_date}",
    }


def refresh_instrument_meta(ticker: str, *, force: bool = False) -> dict[str, Any]:
    """刷新单只标的元数据；网络失败时回退到本地行情推断。"""
    code = normalize_code(str(ticker or ""))
    if not code:
        return {}
    current = get_instrument_meta(code)
    if current and not force:
        updated = current.get("updated_at") or ""
        if updated:
            try:
                age = datetime.now() - datetime.fromisoformat(updated)
                if age.days < META_TTL_DAYS and current.get("list_date"):
                    return current
            except ValueError:
                pass
    fetched = _fetch_individual_meta(code)
    if fetched:
        # 已退市标的不要被当前接口的“仍上市”信息覆盖。
        if current.get("delist_date"):
            fetched["delist_date"] = current["delist_date"]
            fetched["status"] = current.get("status") or "delisted"
        return upsert_instrument_meta(code, **fetched)
    # 不要把交易所/退市名单得来的权威元数据降级成“行情首日推断”。
    if current and (
        current.get("delist_date")
        or (
            current.get("source") in {"exchange_listing", "exchange_delist", "akshare_individual"}
            and current.get("list_date")
        )
    ):
        return current
    inferred = _infer_meta_from_bars(code)
    if inferred:
        return upsert_instrument_meta(code, **inferred)
    return current


def refresh_delisted_catalog(*, force: bool = False) -> dict[str, Any]:
    """批量刷新沪深退市名单，写入 ``instrument_meta``。

    返回 ``{success, count, skipped, warnings}``；任何单一交易所失败都不
    影响另一家。
    """
    _ensure_schema()
    with _CATALOG_LOCK:
        if not force:
            with _connect() as conn:
                row = conn.execute(
                    "SELECT value FROM instrument_meta_state WHERE key = 'delisted_catalog_at'"
                ).fetchone()
            if row and row["value"]:
                try:
                    age = datetime.now() - datetime.fromisoformat(row["value"])
                    if age.total_seconds() < CATALOG_TTL_HOURS * 3600:
                        return {
                            "success": True,
                            "count": 0,
                            "skipped": True,
                            "warnings": ["退市名单在缓存有效期内，未重复刷新"],
                        }
                except ValueError:
                    pass
        try:
            import akshare as ak
        except ImportError:
            return {
                "success": False,
                "count": 0,
                "skipped": False,
                "warnings": ["未安装 akshare，无法刷新退市名单"],
            }

        warnings: list[str] = []
        total = 0
        for source, loader in (
            ("sse_delist", lambda: ak.stock_info_sh_delist(symbol="全部")),
            ("szse_delist", lambda: ak.stock_info_sz_delist(symbol="终止上市公司")),
        ):
            try:
                frame = loader()
            except Exception as exc:  # noqa: BLE001
                warnings.append(f"{source} 刷新失败：{type(exc).__name__}")
                logger.warning("退市名单刷新失败 %s: %s", source, exc)
                continue
            if frame is None or getattr(frame, "empty", True):
                warnings.append(f"{source} 返回空表")
                continue
            count = _upsert_delist_frame(frame, source)
            total += count
        if total:
            with _connect() as conn:
                conn.execute(
                    "INSERT INTO instrument_meta_state(key, value) VALUES('delisted_catalog_at', ?) "
                    "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                    (_now_text(),),
                )
        return {
            "success": total > 0,
            "count": total,
            "skipped": False,
            "warnings": warnings,
        }


def _clean_code(value: Any) -> str:
    text = str(value if value is not None else "").strip()
    if text.endswith(".0"):
        text = text[:-2]
    return normalize_code(text)


def refresh_listing_catalog(*, force: bool = False) -> dict[str, Any]:
    """批量刷新沪深京**当前上市**名单与上市日期。

    数据来自交易所官网（不经过东方财富 push2），比逐只
    ``stock_individual_info_em`` 稳定得多，也不会被行情限流拖累。
    """
    _ensure_schema()
    with _CATALOG_LOCK:
        if not force:
            with _connect() as conn:
                row = conn.execute(
                    "SELECT value FROM instrument_meta_state WHERE key = 'listing_catalog_at'"
                ).fetchone()
            if row and row["value"]:
                try:
                    age = datetime.now() - datetime.fromisoformat(row["value"])
                    if age.total_seconds() < CATALOG_TTL_HOURS * 3600:
                        return {
                            "success": True,
                            "count": 0,
                            "skipped": True,
                            "warnings": ["上市名单在缓存有效期内，未重复刷新"],
                        }
                except ValueError:
                    pass
        try:
            import akshare as ak
        except ImportError:
            return {
                "success": False,
                "count": 0,
                "skipped": False,
                "warnings": ["未安装 akshare，无法刷新上市名单"],
            }

        warnings: list[str] = []
        total = 0
        loaders = (
            ("sse_main", lambda: ak.stock_info_sh_name_code(symbol="主板A股")),
            ("sse_star", lambda: ak.stock_info_sh_name_code(symbol="科创板")),
            ("szse_main", lambda: ak.stock_info_sz_name_code(symbol="A股列表")),
            ("bse", lambda: ak.stock_info_bj_name_code()),
        )
        for source, loader in loaders:
            try:
                frame = loader()
            except Exception as exc:  # noqa: BLE001
                warnings.append(f"{source} 刷新失败：{type(exc).__name__}")
                logger.warning("上市名单刷新失败 %s: %s", source, exc)
                continue
            if frame is None or getattr(frame, "empty", True):
                warnings.append(f"{source} 返回空表")
                continue
            total += _upsert_listing_frame(frame, source)
        if total:
            with _connect() as conn:
                conn.execute(
                    "INSERT INTO instrument_meta_state(key, value) VALUES('listing_catalog_at', ?) "
                    "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                    (_now_text(),),
                )
        return {
            "success": total > 0,
            "count": total,
            "skipped": False,
            "warnings": warnings,
        }


def _upsert_listing_frame(frame: Any, source: str) -> int:
    """解析沪深京上市名单，按列名/位置兜底。"""
    columns = [str(column) for column in getattr(frame, "columns", [])]

    def pick(*names: str) -> str | None:
        for name in names:
            if name in columns:
                return name
        return None

    code_col = pick("证券代码", "A股代码", "股票代码", "代码")
    name_col = pick("证券简称", "A股简称", "股票简称", "名称")
    list_col = pick("上市日期", "A股上市日期")
    rows: list[dict[str, Any]] = []
    for _, row in frame.iterrows():
        values = list(row)
        code = _clean_code(row[code_col] if code_col else values[0] if values else "")
        if not code:
            continue
        name = str(row[name_col]) if name_col else (str(values[1]) if len(values) > 1 else "")
        list_date = (
            _parse_date(row[list_col])
            if list_col
            else _parse_date(values[2] if len(values) > 2 else None)
        )
        rows.append(
            {
                "ticker": code,
                "name": name.strip(),
                "list_date": list_date or "",
                "is_st": 1 if "ST" in name.upper() else 0,
            }
        )
    return _bulk_upsert(rows, source)


def _upsert_delist_frame(frame: Any, source: str) -> int:
    """兼容沪/深两套列名，按位置兜底解析退市表。"""
    columns = [str(column) for column in getattr(frame, "columns", [])]

    def pick(*names: str) -> str | None:
        for name in names:
            if name in columns:
                return name
        return None

    code_col = pick("公司代码", "证券代码", "代码")
    name_col = pick("公司简称", "证券简称", "名称")
    list_col = pick("上市日期")
    delist_col = pick("终止上市日期", "暂停上市日期", "退市日期")
    rows: list[dict[str, Any]] = []
    for _, row in frame.iterrows():
        values = list(row)
        code = _clean_code(row[code_col] if code_col else values[0] if values else "")
        if not code:
            continue
        name = str(row[name_col]) if name_col else (str(values[1]) if len(values) > 1 else "")
        list_date = _parse_date(row[list_col]) if list_col else _parse_date(values[2] if len(values) > 2 else None)
        delist_date = _parse_date(row[delist_col]) if delist_col else _parse_date(values[3] if len(values) > 3 else None)
        rows.append(
            {
                "ticker": code,
                "name": name.strip(),
                "list_date": list_date or "",
                "delist_date": delist_date or "",
                "is_st": 1 if "ST" in name.upper() else 0,
            }
        )
    return _bulk_upsert(rows, source)


def _status_from_meta(code: str, meta: dict[str, Any], target: str) -> dict[str, Any]:
    """根据已读取的元数据计算某日状态（不访问数据库）。"""
    list_date = meta.get("list_date") or ""
    delist_date = meta.get("delist_date") or ""
    inferred = meta.get("source") == "bars_inferred"
    reasons: list[str] = []
    warnings: list[str] = []
    listed = True
    if list_date and target < list_date:
        if inferred:
            # 本地行情起点晚于查询日，不能据此断定“当时未上市”；宁可保留，
            # 否则会把只是本地数据覆盖不足的股票错误排除出 PIT 股票池。
            reasons.append("listing_date_unverified")
            warnings.append(
                "本地行情起点晚于查询日期，无法确认当时是否已上市；按可交易处理，需人工复核"
            )
        else:
            listed = False
            reasons.append("not_listed_yet")
    if delist_date and target >= delist_date:
        listed = False
        reasons.append("delisted")
    if not list_date:
        warnings.append("上市日期未知")
    if inferred:
        warnings.append("上市日期来自本地行情首日推断，可能晚于真实上市日")
    if meta.get("is_st"):
        warnings.append("当前名称为 ST/*ST；历史 ST 状态不可得")
    if not listed:
        status = "delisted" if "delisted" in reasons else "not_listed_yet"
    elif list_date:
        status = "listed"
    else:
        status = meta.get("status") or "unknown"
    return {
        "ticker": code,
        "name": meta.get("name") or "",
        "exchange": meta.get("exchange") or exchange_of(code),
        "list_date": list_date,
        "delist_date": delist_date,
        "status": status,
        "source": meta.get("source") or "",
        "on_date": target,
        "listed": listed,
        "reasons": reasons,
        "warnings": warnings,
    }


def get_instrument_metas(codes: list[str] | None = None) -> dict[str, dict[str, Any]]:
    """一次读取多只标的元数据（``codes=None`` 表示全部）。"""
    _ensure_schema()
    with _connect() as conn:
        rows: list[sqlite3.Row] = []
        if codes is None:
            rows = list(conn.execute("SELECT * FROM instrument_meta"))
        else:
            normalized = [normalize_code(str(code)) for code in codes]
            normalized = [code for code in normalized if code]
            for offset in range(0, len(normalized), 800):
                chunk = normalized[offset:offset + 800]
                placeholders = ",".join("?" for _ in chunk)
                rows.extend(
                    conn.execute(
                        f"SELECT * FROM instrument_meta WHERE ticker IN ({placeholders})",
                        chunk,
                    )
                )
    return {row["ticker"]: _row_to_meta(row) for row in rows}


def instrument_status(
    ticker: str, on_date: str | date | None = None, *, allow_network: bool = False
) -> dict[str, Any]:
    """返回某只标的在指定日期的 PIT 状态。"""
    code = normalize_code(str(ticker or ""))
    if not code:
        return {
            "ticker": str(ticker or ""),
            "listed": False,
            "status": "invalid",
            "reasons": ["invalid_ticker"],
            "warnings": ["不是可识别的 A 股代码"],
        }
    meta = get_instrument_meta(code)
    if not meta and allow_network:
        meta = refresh_instrument_meta(code)
    if not meta:
        # 没有元数据时用本地行情首日降级。
        meta = _infer_meta_from_bars(code)
        if meta:
            meta = upsert_instrument_meta(code, **meta)
    target = _parse_date(on_date) or _today()
    return _status_from_meta(code, meta, target)


def audit_backtest_sample(
    ticker: str,
    start_date: str | date | None,
    end_date: str | date | None,
    *,
    frame: Any | None = None,
    stock_name: str = "",
    allow_network: bool = False,
) -> dict[str, Any]:
    """为一次回测生成 PIT 口径说明与告警。

    不抛异常：元数据不可用时返回带 ``warnings`` 的保守结果。
    """
    code = normalize_code(str(ticker or ""))
    start = _parse_date(start_date) or ""
    end = _parse_date(end_date) or ""
    meta = get_instrument_meta(code) if code else {}
    if code and not meta and allow_network:
        meta = refresh_instrument_meta(code)
    if code and not meta:
        inferred = _infer_meta_from_bars(code)
        if inferred:
            meta = upsert_instrument_meta(code, **inferred)
    list_date = meta.get("list_date") or ""
    delist_date = meta.get("delist_date") or ""
    warnings: list[str] = []
    data_start = ""
    data_end = ""
    if frame is not None and len(frame):
        try:
            dates = list(frame["Date"])
            data_start = _parse_date(dates[0]) or ""
            data_end = _parse_date(dates[-1]) or ""
        except Exception:  # noqa: BLE001
            pass
    listed_at_start = True
    listed_at_end = True
    delisted_during_window = False
    inferred = meta.get("source") == "bars_inferred"
    if list_date and start and start < list_date:
        if inferred:
            warnings.append(
                f"本地行情起点 {list_date} 晚于回测起点 {start}；"
                "无法确认当时是否已上市，样本可能缺少早期数据"
            )
        else:
            listed_at_start = False
            warnings.append(
                f"回测起点 {start} 早于上市日 {list_date}；样本实际从上市日开始"
            )
    if delist_date and end and end >= delist_date and (not start or start < delist_date):
        delisted_during_window = True
        listed_at_end = False
        warnings.append(
            f"回测期内退市（{delist_date}）；期末清算按最后可得价格，"
            "退市整理期/停牌期间可能无法真实成交"
        )
    elif delist_date and start and start >= delist_date:
        listed_at_start = False
        listed_at_end = False
        warnings.append(f"回测起点前已退市（{delist_date}），行情不可用")
    if data_start and start and data_start > start:
        # 仅在偏差超过 5 个自然日时提示，避免周末/节假日噪音。
        if (datetime.strptime(data_start, "%Y-%m-%d") - datetime.strptime(start, "%Y-%m-%d")).days > 5:
            warnings.append(
                f"行情起点 {data_start} 晚于回测起点 {start}（上市/停牌/数据缺失）"
            )
    if data_end and end and data_end < end:
        gap_days = (datetime.strptime(end, "%Y-%m-%d") - datetime.strptime(data_end, "%Y-%m-%d")).days
        if gap_days > 10:
            warnings.append(
                f"行情终点 {data_end} 早于回测终点 {end}（退市/停牌/数据缺失）"
            )
    current_name = stock_name or meta.get("name") or ""
    if "ST" in current_name.upper():
        warnings.append("当前为 ST/*ST；历史 ST 状态不可得，涨跌停与流动性口径可能偏乐观")
    warnings.append(
        "单票回测存在生存者偏差：标的是当前可选择/可获取数据的股票；"
        "结论不应外推到退市或不可交易样本"
    )
    if meta.get("source") == "bars_inferred":
        warnings.append("上市日由本地行情首日推断，真实上市日可能更早")
    return {
        "ticker": code or str(ticker or ""),
        "list_date": list_date,
        "delist_date": delist_date,
        "source": meta.get("source") or "unavailable",
        "status": meta.get("status") or "unknown",
        "listed_at_start": listed_at_start,
        "listed_at_end": listed_at_end,
        "delisted_during_window": delisted_during_window,
        "data_start": data_start,
        "data_end": data_end,
        "survivorship_bias": True,
        "universe_pit": False,
        "historical_st_available": False,
        "warnings": warnings,
    }


def pit_universe(
    on_date: str | date | None = None,
    tickers: list[str] | None = None,
    *,
    allow_network: bool = False,
) -> dict[str, Any]:
    """返回某日期上可交易的标的清单（供未来多标的/选股回测使用）。

    当前系统的策略回测是单票的；这个函数先把“按日期过滤”的口径固定下来，
    避免以后做组合回测时又用今天的股票池回测历史。
    """
    target = _parse_date(on_date) or _today()
    codes: list[str] = []
    if tickers:
        codes = [normalize_code(str(item)) for item in tickers]
        codes = [code for code in codes if code]
    else:
        # 默认只看本地有行情的标的：既避免把 5000+ 条上市名单一次性返回给
        # API，也确保返回的清单是“可回测”的。需要任意标的时显式传 tickers。
        from tradingagents.storage.market_store import list_market_symbols

        codes = list(dict.fromkeys(
            str(item["ticker"]) for item in list_market_symbols()
        ))
    meta_map = get_instrument_metas(codes if tickers else None)
    items = []
    for code in codes:
        meta = meta_map.get(code)
        if meta:
            items.append(_status_from_meta(code, meta, target))
        else:
            items.append(
                instrument_status(code, target, allow_network=allow_network)
            )
    listed = [item for item in items if item["listed"]]
    return {
        "date": target,
        "count": len(listed),
        "total": len(items),
        "items": items,
        "warnings": [] if items else ["没有可检查的标的"],
    }
