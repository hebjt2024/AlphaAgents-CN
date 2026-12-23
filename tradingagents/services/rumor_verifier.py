"""A 股“小作文”与传闻核查引擎（P2 核心能力）。

针对 A 股常见的盘中传闻、股吧小作文与异常热度升温，自动交叉比对：
1. **T1 官方公告**（巨潮/交易所公告与已入库 T1 公告），重点检索澄清公告、
   异常波动公告、风险提示与对应主题正式公告；
2. **T2 一线财经电报**（已入库财联社/三大报等权威财经报道）；
3. **社媒热度基线**（是否存在热度异常升温而无任何官方依据的典型小作文特征）。

输出明确的可信度评级：
- ``official_confirmed``（官方已证实）
- ``officially_debunked``（已被官方澄清/证伪）
- ``media_reported_unconfirmed``（权威媒体报道，待官方公告核实）
- ``social_rumor_only``（仅社媒传闻/小作文，缺乏官方支撑）
- ``insufficient_evidence``（本地证据不足，无法判断真伪）
- ``no_active_rumor``（未检测到明显未核实传闻）
"""

from __future__ import annotations

import re
from datetime import date, timedelta
from typing import Any

from tradingagents.dataflows.ashare_rules import is_a_share_code, normalize_code
from tradingagents.timeutil import now_cn

_DEBUNK_KEYWORDS = (
    "澄清",
    "不实",
    "传闻不实",
    "不存在",
    "无应披露而未披露",
    "不涉及",
    "未签署",
    "并非",
)
_UNCONFIRMED_KEYWORDS = (
    "尚未启动",
    "未启动",
    "尚未开展",
    "未开展",
    "尚未实施",
    "未实施",
    "未计划",
    "没有计划",
    "暂无计划",
    "尚无计划",
    "尚未",
    "暂未",
    "待批准",
    "待核实",
    "尚待",
    "未获批",
    "未取得",
)
_GENERIC_CLAIM_TERMS = {
    "合作",
    "合作项目",
    "合作计划",
    "项目",
    "业务",
    "调整",
    "投资",
    "发展",
    "事项",
    "方案",
    "战略",
    "协议",
    "增持",
    "减持",
    "收购",
    "重组",
    "上市",
    "签约",
    "中标",
    "获批",
    "开展",
    "推进",
    "推动",
    "建设",
    "安排",
    "变化",
    "转型",
    "合作协议",
    "投资合作",
    "业务合作",
    "项目合作",
    "计划调整",
    "投资计划",
    "业务调整",
    "cooperation",
    "partnership",
    "investment",
    "project",
    "business",
    "strategy",
    "plan",
}
_SOCIAL_SNAPSHOT_MAX_AGE_DAYS = 7
_CLAIM_FILLERS = {
    "公司",
    "股票",
    "消息",
    "传闻",
    "听说",
    "可能",
    "今天",
    "近期",
    "最新",
    "公告",
    "是否",
    "真的",
    "关于",
    "要",
    "计划",
}
_CONFIRM_KEYWORDS = (
    "公告",
    "获批",
    "中标",
    "签约",
    "回购",
    "增持",
    "减持",
    "预增",
    "预减",
    "重组",
    "立案",
    "处罚",
    "合作",
)

_VERDICT_LABELS = {
    "official_confirmed": "【官方已证实】",
    "officially_debunked": "【已被官方澄清/证伪】",
    "media_reported_unconfirmed": "【权威媒体报道·待官方核实】",
    "social_rumor_only": "【仅社媒传闻/小作文·谨慎对待】",
    "insufficient_evidence": "【证据不足·尚未核实】",
    "no_active_rumor": "【未检测到明显异常传闻】",
}


def _normalize_claim_text(claim: str) -> str:
    text = str(claim or "").strip()
    for filler in sorted(_CLAIM_FILLERS, key=len, reverse=True):
        text = text.replace(filler, " ")
    return re.sub(r"[\W_]+", "", text, flags=re.UNICODE)


def _claim_tokens(claim: str) -> list[str]:
    """从用户或消息文本中提取核心中文/英文关键词（2~8字），用于与公告比对。"""
    text = _normalize_claim_text(claim)
    if not text:
        return []
    # 提取中文词段与英文数字词
    raw_tokens = re.findall(r"[\u4e00-\u9fff]{2,8}|[A-Za-z0-9]{2,12}", text)
    tokens: list[str] = []
    for tok in raw_tokens:
        if tok in _CLAIM_FILLERS:
            continue
        if len(tok) > 4 and all("\u4e00" <= ch <= "\u9fff" for ch in tok):
            # 使用重叠 2-gram，避免词语边界不同导致“分拆上市”只命中一个片段。
            for i in range(0, len(tok) - 1):
                piece = tok[i : i + 2]
                if piece not in _CLAIM_FILLERS and piece not in tokens:
                    tokens.append(piece)
        elif tok not in tokens:
            tokens.append(tok)
    return tokens[:10]


