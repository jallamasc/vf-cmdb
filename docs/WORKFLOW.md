# vf-cmdb — how work is organised (Project → Ticket → Branch → Thread)

Virtualfactor IT CMDB · repo `github.com/jallamasc/vf-cmdb` · default branch `master` ·
local clone `~/Projects/vf-cmdb`. This file is the working contract for every agent
(Hermes, Codex, Claude Code, Kiro) and for the owner. Product facts and hard rules live in
the project's own documents — this file only says **how work is filed**.

## Read first (in this order)

1. `SESSION_STATE.md` — where we are now, open items.
2. `MEMORY_BANK.md` — architecture, data model, hard rules (Podman not Docker, no
   credentials in the DB, kebab-case API slugs / snake_case DB / camelCase frontend,
   audit changelog + auto-naming engine intact, multi-site by design).
3. `AGENT_ONBOARDING.md` — boot steps and the codebase index (`./cbindex setup|build|search`).
4. `.kiro/steering/{product,structure,tech,memory-protocol}.md` — Kiro steering.
5. `docs/adr/` — `ADR-001` (identifiers, administration, labeling — status: proposed,
   3 open questions), `ADR-002` (metadata-driven core — accepted 2026-12-18).
6. `.kiro/specs/` — feature specs (`requirements.md` / `design.md` / `tasks.md`); the
   pending/deferred registry is `.kiro/specs/backlog/tasks.md`.

> Path note: `AGENT_ONBOARDING.md` still names `/Volumes/development/vf-cmdb`; the live
> local clone is `~/Projects/vf-cmdb`.

## The schema

One feature packet flows through four layers; each layer has exactly one home.

| Layer | Home | Rule |
|---|---|---|
| **Project** | Hermes project `vf-cmdb` (primary folder = this repo) + Hermes kanban board `vf-cmdb` | Chats about vf-cmdb run with cwd inside this repo so they file under the project. Check: `hermes project show vf-cmdb` |
| **Ticket** | GitHub Issue `#N` on this repo | One issue per packet of work, opened **before** the branch. Labels: `type:feature` / `type:bug` / `type:chore` / `type:adr`; `area:backend` / `area:frontend` / `area:deploy` / `area:provisioning` / `area:ai` / `area:data-model`; `prio:high` / `prio:normal` / `prio:low`. Template: `.github/ISSUE_TEMPLATE/ticket.yml` |
| **Spec / ADR** | `.kiro/specs/<feature>/` · `docs/adr/ADR-NNN-*.md` | The ticket points at the spec/ADR; the spec is the narrative, the issue is the work packet. An accepted ADR is immutable — supersede it with a new ADR |
| **Branch** | `feature/<N>-<slug>`, `fix/<N>-<slug>`, `chore/<N>-<slug>` (N = issue number) | One branch per issue, cut from up-to-date `master`. Docs-only: `docs/adr-NNN-<slug>` or direct to `master`. Delete the branch after merge |
| **Worktree** | `.worktrees/<N>-<slug>` | Parallel agents get one worktree each (`hermes -w`, `/worktree new <N>-<slug>`, or `git worktree add`). Never two agents in the same checkout |
| **Thread** | Hermes session titled `vf-cmdb: #<N> <slug>` (docs: `vf-cmdb: adr-NNN <slug>`) | 1–3 threads per packet. Pin the live one (`hermes sessions pin <id>`). Hand off at topic change |

> **Practice note (2026-12-30).** The 27-PR delivery programme ran a packet as an expert **crew** —
> implementer(s) plus independent review lenses, all on the pinned cheap delegation tier — driven from
> **one orchestrating session** rather than as a thread per ticket. That is the rule above expressed as
> parallelism + autonomy + offload: same artefacts (issue → branch → worktree → PR → recorded
> triple-check sign-off → CI → squash-merge), one pair of eyes on the board instead of N transcripts to
> reconcile. Open a per-ticket thread when a packet needs a long-lived human dialogue (design spars,
> hardware access, an ADR debate) — not for mechanical delivery. Cost policy: see "Agent cost policy" above.


