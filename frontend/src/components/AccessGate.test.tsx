import { cleanup, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, expect, it } from "vitest";
import { getAccessToken, lockAccess, unlockAccess } from "../access";
import AccessGate from "./AccessGate";

afterEach(() => {
  cleanup();
  unlockAccess("");
});

it("asks for the token once the API refuses, then shows the page again", async () => {
  render(<AccessGate>the page</AccessGate>);
  expect(screen.getByText("the page")).toBeTruthy();

  lockAccess();
  await userEvent.type(await screen.findByLabelText("Access token"), "s3cret");
  await userEvent.click(screen.getByRole("button", { name: "Continue" }));

  expect(getAccessToken()).toBe("s3cret");
  expect(screen.getByText("the page")).toBeTruthy();
});

it("says when the last token was refused", async () => {
  unlockAccess("wrong");
  lockAccess();
  render(<AccessGate>the page</AccessGate>);
  expect(screen.getByRole("alert").textContent).toContain("not accepted");
});
