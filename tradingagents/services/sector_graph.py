"""A 股行业 / 概念 / 产业链映射与持仓新闻冲击归因（P2 核心能力）。

将原本扁平的行业涨跌幅表升级为结构化知识图谱：
- 申万核心行业 + 高关注概念主题 + 上下游产业链边；
- 文本实体/板块识别：一条上游涨价、政策或龙头公告消息可自动映射到受影响的
  上下游行业与代表龙头；
- 持仓冲击归因：与用户实际组合持仓求交集，量化展示受影响持仓与敞口权重。
"""

from __future__ import annotations

from datetime import timedelta
from typing import Any

from tradingagents.dataflows.ashare_rules import normalize_code
from tradingagents.timeutil import now_cn

#: 核心 A 股行业/概念产业链图谱（可扩展，离线即用）。
SECTOR_GRAPH: dict[str, dict[str, Any]] = {
    "白酒": {
        "category": "食品饮料",
        "keywords": ("白酒", "茅台", "五粮液", "泸州老窖", "汾酒", "酱香", "浓香", "酒企", "批价"),
        "upstream": ["农林牧渔", "包装印刷"],
        "downstream": ["商贸零售", "消费"],
        "leaders": [
            {"ticker": "600519", "name": "贵州茅台"},
            {"ticker": "000858", "name": "五粮液"},
            {"ticker": "000568", "name": "泸州老窖"},
            {"ticker": "600809", "name": "山西汾酒"},
        ],
    },
    "半导体": {
        "category": "电子",
        "keywords": ("半导体", "芯片", "晶圆", "光刻机", "EDA", "存储芯片", "DRAM", "NAND", "封测", "中芯国际", "国产替代"),
        "upstream": ["电子化学品", "有色金属"],
        "downstream": ["人工智能", "消费电子", "汽车电子", "通信光模块"],
        "leaders": [
            {"ticker": "688981", "name": "中芯国际"},
            {"ticker": "002371", "name": "北方华创"},
            {"ticker": "688012", "name": "中微公司"},
            {"ticker": "688041", "name": "海光信息"},
        ],
    },
    "人工智能": {
        "category": "计算机",
        "keywords": ("人工智能", "AI", "大模型", "算力", "GPU", "智算中心", "人形机器人", "AI应用", "DeepSeek"),
        "upstream": ["半导体", "通信光模块", "电力设备"],
        "downstream": ["软件服务", "传媒", "智能驾驶"],
        "leaders": [
            {"ticker": "688256", "name": "寒武纪"},
            {"ticker": "000977", "name": "浪潮信息"},
            {"ticker": "002230", "name": "科大讯飞"},
            {"ticker": "603019", "name": "中科曙光"},
        ],
    },
    "通信光模块": {
        "category": "通信",
        "keywords": ("光模块", "CPO", "800G", "1.6T", "算力网络", "交换机", "液冷", "光通信"),
        "upstream": ["半导体", "电子元器件"],
        "downstream": ["人工智能", "运营商"],
        "leaders": [
            {"ticker": "300308", "name": "中际旭创"},
            {"ticker": "300502", "name": "新易盛"},
            {"ticker": "300394", "name": "天孚通信"},
        ],
    },
    "锂电池": {
        "category": "电力设备",
        "keywords": ("锂电池", "动力电池", "储能", "固态电池", "宁德时代", "电解液", "正极材料", "碳酸锂"),
        "upstream": ["有色金属", "化工材料"],
        "downstream": ["新能源汽车", "电力储能"],
        "leaders": [
            {"ticker": "300750", "name": "宁德时代"},
            {"ticker": "300014", "name": "亿纬锂能"},
            {"ticker": "002709", "name": "天赐材料"},
        ],
    },
    "新能源汽车": {
        "category": "汽车",
        "keywords": ("新能源汽车", "电动车", "比亚迪", "智驾", "智能驾驶", "自动驾驶", "车企", "汽车销量", "以旧换新"),
        "upstream": ["锂电池", "半导体", "汽车零部件"],
        "downstream": ["充电桩", "汽车服务"],
        "leaders": [
            {"ticker": "002594", "name": "比亚迪"},
            {"ticker": "601127", "name": "赛力斯"},
            {"ticker": "600104", "name": "上汽集团"},
        ],
    },
    "光伏": {
        "category": "电力设备",
        "keywords": ("光伏", "多晶硅", "硅料", "硅片", "逆变器", "组件", "BC电池", "TOPCon"),
        "upstream": ["有色金属", "化工材料"],
        "downstream": ["电力公用"],
        "leaders": [
            {"ticker": "601012", "name": "隆基绿能"},
            {"ticker": "300274", "name": "阳光电源"},
            {"ticker": "600438", "name": "通威股份"},
        ],
    },
    "银行": {
        "category": "银行",
        "keywords": ("银行", "LPR", "降准", "降息", "净息差", "信贷", "社融", "红利", "高股息"),
        "upstream": ["宏观货币"],
        "downstream": ["房地产", "基础设施", "消费"],
        "leaders": [
            {"ticker": "600036", "name": "招商银行"},
            {"ticker": "601398", "name": "工商银行"},
            {"ticker": "000001", "name": "平安银行"},
        ],
    },
    "非银券商": {
        "category": "非银金融",
        "keywords": ("券商", "证券", "并购重组", "IPO", "印花税", "两融", "保险", "资本市场", "证监会"),
        "upstream": ["宏观货币"],
        "downstream": ["资产管理"],
        "leaders": [
            {"ticker": "600030", "name": "中信证券"},
            {"ticker": "300059", "name": "东方财富"},
            {"ticker": "601318", "name": "中国平安"},
        ],
    },
    "医药生物": {
        "category": "医药生物",
        "keywords": ("医药", "创新药", "集采", "医保谈判", "CXO", "医疗器械", "减肥药", "GLP-1", "FDA"),
        "upstream": ["化工材料"],
        "downstream": ["医疗服务", "医药商业"],
        "leaders": [
            {"ticker": "600276", "name": "恒瑞医药"},
            {"ticker": "300760", "name": "迈瑞医疗"},
            {"ticker": "603259", "name": "药明康德"},
        ],
    },
    "有色金属": {
        "category": "有色金属",
        "keywords": ("黄金", "铜价", "紫金矿业", "稀土", "碳酸锂", "铝", "有色金属", "大宗商品"),
        "upstream": ["能源矿产"],
        "downstream": ["锂电池", "光伏", "半导体", "军工"],
        "leaders": [
            {"ticker": "601899", "name": "紫金矿业"},
            {"ticker": "603993", "name": "洛阳钼业"},
            {"ticker": "002460", "name": "赣锋锂业"},
        ],
    },
    "消费电子": {
        "category": "电子",
        "keywords": ("消费电子", "苹果链", "果链", "华为手机", "AI手机", "AIPC", "折叠屏", "立讯精密"),
        "upstream": ["半导体", "电子元器件"],
        "downstream": ["商贸零售"],
        "leaders": [
            {"ticker": "002475", "name": "立讯精密"},
            {"ticker": "002241", "name": "歌尔股份"},
            {"ticker": "300433", "name": "蓝思科技"},
        ],
    },
    "电力公用": {
        "category": "公用事业",
        "keywords": ("电力", "水电", "核电", "火电", "绿电", "电价", "特高压", "电网", "长江电力"),
        "upstream": ["煤炭能源", "光伏", "电力设备"],
        "downstream": ["人工智能", "制造业"],
        "leaders": [
            {"ticker": "600900", "name": "长江电力"},
            {"ticker": "601985", "name": "中国核电"},
            {"ticker": "600406", "name": "国电南瑞"},
        ],
    },
    "煤炭能源": {
        "category": "煤炭",
        "keywords": ("煤炭", "原油", "油价", "石油", "中国神华", "中海油", "OPEC", "高股息"),
        "upstream": ["能源矿产"],
        "downstream": ["电力公用", "化工材料", "钢铁"],
        "leaders": [
            {"ticker": "601088", "name": "中国神华"},
            {"ticker": "600938", "name": "中国海油"},
            {"ticker": "601857", "name": "中国石油"},
        ],
    },
    "军工": {
        "category": "国防军工",
        "keywords": ("军工", "航空发动机", "低空经济", "商业航天", "卫星互联网", "无人机", "船舶"),
        "upstream": ["有色金属", "半导体"],
        "downstream": ["国防安全"],
        "leaders": [
            {"ticker": "600760", "name": "中航沈飞"},
            {"ticker": "600893", "name": "航发动力"},
            {"ticker": "600150", "name": "中国船舶"},
        ],
    },
    "房地产": {
        "category": "房地产",
        "keywords": ("房地产", "楼市", "房贷", "限购", "城中村", "保交楼", "万科", "保利"),
        "upstream": ["银行", "建材"],
        "downstream": ["家电", "家居"],
        "leaders": [
            {"ticker": "600048", "name": "保利发展"},
            {"ticker": "000002", "name": "万科A"},
        ],
    },
}

