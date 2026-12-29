from __future__ import annotations

import copy
import json
import re
from pathlib import Path

from tradingagents.graph.propagation import Propagator
from tradingagents.graph.trading_graph import TradingAgentsGraph
from tradingagents.services.decision_plan import build_decision_plan
from tradingagents.services.shadow_factors import DISPLAY_LABEL, SCORE_VERSION

FRONTEND = Path(__file__).resolve().parents[1] / "webui" / "frontend"
APP_JS = FRONTEND / "js" / "app.js"
INDEX = FRONTEND / "index.html"


def _analysis_state() -> dict:
    state = Propagator().create_initial_state("600519", "2024-01-02", "medium")
    structured = {
        "decision": "BUY",
        "confidence": 68,
        "summary": "核心证据支持当前评级",
        "key_points": ["趋势与基本面相互验证"],
        "citations": ["行情：2024-01-02", "公告：2024-01-01"],
        "risk_flags": ["波动风险"],
    }
    state.update(
        {
            "market_report": "市场报告：收盘价 1688.00，趋势温和向上。",
            "final_trade_decision": (
                "## 1. 评级（Rating）\n- BUY\n\n"
                "```json\n" + json.dumps(structured, ensure_ascii=False) + "\n```"
            ),
            "strategy_report": "策略扫描成功",
            "strategy_result": {
                "success": True,
                "as_of": "2024-01-02",
                "price": {"close": 1688.0, "atr": 28.0},
                "summary": {
                    "consensus": "偏多",
                    "net_score": 18.0,
                    "strength": 62.0,
                    "triggered": 3,
                    "family_count": 2,
                },
                "signals": [],
            },
        }
    )
    return state


def _bare_graph() -> TradingAgentsGraph:
    graph = object.__new__(TradingAgentsGraph)
    graph.config = {"run_source": "test"}
    graph.selected_analysts = ["market"]
    graph.ticker = None
    graph.curr_state = None
    graph.log_states_dict = {}
    graph.signal_calls = []
    graph.log_calls = []
    graph.memory_calls = []
    graph.process_signal = lambda text: graph.signal_calls.append(text) or "HOLD"
    graph._log_state = lambda *args: graph.log_calls.append(args)
    graph.remember_analysis = lambda state: graph.memory_calls.append(state)
    return graph


def _shadow_payload(score: float) -> dict:
    components = {
        name: {
            "status": "ok",
            "score": score,
            "source": {
                "name": "src",
                "status": "ok",
                "data_date": "2024-01-02",
                "availability_basis": "local_fetch_time",
                "source_time_unknown": True,
            },
        }
        for name in ("market_environment", "industry", "company", "technical")
    }
    return {
        "schema": "shadow_factor_score",
        "score_version": SCORE_VERSION,
        "status": "ok",
        "ticker": "600519",
        "trade_date": "2024-01-02",
        "observed_at": "2024-01-02T09:00:00+00:00",
        "score_config_signature": "sig",
        "component_mask": "1111",
        "component_coverage": 1.0,
        "composite_score": score,
        "components": components,
        "experimental": True,
        "display_label": DISPLAY_LABEL,
    }


def test_finalize_decision_fields_identical_with_and_without_shadow(monkeypatch):
    graph = _bare_graph()
    outputs = []
    for shadow in (None, _shadow_payload(88.0)):
        monkeypatch.setattr(
            "tradingagents.services.shadow_factors.collect_shadow_factor_score",
            lambda *args, _shadow=shadow, **kwargs: copy.deepcopy(_shadow)
            if _shadow is not None
            else {"schema": "shadow_factor_score", "status": "unavailable"},
        )
        state, decision = graph._finalize_analysis(
            _analysis_state(), completed=True, cancelled=False, error=None
        )
        plan = build_decision_plan(state.get("strategy_result"), decision)
        outputs.append(
            {
                "decision": decision,
                "model_decision": state.get("model_decision"),
                "final_trade_decision": state.get("final_trade_decision"),
                "decision_structured": state.get("decision_structured"),
                "evidence_assessment": state.get("evidence_assessment"),
                "decision_plan": plan,
                "shadow_status": (state.get("shadow_factor_score") or {}).get("status"),
            }
        )
    for key in (
        "decision",
        "model_decision",
        "final_trade_decision",
        "decision_structured",
        "evidence_assessment",
        "decision_plan",
    ):
        assert outputs[0][key] == outputs[1][key]
    assert outputs[0]["shadow_status"] != outputs[1]["shadow_status"]


