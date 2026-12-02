import json
import tempfile
import unittest
from io import BytesIO
from pathlib import Path
from unittest.mock import Mock, patch
from urllib.error import HTTPError
from urllib.request import HTTPRedirectHandler, Request

from integrations.security import spiderfoot_adapter as adapter


class SpiderFootRedirectTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.config_path = Path(self.temp_dir.name) / "spiderfoot.json"
        self.addCleanup(self.temp_dir.cleanup)

    def configure(self, **overrides):
        config = {
            "enabled": True,
            "mode": "external_service",
            "base_url": "http://127.0.0.1:5001",
            "require_authorized_asset": True,
            "allow_active_scans": False,
            "timeout_seconds": 15,
        }
        config.update(overrides)
        self.config_path.write_text(json.dumps(config), encoding="utf-8")

    def test_redirect_handler_refuses_redirects(self):
        handler = adapter._NoRedirectHandler()
        request = Request("http://127.0.0.1:5001/")
        result = handler.redirect_request(
            request, None, 302, "Found", {}, "http://example.com/"
        )
        self.assertIsNone(result)

    def test_status_check_does_not_follow_redirect(self):
        self.configure()
        redirect_error = HTTPError(
            "http://127.0.0.1:5001/",
            302,
            "Found",
            {},
            BytesIO(b""),
        )
        opener = Mock()
        opener.open.side_effect = redirect_error

        with patch.object(adapter, "CONFIG", self.config_path):
            with patch.object(adapter, "build_opener", return_value=opener) as build:
                result = adapter.spiderfoot_status()

        self.assertEqual(result["status"], "UNAVAILABLE")
        opener.open.assert_called_once()
        build.assert_called_once()
        handlers = build.call_args.args
        self.assertEqual(len(handlers), 1)
        self.assertIsInstance(handlers[0], HTTPRedirectHandler)

    def test_external_plain_http_is_blocked_before_network_access(self):
        self.configure(base_url="http://example.com:5001")

        with patch.object(adapter, "CONFIG", self.config_path):
            with patch.object(adapter, "build_opener") as build:
                result = adapter.spiderfoot_status()

        self.assertEqual(result["status"], "BLOCKED")
        build.assert_not_called()

    def test_loopback_http_is_allowed_to_attempt_connection(self):
        self.configure()
        response = Mock()
        response.status = 200
        response.__enter__ = Mock(return_value=response)
        response.__exit__ = Mock(return_value=False)
        opener = Mock()
        opener.open.return_value = response

        with patch.object(adapter, "CONFIG", self.config_path):
            with patch.object(adapter, "build_opener", return_value=opener):
                result = adapter.spiderfoot_status()

        self.assertEqual(result["status"], "REACHABLE")
        self.assertTrue(result["local_only"])
        self.assertFalse(result["active_scans_allowed"])
        opener.open.assert_called_once()


if __name__ == "__main__":
    unittest.main()
