# ClaimShield investigation agents

The FastAPI analysis endpoint invokes one compiled LangGraph with the authorized claim, its evidence, its existing notes, and related claim records. The graph produces a report with one explanation per agent. Each explanation contains source references, a rationale, a confidence indicator between zero and one, and a recommended action. Confidence describes evidence sufficiency or the method's confidence in its own observation. It does not estimate the probability of fraud. With a generative provider selected, one final batched model call rewrites the reasoning for all nine agents together and selects source-grounded handoff highlights. The Loop Evaluation Agent also makes one bounded review call per pass. Deterministic evidence, confidence, scores and recommendations remain authoritative; model-suggested gaps can only add cited human-review items, cannot change the risk score, and unresolved gaps may route the rules-based recommendation to Manual Review.

## Workflow

| Agent | Inputs and operation | Output |
|---|---|---|
| Claim Intake | Validates reported location, amount, incident, claimant and narrative. Extracts explicit dates, injury language and labeled repair estimates. | Structured intake facts, summary and missing fields. |
| Evidence Analysis | Decodes still images, measures image quality, invokes the selected vision provider, and reads embedded PDF and UTF-8 text. | File-linked observations, damage category, severity and evidence sufficiency. |
| Voice Analysis | Decodes up to five minutes of audio to 16 kHz mono. Whisper transcribes locally. The agent compares explicit injury statements against the intake declaration. | Transcript, discrepancy evidence, or a request to verify the recording. |
| Fraud Intelligence | Screens cross-claim SHA-256 matches, repeated claims, stated injuries, synthetic incident benchmarks and document estimates. | Identified signals, weights and source references. |
| Knowledge Graph | Resolves shared contact, vehicle and shop links across different claimants in the same portfolio. The API projects claims to Neo4j. The agent cites corroborating two-hop paths from the resulting neighborhood. | Linked claim IDs, shared entity types and potential coordinated groups. |
| Risk Scoring | Aggregates the published rules below, caps the result, and explains its inputs. | 0–100 score and review priority. |
| Loop Evaluation | Checks file completeness, model confidence and contradictions. With a generative provider, reviews each pass for additional source-supported gaps and follow-up checks. Compares documented estimates on a second pass and consults supplementary file notes or retrieved passages on the final pass. | Pass history, cited unresolved items and human follow-up instructions. |
| Claim Continuity Copilot | Combines current claim data, latest file events and notes, source-linked semantic retrieval, unresolved questions, evidence count and risk indicators. | Extractive handoff brief that remains readable without an LLM service. |
| Decision Recommendation | Routes the case according to its risk level, injury declaration and unresolved issues. | Approve, Escalate, Manual Review or SIU Investigation, with a reason for the human reviewer. |

The loop returns to evidence analysis when deterministic checks or the optional LLM reviewer find unresolved quality issues. Each generative-provider review call is scoped to one pass, source IDs are validated, and up to three cited LLM findings persist across passes for human review; they are not silently discarded by a later model response. Provider failures are recorded while deterministic checks continue. Each file is decoded once per analysis; later passes reuse the original transcript or visual result. An unresolved file leaves the loop after three passes for human review. Model findings never add fraud-score points. A final audit verifies all nine explanation records before persistence. Missing media, a failed provider or an undisclosed injury cannot count as positive visual evidence.

## Risk rules

| Signal | Points | Evidence |
|---|---:|---|
| Exact media reused on another claim | 85 | Cross-claim SHA-256 match. An investigator must check legitimate reuse. |
| Possible coordinated claim ring | 62 | At least two other distinct customers share both a contact detail (phone or address) and an asset or supplier (vehicle or shop). |
| Shared contact outside a ring | 12 | A shared phone or address across different customers. The ring and shared-contact rules are mutually exclusive. |
| Repeat claimant | 12 | At least three other distinct claim IDs belonging to the same customer. |
| Claim amount above benchmark | 36 | Claim amount exceeds 2.5 times the configured synthetic incident benchmark. |
| Claim amount above a documented estimate | 36 | Claim amount exceeds 1.5 times an explicitly labeled repair estimate in an uploaded document. Overlapping amount screens count once. |
| Injury contradiction | 18 | A clear recorded or written injury statement conflicts with the structured declaration. Overlapping injury signals count once. |

The illustrative dollar baselines are 7,000 for auto collision and impact, 1,200 for glass, 8,000 for water or flood, 18,000 for fire, 5,000 for theft or hail and 6,000 for other incidents. These figures are synthetic. They require carrier-specific calibration on adjudicated claims before operational use. A shared shop alone contributes zero points.

Low scores range from 0 to 29, medium from 30 to 59, high from 60 to 84 and critical from 85 to 100. High and critical cases receive an SIU recommendation. In the remaining cases, a declared injury recommends escalation, a medium score or unresolved evidence recommends manual review, and a sufficiently supported low score recommends approval. An authorized user must record a separate decision to change disposition.

## Local inference

