# ReconLoop

### Multi-Source Reconciliation Agent with Explainable, Conversational Exception Resolution

**Razorpay AI Buildathon | Track 04: AI Finance Controller**

ReconLoop closes a complete finance operations loop end to end. It ingests order, settlement, and bank data across distinct formats, auto-matches them using a tiered rules and fuzzy matching engine, and goes beyond traditional reconciliation tools by providing RAG-grounded AI explanations for why exceptions occur. Finance teams can investigate breaks conversationally via voice or text, while every decision is written to an append-only audit trail.

![ReconLoop System Architecture](architecture.svg)

---

## The Problem

Reconciliation remains a manual bottleneck for modern finance teams. Financial data is fragmented across three primary systems:

| Source | Primary Function | Sample Format |
|---|---|---|
| Internal Ledger | Order IDs, gross amounts, customer records | `order_a1b2..., 2499.00` |
| Gateway Settlement | Settlement IDs, deductions, fees, UTRs | `setl_k9m8..., net 2436.48` |
| Bank Statement | Raw banking entries with embedded UTR strings | `NEFT/HDFCN.../RZPPAYOUT` |

The core challenge in automated finance operations is **verification capacity**: trusting and auditing output at scale. A single cherry-picked demo does not prove real-world reliability.

## What ReconLoop Does

1. **Ingestion & Auto-Detection**: Drag-and-drop upload for Internal Ledger, Gateway Settlement and Bank Statement CSVs. The API detects each file's type and missing columns, accepts common header variants, encodings and date formats, and reports every row it had to skip. You can correct a file's type by hand. All amounts are normalized to integer paise.
2. **Tiered Reconciliation Engine**: Exact key matching (order ID to transaction reference, UTR extraction), then fuzzy matching (amount tolerance, date windows, RapidFuzz reference similarity, bundled payouts). A matching ID is not enough: order amount, gateway fee, GST and bank credit are checked against each other, so a short settlement or an overcharged fee is flagged.
3. **Confidence-Based Routing**: Every order ends up auto-matched, in review, or as an exception. Decisions are persisted to Supabase, where database triggers reject updates and deletes.
4. **Root-Cause Explainer**: Each open item gets a diagnosed root cause, the amount at stake, a suggested action and a policy reference. A LangGraph ReAct agent then writes a cited explanation with a **confidence score** for the largest breaks. Items are labelled as explained by AI or by rules.
5. **Human Resolution**: Reviewers approve, correct, write off or escalate an item from the dashboard. Each decision is appended to the audit trail; the original record is never changed. Later items with the same root cause show what reviewers usually decided, and the AI sees it too.
6. **Conversational Copilot (Voice & Text)**: Ask about the run on the dashboard ("Why is order #4521 short?"). It lists items in the same order as the dashboard, and says so when nothing has been run yet. Voice input uses the Web Speech API.
7. **Streaming Progress**: Server-Sent Events, with a polling fallback if the stream drops.

## Measured Results (Held-out 86-event labeled batch, seed 42)

| Metric | Result |
|---|---|
| Auto-match rate | **94.2%** (81/86 events, event-level) |
| Routing accuracy | **100%** (every event in its expected bucket) |
| Exception precision / recall | **100% / 100%** |
| Link accuracy | **100%** (every auto-match joins the true settlement and bank rows) |
| Honest exceptions | **2** chargeback events, flagged and explained |
| Stress test | **2,650/2,650** events routed as expected across 25 other seeds, including breaks where all IDs agree but the money does not |
| Throughput | **3,600 to 6,900 events/sec** across runs, on the 86-event batch and at 10,000 events (one laptop core) |
| Edge cases handled | Bundled payouts, partial refunds, rounding drift (₹0.01 to ₹2), duplicate IDs, 3-5 day settlement delays, reference typos, pending orders, chargebacks |

Ground truth is fixed before the pipeline runs. The data is synthetic, so these numbers show the engine handles the listed failure modes, not how often each occurs in production. See [`eval_report.md`](eval_report.md) for full metrics and methodology.

## Tech Stack

| Layer | Tool |
|---|---|
| Backend API | FastAPI + Uvicorn |
| Frontend | React 19 + TypeScript + Vite + Tailwind CSS v4 |
| Matching Engine | Python, pandas, rapidfuzz (Decimal paise arithmetic) |
| Audit Trail & DB | Supabase (PostgreSQL) |
| RAG Vector Store | Pinecone Serverless (768-d), with keyword search over the bundled policies as fallback |
| Embeddings | Pinecone Inference (`llama-text-embed-v2`), covered by the free plan and the same API key |
| Agent Framework | LangChain + LangGraph (ReAct), Groq `openai/gpt-oss-120b` (fallback `openai/gpt-oss-20b`) |
| Observability | LangSmith tracing (opt-in) |
| Synthetic Data | Python + Faker with a hand-authored edge-case injector |

## Run It Locally

### Prerequisites

- Python 3.12+, Node 22+
- Optional: a `.env` at the project root (copy `.env.example` and fill in). Without it, matching, rule-based explanations and the dashboard still work:

```
SUPABASE_URL=...
SUPABASE_KEY=...
PINECONE_API_KEY=...
GROQ_API_KEY=...
```

- For the audit trail: run [`docs/schema.sql`](docs/schema.sql) in the Supabase SQL editor (safe to re-run on an existing project). `SUPABASE_KEY` must be the project's **secret key** (`sb_secret_...`, under Settings > API Keys), because the schema shuts out public keys. The older `service_role` key also works until Supabase retires it in early 2027. Never put either in the frontend.