def test_portfolio_manager_prompt_identical_when_shadow_present():
    from tradingagents.agents.managers.portfolio_manager import create_portfolio_manager
    from tradingagents.agents.utils.memory import FinancialSituationMemory

    captured = []

    class FakeLLM:
        def invoke(self, prompt):
            captured.append(str(prompt))
            return type("Msg", (), {"content": "最终决策：买入"})()

    memory = FinancialSituationMemory("pm")
    memory.add_situations([("科技股波动加剧", "历史经验：组合经理应控制仓位在 50%")])
    node = create_portfolio_manager(FakeLLM(), memory)

    base_state = {
        "messages": [],
        "company_of_interest": "600519",
        "trade_date": "2024-01-02",
        "market_report": "科技股波动加剧",
        "sentiment_report": "情绪谨慎",
        "news_report": "机构下调评级",
        "fundamentals_report": "估值偏高",
        "risk_debate_state": {
            "history": "",
            "judge_decision": "",
            "aggressive_history": "",
            "conservative_history": "",
            "neutral_history": "",
            "current_aggressive_response": "",
            "current_conservative_response": "",
            "current_neutral_response": "",
            "count": 0,
        },
        "trader_investment_plan": "买入 100 股",
        "investment_plan": "研究经理计划",
        "strategy_report": "策略报告",
    }
    node(copy.deepcopy(base_state))
    with_shadow = copy.deepcopy(base_state)
    with_shadow["shadow_factor_score"] = _shadow_payload(88.0)
    node(with_shadow)
    assert len(captured) == 2
    assert captured[0].encode("utf-8") == captured[1].encode("utf-8")
    assert "88.0" not in captured[1]
    assert "shadow_factor_score" not in captured[1]


def test_frontend_renders_separate_shadow_card_and_collapses_final_decision():
    js = APP_JS.read_text(encoding="utf-8")
    html = INDEX.read_text(encoding="utf-8")
    assert "shadowFactorCardHtml" in js
    assert "实验性影子因子分" in js
    assert "不参与评级/仓位" in js
    # Both workbench result and saved report center must render the shadow card.
    assert "shadowFactorCardHtml(view.shadow_factor_score)" in js
    assert "shadowFactorCardHtml(view.shadow_factor_score)" in js
    # No LLM-rating comparison is rendered.
    assert "影子分与模型评级对比" not in js
    assert "shadow-vs-llm" not in js
    # Long-form final decision details must not start open.
    match = re.search(r"function finalDecisionSectionHtml[\s\S]*?\n\}", js)
    assert match
    block = match.group(0)
    assert "false, 'final-decision'" in block
    assert "true, 'final-decision'" not in block
    # Evaluation page exposes shadow bucket/horizon table and meta warning area.
    assert "evalShadowTable" in html
    assert "evalShadowMeta" in html
    assert "/api/evaluation/shadow-factors" in js
    assert "loadShadowFactorEvaluation" in js
    assert "样本不足" in js
    assert "探索性" in js


def test_endpoint_is_registered():
    server_source = (
        Path(__file__).resolve().parents[1] / "webui" / "backend" / "server.py"
    ).read_text(encoding="utf-8")
    assert "/evaluation/shadow-factors" in server_source
    assert "evaluate_shadow_scores" in server_source
