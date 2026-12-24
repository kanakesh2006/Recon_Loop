interface StatCardProps {
  label: string;
  value: string | number;
  sub?: string;
  tone?: string;
}

export default function StatCard({ label, value, sub, tone = "text-ink" }: StatCardProps) {
  return (
    <div className="card">
      <p className="text-sm font-semibold text-muted">{label}</p>
      <p className={`mt-1 text-3xl font-bold sm:text-4xl ${tone}`}>{value}</p>
      {sub && <p className="mt-1 text-xs text-muted">{sub}</p>}
    </div>
  );
}
