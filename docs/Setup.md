# Run ClaimShield AI

From the repository root, with Docker Engine or Docker Desktop and Compose available:

```bash
docker-compose up
```

On Windows PowerShell, optionally copy the environment template before starting:

```powershell
Copy-Item .env.example .env
```

Docker Compose reads `.env` automatically. Keep real API keys in `.env`, which is gitignored; do not commit or share it. For standalone PowerShell development from the repository root, load the same file with Uvicorn:

```powershell
$env:PYTHONPATH = "$PWD\backend"
.\.venv\Scripts\python.exe -m uvicorn app.main:app --reload --env-file .env
```

Open **http://localhost:8180** and select **Demo Mode**. The modern spelling `docker compose up` is equivalent. On first launch Docker builds the frontend and backend, starts Chroma and Neo4j, creates a private Neo4j password, and initializes SQLite. The first demo login imports the synthetic portfolio. Its graph and vector indexes populate in the background. The UI, Swagger API documentation at `/docs`, and endpoints at `/api` share one loopback port.

The default CPU runtime works without an API key or GPU. First-time installation needs internet access for images, packages and public weights. Retrieval, image inference and voice recognition use about 190 MB of model files combined. The services keep their data and models in named volumes. To prepare for an offline presentation, load all three models while online:

```bash
docker compose exec backend python backend/scripts/warm_models.py
```

Use `docker compose stop` to pause the stack and `docker compose up -d` to resume. Rebuild after source changes with `docker compose up -d --build`. Change the host port with `CLAIMSHIELD_PORT=8181 docker compose up -d`. Keep the record, credentials, vector, and graph volumes together when moving a workspace.

For a guided presentation, follow the [demo script](DemoScript.md). The [architecture](Architecture.md), [agent design](AgentDesign.md), [HTTP API](API.md) and [dataset generation guide](DataGeneration.md) describe the implementation.

## Model provider selection

| Mode | Configuration | Behavior |
|---|---|---|
| Local CPU | Default with no Gemini key, or `AI_PROVIDER=local` | Open CLIP image assessment, Whisper transcription, local semantic retrieval, deterministic risk explanations |
| Gemini | Set `AI_PROVIDER=gemini` and `GEMINI_API_KEY` in your shell or private `.env` | Sends selected evidence images and claim excerpts for vision and grounded handoff synthesis. The default model identifier is `gemini-2.5-flash`. |
| Ollama | Start Ollama on the host, run `ollama pull gemma3:4b`, set `AI_PROVIDER=ollama` | Calls the local Ollama API for vision and grounded handoff synthesis. Override `OLLAMA_MODEL` to use another installed vision-language model and `OLLAMA_BASE_URL` to reach its server. |
| AI Passport Gateway | Set `AI_PROVIDER=ai_passport`, `AI_PASSPORT_API_KEY`, and `AI_PASSPORT_MODEL` | Uses one loop-review call per pass (up to three), one batched call to narrate all nine agents and select handoff highlights, plus one image-assessment call per uploaded image. Uses the OpenAI-compatible `/v1/chat/completions` endpoint with Bearer authentication. Image assessment requires a vision-capable model. |
| TwelveLabs video | Set `TWELVELABS_API_KEY` in your private `.env` | Supports direct video evidence uploads up to 200 MB, up to two hours, and at least 360x360 pixels. On explicit claim analysis, uploads the video to TwelveLabs, runs Pegasus 1.6 structured asynchronous analysis, validates timestamped observations, then attempts to delete the remote asset. Exact video-file reuse across claims is detected locally by SHA-256. |
| ElevenLabs voice | Set `ELEVENLABS_API_KEY` and `ELEVENLABS_VOICE_ID` in your private `.env` | When configured, explicit claim analysis sends uploaded audio evidence to Scribe for transcription; without the key, audio continues to use local Whisper. Staff can request spoken claim summaries; clicking the control sends the summary text to the configured ElevenLabs voice and streams back MP3 audio. |

