import unittest

from integrations.media_generation.client import (
    validate_local_endpoint,
    request_json,
)


class TestLocalMediaGeneration(unittest.TestCase):

    def test_default_endpoint_is_loopback(self):
        self.assertEqual(
            validate_local_endpoint("http://127.0.0.1:8188"),
            "http://127.0.0.1:8188",
        )

    def test_localhost_is_allowed(self):
        self.assertEqual(
            validate_local_endpoint("http://localhost:8188"),
            "http://localhost:8188",
        )

    def test_remote_endpoint_is_rejected(self):
        with self.assertRaises(ValueError):
            validate_local_endpoint("http://example.com:8188")

    def test_non_loopback_ip_is_rejected(self):
        with self.assertRaises(ValueError):
            validate_local_endpoint("http://192.168.1.10:8188")

    def test_https_endpoint_is_rejected(self):
        with self.assertRaises(ValueError):
            validate_local_endpoint("https://127.0.0.1:8188")

    def test_endpoint_with_credentials_is_rejected(self):
        with self.assertRaises(ValueError):
            validate_local_endpoint("http://user:password@127.0.0.1:8188")

    def test_arbitrary_hostname_is_rejected(self):
        with self.assertRaises(ValueError):
            validate_local_endpoint("http://example.com:8188")

    def test_invalid_port_is_rejected(self):
        with self.assertRaises(ValueError):
            validate_local_endpoint("http://127.0.0.1:99999")

    def test_zero_port_is_rejected(self):
        with self.assertRaises(ValueError):
            validate_local_endpoint("http://127.0.0.1:0")

    def test_ipv6_loopback_is_allowed(self):
        self.assertEqual(
            validate_local_endpoint("http://[::1]:8188"),
            "http://[::1]:8188",
        )

    def test_api_path_rejects_traversal(self):
        with self.assertRaises(ValueError):
            request_json("/../external")

    def test_api_path_rejects_absolute_url(self):
        with self.assertRaises(ValueError):
            request_json("//example.com/prompt")


if __name__ == "__main__":
    unittest.main()
