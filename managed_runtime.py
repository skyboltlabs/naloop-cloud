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
    if (
        not re.fullmatch(r"[0-9]+", waba or "") or data.get("wabaId") != waba
        or data.get("active") is not True
        or not isinstance(data.get("businessId"), str)
        or type(data.get("generation")) is not int or data["generation"] < 1
        or not isinstance(facts, str) or len(facts.encode()) > 24_000
    ):
        raise InactiveManagedConnection()
    return data


def enqueue_event(db, waba, number, provider_id, kind, contact, occurred_at, summary=None):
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
    try:
        db.collection("managed_inbox_outbox").document(key).create({
            "state": "pending", "payload": json.dumps(event, ensure_ascii=False, separators=(",", ":")),
            "createdAt": firestore.SERVER_TIMESTAMP,
        }, timeout=5)
    except AlreadyExists:
        pass


def utc_timestamp(seconds=None):
    if seconds is None:
        return datetime.now(timezone.utc).isoformat()
    return datetime.fromtimestamp(int(seconds), tz=timezone.utc).isoformat()
