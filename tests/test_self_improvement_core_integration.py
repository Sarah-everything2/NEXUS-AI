import json

from integrations.nexus_intelligence import coordinator as core


def test_self_improvement_is_registered_in_core():
    assert "self_improvement" in core.DIVISIONS
    assert core.DIVISIONS["self_improvement"] == (
        "integrations.self_improvement"
    )
    assert "self_improvement" in core.SAFE_WORKFLOWS


def test_self_improvement_records_findings_and_proposes_review(tmp_path, monkeypatch):
    monkeypatch.setattr(core, "ROOT", tmp_path)

    health_dir = tmp_path / "reports" / "intelligence"
    health_dir.mkdir(parents=True)

    health_file = health_dir / "division_health.json"
    health_file.write_text(
        json.dumps({
            "timestamp": "test",
            "divisions": {
                "football": {
                    "status": "DEGRADED",
                    "healthy": False,
                }
            },
        }),
        encoding="utf-8",
    )

    workflow = core.SAFE_WORKFLOWS["self_improvement"]

    first = workflow()

    assert first["status"] == "MONITORING"
    assert first["proposals_created"] == 1
    assert first["automatic_production_changes"] is False
    assert first["financial_execution"] is False
    assert first["wallet_signing"] is False

    proposal_file = (
        tmp_path / "reports" / "self_improvement" / "proposals.json"
    )
    proposals = json.loads(proposal_file.read_text(encoding="utf-8"))

    assert len(proposals) == 1
    assert proposals[0]["status"] == "awaiting_review"
    assert proposals[0]["requires_human_approval"] is True
    assert proposals[0]["automatic_execution"] is False

    second = workflow()

    assert second["proposals_created"] == 0

    proposals_after = json.loads(
        proposal_file.read_text(encoding="utf-8")
    )
    assert len(proposals_after) == 1


def test_self_improvement_does_not_enable_protected_actions(tmp_path, monkeypatch):
    monkeypatch.setattr(core, "ROOT", tmp_path)

    result = core.SAFE_WORKFLOWS["self_improvement"]()

    for action in (
        "financial_execution",
        "wallet_signing",
        "live_mt5_execution",
        "automatic_production_changes",
    ):
        assert result[action] is False
