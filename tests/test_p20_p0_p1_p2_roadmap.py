"""P20 综合回归与新功能测试：完整覆盖 P0 修复 + P1 消息/告警升级 + P2 投研智能闭环。"""

from __future__ import annotations

import os
import tempfile
import threading
import unittest
from datetime import timedelta
from unittest.mock import patch

import pandas as pd
from fastapi.testclient import TestClient

from tradingagents.dataflows import (
    akshare_adapter,
    disclosure,
    interface,
    realtime,
    tavily_search,
    vendor_health,
)
from tradingagents.dataflows.direct_sources import get_em_dragon_tiger
from tradingagents.services.alert_engine import _evaluate_rule
from tradingagents.services.backtest_engine import _resolve_exit_price
from tradingagents.services.daily_briefing import build_morning_briefing
from tradingagents.services.decision_plan import build_decision_plan
from tradingagents.services.evaluation import (
    build_evaluation_table,
    record_evaluation_outcomes,
)
from tradingagents.services.job_queue import JobQueue
from tradingagents.services.news_aggregator import (
    build_unified_timeline,
)
from tradingagents.services.provenance import (
    record_tool_call,
    start_run,
    stop_run,
)
from tradingagents.services.rumor_verifier import verify_rumor
from tradingagents.services.sector_graph import (
    portfolio_news_impact_report,
)
from tradingagents.services.strategy_backtest import _forward_observations
from tradingagents.storage.news_store import list_news_events, upsert_news_events
from tradingagents.storage.report_store import archive_report, get_report, save_report
from tradingagents.timeutil import today_cn
from webui.backend import server


class TempDbCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.db_file = os.path.join(self.tmp.name, "test.db")
        self.env_patch = patch.dict(os.environ, {"TA_DB_PATH": self.db_file})
        self.env_patch.start()
        self.addCleanup(self.env_patch.stop)
        interface.reset_route_caches()
        disclosure.clear_disclosure_cache()


