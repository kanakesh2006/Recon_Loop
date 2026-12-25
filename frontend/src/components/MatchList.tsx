import { useEffect, useState } from "react";
import { fetchMatches, type Match } from "../api";
import { formatPercent } from "../format";
import Notice from "./Notice";
import TxnList from "./TxnList";

const PAGE_SIZE = 100;

// Each rule names the evidence used; a match lists one per link, joined with "+".
const RULES: Record<string, string> = {
  exact_ledger_settlement_ref: "same order ID",
  fuzzy_ls_ref_date_window: "same order ID, settled late",
  fuzzy_ls_ref_partial_refund: "same order ID, partly refunded",
  exact_settlement_bank_utr: "same UTR and amount",
  fuzzy_utr_amount_date: "close UTR, amount and date",
  bundled_payout_utr: "one bank credit equal to the sum of its settlements",
  no_payment_due: "cancelled or failed order, no money moved",
};

const describeRule = (rule: string) => {
  const parts = rule.split("+").map((part) => RULES[part] ?? part.replaceAll("_", " "));
  // "same order ID, settled late" already says "same order ID".
  return parts.filter((part) => !parts.some((other) => other.startsWith(`${part},`))).join("; ");
};

/** Every order that matched, with the rows and evidence behind it. */
export default function MatchList({ runId, orders }: { runId: string; orders: number }) {
  const [matches, setMatches] = useState<Match[]>([]);
  const [total, setTotal] = useState<number | null>(null);
  const [offset, setOffset] = useState(0);
  const [error, setError] = useState<string | null>(null);
  const [search, setSearch] = useState("");

  useEffect(() => {
    const controller = new AbortController();
    fetchMatches(PAGE_SIZE, offset, controller.signal)
      .then((page) => {
        if (page.run_id !== runId) {
          setError("A newer run has finished. Refresh to see it.");
          return;
        }
        setMatches((current) => [...current.slice(0, offset), ...page.matches]);
        setTotal(page.total);
      })
      .catch((err: Error) => {
        if (!controller.signal.aborted) setError(err.message);
      });
    return () => controller.abort();
  }, [runId, offset]);

  if (error) {
    return (
      <Notice tone="error" title="Could not load the matches">
        {error}
      </Notice>
    );
  }
  if (total === null) return <div className="card h-32 animate-pulse" aria-hidden="true" />;
  if (total === 0) return <Notice tone="warning" title="Nothing matched in the latest run" />;

  const needle = search.trim().toLowerCase();
  const visible = matches.filter(
    ({ txn_ids }) => !needle || txn_ids.some((id) => id.toLowerCase().includes(needle)),
  );

  return (
    <div className="space-y-3">
      <input
        type="search"
        className="field w-full"
        placeholder="Search order, settlement or UTR"
        aria-label="Search matches"
        value={search}
        onChange={(event) => setSearch(event.target.value)}
      />
      <p className="text-xs text-muted" aria-live="polite">
        Showing {visible.length} of {total} matches, covering {orders} orders. One match covers
        several orders when they were paid out together.
      </p>
      <ul className="divide-y divide-line rounded-xl border border-line bg-panel">
        {visible.map((match) => (
          <li
            key={match.match_id}
            className="flex flex-wrap items-start justify-between gap-x-6 gap-y-2 p-4"
          >
            <TxnList ids={match.txn_ids} />
            <p className="text-xs sm:max-w-[45%] sm:text-right">
              <strong className="text-ok">{formatPercent(match.confidence_score)}</strong>{" "}
              {describeRule(match.rule_or_model)}
            </p>
          </li>
        ))}
      </ul>
      {visible.length === 0 && (
        <p className="card text-sm text-muted">No loaded matches fit this search.</p>
      )}
      {matches.length < total && (
        <button
          type="button"
          className="btn-secondary w-full py-2.5"
          onClick={() => setOffset(matches.length)}
        >
          Load more ({total - matches.length} left)
        </button>
      )}
    </div>
  );
}
