"""One-pass Cloud Run jobs. Google credentials come from the runtime identity."""

import hashlib
import hmac
import json
import os
import re
import sys
import time

import requests
from google.api_core.exceptions import FailedPrecondition, NotFound
from google.cloud import firestore


def signed_request(path, secret, data, *, timeout=10):
    project = os.environ["BRIDGE_SUPABASE_PROJECT"]
    if not re.fullmatch(r"[a-z0-9]{20}", project):
        raise ValueError("Invalid Supabase project reference")
    body = data if isinstance(data, bytes) else json.dumps(data, separators=(",", ":")).encode()
    stamp = str(int(time.time()))
    signature = hmac.new(secret.encode(), stamp.encode() + b"." + body, hashlib.sha256).hexdigest()
    return requests.post(
        f"https://{project}.supabase.co/functions/v1/{path}", data=body,
        headers={"Content-Type": "application/json", "X-Bridge-Timestamp": stamp,
                 "X-Bridge-Signature": signature},
        timeout=timeout, allow_redirects=False,
    )


def knowledge_request(data):
    response = signed_request("firestore-knowledge", os.environ["FIRESTORE_KNOWLEDGE_SIGNING_SECRET"], data)
    if response.status_code != 200:
        raise RuntimeError(f"Knowledge function HTTP {response.status_code}")
    return response.json()


@firestore.transactional
def save_snapshot(transaction, ref, data):
    previous = ref.get(transaction=transaction)
    if previous.exists:
        stored = previous.to_dict()
        if stored.get("businessId") != data["businessId"] or stored.get("wabaId") != data["wabaId"]:
            raise ValueError("Runtime document ownership mismatch")
        if stored["generation"] >= data["generation"]:
            return
    transaction.set(ref, data)


def publish_knowledge(db):
    demo = os.environ["DEMO_PHONE_NUMBER_ID"]
    failures = 0
    for item in knowledge_request({"action": "list"}):
        workspace = item["business_id"]
        try:
            rows = knowledge_request({"action": "read", "workspace": workspace})
            if not rows:
                continue
            row = rows[0]
            number, waba, active = row["phone_number_id"], row["waba_id"], row["active"]
            if (not re.fullmatch(r"[0-9]+", number) or not re.fullmatch(r"[0-9]+", waba)
                    or number == demo or type(active) is not bool):
                raise ValueError("Invalid publication destination")
            facts = []
            limits = {"id": 36, "category": 40, "title": 500, "content": 5000}
            for fact in row["facts"]:
                if not all(isinstance(fact.get(key), str) and len(fact[key]) <= limit
                           for key, limit in limits.items()):
                    raise ValueError("Invalid fact")
                facts.append({key: fact[key] for key in limits})
            encoded = json.dumps(facts, ensure_ascii=False, separators=(",", ":"))
            if len(facts) > 100 or len(encoded.encode()) > 24_000 or (not active and facts):
                raise ValueError("Publication exceeds runtime limits")
            billing_blocked = row.get("billing_blocked", False)
            paid_through = row.get("paid_through")
            if type(billing_blocked) is not bool or (paid_through is not None and not isinstance(paid_through, str)):
                raise ValueError("Invalid billing entitlement")
            version = row["generation"]
            if type(version) is not int or version < 1:
                raise ValueError("Invalid publication generation")
            save_snapshot(db.transaction(), db.collection("managed_clients").document(number), {
                "businessId": workspace, "wabaId": waba, "active": active,
                "generation": version, "approvedFactsJson": encoded,
                "billingBlocked": billing_blocked, "paidThrough": paid_through,
            })
            knowledge_request({"action": "ack", "workspace": workspace, "generation": version})
        except Exception as exc:
            print(f"Knowledge publication pending for workspace {workspace}: {type(exc).__name__}")
            failures += 1
    return failures


def inbox_delivery_confirmed(response):
    return response.status_code == 200 and type(response.json().get("applied")) is bool


def deliver_inbox(db):
    secret = os.environ["FIRESTORE_INBOX_SIGNING_SECRET"]
    failures = 0
    for doc in db.collection("managed_inbox_outbox").where(
        filter=firestore.FieldFilter("state", "==", "pending")
    ).limit(50).stream():
        try:
            body = doc.get("payload").encode()
            response = signed_request("firestore-inbox", secret, body)
            if inbox_delivery_confirmed(response):
                update = {"state": "delivered", "payload": firestore.DELETE_FIELD,
                          "finishedAt": firestore.SERVER_TIMESTAMP}
            elif response.status_code in (403, 409, 422):
                update = {"state": "quarantined", "lastStatus": response.status_code,
                          "finishedAt": firestore.SERVER_TIMESTAMP}
                failures += 1
            else:
                raise RuntimeError(f"Inbox function HTTP {response.status_code}")
            doc.reference.update(update, option=db.write_option(last_update_time=doc.update_time))
        except (FailedPrecondition, NotFound):
            continue  # Another worker updated the event.
        except Exception as exc:
            print(f"Inbox event remains pending: {type(exc).__name__}")
            failures += 1
    return failures


if __name__ == "__main__":
    modes = {"publish": publish_knowledge, "deliver": deliver_inbox}
    if len(sys.argv) != 2 or sys.argv[1] not in modes:
        raise SystemExit("Usage: bridge_worker.py publish|deliver")
    failures = modes[sys.argv[1]](firestore.Client(project=os.environ["GCP_PROJECT"]))
    print(f"Bridge pass finished with {failures} pending or quarantined items")
    raise SystemExit(bool(failures))
