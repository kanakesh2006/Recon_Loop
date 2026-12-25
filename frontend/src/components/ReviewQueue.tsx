import { useState } from "react";
import type { Queue, QueueItem, Resolution } from "../api";
import { humanize } from "../format";
import Notice from "./Notice";
import QueueCard from "./QueueCard";

interface ReviewQueueProps {
  items: QueueItem[];
  precedents: Queue["precedents"];
  total: number;
  loadingMore: boolean;
  onLoadMore: () => void;
  onResolved: (matchId: string, resolution: Resolution) => void;
  onAsk: (question: string) => void;
}

const causeOf = (item: QueueItem) => item.details.root_cause ?? item.rule_or_model;

export default function ReviewQueue({
  items,
  precedents,
  total,
  loadingMore,
  onLoadMore,
  onResolved,
  onAsk,
}: ReviewQueueProps) {
  const [status, setStatus] = useState("");
  const [cause, setCause] = useState("");
  const [search, setSearch] = useState("");
  const [hideResolved, setHideResolved] = useState(false);

  const causes = [...new Set(items.map(causeOf))].sort();
  const needle = search.trim().toLowerCase();
  const visible = items.filter(
    (item) =>
      (!status || item.status === status) &&
      (!cause || causeOf(item) === cause) &&
      (!hideResolved || !item.resolution) &&
      (!needle || item.txn_ids.some((id) => id.toLowerCase().includes(needle))),
  );

  if (total === 0) return <Notice tone="success" title="Nothing to review in the latest run" />;

  return (
    <div className="space-y-3">
      <div className="flex flex-wrap items-center gap-2">
        <input
          type="search"
          className="field min-w-0 flex-1 basis-48"
          placeholder="Search transaction ID"
          aria-label="Search transaction ID"
          value={search}
          onChange={(event) => setSearch(event.target.value)}
        />
        <select
          className="field"
          aria-label="Status"
          value={status}
          onChange={(event) => setStatus(event.target.value)}
        >
          <option value="">All statuses</option>
          <option value="exception">Exceptions</option>
          <option value="needs_review">Needs review</option>
        </select>
        <select
          className="field"
          aria-label="Cause"
          value={cause}
          onChange={(event) => setCause(event.target.value)}
        >
          <option value="">All causes</option>
          {causes.map((value) => (
            <option key={value} value={value}>
              {humanize(value)}
            </option>
          ))}
        </select>
        <label className="flex items-center gap-2 text-sm">
          <input
            type="checkbox"
            className="accent-accent"
            checked={hideResolved}
            onChange={(event) => setHideResolved(event.target.checked)}
          />
          Hide resolved
        </label>
      </div>
      <p className="text-xs text-muted" aria-live="polite">
        Showing {visible.length} of {total} open records
      </p>

      {visible.map((item) => (
        <QueueCard
          key={item.match_id}
          item={item}
          precedent={precedents[causeOf(item)]}
          onAsk={onAsk}
          onResolved={(resolution) => onResolved(item.match_id, resolution)}
        />
      ))}
      {visible.length === 0 && (
        <p className="card text-sm text-muted">No loaded records match these filters.</p>
      )}
      {items.length < total && (
        <button
          type="button"
          className="btn-secondary w-full py-2.5"
          onClick={onLoadMore}
          disabled={loadingMore}
        >
          {loadingMore ? "Loading…" : `Load more (${total - items.length} left)`}
        </button>
      )}
    </div>
  );
}