`.env.example` also lists the optional settings: an access token, contracted fee rates, LLM explanation limit, upload size, CORS origins and tracing.

### Option A: Docker (One Command)

```bash
docker compose up --build
```

Backend on `:8000`, dashboard on `:5173`.

### Option B: Native (Two Processes)

```bash
# 1. Python dependencies
python -m venv .venv
.venv\Scripts\pip install -r requirements-dev.txt    # Windows
# .venv/bin/pip install -r requirements-dev.txt      # macOS/Linux

# 2. Frontend dependencies
cd frontend && npm install && cd ..

# 3. Seed the RAG knowledge base (once, and again whenever data/policies changes)
.venv\Scripts\python backend\agents\vector_store.py data\policies

# 4. Run full evaluation (generates data, matches, explains, uploads audit trail)
.venv\Scripts\python backend\eval\run_eval.py

# 5. Start backend and dashboard together
.venv\Scripts\python run_dev.py
```

Open **http://localhost:5173** (API docs at **http://localhost:8000/docs**). To try it without your own files, choose **Upload → Use sample data**.

### Verification & Tests

```bash
.venv\Scripts\python -m pytest                       # 379 tests, no network or keys needed
.venv\Scripts\python data\validate_ground_truth.py   # ground-truth sanity check
cd frontend && npm run lint && npm test && npm run build
```

`backend/eval/run_eval.py` regenerates the labeled batch (seeded, deterministic), reruns the pipeline, recomputes metrics against ground truth, runs 25 stress batches, and updates `eval_report.md`. Add `--no-llm` or `--no-upload` to skip the external services.

## API

| Endpoint | Purpose |
|---|---|
| `GET /health` | Status and which services are configured |
| `GET /api/stats` | Latest run; `saved` and `notice` say whether it is in the audit log, and why not |
| `GET /api/exceptions?limit&offset` | Open items of the latest run, with resolutions and counts for the whole run |
| `POST /api/exceptions/{match_id}/resolve` | Record a human decision |
| `POST /api/chat` | Copilot, with a `session_id` per conversation |
| `POST /api/upload/preview` | Detect file types and missing columns |
| `POST /api/process/start`, `POST /api/process/sample` | Reconcile uploaded files, or the sample batch |
| `GET /api/jobs/{id}`, `GET /api/jobs/{id}/stream` | Job status, polled or streamed |

## Security

- **Access:** the API is open by default, and Docker and `run_dev.py` listen on this machine only. Before letting others reach it, set `ACCESS_TOKEN` in `.env` to a long random string (`python -c "import secrets; print(secrets.token_urlsafe(32))"` makes one). Every `/api` route then requires it and the dashboard asks for it. Serve it over HTTPS.
- **Cross-site requests:** writes from websites other than `CORS_ORIGINS` are refused.
- **Untrusted files:** text in uploaded CSVs can reach the AI model. The copilot has read-only tools, and images and links in its answers are never rendered, so planted text cannot send data elsewhere.
- **Copilot abuse:** code, not only the prompt, limits what it can do. It cannot change anything. Long or instruction-like text from the files is withheld from it. Answers that repeat its instructions are replaced, and answers that name an unknown ID or call an open item done get a visible correction. Each caller gets 10 questions a minute. No language model is fully immune to manipulation, so check its answers against the item before acting on them.
- **Third parties:** AI explanations and copilot questions send transaction details to Groq. Leave `GROQ_API_KEY` empty to keep everything local.

## Known Limits

- **One shared token, no user accounts.** Reviewer names are self-declared, and everyone with access sees the same latest batch.
- Jobs and the offline copy of the latest run live in one server process, so run a single worker.
- Groq's free tier allows 8,000 tokens a minute, and may cap each model per day (100 requests on the account used here; a question takes two or three). The app switches to the smaller model, waits briefly, or uses rule-based explanations, and labels which it used.

## Repository Layout

```
reconloop/
├── data/
│   ├── generate_synthetic.py     # labeled held-out batch generator (8 edge-case types)
│   ├── validate_ground_truth.py  # ground-truth sanity checks
│   ├── policies/                 # RAG knowledge base documents
│   └── samples/                  # generated raw CSVs + ground_truth.csv
├── backend/
│   ├── ingestion/                # canonical schema + 3 source mappers
│   ├── matching/                 # exact -> fuzzy -> amount checks -> diagnosis -> routing
│   ├── agents/                   # Pinecone RAG, LangGraph explainer + copilot
│   ├── audit/                    # append-only audit log, run repository, offline fallback
│   ├── eval/                     # metrics harness, stress batches, report, CLI runner
│   └── api/                      # FastAPI app: routes, background jobs, schemas
├── frontend/                     # React + Tailwind dashboard & chat UI
├── tests/                        # backend test suite
├── docs/                         # database schema, raw formats, demo script
├── eval_report.md                # generated: full measured evaluation
└── run_dev.py                    # starts backend + frontend together
```

## Design Principles

- **Integer Paise Precision**: All currency operations use integer paise to eliminate floating-point matching errors.
- **Typed Direction**: Transaction directions are explicitly typed (`credit`, `debit`) rather than sign-encoded.
- **Settlement Bridge**: Settlement records bridge the gap between internal ledgers and bank statements.
- **Graceful Degradation**: Every external service is optional. When one is missing or failing, the app falls back and says so.
- **Free-Tier Discipline**: Enforces strict rate limiting, exponential backoff, and dual-model fallbacks throughout the agent layer.
