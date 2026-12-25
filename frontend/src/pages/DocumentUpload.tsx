import { useEffect, useState } from "react";
import {
  type Job,
  type JobResult,
  type Source,
  startProcessing,
  startSample,
  watchJob,
} from "../api";
import FileUpload from "../components/FileUpload";
import Notice from "../components/Notice";
import StatCard from "../components/StatCard";
import { describeCauses, formatPercent, formatRupees, humanize } from "../format";

function Results({
  result,
  onRestart,
  onDone,
}: {
  result: JobResult;
  onRestart: () => void;
  onDone: () => void;
}) {
  const skipped = result.ingestion.filter(({ issues }) => issues.length > 0);

  return (
    <div className="animate-fade-up space-y-6">
      <h1 className="text-2xl font-bold">Reconciliation complete</h1>
      {!result.audit.persisted && (
        <Notice tone="warning" title="This run was not saved to the audit log">
          {result.audit.problem} The results are kept until the server restarts.
        </Notice>
      )}
      {skipped.length > 0 && (
        <Notice tone="warning" title="Some rows need attention">
          <ul className="list-disc space-y-1 pl-5">
            {skipped.flatMap(({ source, issues }) =>
              issues.map(({ line, reason }) => (
                <li key={`${source}-${line}`}>{`${humanize(source)} line ${line}: ${reason}`}</li>
              )),
            )}
          </ul>
        </Notice>
      )}
      <div className="grid grid-cols-2 gap-4 lg:grid-cols-4">
        <StatCard
          label="Auto-match rate"
          value={formatPercent(result.match_rate)}
          sub={`${result.auto_matched_count} of ${result.total_events} orders`}
        />
        <StatCard
          label="Needs review"
          value={result.review_items}
          sub={describeCauses(result.causes.needs_review)}
          tone="text-warn"
        />
        <StatCard
          label="Exceptions"
          value={result.exception_items}
          sub={describeCauses(result.causes.exception)}
          tone="text-danger"
        />
        <StatCard
          label="Value of exceptions"
          value={formatRupees(result.exposure_paise)}
          sub="Money that does not add up"
        />
      </div>
      <div className="flex flex-wrap gap-3">
        <button type="button" className="btn-primary" onClick={onDone}>
          Open the dashboard
        </button>
        <button type="button" className="btn-secondary" onClick={onRestart}>
          Run another
        </button>
      </div>
    </div>
  );
}

export default function DocumentUpload({ onDone }: { onDone: () => void }) {
  const [jobId, setJobId] = useState<string | null>(null);
  const [job, setJob] = useState<Job | null>(null);
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (!jobId) return;
    const fail = (reason: string) => {
      setError(reason);
      setJobId(null);
      setJob(null);
    };
    return watchJob(
      jobId,
      (update) => {
        if (update.status === "failed") fail(update.error ?? "Processing failed.");
        else setJob(update);
      },
      (err) => fail(err.message),
    );
  }, [jobId]);

  const submit = async (start: () => Promise<string>) => {
    setSubmitting(true);
    setError(null);
    try {
      setJobId(await start());
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setSubmitting(false);
    }
  };

  const restart = () => {
    setJobId(null);
    setJob(null);
  };

  if (job?.result) return <Results result={job.result} onRestart={restart} onDone={onDone} />;

  const progress = job?.progress ?? 0;
  return (
    <div className="mx-auto max-w-3xl space-y-6">
      {error && (
        <Notice tone="error" title="That did not work">
          {error}
        </Notice>
      )}

      {/* Hidden rather than unmounted, so a failed job does not lose the chosen files. */}
      <div hidden={jobId !== null} className="space-y-6">
        <div className="flex flex-wrap items-end justify-between gap-3">
          <div>
            <h1 className="text-2xl font-bold">Upload reconciliation files</h1>
            <p className="mt-1 text-sm text-muted">
              Add a ledger, a gateway settlement report and a bank statement.
            </p>
          </div>
          <button
            type="button"
            className="btn-secondary"
            onClick={() => void submit(startSample)}
            disabled={submitting}
          >
            Use sample data
          </button>
        </div>
        <FileUpload
          busy={submitting}
          onConfirm={(files: Record<Source, File>) => void submit(() => startProcessing(files))}
        />
      </div>

      {jobId && (
        <div className="card space-y-4 p-8 text-center">
          <h1 className="text-xl font-bold">Reconciling your files</h1>
          <p className="text-sm text-muted" aria-live="polite">
            {job?.message ?? "Starting…"}
          </p>
          <div
            role="progressbar"
            aria-label="Reconciliation progress"
            aria-valuenow={progress}
            aria-valuemin={0}
            aria-valuemax={100}
            className="h-2.5 overflow-hidden rounded-full bg-line"
          >
            <div
              className="h-full rounded-full bg-accent transition-[width] duration-500"
              style={{ width: `${progress}%` }}
            />
          </div>
        </div>
      )}
    </div>
  );
}
