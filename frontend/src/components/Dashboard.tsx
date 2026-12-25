import { useEffect, useState } from "react";
import {
  ApiError,
  fetchQueue,
  fetchStats,
  type Queue,
  type Resolution,
  type RunStats,
} from "../api";
import { formatDateTime, formatPercent, ordersCovered } from "../format";
import CopilotChat from "./CopilotChat";
import Notice from "./Notice";
import ReviewQueue from "./ReviewQueue";
import StatCard from "./StatCard";

const PAGE_SIZE = 50;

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
        sub={ordersCovered(stats.review_count)}
        tone="text-warn"
      />
      <StatCard
        label="Exceptions"
        value={queue.exception_items}
        sub={ordersCovered(stats.exception_count)}
        tone="text-danger"
      />
      <StatCard
        label="Throughput"
        value={`${perSecond}/s`}
        sub={`${stats.processing_time_ms} ms for ${stats.total_events} orders`}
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
        {queue && (
          <section>
            <h2 className="text-lg font-bold">Exceptions and reviews</h2>
            <p className="mb-3 text-sm text-muted">
              One card per problem. An order that matched can still appear here, for example for a
              duplicate row.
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
          </section>
        )}
      </div>
      <div className="h-[32rem] lg:sticky lg:top-24 lg:h-[calc(100vh-8rem)]">
        <CopilotChat input={question} onInputChange={setQuestion} />
      </div>
    </div>
  );
}
