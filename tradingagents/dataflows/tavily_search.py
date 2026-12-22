"""Tavily 联网搜索适配器。

用于补充新闻、公告、政策与事件信息。API Key 从环境变量读取：
  - TAVILY_API_KEY
  - TAVILY_API_KEYS（兼容参考项目的复数写法）
"""

from __future__ import annotations

import os
import re
from datetime import date, datetime

import requests

TAVILY_API_URL = "https://api.tavily.com/search"
_SESSION = requests.Session()
_DATE_RE = re.compile(r"(\d{4}-\d{2}-\d{2})")


def _api_key() -> str:
    return (
        os.getenv("TAVILY_API_KEY", "").strip()
        or os.getenv("TAVILY_API_KEYS", "").strip()
    )


def _parse_pub_date(value: object) -> date | None:
    if not value:
        return None
    text = str(value).strip()
    match = _DATE_RE.search(text)
    if match:
        try:
            return date.fromisoformat(match.group(1))
        except ValueError:
            return None
    for fmt in ("%a, %d %b %Y %H:%M:%S %Z", "%a, %d %b %Y %H:%M:%S %z", "%Y/%m/%d"):
        try:
            return datetime.strptime(text, fmt).date()
        except ValueError:
            continue
    return None


def tavily_search(
    query: str,
    max_results: int = 5,
    search_depth: str = "basic",
    topic: str = "general",
    days: int | None = None,
    curr_date: str | None = None,
) -> str:
    """调用 Tavily 搜索并返回 Markdown 结果。

    历史分析传入 ``curr_date`` 时，严格过滤发布日期晚于 ``curr_date`` 的结果，
    并跳过未提供发布日期的实时摘要，避免将未来信息注入历史时点。
    """
    key = _api_key()
    if not key:
        raise RuntimeError(
            "未配置 TAVILY_API_KEY，无法使用联网搜索。请在 .env 中设置 "
            "TAVILY_API_KEY（或 TAVILY_API_KEYS）。"
        )

    from tradingagents.timeutil import now_cn, today_cn

    cutoff: date | None = None
    is_historical = False
    if curr_date:
        try:
            cutoff = date.fromisoformat(str(curr_date)[:10])
            is_historical = cutoff < today_cn()
        except ValueError:
            cutoff = None

    payload = {
        "api_key": key,
        "query": query,
        "search_depth": search_depth,
        "max_results": max(1, min(int(max_results), 20)),
        "include_answer": not is_historical,
        "topic": topic,
    }
    # Tavily 的 days 参数相对当前系统时间生效，历史分析日不能用 days 限制
    if days and topic == "news" and not is_historical:
        payload["days"] = max(1, min(int(days), 30))

    response = requests.post(TAVILY_API_URL, json=payload, timeout=25)
    response.raise_for_status()
    data = response.json()

    lines = [f"## 联网搜索：{query}", ""]
    answer = (data.get("answer") or "").strip() if not is_historical else ""
    if answer:
        lines.extend([f"**摘要**：{answer}", ""])

    raw_results = data.get("results") or []
    results = []
    skipped_future = 0
    for item in raw_results:
        published = item.get("published_date") or item.get("published") or ""
        if cutoff is not None and is_historical:
            pub_date = _parse_pub_date(published)
            if pub_date is None or pub_date > cutoff:
                skipped_future += 1
                continue
        results.append(item)

    if not results:
        if skipped_future:
            lines.append(
                f"未检索到不晚于 {cutoff.isoformat()} 的历史结果"
                f"（已过滤 {skipped_future} 条未来或无日期条目）。"
            )
        else:
            lines.append("未检索到相关结果。")
        return "\n".join(lines)

    for index, item in enumerate(results, 1):
        title = str(item.get("title") or "无标题")
        url = str(item.get("url") or "")
        content = str(item.get("content") or "").strip()
        if len(content) > 600:
            content = content[:600] + "..."
        published = item.get("published_date") or item.get("published") or ""
        lines.append(f"### {index}. {title}")
        if published:
            lines.append(f"- 发布时间：{published}")
        if url:
            lines.append(f"- 链接：{url}")
        if content:
            lines.append(content)
        lines.append("")

    if skipped_future:
        lines.append(
            f"> 已按历史截止日 {cutoff.isoformat()} 过滤 {skipped_future} 条未来或无日期结果。"
        )
    lines.append(
        f"> 数据来源：Tavily 搜索 · {now_cn().strftime('%Y-%m-%d %H:%M')}"
    )
    return "\n".join(lines)


def search_stock_news(
    ticker: str,
    company: str = "",
    curr_date: str | None = None,
    look_back_days: int = 7,
    max_results: int = 8,
) -> str:
    """搜索个股新闻/公告（Tavily news 模式，支持历史日期 PIT 过滤）。"""
    name_part = f"{company} " if company else ""
    query = f"{name_part}{ticker} 股票 最新消息 公告"
    if curr_date:
        query += f" {str(curr_date)[:10]}"
    return tavily_search(
        query,
        max_results=max_results,
        search_depth="advanced",
        topic="news",
        days=look_back_days,
        curr_date=curr_date,
    )
