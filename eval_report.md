# ReconLoop — Evaluation Report

**Generated:** 2026-12-25 14:21:07 &nbsp;|&nbsp; **Seed:** 42 &nbsp;|&nbsp; **Batch:** 86 labeled events

## 1. Executive Summary

ReconLoop closed one full finance-ops reconciliation loop on a held-out labeled batch: ingestion of three heterogeneous sources, tiered matching, and honest exception reporting — with every decision written to an append-only audit trail.

**Overall auto-match rate: 94.2%**

## 2. Throughput

| Metric | Value |
|---|---|
| Batch size | 86 events |
| Processing time | 23.6 ms |
| Throughput | 3,649 events/sec |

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
   Explanation: The exception was raised because the original ledger order (₹1,603.00 credit on 2026‑07‑07) was later reversed by a chargeback, which appears only as a negative settlement entry and a bank debit (UTR REV/…/CHARGEBACK) but not as a matching settlement for the order, so the exact‑match rule flags it as an unresolved break. The chargeback policy states that such reversals intentionally remain unmatched in the ledger and must be confirmed and recorded manually. Resolve by verifying the dispute in the gateway dashboard and creating a chargeback entry in the ledger that references the original order; if the dispute is later won, apply the compensating credit when it arrives.
2. `led_order_ad3wrdhw9re2q6, stl_setl_qjqijc1ydmt8vt, bnk_dr_REV/HDFCN20260805300341906/CHARGEBACK` — rule `chargeback_reversal` — reason: order of ₹1,373.00 was reversed by a chargeback of ₹1,373.00 on 2026-08-05 and debited by the bank; these files hold no settlement of the original payment
   Explanation: The exception was raised because the original ledger order (₹1,373.00) has no matching settlement entry – the payment was later reversed by a chargeback, which appears only as a negative settlement and a bank debit, leaving the ledger order unmatched as intended by the chargeback policy [chargeback_policy.md]. The transaction record shows the ledger order still marked “completed” with no settlement, while the settlement and bank files contain the chargeback debit [led_order_ad3wrdhw9re2q6]. To resolve, verify the dispute in the gateway dashboard and then create a chargeback entry in the internal ledger that references the original order.

## 7. Methodology

Metrics are computed against a held-out labeled batch generated with known ground truth (seeded, deliberately injected edge cases) — not self-reported. Ground truth was fixed before the pipeline ever ran; per-category accuracy and the exception list above are measured, not claimed. The data is synthetic: these results show the engine handles the listed failure modes, not how often each occurs in production.

## 8. Robustness Across Seeds

25 further batches (2,650 events), each with extra breaks where every identifier agrees but the money does not. Ground truth comes from the generator, as above.

| Metric | Result |
|---|---|
| Routed to the expected bucket | 100.0% (2,650/2,650) |
| Auto-matches linked to the true rows | 100.0% (2,200/2,200) |
| Genuine breaks caught | 100.0% (225/225) |
| False alarms among exceptions | 0 of 225 |

| Category | Events | Routed as expected |
|---|---|---|
| bank_rounding | 75 | 100.0% |
| bank_short_credit | 50 | 100.0% |
| bundled_match | 150 | 100.0% |
| chargeback | 50 | 100.0% |
| clean_match | 1500 | 100.0% |
| date_drift | 75 | 100.0% |
| duplicate_id | 50 | 100.0% |
| fee_overcharge | 75 | 100.0% |
| gross_mismatch | 50 | 100.0% |
| missing_bank_credit | 75 | 100.0% |
| partial_refund | 75 | 100.0% |
| pending | 75 | 100.0% |
| ref_typo | 75 | 100.0% |
| rounding_diff | 100 | 100.0% |
| same_price_typos | 100 | 100.0% |
| short_settlement | 75 | 100.0% |