_TICKER_TO_SECTOR: dict[str, str] = {}
for _sec_name, _sec_meta in SECTOR_GRAPH.items():
    for _leader in _sec_meta.get("leaders") or []:
        _TICKER_TO_SECTOR[_leader["ticker"]] = _sec_name


def detect_sectors_in_text(text: str) -> list[str]:
    """从文本中识别命中的 A 股行业/概念板块。"""
    body = str(text or "")
    if not body:
        return []
    lowered = body.lower()
    matched: list[str] = []
    for sector, meta in SECTOR_GRAPH.items():
        if sector.lower() in lowered or any(
            kw.lower() in lowered for kw in meta.get("keywords") or ()
        ):
            matched.append(sector)
    return matched


def sector_for_ticker(ticker: str, fallback_sector: str = "") -> str:
    """根据代码或持仓自定义板块名称归并到图谱节点。"""
    code = normalize_code(ticker)
    if code in _TICKER_TO_SECTOR:
        return _TICKER_TO_SECTOR[code]
    fb = str(fallback_sector or "").strip()
    if fb in SECTOR_GRAPH:
        return fb
    for sector, meta in SECTOR_GRAPH.items():
        if fb and (fb in sector or sector in fb or fb == meta.get("category")):
            return sector
    return fb


def get_sector_graph(
    *, sector: str | None = None, ticker: str | None = None
) -> dict[str, Any]:
    """返回指定板块/标的的产业链上下游与同行龙头图谱，或全量图谱概览。"""
    target_sector = str(sector or "").strip()
    if not target_sector and ticker:
        target_sector = sector_for_ticker(ticker)

    if target_sector and target_sector in SECTOR_GRAPH:
        meta = SECTOR_GRAPH[target_sector]
        upstream_nodes = [
            {
                "sector": name,
                "leaders": (SECTOR_GRAPH.get(name) or {}).get("leaders", []),
            }
            for name in meta.get("upstream") or []
        ]
        downstream_nodes = [
            {
                "sector": name,
                "leaders": (SECTOR_GRAPH.get(name) or {}).get("leaders", []),
            }
            for name in meta.get("downstream") or []
        ]
        return {
            "success": True,
            "sector": target_sector,
            "category": meta.get("category", ""),
            "keywords": list(meta.get("keywords") or []),
            "leaders": list(meta.get("leaders") or []),
            "upstream": upstream_nodes,
            "downstream": downstream_nodes,
        }

    nodes = [
        {
            "sector": name,
            "category": meta.get("category", ""),
            "upstream": list(meta.get("upstream") or []),
            "downstream": list(meta.get("downstream") or []),
            "leaders": list(meta.get("leaders") or []),
        }
        for name, meta in SECTOR_GRAPH.items()
    ]
    return {
        "success": True,
        "sector": target_sector,
        "total": len(nodes),
        "sectors": nodes,
    }


