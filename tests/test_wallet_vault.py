from contextlib import contextmanager
import tempfile
import unittest
from pathlib import Path

from unittest.mock import patch

from integrations.web3 import wallet_vault as vault


class WinVaultKeyring:
    pass


class FakeKeyring:
    def __init__(self):
        self.values = {}

    def get_keyring(self):
        return WinVaultKeyring()

    def get_password(self, service, account):
        return self.values.get((service, account))

    def set_password(self, service, account, value):
        self.values[(service, account)] = value



@contextmanager
def _closed_test_connection(path):
    import sqlite3
    connection = sqlite3.connect(path)
    try:
        yield connection
        connection.commit()
    except BaseException:
        connection.rollback()
        raise
    finally:
        connection.close()


class WalletVaultTests(unittest.TestCase):

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.db = Path(self.temp.name) / "wallet-vault-test.db"
        self.fake = FakeKeyring()

        self.keyring_patch = patch.object(vault, "keyring", self.fake)
        self.db_patch = patch.object(vault, "DB_PATH", self.db)
        self.keyring_patch.start()
        self.db_patch.start()

        vault.initialize_vault()

    def tearDown(self):
        self.keyring_patch.stop()
        self.db_patch.stop()
        self.temp.cleanup()

    def test_evm_wallet_import_and_verification(self):
        result = vault.import_evm_private_key(
            "0x" + "1" * 64,
            chain="ethereum",
            label="Test EVM"
        )
        self.assertTrue(vault.verify_wallet(result["wallet_id"]))
        self.assertEqual(result["chain"], "ethereum")
        self.assertFalse(result["private_key_exposed"])

    def test_solana_wallet_import_and_verification(self):
        from solders.keypair import Keypair

        test_key = str(Keypair.from_seed(bytes([7] * 32)))
        result = vault.import_solana_keypair(
            test_key,
            label="Test Solana"
        )
        self.assertTrue(vault.verify_wallet(result["wallet_id"]))
        self.assertEqual(result["chain"], "solana")

    def test_wallet_listing_never_returns_private_key(self):
        vault.import_evm_private_key("2" * 64)
        wallets = vault.list_wallets()

        self.assertEqual(len(wallets), 1)
        self.assertNotIn("private_key", wallets[0])
        self.assertNotIn("secret", wallets[0])
        self.assertNotIn("encrypted_secret", wallets[0])

    def test_database_does_not_contain_plaintext_private_key(self):
        private_key = ("3" * 64)
        result = vault.import_evm_private_key(private_key)

        import sqlite3
        with _closed_test_connection(self.db) as connection:
            record = connection.execute("""
                SELECT encrypted_secret
                FROM wallet_vault_wallets
                WHERE wallet_id = ?
            """, (result["wallet_id"],)).fetchone()

        self.assertIsNotNone(record)
        self.assertNotIn(
            bytes.fromhex(private_key),
            record[0]
        )

    def test_invalid_evm_key_rejected(self):
        with self.assertRaises(ValueError):
            vault.import_evm_private_key("not-a-private-key")

    def test_duplicate_wallet_rejected(self):
        key = "4" * 64
        vault.import_evm_private_key(key)

        with self.assertRaises(ValueError):
            vault.import_evm_private_key(key)

    def test_tampered_record_fails_verification(self):
        result = vault.import_evm_private_key("5" * 64)

        import sqlite3
        with _closed_test_connection(self.db) as connection:
            connection.execute("""
                UPDATE wallet_vault_wallets
                SET address = ?
                WHERE wallet_id = ?
            """, ("0x" + "0" * 40, result["wallet_id"]))

        self.assertFalse(vault.verify_wallet(result["wallet_id"]))

    def test_status_does_not_enable_signing(self):
        status = vault.wallet_vault_status()
        self.assertEqual(status["status"], "READY")
        self.assertFalse(status["transaction_signing_enabled"])

    def test_rejects_non_windows_keyring_backend(self):
        class InsecureKeyring:
            pass

        with patch.object(vault.keyring, "get_keyring",
                          return_value=InsecureKeyring()):
            with self.assertRaises(RuntimeError):
                vault.initialize_vault()


if __name__ == "__main__":
    unittest.main()