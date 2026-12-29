import { useState, useEffect, useCallback } from "react";
import { FileSpreadsheet, Loader2, AlertCircle, CheckCircle2 } from "lucide-react";
import PageHeader from "../components/PageHeader";

interface EntityMeta {
  slug: string;
  name: string;
  description?: string;
}

interface ColumnMapping {
  [header: string]: string; // header -> field key
}

interface RowError {
  row: number;
  field?: string;
  message: string;
}

interface PreviewResult {
  mapping: ColumnMapping;
  unknown_columns: string[];
  rows: Record<string, any>[];
  errors: RowError[];
  summary: {
    total_rows: number;
    rows_with_errors: number;
    unknown_columns_count: number;
  };
}

const STEPS = ["Upload", "Map Columns", "Preview", "Apply"] as const;

/**
 * Issue #28 part C — a guided 4-step path (Upload → Map Columns → Preview →
 * Apply) with an always-visible step indicator, a readable error summary at
 * every failure point (entity list, preview, apply), button-level loading
 * instead of a blocking overlay, and aria-live announcements of where you
 * are in the flow.
 */
export default function ImportWizard() {
  const [step, setStep] = useState<1 | 2 | 3 | 4>(1);
  const [entitySlug, setEntitySlug] = useState<string>("");
  const [file, setFile] = useState<File | null>(null);
  const [entities, setEntities] = useState<EntityMeta[]>([]);
  const [entitiesLoading, setEntitiesLoading] = useState(true);
  const [entitiesError, setEntitiesError] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);
  const [previewResult, setPreviewResult] = useState<PreviewResult | null>(null);
  const [applyResult, setApplyResult] = useState<any>(null);
  const [error, setError] = useState<string | null>(null);

  const loadEntities = useCallback(() => {
    setEntitiesLoading(true);
    setEntitiesError(null);
    fetch("/api/v1/meta/entities")
      .then(async (res) => {
        if (!res.ok) throw new Error(`Couldn't load entity types (HTTP ${res.status})`);
        return res.json();
      })
      .then((data) => {
        setEntities(Array.isArray(data) ? data : []);
        setEntitiesLoading(false);
      })
      .catch((err) => {
        setEntitiesError(err instanceof Error ? err.message : "Couldn't load entity types");
        setEntitiesLoading(false);
      });
  }, []);

  useEffect(() => {
    loadEntities();
  }, [loadEntities]);

  const handlePreview = async () => {
    if (!entitySlug || !file) return;
    setLoading(true);
    setError(null);
    const formData = new FormData();
    formData.append("file", file);
    try {
      const resp = await fetch(`/api/v1/imports/${entitySlug}/preview`, {
        method: "POST",
        body: formData,
      });
      const result = await resp.json().catch(() => null);
      if (!resp.ok) {
        throw new Error(result?.detail || `The server rejected the file (HTTP ${resp.status})`);
      }
      setPreviewResult(result);
      setStep(2); // move to mapping step
    } catch (err: any) {
      setError(err?.message ?? "Couldn't read the file — check it's a valid CSV or XLSX.");
    } finally {
      setLoading(false);
    }
  };

  const handleApply = async () => {
    if (!entitySlug || !file) return;
    setLoading(true);
    setError(null);
    const formData = new FormData();
    formData.append("file", file);
    try {
      const resp = await fetch(`/api/v1/imports/${entitySlug}/apply`, {
        method: "POST",
        body: formData,
      });
      const result = await resp.json().catch(() => null);
      if (!resp.ok) {
        throw new Error(result?.detail || `The import failed (HTTP ${resp.status})`);
      }
      setApplyResult(result);
      setStep(4);
    } catch (err: any) {
      setError(err?.message ?? "The import failed — no changes were applied.");
    } finally {
      setLoading(false);
    }
  };

  const reset = () => {
    setEntitySlug("");
    setFile(null);
    setPreviewResult(null);
    setApplyResult(null);
    setError(null);
    setStep(1);
  };

  return (
    <div className="p-8">
      <div className="mb-6 flex items-center gap-3">
        <FileSpreadsheet size={28} className="text-primary-600" aria-hidden="true" />
        <PageHeader title="Bulk Import" />
      </div>

      <div className="max-w-6xl rounded-lg border border-border bg-surface-raised p-6 shadow-sm">
        {/* Step indicator — current step always announced */}
        <nav aria-label="Import steps" className="mb-8">
          <p className="sr-only" aria-live="polite">
            Step {step} of 4: {STEPS[step - 1]}
          </p>
          <ol className="flex items-center">
            {STEPS.map((label, i) => {
              const s = (i + 1) as 1 | 2 | 3 | 4;
              const isCurrent = step === s;
              const isDone = step > s;
              return (
                <li key={label} className="flex items-center flex-1 last:flex-none">
                  <div className="flex items-center gap-2">
                    <span
                      aria-current={isCurrent ? "step" : undefined}
                      className={`w-8 h-8 rounded-full flex items-center justify-center text-sm font-medium ${
                        isCurrent
                          ? "bg-primary-600 text-white"
                          : isDone
                          ? "bg-primary-100 text-primary-800"
                          : "bg-surface text-text-muted"
                      }`}
                    >
                      {isDone ? "✓" : s}
                    </span>
                    <span
                      className={`text-sm ${
                        isCurrent ? "font-semibold text-text" : "text-text-muted"
                      }`}
                    >
                      {label}
                    </span>
                  </div>
                  {s < 4 && (
                    <span
                      aria-hidden="true"
                      className={`flex-1 h-px mx-2 ${step > s ? "bg-primary-500" : "bg-border"}`}
                    />
                  )}
                </li>
              );
            })}
          </ol>
        </nav>

        {/* Error summary */}
        {error && (
          <div
            role="alert"
            className="mb-6 p-4 rounded-md bg-error-subtle border border-error"
          >
            <p className="flex items-start gap-2 text-sm text-text">
              <AlertCircle size={16} className="text-error shrink-0 mt-0.5" aria-hidden="true" />
              <span>
                <span className="font-semibold">That didn't work. </span>
                {error}
              </span>
            </p>
          </div>
        )}

        {/* Step 1: Upload */}
        {step === 1 && (
          <div>
            <h2 className="text-xl font-semibold mb-2">Select Entity Type & Upload File</h2>
            <p className="text-text-secondary mb-6">
              Pick what you're importing, then upload the data. The first row of
              the file must be column headers.
            </p>
            <div className="space-y-4">
              <div>
                <label htmlFor="entity-slug" className="block text-sm font-medium text-text mb-1">
                  Entity Type
                </label>
                <select
                  id="entity-slug"
                  className="w-full rounded-md border border-border bg-surface px-3 py-2 text-text"
                  value={entitySlug}
                  onChange={(e) => setEntitySlug(e.target.value)}
                  disabled={loading || entitiesLoading || !!entitiesError}
                  aria-describedby="entity-slug-help"
                >
                  {entitiesError ? (
                    <option value="">-- Couldn't load entity types --</option>
                  ) : entitiesLoading ? (
                    <option value="">-- Loading entity types --</option>
                  ) : (
                    <option value="">-- Select an entity --</option>
                  )}
                  {entities.map((ent) => (
                    <option key={ent.slug} value={ent.slug}>
                      {ent.name} ({ent.slug})
                    </option>
                  ))}
                </select>
                <p id="entity-slug-help" className="text-sm text-text-muted mt-1 flex items-center gap-2">
                  {entitiesError ? (
                    <>
                      {entitiesError}
                      <button
                        type="button"
                        onClick={loadEntities}
                        className="px-3 py-1.5 text-xs rounded border border-border bg-surface hover:bg-surface-raised shrink-0"
                      >
                        Try again
                      </button>
                    </>
                  ) : entitiesLoading ? (
                    "Loading entity types…"
                  ) : (
                    "The rows in your file will be created as this kind of record."
                  )}
                </p>
              </div>
              <div>
                <label htmlFor="import-file" className="block text-sm font-medium text-text mb-1">
                  File
                </label>
                <input
                  id="import-file"
                  type="file"
                  accept=".csv,.xlsx"
                  className="w-full rounded-md border border-border bg-surface px-3 py-2 text-text"
                  onChange={(e) => setFile(e.target.files?.[0] || null)}
                  disabled={loading}
                  aria-describedby="import-file-help"
                />
                <p id="import-file-help" className="text-sm text-text-muted mt-1">
                  CSV or Excel (.xlsx) files only. Nothing is written until you
                  apply at the last step.
                </p>
              </div>
              <div className="flex gap-3 pt-4">
                <button
                  className="px-4 py-2 bg-primary-600 text-white rounded-md hover:bg-primary-700 disabled:opacity-50 disabled:cursor-not-allowed flex items-center gap-2"
                  disabled={!entitySlug || !file || loading}
                  onClick={handlePreview}
                >
                  {loading && <Loader2 className="w-4 h-4 animate-spin" aria-hidden="true" />}
                  {loading ? "Reading the file…" : "Preview Import"}
                </button>
                <button
                  className="px-4 py-2 border border-border rounded-md hover:bg-surface-raised"
                  onClick={reset}
                  disabled={loading}
                >
                  Reset
                </button>
              </div>
            </div>
          </div>
        )}

        {/* Step 2: Column Mapping */}
        {step === 2 && previewResult && (
          <div>
            <h2 className="text-xl font-semibold mb-2">Column Mapping</h2>
            <p className="text-text-secondary mb-6">
              Columns were matched automatically to fields of{" "}
              <span className="font-medium">{entitySlug}</span>. Unknown columns
              are ignored, not errors.
            </p>
            <div className="overflow-x-auto rounded-md border border-border bg-surface">
              <table className="w-full border-collapse">
                <caption className="sr-only">
                  How each file column maps to a field
                </caption>
                <thead>
                  <tr className="bg-surface-raised">
                    <th scope="col" className="border-b border-border p-2 text-left text-sm font-medium">File Header</th>
                    <th scope="col" className="border-b border-border p-2 text-left text-sm font-medium">Maps To Field</th>
                    <th scope="col" className="border-b border-border p-2 text-left text-sm font-medium">Status</th>
                  </tr>
                </thead>
                <tbody>
                  {Object.entries(previewResult.mapping).map(([header, field]) => (
                    <tr key={header}>
                      <td className="p-2 font-mono text-sm">{header}</td>
                      <td className="p-2 font-mono text-sm">{field}</td>
                      <td className="p-2">
                        <span className="px-2 py-1 text-xs rounded-full bg-success-subtle text-neutral-800">
                          Mapped
                        </span>
                      </td>
                    </tr>
                  ))}
                  {previewResult.unknown_columns.map((col) => (
                    <tr key={col}>
                      <td className="p-2 font-mono text-sm">{col}</td>
                      <td className="p-2 text-sm">—</td>
                      <td className="p-2">
                        <span className="px-2 py-1 text-xs rounded-full bg-warning-subtle text-neutral-800">
                          Ignored
                        </span>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
            {previewResult.unknown_columns.length > 0 && (
              <p className="mt-3 text-sm text-text-muted">
                {previewResult.unknown_columns.length} column
                {previewResult.unknown_columns.length === 1 ? "" : "s"} in the
                file don't match any field and will be ignored.
              </p>
            )}
            <div className="flex gap-3 mt-8">
              <button
                className="px-4 py-2 border border-border rounded-md hover:bg-surface-raised"
                onClick={() => setStep(1)}
              >
                Back
              </button>
              <button
                className="px-4 py-2 bg-primary-600 text-white rounded-md hover:bg-primary-700"
                onClick={() => setStep(3)}
              >
                Next: Preview Errors
              </button>
            </div>
          </div>
        )}

        {/* Step 3: Preview Errors */}
        {step === 3 && previewResult && (
          <div>
            <h2 className="text-xl font-semibold mb-2">Preview Errors</h2>
            <p className="text-text-secondary mb-6">
              Review validation problems before applying. Rows with errors will
              be skipped; the rest are imported.
            </p>
            {previewResult.errors.length === 0 ? (
              <div role="status" className="p-4 rounded-md bg-success-subtle border border-success">
                <p className="flex items-center gap-2 text-sm text-neutral-800">
                  <CheckCircle2 size={16} className="text-success shrink-0" aria-hidden="true" />
                  No validation errors found. All {previewResult.summary.total_rows} row
                  {previewResult.summary.total_rows === 1 ? "" : "s"} are ready for import.
                </p>
              </div>
            ) : (
              <div className="overflow-x-auto rounded-md border border-border bg-surface">
                <table className="w-full border-collapse">
                  <caption className="sr-only">
                    Rows that will be skipped, and why
                  </caption>
                  <thead>
                    <tr className="bg-surface-raised">
                      <th scope="col" className="border-b border-border p-2 text-left text-sm font-medium">Row</th>
                      <th scope="col" className="border-b border-border p-2 text-left text-sm font-medium">Field</th>
                      <th scope="col" className="border-b border-border p-2 text-left text-sm font-medium">Error</th>
                    </tr>
                  </thead>
                  <tbody>
                    {previewResult.errors.map((err, idx) => (
                      <tr key={idx}>
                        <td className="p-2 text-sm">{err.row}</td>
                        <td className="p-2 font-mono text-sm">{err.field || "—"}</td>
                        <td className="p-2 text-sm">{err.message}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
                <p className="p-2 text-sm text-text-muted border-t border-border">
                  {previewResult.summary.rows_with_errors} row
                  {previewResult.summary.rows_with_errors === 1 ? "" : "s"}{" "}
                  {previewResult.summary.rows_with_errors === 1 ? "has" : "have"}{" "}
                  errors and will be skipped.
                </p>
              </div>
            )}
            <div className="flex gap-3 mt-8">
              <button
                className="px-4 py-2 border border-border rounded-md hover:bg-surface-raised"
                onClick={() => setStep(2)}
              >
                Back
              </button>
              <button
                className="px-4 py-2 bg-primary-600 text-white rounded-md hover:bg-primary-700 disabled:opacity-50 disabled:cursor-not-allowed flex items-center gap-2"
                onClick={handleApply}
                disabled={loading}
              >
                {loading && <Loader2 className="w-4 h-4 animate-spin" aria-hidden="true" />}
                {loading ? "Applying…" : "Apply Import"}
              </button>
            </div>
          </div>
        )}

        {/* Step 4: Apply Results */}
        {step === 4 && applyResult && (
          <div>
            <h2 className="text-xl font-semibold mb-4">Import Complete</h2>
            <div
              role="status"
              className={`p-6 rounded-md border mb-6 ${
                applyResult.failed > 0
                  ? "bg-warning-subtle border-warning"
                  : "bg-success-subtle border border-success"
              }`}
            >
              <p className="flex items-center gap-2 text-lg font-semibold text-neutral-800">
                <CheckCircle2 size={20} className="shrink-0 text-success" aria-hidden="true" />
                {applyResult.failed > 0
                  ? `Imported with ${applyResult.failed} skipped row${applyResult.failed === 1 ? "" : "s"}`
                  : "Import successful!"}
              </p>
              <p className="mt-2 text-sm text-neutral-800">
                Imported {applyResult.imported} row{applyResult.imported === 1 ? "" : "s"},{" "}
                {applyResult.failed} row{applyResult.failed === 1 ? "" : "s"} failed.
              </p>
              {applyResult.errors?.length > 0 && (
                <div className="mt-4">
                  <p className="text-sm font-medium text-neutral-800">
                    What was skipped, and why:
                  </p>
                  <ul className="list-disc pl-5 mt-2 text-sm text-neutral-800">
                    {applyResult.errors.map((err: RowError, idx: number) => (
                      <li key={idx}>
                        Row {err.row}: {err.message}
                      </li>
                    ))}
                  </ul>
                </div>
              )}
            </div>
            <div className="flex gap-3">
              <button
                className="px-4 py-2 border border-border rounded-md hover:bg-surface-raised"
                onClick={reset}
              >
                Start New Import
              </button>
              <button
                className="px-4 py-2 bg-primary-600 text-white rounded-md hover:bg-primary-700"
                onClick={() => window.location.reload()}
              >
                Go to Dashboard
              </button>
            </div>
          </div>
        )}
      </div>
    </div>
  );
}
