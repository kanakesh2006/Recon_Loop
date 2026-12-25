import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { getAccessToken, isLocked, unlockAccess } from "./access";
import { fetchStats, type Job, watchJob } from "./api";
import { event, eventStream, job, jobResult, json, mockApi } from "./test-utils";

const done = job({ status: "completed", progress: 100, result: jobResult });

const follow = () =>
  new Promise<Job[]>((resolve, reject) => {
    const seen: Job[] = [];
    watchJob(
      "j1",
      (update) => {
        seen.push(update);
        if (update.status === "completed") resolve(seen);
      },
      reject,
    );
  });

beforeEach(() => vi.useFakeTimers({ shouldAdvanceTime: true }));
afterEach(() => {
  vi.useRealTimers();
  unlockAccess("");
});

it("follows a job through the event stream, however its text is split up", async () => {
  const text = event(job()) + ": keep-alive\n\n" + event(done);
  const api = mockApi({
    "/api/jobs/j1/stream": () => eventStream(text.slice(0, 9), text.slice(9, 150), text.slice(150)),
  });

  expect((await follow()).map(({ progress }) => progress)).toEqual([10, 100]);
  expect(api).toHaveBeenCalledTimes(1);
});

it("falls back to polling when the stream ends early", async () => {
  mockApi({
    "/api/jobs/j1/stream": () => eventStream(event(job())),
    "/api/jobs/j1": () => json(done),
  });

  expect((await follow()).at(-1)).toEqual(done);
});

it("stops when the server has forgotten the job", async () => {
  mockApi({
    "/api/jobs/j1/stream": () => json({}, 404),
    "/api/jobs/j1": () => json({ detail: "Job not found" }, 404),
  });

  await expect(follow()).rejects.toThrow("no longer knows this job");
});

it("gives up after repeated failures", async () => {
  const api = mockApi({
    "/api/jobs/j1/stream": () => json({}, 500),
    "/api/jobs/j1": () => json({}, 500),
  });

  const lost = expect(follow()).rejects.toThrow("HTTP 500");
  await vi.advanceTimersByTimeAsync(10_000);
  await lost;
  expect(api).toHaveBeenCalledTimes(6);
});

it("sends the access token and locks the app when it is refused", async () => {
  unlockAccess("old-token");
  const api = mockApi({
    "/api/stats": () => json({ detail: "A valid access token is required." }, 401),
  });

  await expect(fetchStats()).rejects.toThrow("valid access token");

  const headers = api.mock.calls[0][1]?.headers as Headers;
  expect(headers.get("Authorization")).toBe("Bearer old-token");
  expect(getAccessToken()).toBe("old-token");
  expect(isLocked()).toBe(true);
});

it("explains an unreachable server", async () => {
  vi.stubGlobal("fetch", () => Promise.reject(new TypeError("Failed to fetch")));
  await expect(fetchStats()).rejects.toThrow("Cannot reach the ReconLoop API");
});
