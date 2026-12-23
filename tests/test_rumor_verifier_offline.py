"""传闻核查的在线公告查询必须由 fetch_live 显式开启。"""

from contextlib import ExitStack
from datetime import timedelta
from unittest.mock import patch

from tradingagents.services.rumor_verifier import verify_rumor
from tradingagents.timeutil import today_cn


def _patch_local_data(stack: ExitStack) -> None:
    stack.enter_context(
        patch("tradingagents.storage.news_store.list_news_events", return_value=[])
    )
    stack.enter_context(
        patch("tradingagents.storage.get_latest_social_snapshot", return_value=None)
    )
    stack.enter_context(
        patch("tradingagents.storage.social_baseline", return_value={"count": 0})
    )


def _verify_with_social_snapshot(
    snapshot_date: str, claim: str = "传闻公司分拆上市"
) -> dict:
    with ExitStack() as stack:
        stack.enter_context(
            patch("tradingagents.storage.news_store.list_news_events", return_value=[])
        )
        stack.enter_context(
            patch(
                "tradingagents.storage.get_latest_social_snapshot",
                return_value={"heat_score": 35, "snapshot_date": snapshot_date},
            )
        )
        stack.enter_context(
            patch(
                "tradingagents.storage.social_baseline",
                return_value={"count": 5, "heat_avg": 10},
            )
        )
        fetch_mock = stack.enter_context(
            patch("tradingagents.dataflows.disclosure.get_announcements")
        )

        result = verify_rumor("600519", claim=claim, fetch_live=False)

    fetch_mock.assert_not_called()
    return result


def test_offline_rumor_check_does_not_fetch_announcements_when_local_store_is_empty():
    with ExitStack() as stack:
        _patch_local_data(stack)
        fetch_mock = stack.enter_context(
            patch("tradingagents.dataflows.disclosure.get_announcements")
        )

        result = verify_rumor("600519", claim="传闻公司分拆上市", fetch_live=False)

    fetch_mock.assert_not_called()
    assert result["success"] is True
    assert result["verdict"] == "insufficient_evidence"
    assert result["confidence"] == 0
    assert "证据不足" in result["summary"]


def test_unrelated_official_clarification_does_not_debunk_claim():
    unrelated_clarification = {
        "authority_tier": 1,
        "category": "announcement",
        "title": "关于网传高管辞职不实的澄清公告",
        "summary": "公司不存在高管辞职事项。",
    }
    with ExitStack() as stack:
        stack.enter_context(
            patch(
                "tradingagents.storage.news_store.list_news_events",
                return_value=[unrelated_clarification],
            )
        )
        stack.enter_context(
            patch("tradingagents.storage.get_latest_social_snapshot", return_value=None)
        )
        stack.enter_context(
            patch("tradingagents.storage.social_baseline", return_value={"count": 0})
        )
        fetch_mock = stack.enter_context(
            patch("tradingagents.dataflows.disclosure.get_announcements")
        )

        result = verify_rumor("600519", claim="传闻公司分拆上市", fetch_live=False)

    fetch_mock.assert_not_called()
    assert result["verdict"] == "insufficient_evidence"
    assert result["official_evidence"] == []


def test_related_clarification_matches_claim_with_leading_filler_words():
    related_clarification = {
        "authority_tier": 1,
        "category": "announcement",
        "title": "关于网传分拆上市传闻不实的澄清公告",
        "summary": "公司不存在分拆上市事项。",
    }
    with ExitStack() as stack:
        stack.enter_context(
            patch(
                "tradingagents.storage.news_store.list_news_events",
                return_value=[related_clarification],
            )
        )
        stack.enter_context(
            patch("tradingagents.storage.get_latest_social_snapshot", return_value=None)
        )
        stack.enter_context(
            patch("tradingagents.storage.social_baseline", return_value={"count": 0})
        )
        fetch_mock = stack.enter_context(
            patch("tradingagents.dataflows.disclosure.get_announcements")
        )

        result = verify_rumor("600519", claim="听说要分拆上市", fetch_live=False)

    fetch_mock.assert_not_called()
    assert result["verdict"] == "officially_debunked"
    assert result["official_evidence"] == [related_clarification]