class P0DataflowsFixesTests(TempDbCase):
    def test_real_news_with_rate_limit_word_not_false_positive(self):
        """新闻正文包含'景区限流'不得被误判为接口限流或触发熔断。"""
        payload = "## 600519 News\n\n### 黄金周景区限流带动高端消费 (source: 财联社)\n正文内容...\n"
        failed, reason = interface.is_error_result(payload)
        self.assertFalse(failed)
        self.assertEqual(reason, "")

    def test_not_applicable_stops_fallback_immediately(self):
        """直连返回 [不适用] 时直接结束，不再无谓降级到 20 页 AkShare 爬虫。"""
        ak_called = {"n": 0}

        def direct_na(*args, **kwargs):
            return "[不适用] '600519' 无龙虎榜记录"

        def slow_ak(*args, **kwargs):
            ak_called["n"] += 1
            return "SHOULD NOT RUN"

        orig = interface.VENDOR_METHODS["get_dragon_tiger"]
        try:
            interface.VENDOR_METHODS["get_dragon_tiger"] = {
                "eastmoney_direct": direct_na,
                "akshare": slow_ak,
            }
            res = interface.route_to_vendor("get_dragon_tiger", "600519", "2026-11-10", 30)
        finally:
            interface.VENDOR_METHODS["get_dragon_tiger"] = orig
        self.assertIn("[不适用]", res)
        self.assertEqual(ak_called["n"], 0)

    def test_remote_disconnected_detected_as_rate_limit(self):
        self.assertTrue(
            akshare_adapter._is_rate_limit_error(
                RuntimeError("RemoteDisconnected('Remote end closed connection')")
            )
        )

    def test_lhb_masks_future_post_returns(self):
        """上榜日为分析日前 1 天时，上榜后 5 日/10 日必须被屏蔽以防未来函数。"""
        payload = {
            "result": {
                "data": [
                    {
                        "TRADE_DATE": "2026-11-15 00:00:00",
                        "SECURITY_CODE": "601118",
                        "SECURITY_NAME_ABBR": "海南橡胶",
                        "CLOSE_PRICE": 6.2,
                        "CHANGE_RATE": 10.0,
                        "BILLBOARD_NET_AMT": 1e7,
                        "BILLBOARD_BUY_AMT": 2e7,
                        "BILLBOARD_SELL_AMT": 1e7,
                        "TURNOVERRATE": 4.45,
                        "EXPLANATION": "涨幅偏离",
                        "D1_CLOSE_ADJCHRATE": 9.99,
                        "D5_CLOSE_ADJCHRATE": 22.22,
                        "D10_CLOSE_ADJCHRATE": 33.33,
                    }
                ]
            }
        }

        class _Resp:
            def json(self):
                return payload

        with patch("tradingagents.dataflows.direct_sources._get", return_value=_Resp()):
            text = get_em_dragon_tiger("601118", "2026-11-16", 30)
        self.assertNotIn("22.22", text)
        self.assertNotIn("33.33", text)
        self.assertNotIn("9.99", text)

    def test_akshare_news_includes_timestamp_and_deduplicates(self):
        df = pd.DataFrame(
            [
                {
                    "新闻标题": "贵州茅台发布三季报",
                    "新闻内容": "营收稳健增长",
                    "文章来源": "财联社",
                    "发布时间": "2026-11-10 09:15:00",
                    "新闻链接": "https://a.example",
                },
                {
                    "新闻标题": "贵州茅台发布三季报！",
                    "新闻内容": "重复转载",
                    "文章来源": "东方财富",
                    "发布时间": "2026-11-10 09:20:00",
                    "新闻链接": "https://b.example",
                },
            ]
        )
        with patch.object(akshare_adapter.ak, "stock_news_em", return_value=df):
            out = akshare_adapter.get_akshare_news("600519", "2026-11-01", "2026-11-15")
        self.assertIn("时间: 2026-11-10 09:20", out)
        self.assertIn("信源分级:", out)
        # 两条标点不同但内容相同的标题被去重为 1 条
        self.assertEqual(out.count("### 贵州茅台发布三季报"), 1)

    def test_global_news_combines_cls_and_cctv_with_body(self):
        cls_df = pd.DataFrame(
            [
                {
                    "发布日期": "2026-11-10",
                    "发布时间": "10:30:00",
                    "标题": "央行开展逆回购",
                    "内容": "央行今日开展 5000 亿元 7 天期逆回购操作，维持流动性合理充裕。",
                }
            ]
        )
        cctv_df = pd.DataFrame(
            [
                {
                    "date": "2026-11-10",
                    "title": "国务院常务会议部署扩大内需",
                    "content": "会议强调持续巩固经济回升向好态势。",
                }
            ]
        )
        with (
            patch.object(akshare_adapter, "_ak_func", side_effect=[lambda: cls_df, lambda date=None: cctv_df]),
        ):
            out = akshare_adapter.get_akshare_global_news("2026-11-10", 7, 10)
        self.assertIn("央行开展逆回购", out)
        self.assertIn("5000 亿元", out)  # 财联社正文与时间不再被丢弃
        self.assertIn("10:30", out)
        self.assertIn("国务院常务会议", out)  # 两者合并而非互斥

    def test_announcement_negation_classification(self):
        r1 = disclosure.classify_announcement("关于控股股东终止减持计划的公告", "持股变动")
        self.assertEqual(r1["impact"], "positive")
        r2 = disclosure.classify_announcement("公司不存在退市风险的澄清公告", "风险提示")
        self.assertNotEqual(r2["impact"], "negative")

    def test_tavily_filters_future_results_on_historical_date(self):
        fake_json = {
            "answer": "live answer",
            "results": [
                {"title": "历史新闻", "published_date": "2024-05-01", "content": "ok"},
                {"title": "未来新闻", "published_date": "2026-11-01", "content": "leak"},
            ],
        }

        class _Resp:
            def raise_for_status(self):
                pass

            def json(self):
                return fake_json

        with (
            patch.dict(os.environ, {"TAVILY_API_KEY": "test-key"}),
            patch("tradingagents.dataflows.tavily_search.requests.post", return_value=_Resp()),
        ):
            out = tavily_search.tavily_search("茅台", curr_date="2024-06-01")
        self.assertIn("历史新闻", out)
        self.assertNotIn("未来新闻", out)

    def test_domain_level_circuit_breaker_and_stats(self):
        vendor_health.reset()
        vendor_health.mark_failure("akshare", "get_announcements", "rate_limited")
        # 同属 em_datacenter 域名的龙虎榜一并进入冷却
        self.assertFalse(vendor_health.is_available("akshare", "get_dragon_tiger"))
        # 不同域名（em_push2his）不受影响
        self.assertTrue(vendor_health.is_available("akshare", "get_stock_data"))
        st = vendor_health.stats()
        self.assertGreaterEqual(st["active_domain_breakers"], 1)


