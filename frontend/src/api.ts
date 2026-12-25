import { getAccessToken, lockAccess } from "./access";

const API_BASE: string = import.meta.env.VITE_API_BASE ?? "http://localhost:8000";

export const SOURCES = ["ledger", "settlement", "bank"] as const;
export type Source = (typeof SOURCES)[number];
type DataSource = "supabase" | "memory";

export interface RunStats {
  run_id: string;
  started_at: string | null;
  seed: number | null;
  total_events: number;
  auto_matched_count: number;
  review_count: number;
  exception_count: number;
  match_rate: number;
  processing_time_ms: number;
  source: DataSource;
  /** Whether the run is stored in the audit log; `notice` says why not, or what is degraded. */
  saved: boolean;
  notice: string;
}

export type ResolutionAction = "approved" | "corrected" | "written_off" | "escalated";

export interface Resolution {
  action: ResolutionAction;
  note: string;
  resolved_by: string;
  resolved_at: string;
  persisted: boolean;
}

/** What reviewers usually decided for a root cause. */
export interface Precedent {
  action: ResolutionAction;
  count: number;
  total: number;
  note: string;
}

export interface QueueItem {
  match_id: string;
  txn_ids: string[];
  match_stage: string;
  confidence_score: number;
  status: "exception" | "needs_review";
  rule_or_model: string;
  explanation: string | null;
  explanation_confidence: number | null;
  details: {
    root_cause?: string;
    reason?: string;
    suggested_action?: string;
    policy?: string;
    exposure_paise?: number;
    explanation_source?: "llm" | "rules";
  };
  resolution: Resolution | null;
}

/** Open items per root cause, for each open status. */
export type Causes = Record<QueueItem["status"], Record<string, number>>;

export interface Queue {
  exceptions: QueueItem[];
  precedents: Record<string, Precedent | undefined>;
  total: number;
  /** Counts for the whole run, not just the loaded page. */
  exception_items: number;
  review_items: number;
  causes: Causes;
  run_id: string;
  source: DataSource;
}

export interface Match {
  match_id: string;
  txn_ids: string[];
  match_stage: string;
  confidence_score: number;
  rule_or_model: string;
}

export interface MatchPage {
  matches: Match[];
  total: number;
  run_id: string;
}

export interface FilePreview {
  filename: string;
  detected_type: Source | null;
  missing_columns: Record<Source, string[]>;
  headers: string[];
  row_count: number;
  size: number;
  error: string | null;
}

export interface JobResult {
  total_events: number;
  auto_matched_count: number;
  review_count: number;
  exception_count: number;
  match_rate: number;
  total_records: number;
  queue_records: number;
  exception_items: number;
  review_items: number;
  causes: Causes;
  exposure_paise: number;
  processing_time_ms: number;
  explained_by_llm: number;
  ingestion: {
    source: Source;
    rows_read: number;
    rows_ingested: number;
    rows_skipped: number;
    issues: { line: number; reason: string }[];
  }[];
  audit: { run_id: string; persisted: boolean; records_written: number; problem: string };
}

export interface Job {
  job_id: string;
  status: "pending" | "processing" | "completed" | "failed";
  progress: number;
  message: string;
  result: JobResult | null;
  error: string | null;
}

export class ApiError extends Error {
  readonly status: number;

  constructor(message: string, status: number) {
    super(message);
    this.status = status;
  }
}

async function send(path: string, init?: RequestInit): Promise<Response> {
  const headers = new Headers(init?.headers);
  const token = getAccessToken();
  if (token) headers.set("Authorization", `Bearer ${token}`);

  let response: Response;
  try {
    response = await fetch(`${API_BASE}${path}`, { ...init, headers });
  } catch (error) {
    if (init?.signal?.aborted) throw error;
    throw new ApiError(`Cannot reach the ReconLoop API at ${API_BASE}. Is it running?`, 0);
  }
  if (response.ok) return response;
  if (response.status === 401) lockAccess();

  const body: unknown = await response.json().catch(() => null);
  const detail = (body as { detail?: unknown } | null)?.detail;
  throw new ApiError(
    typeof detail === "string" ? detail : `Request failed (HTTP ${response.status})`,
    response.status,
  );
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  return (await send(path, init)).json() as Promise<T>;
}

