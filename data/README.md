# Data

Everything here is synthetic. No file contains real customers or payments.

| | [`samples/`](samples) | [`samples_spare/`](samples_spare) |
|---|---|---|
| Use it for | The default demo (**Use sample data**) and the headline metrics | A second demo, with more kinds of break |
| Orders | 86 | 106 |
| Auto-matched | 81 (94.2%) | 88 (83.0%) |
| Exceptions card | 2: chargebacks | 9: 3 net mismatches, 2 gross mismatches, 2 bank amount mismatches, 2 chargebacks |
| Needs review card | 5: 3 pending settlements, 2 duplicate ledger entries | 11: 3 fee overcharges, 3 missing bank credits, 3 pending settlements, 2 duplicate ledger entries |
| Value of exceptions | ₹2,976.00 | ₹37,843.09 |

These are the numbers the dashboard should show. An order that matched can still have an item to review, such as a duplicate row, so the cards can add up to more than the unmatched orders.

## Files in each batch

| File | Upload it? |
|---|---|
| `internal_ledger.csv` | Yes |
| `gateway_settlement.csv` | Yes |
| `bank_statement.csv` | Yes |
| `ground_truth.csv` | No. It holds the right answers, used only to score the engine |

The columns are described in [`docs/raw_schemas.md`](../docs/raw_schemas.md).

## Regenerate or make another

The same seed always gives the same files.

```bash
python data/generate_synthetic.py                          # samples/
python data/generate_synthetic.py --output data/samples_spare --seed 2027 --stress --start 2026-10-01
python data/validate_ground_truth.py --data-dir data/samples_spare
```

`--count` sets the number of clean orders, `--start` the first order date, and `--stress` adds the harder cases. Seeds from 5000 to 5199 are the unseen batches in the evaluation, so please do not debug the matching rules on them.

[`policies/`](policies) is the knowledge base the AI cites. Reload it after editing: `python backend/agents/vector_store.py data/policies`.
