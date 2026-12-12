import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from integrations.web3 import execution_authorization as gate


class ExecutionAuthorizationTests(unittest.TestCase):
    def test_empty_authorization_is_denied(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "autonomy.json").write_text(json.dumps({
                "safety": {
                    "automatic_financial_actions": True,
                    "preserve_emergency_stop": True,
                    "require_emergency_stop_check": True,
                }
            }), encoding="utf-8")
            (root / "auth.json").write_text(json.dumps({
                "enabled": False, "emergency_stop": True,
                "authorizations": [],
                "limits": {
                    "max_position_notional_usd": "100",
                    "max_total_exposure_usd": "100",
                    "max_daily_loss_usd": "10",
                    "max_slippage_bps": 100,
                    "require_simulation": True,
                    "require_verified_chain_id": True,
                },
            }), encoding="utf-8")
            with patch.object(gate, "_POLICY_PATH", root / "autonomy.json"), \
                 patch.object(gate, "_AUTH_PATH", root / "auth.json"):
                with self.assertRaises(gate.ExecutionAuthorizationError):
                    gate.authorize_transaction(
                        wallet_id="w1", chain="ethereum", asset="ETH", venue="dex",
                        notional_usd="10", daily_loss_usd="0", total_exposure_usd="0",
                        slippage_bps=10, simulation_passed=True, chain_id_verified=True,
                    )

    def test_unknown_chain_is_denied(self):
        with self.assertRaises(gate.ExecutionAuthorizationError):
            gate.authorize_transaction(
                wallet_id="w1", chain="unknown", asset="X", venue="dex",
                notional_usd="1", daily_loss_usd="0", total_exposure_usd="0",
                slippage_bps=1, simulation_passed=True, chain_id_verified=True,
            )


    def test_missing_emergency_stop_state_is_denied(self):
        with self.assertRaises(gate.ExecutionAuthorizationError):
            gate.authorize_transaction(
                wallet_id="w1", chain="ethereum", asset="ETH", venue="dex",
                notional_usd="1", daily_loss_usd="0", total_exposure_usd="0",
                slippage_bps=1, simulation_passed=True, chain_id_verified=True,
            )

    def test_non_boolean_emergency_stop_state_is_denied(self):
        for value in (None, 0, 1, "false"):
            with self.subTest(value=value):
                with self.assertRaises(gate.ExecutionAuthorizationError):
                    gate.authorize_transaction(
                        wallet_id="w1", chain="ethereum", asset="ETH", venue="dex",
                        notional_usd="1", daily_loss_usd="0", total_exposure_usd="0",
                        slippage_bps=1, simulation_passed=True,
                        chain_id_verified=True, emergency_stop_active=value,
                    )

    def test_active_emergency_stop_is_denied(self):
        with self.assertRaises(gate.ExecutionAuthorizationError):
            gate.authorize_transaction(
                wallet_id="w1", chain="ethereum", asset="ETH", venue="dex",
                notional_usd="1", daily_loss_usd="0", total_exposure_usd="0",
                slippage_bps=1, simulation_passed=True, chain_id_verified=True,
                emergency_stop_active=True,
            )


    def test_repository_policy_keeps_automatic_financial_actions_disabled(self):
        policy = json.loads(
            gate._POLICY_PATH.read_text(encoding="utf-8-sig")
        )
        self.assertIs(
            policy.get("safety", {}).get("automatic_financial_actions"),
            False,
        )

    def test_disabled_financial_actions_are_denied(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            policy_path = root / "autonomy.json"
            auth_path = root / "auth.json"

            policy_path.write_text(json.dumps({
                "safety": {
                    "automatic_financial_actions": False,
                    "preserve_emergency_stop": True,
                    "require_emergency_stop_check": True,
                }
            }), encoding="utf-8")

            auth_path.write_text(json.dumps({
                "enabled": True,
                "emergency_stop": False,
                "authorizations": [{
                    "enabled": True,
                    "wallet_id": "w1",
                    "chain": "ethereum",
                    "asset": "ETH",
                    "venue": "dex",
                }],
                "limits": {
                    "max_position_notional_usd": "100",
                    "max_total_exposure_usd": "100",
                    "max_daily_loss_usd": "10",
                    "max_slippage_bps": 100,
                    "require_simulation": True,
                    "require_verified_chain_id": True,
                },
            }), encoding="utf-8")

            with patch.object(gate, "_POLICY_PATH", policy_path), \
                 patch.object(gate, "_AUTH_PATH", auth_path):
                with self.assertRaisesRegex(
                    gate.ExecutionAuthorizationError,
                    "Automatic financial actions are disabled",
                ):
                    gate.authorize_transaction(
                        wallet_id="w1",
                        chain="ethereum",
                        asset="ETH",
                        venue="dex",
                        notional_usd="10",
                        daily_loss_usd="0",
                        total_exposure_usd="0",
                        slippage_bps=10,
                        simulation_passed=True,
                        chain_id_verified=True,
                        emergency_stop_active=False,
                    )


if __name__ == "__main__":
    unittest.main()
