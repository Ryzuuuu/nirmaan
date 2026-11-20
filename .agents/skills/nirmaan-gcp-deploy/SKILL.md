---
name: nirmaan-gcp-deploy
description: How Nirmaan is deployed on Google Cloud (Cloud Run in Mumbai, Firestore with a vector index, Cloud Storage signed uploads, Pub/Sub, Secret Manager, Firebase Hosting, Vertex AI) and every deployment error already hit with its fix. Load this before deploying, configuring Google Cloud, or debugging the live site.
---

# Deploying Nirmaan on Google Cloud

## What already exists (reuse it, do not recreate)

- Project `nirmaan-prod-541ffe`, billed to the Startup Buildathon event credit
- APIs enabled: aiplatform, generativelanguage, run, cloudbuild, artifactregistry, firestore, storage, pubsub,
  secretmanager, iamcredentials, bigquery, firebase, firebasehosting, apikeys
- Service account `nirmaan-run@nirmaan-prod-541ffe.iam.gserviceaccount.com` with datastore.user,
  pubsub.publisher, secretmanager.secretAccessor, aiplatform.user, bigquery.dataEditor, and Token Creator on itself
- Firestore (native, asia-south1), bucket `nirmaan-prod-541ffe-nirmaan-videos` (180 day delete rule, CORS for PUT),
  topic `nirmaan-analyze` with push subscription `nirmaan-analyze-push`
- Secrets: `gemini-api-key`, `nirmaan-lender-keys`, `nirmaan-signing-secret`, `nirmaan-task-secret`
- Firebase added to the project, Blaze plan, Hosting site `nirmaan-prod-541ffe.web.app`
- Firestore indexes deployed from `firestore.indexes.json`, including the vector index on
  `frame_embeddings` (case_id ascending, embedding vector 768 flat)

## Deploy a new version

```bash
gcloud run deploy nirmaan --source . --region asia-south1 --project nirmaan-prod-541ffe
python deploy/build_hosting.py --service nirmaan --region asia-south1
firebase deploy --only hosting --project nirmaan-prod-541ffe
```

A redeploy without `--set-env-vars` keeps the existing environment and secrets. First deploy flags:
`--service-account nirmaan-run@... --allow-unauthenticated --memory 2Gi --cpu 2 --timeout 900 --concurrency 20
--min-instances 0 --max-instances 5`, env `NIRMAAN_BACKEND=gcp, NIRMAAN_TASK_MODE=pubsub, NIRMAAN_USE_VERTEX=true,
NIRMAAN_VERTEX_LOCATION=global, NIRMAAN_GCP_PROJECT, NIRMAAN_GCS_BUCKET, NIRMAAN_PUBSUB_TOPIC,
NIRMAAN_PUBLIC_BASE_URL=https://nirmaan-prod-541ffe.web.app, NIRMAAN_LIVE_WS_ORIGIN=<Cloud Run URL>`, and
`--set-secrets GEMINI_API_KEY=gemini-api-key:latest,...`.

Firebase Hosting `firebase.json`: public folder `hosting` with the web files copied into `hosting/static/`.
Rewrites: `/api/**`, `/report/**`, `/internal/**`, `/health` to Cloud Run service `nirmaan` in `asia-south1`.
`/c/**` to `/static/capture.html`, `/dashboard` and `/` to `/static/dashboard.html`.

## Errors already hit, with the fix

| Symptom | Cause | Fix |
|---|---|---|
| `Max instances must be set to 10 or fewer` | New project CPU quota 20 per region | `--max-instances 5` with 2 CPU |
| `/healthz` returns a Google 404 page | Cloud Run reserves paths ending in z | Use `/health` |
| Upload target returns 500, `generate_signed_url` traceback | Cloud Run credentials have no private key | Refresh `google.auth.default()` creds, pass `service_account_email` and `access_token` to `generate_signed_url` (IAM signBlob) |
| Live voice WebSocket 404 | SDK default API version | `HttpOptions(api_version="v1beta")` on the API key client |
| Argon, Carbon, Nano Banana `limit: 0` | Gemini API key stays free tier on promotional credit | Use Vertex AI, location `global` |
| Gemma 404 on Vertex | Gemma is not a ready made Vertex model | Send Gemma through the API key client |
| `--push-no-wrapper=false` rejected | Invalid gcloud flag | Drop it. Authenticate the push with `?secret=` on the endpoint URL |
| `firebase projects:addfirebase` 403 | Firebase terms not accepted on the account | Owner adds Firebase in console.firebase.google.com, "Add Firebase to Google Cloud project" |
| WebSocket fails through Firebase Hosting | Hosting cannot proxy WebSockets | Page connects straight to the Cloud Run origin |
| Video analysis timed out at 90 s | Full resolution video to the sceptic | Low resolution video plus 4 full resolution stills |
| Visit hung 8 minutes when Wi-Fi dropped | No overall deadline | `asyncio.timeout(300)` around analysis, clear retry message |
| `BILLING_DISABLED`, Cloud Run 503, Vertex 403, Secret Manager locked | The event credit ended (20 Nov 9:30 AM) | Owner links billing or new credits in the Cloud console, or switch to Plan B local mode in BUILD_PLAN.md |
| Browser shows old CSS after deploy | Cached static files | `Cache-Control: no-cache` on /static |

## Security rules

- Never print or paste API keys. Create keys with `gcloud services api-keys create ... --format="value(response.keyString)"`
  straight into a file, then into Secret Manager with `--data-file`.
- Restrict keys to `generativelanguage.googleapis.com`.
- The dashboard lender key lives only in `deploy/lender_key.txt` (git ignored).
- Deleting a recently used key needs the API with `?checkExistingUsage=SKIP`.
