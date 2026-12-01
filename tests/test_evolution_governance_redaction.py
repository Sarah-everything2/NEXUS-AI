import unittest

from integrations.evolution.governance import redact


class EvolutionRedactionTests(unittest.TestCase):
    def test_api_key_is_redacted(self):
        self.assertNotIn("ABC123", redact("api_key: ABC123"))

    def test_password_is_redacted(self):
        self.assertNotIn("mysecret", redact("password = mysecret"))

    def test_bearer_token_is_redacted(self):
        self.assertNotIn(
            "abc.def.ghi",
            redact("Authorization: Bearer abc.def.ghi"),
        )

    def test_private_key_block_is_redacted(self):
        value = "-----BEGIN PRIVATE KEY-----[PEM CONTENT REDACTED]-----END PRIVATE KEY-----"
        result = redact(value)
        self.assertNotIn("PRIVATE_MATERIAL", result)

    def test_sensitive_dictionary_keys_are_redacted(self):
        result = redact({
            "api-key": "KEY_VALUE",
            "refresh_token": "TOKEN_VALUE",
            "nested": [{"password": "PASSWORD_VALUE"}],
        })
        rendered = repr(result)
        for secret in ("KEY_VALUE", "TOKEN_VALUE", "PASSWORD_VALUE"):
            self.assertNotIn(secret, rendered)

    def test_public_text_is_preserved(self):
        value = "NEXUS public diagnostic report"
        self.assertEqual(redact(value), value)

    def test_non_sensitive_dictionary_values_are_preserved(self):
        value = {"status": "healthy", "count": 3}
        self.assertEqual(redact(value), value)


if __name__ == "__main__":
    unittest.main()
