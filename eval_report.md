# ReconLoop — Evaluation Report

**Generated:** 2026-12-25 16:28:01 &nbsp;|&nbsp; **Seed:** 42 &nbsp;|&nbsp; **Batch:** 86 labeled events

## 1. Executive Summary

ReconLoop closed one full finance-ops reconciliation loop on a labeled synthetic batch: ingestion of three heterogeneous sources, tiered matching, and honest exception reporting — with every decision written to an append-only audit trail.

**Overall auto-match rate: 94.2%**

## 2. Throughput

| Metric | Value |
|---|---|
| Batch size | 86 events |
| Processing time | 28.9 ms (median run) |
| Throughput | 2,977 events/sec |

## 3. Match Rate Breakdown

| Bucket | Events | % of batch |
|---|---|---|
| Auto-matched | 81 | 94.2% |
| Needs review | 3 | 3.5% |
| Exception | 2 | 2.3% |

## 4. Edge-Case Performance

| Category | Total | Auto | Review | Exception | Expected | Accuracy |
|---|---|---|---|---|---|---|
| bundled_match | 6 | 6 | 0 | 0 | matched | 100.0% |
| chargeback | 2 | 0 | 0 | 2 | exception | 100.0% |
| clean_match | 60 | 60 | 0 | 0 | matched | 100.0% |
| date_drift | 3 | 3 | 0 | 0 | matched | 100.0% |
| duplicate_id | 2 | 2 | 0 | 0 | matched | 100.0% |
| partial_refund | 3 | 3 | 0 | 0 | matched | 100.0% |
| pending | 3 | 0 | 3 | 0 | pending | 100.0% |
| ref_typo | 3 | 3 | 0 | 0 | matched | 100.0% |
| rounding_diff | 4 | 4 | 0 | 0 | matched | 100.0% |
| **Total** | **86** | **81** | **3** | **2** | — | **100.0%** |

## 5. Routing Accuracy

**100.0%** of events (86/86) landed in the pipeline bucket expected by the ground truth.

| Metric | Value | What it answers |
|---|---|---|
| Exception precision | 100.0% | Of the events flagged as exceptions, how many were genuine breaks? |
| Exception recall | 100.0% | Of the genuine breaks, how many were flagged? |
| Link accuracy | 100.0% | Of the auto-matches, how many joined the true settlement and bank rows? |

## 6. Honest Exception List

Every record the system could not resolve, with the rule that fired and the stated reason. Shown, not hidden.

1. `led_order_3pt5r5rc6zs62y, stl_setl_p9p9w4j66cnolj, bnk_dr_REV/HDFCN20260713145822897/CHARGEBACK` — rule `chargeback_reversal` — reason: order of ₹1,603.00 was reversed by a chargeback of ₹1,603.00 on 2026-07-13 and debited by the bank; these files hold no settlement of the original payment
   Explanation: The ledger shows a completed ₹1,603.00 sale, but the settlement file contains a chargeback debit of the same amount on 2026‑07‑13, and the bank statement shows a matching debit with a REV reference. Because the ledger never records the reversal, ReconLoop flags this as a chargeback exception (policy “chargeback_policy.md” explains that a chargeback creates a genuine break that must be manually confirmed). Resolve by checking the dispute status in the gateway dashboard and then posting a chargeback entry in the ledger that references the original order; if the dispute is won, a later settlement will credit the amount back. Sources: chargeback_policy.md, order_3pt5r5rc6zs62y, setl_p9p9w4j66cnolj.
2. `led_order_ad3wrdhw9re2q6, stl_setl_qjqijc1ydmt8vt, bnk_dr_REV/HDFCN20260805300341906/CHARGEBACK` — rule `chargeback_reversal` — reason: order of ₹1,373.00 was reversed by a chargeback of ₹1,373.00 on 2026-08-05 and debited by the bank; these files hold no settlement of the original payment
   Explanation: The ledger shows a completed ₹1,373.00 payment (order_ad3wrdhw9re2q6) that was later reversed by a chargeback on 2026‑08‑05, with a matching bank debit (REV/HDFCN20260805300341906/CHARGEBACK). Because the settlement feed only contains the negative chargeback entry and no positive settlement for the original payment, ReconLoop flags it as an exception under the chargeback_reversal rule. To resolve, confirm the dispute in the gateway dashboard and record a chargeback entry in the ledger linked to the original order; if the dispute is won, a compensating credit will appear in a future settlement. This follows the chargeback_policy.md guidance.

## 7. Methodology

The generator records the right answer for every order as it creates the batch, and the pipeline never reads those answers. An event counts as correct only in its one expected bucket: a genuine break that merely reaches review is an error. This batch was also used during development, so section 8, on unseen batches, is the better guide to accuracy. The data is synthetic: these results show the engine handles the listed failure modes, not how often each occurs in production.

## 8. Unseen Batches

200 further batches (21,200 events) from seeds never used while the matching rules were written, each with extra breaks where every identifier agrees but the money does not. Ground truth comes from the generator, as above.

| Metric | Result |
|---|---|
| Routed to the expected bucket | 99.98% (21,197/21,200) |
| Auto-matches linked to the true rows | 100.0% (17,597/17,597) |
| Genuine breaks caught | 100.0% (1,800/1,800) |
| False alarms among exceptions | 0 of 1,800 |

| Category | Events | Routed as expected |
|---|---|---|
| bank_rounding | 600 | 100.0% |
| bank_short_credit | 400 | 100.0% |
| bundled_match | 1200 | 100.0% |
| chargeback | 400 | 100.0% |
| clean_match | 12000 | 100.0% |
| date_drift | 600 | 100.0% |
| duplicate_id | 400 | 100.0% |
| fee_overcharge | 600 | 100.0% |
| gross_mismatch | 400 | 100.0% |
| missing_bank_credit | 600 | 100.0% |
| partial_refund | 600 | 100.0% |
| pending | 600 | 100.0% |
| ref_typo | 600 | 100.0% |
| rounding_diff | 800 | 100.0% |
| same_price_typos | 800 | 99.6% |
| short_settlement | 600 | 100.0% |
