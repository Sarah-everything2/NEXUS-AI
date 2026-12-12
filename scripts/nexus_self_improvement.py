from __future__ import annotations

import argparse
import json
import os

from pathlib import Path
import sys

# Ensure direct execution from scripts/ can import project packages.
PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from integrations.self_improvement.engine import SelfImprovementEngine
from integrations.self_improvement.dependencies import capture_dependency_lock
from integrations.self_improvement.github_ci import GitHubCIIntelligence


def main() -> int:
    parser = argparse.ArgumentParser(
        description="NEXUS Self-Improvement and Reliability"
    )

    parser.add_argument(
        "command",
        choices=["health", "dependencies", "github-failures", "all"],
        nargs="?",
        default="all",
    )

    parser.add_argument(
        "--repository",
        default=os.environ.get(
            "NEXUS_GITHUB_REPOSITORY",
            "Sarah-everything2/NEXUS-AI",
        ),
    )

    parser.add_argument("--limit", type=int, default=20)

    args = parser.parse_args()

    engine = SelfImprovementEngine()
    output = {}

    if args.command in {"health", "all"}:
        output["health"] = engine.run()

    if args.command in {"dependencies", "all"}:
        output["dependencies"] = capture_dependency_lock()

    if args.command in {"github-failures", "all"}:
        if os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN"):
            intelligence = GitHubCIIntelligence(args.repository)
            failures = intelligence.collect_failures(args.limit)

            output["github_ci"] = failures

            for failure in failures["failures"]:
                engine.record_event(
                    category="github_ci_failure",
                    severity="error",
                    message=f"GitHub Actions failure: {failure['name']}",
                    metadata=failure,
                )

                engine.propose(
                    title=f"Investigate CI failure: {failure['name']}",
                    description=(
                        "Review the failed workflow and job evidence. "
                        "Prepare a corrective patch for isolated validation."
                    ),
                    action="code_change",
                    evidence=failure,
                )
        else:
            output["github_ci"] = {
                "status": "skipped",
                "reason": "No GITHUB_TOKEN or GH_TOKEN configured.",
            }

    report = Path("reports/self_improvement/latest_report.json")
    report.parent.mkdir(parents=True, exist_ok=True)
    report.write_text(json.dumps(output, indent=2, default=str), encoding="utf-8")

    print(json.dumps(output, indent=2, default=str))
    print(f"\nReport saved: {report}")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
