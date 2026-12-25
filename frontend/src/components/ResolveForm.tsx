import { useState } from "react";
import { type Resolution, type ResolutionAction, resolveItem } from "../api";

const ACTIONS: { value: ResolutionAction; label: string }[] = [
  { value: "approved", label: "Approve as is" },
  { value: "corrected", label: "Corrected in the books" },
  { value: "written_off", label: "Write off" },
  { value: "escalated", label: "Escalate" },
];
const NAME_KEY = "reviewer";

interface ResolveFormProps {
  matchId: string;
  suggested?: ResolutionAction;
  onResolved: (resolution: Resolution) => void;
  onCancel: () => void;
}

export default function ResolveForm({
  matchId,
  suggested,
  onResolved,
  onCancel,
}: ResolveFormProps) {
  const [action, setAction] = useState<ResolutionAction>(suggested ?? "approved");
  const [note, setNote] = useState("");
  const [name, setName] = useState(() => localStorage.getItem(NAME_KEY) ?? "");
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const save = async () => {
    setSaving(true);
    setError(null);
    try {
      const resolution = await resolveItem(matchId, { action, note, resolved_by: name });
      localStorage.setItem(NAME_KEY, name);
      onResolved(resolution);
    } catch (err) {
      setError((err as Error).message);
      setSaving(false);
    }
  };

  return (
    <form
      className="mt-4 grid gap-3 border-t border-line pt-4 sm:grid-cols-2"
      onSubmit={(event) => {
        event.preventDefault();
        void save();
      }}
    >
      <label className="grid gap-1 text-xs font-semibold text-muted">
        Decision
        <select
          className="field"
          value={action}
          onChange={(event) => setAction(event.target.value as ResolutionAction)}
        >
          {ACTIONS.map(({ value, label }) => (
            <option key={value} value={value}>
              {label}
            </option>
          ))}
        </select>
      </label>
      <label className="grid gap-1 text-xs font-semibold text-muted">
        Your name
        <input
          className="field"
          value={name}
          maxLength={100}
          onChange={(event) => setName(event.target.value)}
        />
      </label>
      <label className="grid gap-1 text-xs font-semibold text-muted sm:col-span-2">
        Note
        <textarea
          className="field"
          rows={2}
          value={note}
          maxLength={1000}
          onChange={(event) => setNote(event.target.value)}
        />
      </label>
      {error && (
        <p role="alert" className="text-sm text-danger sm:col-span-2">
          {error}
        </p>
      )}
      <div className="flex gap-2 sm:col-span-2">
        <button type="submit" className="btn-primary" disabled={saving}>
          {saving ? "Saving…" : "Save decision"}
        </button>
        <button type="button" className="btn-secondary" onClick={onCancel} disabled={saving}>
          Cancel
        </button>
      </div>
    </form>
  );
}
