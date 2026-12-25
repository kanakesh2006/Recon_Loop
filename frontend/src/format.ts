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

const MAX_CAUSES = 3;

/** "2 fee overcharges", "1 net mismatch" */
function countOf(cause: string, count: number): string {
  if (count === 1) return `1 ${cause.replaceAll("_", " ")}`;
  if (cause === "closed_order_paid") return `${count} closed orders paid`;
  if (cause === "settlement_rejected") return `${count} settlements rejected`;
  const plural = cause.replace(/y$/, "ie").replace(/ch$/, "che");
  return `${count} ${plural.replaceAll("_", " ")}s`;
}

/** What a count is made of, so the parts always add up to it: "3 pending settlements, 2 …". */
export function describeCauses(causes: Record<string, number>): string {
  const ranked = Object.entries(causes).sort(([, a], [, b]) => b - a);
  if (ranked.length === 0) return "Nothing to check";
  const shown = ranked.length > MAX_CAUSES ? ranked.slice(0, MAX_CAUSES - 1) : ranked;
  const others = ranked.slice(shown.length).reduce((sum, [, count]) => sum + count, 0);
  const parts = shown.map(([cause, count]) => countOf(cause, count));
  return [...parts, ...(others ? [`${others} other`] : [])].join(", ");
}

const SOURCE_PREFIX = /^(led|stl|bnk_cr|bnk_dr)_/;
const SOURCE_NAMES: Record<string, string> = {
  led: "Order",
  stl: "Settlement",
  bnk_cr: "Bank credit",
  bnk_dr: "Bank debit",
};

/** "led_order_1" → { source: "Order", id: "order_1" }: the ID as it appears in the file. */
export function describeTxn(txnId: string): { source: string; id: string } {
  const prefix = SOURCE_PREFIX.exec(txnId)?.[1] ?? "";
  return { source: SOURCE_NAMES[prefix] ?? "Row", id: txnId.replace(SOURCE_PREFIX, "") };
}
