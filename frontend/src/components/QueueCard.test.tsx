import { cleanup, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, expect, it, vi } from "vitest";
import type { QueueItem, Resolution } from "../api";
import { json, mockApi } from "../test-utils";
import QueueCard from "./QueueCard";

afterEach(cleanup);

const item: QueueItem = {
  match_id: "m1",
  txn_ids: ["led_order_1"],
  match_stage: "unmatched",
  confidence_score: 0,
  status: "exception",
  rule_or_model: "no_match_found",
  explanation: "Reversed by a chargeback.",
  explanation_confidence: null,
  details: { root_cause: "chargeback", exposure_paise: 137300 },
  resolution: null,
};
const resolution: Resolution = {
  action: "corrected",
  note: "Booked",
  resolved_by: "Asha",
  resolved_at: "2026-08-05T10:00:00Z",
  persisted: true,
};

it("suggests and preselects what reviewers usually decide", async () => {
  const api = mockApi({ "/resolve": () => json(resolution) });
  const onResolved = vi.fn();
  const precedent = { action: "corrected" as const, count: 2, total: 3, note: "Booked" };
  const { container } = render(
    <QueueCard item={item} precedent={precedent} onResolved={onResolved} onAsk={vi.fn()} />,
  );
  expect(container.textContent).toContain("corrected for 2 of 3 earlier items like this");

  await userEvent.click(screen.getByRole("button", { name: "Resolve" }));
  await userEvent.click(screen.getByRole("button", { name: "Save decision" }));

  expect(JSON.parse(api.mock.calls[0][1]?.body as string).action).toBe("corrected");
  expect(onResolved).toHaveBeenCalledWith(resolution);
});

it("says when a decision did not reach the audit log", () => {
  const unsaved = { ...item, resolution: { ...resolution, persisted: false } };
  render(<QueueCard item={unsaved} onResolved={vi.fn()} onAsk={vi.fn()} />);
  expect(screen.getByText(/not saved to the audit log/)).toBeTruthy();
});
