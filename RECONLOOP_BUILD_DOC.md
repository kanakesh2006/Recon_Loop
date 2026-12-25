# ReconLoop
### A Multi-Source Reconciliation Agent with Explainable, Conversational Exception Resolution
**Razorpay AI Buildathon — Track 04: AI Finance Controller**

> This document is the single source of truth for this build. It captures the problem, the evaluation bar, the chosen solution, the full architecture, the data model, the evaluation plan, and a build sequence. Use it as the shared reference for yourself and any AI coding assistant working on this project — when in doubt, this doc is the spec.

---

## 1. Problem Statement (Track 04, as given)

**Track objective:** Run the books and the cash position — close one real finance-ops loop end to end, on real (synthetic) volume, not a cherry-picked demo.

**What must be built:** An agent that closes **one finance-ops loop** — reconciliation, settlement explanation, or a related workflow — operating across a **50+ record batch of synthetic data**, reporting a **match rate** and a list of **exceptions it could not resolve**.

**Why this track exists:** Reconciliation, settlement, and forecasting are still largely manual at most companies, even as generation-side AI has gotten good. The bottleneck in 2026 is **verification capacity** — being able to trust and check AI output at volume — not generation speed.

**Official example directions:**
1. Multi-source reconciliation
2. Settlement Q&A agent
3. Forward cash forecaster
4. Tax-line matcher

**Evaluation bar (what the panel is explicitly told to check for):**
- **Throughput** — does it work at volume, not just on one hand-picked example
- **Measured accuracy** — real numbers, not a claim
- **Honest exception list** — what it could *not* resolve, and why
- Explicit warning: "one cherry-picked match proves nothing" — the panel is primed to distrust demos that avoid showing failure cases

---

## 2. Why ReconLoop, Not a Simpler Reconciliation Bot

Before finalizing, we compared five directions on feasibility, business impact, fit to the evaluation bar, technical complexity, and — critically — uniqueness against what Razorpay has **already shipped**:

| Direction | Feasibility | Impact | Fit to Eval Bar | Complexity | Uniqueness |
|---|:---:|:---:|:---:|:---:|:---:|
| A. Simple 2-way bank↔settlement matcher | 9/10 | 5/10 | 6/10 | 3/10 | 2/10 — duplicates shipped products |
| B. Multi-source reconciliation, rules+ML only | 8/10 | 7/10 | 7/10 | 5/10 | 6/10 |
| **C. Multi-source reconciliation + RAG exception explainer + Q&A copilot (chosen)** | 7/10 | 9/10 | 9/10 | 7/10 | 9/10 |
| D. Standalone tax-line matcher | 6/10 | 5/10 | 6/10 | 6/10 | 7/10 — narrow, higher domain-accuracy risk |
| E. Forward cash forecaster | — | — | — | — | ruled out — already live in Razorpay's Agent Studio |

**Why Option C wins:**

Razorpay already runs two reconciliation products in production:
- **Razorpay Recon** (POS/offline retail) — an AI-powered auto-reconciliation dashboard, marketed as improving finance-ops efficiency by ~80%.
- **RazorSense "Intelligent Reconciliation"** (their new agentic merchant dashboard) — a merchant uploads a *screenshot* of a bank statement, and an agent extracts UTR numbers/amounts and cross-references them against Razorpay's own records to flag discrepancies.

Both are **two-way** (bank ↔ one settlement source), **single-merchant**, **UI/screenshot-driven** tools. A submission that rebuilds this will read as a weaker clone of something the judges already use internally.

ReconLoop is differentiated on three specific axes the shipped products don't cover:
1. **N-way reconciliation** — three heterogeneous sources at once (internal ledger, gateway settlement, bank statement), not a single bank-vs-settlement pair.
2. **Explainability, not just detection** — every exception gets a grounded, cited, plain-English explanation of *why* it broke, not just a flag.
3. **Provable rigor** — 200 labelled batches the rules were never tuned on, plus an honest exception list, matching exactly what the evaluation bar asks for and what most hackathon submissions will skip.

---

## 3. Solution Overview

**One-line pitch:** *ReconLoop ingests order, settlement, and bank data from three different formats, auto-matches them through tiered rules and fuzzy matching, and — where the shipped Razorpay tools stop at "here's a mismatch" — uses a RAG-grounded agent to explain why each exception happened and lets a finance user ask about it conversationally, with every decision logged to an audit trail and measured on labelled batches it was never tuned on.*