def _matches_claim(text: str, tokens: list[str]) -> bool:
    if not tokens:
        return True
    body = str(text or "").lower()
    hits = sum(1 for tok in tokens if tok.lower() in body)
    required_hits = 1 if len(tokens) <= 2 else max(2, (len(tokens) + 1) // 2)
    return hits >= required_hits


def _is_generic_claim_token(token: str) -> bool:
    """判断 token 是否完全由宽泛主题词组成（例如“开展合作”）。"""
    normalized = token.lower()
    if normalized in _GENERIC_CLAIM_TERMS:
        return True
    if not normalized or not all("\u4e00" <= ch <= "\u9fff" for ch in normalized):
        return False

    reachable = [False] * (len(normalized) + 1)
    reachable[0] = True
    for index in range(len(normalized)):
        if not reachable[index]:
            continue
        for term in _GENERIC_CLAIM_TERMS:
            if normalized.startswith(term, index):
                reachable[index + len(term)] = True
    return reachable[-1]


def verify_rumor(
    ticker: str,
    *,
    claim: str = "",
    days: int = 30,
    fetch_live: bool = False,
) -> dict[str, Any]:
    """对标的及可选传闻内容进行多级信源交叉核查。"""
    raw = str(ticker or "").strip()
    code = normalize_code(raw)
    if not is_a_share_code(code):
        return {
            "success": False,
            "ticker": raw,
            "verdict": "invalid",
            "label": "无效标的",
            "summary": f"{raw} 不是有效 A 股代码",
            "warnings": [f"{raw} 不是有效 A 股代码"],
        }

    has_claim = bool(str(claim or "").strip())
    tokens = _claim_tokens(claim)
    normalized_claim = _normalize_claim_text(claim)
    specific_claim = (
        bool(tokens)
        and not _is_generic_claim_token(normalized_claim)
        and any(not _is_generic_claim_token(token) for token in tokens)
    )
    since = (
        now_cn().replace(tzinfo=None) - timedelta(days=max(1, int(days)))
    ).isoformat(timespec="seconds")
    warnings: list[str] = []

    # 1) 收集 T1 官方公告（持久化消息库 + 可选实时拉取）
    official_items: list[dict[str, Any]] = []
    media_items: list[dict[str, Any]] = []
    try:
        from tradingagents.storage.news_store import list_news_events

        stored = list_news_events(ticker=code, since=since, limit=80)
        for ev in stored:
            tier = int(ev.get("authority_tier") or 3)
            if tier == 1 or ev.get("category") == "announcement":
                official_items.append(ev)
            elif tier == 2:
                media_items.append(ev)
    except Exception as exc:
        warnings.append(f"读取本地消息库失败：{type(exc).__name__}")

    if fetch_live:
        try:
            from tradingagents.dataflows.disclosure import get_announcements

            ann = get_announcements(code, days=days, limit=30)
            if ann.get("success"):
                existing_titles = {str(item.get("title") or "") for item in official_items}
                for item in ann.get("items") or []:
                    t = str(item.get("title") or "")
                    if t and t not in existing_titles:
                        official_items.append(
                            {
                                "source_name": "交易所/巨潮公告",
                                "authority_tier": 1,
                                "title": t,
                                "summary": f"[{item.get('type') or '公告'}] {t}",
                                "published_at": str(item.get("date") or ""),
                                "url": str(item.get("url") or ""),
                            }
                        )
        except Exception as exc:
            warnings.append(f"在线公告核查不可用：{type(exc).__name__}")

    # 2) 社媒异常热度上下文（只读本地基线，可选在线刷新）
    social_context: dict[str, Any] = {}
    try:
        from tradingagents.storage import get_latest_social_snapshot, social_baseline

        latest_snap = get_latest_social_snapshot(code)
        base = social_baseline(code, 20)
        if latest_snap:
            heat = float(latest_snap.get("heat_score") or 0)
            avg_heat = base.get("heat_avg")
            try:
                snapshot_date = str(latest_snap.get("snapshot_date") or "").strip()
                snapshot_day = date.fromisoformat(snapshot_date)
                if snapshot_day.isoformat() != snapshot_date:
                    raise ValueError("snapshot_date must be an ISO date")
                snapshot_age_days = (now_cn().date() - snapshot_day).days
                snapshot_is_fresh = (
                    0 <= snapshot_age_days <= _SOCIAL_SNAPSHOT_MAX_AGE_DAYS
                )
            except (TypeError, ValueError):
                snapshot_age_days = None
                snapshot_is_fresh = False
            abnormal_heat = bool(
                snapshot_is_fresh
                and avg_heat is not None
                and base.get("count", 0) >= 3
                and (heat - float(avg_heat)) >= 15
            )
            social_context = {
                "heat_score": heat,
                "baseline_heat_avg": avg_heat,
                "abnormal_heat_spike": abnormal_heat,
                "snapshot_date": latest_snap.get("snapshot_date"),
                "snapshot_age_days": snapshot_age_days,
                "snapshot_is_fresh": snapshot_is_fresh,
            }
    except Exception:
        social_context = {}

    # 3) 核查判定：澄清/证伪 > 官方证实 > 权威媒体待核实 > 仅社媒小作文 > 无明显传闻
    debunk_hits: list[dict[str, Any]] = []
    confirm_hits: list[dict[str, Any]] = []
    media_hits: list[dict[str, Any]] = []

    for item in official_items:
        text = f"{item.get('title', '')} {item.get('summary', '')} {item.get('content', '')}"
        has_debunk = any(k in text for k in _DEBUNK_KEYWORDS)
        is_unconfirmed = any(k in text for k in _UNCONFIRMED_KEYWORDS)
        matched = _matches_claim(text, tokens) if specific_claim else not has_claim
        if has_debunk and matched and not is_unconfirmed:
            debunk_hits.append(item)
        elif specific_claim and matched and not is_unconfirmed:
            confirm_hits.append(item)
        elif not has_claim and any(k in text for k in _CONFIRM_KEYWORDS):
            confirm_hits.append(item)

    for item in media_items:
        text = f"{item.get('title', '')} {item.get('summary', '')} {item.get('content', '')}"
        matched = _matches_claim(text, tokens) if specific_claim else not has_claim
        if matched:
            media_hits.append(item)

    if debunk_hits:
        verdict = "officially_debunked"
        confidence = 90
        summary = (
            f"近 {days} 天检索到 {len(debunk_hits)} 条官方澄清/风险提示公告，"
            f"相关传闻缺乏真实依据或已被公司澄清（如：{debunk_hits[0].get('title', '')[:45]}）。"
        )
    elif tokens and confirm_hits:
        verdict = "official_confirmed"
        confidence = 85
        summary = (
            f"已命中 {len(confirm_hits)} 条官方正式公告佐证"
            f"（如：{confirm_hits[0].get('title', '')[:45]}），可作为正式研究依据。"
        )
    elif media_hits:
        verdict = "media_reported_unconfirmed"
        confidence = 55
        summary = (
            f"权威财经媒体有 {len(media_hits)} 条相关报道，但尚未检索到公司正式公告确认，"
            "建议以公司正式披露为准，警惕预期落空风险。"
        )
    elif has_claim and not specific_claim:
        verdict = "insufficient_evidence"
        confidence = 0
        summary = "传闻描述过于宽泛，无法提取可核查关键词；现有证据不足以判断真伪。"
        if fetch_live:
            summary += "如需在线核查，请提供更具体的说法。"
    elif social_context.get("abnormal_heat_spike"):
        verdict = "social_rumor_only"
        confidence = 75
        summary = (
            "社媒热度出现异常升温，但未找到匹配的官方公告或权威媒体报道；"
            "该说法仍未经证实，请勿仅凭传闻盲目交易。"
        )
    elif has_claim:
        verdict = "insufficient_evidence"
        confidence = 0
        summary = (
            "当前仅查询本地已入库信息，未发现与该说法匹配的官方公告或权威媒体证据；"
            f"也没有近 {_SOCIAL_SNAPSHOT_MAX_AGE_DAYS} 天内可用的社媒异常热度证据，"
            "现有证据不足以判断真伪。如需在线核查，请显式开启 fetch_live。"
        )
    else:
        verdict = "no_active_rumor"
        confidence = 70
        summary = f"近 {days} 天未发现明显未核实传闻或异常社媒炒作信号。"

    return {
        "success": True,
        "ticker": code,
        "claim": claim,
        "days": days,
        "verdict": verdict,
        "label": _VERDICT_LABELS[verdict],
        "confidence": confidence,
        "summary": summary,
        "official_evidence": (debunk_hits or confirm_hits)[:5],
        "media_evidence": media_hits[:5],
        "social_context": social_context,
        "warnings": warnings,
        "checked_at": now_cn().replace(tzinfo=None).isoformat(timespec="seconds"),
    }


__all__ = ["verify_rumor"]