Local visual assessment runs the quantized OpenAI CLIP ViT-B/32 vision encoder on a central 224-pixel crop. It compares the image to eleven fixed hypotheses including scratches, dents, impacts, windshield damage, building damage, and unclear or irrelevant evidence. A second comparison considers three severity descriptions. The candidate text vectors are reproducible with `backend/scripts/build_visual_labels.py`. The interface caps local confidence at 0.69 and reports indeterminate severity when the evidence is ambiguous. On the seven supplied image examples, five top categories matched their provided labels. The scratch example ranked as dent, and the dent example ranked as rear impact. The examples are too few for a general accuracy estimate. A relative prompt score is sensitive to framing, does not localize individual components, and cannot establish cause, cost or policy coverage. [CLIP model and license](https://huggingface.co/Xenova/clip-vit-base-patch32)

Whisper runs with the English tiny model in CTranslate2 on CPU. Configure `WHISPER_MODEL` with an installed multilingual model directory for additional languages. Investigators should verify names, dates and quoted amounts against the original recording. The deterministic consistency checks recognize a limited set of explicit English injury statements. Ambiguous statements remain available in the transcript. [faster-whisper](https://github.com/SYSTRAN/faster-whisper)

From the repository root, run `PYTHONPATH=backend poetry run python backend/scripts/warm_models.py`. The script fetches, verifies and opens the CLIP, Whisper and MiniLM weights. Set `HF_HOME` to persist the cache across restarts. Set `HF_HUB_OFFLINE=1` after prewarming for an offline presentation. The default CLIP and Whisper files total approximately 168 MB, plus MiniLM. Revision-pinned checksums protect the default downloads against partial transfers or replacement. On a failed transfer, rerun the warm command.

## Generative vision adapters

| Configuration | Behavior |
|---|---|
| `AI_PROVIDER=local` | Runs the quantized CLIP model on CPU. The first use obtains weights unless the cache was prewarmed. |
| `AI_PROVIDER=gemini`, `GEMINI_API_KEY`, optional `GEMINI_MODEL` | Sends a resized JPEG and a fixed damage-inspection prompt to the Gemini API. The requested alias is `gemini-2.5-flash`. Google retired the underlying model on December 1, 2026 and routes the alias to `gemini-3.5-flash-lite`. Set `GEMINI_MODEL` to explicitly select a supported model. [Google model lifecycle](https://ai.google.dev/gemini-api/docs/deprecations#gemini-2.5-flash-models) Free-tier availability depends on the account and model. |
| `AI_PROVIDER=ollama`, `OLLAMA_BASE_URL`, `OLLAMA_MODEL` | Sends the resized image to the configured Ollama server. Pull a vision-capable model, e.g. `ollama pull gemma3:4b`, before use. The base URL defaults to `http://localhost:11434` for native execution. Use a host address reachable from the backend when running in Docker. |
| `AI_PROVIDER=ai_passport`, `AI_PASSPORT_API_KEY`, `AI_PASSPORT_MODEL`, optional `AI_PASSPORT_BASE_URL` | Calls the Capgemini OpenAI-compatible `/v1/chat/completions` endpoint with Bearer authentication. The model ID must be available to the Studio; image assessment requires a vision-capable model. The default base URL is `https://openai.generative.engine.capgemini.com/v1`. |

When `AI_PROVIDER` is unset, an explicitly configured Gemini API key selects Gemini. Otherwise the application selects local inference. Model inputs are resized and re-encoded to remove original EXIF metadata. Gemini and AI Passport receive selected visual evidence and claim-scoped handoff text, so operators must obtain appropriate authorization before enabling these modes for actual claims. Recorded audio stays on the local Whisper path. The workflow disables LangSmith tracing for claim inputs.

### Live Ollama verification

The application default is `gemma3:4b`. A separate live acceptance run used Ollama 0.40.19 and the 279 MB SmolVLM2-256M Q8 model, including its image projector. Reproduce the same provider configuration with an existing Ollama installation:

```sh
ollama pull ahmadwaqar/smolvlm2-256m-video:q8_0
export AI_PROVIDER=ollama
export OLLAMA_MODEL=ahmadwaqar/smolvlm2-256m-video:q8_0
```

Start or recreate the backend with those settings. The test submitted the repository's windshield JPEG through `OllamaProvider.assess` to the live `/api/chat` endpoint. The model described a damaged windshield and returned its own confidence value of 0.0. The workflow retains the observation with its source and requests review. The same model produced a grounded text handoff by selecting the supplied windshield observation and the adjuster's request for an estimate. [Tested Ollama model](https://ollama.com/ahmadwaqar/smolvlm2-256m-video:q8_0)

Remote adapters use the final batched call to select extractive continuity highlights and provide concise explanations for all nine agents. The adapter enumerates existing source sentences in the response schema, validates each returned key, and copies the corresponding original text into the handoff. The loop reviewer separately returns only cited follow-up concerns; malformed output or an unavailable provider leaves the deterministic review in place and is disclosed in the report. The risk score and disposition remain governed by the rules above. Enabling Gemini or AI Passport sends the bounded claim and evidence passages to that provider.

Each adapter implements `handoff(sources)` and `assess(image)` and returns a validated assessment with a constrained severity, observations and confidence. Register another adapter in `app.providers.PROVIDERS` to extend the provider selector. A timeout, invalid structured output or provider outage creates a visible unresolved review item. [Gemini content generation](https://ai.google.dev/api/generate-content) · [Ollama vision API](https://docs.ollama.com/capabilities/vision) · [LangGraph orchestration](https://docs.langchain.com/oss/python/langgraph/graph-api)