def _related_sectors(sectors: list[str]) -> dict[str, str]:
    """扩展关联产业链板块：返回 ``{板块名: 关系}``。"""
    rel: dict[str, str] = {}
    for sec in sectors:
        rel[sec] = "同板块直接相关"
        meta = SECTOR_GRAPH.get(sec) or {}
        for up in meta.get("upstream") or []:
            rel.setdefault(up, f"上游关联（{sec}）")
        for down in meta.get("downstream") or []:
            rel.setdefault(down, f"下游关联（{sec}）")
    return rel


def analyze_event_portfolio_impact(
    event: dict[str, Any],
    *,
    account: str | None = None,
    owner: str | None = None,
) -> dict[str, Any]:
    """将单条新闻/公告映射到用户的实时组合持仓，计算敞口与受影响标的。"""
    from tradingagents.storage import get_account, list_positions

    acc_name = account or (f"默认账户@{owner}" if owner else "默认账户")
    acc = get_account(acc_name) or {}
    positions = list_positions(acc_name) if acc else []
    cash = float(acc.get("cash") or 0.0)
    total_mv = sum(
        float(p.get("quantity") or 0) * float(p.get("last_price") or p.get("avg_cost") or 0)
        for p in positions
    )
    equity = max(cash + total_mv, 1.0)

    title = str(event.get("title") or "")
    content = str(event.get("summary") or event.get("content") or "")
    event_tickers = {normalize_code(t) for t in (event.get("tickers") or []) if t}
    event_sectors = list(event.get("sectors") or []) or detect_sectors_in_text(
        f"{title} {content}"
    )
    sector_relations = _related_sectors(event_sectors)

    affected: list[dict[str, Any]] = []
    exposed_value = 0.0
    for pos in positions:
        qty = float(pos.get("quantity") or 0)
        if qty <= 0:
            continue
        code = normalize_code(str(pos.get("ticker") or ""))
        price = float(pos.get("last_price") or pos.get("avg_cost") or 0)
        mv = qty * price
        weight_pct = round(mv / equity * 100.0, 2)
        pos_sector = sector_for_ticker(code, str(pos.get("sector") or ""))

        relation = ""
        if code in event_tickers:
            relation = "直接点名持仓"
        elif pos_sector and pos_sector in sector_relations:
            relation = sector_relations[pos_sector]
        if relation:
            exposed_value += mv
            affected.append(
                {
                    "ticker": code,
                    "name": str(pos.get("name") or code),
                    "sector": pos_sector,
                    "relation": relation,
                    "market_value": round(mv, 2),
                    "weight_pct": weight_pct,
                }
            )

    affected.sort(key=lambda item: item["weight_pct"], reverse=True)
    exposed_pct = round(exposed_value / equity * 100.0, 2)
    sentiment = str(event.get("sentiment") or "neutral")
    summary = (
        f"涉及 {len(affected)} 只持仓，合计组合敞口 {exposed_pct:.1f}%"
        if affected
        else "未直接命中当前组合持仓"
    )
    return {
        "title": title,
        "sentiment": sentiment,
        "impact_level": str(event.get("impact_level") or "low"),
        "sectors": event_sectors,
        "affected_holdings": affected,
        "exposed_weight_pct": exposed_pct,
        "summary": summary,
    }


