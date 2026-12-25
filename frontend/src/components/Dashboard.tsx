import { useEffect, useState } from "react";
import {
  ApiError,
  fetchQueue,
  fetchStats,
  type Queue,
  type Resolution,
  type RunStats,
} from "../api";
import { describeCauses, formatDateTime, formatPercent } from "../format";
import CopilotChat from "./CopilotChat";
import MatchList from "./MatchList";
import Notice from "./Notice";
import ReviewQueue from "./ReviewQueue";
import StatCard from "./StatCard";

const PAGE_SIZE = 50;
const VIEWS = [
  { view: "open", label: "To check" },
  { view: "matched", label: "Matched" },
] as const;

function StatsPanel({ stats, queue }: { stats: RunStats; queue: Queue }) {
  const perSecond = stats.processing_time_ms
    ? Math.round(stats.total_events / (stats.processing_time_ms / 1000)).toLocaleString("en-IN")
    : "—";

  return (
    <div className="grid grid-cols-2 gap-4 xl:grid-cols-4">
      <StatCard
        label="Auto-match rate"
        value={formatPercent(stats.match_rate)}
        sub={`${stats.auto_matched_count} of ${stats.total_events} orders`}
      />
      <StatCard
        label="Needs review"
        value={queue.review_items}
        sub={describeCauses(queue.causes.needs_review)}
        tone="text-warn"
      />
      <StatCard
        label="Exceptions"
        value={queue.exception_items}
        sub={describeCauses(queue.causes.exception)}
        tone="text-danger"
      />
      <StatCard
        label="Matching time"
        value={`${Math.round(stats.processing_time_ms)} ms`}
        sub={`${stats.total_events} orders, ${perSecond} per second`}
      />
    </div>
  );
}

export default function Dashboard({ onUpload }: { onUpload: () => void }) {
  const [stats, setStats] = useState<RunStats | null>(null);
  const [queue, setQueue] = useState<Queue | null>(null);
  const [error, setError] = useState<Error | null>(null);
  const [loading, setLoading] = useState(true);
  const [loadingMore, setLoadingMore] = useState(false);
  const [refreshes, setRefreshes] = useState(0);
  const [question, setQuestion] = useState("");
  const [view, setView] = useState<(typeof VIEWS)[number]["view"]>("open");

  useEffect(() => {
    const controller = new AbortController();
    const { signal } = controller;
    Promise.all([fetchStats(signal), fetchQueue(PAGE_SIZE, 0, signal)])
      .then(([nextStats, nextQueue]) => {
        setStats(nextStats);
        setQueue(nextQueue);
        setError(null);
      })
      .catch((err: Error) => {
        if (!signal.aborted) setError(err);
      })
      .finally(() => {
        if (!signal.aborted) setLoading(false);
      });
    return () => controller.abort();
  }, [refreshes]);

  const refresh = () => {
    setLoading(true);
    setRefreshes((count) => count + 1);
  };

  const loadMore = async () => {
    if (!queue) return;
    setLoadingMore(true);
    try {
      const next = await fetchQueue(PAGE_SIZE, queue.exceptions.length);
      if (next.run_id !== queue.run_id) refresh();
      else {
        setQueue({
          ...next,
          exceptions: [...queue.exceptions, ...next.exceptions],
          precedents: { ...queue.precedents, ...next.precedents },
        });
      }
    } catch (err) {
      setError(err as Error);
    } finally {
      setLoadingMore(false);
    }
  };

  const markResolved = (matchId: string, resolution: Resolution) =>
    setQueue(
      (current) =>
        current && {
          ...current,
          exceptions: current.exceptions.map((item) =>
            item.match_id === matchId ? { ...item, resolution } : item,
          ),
        },
    );

  const noRuns = error instanceof ApiError && (error.status === 404 || error.status === 503);

  return (
    <div className="grid grid-cols-1 items-start gap-6 lg:grid-cols-3">
      <div className="min-w-0 space-y-6 lg:col-span-2">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div>
            <h1 className="text-2xl font-bold">Latest run</h1>
            {stats?.started_at && (
              <p className="text-sm text-muted">{formatDateTime(stats.started_at)}</p>
            )}
          </div>
          <button type="button" className="btn-secondary" onClick={refresh} disabled={loading}>
            {loading ? "Loading…" : "Refresh"}
          </button>
        </div>

        {error && (
          <Notice
            tone={noRuns ? "warning" : "error"}
            title={noRuns ? "No run to show yet" : "Could not load the dashboard"}
            action={
              noRuns && (
                <button type="button" className="btn-primary" onClick={onUpload}>
                  Run a reconciliation
                </button>
              )
            }
          >
            {error.message}
          </Notice>
        )}
        {stats?.notice && (
          <Notice
            tone="warning"
            title={stats.saved ? "Showing a local copy of this run" : "This run is not saved"}
          >
            {stats.notice}
            {!stats.saved && " It will be lost when the server restarts."}
          </Notice>
        )}
        {!stats && !error && (
          <div className="grid grid-cols-2 gap-4 xl:grid-cols-4" aria-hidden="true">
            {[0, 1, 2, 3].map((index) => (
              <div key={index} className="card h-32 animate-pulse" />
            ))}
          </div>
        )}
        {stats && queue && <StatsPanel stats={stats} queue={queue} />}
        {stats && queue && (
          <section>
            <div className="mb-3 flex gap-2" role="group" aria-label="Which items to show">
              {VIEWS.map(({ view: target, label }) => (
                <button
                  key={target}
                  type="button"
                  aria-pressed={view === target}
                  className="btn-secondary text-sm aria-pressed:border-accent aria-pressed:bg-accent/20"
                  onClick={() => setView(target)}
                >
                  {label}
                </button>
              ))}
            </div>
            {view === "open" ? (
              <>
                <h2 className="text-lg font-bold">Exceptions and reviews</h2>
                <p className="mb-3 text-sm text-muted">
                  {stats.total_events - stats.auto_matched_count} of {stats.total_events} orders did
                  not match. Extra rows are listed too: a duplicate entry is its own item even when
                  its order matched.
                </p>
                <ReviewQueue
                  key={queue.run_id}
                  items={queue.exceptions}
                  precedents={queue.precedents}
                  total={queue.total}
                  loadingMore={loadingMore}
                  onLoadMore={() => void loadMore()}
                  onResolved={markResolved}
                  onAsk={setQuestion}
                />
              </>
            ) : (
              <>
                <h2 className="mb-3 text-lg font-bold">Matched orders</h2>
                <MatchList
                  key={queue.run_id}
                  runId={queue.run_id}
                  orders={stats.auto_matched_count}
                />
              </>
            )}
          </section>
        )}
      </div>
      <div className="h-[32rem] lg:sticky lg:top-24 lg:h-[calc(100vh-8rem)]">
        <CopilotChat input={question} onInputChange={setQuestion} />
      </div>
    </div>
  );
}
