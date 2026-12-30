# UI screenshots

Evidence for the UI-redesign acceptance criterion (issue #28): the redesigned surfaces as they
actually render, not as the diff reads.

## How they were produced

Against `master` with a seeded scratch database — the real app, no mockups:

```bash
# 1. scratch database + schema + demo data
podman exec vfcmdb-testpg psql -U vfcmdb -d postgres -c "CREATE DATABASE vfcmdb_shot"
cd backend && POSTGRES_DB=vfcmdb_shot .venv/bin/python -m alembic upgrade head
cd backend && POSTGRES_DB=vfcmdb_shot .venv/bin/python -m app.seed

# 2. the stack
cd backend && POSTGRES_DB=vfcmdb_shot .venv/bin/python -m uvicorn app.main:app --port 8000
cd frontend && npm run dev            # proxies /api to 127.0.0.1:8000

# 3. capture (viewport 764x519, OS dark mode via prefers-color-scheme)
```

| File | Route | What it shows |
|---|---|---|
| `01-dashboard.png` | `/` | Count cards with tabular figures, change counts, active nav |
| `02-ipam-by-site.png` | `/ipam` | Site selector, segments/VLANs toggle, 11-column segment table with a Utilisation column |
| `03-domains-kernel.png` | `/domains` | A kernel surface (issue #60): 10 columns plus the actionable empty state |
| `04-naming-rules-dryrun.png` | `/naming-rules` | Naming rules grid with the dry-run panel |
| `05-alert-rules.png` | `/alert-rules` | Alert rules with the per-rule Send test action |
| `06-topology.png` | `/topology` | Topology diagram with zoom controls and legend |
| `07-import-wizard.png` | `/import` | The four-step import wizard |
| `08-changelog.png` | `/changelog` | Audit trail with the old → new diff column |

## Known caveats, stated rather than hidden

- The viewport is 764 px wide, so wide tables are horizontally clipped in the image; the page
  lays out correctly at desktop widths (the IPAM capture shows 4 of its 11 columns).
- A vision-model read of `03-domains-kernel.png` initially concluded the grid "renders nothing".
  It is a false positive: the DOM contains all ten column headers plus the empty state, and
  `/api/v1/domains` answers `200` with zero rows because the seed creates no domains. Recorded
  here because the shot is genuinely low-contrast; the page is not broken.
- These captures predate the shell fixes for issue #76 (a "Search… (placeholder)" box and a
  placeholder theme toggle), which are still visible in the header.
