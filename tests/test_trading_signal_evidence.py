import unittest

from unittest.mock import patch

from integrations.trading_intelligence import engine, pipeline
from integrations.trading_intelligence.engine import (
    _build_unified_signal_evidence,
    analyze_market_setup,
)


class UnifiedSignalEvidenceTests(unittest.TestCase):
    def test_preserves_market_score_without_inventing_combined_score(self):
        result = _build_unified_signal_evidence({
            "score": 72.5,
            "classification": "WATCH",
            "reasons": ["positive momentum"],
            "risk_flags": ["low_liquidity"],
            "trade_instruction": False,
        })

        self.assertEqual(result["market_score"], 72.5)
        self.assertEqual(result["market_classification"], "WATCH")
        self.assertIsNone(result["combined_score"])
        self.assertIsNone(result["combined_classification"])
        self.assertEqual(result["evidence_sources"][0]["source"], "market")

    def test_keeps_chain_sources_and_counts_separate(self):
        result = _build_unified_signal_evidence(
            {"score": 60, "classification": "NEUTRAL"},
            solana_intelligence={
                "status": "OK",
                "events_analyzed": 4,
                "wallet_activity_matches": 2,
                "read_only": True,
                "execution": False,
            },
            evm_intelligence=[
                {
                    "chain": "base",
                    "analysis": {"candidate": True},
                    "execution": False,
                },
                {
                    "chain": "ethereum",
                    "analysis": {"candidate": False},
                    "execution": False,
                },
            ],
            persisted_chain_analysis={
                "status": "OK",
                "chain": "bsc",
                "stream": "swaps",
                "events_analyzed": 8,
                "decoded_transfers": 3,
                "decoded_swaps": 2,
                "verified_swaps": 1,
                "watched_wallet_matches": 2,
                "market_scores": 1,
                "read_only": True,
                "transactions_submitted": False,
            },
        )

        by_source = {
            item["source"]: item
            for item in result["evidence_sources"]
        }

        self.assertEqual(by_source["solana"]["observations"], 4)
        self.assertEqual(by_source["solana"]["wallet_activity_matches"], 2)
        self.assertEqual(by_source["evm_legacy"]["observations"], 2)
        self.assertEqual(
            by_source["evm_legacy"]["chains"], ["base", "ethereum"]
        )
        self.assertEqual(
            by_source["evm_legacy"]["candidate_observations"], 1
        )
        self.assertEqual(
            by_source["persisted_chain_events"]["decoded_swaps"], 2
        )
        self.assertEqual(
            by_source["persisted_chain_events"]["verified_swaps"], 1
        )

    def test_wallet_candidate_is_not_an_execution_instruction(self):
        result = _build_unified_signal_evidence(
            {"score": 50, "classification": "NEUTRAL"},
            wallet_intelligence={
                "candidate": True,
                "side": "unknown",
                "execution": False,
            },
        )

        wallet = result["evidence_sources"][1]
        self.assertEqual(wallet["candidate_observations"], 1)
        self.assertFalse(wallet["execution"])
        self.assertFalse(result["trade_instruction"])
        self.assertFalse(result["execution_authorized"])

    def test_rejects_malformed_source_shapes(self):
        with self.assertRaises(ValueError):
            _build_unified_signal_evidence(
                {"score": 50, "classification": "NEUTRAL"},
                solana_intelligence=[],
            )

        with self.assertRaises(ValueError):
            _build_unified_signal_evidence(
                {"score": 50, "classification": "NEUTRAL"},
                evm_intelligence={},
            )

    def test_execution_guarantees_are_always_disabled(self):
        result = _build_unified_signal_evidence(
            {"score": 80, "classification": "STRONG"}
        )

        self.assertFalse(result["execution"])
        self.assertFalse(result["execution_authorized"])
        self.assertFalse(result["trade_instruction"])


if __name__ == "__main__":
    unittest.main()


class UnifiedEngineIntegrationTests(unittest.TestCase):
    def test_all_intelligence_sources_reach_unified_engine_output(self):
        market_result = {
            "score": 74,
            "classification": "WATCH",
            "reasons": ["momentum"],
            "risk_flags": [],
            "trade_instruction": False,
        }
        wallet_result = {
            "candidate": True,
            "side": "unknown",
            "execution": False,
            "notice": "Identity not independently verified.",
        }
        solana_result = {
            "status": "OK",
            "events_analyzed": 3,
            "wallet_activity_matches": 1,
            "read_only": True,
            "execution": False,
        }
        persisted_result = {
            "status": "OK",
            "chain": "base",
            "stream": "swaps",
            "events_analyzed": 5,
            "decoded_transfers": 1,
            "decoded_swaps": 2,
            "verified_swaps": 1,
            "watched_wallet_matches": 1,
            "market_scores": 1,
            "read_only": True,
            "execution": False,
            "transactions_submitted": False,
        }

        def analyzer_side_effect(tool_name, payload):
            if tool_name == "trading_analyze_wallet_event":
                return wallet_result
            if tool_name == "trading_analyze_solana_wallet_events":
                return solana_result
            raise AssertionError(f"Unexpected analyzer: {tool_name}")

        with (
            patch.object(engine, "score_market_signal", return_value=market_result),
            patch.object(
                engine, "_run_existing_analyzer",
                side_effect=analyzer_side_effect,
            ),
            patch.object(
                pipeline, "analyze_chain_events",
                return_value=persisted_result,
            ) as chain_analysis,
        ):
            result = analyze_market_setup(
                {"symbol": "TEST"},
                wallet_event={"wallet": "wallet-a"},
                solana_events={"watchlist": ["wallet-b"]},
                evm_events=[{"chain": "base", "wallet": "wallet-c"}],
                chain_event_request={
                    "chain": "base",
                    "stream": "swaps",
                    "watchlist": ["wallet-c"],
                },
            )

        evidence = result["unified_signal_evidence"]
        by_source = {
            item["source"]: item
            for item in evidence["evidence_sources"]
        }

        self.assertEqual(evidence["market_score"], 74)
        self.assertEqual(by_source["wallet"]["candidate_observations"], 1)
        self.assertEqual(by_source["solana"]["observations"], 3)
        self.assertEqual(by_source["evm_legacy"]["observations"], 1)
        self.assertEqual(
            by_source["persisted_chain_events"]["verified_swaps"], 1
        )
        chain_analysis.assert_called_once()
        self.assertEqual(result["status"], "ANALYSIS_ONLY")
        self.assertFalse(result["trade_instruction"])
        self.assertFalse(result["execution_authorized"])
        self.assertFalse(result["execution"])


if __name__ == "__main__":
    unittest.main()
