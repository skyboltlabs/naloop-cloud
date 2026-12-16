# Naloop WhatsApp webhook

The Dockerfile starts Functions Framework with the `whatsapp_webhook` Python target and listens on Cloud Run's `PORT`. Keep the Dockerfile in the root used by the source build.

The runtime uses the Google Cloud service identity for Firestore and Gemini. Keep `VERIFY_TOKEN`, `META_APP_SECRET` and `WHATSAPP_ACCESS_TOKEN` server-side. The Meta app secret is the secret belonging to the Meta app that sends webhook events. POST requests are refused when that secret is missing.

Use `GEMINI_LOCATION=us` with `gemini-3.5-flash` for the current deployment. Cloud Run and Firestore remain in `us-central1`. To check the model from the container under the runtime identity, run `python /app/runtime_smoke.py` in a private Cloud Run job with `GCP_PROJECT`, `GEMINI_LOCATION` and `GEMINI_MODEL`. The smoke job does not need WhatsApp credentials.

Build a tagged revision without production traffic before promoting it:

```sh
gcloud run deploy whatsapp-webhook --source . --project naloop --region us-central1 --no-traffic --tag source-fix
```

Verify startup, a rejected verification challenge, a valid signed event and a Gemini reply on a dedicated test number. Promote only after reviewing the results. Leave repository-triggered deployment disconnected until the trigger uses this source root and the same container entrypoint.

## Managed pilot bridge

Run `python /app/bridge_worker.py publish` and `python /app/bridge_worker.py deliver` as separate one-pass Cloud Run jobs. Both use `GCP_PROJECT` and `BRIDGE_SUPABASE_PROJECT`. The publisher also needs `DEMO_PHONE_NUMBER_ID` and `FIRESTORE_KNOWLEDGE_SIGNING_SECRET`. The delivery job needs `FIRESTORE_INBOX_SIGNING_SECRET`. Bind each secret only to the matching job identity.

The webhook feature switch `MANAGED_BRIDGE_ENABLED` defaults off. Before enabling it for a pilot, verify both jobs with synthetic data and publish the approved snapshot for an operator-verified non-demo connection. Set `MANAGED_KNOWLEDGE_ENABLED=0` for capture-only testing. This keeps the existing model configuration while the bridge captures activity. Keep the demo number excluded. A signed delivery can contain multiple entries, changes and messages. A retryable failure returns HTTP 503 after the other messages are processed. The managed webhook stores inbound metadata before replying and captures the Meta message ID after acceptance.

### Recovery after Meta accepts a managed reply

The webhook normally writes outbound and lead events to the Firestore outbox. If a write fails, it can make one signed request per event to the existing Supabase `firestore-inbox` Edge Function. Supabase revalidates the workspace mapping and deduplicates by provider event identity, including cases where the original Firestore write committed before timing out. The fallback never sends a WhatsApp message. Outbound and lead capture are attempted independently.

To enable this on a tagged test revision, set `BRIDGE_SUPABASE_PROJECT` and provide `FIRESTORE_INBOX_SIGNING_SECRET` from Secret Manager. Bind that secret only to the bridge delivery job and the webhook runtime identity that use it. Without those settings, the webhook records metadata capture failures for review and continues its normal reply flow.

Use an error alert for Cloud Run webhook entries with `jsonPayload.event="managed_capture_unconfirmed"` or `jsonPayload.event="managed_capture_missing_provider_id"`. Each record identifies the workspace and event kind. A correlation hash is present when there is a valid provider ID. The log excludes the contact, raw provider ID and content. Check the workspace's Supabase receipts and, when a correlation hash exists, look for the corresponding Firestore outbox document before taking action. A confirmed fallback appears as `managed_capture_fallback_confirmed`. If both writes fail, the log is an incident signal only. Reconcile using authorised provider evidence and never resend a customer reply to fill a dashboard gap.

Before giving a tagged revision traffic, test a failed Firestore write, a replay of a committed event and a failed fallback using synthetic fixtures. Then verify a signed message on the authorised non-demo number. Keep the active demo revision serving until the tagged revision is verified.

## Release traceability

Track the webhook, bridge jobs, and Studio preview source in [naloop-cloud](https://github.com/skyboltlabs/naloop-cloud). For each deployment, record the exact Git commit SHA, Cloud Run service or job name, and revision or execution name in the release record. Include the matching web repository SHA when a release changes the Supabase bridge contract. Keep deployment credentials in Secret Manager.

Managed WhatsApp replies use the `paidThrough` and `billingBlocked` fields from the versioned Firestore snapshot. Deploy the matching Supabase publication function and bridge publisher so workspace billing changes reach the webhook. The demo number stays outside the managed billing path.