The backlog registry (deferred / won't-do / out-of-scope) stays in
`.kiro/specs/backlog/tasks.md`. When a deferred item is picked up, open a GitHub issue,
link the backlog line, and promote it to its own spec if it is more than a one-liner.

## Branch, commit, PR conventions

- Branch from `master`; open a PR with `.github/pull_request_template.md` and **`Closes #<N>`**
  in the body so the merge closes the issue. Squash merge, then delete the branch.
- Commits: `<type>(<scope>): <summary>` — types `feat|fix|chore|docs|refactor|test|ci`.
- Stale or abandoned branches are renamed `archive/<name>` on `origin` and their old remote
  ref deleted; never force-push shared branches.
- Dependabot PRs are the owner's call — do not merge or close them unless asked.
- Never commit secrets; `.env.example` documents config, `.env` stays local.

## Thread rules (Hermes)

- Open a thread **in** the repo: `cd ~/Projects/vf-cmdb && hermes`, or pull an old one onto
  the repo with `hermes --resume <id> --in ~/Projects/vf-cmdb`.
- `/title` immediately: `vf-cmdb: #<N> <slug>`; pin it if work continues past a day.
- One feature = one issue = one branch = 1–3 threads. No long-lived mega-thread per project.
- When the topic shifts or context passes ~50 %: write the result into the issue / spec /
  `SESSION_STATE.md`, then continue in a fresh thread. Do not try to "merge" transcripts.
- Before ending a session: update `SESSION_STATE.md` (and `MEMORY_BANK.md` if a rule
  changed), run `./cbindex build`, commit, push. Progress goes in an issue comment.

## Agent cost policy (crews)

A fan-out is billed per child **and per API call**, so the model tier and the brief shape decide the bill.
The full policy (measured numbers, escalation ladder, brief template) lives in the Hermes skill
`cost-tiered-crew-orchestration`; the rules that apply to every crew brief in this repo:

1. **One expensive seat only.** The orchestrator (the session talking to the owner) plans, writes the
   brief, resolves conflicts and merges. Every child — implementer *and* reviewer — runs on the pinned
   cheap delegation model (`z-ai/glm-5.3-flash` as of 2026-12-29; escalate a branch, not the fleet,
   when a gate fails twice).
2. **The gate is the contract.** Children run only the tests they touched plus the build; the full
   backend/frontend suites are run by **CI** on the PR (`.github/workflows/ci.yml`). A crew that runs
   the whole suite locally is wasting 3–5 minutes of tokens for evidence CI already produces.
3. **Brief shape beats model choice.** `GOAL / WORKTREE / DO (3–6 file-level steps) / DO NOT /
   GATE (exact commands) / BUDGET (~N tool calls, report ≤ 25 lines)`. A precise brief is what makes a
   cheap model reliable; a vague brief is what makes you pay for a retry.
4. **Point, don't re-read.** Name the one file (or paste the 10 lines) that matters — never "read
   README + MEMORY_BANK + the ADR + the spec" in every brief.
5. **One writer per branch, one retry max.** A second writer in the same worktree conflicts with the
   first; a second retry on the same tier costs the same to fail again. Escalate the branch a tier.
6. **Scouts are free.** Mechanical work (listing files, grepping, summarising a log, the goal judge)
   runs on local Ollama, not on paid tokens.
7. **Watch the relay.** `estimated_cost_usd` is `0.0`/`unknown` behind the relay; the provider's own
   running total (its 402 error) is the only real number. Probe a new model id with
   `hermes -z "Reply with exactly: OK" --model <id> --usage-file /tmp/probe.json` before a fan-out —
   a trivial child still costs ~18k input tokens of harness overhead.

## Where things live

`backend/` FastAPI + SQLAlchemy + Alembic · `frontend/` React + Vite + TanStack Query ·
`deploy/` Quadlet, scripts, Ansible, Proxmox/Hyper-V helpers · `ansible/` inventory and
playbooks · `docs/` operations and deployment manuals, `docs/adr/`, `docs/recovery/` ·
`.kiro/specs/` feature specs · `.kiro/steering/` steering · `tools/codebase_index/` +
`./cbindex` semantic index.
