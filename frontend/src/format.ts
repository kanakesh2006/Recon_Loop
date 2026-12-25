const rupees = new Intl.NumberFormat("en-IN", { style: "currency", currency: "INR" });
const dateTime = new Intl.DateTimeFormat("en-IN", { dateStyle: "medium", timeStyle: "short" });

export const formatRupees = (paise: number) => rupees.format(paise / 100);

export const formatPercent = (ratio: number) => `${(ratio * 100).toFixed(1)}%`;

export const formatDateTime = (iso: string) => dateTime.format(new Date(iso));

/** "duplicate_ledger_entry" → "Duplicate ledger entry" */
export function humanize(value: string): string {
  const words = value.replaceAll("_", " ");
  return words.charAt(0).toUpperCase() + words.slice(1);
}

/** Ties a count of queue items back to orders: one order can have several items, or none. */
export const ordersCovered = (count: number) =>
  count === 1 ? "1 order not matched" : `${count} orders not matched`;
