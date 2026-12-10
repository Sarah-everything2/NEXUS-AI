import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

from dashboard import auth


class NotificationAPITests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp_dir = tempfile.TemporaryDirectory()
        cls.root = Path(cls.temp_dir.name)

        cls.original_auth_db = auth.DB_PATH
        cls.original_notification_db = os.environ.get(
            "NEXUS_NOTIFICATIONS_DB"
        )

        auth.DB_PATH = cls.root / "auth.db"
        os.environ["NEXUS_NOTIFICATIONS_DB"] = str(
            cls.root / "notifications.db"
        )

        from dashboard.app import app
        from integrations.notifications import store

        cls.store = store
        cls.client_a = TestClient(app)
        cls.client_b = TestClient(app)
        cls.anonymous = TestClient(app)

        cls.user_a = auth.register_user(
            "notification-a@example.com",
            "Notification-Test-Password-A"
        )
        cls.user_b = auth.register_user(
            "notification-b@example.com",
            "Notification-Test-Password-B"
        )

        for client, email, password in (
            (
                cls.client_a,
                "notification-a@example.com",
                "Notification-Test-Password-A",
            ),
            (
                cls.client_b,
                "notification-b@example.com",
                "Notification-Test-Password-B",
            ),
        ):
            response = client.post(
                "/auth/login",
                json={"email": email, "password": password},
            )
            if response.status_code != 200:
                raise RuntimeError(
                    "Could not establish isolated API test session: "
                    + response.text
                )

    @classmethod
    def tearDownClass(cls):
        cls.client_a.close()
        cls.client_b.close()
        cls.anonymous.close()

        auth.DB_PATH = cls.original_auth_db

        if cls.original_notification_db is None:
            os.environ.pop("NEXUS_NOTIFICATIONS_DB", None)
        else:
            os.environ["NEXUS_NOTIFICATIONS_DB"] = (
                cls.original_notification_db
            )

        cls.temp_dir.cleanup()

    def csrf_headers(self, client):
        token = client.cookies.get("nexus_csrf")
        self.assertTrue(token)
        return {"X-CSRF-Token": token}

    def create_notification(self, user_id, event_id):
        return self.store.create_notification(
            user_id,
            "system",
            "Test notification",
            "Notification API test message",
            event_id=event_id,
            channels=("dashboard",),
        )

    def test_anonymous_requests_are_rejected(self):
        response = self.anonymous.get("/api/notifications")
        self.assertEqual(response.status_code, 401)

        response = self.anonymous.get("/api/notifications/push/config")
        self.assertEqual(response.status_code, 401)

    def test_notifications_are_user_scoped(self):
        self.create_notification(self.user_a["id"], "api-user-a")
        self.create_notification(self.user_b["id"], "api-user-b")

        response_a = self.client_a.get("/api/notifications")
        response_b = self.client_b.get("/api/notifications")

        self.assertEqual(response_a.status_code, 200)
        self.assertEqual(response_b.status_code, 200)

        events_a = {
            item["event_id"]
            for item in response_a.json()["notifications"]
        }
        events_b = {
            item["event_id"]
            for item in response_b.json()["notifications"]
        }

        self.assertIn("api-user-a", events_a)
        self.assertNotIn("api-user-b", events_a)
        self.assertIn("api-user-b", events_b)
        self.assertNotIn("api-user-a", events_b)

    def test_mark_read_requires_csrf(self):
        result = self.create_notification(
            self.user_a["id"], "api-csrf-read"
        )

        response = self.client_a.post(
            "/api/notifications/read",
            json={"notification_id": result["notification_id"]},
        )

        self.assertEqual(response.status_code, 403)

    def test_mark_read_rejects_invalid_csrf(self):
        result = self.create_notification(
            self.user_a["id"], "api-invalid-csrf"
        )

        response = self.client_a.post(
            "/api/notifications/read",
            json={"notification_id": result["notification_id"]},
            headers={"X-CSRF-Token": "incorrect-token"},
        )

        self.assertEqual(response.status_code, 403)

    def test_user_can_mark_own_notification_read(self):
        result = self.create_notification(
            self.user_a["id"], "api-valid-read"
        )

        response = self.client_a.post(
            "/api/notifications/read",
            json={"notification_id": result["notification_id"]},
            headers=self.csrf_headers(self.client_a),
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["status"], "READ")

    def test_user_cannot_mark_another_users_notification_read(self):
        result = self.create_notification(
            self.user_a["id"], "api-cross-user-read"
        )

        response = self.client_b.post(
            "/api/notifications/read",
            json={"notification_id": result["notification_id"]},
            headers=self.csrf_headers(self.client_b),
        )

        self.assertEqual(response.status_code, 404)

    def test_preference_update_requires_csrf(self):
        response = self.client_a.post(
            "/api/notifications/preferences",
            json={
                "category": "system",
                "channel": "desktop",
                "enabled": True,
            },
        )

        self.assertEqual(response.status_code, 403)

    def test_preferences_are_user_scoped(self):
        response = self.client_a.post(
            "/api/notifications/preferences",
            json={
                "category": "system",
                "channel": "desktop",
                "enabled": True,
            },
            headers=self.csrf_headers(self.client_a),
        )

        self.assertEqual(response.status_code, 200)

        prefs_a = self.store.get_preferences(self.user_a["id"])
        prefs_b = self.store.get_preferences(self.user_b["id"])

        self.assertTrue(
            any(
                item["category"] == "system"
                and item["channel"] == "desktop"
                and item["enabled"] == 1
                for item in prefs_a
            )
        )
        self.assertFalse(prefs_b)

    def test_push_configuration_never_exposes_private_key(self):
        env = {
            "NEXUS_WEBPUSH_VAPID_PUBLIC_KEY": "public-test-key",
            "NEXUS_WEBPUSH_VAPID_PRIVATE_KEY": "private-test-secret",
            "NEXUS_WEBPUSH_VAPID_SUBJECT": "mailto:test@example.com",
        }

        with patch.dict(os.environ, env):
            with patch(
                "integrations.notifications.api.importlib.util.find_spec",
                return_value=object(),
            ):
                response = self.client_a.get(
                    "/api/notifications/push/config"
                )

        self.assertEqual(response.status_code, 200)
        data = response.json()

        self.assertTrue(data["enabled"])
        self.assertEqual(data["public_key"], "public-test-key")
        self.assertNotIn("private_key", data)
        self.assertNotIn("private-test-secret", response.text)

    def test_push_configuration_disabled_without_complete_setup(self):
        env = {
            "NEXUS_WEBPUSH_VAPID_PUBLIC_KEY": "public-test-key",
            "NEXUS_WEBPUSH_VAPID_PRIVATE_KEY": "",
            "NEXUS_WEBPUSH_VAPID_SUBJECT": "",
        }

        with patch.dict(os.environ, env):
            with patch(
                "integrations.notifications.api.importlib.util.find_spec",
                return_value=None,
            ):
                response = self.client_a.get(
                    "/api/notifications/push/config"
                )

        self.assertEqual(response.status_code, 200)
        data = response.json()

        self.assertFalse(data["enabled"])
        self.assertIsNone(data["public_key"])

    def test_subscription_registration_rejects_unconfigured_push(self):
        with patch(
            "integrations.notifications.api._public_push_configuration",
            return_value={
                "enabled": False,
                "public_key": None,
                "dependency_installed": False,
                "vapid_configured": False,
            },
        ):
            response = self.client_a.post(
                "/api/notifications/push/subscriptions",
                json={"subscription": {}},
                headers=self.csrf_headers(self.client_a),
            )

        self.assertEqual(response.status_code, 503)

    def test_subscription_endpoint_validation(self):
        with self.assertRaises(ValueError):
            self.store.save_push_subscription(
                self.user_a["id"],
                {
                    "endpoint": "https://127.0.0.1/private",
                    "keys": {
                        "p256dh": "A" * 40,
                        "auth": "B" * 20,
                    },
                },
            )

    def test_subscription_deletion_cannot_cross_users(self):
        subscription = {
            "endpoint": (
                "https://fcm.googleapis.com/fcm/send/"
                "notification-api-test"
            ),
            "keys": {
                "p256dh": "A" * 40,
                "auth": "B" * 20,
            },
        }

        self.store.save_push_subscription(
            self.user_a["id"], subscription
        )

        saved = self.store.list_push_subscriptions(
            self.user_a["id"]
        )
        subscription_id = saved[0]["id"]

        response = self.client_b.post(
            "/api/notifications/push/unsubscribe",
            json={"subscription_id": subscription_id},
            headers=self.csrf_headers(self.client_b),
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["status"], "NOT_FOUND")

        remaining = self.store.list_push_subscriptions(
            self.user_a["id"]
        )
        self.assertEqual(len(remaining), 1)

    def test_write_endpoints_reject_extra_fields(self):
        response = self.client_a.post(
            "/api/notifications/preferences",
            json={
                "category": "system",
                "channel": "desktop",
                "enabled": True,
                "unexpected": "value",
            },
            headers=self.csrf_headers(self.client_a),
        )

        self.assertEqual(response.status_code, 422)

    def test_invalid_read_identifier_is_rejected(self):
        response = self.client_a.post(
            "/api/notifications/read",
            json={"notification_id": -1},
            headers=self.csrf_headers(self.client_a),
        )

        self.assertEqual(response.status_code, 422)


if __name__ == "__main__":
    unittest.main()
