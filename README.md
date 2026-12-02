# Naloop WhatsApp webhook

The Dockerfile starts Functions Framework with the `whatsapp_webhook` Python target and listens on Cloud Run's `PORT`. Keep the Dockerfile in the root used by the source build.

The runtime uses the Google Cloud service identity for Firestore and Gemini. Keep `VERIFY_TOKEN`, `META_APP_SECRET` and `WHATSAPP_ACCESS_TOKEN` server-side. The Meta app secret is the secret belonging to the Meta app that sends webhook events. POST requests are refused when that secret is missing.

Use `GEMINI_LOCATION=us` with `gemini-3.5-flash` for the current deployment. Cloud Run and Firestore remain in `us-central1`. To check the model from the container under the runtime identity, run `python /app/runtime_smoke.py` in a private Cloud Run job with `GCP_PROJECT`, `GEMINI_LOCATION` and `GEMINI_MODEL`. The smoke job does not need WhatsApp credentials.

Build a tagged revision without production traffic before promoting it:

```sh
gcloud run deploy whatsapp-webhook --source . --project naloop --region us-central1 --no-traffic --tag source-fix
```

Verify startup, a rejected verification challenge, a valid signed event and a Gemini reply on a dedicated test number. Promote only after reviewing the results. Leave repository-triggered deployment disconnected until the trigger uses this source root and the same container entrypoint.
