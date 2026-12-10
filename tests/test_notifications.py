import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from integrations.notifications import store
from integrations.notifications import dispatcher


class NotificationStoreTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.db_path = Path(self.temp.name) / "notifications_test.db"
        self.path_patch = patch.object(
            store,
            "_database_path",
            return_value=self.db_path,
        )
        self.path_patch.start()
        store.initialize()

    def tearDown(self):
        self.path_patch.stop()
        self.temp.cleanup()

    def test_notification_creation(self):
        result = store.create_notification(
            1,
            "system",
            "Test title",
            "Test message",
            event_id="test-event-1",
        )

        self.assertTrue(result["created"])
        self.assertFalse(result["duplicate"])
        self.assertGreater(result["notification_id"], 0)

        items = store.list_notifications(1)
        self.assertEqual(len(items), 1)
        self.assertEqual(items[0]["title"], "Test title")

    def test_duplicate_event_is_idempotent(self):
        first = store.create_notification(
            1, "system", "Title", "Message",
            event_id="duplicate-event",
        )
        second = store.create_notification(
            1, "system", "Different title", "Different message",
            event_id="duplicate-event",
        )

        self.assertTrue(first["created"])
        self.assertTrue(second["duplicate"])
        self.assertEqual(
            first["notification_id"],
            second["notification_id"],
        )
        self.assertEqual(len(store.list_notifications(1)), 1)

    def test_users_are_isolated(self):
        store.create_notification(
            1, "system", "Private A", "Message A",
            event_id="user-a-event",
        )
        store.create_notification(
            2, "system", "Private B", "Message B",
            event_id="user-b-event",
        )

        user_a = store.list_notifications(1)
        user_b = store.list_notifications(2)

        self.assertEqual([x["title"] for x in user_a], ["Private A"])
        self.assertEqual([x["title"] for x in user_b], ["Private B"])

    def test_same_event_id_allowed_for_different_users(self):
        store.create_notification(
            1, "system", "A", "A",
            event_id="shared-event-id",
        )
        store.create_notification(
            2, "system", "B", "B",
            event_id="shared-event-id",
        )

        self.assertEqual(len(store.list_notifications(1)), 1)
        self.assertEqual(len(store.list_notifications(2)), 1)

    def test_mark_read_is_user_scoped(self):
        result = store.create_notification(
            1, "system", "Private", "Message",
            event_id="read-event",
        )
        notification_id = result["notification_id"]

        self.assertFalse(store.mark_read(2, notification_id))
        self.assertTrue(store.mark_read(1, notification_id))
        self.assertFalse(store.mark_read(1, notification_id))

        self.assertIsNotNone(store.list_notifications(1)[0]["read_at"])

    def test_invalid_user_rejected(self):
        for user_id in (0, -1, True, "1", None):
            with self.subTest(user_id=user_id):
                with self.assertRaises(ValueError):
                    store.list_notifications(user_id)

    def test_invalid_payload_rejected(self):
        invalid_payloads = [
            [],
            "text",
            {"not_json": object()},
            {"large": "x" * 9000},
        ]

        for payload in invalid_payloads:
            with self.subTest(payload_type=type(payload).__name__):
                with self.assertRaises(ValueError):
                    store.create_notification(
                        1, "system", "Title", "Message",
                        payload=payload,
                    )

    def test_invalid_category_and_channel_rejected(self):
        with self.assertRaises(ValueError):
            store.create_notification(
                1, "", "Title", "Message",
            )

        with self.assertRaises(ValueError):
            store.create_notification(
                1, "system", "Title", "Message",
                channels=("dashboard", "unknown"),
            )

    def test_external_channels_are_opt_in(self):
        result = store.create_notification(
            1, "football", "Match", "Finished",
            event_id="football-1",
            channels=("dashboard", "telegram", "discord", "ntfy"),
        )

        self.assertTrue(result["created"])
        self.assertEqual(store.outbox_status(1), {})

        store.set_preference(1, "football", "telegram", True)

        second = store.create_notification(
            1, "football", "Match 2", "Finished",
            event_id="football-2",
            channels=("dashboard", "telegram", "discord", "ntfy"),
        )

        self.assertTrue(second["created"])
        self.assertEqual(store.outbox_status(1), {"pending": 1})

    def test_preferences_are_user_scoped(self):
        store.set_preference(1, "football", "telegram", True)

        self.assertEqual(
            store.get_preferences(1)[0]["enabled"], 1
        )
        self.assertEqual(store.get_preferences(2), [])

    def test_outbox_claim_and_success(self):
        store.set_preference(1, "system", "telegram", True)
        store.create_notification(
            1, "system", "Title", "Message",
            event_id="delivery-success",
            channels=("telegram",),
        )

        jobs = store.claim_outbox()
        self.assertEqual(len(jobs), 1)
        self.assertEqual(jobs[0]["channel"], "telegram")
        self.assertEqual(jobs[0]["attempts"], 1)

        self.assertTrue(
            store.complete_delivery(
                jobs[0]["id"],
                lease_token=jobs[0]["lease_token"],
                success=True,
            )
        )
        self.assertEqual(store.outbox_status(1), {"delivered": 1})

    def test_outbox_failure_schedules_retry(self):
        store.set_preference(1, "system", "telegram", True)
        store.create_notification(
            1, "system", "Title", "Message",
            event_id="delivery-failure",
            channels=("telegram",),
        )

        jobs = store.claim_outbox()
        self.assertEqual(len(jobs), 1)

        self.assertTrue(
            store.complete_delivery(
                jobs[0]["id"],
                lease_token=jobs[0]["lease_token"],
                success=False,
                error="Temporary provider failure",
            )
        )

        self.assertEqual(store.outbox_status(1), {"pending": 1})

        # Retry is delayed rather than immediately re-claimed.
        self.assertEqual(store.claim_outbox(), [])

    def test_expired_worker_lease_is_recovered(self):
        store.set_preference(1, "system", "telegram", True)

        # Use one consistent clock for notification creation and claims.
        initial_time = 2_000_000_000
        with patch.object(store, "_now", return_value=initial_time):
            store.create_notification(
                1, "system", "Title", "Message",
                event_id="lease-recovery",
                channels=("telegram",),
            )
            first = store.claim_outbox(lease_seconds=10)

        self.assertEqual(len(first), 1)

        with patch.object(store, "_now", return_value=initial_time + 11):
            second = store.claim_outbox(lease_seconds=10)

        self.assertEqual(len(second), 1)
        self.assertEqual(second[0]["attempts"], 2)

    def test_push_subscription_storage_and_isolation(self):
        subscription = {
            "endpoint": "https://fcm.googleapis.com/fcm/send/test-endpoint",
            "keys": {
                "p256dh": "A" * 40,
                "auth": "B" * 16,
            },
        }

        store.save_push_subscription(1, subscription)

        user_a = store.list_push_subscriptions(1)
        user_b = store.list_push_subscriptions(2)

        self.assertEqual(len(user_a), 1)
        self.assertEqual(user_b, [])
        self.assertEqual(
            user_a[0]["subscription"]["endpoint"],
            subscription["endpoint"],
        )

    def test_duplicate_push_subscription_updates_existing(self):
        subscription = {
            "endpoint": "https://fcm.googleapis.com/fcm/send/duplicate",
            "keys": {"p256dh": "C" * 40, "auth": "D" * 16},
        }

        store.save_push_subscription(1, subscription)
        store.save_push_subscription(1, subscription)

        self.assertEqual(len(store.list_push_subscriptions(1)), 1)

    def test_unsafe_push_endpoint_rejected(self):
        subscription = {
            "endpoint": "http://127.0.0.1/internal",
            "keys": {"p256dh": "E" * 40, "auth": "F" * 16},
        }

        with self.assertRaises(ValueError):
            store.save_push_subscription(1, subscription)

    def test_push_unsubscribe_is_user_scoped(self):
        subscription = {
            "endpoint": "https://fcm.googleapis.com/fcm/send/remove-me",
            "keys": {"p256dh": "G" * 40, "auth": "H" * 16},
        }

        store.save_push_subscription(1, subscription)

        self.assertFalse(
            store.delete_push_subscription(
                2, endpoint=subscription["endpoint"]
            )
        )
        self.assertEqual(len(store.list_push_subscriptions(1)), 1)
        self.assertTrue(
            store.delete_push_subscription(
                1, endpoint=subscription["endpoint"]
            )
        )
        self.assertEqual(store.list_push_subscriptions(1), [])


class NotificationDispatcherTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.db_path = Path(self.temp.name) / "dispatcher_test.db"
        self.path_patch = patch.object(
            store,
            "_database_path",
            return_value=self.db_path,
        )
        self.path_patch.start()
        store.initialize()

    def tearDown(self):
        self.path_patch.stop()
        self.temp.cleanup()

    def test_dispatcher_delivers_registered_adapter(self):
        store.set_preference(1, "system", "telegram", True)
        store.create_notification(
            1, "system", "Title", "Message",
            event_id="dispatch-success",
            channels=("telegram",),
        )

        delivered = []

        with patch.dict(
            dispatcher.ADAPTERS,
            {"telegram": lambda payload: delivered.append(payload)},
        ):
            result = dispatcher.dispatch_once()

        self.assertEqual(result["claimed"], 1)
        self.assertEqual(result["delivered"], 1)
        self.assertEqual(len(delivered), 1)
        self.assertEqual(
            store.outbox_status(1),
            {"delivered": 1},
        )

    def test_dispatcher_failure_isolated_and_retried(self):
        store.set_preference(1, "system", "telegram", True)
        store.create_notification(
            1, "system", "Title", "Message",
            event_id="dispatch-failure",
            channels=("telegram",),
        )

        def fail(_payload):
            raise RuntimeError("provider unavailable")

        with patch.dict(dispatcher.ADAPTERS, {"telegram": fail}):
            result = dispatcher.dispatch_once()

        self.assertEqual(result["claimed"], 1)
        self.assertEqual(result["retry_scheduled"], 1)
        self.assertEqual(store.outbox_status(1), {"pending": 1})


if __name__ == "__main__":
    unittest.main(verbosity=2)
