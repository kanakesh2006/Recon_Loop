# ReconLoop — Evaluation Report

**Generated:** 2026-12-25 19:42:45 &nbsp;|&nbsp; **Seed:** 42 &nbsp;|&nbsp; **Batch:** 86 labeled events

## 1. Executive Summary

This report scores ReconLoop on a labeled synthetic batch: it reads three differently formatted sources, matches them in tiers, and lists everything it could not settle.

**Overall auto-match rate: 94.2%**

## 2. Throughput

| Metric | Value |
|---|---|
| Batch size | 86 events |
| Processing time | 15.5 ms (median run) |
| Throughput | 5,552 events/sec |

Measured on one machine. Speed changes with the hardware and with what else it is running; the accuracy figures below do not.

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
| Link accuracy | 100.0% | Of the auto-matches, how many joined exactly the true settlement and bank rows? |

## 6. Honest Exception List

Every record the system did not settle by itself, with the rule that fired and the stated reason. Shown, not hidden.

### Exceptions (2)

1. `led_order_3pt5r5rc6zs62y, stl_setl_p9p9w4j66cnolj, bnk_dr_REV/HDFCN20260713145822897/CHARGEBACK` — rule `chargeback_reversal` — reason: order of ₹1,603.00 was reversed by a chargeback of ₹1,603.00 on 2026-07-13 and debited by the bank; these files hold no settlement of the original payment
   AI explanation: The exception was raised because the original ₹1,603.00 order (ledger credit) was later fully reversed by a chargeback, which appears as a negative settlement entry and a matching bank debit (UTR REV/.../CHARGEBACK) with no settlement of the original payment, matching the “chargeback” pattern described in the chargeback policy (chargeback_policy.md). Since the ledger still shows the order as completed while the settlement feed only contains the reversal, ReconLoop flags it as an exception. Resolve it by confirming the dispute in the gateway dashboard and recording a chargeback entry against the order in the ledger, as suggested in both the rule details and policy (order_3pt5r5rc6zs62y).
2. `led_order_ad3wrdhw9re2q6, stl_setl_qjqijc1ydmt8vt, bnk_dr_REV/HDFCN20260805300341906/CHARGEBACK` — rule `chargeback_reversal` — reason: order of ₹1,373.00 was reversed by a chargeback of ₹1,373.00 on 2026-08-05 and debited by the bank; these files hold no settlement of the original payment
   AI explanation: The exception was raised because the original ₹1,373.00 order was fully reversed by a charge‑back on 2026‑08‑05, which appears as a negative settlement entry and a matching bank debit (see the ledger row order_ad3wrdhw9re2q6 and the chargeback policy that defines such reversals as intentional breaks [chargeback_policy.md] [order_ad3wrdhw9re2q6]). Since no settlement of the original payment exists, ReconLoop flags it for manual handling. Resolve it by confirming the dispute in the gateway dashboard and recording a chargeback entry against the order in the ledger, as recommended in the policy.

### Waiting for review (5)

This can exceed the review count in section 3, which counts orders: an extra copy of a matched order is listed here as its own item.

1. `led_order_zpxvpbl9ot7txk` — rule `pending_order` — reason: the ledger still marks this order of ₹99,943.00 from 2026-07-02 as pending, and no settlement for it has arrived
2. `led_order_g5dzx5qjicjdan` — rule `pending_order` — reason: the ledger still marks this order of ₹79,266.50 from 2026-07-12 as pending, and no settlement for it has arrived
3. `led_order_eybisbo551ldqn#2` — rule `possible_duplicate` — reason: order order_eybisbo551ldqn appears more than once in the ledger; this copy of ₹56,795.00 has no settlement of its own
4. `led_order_dr5xyfc4kl8cgn` — rule `pending_order` — reason: the ledger still marks this order of ₹22,925.99 from 2026-07-20 as pending, and no settlement for it has arrived
5. `led_order_1b3jczucqmrunj#2` — rule `possible_duplicate` — reason: order order_1b3jczucqmrunj appears more than once in the ledger; this copy of ₹4,662.99 has no settlement of its own

## 7. Methodology

The generator records the right answer for every order as it creates the batch, and the pipeline never reads those answers. An event counts as correct only in its one expected bucket: a genuine break that merely reaches review is an error. This batch was also used during development, so section 8, on unseen batches, is the better guide to accuracy. The data is synthetic: these results show the engine handles the listed failure modes, not how often each occurs in production.

## 8. Unseen Batches

200 further batches (21,200 events) from seeds never used while the matching rules were written. Each adds harder cases: short settlements, changed order amounts, overcharged fees, bank credits that are short, missing or rounded, and same-price orders whose bank references are both mistyped. Ground truth comes from the generator, as above.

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