Compose passes these settings when it creates the backend. Run `docker compose up -d --build` after changing them. For native PowerShell, Uvicorn reads the root `.env` when started with `--env-file .env`. If `AI_PROVIDER` is unset, the demo uses Gemini when `GEMINI_API_KEY` is configured and otherwise uses local inference. AI Passport, Gemini, TwelveLabs, and configured ElevenLabs transcription send selected claim data or evidence to external providers; obtain company approval before using real claim data. ElevenLabs speech generation is only sent after staff click the read-aloud control. TwelveLabs' current documentation describes a Free plan allowance of 600 video minutes shared across indexing, analysis, and segmentation; check the [current plans and allowances](https://docs.twelvelabs.io/docs/get-started/plans-and-billing/plans-allowances-and-overage) before processing claim footage. The app preserves only the resulting assessment locally and attempts to delete the uploaded TwelveLabs asset. [TwelveLabs video analysis](https://docs.twelvelabs.io/docs/guides/analyze-videos-and-images/videos) · [TwelveLabs upload limits](https://docs.twelvelabs.io/docs/concepts/upload-methods) · [ElevenLabs speech-to-text](https://elevenlabs.io/docs/api-reference/speech-to-text/convert) · [ElevenLabs text-to-speech](https://elevenlabs.io/docs/api-reference/text-to-speech/convert) · [ElevenLabs voices](https://elevenlabs.io/docs/api-reference/voices/search) · [AI Passport OpenAI-compatible API](https://openai.generative.engine.capgemini.com/v1/models) · [Google model deprecations](https://ai.google.dev/gemini-api/docs/deprecations) · [Google pricing](https://ai.google.dev/gemini-api/docs/pricing) · [Ollama vision](https://docs.ollama.com/capabilities/vision)

## Access

Demo Mode signs into a shared synthetic portfolio. Register creates a customer account in the separate operations portfolio. To provision a staff account, use the interactive administration command inside the running backend:

```bash
docker compose exec backend python -m app.auth analyst@example.com --role investigator --name "Case Analyst"
```

The supported staff roles are `adjuster`, `investigator`, and `manager`. Real staff and customers sign in with their own password. Set `DEMO_MODE=false` to disable synthetic login. The API creates a signing key in its protected data directory. Protect your file volumes and avoid committing private configuration.

## Development and tests

Use Python 3.12 and Poetry for the backend and Node 22.12+ with npm for the frontend:

```bash
poetry install
poetry run pytest --cov=backend/app --cov-report=term-missing --cov-fail-under=90
cd frontend
npm ci
npm test
npm run build
npx playwright install chromium
npm run test:e2e
```

Run Playwright against the running demo stack. Set `PLAYWRIGHT_BASE_URL` to override its default of `http://localhost:8180`. For the live multimodal and storage acceptance test, run `CLAIMSHIELD_LIVE_URL=http://localhost:8180 poetry run pytest -q backend/tests/test_running_stack.py`. The scenarios exercise actual API requests and add synthetic records or audit events. Use a dedicated Compose project when you need a pristine test portfolio. For frontend development, Vite proxies `/api` to port 8000 by default. To use a backend on another port, set `API_PROXY_TARGET` in `frontend/.env.local` (for example, `API_PROXY_TARGET=http://127.0.0.1:8180` for Compose), then restart Vite. The backend entry point for a non-container setup is `PYTHONPATH=backend poetry run uvicorn app.main:app`. Portfolio relationship graphs and shared-contact ring detection are derived from SQLite and do not require Neo4j credentials. Neo4j projection is optional and is enabled only when `NEO4J_URI` is explicitly set. Chroma uses an embedded persistent store when `CHROMA_HOST` is unset.

## Operational checks

```bash
docker compose ps
curl -f http://localhost:8180/api/health
docker compose logs --tail=60 backend neo4j chromadb
```

The backend stores SQLite, uploads, and its signing key in `/var/lib/claimshield`. Docker publishes only the frontend's loopback port. If a first-run media request encounters a blocked model host, run the warmup command and retry the analysis. An unavailable evidence source stays visible in the report.