function postJson<T>(path: string, body: unknown): Promise<T> {
  return request<T>(path, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
}

export const fetchStats = (signal?: AbortSignal) => request<RunStats>("/api/stats", { signal });

export const fetchQueue = (limit: number, offset = 0, signal?: AbortSignal) =>
  request<Queue>(`/api/exceptions?limit=${limit}&offset=${offset}`, { signal });

export const fetchMatches = (limit: number, offset = 0, signal?: AbortSignal) =>
  request<MatchPage>(`/api/matches?limit=${limit}&offset=${offset}`, { signal });

export const resolveItem = (
  matchId: string,
  body: { action: ResolutionAction; note: string; resolved_by: string },
) => postJson<Resolution>(`/api/exceptions/${encodeURIComponent(matchId)}/resolve`, body);

export async function sendChatMessage(message: string, sessionId: string): Promise<string> {
  const { reply } = await postJson<{ reply: string }>("/api/chat", {
    message,
    session_id: sessionId,
  });
  return reply;
}

export async function previewFiles(files: File[]): Promise<FilePreview[]> {
  const form = new FormData();
  for (const file of files) form.append("files", file);
  const body = await request<{ files: FilePreview[] }>("/api/upload/preview", {
    method: "POST",
    body: form,
  });
  return body.files;
}

export async function startProcessing(files: Record<Source, File>): Promise<string> {
  const form = new FormData();
  for (const source of SOURCES) form.append(`${source}_file`, files[source]);
  const body = await request<{ job_id: string }>("/api/process/start", {
    method: "POST",
    body: form,
  });
  return body.job_id;
}

export async function startSample(): Promise<string> {
  const body = await request<{ job_id: string }>("/api/process/sample", { method: "POST" });
  return body.job_id;
}

const POLL_MS = 1500;
const MAX_POLL_FAILURES = 5;

/** Calls `onData` for each Server-Sent Event. EventSource cannot send the access token. */
async function readEvents(path: string, onData: (data: string) => void, signal: AbortSignal) {
  const { body } = await send(path, { signal });
  if (!body) return;
  const reader = body.pipeThrough(new TextDecoderStream()).getReader();
  let buffer = "";
  for (;;) {
    const { done, value } = await reader.read();
    if (done) return;
    buffer += value;
    const events = buffer.split("\n\n");
    buffer = events.pop() ?? "";
    for (const event of events) {
      if (event.startsWith("data: ")) onData(event.slice("data: ".length));
    }
  }
}

/**
 * Follow a job until it finishes. Uses the event stream and falls back to polling if the
 * stream drops or a proxy blocks it. Returns a function that stops watching.
 */
export function watchJob(
  jobId: string,
  onUpdate: (job: Job) => void,
  onLost: (error: Error) => void,
): () => void {
  const path = `/api/jobs/${encodeURIComponent(jobId)}`;
  const controller = new AbortController();
  let timer: ReturnType<typeof setTimeout> | undefined;
  let stopped = false;
  let failures = 0;

  const stop = () => {
    stopped = true;
    controller.abort();
    clearTimeout(timer);
  };

  const receive = (job: Job) => {
    if (stopped) return;
    if (job.status === "completed" || job.status === "failed") stop();
    onUpdate(job);
  };

  const poll = async () => {
    try {
      receive(await request<Job>(path, { signal: controller.signal }));
      failures = 0;
    } catch (error) {
      if (stopped) return;
      failures += 1;
      const gone = error instanceof ApiError && error.status === 404;
      if (gone || failures >= MAX_POLL_FAILURES) {
        stop();
        onLost(
          gone
            ? new Error("The server no longer knows this job. Please start again.")
            : (error as Error),
        );
      }
    }
    if (!stopped) timer = setTimeout(() => void poll(), POLL_MS);
  };

  readEvents(`${path}/stream`, (data) => receive(JSON.parse(data) as Job), controller.signal)
    .catch(() => undefined) // polling reports the reason if the job is really unreachable
    .then(() => {
      if (!stopped) void poll();
    });

  return stop;
}