class P0MathQueueGovernanceTests(TempDbCase):
    def test_intraday_limit_down_stop_never_fills_at_higher_open(self):
        # 跌停封死（close == limit_down）→ 返回 None 延后成交
        fill_locked, _ = _resolve_exit_price(
            "stop", 10.0, 10.1, 9.0, 9.0, 9.4, 11.0, 9.0, True, False
        )
        self.assertIsNone(fill_locked)
        # 盘中触跌停但尾盘撬开（close=9.2）→ 按较差保守价 9.2，而非 10.0 开盘价
        fill_open, _ = _resolve_exit_price(
            "stop", 10.0, 10.1, 9.0, 9.2, 9.4, 11.0, 9.0, True, False
        )
        self.assertAlmostEqual(fill_open, 9.2)

    def test_breakout_decision_plan_preserves_positive_risk_reward(self):
        plan = build_decision_plan(
            {
                "price": {
                    "close": 110.0,
                    "prev_close": 105.0,
                    "atr": 3.0,
                    "recent_high20": 110.0,  # 突破 20 日新高，high20 == close
                    "recent_low20": 98.0,
                },
                "summary": {
                    "consensus": "偏多",
                    "net_score": 40,
                    "strength": 75,
                    "triggered": 3,
                    "family_count": 3,
                },
            },
            "BUY",
        )
        self.assertGreater(plan["take_profit"], 110.0)
        self.assertGreater(plan["risk_reward"], 0.0)
        self.assertEqual(plan["prev_close"], 105.0)

    def test_bearish_forward_observations_are_sign_adjusted(self):
        frame = pd.DataFrame(
            {
                "Date": pd.date_range("2025-01-01", periods=10, freq="B"),
                "Open": [10.0] * 10,
                "High": [10.5] * 10,
                "Low": [8.0] * 10,
                "Close": [10.0, 9.8, 9.5, 9.2, 9.0, 8.8, 8.5, 8.4, 8.2, 8.0],
                "Volume": [1000] * 10,
            }
        )
        series = [{"index": 0, "triggered": True, "direction": "bearish"}]
        obs = _forward_observations(frame, series, 0, 10, 5)
        self.assertEqual(len(obs), 1)
        # 股价下跌 12% → 看空信号收益应为正 (+12%)
        self.assertGreater(obs[0]["return"], 0.1)

    def test_evaluation_by_horizon_isolated_and_memory_deduplicated(self):
        rows = [
            {
                "ticker": "600519",
                "entry_date": "2025-01-02",
                "normalized_decision": "BUY",
                "available_horizons": 2,
                "correct": True,
                "horizons": {
                    "5": {"horizon": 5, "available": True, "forward_return": 0.10, "net_forward_return": 0.098, "correct": True, "net_correct": True, "exit_date": "2025-01-09"},
                    "10": {"horizon": 10, "available": True, "forward_return": -0.05, "net_forward_return": -0.052, "correct": False, "net_correct": False, "exit_date": "2025-01-16"},
                },
            },
            {
                "ticker": "000001",
                "entry_date": "2025-01-02",
                "normalized_decision": "BUY",
                "available_horizons": 0,  # 未到期
                "correct": None,
                "horizons": {},
            },
        ]
        table = build_evaluation_table(rows)
        self.assertAlmostEqual(table["by_horizon"]["5"]["hit_rate"], 1.0)
        self.assertAlmostEqual(table["by_horizon"]["10"]["hit_rate"], 0.0)
        self.assertAlmostEqual(table["by_horizon"]["5"]["avg_forward_return"], 0.10)
        self.assertAlmostEqual(table["by_horizon"]["10"]["avg_forward_return"], -0.05)

        # 重复写回记忆库应去重更新，并跳过 available_horizons == 0 的未到期行
        from tradingagents.storage.memory_store import count_memories

        record_evaluation_outcomes(rows, roles=("trader",))
        record_evaluation_outcomes(rows, roles=("trader",))
        self.assertEqual(count_memories(role="trader"), 1)

    def test_job_queue_db_fallback_executes_without_double_claim_drop(self):
        from tradingagents.storage.job_store import create_job

        executed = threading.Event()
        q = JobQueue(worker_count=1, poll_interval=0.05, scope="test-fallback")
        q.register("ping", lambda jid, payload, cancel: (executed.set(), {"pong": True})[1])
        # 直接写库（模拟跨进程提交，跳过内存 deque）
        job_id = create_job(
            "600519", "2026-11-10", meta={"kind": "ping"}, scope="test-fallback"
        )
        q.start()
        try:
            self.assertTrue(executed.wait(timeout=3.0), "DB 兜底任务被二次认领丢弃")
            job = q.wait_for(job_id, timeout=3.0)
            self.assertEqual(job["status"], "completed")
        finally:
            q.shutdown(wait=True)

    def test_provenance_detects_chinese_errors_and_ignores_fetch_header(self):
        start_run()
        record_tool_call("get_news", {"ticker": "600519"}, "未获取到 get_news 数据：数据源限流")
        record_tool_call(
            "get_northbound_flow",
            {"curr_date": "2026-11-10"},
            "# Data retrieved on: 2026-12-22 10:00:00\n2024-08-16,1.23\n",
        )
        entries = stop_run()
        self.assertEqual(entries[0]["status"], "error")
        self.assertEqual(entries[1]["data_date"], "2024-08-16")

    def test_untrusted_truncation_keeps_closing_tag(self):
        from tradingagents.graph.setup import _compact_tool_output

        big = '<untrusted_data source="news">\n' + ("A" * 8000) + "\n</untrusted_data>"
        compacted = _compact_tool_output("get_news", big, limit=500)
        self.assertTrue(compacted.endswith("</untrusted_data>"))


