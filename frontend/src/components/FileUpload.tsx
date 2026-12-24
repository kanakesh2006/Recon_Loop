import { useRef, useState } from "react";
import { type FilePreview, previewFiles, type Source, SOURCES } from "../api";

const LABELS: Record<Source, string> = {
  ledger: "Internal ledger",
  settlement: "Gateway settlement",
  bank: "Bank statement",
};

interface SelectedFile {
  id: number;
  file: File;
  preview: FilePreview;
  type: Source | "";
}

interface FileUploadProps {
  busy: boolean;
  onConfirm: (files: Record<Source, File>) => void;
}

function problemWith(selected: SelectedFile, all: SelectedFile[]): string | null {
  const { preview, type } = selected;
  if (preview.error) return preview.error;
  if (!type) return "Not recognised. Choose what this file is.";
  const missing = preview.missing_columns[type];
  if (missing.length > 0) return `Missing column(s): ${missing.join(", ")}`;
  if (preview.row_count === 0) return "This file has no rows.";
  if (all.some((other) => other !== selected && other.type === type)) {
    return `More than one file is set as ${LABELS[type].toLowerCase()}.`;
  }
  return null;
}

export default function FileUpload({ busy, onConfirm }: FileUploadProps) {
  const [files, setFiles] = useState<SelectedFile[]>([]);
  const [checking, setChecking] = useState(false);
  const [dragging, setDragging] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const inputRef = useRef<HTMLInputElement>(null);
  const nextId = useRef(0);

  const add = async (added: File[]) => {
    if (added.length === 0) return;
    setChecking(true);
    setError(null);
    try {
      const previews = await previewFiles(added);
      const selected = previews.map((preview, index) => ({
        id: nextId.current++,
        file: added[index],
        preview,
        type: preview.detected_type ?? ("" as const),
      }));
      setFiles((current) => [...current, ...selected]);
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setChecking(false);
    }
  };

  const stillNeeded = SOURCES.filter((source) => !files.some(({ type }) => type === source));
  const ready =
    stillNeeded.length === 0 && files.every((selected) => problemWith(selected, files) === null);

  const confirm = () =>
    onConfirm(
      Object.fromEntries(files.map(({ type, file }) => [type, file])) as Record<Source, File>,
    );

  return (
    <div className="card space-y-4">
      <div
        onDragOver={(event) => {
          event.preventDefault();
          setDragging(true);
        }}
        onDragLeave={() => setDragging(false)}
        onDrop={(event) => {
          event.preventDefault();
          setDragging(false);
          void add(Array.from(event.dataTransfer.files));
        }}
        className={`rounded-xl border-2 border-dashed px-6 py-10 text-center transition-colors ${
          dragging ? "border-accent bg-accent/10" : "border-line"
        }`}
      >
        <p className="font-semibold">{checking ? "Checking files…" : "Drop your CSV files here"}</p>
        <button
          type="button"
          className="btn-secondary mt-3"
          onClick={() => inputRef.current?.click()}
          disabled={checking || busy}
        >
          Browse files
        </button>
        <input
          ref={inputRef}
          type="file"
          multiple
          accept=".csv,text/csv"
          className="hidden"
          aria-label="CSV files"
          onChange={(event) => {
            const chosen = Array.from(event.target.files ?? []);
            event.target.value = ""; // lets the same file be chosen again
            void add(chosen);
          }}
        />
      </div>

      {error && (
        <p role="alert" className="text-sm text-danger">
          {error}
        </p>
      )}

      {files.length > 0 && (
        <ul className="space-y-3">
          {files.map((selected) => {
            const { id, file, preview, type } = selected;
            const problem = problemWith(selected, files);
            return (
              <li key={id} className="rounded-lg border border-line p-4">
                <div className="flex flex-wrap items-center gap-3">
                  <div className="min-w-0 flex-1 basis-48">
                    <p className="truncate font-mono text-sm">{file.name}</p>
                    <p className="text-xs text-muted">
                      {preview.row_count.toLocaleString("en-IN")} rows ·{" "}
                      {(preview.size / 1024).toFixed(1)} KB
                    </p>
                  </div>
                  <select
                    className="field"
                    aria-label={`Type of ${file.name}`}
                    value={type}
                    onChange={(event) =>
                      setFiles((current) =>
                        current.map((other) =>
                          other.id === id
                            ? { ...other, type: event.target.value as Source | "" }
                            : other,
                        ),
                      )
                    }
                  >
                    <option value="">Choose type</option>
                    {SOURCES.map((source) => (
                      <option key={source} value={source}>
                        {LABELS[source]}
                      </option>
                    ))}
                  </select>
                  <button
                    type="button"
                    className="btn-secondary"
                    aria-label={`Remove ${file.name}`}
                    onClick={() => setFiles((current) => current.filter((f) => f.id !== id))}
                  >
                    Remove
                  </button>
                </div>
                {problem && <p className="mt-2 text-sm text-danger">{problem}</p>}
              </li>
            );
          })}
        </ul>
      )}

      {files.length > 0 && stillNeeded.length > 0 && (
        <p className="text-sm text-muted">
          Still needed: {stillNeeded.map((source) => LABELS[source].toLowerCase()).join(", ")}
        </p>
      )}
      <button
        type="button"
        className="btn-primary w-full"
        onClick={confirm}
        disabled={!ready || busy || checking}
      >
        {busy ? "Uploading…" : "Reconcile"}
      </button>
    </div>
  );
}
