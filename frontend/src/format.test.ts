import { expect, it } from "vitest";
import { describeCauses, describeTxn } from "./format";

it("breaks a count into parts that add up to it", () => {
  expect(describeCauses({})).toBe("Nothing to check");
  expect(describeCauses({ duplicate_ledger_entry: 2, pending_settlement: 3 })).toBe(
    "3 pending settlements, 2 duplicate ledger entries",
  );
  expect(describeCauses({ a: 1, b: 4, c: 3, d: 2 })).toBe("4 bs, 3 cs, 3 other");
});

it("counts causes in readable English", () => {
  expect(describeCauses({ chargeback: 1 })).toBe("1 chargeback");
  expect(describeCauses({ net_mismatch: 2, closed_order_paid: 3 })).toBe(
    "3 closed orders paid, 2 net mismatches",
  );
});

it("names the file a row came from and shows its original ID", () => {
  expect(describeTxn("led_#4521")).toEqual({ source: "Order", id: "#4521" });
  expect(describeTxn("bnk_dr_REV/U1/CHARGEBACK")).toEqual({
    source: "Bank debit",
    id: "REV/U1/CHARGEBACK",
  });
});
