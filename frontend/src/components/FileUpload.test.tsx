import { cleanup, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, expect, it, vi } from "vitest";
import type { FilePreview, Source } from "../api";
import { json, mockApi } from "../test-utils";
import FileUpload from "./FileUpload";

afterEach(cleanup);

const preview = (type: Source | null, overrides: Partial<FilePreview> = {}): FilePreview => ({
  filename: `${type}.csv`,
  detected_type: type,
  missing_columns: { ledger: [], settlement: [], bank: [] },
  headers: [],
  row_count: 3,
  size: 2048,
  error: null,
  ...overrides,
});

const add = async (...previews: FilePreview[]) => {
  mockApi({ "/api/upload/preview": () => json({ files: previews }) });
  const onConfirm = vi.fn();
  render(<FileUpload busy={false} onConfirm={onConfirm} />);
  const files = previews.map(({ filename }) => new File(["a"], filename, { type: "text/csv" }));
  await userEvent.upload(screen.getByLabelText("CSV files"), files);
  await screen.findByText(previews[0].filename);
  const button = screen.getByRole<HTMLButtonElement>("button", { name: "Reconcile" });
  return { onConfirm, button, files };
};

it("submits one file per source", async () => {
  const { onConfirm, button, files } = await add(
    preview("bank"),
    preview("ledger"),
    preview("settlement"),
  );
  await userEvent.click(button);

  expect(onConfirm).toHaveBeenCalledWith({
    bank: files[0],
    ledger: files[1],
    settlement: files[2],
  });
});

it("blocks two files of the same type until one is removed", async () => {
  const second = preview("ledger", { filename: "copy.csv" });
  const { button } = await add(preview("ledger"), second, preview("settlement"), preview("bank"));

  expect(button.disabled).toBe(true);
  expect(screen.getAllByText("More than one file is set as internal ledger.")).toHaveLength(2);

  await userEvent.click(screen.getByRole("button", { name: "Remove copy.csv" }));
  expect(button.disabled).toBe(false);
});

it("names missing files and missing columns", async () => {
  const missing = { ledger: ["amount"], settlement: [], bank: [] };
  const { button } = await add(preview("ledger", { missing_columns: missing }), preview("bank"));

  expect(button.disabled).toBe(true);
  expect(screen.getByText("Missing column(s): amount")).toBeTruthy();
  expect(screen.getByText("Still needed: gateway settlement")).toBeTruthy();
});
