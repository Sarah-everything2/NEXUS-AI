import pytest

from integrations.web3 import solana_scanner as scanner

SIGNATURE = "A" * 64
OWNER = "B" * 32
MINT_A = "C" * 32
MINT_B = "D" * 32


def make_transaction(*, failed=False, pre=None, post=None):
    return {
        "slot": 500,
        "blockTime": 123456,
        "transaction": {"message": {"instructions": []}},
        "meta": {
            "err": {"InstructionError": [0, "Custom"]} if failed else None,
            "fee": 5000,
            "preTokenBalances": pre or [],
            "postTokenBalances": post or [],
        },
    }


def balance(mint, amount, index=0):
    return {
        "accountIndex": index,
        "mint": mint,
        "owner": OWNER,
        "uiTokenAmount": {"amount": str(amount), "decimals": 6},
    }


def test_decodes_token_balance_increase():
    result = scanner.decode_solana_transaction(
        SIGNATURE,
        make_transaction(
            pre=[balance(MINT_A, 100)],
            post=[balance(MINT_A, 250)],
        ),
    )
    assert result["status"] == "SUCCESS"
    assert result["token_balance_changes"][0]["raw_delta"] == 150
    assert result["trade_direction"] == "unknown"
    assert result["trade_direction_verified"] is False
    assert result["possible_swap_pattern"] is False


def test_possible_swap_pattern_requires_two_changed_mints():
    result = scanner.decode_solana_transaction(
        SIGNATURE,
        make_transaction(
            pre=[balance(MINT_A, 100), balance(MINT_B, 500, 1)],
            post=[balance(MINT_A, 300), balance(MINT_B, 200, 1)],
        ),
    )
    assert result["possible_swap_pattern"] is True
    assert result["trade_direction"] == "unknown"
    assert len(result["token_balance_changes"]) == 2


def test_failed_transaction_is_not_a_swap():
    result = scanner.decode_solana_transaction(
        SIGNATURE,
        make_transaction(
            failed=True,
            pre=[balance(MINT_A, 100), balance(MINT_B, 500, 1)],
            post=[balance(MINT_A, 300), balance(MINT_B, 200, 1)],
        ),
    )
    assert result["status"] == "FAILED"
    assert result["possible_swap_pattern"] is False


def test_rejects_invalid_token_balance_amount():
    bad = balance(MINT_A, 100)
    bad["uiTokenAmount"]["amount"] = "-100"
    with pytest.raises(scanner.Web3ProviderError):
        scanner.decode_solana_transaction(
            SIGNATURE, make_transaction(post=[bad])
        )


def test_rejects_invalid_signature():
    with pytest.raises(ValueError):
        scanner.get_solana_transaction("not-a-valid-signature")


def test_fetches_finalized_transaction(monkeypatch):
    captured = {}

    def fake_request(method, url, *, json_body=None):
        captured["method"] = method
        captured["url"] = url
        captured["body"] = json_body
        return {
            "jsonrpc": "2.0",
            "id": 1,
            "result": make_transaction(),
        }

    monkeypatch.setattr(scanner, "_bounded_request", fake_request)
    result = scanner.get_solana_transaction(SIGNATURE)

    assert result["status"] == "SUCCESS"
    assert captured["body"]["method"] == "getTransaction"
    assert captured["body"]["params"][1]["commitment"] == "finalized"
    assert captured["body"]["params"][1]["encoding"] == "jsonParsed"
    assert result["transactions_submitted"] is False
