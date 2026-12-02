import json
import unittest
from unittest.mock import Mock

from google.api_core.exceptions import AlreadyExists

from managed_runtime import InactiveManagedConnection, enqueue_event, read_managed_snapshot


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
        with self.assertRaises(InactiveManagedConnection):
            read_managed_snapshot(self.db, "111", "333", "999")
        doc.to_dict.return_value["active"] = False
        with self.assertRaises(InactiveManagedConnection):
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
