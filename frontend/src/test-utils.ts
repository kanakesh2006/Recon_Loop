import { vi } from "vitest";
import type { Job, JobResult } from "./api";

export const jobResult: JobResult = {
  total_events: 2,
  auto_matched_count: 1,
  review_count: 0,
  exception_count: 1,
  match_rate: 0.5,
  total_records: 2,
  queue_records: 1,
  exception_items: 1,
  review_items: 0,
  causes: { exception: { chargeback: 1 }, needs_review: {} },
  exposure_paise: 137300,
  processing_time_ms: 4,
  explained_by_llm: 0,
  ingestion: [],
  audit: { run_id: "run-1", persisted: true, records_written: 2, problem: "" },
};

export const job = (overrides: Partial<Job> = {}): Job => ({
  job_id: "j1",
  status: "processing",
  progress: 10,
  message: "Working",
  result: null,
  error: null,
  ...overrides,
});

export const json = (body: unknown, status = 200) => new Response(JSON.stringify(body), { status });

/** A Server-Sent Events response that delivers its text in the given pieces. */
export function eventStream(...pieces: string[]) {
  const encoder = new TextEncoder();
  return new Response(
    new ReadableStream({
      start(controller) {
        for (const piece of pieces) controller.enqueue(encoder.encode(piece));
        controller.close();
      },
    }),
  );
}

export const event = (data: unknown) => `data: ${JSON.stringify(data)}\n\n`;

type Handler = (url: string, init: RequestInit) => Response;

/** Replaces fetch; each call goes to the first route whose key the URL ends with. */
export function mockApi(routes: Record<string, Handler>) {
  const fetchMock = vi.fn(async (url: string, init: RequestInit = {}) => {
    const route = Object.keys(routes).find((suffix) => url.endsWith(suffix));
    if (!route) throw new Error(`Unexpected request: ${url}`);
    return routes[route](url, init);
  });
  vi.stubGlobal("fetch", fetchMock);
  return fetchMock;
}
