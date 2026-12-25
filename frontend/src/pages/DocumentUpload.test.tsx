import { cleanup, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, expect, it, vi } from "vitest";
import { event, eventStream, job, jobResult, json, mockApi } from "../test-utils";
import DocumentUpload from "./DocumentUpload";

afterEach(cleanup);

const runSample = async (final: ReturnType<typeof job>) => {
  mockApi({
    "/api/process/sample": () => json({ job_id: "j1" }, 202),
    "/api/jobs/j1/stream": () => eventStream(event(job()), event(final)),
  });
  render(<DocumentUpload onDone={vi.fn()} />);
  await userEvent.click(screen.getByRole("button", { name: "Use sample data" }));
};

it("shows which rows were skipped and why", async () => {
  const ingestion = [
    {
      source: "ledger" as const,
      rows_read: 2,
      rows_ingested: 1,
      rows_skipped: 1,
      issues: [{ line: 3, reason: "date is missing" }],
    },
  ];
  await runSample(job({ status: "completed", result: { ...jobResult, ingestion } }));

  expect(await screen.findByText("Reconciliation complete")).toBeTruthy();
  expect(screen.getByText("Ledger line 3: date is missing")).toBeTruthy();
});

it("says when the run was not saved to the audit log", async () => {
  const audit = { run_id: "local-1", persisted: false, records_written: 0, problem: "No key." };
  await runSample(job({ status: "completed", result: { ...jobResult, audit } }));

  expect(await screen.findByText("This run was not saved to the audit log")).toBeTruthy();
  expect(screen.getByText(/^No key\. The results are kept/)).toBeTruthy();
});

it("reports a failed job as a failure and returns to the form", async () => {
  await runSample(job({ status: "failed", error: "No usable ledger rows" }));

  expect((await screen.findByRole("alert")).textContent).toContain("No usable ledger rows");
  expect(screen.queryByText("Reconciliation complete")).toBeNull();
  expect(screen.getByRole("button", { name: "Use sample data" })).toBeTruthy();
});
