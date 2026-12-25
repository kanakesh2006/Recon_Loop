# ReconLoop

### Multi-Source Reconciliation Agent with Explainable, Conversational Exception Resolution

**Razorpay AI Buildathon | Track 04: AI Finance Controller**

[![CI](https://github.com/kanakesh2006/Recon_Loop/actions/workflows/ci.yml/badge.svg)](https://github.com/kanakesh2006/Recon_Loop/actions/workflows/ci.yml)
[![Tests: 432 passing](https://img.shields.io/badge/tests-432_passing-brightgreen)](https://github.com/kanakesh2006/Recon_Loop/actions/workflows/ci.yml)
[![200 unseen batches: 99.98% correct](https://img.shields.io/badge/200_unseen_batches-99.98%25_correct-brightgreen)](eval_report.md)
[![Python 3.12+](https://img.shields.io/badge/Python-3.12+-3776AB?logo=python&logoColor=white)](#tech-stack)
[![FastAPI](https://img.shields.io/badge/FastAPI-009688?logo=fastapi&logoColor=white)](#tech-stack)
[![React 19](https://img.shields.io/badge/React_19-20232A?logo=react&logoColor=61DAFB)](#tech-stack)
[![LangGraph](https://img.shields.io/badge/LangGraph-1C3C3C?logo=langgraph&logoColor=white)](#tech-stack)

ReconLoop reconciles an internal ledger, a payment gateway report and a bank statement. Rules match the orders and check that the amounts agree. AI explains what is left, citing the policy it relied on. A person decides, and every decision goes into an append-only audit trail.

![ReconLoop demo: upload three files, reconcile, inspect a chargeback, record a decision, question the copilot](docs/demo.gif)

*One real run on the sample files, using a temporary database. Only the waits for the AI are shortened. [Watch it in full HD](docs/demo.mp4).*

**On 200 batches the rules were never tuned on, 21,197 of 21,200 orders (99.98%) landed where they should, and no order was matched to the wrong rows.** The other 3 were sent to a person instead of being guessed. The data is synthetic; see [Measured Results](#measured-results).

---

## The Problem

Reconciliation remains a manual bottleneck for modern finance teams. Financial data is fragmented across three primary systems:

| Source | Primary Function | Sample Format |
|---|---|---|
| Internal Ledger | Order IDs, gross amounts, customer records | `order_a1b2..., 2499.00` |
| Gateway Settlement | Settlement IDs, deductions, fees, UTRs | `setl_k9m8..., net 2436.48` |
| Bank Statement | Raw banking entries with embedded UTR strings | `NEFT/HDFCN.../RZPPAYOUT` |

The core challenge in automated finance operations is **verification capacity**: trusting and auditing output at scale. One cherry-picked match proves nothing, so results here are measured on labelled batches.

## What ReconLoop Does

1. **Ingestion & Auto-Detection**: Drag-and-drop upload for Internal Ledger, Gateway Settlement and Bank Statement CSVs. The API detects each file's type and missing columns, accepts common header variants, encodings and date formats, and reports every row it had to skip. You can correct a file's type by hand. All amounts are normalized to integer paise.
2. **Tiered Reconciliation Engine**: Exact key matching (order ID to transaction reference, UTR extraction), then fuzzy matching (amount tolerance, date windows, RapidFuzz reference similarity, bundled payouts). A matching ID is not enough: order amount, gateway fee, GST and bank credit are checked against each other, so a short settlement or an overcharged fee is flagged. A chargeback is joined to the order it reverses.
3. **Confidence-Based Routing**: Every order ends up auto-matched, in review, or as an exception. Decisions are persisted to Supabase, where database triggers reject updates and deletes.
4. **Root-Cause Explainer**: Each open item gets a diagnosed root cause, the amount at stake, a suggested action and a policy reference. A LangGraph ReAct agent then writes a cited explanation with a **confidence score** for the largest breaks. Items are labelled as explained by AI or by rules.
5. **Human Resolution**: Reviewers approve, correct, write off or escalate an item from the dashboard. Each decision is appended to the audit trail; the original record is never changed. Later items with the same root cause show what reviewers usually decided, and the AI sees it too. A **Matched** view lists every matched order with the rows and evidence behind it.
6. **Conversational Copilot (Voice & Text)**: Ask about the run on the dashboard ("Why is order #4521 short?"). It lists items in the same order as the dashboard, and says so when nothing has been run yet. Voice input uses the Web Speech API.
7. **Streaming Progress**: Server-Sent Events, with a polling fallback if the stream drops.

## Architecture

[![ReconLoop system architecture](architecture.svg)](architecture.svg)

Matching uses no AI model, so the same files always give the same result. The AI layer can only read: it explains and answers, and cannot change a match, an amount or a decision. ([PNG version](architecture.png))

## Measured Results

| | Sample batch | 200 unseen batches |
|---|---|---|
| Orders | 86 | 21,200 |
| Landed in the expected bucket | **86 (100%)** | **21,197 (99.98%)** |
| Auto-matches joined to the right rows | 81 of 81 | 17,597 of 17,597 |
| Genuine breaks caught | 2 of 2 | 1,800 of 1,800 |
| False alarms among exceptions | 0 | 0 |
| Matched without a person | 94.2% | 83.0% |

- **The right answers are fixed first.** The generator records them as it creates each batch, and the pipeline never reads them.
- **Trust the unseen batches more.** The sample batch was used during development. The unseen ones use seeds that were never looked at while writing the rules, and add 7 harder cases, such as payouts where every ID agrees but the money does not.
- **The 3 misses** each have a twin: another order with the same price on the same day, and both bank references mistyped. The engine could not tell them apart, so it asked for review.
- **Scoring is strict.** A genuine break that only reaches review counts as an error, and a match counts as right only if it joins exactly the true rows.
- **Speed:** 3,000 to 7,500 orders per second on a laptop, on the sample and on 10,000 orders alike. It varies with what else the laptop is doing.
- **What this does not show:** the data is synthetic. It proves the engine handles the listed problems, not how often each happens in a real business.

Full metrics and method: [`eval_report.md`](eval_report.md).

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
| Synthetic Data | Python + Faker, with 8 kinds of edge case and 7 harder ones for the unseen batches |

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

Open **http://localhost:5173** (API docs at **http://localhost:8000/docs**). To try it without your own files, choose **Upload → Use sample data**, or upload the three CSVs in [`data/samples_spare`](data/README.md), which contain more kinds of break.

### Verification & Tests

```bash
.venv\Scripts\python -m pytest                       # 407 tests, no network or keys needed
.venv\Scripts\python data\validate_ground_truth.py   # ground-truth sanity check
cd frontend && npm run lint && npm test && npm run build   # 25 tests
```

`backend/eval/run_eval.py` regenerates the labeled batch (seeded, deterministic), reruns the pipeline, recomputes metrics against ground truth, scores 200 unseen batches, and updates `eval_report.md`. Add `--no-llm` or `--no-upload` to skip the external services.

## API

| Endpoint | Purpose |
|---|---|
| `GET /health` | Status and which services are configured |
| `GET /api/stats` | Latest run; `saved` and `notice` say whether it is in the audit log, and why not |
| `GET /api/exceptions?limit&offset` | Open items of the latest run, with resolutions and counts for the whole run |
| `GET /api/matches?limit&offset` | Matched orders of the latest run, with the rows and rule behind each |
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

## Deploying

1. Set `ACCESS_TOKEN` in the backend's environment. Without it, anyone who finds the address can read the data, record decisions and use up the AI quota.
2. Set `CORS_ORIGINS` to the dashboard's address, for example `https://reconloop.example.com`.
3. Build the frontend with `VITE_API_BASE` set to the backend's address. It is fixed at build time, so changing it needs a new build.
4. Serve both over HTTPS. Voice input needs it, and the token must not travel in clear text.
5. Run one backend worker. Behind a proxy, set `FORWARDED_ALLOW_IPS` to the proxy's address, or all visitors share one question limit.
6. `docker-compose.yml` publishes its ports on this machine only. Put a proxy in front, or change the port mapping once the token is set.

## Known Limits

- **One shared token, no user accounts.** Reviewer names are self-declared, and everyone with access sees the same latest batch.
- Jobs and the offline copy of the latest run live in one server process, so run a single worker.
- Groq's free tier allows 8,000 tokens a minute, and may cap each model per day (100 requests on the account used here; a question takes two or three). The app switches to the smaller model, waits briefly, or uses rule-based explanations, and labels which it used.

## Repository Layout

```
reconloop/
├── data/
│   ├── generate_synthetic.py     # labelled batch generator (8 edge cases, 7 harder ones)
│   ├── validate_ground_truth.py  # ground-truth sanity checks
│   ├── policies/                 # RAG knowledge base documents
│   ├── samples/                  # the sample batch: three CSVs + ground_truth.csv
│   └── samples_spare/            # a second, harder batch
├── backend/
│   ├── ingestion/                # canonical schema + 3 source mappers
│   ├── matching/                 # exact -> fuzzy -> amount checks -> diagnosis -> routing
│   ├── agents/                   # Pinecone RAG, LangGraph explainer + copilot
│   ├── audit/                    # append-only audit log, run repository, offline fallback
│   ├── eval/                     # metrics harness, unseen batches, report, CLI runner
│   └── api/                      # FastAPI app: routes, background jobs, schemas
├── frontend/                     # React + Tailwind dashboard & chat UI
├── tests/                        # backend test suite
├── docs/                         # database schema, raw formats, demo script and recording
├── eval_report.md                # generated: full measured evaluation
└── run_dev.py                    # starts backend + frontend together
```

## Design Principles

- **Integer Paise Precision**: All currency operations use integer paise to eliminate floating-point matching errors.
- **Typed Direction**: Transaction directions are explicitly typed (`credit`, `debit`) rather than sign-encoded.
- **Settlement Bridge**: Settlement records bridge the gap between internal ledgers and bank statements.
- **Graceful Degradation**: Every external service is optional. When one is missing or failing, the app falls back and says so.
- **Free-Tier Discipline**: The agents share one rate limiter, wait as long as the provider asks, and fall back to a second model.