**The one finance-ops loop being closed:** *Detect a reconciliation break → explain it with grounded evidence → let a human resolve it fast (or auto-resolve high-confidence cases) → log everything for audit.*

---

## 4. Architecture

![ReconLoop Architecture](architecture.svg)

### Layer-by-layer breakdown

**Layer 1 — Data Sources**
- Internal order/ledger records (what the merchant's system thinks happened)
- Razorpay-style settlement report, synthetic (payment gateway's record of what settled)
- Bank statement feed, as CSV (what actually hit the bank account)
- Drag-and-drop CSV upload that detects each file's type from its columns, with a manual override
- A synthetic data generator produces all of the above with realistic, deliberately-broken edge cases baked in (see Section 6)

**Layer 2 — Ingestion & Normalization**
- A schema mapper takes three differently-shaped sources (different column names, date formats, currency representations) and maps them into one **canonical transaction schema** (amounts in integer paise, typed direction, source-prefixed IDs)
- This layer is what makes "multi-source" actually true rather than three separate two-way matchers bolted together

**Layer 3 — Tiered Matching Engine**
- **Stage 1 — Exact match:** order ID between ledger and settlement; UTR and equal amount between settlement and bank. Cheapest, highest-confidence, run first.
- **Stage 2 — Fuzzy match:** tolerance bands for amount (fee/rounding drift), sliding-window date matching (settlement delay), UTR similarity (RapidFuzz), one-to-many handling for bundled payouts.
- **Stage 3 — Amount checks and routing:** checks that order amount, fee, GST, net and bank credit agree within ₹2, joins chargebacks to the order they reverse, and routes each order by confidence into **auto-matched**, **needs review**, or **exception**. No AI model takes part in matching.
- **Diagnosis:** every open item gets a root cause, the amount at stake, a suggested action and a policy reference, with or without an LLM.

**Layer 4 — Agentic Reasoning (built on LangGraph ReAct Agent + Groq)**
- **Vector store / RAG knowledge base:** Pinecone Serverless (768-d, embedded with Pinecone's `llama-text-embed-v2`), containing fee schedules, refund/chargeback policy docs, amount-mismatch and settlement delay rules. If it is unavailable, the same files are searched by keyword.
- **Exception Explainer Agent:** for every item that lands in the exception queue, retrieves relevant grounded context and produces a plain-English explanation ("this is short by ₹12 because Razorpay's standard 2% + ₹3 fee wasn't netted out in the ledger entry") along with an **AI Confidence Score** and suggested resolutions.
- **Settlement Q&A Copilot:** a chat interface over the same data — "why is order #4521 short by ₹12?" — featuring **Web Speech API Voice Dictation** for hands-free queries.

**Layer 5 — Audit Trail & Evaluation Harness**
- **Append-only audit log:** Supabase (PostgreSQL), with triggers that reject changes to history, stores every match/no-match decision, rule/model fired, confidence score, timestamp, and LLM explanations.
- **Evaluation harness:** scores the 86-order sample batch (94.2% auto-matched, 86 of 86 in the expected bucket) and 200 unseen batches (21,197 of 21,200, with no order joined to the wrong rows). It also reports speed (3,000 to 7,500 orders/sec at 10,000 orders), exception precision/recall and an **honest exception list**.

**Layer 6 — Interface**
- React 19 + TypeScript + Vite + Tailwind CSS v4 dashboard: open items with their explanation and decision, matched orders with the evidence behind each, the copilot, and live progress over Server-Sent Events (SSE).
- Every request goes through the API's access checks: optional token, cross-site guard, size and question limits.

---

## 5. Data Model

### Canonical transaction schema (post-normalization)

```json
{
  "txn_id": "string",
  "source": "ledger | settlement | bank",
  "amount": "integer paise, always positive",
  "direction": "credit | debit",
  "currency": "INR",
  "date": "ISO-8601",
  "reference": "string",
  "counterparty": "string",
  "type": "payment | refund | fee | chargeback | adjustment",
  "raw_record": "original row, preserved for audit"
}
```

### Match record (written to the audit log)

```json
{
  "match_id": "string",
  "txn_ids": ["ledger_txn_id", "settlement_txn_id", "bank_txn_id"],
  "match_stage": "exact | fuzzy | unmatched",
  "confidence_score": 0.0,
  "status": "auto_matched | needs_review | exception",
  "rule_or_model": "string, e.g. exact_ledger_settlement_ref+exact_settlement_bank_utr",
  "matched_at": "ISO-8601",
  "explanation": "LLM or rule-based text for every open item",
  "details": {
    "root_cause": "e.g. chargeback | duplicate_ledger_entry | pending_settlement",
    "reason": "string",
    "suggested_action": "string",
    "policy": "policy file name",
    "exposure_paise": 0,
    "explanation_source": "llm | rules"
  }
}
```

### Resolution record (one per human decision; the latest wins)

```json
{
  "match_id": "string",
  "root_cause": "copied from the match record",
  "action": "approved | corrected | written_off | escalated",
  "note": "string",
  "resolved_by": "self-declared name",
  "resolved_at": "ISO-8601"
}
```

`docs/schema.sql` is the authoritative definition. Triggers reject UPDATE, DELETE and TRUNCATE on all three tables.

---

## 6. Synthetic Data & Evaluation Plan

This is the part that satisfies "measured accuracy" and "honest exception list" — treat it as seriously as the matching engine itself.

### Building the labelled batches (50+ records minimum)

Two batches ship in `data/` ([guide](data/README.md)), and the evaluation generates 200 more from seeds never used while writing the rules. Those add 7 harder cases, listed in `docs/raw_schemas.md`.

Generate a labeled dataset where you **know the ground truth** before the pipeline ever sees it. Deliberately inject these edge cases, in roughly this mix:

| Edge case | What it tests |
|---|---|
| Clean exact matches (majority of records) | Baseline correctness |
| Bundled settlement (1 bank credit = many orders netted) | One-to-many matching |
| Partial refund / partial charge | Amount-tolerance logic |
| Fee/tax rounding differences (₹0.01–₹2) | Fuzzy amount matching |
| Duplicate transaction IDs | Deterministic matching robustness |
| Delayed settlement (date drift of 1-5 days) | Sliding-window date matching |
| Data-entry typo in a reference field | Token/fuzzy string matching |
| Legitimately pending order (no settlement yet) | Must **not** be flagged as a break |
| Chargeback/reversal entries | Exception classification |

### What to report (this becomes a slide/section in the pitch)

- **Match rate** — % auto-matched, % needing review, % true exceptions
- **Precision/recall** on exception classification (did it correctly flag the records that were genuinely broken, without over-flagging clean ones?)
- **Throughput** — batch processing time, records/sec
- **Honest exception list** — every record the system could not resolve, with the Exception Explainer's stated reason. This list should exist and be shown, not hidden. The track's own bar explicitly punishes hiding failure cases.

---

## 7. Feature List

**Core (must-have for submission):**
- [x] Multi-source ingestion (minimum 3 sources: ledger, settlement, bank)
- [x] Canonical schema normalization
- [x] Tiered matching engine (exact → fuzzy → confidence scoring)
- [x] Exception queue with RAG-grounded explanations
- [x] Append-only audit trail for every decision, including human resolutions
- [x] Evaluation harness against a labelled sample and 200 unseen batches, with reported metrics
- [x] Dashboard showing matched ledger + exceptions + metrics

**High-value additions (strong differentiators if time allows):**
- [x] Conversational Settlement Q&A copilot
- [ ] Tax-line matcher (4th source)
- [x] "One failure handled gracefully" — a specific, demoable case where the system correctly identifies it *cannot* resolve something and says so, rather than guessing

**Stretch (only if core is fully solid):**
- [x] Learn-from-correction loop (human resolves an exception → the decision is shown, preselected and given to the agents for later items with the same root cause)
- [ ] Live Razorpay test-mode API pull instead of static CSV

---

## 8. Final Tech Stack

| Layer | Tool | Description |
|---|---|---|
| Backend API | FastAPI + Uvicorn | Server-Sent Events (SSE) streaming progress & REST endpoints |
| Frontend | React 19 + TypeScript + Vite + Tailwind CSS v4 | Upload with file checks, dashboard, copilot by text or voice (Web Speech API) |
| Matching engine | Python, pandas, rapidfuzz | Tiered exact key & fuzzy reference matching (integer paise arithmetic) |
| Audit trail & Database | Supabase (PostgreSQL) | Append-only audit log, match records, explanations, human resolutions |
| Vector store (RAG) | Pinecone Serverless | 768-d index, one namespace per embedding model |
| Embeddings | Pinecone Inference | `llama-text-embed-v2` (768-d) |
| Agent Framework | LangChain + LangGraph | ReAct Agent with opt-in LangSmith tracing & bounded per-session memory |
| LLMs | Groq API | Primary: `openai/gpt-oss-120b`, Fallback: `openai/gpt-oss-20b` |
| Synthetic data | Python + Faker | Seeded, labelled batches: 8 edge cases, plus 7 harder ones for the unseen batches |

---

## 9. Repository Structure

```
reconloop/
├── README.md                            # problem, solution, how to run, metrics summary
├── architecture.svg, architecture.png   # system architecture diagram (the PNG is exported from the SVG)
├── data/
│   ├── README.md                        # what each batch contains and should show
│   ├── generate_synthetic.py            # produces the labelled batches
│   ├── validate_ground_truth.py         # ground-truth sanity check
│   ├── policies/                        # RAG knowledge base documents
│   ├── samples/                         # the sample batch: three CSVs + ground_truth.csv
│   └── samples_spare/                   # a second, harder batch
├── backend/
│   ├── ingestion/                       # schema mappers per source (ledger, settlement, bank)
│   ├── matching/                        # exact, fuzzy, confidence router pipeline
│   ├── agents/                          # Pinecone RAG, LangGraph explainer + copilot
│   ├── audit/                           # audit logger + run repository
│   ├── eval/                            # evaluation harness + metrics report
│   └── api/                             # FastAPI routes, background jobs, schemas
├── frontend/                            # React 19 + Tailwind v4 dashboard & chat UI
├── tests/                               # backend test suite
├── docs/                                # database schema, raw formats, demo script and recording
├── eval_report.md                       # generated: full measured evaluation
└── run_dev.py                           # starts backend + frontend together
```

---

## 10. Suggested Build Sequence

1. **Data first.** Build the synthetic data generator and the labelled batches before writing any matching logic. If you don't know ground truth up front, you can't measure anything honestly later.
2. **Canonical schema + ingestion.** Get all 3 sources normalized into one shape.
3. **Exact matcher.** Get the easy 40-60% working and logged to the audit trail.
4. **Fuzzy matcher + confidence scorer.** This is where most of the match-rate gain comes from — budget real time here.
5. **Evaluation harness.** Wire up metrics reporting early, even with a partial pipeline — this makes every subsequent change measurable instead of guessed.
6. **Exception Explainer agent (RAG).** Once exceptions are reliably identified, layer in grounded explanations.
7. **Q&A copilot.** Reuses the same RAG knowledge base and matched/exception data — should be fast to add once Step 6 exists.
8. **Dashboard + polish.** Wire the UI last, once the underlying metrics are real.
9. **Pitch prep.** Script the 5-minute video around: the problem → the architecture → live demo including a real failure case → the metrics.

---

## 11. Risks & Mitigations

| Risk | Mitigation |
|---|---|
| Synthetic data looks too clean / doesn't stress the system | Deliberately author edge cases (Section 6) before building the matcher; don't generate purely random data |
| RAG explanations sound plausible but are wrong (hallucination) | Always cite the specific source record/policy doc the explanation is grounded in; if no grounding exists, the agent should say "insufficient information" rather than guess |
| Over-claiming accuracy | Report the real number from the unseen batches, including the exception list — the track explicitly penalizes cherry-picking |
| Running out of time before the Q&A copilot / tax-matcher extensions | These are explicitly scoped as "high-value additions," not core — the core pipeline (Section 7) must work standalone first |

---

## 12. Sources Consulted

- Razorpay AI Buildathon official page — track descriptions and evaluation bars
- Razorpay Recon (POS AI reconciliation) — razorpay.com/newsroom
- Razorpay Agentic Platform / RazorSense "Intelligent Reconciliation" — razorpay.com/blog
- Razorpay Optimizer Single View Recon — razorpay.com/blog
- Industry reconciliation matching technique references (fuzzy matching tiers, confidence thresholds, straight-through match-rate benchmarks) — reconart.com, optimus.tech, highradius.com, phoenixstrategy.group

---

*This document is meant to evolve. Update the feature checklist and metrics table as the build progresses — this file, not memory, should stay the single reference point for both you and any AI assistant working on this project.*
