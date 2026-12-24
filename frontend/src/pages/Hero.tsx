const STEPS = [
  {
    title: "Ingest and standardise",
    body: "Upload ledger, settlement and bank CSVs. Different column names, date formats and encodings map to one schema.",
  },
  {
    title: "Match in tiers",
    body: "Exact references first, then amount, date and UTR similarity. Fees, GST and bank credits are checked to the paisa.",
  },
  {
    title: "Explain what is left",
    body: "Every open item gets a root cause, a suggested action and a policy reference. Ask the copilot for more by voice or text.",
  },
];

export default function Hero({ onGetStarted }: { onGetStarted: () => void }) {
  return (
    <div className="mx-auto max-w-4xl animate-fade-up py-12 text-center sm:py-20">
      <h1 className="text-4xl leading-tight font-bold sm:text-6xl">
        Find where your money <span className="text-accent-ink">does not add up</span>
      </h1>
      <p className="mx-auto mt-6 max-w-2xl text-lg leading-relaxed text-muted">
        ReconLoop reconciles your ledger, payment gateway and bank statement, then explains every
        order that does not match.
      </p>

      <div className="mt-10 flex flex-col items-center justify-center gap-4 sm:flex-row">
        <button type="button" onClick={onGetStarted} className="btn-primary px-8 py-3 text-base">
          Open the dashboard
        </button>
        <a
          href="https://github.com/kanakesh2006/Recon_Loop"
          target="_blank"
          rel="noreferrer"
          className="btn-secondary px-8 py-3 text-base"
        >
          View on GitHub
        </a>
      </div>

      <ol className="mt-16 grid gap-6 text-left sm:grid-cols-3">
        {STEPS.map(({ title, body }, index) => (
          <li key={title} className="card">
            <span className="flex h-9 w-9 items-center justify-center rounded-lg bg-accent/20 font-bold">
              {index + 1}
            </span>
            <h2 className="mt-4 text-lg font-bold">{title}</h2>
            <p className="mt-2 text-sm leading-relaxed text-muted">{body}</p>
          </li>
        ))}
      </ol>
    </div>
  );
}
