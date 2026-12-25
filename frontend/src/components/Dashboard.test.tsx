import { cleanup, render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, expect, it, vi } from "vitest";
import type { Queue, QueueItem, RunStats } from "../api";
import { json, mockApi } from "../test-utils";
import Dashboard from "./Dashboard";

afterEach(cleanup);

const stats: RunStats = {
  run_id: "run-1",
  started_at: null,
  seed: null,
  total_events: 86,
  auto_matched_count: 81,
  review_count: 1,
  exception_count: 1,
  match_rate: 0.9419,
  processing_time_ms: 20,
  source: "supabase",
  saved: true,
  notice: "",
};
const item = (match_id: string, status: QueueItem["status"]): QueueItem => ({
  match_id,
  txn_ids: [`led_${match_id}`],
  match_stage: "unmatched",
  confidence_score: 0,
  status,
  rule_or_model: "r",
  explanation: "Because.",
  explanation_confidence: null,
  details: { root_cause: "chargeback" },
  resolution: null,
});
const queue: Queue = {
  exceptions: [
    item("a", "exception"),
    item("b", "needs_review"),
    item("c", "needs_review"),
    item("d", "needs_review"),
  ],
  precedents: {},
  total: 4,
  exception_items: 1,
  review_items: 3,
  causes: {
    exception: { chargeback: 1 },
    needs_review: { pending_settlement: 1, duplicate_ledger_entry: 2 },
  },
  run_id: "run-1",
  source: "supabase",
};

const show = async (overrides: Partial<RunStats> = {}) => {
  Element.prototype.scrollTo = vi.fn() as never;
  mockApi({
    "/api/stats": () => json({ ...stats, ...overrides }),
    "/api/exceptions?limit=50&offset=0": () => json(queue),
    "/api/matches?limit=100&offset=0": () =>
      json({
        run_id: "run-1",
        total: 1,
        matches: [
          {
            match_id: "m",
            txn_ids: ["led_order_9", "stl_setl_9", "bnk_cr_NEFT/U9/X"],
            match_stage: "exact",
            confidence_score: 1,
            rule_or_model: "exact_ledger_settlement_ref+exact_settlement_bank_utr",
          },
        ],
      }),
  });
  render(<Dashboard onUpload={vi.fn()} />);
  await screen.findByText("Showing 4 of 4 items");
};

const card = (label: string) =>
  within(
    screen.getAllByText(label).find((node) => node.tagName === "P")!.parentElement as HTMLElement,
  );

it("counts the same items in the cards and in the list", async () => {
  await show();
  expect(card("Needs review").getByText("3")).toBeTruthy();
  expect(
    card("Needs review").getByText("2 duplicate ledger entries, 1 pending settlement"),
  ).toBeTruthy();
  expect(card("Exceptions").getByText("1")).toBeTruthy();
  expect(card("Exceptions").getByText("1 chargeback")).toBeTruthy();
  expect(screen.queryByText("This run is not saved")).toBeNull();
});

it("shows the rows and evidence behind each match", async () => {
  await show();
  await userEvent.click(screen.getByRole("button", { name: "Matched" }));
  expect(await screen.findByText("order_9")).toBeTruthy();
  expect(screen.getByText("NEFT/U9/X")).toBeTruthy();
  expect(screen.getByText(/same order ID; same UTR and amount/)).toBeTruthy();
  expect(screen.getByText(/1 of 1 matches, covering 81 orders/)).toBeTruthy();
});

it("gives the reason when a run is not saved", async () => {
  await show({ saved: false, notice: "SUPABASE_KEY is a public key." });
  expect(screen.getByText("This run is not saved")).toBeTruthy();
  expect(screen.getByText(/SUPABASE_KEY is a public key\./)).toBeTruthy();
});

it("does not call a saved run unsaved during an outage", async () => {
  await show({ notice: "The audit database could not be reached." });
  expect(screen.getByText("Showing a local copy of this run")).toBeTruthy();
  expect(screen.queryByText(/lost when the server restarts/)).toBeNull();
});
