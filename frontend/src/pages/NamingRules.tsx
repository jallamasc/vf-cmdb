// Issue #60 — UI surface for the ADR-002 kernel resource `naming_rules`
// (ADR-002 §3): the naming grammar as rows — one rule per (entity_type,
// rule_kind), each a token template over the closed ADR-002 palette.
//
// This page also carries the FIRST caller of the naming-rule dry-run
// endpoint (GET /naming-rules/{id}/dry-run, backend/app/routers/special.py):
// pick a rule, optionally type a sample for the {name} token, and the panel
// shows the server-rendered result. The endpoint takes no payload — the
// server renders against its fixed placeholder palette (class, brand,
// sequence, domain, site, rack, unit) and never persists anything; the
// {name} token (the one palette member resolved from free text) is
// substituted client-side when the operator supplies a sample.
import { useMemo, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import EntityGrid from "../components/EntityGrid";
import type { RequiredField } from "../components/EntityGrid";
import { EmptyState } from "../components/StatusStates";
import { textCol, roCol, selectCol, boolCol, numCol } from "../lib/columns";
import { api } from "../api";
import type { NamingRuleDryRun, Row } from "../api";

const RESOURCE = "naming-rules";

const RULE_KIND_VALUES = ["short_name", "long_name", "tia_path", "label"];

const REQUIRED_FIELDS: RequiredField[] = [
  {
    field: "entity_type",
    label: "Entity Type",
    hint: "Entity type + Rule Kind together must be unique.",
  },
  { field: "rule_kind", label: "Rule Kind" },
  { field: "template", label: "Template" },
];

/** Substitute every {name} token in a template with the operator's sample. */
function withSampleName(template: string, sample: string): string {
  return template.split("{name}").join(sample);
}

export default function NamingRules() {
  // Shared with EntityGrid's own query (same key) — one fetch backs the grid,
  // the empty state and the dry-run rule picker.
  const { data: rows } = useQuery({
    queryKey: [RESOURCE, undefined],
    queryFn: () => api.list(RESOURCE),
  });

  // --- Dry-run panel state -------------------------------------------------
  const [ruleId, setRuleId] = useState("");
  const [sample, setSample] = useState("");
  const [result, setResult] = useState<NamingRuleDryRun | null>(null);
  const [sampleRender, setSampleRender] = useState<string | null>(null);
  const [running, setRunning] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const columns = useMemo(
    () => [
      roCol("id", "ID", 70),
      textCol("entity_type", "Entity Type", 150),
      selectCol("rule_kind", "Rule Kind", [...RULE_KIND_VALUES]),
      textCol("template", "Template", 260),
      textCol("separator", "Separator", 110),
      numCol("max_length", "Max Length"),
      boolCol("enabled", "Enabled"),
      textCol("notes", "Notes"),
    ],
    []
  );

  const runDryRun = async () => {
    if (!ruleId) return;
    setRunning(true);
    setError(null);
    try {
      const res = await api.dryRunNamingRule(Number(ruleId));
      setResult(res);
      setSampleRender(
        sample.trim() !== "" ? withSampleName(res.template, sample) : null
      );
    } catch (e) {
      setResult(null);
      setSampleRender(null);
      setError((e as Error)?.message ?? String(e));
    } finally {
      setRunning(false);
    }
  };

  const rules = rows ?? [];
  const empty = rules.length === 0;

  return (
    <div className="flex flex-col gap-3">
      <EntityGrid
        resource={RESOURCE}
        title="Naming Rules"
        description="The naming grammar as rows (ADR-002): one template per (Entity Type, Rule Kind) over the token palette — {class}, {brand}, {sequence}, {domain}, {site}, {rack}, {unit}, {name}, plus the site-derived tokens {org}, {cloud}, {region}, {campus}, {building}, {floor}, {section} and the device tokens {role} and {os}, which the dry-run panel below cannot resolve. Editing a rule never rewrites a name already printed."
        columns={columns}
        newRowDefaults={{
          entity_type: `type-${Math.random().toString(36).slice(2, 6)}`,
          rule_kind: "short_name",
          template: "{class}-{sequence}",
          enabled: true,
        }}
        requiredFields={REQUIRED_FIELDS}
        panel={
          empty ? (
            <EmptyState
              title="No naming rules defined yet"
              description="Add a rule with “+ Add row” — pick the entity type it names and a rule kind (short_name, long_name, tia_path or label), then write its token template."
            />
          ) : undefined
        }
      />

      <section
        aria-label="Naming rule dry-run"
        className="rounded-md border border-border bg-surface px-4 py-3"
      >
        <h2 className="text-base font-semibold text-text">Dry-run a rule</h2>
        <p className="text-sm text-text-muted mt-0.5">
          Renders the selected rule's template server-side with placeholder
          values — nothing is saved. ADR-002 §3: “a GET …/dry-run renders the
          template for given token values without persisting.”
        </p>

        <div className="mt-3 flex flex-wrap items-end gap-3">
          <div className="flex flex-col gap-1">
            <label htmlFor="naming-rule-dry-run-rule" className="text-sm text-text-secondary">
              Naming rule
            </label>
            <select
              id="naming-rule-dry-run-rule"
              value={ruleId}
              onChange={(e) => setRuleId(e.target.value)}
              className="rounded border border-border bg-surface-raised px-2 py-1.5 text-sm text-text focus:outline-none focus:ring-2 focus:ring-primary-500"
            >
              <option value="">— pick a rule —</option>
              {rules.map((r: Row) => (
                <option key={r.id} value={r.id}>
                  {`#${r.id} ${r.entity_type ?? "?"} · ${r.rule_kind ?? "?"}`}
                </option>
              ))}
            </select>
          </div>

          <div className="flex flex-col gap-1">
            <label htmlFor="naming-rule-dry-run-sample" className="text-sm text-text-secondary">
              Sample value for {"{name}"} (optional)
            </label>
            <input
              id="naming-rule-dry-run-sample"
              type="text"
              value={sample}
              onChange={(e) => setSample(e.target.value)}
              placeholder="e.g. old-file-server"
              className="w-56 rounded border border-border bg-surface-raised px-2 py-1.5 text-sm text-text placeholder:text-text-muted focus:outline-none focus:ring-2 focus:ring-primary-500"
            />
          </div>

          <button
            type="button"
            onClick={runDryRun}
            disabled={!ruleId || running}
            className="rounded bg-primary-600 px-3 py-1.5 text-sm font-medium text-white hover:bg-primary-700 focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-1 focus-visible:outline-[var(--color-focus-ring)] disabled:cursor-not-allowed disabled:opacity-40"
          >
            {running ? "Running…" : "Run dry-run"}
          </button>
        </div>

        {error && (
          <p role="alert" className="mt-3 rounded bg-red-100 px-3 py-2 text-sm text-red-800">
            Dry-run failed: {error}
          </p>
        )}

        {!error && result && (
          <dl className="mt-3 space-y-1 text-sm" aria-live="polite">
            <div className="flex gap-2">
              <dt className="text-text-secondary">Template</dt>
              <dd className="font-mono text-text">{result.template}</dd>
            </div>
            <div className="flex gap-2">
              <dt className="text-text-secondary">Server render</dt>
              <dd className="font-mono text-text">{result.rendered_example}</dd>
            </div>
            {sampleRender !== null && (
              <div className="flex gap-2">
                <dt className="text-text-secondary">With your sample</dt>
                <dd className="font-mono text-text">{sampleRender}</dd>
              </div>
            )}
            <div className="flex gap-2">
              <dt className="text-text-secondary">Placeholders used</dt>
              <dd className="text-text">
                {result.placeholders_used.length
                  ? result.placeholders_used.join(", ")
                  : "—"}
              </dd>
            </div>
          </dl>
        )}

        {!error && !result && (
          <p className="mt-3 text-sm text-text-muted" role="status">
            Pick a rule and press “Run dry-run” — the result appears here
            without saving anything.
          </p>
        )}
      </section>
    </div>
  );
}
