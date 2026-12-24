# ReconLoop — Evaluation Report

**Generated:** 2026-12-25 01:21:09 &nbsp;|&nbsp; **Seed:** 42 &nbsp;|&nbsp; **Batch:** 86 labeled events

## 1. Executive Summary

ReconLoop closed one full finance-ops reconciliation loop on a held-out labeled batch: ingestion of three heterogeneous sources, tiered matching, and honest exception reporting — with every decision written to an append-only audit trail.

**Overall auto-match rate: 94.2%**

## 2. Throughput

| Metric | Value |
|---|---|
| Batch size | 86 events |
| Processing time | 23.3 ms |
| Throughput | 3,693 events/sec |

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

1. `led_order_ad3wrdhw9re2q6` — rule `no_match_found` — reason: order of ₹1,373.00 was reversed by a chargeback of ₹1,373.00 on 2026-08-05
   Explanation: The ledger shows a completed ₹1,373.00 order (led_order_ad3wrdhw9re2q6) that was later reversed by a chargeback of the same amount, so the settlement feed contains a negative “chargeback” entry that does not match the original ledger row, causing the “no_match_found” exception (as described in the chargeback policy). This is expected behavior: chargebacks intentionally break the exact‑match rule and must be handled manually. Resolve it by confirming the dispute in the gateway dashboard and then recording a corresponding chargeback entry against the original order in the ledger. (Policy: chargeback_policy.md; Transaction: led_order_ad3wrdhw9re2q6)
2. `led_order_3pt5r5rc6zs62y` — rule `no_match_found` — reason: order of ₹1,603.00 was reversed by a chargeback of ₹1,603.00 on 2026-07-13
   Explanation: The ledger shows a completed ₹1,603.00 order (led_order_3pt5r5rc6zs62y) that was later reversed by a chargeback of the same amount, so the settlement feed contains a negative “chargeback” entry that cannot pair with the original ledger row, causing a no‑match exception by design (chargeback_policy.md). This is expected behavior: the chargeback settlement matches the bank debit, but the original order remains unmatched until a manual chargeback record is added. Resolve by confirming the dispute in the gateway dashboard and creating a corresponding chargeback entry in the ledger linked to the original order. [policy: chargeback_policy.md] [transaction: led_order_3pt5r5rc6zs62y]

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
