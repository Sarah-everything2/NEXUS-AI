"""Persistent EVM transaction intents. No signing or submission."""
import uuid
from pathlib import Path
from integrations.external_hub import read_json, write_json, emit_event
from integrations.external_hub.web3_bridge import validate_transaction

STORE = Path(__file__).resolve().parents[2] / "data" / "web3" / "transaction_intents.json"

def create_transaction_intent(chain_id, sender, destination,
                              value_wei=0, data="0x"):
    validated = validate_transaction(
        chain_id, sender, destination, value_wei, data
    )

    if validated.get("status") != "VALIDATION_ONLY":
        return validated

    record = {
        "id": str(uuid.uuid4()),
        "transaction": validated,
        "status": "AWAITING_APPROVAL",
        "signing_status": "NOT_SIGNED",
        "submission_status": "NOT_SUBMITTED"
    }

    saved = read_json(STORE, {"intents": []})
    saved["intents"].append(record)
    write_json(STORE, saved)

    emit_event("web3.transaction_intent_created", {
        "intent_id": record["id"],
        "chain_id": validated["chain_id"],
        "destination": validated["to"]
    })

    return {"status": "SUCCESS", "intent": record}

def list_transaction_intents(limit=50):
    saved = read_json(STORE, {"intents": []})
    try:
        limit = max(1, min(int(limit), 200))
    except (ValueError, TypeError):
        limit = 50

    return {
        "status": "SUCCESS",
        "intents": saved["intents"][-limit:]
    }

def approve_transaction_intent(intent_id, approval_reference):
    if not approval_reference:
        return {"status": "BLOCKED", "reason": "Approval reference required."}

    saved = read_json(STORE, {"intents": []})

    for record in saved["intents"]:
        if record["id"] == intent_id:
            if record["status"] != "AWAITING_APPROVAL":
                return {
                    "status": "BLOCKED",
                    "reason": "Intent is not awaiting approval."
                }

            record["status"] = "APPROVED_NOT_SIGNED"
            record["approval_reference"] = str(approval_reference)

            write_json(STORE, saved)

            emit_event("web3.transaction_intent_approved", {
                "intent_id": intent_id
            })

            return {
                "status": "SUCCESS",
                "intent": record,
                "message": "Approved for the next controlled stage. Not signed or submitted."
            }

    return {"status": "NOT_FOUND"}
