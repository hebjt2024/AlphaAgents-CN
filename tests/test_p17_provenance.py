"""P17：数据溯源（报告里的"数字来自哪次取数"）。

覆盖
----
1. 采集器语义：未开始采集时记录被忽略；开始/结束清空并返回本轮记录。
2. 工具调用记录：从返回内容推断数据日期、条数、空结果状态。
3. 报告接入：run_analysis 把溯源写进报告正文与 meta，而不是只靠模型自述。
"""

from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

from tradingagents.services import provenance


class CollectorTests(unittest.TestCase):
    def setUp(self):
        provenance.start_run()
        self.addCleanup(provenance.stop_run)

    def test_records_only_while_running(self):
        provenance.stop_run()
        provenance.record("should_be_ignored")
        self.assertEqual(provenance.snapshot(), [])

        provenance.start_run()
        provenance.record("行情(日线)", data_date="2024-02-01", rows=21)
        entries = provenance.stop_run()
        self.assertEqual(len(entries), 1)
        self.assertEqual(entries[0]["source"], "行情(日线)")
        self.assertEqual(entries[0]["rows"], 21)

    def test_tool_call_infers_date_rows_and_empty_status(self):
        provenance.record_tool_call(
            "get_news", {"ticker": "600519"}, "2024-01-02\n2024-02-01\n2024-02-02"
        )
        provenance.record_tool_call("get_fundamentals", {"ticker": "600519"}, "")
        entries = provenance.snapshot()
        # 取输出里出现的最新日期
        self.assertEqual(entries[0]["data_date"], "2024-02-02")
        self.assertEqual(entries[0]["rows"], 2)
        self.assertEqual(entries[0]["status"], "ok")
        self.assertEqual(entries[1]["status"], "empty")

    def test_markdown_contains_source_and_date(self):
        provenance.record(
            "行情(日线)",
            detail="600519 2024-01-01~2024-02-01",
            data_date="2024-02-01",
            rows=21,
        )
        text = provenance.render_markdown()
        self.assertIn("数据来源", text)
        self.assertIn("行情(日线)", text)
        self.assertIn("2024-02-01", text)
        self.assertIn("21", text)


class RunnerProvenanceTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        env = patch.dict(
            os.environ, {"TA_DB_PATH": str(Path(self.tmp.name) / "test.db")}
        )
        env.start()
        self.addCleanup(env.stop)

    def test_report_includes_data_provenance(self):
        from tradingagents.services import runner

        final_state = {
            "final_trade_decision": "BUY",
            "trade_date": "2026-11-24",
            "analysis_completed": True,
            "market_report": "市场报告",
            "fundamentals_report": "",
            "news_report": "",
            "sentiment_report": "",
            "strategy_report": "策略扫描成功",
            "trader_investment_plan": "",
            "strategy_result": {
                "success": True,
                "as_of": "2026-11-24",
                "price": {"close": 100.0},
                "summary": {},
                "signals": [],
            },
        }

        fake_graph = MagicMock()

        def _propagate(*args, **kwargs):
            # 模拟分析师在工作线程里取数
            provenance.record(
                "行情(日线)",
                detail="TESTPROV 2026-01-01~2026-11-24",
                data_date="2026-11-24",
                rows=220,
            )
            return final_state, "BUY"

        fake_graph.propagate.side_effect = _propagate

        with (
            patch(
                "tradingagents.graph.trading_graph.TradingAgentsGraph",
                return_value=fake_graph,
            ),
            patch.object(runner, "save_report", return_value=1) as saved,
            patch.object(runner, "send_notification", return_value={}),
        ):
            runner.run_analysis("TESTPROV", "2026-11-24", notify=False)

        reports = saved.call_args.kwargs["reports"]
        meta = saved.call_args.kwargs["meta"]
        self.assertIn("data_provenance", reports)
        self.assertIn("行情(日线)", reports["data_provenance"])
        self.assertTrue(meta.get("data_provenance"))
        self.assertEqual(meta["data_provenance"][0]["source"], "行情(日线)")


if __name__ == "__main__":
    unittest.main()
