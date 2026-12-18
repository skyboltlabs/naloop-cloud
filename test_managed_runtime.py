import json
import unittest
from unittest.mock import Mock, patch

from google.api_core.exceptions import AlreadyExists

from managed_runtime import InactiveManagedConnection, capture_after_send, enqueue_event, inbox_event, process_webhook_batch, read_managed_snapshot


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

    @patch("managed_runtime.log_capture")
    def test_failed_outbox_write_falls_back_with_same_identity_and_still_captures_lead(self, log):
        self.ref.create.side_effect = [TimeoutError(), None]
        deliver = Mock(return_value=True)
        capture_after_send(self.db, deliver, "workspace-a", "222", "111",
                           "wamid.reply", "wamid.inbound", "5550100", "A service enquiry")
        first, second = self.ref.create.call_args_list
        self.assertEqual(deliver.call_args.args[0], first.args[0]["payload"].encode())
        self.assertEqual(json.loads(deliver.call_args.args[0])["provider_event_id"], "wamid.reply")
        self.assertEqual(json.loads(second.args[0]["payload"])["provider_event_id"], "wamid.inbound")
        log.assert_called_once()
        self.assertEqual(log.call_args.args[:4], ("notice", "managed_capture_fallback_confirmed", "workspace-a", "outbound"))

    @patch("managed_runtime.log_capture")
    def test_outages_are_reported_without_payload_or_contact_details(self, log):
        self.ref.create.side_effect = TimeoutError()
        deliver = Mock(side_effect=TimeoutError())
        capture_after_send(self.db, deliver, "workspace-a", "222", "111",
                           "wamid.reply", "wamid.inbound", "5550100", "Private lead summary")
        self.assertEqual(deliver.call_count, 2)
        for call, kind in zip(log.call_args_list, ("outbound", "lead"), strict=True):
            self.assertEqual(call.args[:4], ("error", "managed_capture_unconfirmed", "workspace-a", kind))
            self.assertRegex(call.args[4], r"^[0-9a-f]{64}$")

    def test_successful_or_duplicate_outbox_writes_do_not_use_direct_delivery(self):
        self.ref.create.side_effect = AlreadyExists("fixture")
        deliver = Mock()
        capture_after_send(self.db, deliver, "workspace-a", "222", "111",
                           "wamid.reply", "wamid.inbound", "5550100", None)
        deliver.assert_not_called()
        self.ref.create.assert_called_once()

    def test_transcripts_are_bounded_and_stay_out_of_lead_events(self):
        values = "222", "111", "wamid.fixture"
        occurred = "2026-12-02T00:00:00Z"
        key, payload = inbox_event(*values, "inbound", "5550100", occurred,
                                   transcript="\0" + "😀" * 2000)
        text = json.loads(payload)["transcript_text"]
        self.assertEqual(len(text.encode()), 4096)
        self.assertNotIn("\0", text)
        self.assertEqual(inbox_event(*values, "inbound", "5550100", occurred)[0], key)
        _, lead = inbox_event(*values, "lead", "5550100", occurred, "Service enquiry", "Unrelated text")
        self.assertNotIn("transcript_text", json.loads(lead))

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
