# ClaimShield AI architecture

ClaimShield follows one claim from first notice of loss through human disposition. An analyst can trace an indicator back to a file, a statement or a relationship, assign the claim to an investigator, and see how a prior decision was reached.

```mermaid
flowchart LR
  User --> Browser["React operations console"]
  Browser --> Proxy["Same-origin Nginx"]
  Proxy --> API["FastAPI · JWT and portfolio authorization"]
  API --> SQL["SQLite · claims, users, notes, events, reports"]
  API --> Files["Private evidence storage"]
  API --> Graph["LangGraph · nine agents"]
  API --> Search["Chroma · MiniLM embeddings"]
  API --> RelGraph["SQLite · entity relationships and shared-contact rings"]
  API -. optional projection .-> Net["Neo4j Community"]
  Search --> Graph
  RelGraph --> Graph
  Net -. configured deployments .-> Graph
  Graph --> Media["Local CLIP and Whisper / configured model adapter"]
  Graph --> SQL
```

## Runtime and ownership

* **Console.** React Router handles the overview, claims, fraud, investigations and claim workspaces. React Query loads and refreshes the signed-in user's portfolio. Nginx serves the compiled Vite assets and forwards API requests to FastAPI.
* **Record of truth.** SQLAlchemy stores users, claims, analysis, evidence metadata, investigator assignments, notes and timestamped events in SQLite. Each completed run also creates an immutable report that staff can reopen from the timeline after an assessment changes. Files are stored outside the web root. The evidence endpoint authorizes the parent claim before streaming bytes.
* **Relationship graph.** The graph API derives typed claim, customer, vehicle, phone, address, repair-shop and investigator nodes from the authorized SQLite portfolio. Shared normalized phones and addresses identify potential customer rings; they are indicators for staff review, not proof of fraud. Graph IDs include the portfolio namespace. Neo4j projection is optional and runs only when `NEO4J_URI` is explicitly configured.
* **Retrieval.** Chroma stores the intake, notes, summaries and extracted source text as chunks with claim and source IDs. A local, quantized MiniLM encoder mean-pools token embeddings and normalizes the result. Retrieval filters on the authorized claim before selecting the five nearest passages. The continuity agent receives those source passages as evidence.
* **Inference.** A bounded LangGraph routes low-quality files back through evidence and scoring. A configured generative provider can review each pass for source-cited gaps; findings can request human review but cannot alter fraud scores. A final batched call narrates all nine agents, while deterministic rules retain authority over scores and recommendations. Local visual classification and Whisper transcription require public model weights. An unavailable modality produces a visible review item. A saved recommendation and an authorized human disposition are separate events.
* **Projection recovery.** Demo import commits the SQLite book first. A FastAPI background task materializes Chroma and, when configured, Neo4j in batches. The relationship graph remains available from SQLite when Neo4j is absent. Analysis can use the authorized SQLite graph while semantic retrieval remains an independent, optional projection.

## Insurance workflow

| Use case | Product behavior | Measurement |
|---|---|---|
| UC1 | Capture claimant, loss, property or vehicle, amount and evidence in one file | Intake completeness, time to submission |
| UC5 | Analyze uploaded stills of vehicles and property, with source-linked observations and confidence | Review time and evidence sufficiency |
| UC9 | Compare amounts, statements, cross-claim hashes and entity links | Referral yield, false positives and investigator time |
| UC4 | Preserve the chronology, prior rationale and unresolved items across staff handoffs | Handoff time, rework and quality of explanations |

## Deployment boundary

The supplied configuration is a local, single-backend deployment. SQLite and file volumes contain sensitive data in cleartext at rest and rely on laptop disk protection. Demo authentication grants a synthetic-workspace manager identity. Turn it off for a private installation. Any deployment for actual policyholders needs site-specific authentication, key management, backup and restore, operational monitoring, retention, and independent validation of risk thresholds. The reference thresholds prioritize review and have not been calibrated on insured losses.
