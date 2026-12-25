# Amount Mismatches, Duplicates & Missing Entries

Matching identifiers prove that two rows belong together. They do not prove the money is right. ReconLoop therefore checks the amounts on every matched pair before it auto-matches.

## Settlement short or over (net_mismatch)

The settlement should equal the gross amount minus the stated fee and tax. A gap above ₹2.00 that the gateway has not labelled as a refund is a genuine break. Common causes are an undisclosed adjustment, a reserve or hold, a refund recorded only at the gateway, or a data error. Ask the gateway for the adjustment breakup for that settlement ID.

## Order value differs (gross_mismatch)

The gateway captured a different gross amount from the ledger. Typical causes are an order edited after payment, a partial capture, or a discount applied on one side only. Correct whichever record is wrong before booking.

## Bank credit differs from the settlement (bank_amount_mismatch)

The bank entry carries the settlement's UTR but a different amount. Check for bank charges deducted from the credit, or for a settlement in the same payout that is missing from the file.

## Payment for a closed order (closed_order_paid)

The ledger marks the order failed or cancelled, yet the gateway settled money for it. Reopen the order if the sale went ahead; otherwise refund the customer. A failed or cancelled order with no payment needs no action.

## Duplicate entries

- **duplicate_ledger_entry:** the same order_id was entered twice. One copy matches; void the other if it is the same sale.
- **duplicate_settlement:** the gateway paid the same order twice. The second payout is normally recovered in a later cycle, so do not book it as income.

## Entries with no counterpart

- **missing_ledger_order:** money was settled and banked for an order the ledger does not have, on its own or inside a bundled payout. Add the order, or refund the customer if there was no sale.
- **unidentified_settlement / unidentified_bank_entry:** nothing else in the batch refers to this entry. Identify it from the narration or the gateway dashboard before booking it.