class P1P2FeaturesAndApiTests(TempDbCase):
    def test_news_store_dedup_authority_upgrade_and_timeline(self):
        from tradingagents.services.portfolio import record_fill
        from tradingagents.storage import add_watch

        recent_date = (today_cn() - timedelta(days=1)).isoformat()
        add_watch("600519", "贵州茅台")
        record_fill("默认账户", "600519", "BUY", 100, 1500.0, sector="白酒")

        # 同一新闻先由 T3 平台入库，再由 T1 官方公告入库 → 自动去重并升级权威度
        r1 = upsert_news_events(
            [
                {
                    "source": "eastmoney_news",
                    "source_name": "东方财富",
                    "authority_tier": 3,
                    "category": "announcement",
                    "title": "贵州茅台拟回购股份 30 亿元",
                    "tickers": ["600519"],
                    "sectors": ["白酒"],
                    "sentiment": "positive",
                    "impact_level": "high",
                    "verified_status": "media_reported",
                    "published_at": f"{recent_date}T09:00:00",
                }
            ]
        )
        r2 = upsert_news_events(
            [
                {
                    "source": "cninfo_announcement",
                    "source_name": "交易所/巨潮公告",
                    "authority_tier": 1,
                    "category": "announcement",
                    "title": "贵州茅台拟回购股份30亿元！",
                    "tickers": ["600519"],
                    "sectors": ["白酒"],
                    "sentiment": "positive",
                    "impact_level": "high",
                    "verified_status": "official",
                    "published_at": f"{recent_date}T09:05:00",
                }
            ]
        )
        self.assertEqual(r1["inserted"], 1)
        self.assertEqual(r2["deduplicated"], 1)
        items = list_news_events(ticker="600519")
        self.assertEqual(len(items), 1)
        self.assertEqual(items[0]["authority_tier"], 1)
        self.assertEqual(items[0]["verified_status"], "official")

        tl = build_unified_timeline(days=3)
        self.assertGreaterEqual(tl["holdings_related_count"], 1)
        self.assertTrue(tl["items"][0]["affects_holdings"])

        # 持仓冲击归因
        impact = portfolio_news_impact_report(account="默认账户", days=3)
        self.assertGreaterEqual(impact["total"], 1)
        self.assertGreater(impact["items"][0]["exposed_weight_pct"], 0)

        # 盘前早报包含持仓冲击与新闻摘要
        morning = build_morning_briefing()
        self.assertTrue(morning["success"])
        self.assertIn("盘前投研早报", morning["markdown"])

    def test_rumor_verifier_distinguishes_insufficient_evidence_and_debunking(self):
        recent_date = (today_cn() - timedelta(days=1)).isoformat()

        # 1) 没有本地来源证据时不能把用户输入的说法判成社媒传闻
        res_rumor = verify_rumor("600519", claim="听说要分拆上市", fetch_live=False)
        self.assertEqual(res_rumor["verdict"], "insufficient_evidence")

        # 2) 官方澄清公告入库 → officially_debunked
        upsert_news_events(
            [
                {
                    "source": "cninfo_announcement",
                    "source_name": "交易所/巨潮公告",
                    "authority_tier": 1,
                    "category": "announcement",
                    "title": "关于网传分拆上市传闻不实的澄清公告",
                    "tickers": ["600519"],
                    "published_at": f"{recent_date}T08:00:00",
                }
            ]
        )
        res_debunk = verify_rumor("600519", claim="分拆上市", fetch_live=False)
        self.assertEqual(res_debunk["verdict"], "officially_debunked")

    def test_new_intraday_alert_rules_and_fresh_quotes(self):
        ok_5m, msg_5m, lvl_5m = _evaluate_rule(
            {"ticker": "600519", "name": "茅台", "rule_type": "change_5m_below", "threshold": -3.0},
            {"price": 1500.0, "change_5m": -3.6},
        )
        self.assertTrue(ok_5m)
        self.assertEqual(lvl_5m, "danger")
        self.assertIn("5分钟急跌", msg_5m)

        ok_open, msg_open, lvl_open = _evaluate_rule(
            {"ticker": "600519", "name": "茅台", "rule_type": "limit_up_open", "threshold": 0},
            {"ticker": "600519", "name": "茅台", "price": 10.6, "high": 11.0, "prev_close": 10.0},
        )
        self.assertTrue(ok_open)
        self.assertEqual(lvl_open, "danger")
        self.assertIn("炸板", msg_open)

        with patch(
            "tradingagents.dataflows.direct_sources.get_tencent_quotes",
            return_value={"600519": {"ticker": "600519", "price": 1555.0, "source": "tencent"}},
        ) as tx_mock:
            q = realtime.get_realtime_quotes(["600519"], fresh=True)
        tx_mock.assert_called_once()
        self.assertEqual(q["600519"]["price"], 1555.0)

    def test_track_record_and_soft_archive_and_api_endpoints(self):
        # 写入一条实盘前瞻报告与一条历史补跑报告
        rid_live = save_report(
            "600519", today_cn().isoformat(), "BUY", "实盘看多", {}, source="webui"
        )
        rid_back = save_report("600519", "2024-01-05", "BUY", "历史回测", {}, source="backfill")
        self.assertTrue(get_report(rid_live)["is_live_call"])
        self.assertFalse(get_report(rid_back)["is_live_call"])
        self.assertTrue(archive_report(rid_back, reason="测试归档"))
        self.assertTrue(get_report(rid_back)["archived"])

        client = TestClient(server.app)
        self.assertTrue(client.get("/api/news").json()["success"])
        self.assertTrue(client.get("/api/news/stats").json()["success"])
        self.assertTrue(client.get("/api/timeline").json()["success"])
        self.assertTrue(
            client.get("/api/rumor/verify", params={"ticker": "600519"}).json()["success"]
        )
        self.assertTrue(client.get("/api/portfolio/news-impact").json()["success"])
        sg = client.get("/api/sectors/graph", params={"ticker": "600519"}).json()
        self.assertTrue(sg["success"])
        self.assertEqual(sg["sector"], "白酒")
        self.assertTrue(client.get("/api/briefings/morning").json()["success"])
        self.assertTrue(client.get("/api/notify/dead-letters").json()["success"])

        metrics_text = client.get("/metrics").text
        self.assertIn("alphaagents_vendor_breakers_active", metrics_text)
        self.assertIn("alphaagents_news_events_total", metrics_text)
        self.assertIn("alphaagents_notify_dead_letters_total", metrics_text)

        ready_data = client.get("/readyz").json()
        self.assertIn("news_freshness", ready_data)
        self.assertIn("notify_dead_letters", ready_data)


if __name__ == "__main__":
    unittest.main()
