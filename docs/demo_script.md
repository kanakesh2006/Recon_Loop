# ReconLoop — 3-Minute Demo Script

> Deterministic demo: seed 42 means every order ID below is stable across runs.
> Total runtime: ~3 minutes. Rehearse once before recording/presenting.

## Pre-flight checklist (before the demo)

- [ ] `.env` present with `GROQ_API_KEY`, `PINECONE_API_KEY`, `SUPABASE_URL`, `SUPABASE_KEY`
- [ ] One fresh eval run completed: `.venv\Scripts\python backend\eval\run_eval.py` (writes `eval_report.md`, uploads the audit trail to Supabase). Check that it reports the upload: a paused Supabase project fails quietly into offline mode
- [ ] `docs/schema.sql` applied, and `SUPABASE_KEY` set to the project's secret key
- [ ] Knowledge base seeded (again after any change in `data/policies`): `.venv\Scripts\python backend\agents\vector_store.py data\policies`
- [ ] Terminal open at project root, venv activated
- [ ] Browser tab ready at `http://localhost:5173` (after starting `run_dev.py`)
- [ ] Fallback if Wi-Fi flakes: matching, the report and rule-based explanations work fully offline; only the copilot and AI explanations need the LLM (it degrades to a clean "unavailable" message, which is itself a talking point)

---

## Beat 1 — The Problem (0:00–0:30)

**Show:** the three raw CSVs side by side.

```
data/samples/internal_ledger.csv      (what the merchant's books say)
data/samples/gateway_settlement.csv   (what the gateway settled)
data/samples/bank_statement.csv       (what actually hit the bank)
```

**Say:**
- "Three systems, three different schemas, three different truths. Ledger has order IDs and gross amounts. The gateway has settlement IDs, fees, and UTRs. The bank has reference strings with UTRs buried inside them."
- "86 transactions in this batch — and we deliberately injected 26 broken ones: bundled payouts, partial refunds, typos, duplicates, delayed settlements, chargebacks. This is what finance teams actually face."

## Beat 2 — The Engine (0:30–1:15)

**Run:** `.venv\Scripts\python backend\eval\run_eval.py`

**Say (while it runs, ~30 seconds with AI explanations, much faster with `--no-llm`):**
- "One command closes the loop: normalize three sources into one canonical schema, tiered matching — exact keys first, then fuzzy with amount/date/reference tolerance — then every decision routed by confidence and written to an append-only Supabase audit trail that the database itself refuses to edit."
- Point at the output: **94.2% auto-match rate, 100% routing accuracy, 2 honest exceptions, and 2,650 of 2,650 events right across 25 stress batches.**
- "Ground truth was labeled before the pipeline ever ran — these numbers are measured, not claimed."

## Beat 3 — The Dashboard (1:15–1:50)

**Run:** `.venv\Scripts\python run_dev.py` → open `http://localhost:5173`

**Say:**
- "The stats panel reads straight from the Supabase audit trail — the same numbers, nothing hand-typed. If the database is down, the dashboard says so instead of pretending."
- Optional: **Upload → Use sample data** runs the whole loop live in the browser.
- "81 of 86 orders matched on their own, 94.2%. That leaves 7 items to look at: 2 exceptions and 5 for review. They cover the 5 orders that did not match, plus 2 orders that matched but were entered twice in the ledger."

## Beat 4 — Honest Exceptions (1:50–2:30)

**Show:** the items under **Exceptions and reviews**. The numbers match the cards above.

**Say:**
- "Here's the part most demos hide: what the system could NOT resolve."
- "Two chargebacks. The order has no normal settlement, only a reversal. The engine joins the order, the reversal and the bank debit into one item and refuses to settle it. The explainer agent looked up the transaction, found our chargeback policy, and wrote this explanation with a suggested action."
- "This is the difference between detection and explanation — and we prove both on a held-out batch, including our own failure cases."

**Do:** click **Resolve** on a chargeback, pick a decision, add a note, save. "The human decision is appended to the same audit trail. The original record stays untouched."

## Beat 5 — The Copilot (2:30–3:00)

**Type into the chat panel:**

```
What is the total fee for order_nhj7xvg0fn9xuy and how is it calculated?
```

(Expect ₹25.63: a ₹21.72 fee plus ₹3.91 GST. Or ask "Can you explain the first few
errors?": the answer follows the order on the dashboard. Fees need the uploaded rows, so
run the sample first if the server was restarted.)

**Say:**
- "The copilot answers with tool calls against the live transaction index and the policy knowledge base — grounded and cited. It is read-only: ask it to approve a refund and it will refuse."
- Close: "Detect, explain, resolve, audit — one loop, closed end to end. That's ReconLoop."

---

## If something breaks live

| Symptom | Fallback |
|---|---|
| Copilot reply is an error message | Say: "free-tier API hiccup — the retry layer usually absorbs it; notice it degrades gracefully instead of crashing" and ask a second question |
| Dashboard says there is no run yet | Use **Upload → Use sample data**, or run `run_eval.py` and click Refresh |
| Banner says the run is not saved | The banner gives the reason, such as a wrong key or a paused free project. Everything else still works |
| `run_dev.py` port conflict | Backend on :8000, frontend on :5173 — free the ports or use `docker compose up` |
| Everything fails | `eval_report.md` at the repo root contains the full measured evaluation, including the honest exception list — walk the judges through it |
