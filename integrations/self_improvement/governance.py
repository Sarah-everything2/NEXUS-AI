from __future__ import annotations

PROTECTED_ACTIONS = {
    "financial_execution",
    "wallet_signing",
    "wallet_authorization",
    "disable_emergency_stop",
    "change_execution_policy",
    "automatic_production_deployment",
}


def authorize_improvement(action: str) -> dict:
    """
    Only non-financial proposals can enter human review.

    This function never grants execution authorization.
    """

    if action in PROTECTED_ACTIONS:
        return {
            "allowed": False,
            "status": "blocked",
            "reason": "Protected NEXUS action.",
            "human_approval_required": True,
        }

    return {
        "allowed": False,
        "status": "awaiting_review",
        "reason": "Proposal only. No automatic execution.",
        "human_approval_required": True,
    }
