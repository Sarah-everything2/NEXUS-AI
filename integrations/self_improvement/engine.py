from __future__ import annotations

import json
import os
import platform
import sys
import time
import uuid

from pathlib import Path
from typing import Any


class SelfImprovementEngine:
    """
    NEXUS reliability intelligence.

    The engine observes, diagnoses and proposes improvements.
    It does not rewrite production code or authorize financial actions.
    """

    PROTECTED_ACTIONS = {
        "financial_execution",
        "wallet_signing",
        "wallet_authorization",
        "disable_emergency_stop",
        "change_execution_policy",
        "automatic_production_deployment",
    }

    def __init__(self, report_dir: str | Path = "reports/self_improvement"):
        self.report_dir = Path(report_dir)
        self.report_dir.mkdir(parents=True, exist_ok=True)

        self.state_file = self.report_dir / "state.json"
        self.events_file = self.report_dir / "events.jsonl"
        self.proposals_file = self.report_dir / "proposals.json"

        self.state = self._load_state()

    def _load_state(self) -> dict[str, Any]:
        if not self.state_file.exists():
            return {
                "schema_version": 1,
                "created_at": time.time(),
                "last_run": None,
                "runs": 0,
                "failures": 0,
                "proposals": 0,
            }

        try:
            return json.loads(self.state_file.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return {
                "schema_version": 1,
                "created_at": time.time(),
                "last_run": None,
                "runs": 0,
                "failures": 0,
                "proposals": 0,
                "state_recovered": True,
            }

    def _save_state(self) -> None:
        temporary = self.state_file.with_suffix(".tmp")
        temporary.write_text(
            json.dumps(self.state, indent=2),
            encoding="utf-8",
        )
        temporary.replace(self.state_file)

    def record_event(
        self,
        category: str,
        message: str,
        severity: str = "info",
        metadata: dict[str, Any] | None = None,
    ) -> dict[str, Any]:

        event = {
            "id": str(uuid.uuid4()),
            "timestamp": time.time(),
            "category": category,
            "severity": severity,
            "message": message,
            "metadata": metadata or {},
        }

        with self.events_file.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(event, default=str) + "\n")

        if severity in {"error", "critical"}:
            self.state["failures"] = self.state.get("failures", 0) + 1

        self._save_state()
        return event

    def propose(
        self,
        title: str,
        description: str,
        action: str = "code_change",
        evidence: dict[str, Any] | None = None,
    ) -> dict[str, Any]:

        protected = action in self.PROTECTED_ACTIONS

        proposal = {
            "id": str(uuid.uuid4()),
            "created_at": time.time(),
            "title": title,
            "description": description,
            "action": action,
            "evidence": evidence or {},
            "status": "blocked" if protected else "awaiting_review",
            "requires_human_approval": True,
            "automatic_execution": False,
        }

        existing = []
        if self.proposals_file.exists():
            try:
                existing = json.loads(
                    self.proposals_file.read_text(encoding="utf-8")
                )
            except (OSError, json.JSONDecodeError):
                existing = []

        existing.append(proposal)

        temporary = self.proposals_file.with_suffix(".tmp")
        temporary.write_text(json.dumps(existing, indent=2), encoding="utf-8")
        temporary.replace(self.proposals_file)

        self.state["proposals"] = len(existing)
        self._save_state()

        return proposal

    def health_snapshot(self) -> dict[str, Any]:
        return {
            "timestamp": time.time(),
            "platform": platform.platform(),
            "python": sys.version,
            "python_executable": sys.executable,
            "project_root": str(Path.cwd()),
            "github_token_configured": bool(
                os.environ.get("GITHUB_TOKEN")
                or os.environ.get("GH_TOKEN")
            ),
            "financial_actions_authorized": False,
            "automatic_production_changes": False,
            "emergency_stop_changes_permitted": False,
        }

    def run(self) -> dict[str, Any]:
        snapshot = self.health_snapshot()

        self.state["runs"] = self.state.get("runs", 0) + 1
        self.state["last_run"] = time.time()

        self.record_event(
            category="health_snapshot",
            message="NEXUS reliability health snapshot completed.",
            metadata=snapshot,
        )

        self._save_state()

        return {
            "status": "success",
            "health": snapshot,
            "state": self.state,
        }
