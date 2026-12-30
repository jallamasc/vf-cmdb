# Backend test shards (CI issue #82)

`backend-tests` in `.github/workflows/ci.yml` runs pytest as a 3-shard matrix.
This file documents the split; the authoritative file lists live in the
workflow's matrix (`test_files` entries) and must stay in sync with this doc.

## Why an explicit file grouping (not pytest-split)

pytest-split would add a dev dependency and split by test order, which only
balances if run durations are stable; our per-test costs are dominated by
per-test schema drop/recreate (tests/conftest.py), so file-level grouping with
measured durations is deterministic, dependency-free, and just as balanced.
The split is also stable across runs because every test rebuilds the schema —
no test depends on another file having run before it.

## How it was generated (2026-12, from the full suite)

1. `pytest -q --durations=0` over the whole suite (527 tests collected,
   526 passed + 1 skipped).
2. Sum per-file durations (`--durations` lines, per test → per file).
3. Greedy LPT assignment of files to 3 shards (largest file to the emptiest
   shard, ties broken by collected-test count then name).

Measured balance (sum of per-file durations): ~33% / ~33% / ~33%.
Collected tests: shard 1 = 159, shard 2 = 195, shard 3 = 173 (total 527).
Files whose per-test duration fell under pytest's 0.005 s reporting threshold
(14 files) were floored at `count × 0.05 × median per-test duration` so they
don't all pile onto one shard.

## Verification (2026-12-30, local full run against vfcmdb_test_82)

- Full suite: 527 collected → **526 passed, 1 skipped** in 143 s.
- Shard 1: 158 passed, 1 skipped — 47 s.
- Shard 2: 195 passed — 52 s.
- Shard 3: 173 passed — 37 s.
- Sum 158+1+195+173 = 527 exactly matches the full suite; in CI the three
  shards run in parallel, so the long pole (~53 s) replaces the 143 s run.
- Frontend (vitest `--shard`, no file lists needed): shard 1 = 38 files /
  224 tests, shard 2 = 38 files / 275 tests; 224+275 = 499 matches the full
  suite, 38+38 = 76 files.

## Vitest worker pitfall

Bare `--maxWorkers=2` breaks vitest 2.1.9 (tinypool min/max conflict);
the shard command must use `--minWorkers=1 --maxWorkers=2`.

## Regenerating

```sh
cd backend
POSTGRES_HOST=... pytest --collect-only -q | grep '::' | cut -d: -f1 | sort | uniq -c
POSTGRES_HOST=... pytest -q --durations=0   # then re-run the greedy balance
```

Update the matrix `test_files` in `.github/workflows/ci.yml` (and this doc) in
the same commit. CI fails loudly if any shard collects zero tests, so a stale
list can never pass vacuously.
