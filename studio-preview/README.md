# Vertex AI dashboard preview

Deploy this directory as a separate Cloud Run service named `naloop-studio-preview`. It needs no Firestore, Supabase or WhatsApp credentials. The application accepts only timestamped HMAC-authenticated requests at `/preview` and uses its attached Google Cloud service account to call Vertex AI.

1. In the existing `naloop` project, use the same runtime identity as `whatsapp-webhook`, currently `naloop@appspot.gserviceaccount.com`. It already has Vertex inference access. Revoking its Vertex access affects both services.
2. In Secret Manager use `naloop-vertex-preview-signing`, a separate 32-byte random signing value. The shared runtime identity needs Secret Accessor on this secret. Keep the preview signing secret separate from the WhatsApp and Firestore secrets.
3. From this directory, deploy the service. The caller is outside Google Cloud, so the URL is reachable over HTTPS and the application verifies the HMAC before inference.

```powershell
gcloud run deploy naloop-studio-preview --source . --project naloop --region us-central1 --service-account naloop@appspot.gserviceaccount.com --allow-unauthenticated --min-instances 0 --max-instances 2 --set-env-vars GCP_PROJECT=naloop,GEMINI_LOCATION=us,GEMINI_MODEL=gemini-3.5-flash --set-secrets VERTEX_PREVIEW_SIGNING_SECRET=naloop-vertex-preview-signing:1
```

4. In the production Cloudflare Worker, set `VERTEX_PREVIEW_URL` to the resulting service URL with `/preview` appended. Add `VERTEX_PREVIEW_SIGNING_SECRET` as a runtime secret using the exact same value. Deploy the updated dashboard code after the service is ready.
5. Confirm an unsigned POST to the service returns 401. Then open **Test Your Front Desk** in the dashboard, ask about an approved fact and follow up in another language. The preview does not send WhatsApp messages or create leads.

Do not generate a service-account JSON key. Cloud Run provides the runtime identity and automatically obtains short-lived Google credentials. Google Cloud billing and credits determine Vertex usage charges independently of Google AI Studio.
