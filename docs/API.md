# ClaimShield HTTP API

Open `http://localhost:8180/docs` for the interactive OpenAPI explorer. The machine-readable contract is `/openapi.json`. Supply `Authorization: Bearer <access_token>` after login. JSON request bodies use snake case. All paths below have the `/api` prefix.

| Method and path | Request or result |
|---|---|
| GET `/health` | Process health |
| POST `/auth/register` | Customer name, email and password (12–256 characters) |
| POST `/auth/login` | Email and password; returns a JWT and current identity |
| POST `/auth/demo` | Import the demo idempotently and issue a synthetic manager session |
| GET `/auth/me` | Current role, identity and portfolio |
| GET `/dashboard/overview` | Portfolio counts, risk distribution, daily claims opened and closed |
| POST `/claims/intake/turn` | Authenticated, stateless conversational draft. Send `{draft, message, field?}`. Returns validated partial fields, the next question and field, readiness, and a source excerpt, extraction rule, heuristic confidence and confirmation recommendation for each new value. A ready draft can be edited and confirmed with POST `/claims`. |
| POST `/claims` | Open a claim with an optional `claim_title` plus claimant, incident type, location, USD amount and description; optional vehicle, phone, address, repair shop and injury flag. The web form requires a short claim title for display in the register. Staff may provide an existing customer_email in the same portfolio or create a distinct customer contact. Customer submissions are always linked to the authenticated customer. |
| GET `/claims` | Search and page authorized files with `q`, `status`, `level`, `assigned_to`, `offset`, `limit`; total in `X-Total-Count` |
| GET `/claims/{id}` | Current file, evidence metadata, timeline and role-appropriate investigation detail |
| DELETE `/claims/{id}` | Permanently delete a claim and its dependent records. Staff are scoped to their portfolio; customers may delete only their own unreviewed submitted claims. |
| POST `/claims/{id}/evidence` | Multipart `file` for images, documents, and audio. Returns persisted file metadata. |
| POST `/claims/{id}/video?filename=…` | Raw video body up to 200 MiB, with a matching video `Content-Type`. Stores MP4, M4V, MOV, WebM, AVI, or MKV for later TwelveLabs analysis; videos must be at least 360x360 pixels and no longer than two hours. |
| GET `/evidence/{evidence_id}/content` | Authorize against the parent claim, then return file bytes |
| GET `/evidence/{evidence_id}/preview` | Authorized, small JPEG thumbnail for image/video evidence; video source is not downloaded to the browser for the thumbnail |
| POST `/claims/{id}/analyze` | Run the nine-agent graph and save the report and timeline event |
| GET `/claims/{id}/analysis-progress` | Return the authorized claim's current analysis status, completed agents, and recent workflow events for polling |
| POST `/claims/{id}/speech` | Staff-only. Generate and stream an MP3 narration of the saved analysis summary through the configured ElevenLabs voice. |
| GET `/fraud/alerts` | High- and Critical-priority cases in the staff portfolio |
| GET `/investigation/queue` | Cases awaiting review, under investigation, or escalated |
| GET `/investigators` | Staff identities eligible for assignment |
| POST `/claims/{id}/assign` | `{"investigator_id":"…"}`. Manager or adjuster action. |
| POST `/investigation/{id}/notes` | `{"body":"…"}`. Stores an attributed investigation note and event. |
| POST `/claims/{id}/decision` | `decision` and `reason`. Allowed decisions are Approve, Manual Review, Escalate and SIU Investigation. Approve closes the file and requires a manager or adjuster. |
| GET `/graph` | Staff portfolio graph with typed nodes, labeled edges, stats and potential rings; accepts `fraud_only` and bounded `limit` filters |
| GET `/graph/rings` | Potential rings formed by customers sharing a normalized phone number or address |
| GET `/graph/ring/{ring_id}` | Complete graph for one potential ring |
| GET `/graph/claim/{id}` or `/graph/{id}` | A bounded claim neighborhood with typed nodes and labeled edges |
| GET `/copilot/{id}/search?q=…` | Chroma passages with source identifiers, document kinds and cosine scores |
| GET `/copilot/{id}/report` | Latest staff report, notes, evidence and decision events |
| GET `/copilot/{id}/reports/{report_id}` | Immutable staff analysis as recorded at a timeline event. Staff timeline entries include `report_id` when available. |

## Walk through a synthetic claim

```bash
BASE=http://localhost:8180/api
TOKEN=$(curl -fsS -X POST "$BASE/auth/demo" | python3 -c 'import json,sys;print(json.load(sys.stdin)["access_token"])')
curl -fsS -H "Authorization: Bearer $TOKEN" "$BASE/claims/CS-1003"
curl -fsS -X POST -H "Authorization: Bearer $TOKEN" "$BASE/claims/CS-1003/analyze"
curl -fsS -G -H "Authorization: Bearer $TOKEN" --data-urlencode "q=shared callback number" "$BASE/copilot/CS-1003/search"
```

An analysis includes `score`, `level`, `recommendation`, `summary`, `signals`, weighted `indicators`, source `artifacts`, `reviews`, and nine `agents`. Each agent explanation carries its evidence, reasoning, confidence and recommended action. Customers can submit and request processing of their own claim. Staff can inspect fraud signals and investigate claims within their portfolio. Graph and ring endpoints are staff-only and always filter to the current demo or operations portfolio. Shared-contact groups are review leads, not proof of fraud; ring severity averages available claim analysis scores.

The default image, document, and audio upload limit is 12 MiB; video uploads are limited to 200 MB, two hours, and a minimum resolution of 360x360 pixels. Supported still images are JPEG, PNG and WebP. Supporting materials are PDF, UTF-8 plain text, WAV, FLAC, MP3, and video. Video is sent to TwelveLabs only when analysis is run and requires `TWELVELABS_API_KEY`; timestamped observations are review leads, not fraud determinations. Exact binary media reuse is detected locally using SHA-256; visually similar or transcoded media is not matched. The API checks contents and processing limits. It returns 401 for invalid sessions, 403 for insufficient role, 404 for inaccessible claims, 409 for stale concurrent analysis or conflicting records, 413 for oversized requests, 415/422 for unsupported or invalid evidence, and 503 when a requested dependent service is unavailable.
