"""分析数据溯源：记录"这次分析到底用了哪些数据源、哪个日期、多少条"。

WHY 需要
--------
报告里的"引用来源"是 LLM 自己写的文本，无法验证它是否真的来自本次取到的
数据。这里把**工具调用**与**行情取数**记录下来，形成一条可核对的链路：

    报告结论 → 用到的数据源 → 数据日期 → 条数 → 是否成功

这样"这个数字是哪来的""这份数据是什么时候的"有确定答案，而不是靠模型自述。

并发说明
--------
采集器是**进程级**的（模块级列表 + 锁），不是 ContextVar：并行分析师在
工作线程里执行工具，ContextVar 不会自动传播到新线程。当前分析任务全局
串行（``ANALYSIS_LOCK``），因此不会出现两次分析互相污染。
"""

from __future__ import annotations

import re
import threading
from typing import Any

_LOCK = threading.Lock()
_ENTRIES: list[dict[str, Any]] = []
_RUNNING = False

#: 输出文本里的日期（用于推断数据日期）
_DATE_RE = re.compile(r"\d{4}-\d{2}-\d{2}")


def start_run() -> None:
    """开始一次分析的溯源采集（清空上一轮）。"""
    global _RUNNING
    with _LOCK:
        _ENTRIES.clear()
        _RUNNING = True


def stop_run() -> list[dict[str, Any]]:
    """结束采集并返回本轮记录。"""
    global _RUNNING
    with _LOCK:
        _RUNNING = False
        return list(_ENTRIES)


def is_running() -> bool:
    with _LOCK:
        return _RUNNING


def record(
    source: str,
    *,
    detail: str = "",
    data_date: str = "",
    rows: int | None = None,
    status: str = "ok",
) -> None:
    """记录一条数据来源。"""
    with _LOCK:
        if not _RUNNING:
            return
        _ENTRIES.append(
            {
                "source": source,
                "detail": detail,
                "data_date": data_date,
                "rows": rows,
                "status": status,
            }
        )


def _infer_rows(text: str) -> int | None:
    """粗略估计返回内容的条数（CSV 行 / 文本行）。"""
    if not text:
        return None
    lines = [line for line in text.splitlines() if line.strip()]
    if not lines:
        return None
    body = [line for line in lines if not line.startswith("#")]
    if not body:
        return None
    # 第一行通常是表头
    return max(0, len(body) - 1) if len(body) > 1 else len(body)


def _infer_date(text: str) -> str:
    """推断数据日期（排除抓取时间戳头部与未来预测日期，取不晚于今天的最新日期）。"""
    if not text:
        return ""
    from tradingagents.timeutil import today_cn

    today_iso = today_cn().isoformat()
    filtered_lines = [
        line
        for line in text.splitlines()
        if not line.lstrip().startswith("# Data retrieved on:")
        and "数据来源：Tavily" not in line
    ]
    dates = _DATE_RE.findall("\n".join(filtered_lines))
    if not dates:
        return ""
    not_future = [d for d in dates if d <= today_iso]
    return max(not_future) if not_future else max(dates)


def record_tool_call(name: str, args: dict[str, Any], result: Any) -> None:
    """记录一次工具调用（工具名、关键参数、数据日期、条数、状态）。"""
    if not is_running():
        return
    text = result if isinstance(result, str) else str(result)
    detail = ""
    for key in ("ticker", "symbol", "code", "curr_date", "start_date", "end_date"):
        value = args.get(key)
        if value:
            detail = f"{key}={value}"
            break
    rows = _infer_rows(text)
    status = "ok"
    head = text.strip()[:260]
    lowered = head.lower()
    if not head:
        status = "empty"
    elif any(
        marker in head
        for marker in (
            "未获取到 ",
            "获取失败",
            "暂时不可用",
            "工具执行失败",
            "预取失败",
            "预取超时",
            "接口不可用",
        )
    ) or lowered.startswith("error"):
        status = "error"
    elif any(
        marker in lowered
        for marker in ("no data", "not found", "no news", "no macro news", "暂无", "不可用", "[不适用]")
    ):
        status = "empty"
    record(
        name,
        detail=detail,
        data_date=_infer_date(text),
        rows=rows,
        status=status,
    )


def snapshot() -> list[dict[str, Any]]:
    with _LOCK:
        return list(_ENTRIES)


def render_markdown(entries: list[dict[str, Any]] | None = None) -> str:
    """渲染成报告里的"数据来源"小节。"""
    items = entries if entries is not None else snapshot()
    if not items:
        return ""
    lines = [
        "### 数据来源（本次分析实际取数）",
        "",
        "| 数据源 | 对象 | 数据日期 | 条数 | 状态 |",
        "|---|---|---|---|---|",
    ]
    for item in items:
        lines.append(
            "| {source} | {detail} | {date} | {rows} | {status} |".format(
                source=item.get("source", ""),
                detail=item.get("detail", "") or "-",
                date=item.get("data_date", "") or "-",
                rows="-" if item.get("rows") is None else item.get("rows"),
                status=item.get("status", "ok"),
            )
        )
    lines.append("")
    return "\n".join(lines)


__all__ = [
    "start_run",
    "stop_run",
    "is_running",
    "record",
    "record_tool_call",
    "snapshot",
    "render_markdown",
]
