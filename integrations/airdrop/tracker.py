"""Airdrop discovery and eligibility record store; does not submit claims."""
from integrations.external_hub import ROOT, read_json, write_json, emit_event

STORE = ROOT / "data" / "airdrop" / "opportunities.json"

def list_opportunities():
    data = read_json(STORE, {"opportunities": []})
    return {"status": "SUCCESS", "opportunities": data["opportunities"]}

def add_opportunity(name, project_url, eligibility_notes="", deadline=None,
                    claim_url=None, chain=None):
    if not name or not project_url.startswith("https://"):
        raise ValueError("Name and HTTPS project URL are required.")
    data = read_json(STORE, {"opportunities": []})
    item = {
        "name": str(name),
        "project_url": project_url,
        "claim_url": claim_url if claim_url and claim_url.startswith("https://") else None,
        "eligibility_notes": str(eligibility_notes),
        "deadline": deadline,
        "chain": chain,
        "claim_status": "UNVERIFIED",
        "created_by": "NEXUS"
    }
    data["opportunities"].append(item)
    write_json(STORE, data)
    emit_event("airdrop.opportunity_added", {"name": name, "chain": chain})
    return {"status": "SUCCESS", "opportunity": item}

def verify_claim_readiness(name):
    data = read_json(STORE, {"opportunities": []})
    item = next((x for x in data["opportunities"] if x["name"] == name), None)
    if not item:
        return {"status": "NOT_FOUND"}
    return {
        "status": "REVIEW_REQUIRED",
        "project_url": item["project_url"],
        "claim_url": item["claim_url"],
        "message": "Verify official source, wallet, chain, contract and transaction before claiming. No claim was submitted."
    }
