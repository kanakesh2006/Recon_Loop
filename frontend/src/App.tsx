import AccessGate from "./components/AccessGate";
import Dashboard from "./components/Dashboard";
import GitHubLink from "./components/GitHubLink";
import ThemeToggle from "./components/ThemeToggle";
import { useHashPage } from "./hooks/useHashPage";
import DocumentUpload from "./pages/DocumentUpload";
import Hero from "./pages/Hero";

const PAGES = ["home", "dashboard", "upload"] as const;
const NAV = [
  { page: "dashboard", label: "Dashboard" },
  { page: "upload", label: "Upload" },
] as const;

export default function App() {
  const [page, goTo] = useHashPage(PAGES);

  return (
    <div className="flex min-h-screen flex-col">
      <header className="sticky top-0 z-50 border-b border-line bg-panel">
        <div className="mx-auto flex max-w-7xl items-center gap-2 px-4 py-3 sm:gap-4 sm:px-6">
          <a href="#home" className="flex items-center gap-3">
            <span className="flex h-10 w-10 items-center justify-center rounded-lg bg-primary p-2 text-on-primary">
              <svg
                viewBox="0 0 24 24"
                fill="none"
                stroke="currentColor"
                strokeWidth="2.5"
                strokeLinecap="round"
                aria-hidden="true"
              >
                <path d="M8 8a4 4 0 1 0 0 8 4 4 0 0 0 4-4 4 4 0 1 1 0-8 4 4 0 0 1 4 4 4 4 0 1 0 0 8 4 4 0 0 0 4-4" />
              </svg>
            </span>
            <span>
              <span className="block text-xl font-bold max-sm:sr-only">ReconLoop</span>
              <span className="hidden text-xs text-muted lg:block">
                Multi-source reconciliation · explainable exceptions · audited decisions
              </span>
            </span>
          </a>
          <nav className="ml-auto flex items-center gap-1" aria-label="Main">
            {NAV.map(({ page: target, label }) => (
              <a
                key={target}
                href={`#${target}`}
                aria-current={page === target ? "page" : undefined}
                className="rounded-md px-2 py-1.5 text-sm font-semibold text-muted transition-colors hover:text-ink sm:px-3 aria-[current=page]:bg-primary aria-[current=page]:text-on-primary"
              >
                {label}
              </a>
            ))}
          </nav>
          <ThemeToggle />
          <GitHubLink />
        </div>
      </header>

      <main className="mx-auto w-full max-w-7xl flex-1 px-4 py-6 sm:px-6">
        {page === "home" && <Hero onGetStarted={() => goTo("dashboard")} />}
        {page !== "home" && (
          <AccessGate>
            {page === "dashboard" && <Dashboard onUpload={() => goTo("upload")} />}
            {page === "upload" && <DocumentUpload onDone={() => goTo("dashboard")} />}
          </AccessGate>
        )}
      </main>

      <footer className="border-t border-line px-4 py-4 text-center text-xs text-muted">
        Razorpay AI Buildathon · Track 04
      </footer>
    </div>
  );
}
