# Chargeback & Reversal Policy

A chargeback (dispute) reverses a previously settled payment.

## How chargebacks appear in the data

- The settlement feed contains a **negative net_amount** entry with `status="chargeback"` and `txn_type="chargeback"`, referencing the original order via `txn_ref`.
- The bank statement shows a corresponding **debit** (money leaving the account) whose reference contains the reversal UTR, typically formatted `REV/{utr}/CHARGEBACK`.
- The internal ledger keeps the original completed order row; it does not automatically record the reversal.

## Why chargeback orders land in the exception queue

The ledger still shows a completed payment, but the only settlement for it is a reversal. ReconLoop joins the order, the chargeback settlement and the bank debit into one exception, and does not settle it: a chargeback is a genuine break in the books that a person must confirm. This is **intentional**.

If the original payment was settled in the same files, the order matches that settlement and the chargeback appears as a separate exception.

## Suggested resolution

1. Confirm the dispute in the gateway dashboard.
2. Record a chargeback entry in the internal ledger referencing the original order.
3. If the dispute is won, expect a compensating credit in a later settlement batch.
