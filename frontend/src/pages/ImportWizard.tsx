import { useState, useEffect } from "react";
import { FileSpreadsheet, Loader2 } from "lucide-react";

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

export default function ImportWizard() {
  const [step, setStep] = useState<1 | 2 | 3 | 4>(1);
  const [entitySlug, setEntitySlug] = useState<string>("");
  const [file, setFile] = useState<File | null>(null);
  const [entities, setEntities] = useState<EntityMeta[]>([]);
  const [loading, setLoading] = useState(false);
  const [previewResult, setPreviewResult] = useState<PreviewResult | null>(null);
  const [applyResult, setApplyResult] = useState<any>(null);
  const [error, setError] = useState<string | null>(null);

  // Fetch available entity types
  useEffect(() => {
    fetch("/api/v1/meta/entities")
      .then((res) => res.json())
      .then((data) => {
        if (Array.isArray(data)) {
          setEntities(data);
        }
      })
      .catch((err) => console.error("Failed to fetch entities", err));
  }, []);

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
      if (!resp.ok) {
        const err = await resp.json();
        throw new Error(err.detail || `HTTP ${resp.status}`);
      }
      const result = await resp.json();
      setPreviewResult(result);
      setStep(2); // move to mapping step
    } catch (err: any) {
      setError(err.message);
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
      if (!resp.ok) {
        const err = await resp.json();
        throw new Error(err.detail || `HTTP ${resp.status}`);
      }
      const result = await resp.json();
      setApplyResult(result);
      setStep(4);
    } catch (err: any) {
      setError(err.message);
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
      <div className="mb-8 flex items-center gap-3">
        <FileSpreadsheet size={32} className="text-primary-600" />
        <h1 className="text-4xl font-bold text-text">Bulk Import</h1>
      </div>

      <div className="max-w-6xl rounded-lg border border-border bg-surface-raised p-6 shadow-md">
        {/* Step indicator */}
        <div className="mb-8">
          <div className="flex items-center justify-between">
            {[1, 2, 3, 4].map((s) => (
              <div key={s} className="flex items-center">
                <div
                  className={`w-8 h-8 rounded-full flex items-center justify-center text-sm font-medium ${
                    step === s
                      ? "bg-primary-600 text-white"
                      : step > s
                      ? "bg-primary-100 text-primary-800"
                      : "bg-surface text-text-secondary"
                  }`}
                >
                  {s}
                </div>
                {s < 4 && (
                  <div
                    className={`w-16 h-1 ${
                      step > s ? "bg-primary-600" : "bg-border"
                    }`}
                  />
                )}
              </div>
            ))}
          </div>
          <div className="flex justify-between text-sm text-text-secondary mt-2">
            <span>Upload</span>
            <span>Map Columns</span>
            <span>Preview</span>
            <span>Apply</span>
          </div>
        </div>

        {/* Error banner */}
        {error && (
          <div className="mb-6 p-4 rounded-md bg-error-50 border border-error-200 text-error-800">
            <strong>Error:</strong> {error}
          </div>
        )}

        {/* Step 1: Upload */}
        {step === 1 && (
          <div>
            <h2 className="text-xl font-semibold mb-4">Select Entity Type & Upload File</h2>
            <p className="text-text-secondary mb-6">
              Upload a CSV or XLSX file containing data to import. First row must be column headers.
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
                  disabled={loading}
                >
                  <option value="">-- Select an entity --</option>
                  {entities.map((ent) => (
                    <option key={ent.slug} value={ent.slug}>
                      {ent.name} ({ent.slug})
                    </option>
                  ))}
                </select>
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
                />
                <p className="text-sm text-text-muted mt-1">
                  CSV or Excel (.xlsx) files only. Max size 10MB.
                </p>
              </div>
              <div className="flex gap-3 pt-4">
                <button
                  className="px-4 py-2 bg-primary-600 text-white rounded-md hover:bg-primary-700 disabled:opacity-50 disabled:cursor-not-allowed flex items-center gap-2"
                  disabled={!entitySlug || !file || loading}
                  onClick={handlePreview}
                >
                  {loading && <Loader2 className="w-4 h-4 animate-spin" />}
                  {loading ? "Processing..." : "Preview Import"}
                </button>
                <button
                  className="px-4 py-2 border border-border rounded-md hover:bg-surface-raised"
                  onClick={reset}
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
            <h2 className="text-xl font-semibold mb-4">Column Mapping</h2>
            <p className="text-text-secondary mb-6">
              The following columns were automatically matched. Unknown columns will be ignored.
            </p>
            <div className="overflow-x-auto">
              <table className="w-full border-collapse border border-border">
                <thead>
                  <tr className="bg-surface-raised">
                    <th className="border border-border p-2 text-left">File Header</th>
                    <th className="border border-border p-2 text-left">Maps To Field</th>
                    <th className="border border-border p-2 text-left">Status</th>
                  </tr>
                </thead>
                <tbody>
                  {Object.entries(previewResult.mapping).map(([header, field]) => (
                    <tr key={header}>
                      <td className="border border-border p-2 font-mono">{header}</td>
                      <td className="border border-border p-2 font-mono">{field}</td>
                      <td className="border border-border p-2">
                        <span className="px-2 py-1 text-xs rounded-full bg-success-100 text-success-800">
                          Mapped
                        </span>
                      </td>
                    </tr>
                  ))}
                  {previewResult.unknown_columns.map((col) => (
                    <tr key={col}>
                      <td className="border border-border p-2 font-mono">{col}</td>
                      <td className="border border-border p-2">—</td>
                      <td className="border border-border p-2">
                        <span className="px-2 py-1 text-xs rounded-full bg-warning-100 text-warning-800">
                          Ignored
                        </span>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
            {previewResult.unknown_columns.length > 0 && (
              <p className="mt-4 text-sm text-text-muted">
                {previewResult.unknown_columns.length} unknown column(s) will be ignored.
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
            <h2 className="text-xl font-semibold mb-4">Preview Errors</h2>
            <p className="text-text-secondary mb-6">
              Review validation errors before applying. Rows with errors will be skipped.
            </p>
            {previewResult.errors.length === 0 ? (
              <div className="p-4 rounded-md bg-success-50 border border-success-200 text-success-800">
                No validation errors found. All rows are ready for import.
              </div>
            ) : (
              <div className="overflow-x-auto">
                <table className="w-full border-collapse border border-border">
                  <thead>
                    <tr className="bg-surface-raised">
                      <th className="border border-border p-2 text-left">Row</th>
                      <th className="border border-border p-2 text-left">Field</th>
                      <th className="border border-border p-2 text-left">Error</th>
                    </tr>
                  </thead>
                  <tbody>
                    {previewResult.errors.map((err, idx) => (
                      <tr key={idx}>
                        <td className="border border-border p-2">{err.row}</td>
                        <td className="border border-border p-2 font-mono">{err.field || "—"}</td>
                        <td className="border border-border p-2">{err.message}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
                <p className="mt-4 text-sm text-text-muted">
                  {previewResult.summary.rows_with_errors} row(s) have errors and will be skipped.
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
                {loading && <Loader2 className="w-4 h-4 animate-spin" />}
                {loading ? "Applying..." : "Apply Import"}
              </button>
            </div>
          </div>
        )}

        {/* Step 4: Apply Results */}
        {step === 4 && applyResult && (
          <div>
            <h2 className="text-xl font-semibold mb-4">Import Complete</h2>
            <div className="p-6 rounded-md bg-success-50 border border-success-200 text-success-800 mb-6">
              <p className="text-lg font-semibold">Import successful!</p>
              <p className="mt-2">
                Imported {applyResult.imported} row(s), {applyResult.failed} row(s) failed.
              </p>
              {applyResult.errors?.length > 0 && (
                <div className="mt-4">
                  <p className="font-medium">Errors:</p>
                  <ul className="list-disc pl-5 mt-2">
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

        {/* Loading overlay */}
        {loading && (
          <div className="fixed inset-0 bg-black/30 flex items-center justify-center z-50">
            <div className="bg-surface p-8 rounded-lg shadow-xl flex flex-col items-center">
              <Loader2 className="w-12 h-12 animate-spin text-primary-600 mb-4" />
              <p className="text-text">Processing, please wait...</p>
            </div>
          </div>
        )}
      </div>
    </div>
  );
}