def test_generic_company_plan_words_do_not_confirm_a_specific_claim():
    unrelated_plan = {
        "authority_tier": 1,
        "category": "announcement",
        "title": "关于公司计划调整的公告",
        "summary": "公司计划优化组织架构。",
    }
    with ExitStack() as stack:
        stack.enter_context(
            patch(
                "tradingagents.storage.news_store.list_news_events",
                return_value=[unrelated_plan],
            )
        )
        stack.enter_context(
            patch("tradingagents.storage.get_latest_social_snapshot", return_value=None)
        )
        stack.enter_context(
            patch("tradingagents.storage.social_baseline", return_value={"count": 0})
        )
        fetch_mock = stack.enter_context(
            patch("tradingagents.dataflows.disclosure.get_announcements")
        )

        result = verify_rumor("600519", claim="公司计划分拆上市", fetch_live=False)

    fetch_mock.assert_not_called()
    assert result["verdict"] == "insufficient_evidence"
    assert result["official_evidence"] == []


def test_combined_generic_claim_does_not_match_broad_announcement():
    generic_announcement = {
        "authority_tier": 1,
        "category": "announcement",
        "title": "关于公司计划开展合作的公告",
        "summary": "公司计划与供应商开展合作。",
    }
    with ExitStack() as stack:
        stack.enter_context(
            patch(
                "tradingagents.storage.news_store.list_news_events",
                return_value=[generic_announcement],
            )
        )
        stack.enter_context(
            patch("tradingagents.storage.get_latest_social_snapshot", return_value=None)
        )
        stack.enter_context(
            patch("tradingagents.storage.social_baseline", return_value={"count": 0})
        )
        fetch_mock = stack.enter_context(
            patch("tradingagents.dataflows.disclosure.get_announcements")
        )

        result = verify_rumor(
            "600519", claim="公司计划开展合作", fetch_live=False
        )

    fetch_mock.assert_not_called()
    assert result["verdict"] == "insufficient_evidence"
    assert result["official_evidence"] == []


def test_generic_cooperation_claim_is_not_confirmed_by_related_word_alone():
    generic_announcement = {
        "authority_tier": 1,
        "category": "announcement",
        "title": "公司与供应商合作公告",
        "summary": "公司与供应商签署合作协议。",
    }
    with ExitStack() as stack:
        stack.enter_context(
            patch(
                "tradingagents.storage.news_store.list_news_events",
                return_value=[generic_announcement],
            )
        )
        stack.enter_context(
            patch("tradingagents.storage.get_latest_social_snapshot", return_value=None)
        )
        stack.enter_context(
            patch("tradingagents.storage.social_baseline", return_value={"count": 0})
        )
        fetch_mock = stack.enter_context(
            patch("tradingagents.dataflows.disclosure.get_announcements")
        )

        result = verify_rumor("600519", claim="合作", fetch_live=False)

    fetch_mock.assert_not_called()
    assert result["verdict"] == "insufficient_evidence"
    assert result["official_evidence"] == []


def test_too_generic_claim_is_insufficient_even_if_broad_announcement_exists():
    generic_announcement = {
        "authority_tier": 1,
        "category": "announcement",
        "title": "关于公司计划调整的公告",
        "summary": "公司计划优化组织架构。",
    }
    with ExitStack() as stack:
        stack.enter_context(
            patch(
                "tradingagents.storage.news_store.list_news_events",
                return_value=[generic_announcement],
            )
        )
        stack.enter_context(
            patch("tradingagents.storage.get_latest_social_snapshot", return_value=None)
        )
        stack.enter_context(
            patch("tradingagents.storage.social_baseline", return_value={"count": 0})
        )
        fetch_mock = stack.enter_context(
            patch("tradingagents.dataflows.disclosure.get_announcements")
        )

        result = verify_rumor("600519", claim="公司计划", fetch_live=False)

    fetch_mock.assert_not_called()
    assert result["verdict"] == "insufficient_evidence"
    assert result["official_evidence"] == []