def portfolio_news_impact_report(
    *,
    account: str | None = None,
    owner: str | None = None,
    days: int = 3,
    limit: int = 20,
) -> dict[str, Any]:
    """扫描近 N 天消息库，对用户当前持仓做新闻/公告冲击归因汇总。"""
    from tradingagents.storage.news_store import list_news_events

    since = (
        now_cn().replace(tzinfo=None) - timedelta(days=max(1, int(days)))
    ).isoformat(timespec="seconds")
    events = list_news_events(since=since, limit=150)

    impacts: list[dict[str, Any]] = []
    holding_hits: dict[str, int] = {}
    for ev in events:
        imp = analyze_event_portfolio_impact(ev, account=account, owner=owner)
        if not imp["affected_holdings"]:
            continue
        for h in imp["affected_holdings"]:
            holding_hits[h["ticker"]] = holding_hits.get(h["ticker"], 0) + 1
        impacts.append(
            {
                "news_id": ev.get("id"),
                "published_at": ev.get("published_at"),
                "source_name": ev.get("source_name"),
                "authority_tier": ev.get("authority_tier"),
                "verified_status": ev.get("verified_status"),
                **imp,
            }
        )

    impacts.sort(
        key=lambda item: (
            1 if item["impact_level"] == "high" else 0,
            item["exposed_weight_pct"],
            str(item.get("published_at") or ""),
        ),
        reverse=True,
    )
    impacts = impacts[: max(1, int(limit))]
    negative_high = [
        item
        for item in impacts
        if item["sentiment"] == "negative" and item["impact_level"] == "high"
    ]
    summary = (
        f"近 {days} 天共识别 {len(impacts)} 条影响当前持仓的消息/公告"
        + (f"（其中高影响利空 {len(negative_high)} 条，请优先核查）" if negative_high else "")
    )
    return {
        "success": True,
        "days": days,
        "total": len(impacts),
        "high_risk_count": len(negative_high),
        "holding_hit_counts": holding_hits,
        "items": impacts,
        "summary": summary,
    }


__all__ = [
    "SECTOR_GRAPH",
    "detect_sectors_in_text",
    "sector_for_ticker",
    "get_sector_graph",
    "analyze_event_portfolio_impact",
    "portfolio_news_impact_report",
]
