import json
import unittest
from unittest.mock import Mock

from google.api_core.exceptions import AlreadyExists

from managed_runtime import InactiveManagedConnection, enqueue_event, process_webhook_batch, read_managed_snapshot


class ManagedRuntimeTest(unittest.TestCase):
    def setUp(self):
        self.db = Mock()
        self.ref = self.db.collection.return_value.document.return_value

    def test_demo_is_excluded_and_waba_is_checked(self):
        self.assertIsNone(read_managed_snapshot(self.db, "111", "222", "111"))
        self.db.collection.assert_not_called()
        doc = self.ref.get.return_value
        doc.exists = True
        doc.to_dict.return_value = {
            "wabaId": "222", "active": True, "businessId": "fixture",
            "generation": 1, "approvedFactsJson": "[]",
        }
        self.assertTrue(read_managed_snapshot(self.db, "111", "222", "999")["active"])
        with self.assertRaisesRegex(InactiveManagedConnection, "^waba_mismatch$"):
            read_managed_snapshot(self.db, "111", "333", "999")
        doc.to_dict.return_value["active"] = False
        with self.assertRaisesRegex(InactiveManagedConnection, "^connection_inactive$"):
            read_managed_snapshot(self.db, "111", "222", "999")

    def test_managed_billing_expiry_and_explicit_block(self):
        doc = self.ref.get.return_value
        doc.exists = True
        doc.to_dict.return_value = {
            "wabaId": "222", "active": True, "businessId": "fixture",
            "generation": 1, "approvedFactsJson": "[]", "billingBlocked": False,
            "paidThrough": "2999-01-01T00:00:00+00:00",
        }
        self.assertTrue(read_managed_snapshot(self.db, "111", "222", "999")["active"])
        doc.to_dict.return_value["paidThrough"] = "2000-01-01T00:00:00+00:00"
        with self.assertRaisesRegex(InactiveManagedConnection, "^billing_inactive$"):
            read_managed_snapshot(self.db, "111", "222", "999")
        doc.to_dict.return_value.update(billingBlocked=True, paidThrough=None)
        with self.assertRaisesRegex(InactiveManagedConnection, "^billing_inactive$"):
            read_managed_snapshot(self.db, "111", "222", "999")

    def test_event_is_metadata_only_and_duplicate_create_is_safe(self):
        args = self.db, "222", "111", "wamid.fixture", "inbound", "5550100", "2026-12-02T00:00:00Z"
        enqueue_event(*args)
        payload = json.loads(self.ref.create.call_args.args[0]["payload"])
        self.assertNotIn("body", payload)
        self.assertEqual(payload["provider_event_id"], "wamid.fixture")
        first_id = self.db.collection.return_value.document.call_args.args[0]
        self.ref.create.side_effect = AlreadyExists("fixture")
        enqueue_event(*args)
        self.assertEqual(self.db.collection.return_value.document.call_args.args[0], first_id)

    def test_batch_continues_after_retry_and_processes_multiple_entries(self):
        message = Mock(side_effect=[("Retry", 503), ("EVENT_RECEIVED", 200), ("EVENT_RECEIVED", 200)])
        status = Mock()
        payload = {"entry": [None, {"id": "100", "changes": [{"value": {
            "statuses": [{"status": "failed"}],
            "messages": [{"id": "1"}, {"id": "2"}, None],
        }}]}, {"id": "200", "changes": [None, {"value": "invalid"},
            {"value": {"messages": [{"id": "3"}]}}]}]}
        self.assertTrue(process_webhook_batch(payload, message, status))
        self.assertEqual([(args[0], args[2]["id"]) for args, _ in message.call_args_list],
                         [("100", "1"), ("100", "2"), ("200", "3")])
        status.assert_called_once_with({"status": "failed"})

    def test_batch_ignores_invalid_entries_and_accepts_successful_replay(self):
        message = Mock(return_value=("EVENT_RECEIVED", 200))
        payload = {"entry": [{"id": "100", "changes": [{"value": {
            "messages": [{"id": "1"}],
        }}]}]}
        self.assertFalse(process_webhook_batch(payload, message, Mock()))
        self.assertFalse(process_webhook_batch({"entry": "invalid"}, message, Mock()))
        message.assert_called_once()