def test_too_generic_claim_is_insufficient_even_with_social_heat_spike():
    for claim in ("公司计划", "公司计划开展合作"):
        result = _verify_with_social_snapshot(today_cn().isoformat(), claim=claim)

        assert result["verdict"] == "insufficient_evidence"
        assert result["social_context"]["abnormal_heat_spike"] is True


def test_unconfirmed_official_announcement_is_not_confirmed_evidence():
    with ExitStack() as stack:
        items_mock = stack.enter_context(
            patch(
                "tradingagents.storage.news_store.list_news_events",
                return_value=[],
            )
        )
        stack.enter_context(
            patch("tradingagents.storage.get_latest_social_snapshot", return_value=None)
        )
        stack.enter_context(
            patch("tradingagents.storage.social_baseline", return_value={"count": 0})
        )
        fetch_mock = stack.enter_context(
            patch("tradingagents.dataflows.disclosure.get_announcements")
        )

        for wording, ending in (
            ("尚未启动", "的说明"),
            ("未开展", "的说明"),
            ("尚未启动", "的澄清公告"),
        ):
            items_mock.return_value = [
                {
                    "authority_tier": 1,
                    "category": "announcement",
                    "title": f"关于分拆上市传闻{wording}{ending}",
                    "summary": f"公司目前{wording}分拆上市事项。",
                }
            ]
            result = verify_rumor("600519", claim="分拆上市", fetch_live=False)
            assert result["verdict"] == "insufficient_evidence"
            assert result["official_evidence"] == []

    fetch_mock.assert_not_called()


def test_social_heat_spike_is_required_for_social_rumor_verdict():
    snapshot_date = (today_cn() - timedelta(days=7)).isoformat()
    result = _verify_with_social_snapshot(snapshot_date)

    assert result["verdict"] == "social_rumor_only"
    assert result["social_context"]["abnormal_heat_spike"] is True
    assert result["social_context"]["snapshot_age_days"] == 7


def test_stale_social_heat_snapshot_cannot_trigger_social_rumor_verdict():
    stale_date = (today_cn() - timedelta(days=8)).isoformat()
    result = _verify_with_social_snapshot(stale_date)

    assert result["verdict"] == "insufficient_evidence"
    assert result["social_context"]["snapshot_is_fresh"] is False
    assert result["social_context"]["abnormal_heat_spike"] is False


def test_future_social_heat_snapshot_cannot_trigger_social_rumor_verdict():
    future_date = (today_cn() + timedelta(days=1)).isoformat()
    result = _verify_with_social_snapshot(future_date)

    assert result["verdict"] == "insufficient_evidence"
    assert result["social_context"]["snapshot_is_fresh"] is False
    assert result["social_context"]["snapshot_age_days"] == -1


def test_malformed_social_snapshot_date_cannot_trigger_social_rumor_verdict():
    malformed_date = f"{today_cn().isoformat()}garbage"
    result = _verify_with_social_snapshot(malformed_date)

    assert result["verdict"] == "insufficient_evidence"
    assert result["social_context"]["snapshot_is_fresh"] is False
    assert result["social_context"]["snapshot_age_days"] is None


def test_live_rumor_check_fetches_announcements_when_explicitly_enabled():
    announcements = {
        "success": True,
        "items": [{"title": "公司拟分拆上市公告", "date": "2026-12-22"}],
    }
    with ExitStack() as stack:
        _patch_local_data(stack)
        fetch_mock = stack.enter_context(
            patch(
                "tradingagents.dataflows.disclosure.get_announcements",
                return_value=announcements,
            )
        )

        result = verify_rumor("600519", claim="公司分拆上市", fetch_live=True)

    fetch_mock.assert_called_once_with("600519", days=30, limit=30)
    assert result["success"] is True
    assert result["verdict"] == "official_confirmed"
