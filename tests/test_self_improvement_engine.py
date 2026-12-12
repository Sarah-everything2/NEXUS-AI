import json

from integrations.self_improvement.engine import SelfImprovementEngine
from integrations.self_improvement.governance import authorize_improvement


def test_health_snapshot_keeps_financial_actions_disabled(tmp_path):
    engine = SelfImprovementEngine(tmp_path)
    result = engine.run()

    assert result["status"] == "success"
    assert result["health"]["financial_actions_authorized"] is False
    assert result["health"]["automatic_production_changes"] is False


def test_failure_event_is_persisted(tmp_path):
    engine = SelfImprovementEngine(tmp_path)

    engine.record_event(
        category="test",
        message="Simulated CI failure",
        severity="error",
    )

    assert engine.state["failures"] == 1
    assert (tmp_path / "events.jsonl").exists()


def test_improvement_proposal_requires_review(tmp_path):
    engine = SelfImprovementEngine(tmp_path)

    proposal = engine.propose(
        title="Improve test reliability",
        description="Investigate intermittent test failures.",
    )

    assert proposal["status"] == "awaiting_review"
    assert proposal["requires_human_approval"] is True
    assert proposal["automatic_execution"] is False


def test_financial_execution_proposal_is_blocked(tmp_path):
    engine = SelfImprovementEngine(tmp_path)

    proposal = engine.propose(
        title="Enable automatic trading",
        description="This must never be automatically approved.",
        action="financial_execution",
    )

    assert proposal["status"] == "blocked"
    assert proposal["automatic_execution"] is False


def test_governance_never_grants_execution():
    result = authorize_improvement("code_change")

    assert result["allowed"] is False
    assert result["human_approval_required"] is True


def test_protected_action_is_denied():
    result = authorize_improvement("wallet_signing")

    assert result["allowed"] is False
    assert result["status"] == "blocked"
