"""Managed WhatsApp runtime data and metadata-only inbox event capture."""

import hashlib
import json
import re
from datetime import datetime, timezone

from google.api_core.exceptions import AlreadyExists
from google.cloud import firestore


class InactiveManagedConnection(Exception):
    pass


def read_managed_snapshot(db, number, waba, demo_number):
    if number == demo_number or not re.fullmatch(r"[0-9]+", number or ""):
        return None
    doc = db.collection("managed_clients").document(number).get(timeout=3)
    if not doc.exists:
        return None
    data = doc.to_dict()
    facts = data.get("approvedFactsJson")
    if not re.fullmatch(r"[0-9]+", waba or "") or data.get("wabaId") != waba:
        raise InactiveManagedConnection("waba_mismatch")
    if data.get("active") is not True:
        raise InactiveManagedConnection("connection_inactive")
    if (
        not isinstance(data.get("businessId"), str)
        or type(data.get("generation")) is not int or data["generation"] < 1
        or not isinstance(facts, str) or len(facts.encode()) > 24_000
    ):
        raise InactiveManagedConnection("invalid_snapshot")
    blocked = data.get("billingBlocked", False)
    if type(blocked) is not bool:
        raise InactiveManagedConnection("invalid_billing_entitlement")
    paid_through = data.get("paidThrough")
    if paid_through is not None:
        try:
            expiry = datetime.fromisoformat(paid_through)
            if expiry.tzinfo is None:
                raise ValueError("Missing UTC offset")
        except (TypeError, ValueError) as exc:
            raise InactiveManagedConnection("invalid_billing_entitlement") from exc
        blocked = blocked or expiry <= datetime.now(timezone.utc)
    if blocked:
        raise InactiveManagedConnection("billing_inactive")
    return data


def inbox_event(waba, number, provider_id, kind, contact, occurred_at, summary=None, transcript=None):
    if not isinstance(provider_id, str) or not 0 < len(provider_id) <= 256:
        raise ValueError("Invalid provider identifier")
    if not re.fullmatch(r"[0-9]{1,20}", contact or ""):
        raise ValueError("Invalid customer identifier")
    identity = json.dumps([waba, number, kind, provider_id], ensure_ascii=False, separators=(",", ":"))
    key = hashlib.sha256(identity.encode()).hexdigest()
    event = {
        "source_waba": waba, "source_number": number, "provider_event_id": provider_id,
        "kind": kind, "contact_wa_id": contact, "occurred_at": occurred_at,
    }
    if summary:
        event["lead_summary"] = summary
    if kind in ("inbound", "outbound") and isinstance(transcript, str):
        cleaned = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f]", "", transcript)
        text = cleaned.encode()[:4096].decode("utf-8", errors="ignore")
        if text.strip():
            event["transcript_text"] = text
    payload = json.dumps(event, ensure_ascii=False, separators=(",", ":"))
    if len(payload.encode()) > 8192 and "transcript_text" in event:
        event["transcript_text"] = event["transcript_text"][:1024]
        payload = json.dumps(event, ensure_ascii=False, separators=(",", ":"))
    return key, payload


def enqueue_event(db, waba, number, provider_id, kind, contact, occurred_at, summary=None, transcript=None):
    key, payload = inbox_event(waba, number, provider_id, kind, contact, occurred_at, summary, transcript)
    store_event(db, key, payload)


def store_event(db, key, payload):
    try:
        db.collection("managed_inbox_outbox").document(key).create({
            "state": "pending", "payload": payload,
            "createdAt": firestore.SERVER_TIMESTAMP,
        }, timeout=5)
    except AlreadyExists:
        pass


def deliver_pending_event(db, key, payload, deliver):
    try:
        if deliver(payload.encode()):
            db.collection("managed_inbox_outbox").document(key).update({
                "state": "delivered", "payload": firestore.DELETE_FIELD,
                "finishedAt": firestore.SERVER_TIMESTAMP,
            }, timeout=5)
    except Exception:
        # A scheduled or manual delivery pass can recover the pending event.
        pass

def capture_after_send(db, deliver, workspace, waba, number, sent_id, inbound_id, contact, lead_summary, reply_text=None, deliver_immediately=False):
    """Capture each post-send event independently, without retrying the WhatsApp send."""
    occurred_at = utc_timestamp()
    if not sent_id:
        log_capture("error", "managed_capture_missing_provider_id", workspace, "outbound")
    for kind, provider_id, summary in (("outbound", sent_id, None), ("lead", inbound_id, lead_summary)):
        if not provider_id or (kind == "lead" and not summary):
            continue
        try:
            key, payload = inbox_event(waba, number, provider_id, kind, contact, occurred_at, summary,
                                       reply_text if kind == "outbound" else None)
        except ValueError:
            log_capture("error", "managed_capture_invalid", workspace, kind)
            continue
        try:
            store_event(db, key, payload)
        except Exception:
            try:
                if deliver is not None and deliver(payload.encode()):
                    log_capture("notice", "managed_capture_fallback_confirmed", workspace, kind, key)
                    continue
            except Exception:
                # The request may have committed before a timeout. Keep the same identity for review.
                pass
            log_capture("error", "managed_capture_unconfirmed", workspace, kind, key)
        else:
            if deliver_immediately and deliver:
                deliver_pending_event(db, key, payload, deliver)


def log_capture(severity, event, workspace, kind, correlation=None):
    print(json.dumps({
        "severity": severity.upper(), "event": event, "workspace_id": workspace,
        "event_kind": kind, "correlation": correlation,
    }), flush=True)


def utc_timestamp(seconds=None):
    if seconds is None:
        return datetime.now(timezone.utc).isoformat()
    return datetime.fromtimestamp(int(seconds), tz=timezone.utc).isoformat()

def objects_in(value):
    if isinstance(value, list):
        yield from (item for item in value if isinstance(item, dict))


def process_webhook_batch(payload, process_message, report_status):
    """Process every delivery before asking Meta to retry any transient failures."""
    retry = False
    for entry in objects_in(payload.get("entry")):
        for change in objects_in(entry.get("changes")):
            value = change.get("value")
            if not isinstance(value, dict):
                continue
            for status in objects_in(value.get("statuses")):
                report_status(status)
            for message in objects_in(value.get("messages")):
                try:
                    _, status = process_message(entry.get("id"), value, message)
                except Exception as exc:
                    print(f"Webhook message processing interrupted: {type(exc).__name__}")
                    retry = True
                else:
                    retry = retry or status >= 500
    return retry
