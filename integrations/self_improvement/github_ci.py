from __future__ import annotations

import json
import os
import urllib.error
import urllib.request

from typing import Any


class GitHubCIIntelligence:
    """Read-only GitHub Actions failure collector."""

    API = "https://api.github.com"

    def __init__(self, repository: str, token: str | None = None):
        self.repository = repository
        self.token = token or os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN")

    def _request(self, endpoint: str) -> dict[str, Any]:
        if not self.token:
            raise RuntimeError("GITHUB_TOKEN or GH_TOKEN is required.")

        request = urllib.request.Request(
            f"{self.API}{endpoint}",
            headers={
                "Accept": "application/vnd.github+json",
                "Authorization": f"Bearer {self.token}",
                "X-GitHub-Api-Version": "2022-11-28",
                "User-Agent": "NEXUS-Self-Improvement",
            },
        )

        try:
            with urllib.request.urlopen(request, timeout=25) as response:
                return json.loads(response.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            body = exc.read().decode("utf-8", errors="replace")
            raise RuntimeError(
                f"GitHub API returned HTTP {exc.code}: {body[:500]}"
            ) from exc

    def collect_failures(self, limit: int = 20) -> dict[str, Any]:
        if not 1 <= limit <= 100:
            raise ValueError("limit must be between 1 and 100.")

        endpoint = (
            f"/repos/{self.repository}/actions/runs"
            f"?per_page={limit}"
        )

        data = self._request(endpoint)
        failures = []

        for run in data.get("workflow_runs", []):
            if run.get("conclusion") not in {
                "failure",
                "timed_out",
                "action_required",
            }:
                continue

            jobs_endpoint = (
                f"/repos/{self.repository}/actions/runs/"
                f"{run['id']}/jobs?per_page=100"
            )

            jobs_data = self._request(jobs_endpoint)

            failed_jobs = [
                {
                    "name": job.get("name"),
                    "conclusion": job.get("conclusion"),
                    "steps": [
                        {
                            "name": step.get("name"),
                            "conclusion": step.get("conclusion"),
                        }
                        for step in job.get("steps", [])
                        if step.get("conclusion") == "failure"
                    ],
                }
                for job in jobs_data.get("jobs", [])
                if job.get("conclusion") in {
                    "failure",
                    "timed_out",
                    "action_required",
                }
            ]

            failures.append({
                "run_id": run.get("id"),
                "name": run.get("name"),
                "branch": run.get("head_branch"),
                "commit": run.get("head_sha"),
                "conclusion": run.get("conclusion"),
                "created_at": run.get("created_at"),
                "html_url": run.get("html_url"),
                "failed_jobs": failed_jobs,
            })

        return {
            "repository": self.repository,
            "runs_examined": len(data.get("workflow_runs", [])),
            "failure_count": len(failures),
            "failures": failures,
        }
