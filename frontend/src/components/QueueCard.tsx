import { useState } from "react";
import type { Precedent, QueueItem, Resolution } from "../api";
import { describeTxn, formatDateTime, formatRupees, humanize } from "../format";
import ResolveForm from "./ResolveForm";
import SafeMarkdown from "./SafeMarkdown";
import TxnList from "./TxnList";

interface QueueCardProps {
  item: QueueItem;
  precedent?: Precedent;
  onResolved: (resolution: Resolution) => void;
  onAsk: (question: string) => void;
}

const EXPLAINED_BY = {
  llm: "Explained by AI",
  rules: "Explained by rules",
  unknown: "Source of this explanation was not recorded",
};

export default function QueueCard({ item, precedent, onResolved, onAsk }: QueueCardProps) {
  const [resolving, setResolving] = useState(false);
  const { details, resolution } = item;
  const isException = item.status === "exception";

  return (
    <article className="card">
      <div className="flex flex-wrap items-center gap-2">
        <span
          className={`badge ${isException ? "bg-danger-soft text-danger" : "bg-warn-soft text-warn"}`}
        >
          {isException ? "Exception" : "Needs review"}
        </span>
        <h3 className="font-bold">{humanize(details.root_cause ?? item.rule_or_model)}</h3>
        {details.exposure_paise !== undefined && (
          <span className="ml-auto font-bold">{formatRupees(details.exposure_paise)}</span>
        )}
      </div>

      <div className="mt-2">
        <TxnList ids={item.txn_ids} />
      </div>
      <div className="mt-3 text-sm leading-relaxed">
        <SafeMarkdown>
          {item.explanation || details.reason || "No explanation was recorded."}
        </SafeMarkdown>
      </div>
      <p className="mt-2 text-xs text-muted">
        {EXPLAINED_BY[details.explanation_source ?? "unknown"]}
        {details.explanation_source === "llm" &&
          item.explanation_confidence !== null &&
          ` · the model rates its own confidence ${Math.round(item.explanation_confidence * 100)}%`}
      </p>

      {resolution && (
        <p className="mt-3 rounded-lg bg-ok-soft px-3 py-2 text-sm text-ok">
          <strong>{humanize(resolution.action)}</strong>
          {resolution.resolved_by && ` by ${resolution.resolved_by}`},{" "}
          {formatDateTime(resolution.resolved_at)}
          {resolution.note && `: ${resolution.note}`}
          {!resolution.persisted && " (not saved to the audit log)"}
        </p>
      )}

      {!resolution && precedent && (
        <p className="mt-3 text-sm text-muted">
          Reviewers chose <strong>{humanize(precedent.action).toLowerCase()}</strong> for{" "}
          {precedent.count} of {precedent.total} earlier items like this
          {precedent.note && `. Latest note: ${precedent.note}`}
        </p>
      )}

      {resolving ? (
        <ResolveForm
          matchId={item.match_id}
          suggested={resolution?.action ?? precedent?.action}
          onCancel={() => setResolving(false)}
          onResolved={(saved) => {
            setResolving(false);
            onResolved(saved);
          }}
        />
      ) : (
        <div className="mt-4 flex gap-2">
          <button type="button" className="btn-secondary" onClick={() => setResolving(true)}>
            {resolution ? "Change decision" : "Resolve"}
          </button>
          <button
            type="button"
            className="btn-secondary"
            onClick={() =>
              onAsk(`Why is ${describeTxn(item.txn_ids[0]).id} in the queue, and what should I do?`)
            }
          >
            Ask copilot
          </button>
        </div>
      )}
    </article>
  );
}
