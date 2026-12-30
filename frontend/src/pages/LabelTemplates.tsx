// Issue #60 — UI surface for the ADR-002 kernel resource `label_templates`
// (ADR-002 §3): the label layouts from ADR-001 §11 as rows — one template per
// (media_code, object_kind), `lines` an ordered JSONB array of token strings
// over the same palette as naming rules plus {short} and {theme_name}. The QR
// payload only applies to tze-18 and dymo-25x54 tape (a 25-module symbol does
// not fit 12 mm tape).
import { useMemo } from "react";
import { useQuery } from "@tanstack/react-query";
import EntityGrid from "../components/EntityGrid";
import type { RequiredField } from "../components/EntityGrid";
import { EmptyState } from "../components/StatusStates";
import {
  textCol,
  roCol,
  selectCol,
  numCol,
  boolCol,
  jsonArrayCol,
} from "../lib/columns";
import { api } from "../api";

const RESOURCE = "label-templates";

const MEDIA_CODE_VALUES = ["tze-18", "tze-fx-12", "dymo-25x54", "hse"];
const OBJECT_KIND_VALUES = ["device", "port", "cable", "asset"];

const REQUIRED_FIELDS: RequiredField[] = [
  { field: "media_code", label: "Media Code" },
  { field: "object_kind", label: "Object Kind" },
  { field: "name", label: "Name" },
  {
    field: "lines",
    label: "Lines",
    hint: "An ordered JSON array of token strings, one per printed line.",
  },
];

export default function LabelTemplates() {
  // Shared with EntityGrid's own query (same key) — one fetch backs both.
  const { data: rows } = useQuery({
    queryKey: [RESOURCE, undefined],
    queryFn: () => api.list(RESOURCE),
  });

  const columns = useMemo(
    () => [
      roCol("id", "ID", 70),
      selectCol("media_code", "Media Code", [...MEDIA_CODE_VALUES]),
      selectCol("object_kind", "Object Kind", [...OBJECT_KIND_VALUES]),
      textCol("name", "Name", 200),
      // JSONB array — edited as JSON text. `jsonArrayCol` parses the edit
      // before it is saved, so only a real array is ever PATCHed; invalid
      // JSON shows an inline error and nothing is written.
      jsonArrayCol("lines", "Lines (JSON array)", 320),
      textCol("qr_field", "QR Field", 140),
      numCol("max_lines", "Max Lines"),
      boolCol("enabled", "Enabled"),
    ],
    []
  );

  const empty = (rows?.length ?? 0) === 0;

  return (
    <EntityGrid
      resource={RESOURCE}
      title="Label Templates"
      description="Printed label layouts as data (ADR-002): one per media + object kind. Lines is an ordered JSON array of token strings (the naming-rule palette plus {short} and {theme_name}), one per printed line — edit it as JSON text; an edit is only saved when it parses to an array, and invalid JSON shows an error without saving. QR Field names the payload source and only applies to tze-18 and dymo-25x54 media."
      columns={columns}
      newRowDefaults={{
        media_code: "tze-18",
        object_kind: "device",
        name: `New label template ${Math.random().toString(36).slice(2, 6)}`,
        lines: ["{short_name}"],
        enabled: true,
      }}
      requiredFields={REQUIRED_FIELDS}
      panel={
        empty ? (
          <EmptyState
            title="No label templates defined yet"
            description="Add one with “+ Add row” — pick the tape media and the object kind it labels, then list the printed lines as a JSON array of tokens."
          />
        ) : undefined
      }
    />
  );
}
