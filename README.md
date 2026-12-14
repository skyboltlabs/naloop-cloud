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

The webhook feature switch `MANAGED_BRIDGE_ENABLED` defaults off. Before enabling it for a pilot, verify both jobs with synthetic data and publish the approved snapshot for an operator-verified non-demo connection. Set `MANAGED_KNOWLEDGE_ENABLED=0` for capture-only testing. This keeps the existing model configuration while the bridge captures activity. Keep the demo number excluded. A signed delivery can contain multiple entries, changes and messages. A retryable failure returns HTTP 503 after the other messages are processed. The managed webhook stores inbound metadata before replying and captures the Meta message ID after acceptance. Review provider-accepted sends with a failed outbox write before relying on outbound counts. The current code reports those failures without sending a second WhatsApp reply.

## Release traceability

Track the webhook, bridge jobs, and Studio preview source in [naloop-cloud](https://github.com/skyboltlabs/naloop-cloud). For each deployment, record the exact Git commit SHA, Cloud Run service or job name, and revision or execution name in the release record. Include the matching web repository SHA when a release changes the Supabase bridge contract. Keep deployment credentials in Secret Manager.

Managed WhatsApp replies use the `paidThrough` and `billingBlocked` fields from the versioned Firestore snapshot. Deploy the matching Supabase publication function and bridge publisher so workspace billing changes reach the webhook. The demo number stays outside the managed billing path.
