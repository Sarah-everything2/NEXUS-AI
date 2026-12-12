import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import json
from integrations.nexus_intelligence.coordinator import run_intelligence_cycle

report = run_intelligence_cycle()

print("\n========== DIVISION RESULTS ==========")

for name, item in report.get("divisions", {}).items():
    print(f"\n{name.upper()}: {item.get('status')}")

    result = item.get("workflow_result", {})

    if result:
        for key in (
            "message", "workflow", "bridge_online",
            "adapter_count", "configured_collections",
            "collection_count", "opportunity_count",
            "verified_engines", "unverified_engines",
            "chain_health", "provider_status",
        ):
            if key in result:
                print(f"  {key}: {json.dumps(result[key], default=str)}")

    if item.get("error"):
        print("  ERROR:", item["error"])

print("\n========== OVERALL ==========")
print("Status:", report.get("overall_status"))
print("Completed:", report.get("completed_workflows"))
print("Failed:", report.get("failed_workflows"))
print("Needs input:", report.get("workflows_needing_input"))

print("\n========== EXECUTION SAFETY ==========")
print(json.dumps(report.get("permissions", {}), indent=2))

print("\nReport: reports/intelligence/latest_intelligence_status.json")
