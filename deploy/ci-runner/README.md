# Self-hosted GitHub Actions runner (vf-cmdb)

Opt-in runner for the repo's CI. When it is registered, jobs can be routed to
your own Ubuntu host (native or WSL2) instead of GitHub's hosted queue, so a
hosted-queue outage no longer leaves every job `queued`.

## How CI uses it (opt-in, non-breaking)

The default stays `ubuntu-latest` — nothing changes until you opt in. In
`.github/workflows/ci.yml` every job runs on:

```yaml
runs-on: ${{ vars.CI_RUNNER_LABEL || 'ubuntu-latest' }}
```

To route CI to this runner, set **one repository variable**:

> Settings → Secrets and variables → Actions → **Variables** tab → New repository variable
>
> | Name | Value |
> |---|---|
> | `CI_RUNNER_LABEL` | `vf-cmdb` |

Set it back to nothing / delete it (or clear the field) to fall back to
hosted runners. No workflow edit needed either way.

## Prerequisites

On the target Ubuntu machine (native or WSL2):

- Tools: `curl`, `tar`, `git`, `node` (Node 22 matches the CI setup), `python3`.
  `./install-runner.sh` checks these and tells you exactly which apt package to
  install; pass `--install-deps` and it will apt-install them for you.
- Disk: ~1.5 GB for the runner plus workspace churn (see caveats).
- Docker **is required for the backend job** — it runs Postgres as a GitHub
  Actions [job service container](https://docs.github.com/en/actions/using-containerized-services/about-service-containers),
  and job services only work when Docker is installed on the runner machine.
  Install Docker Engine and make sure the runner user is in the `docker` group.
- `GITHUB_TOKEN` (or `GH_TOKEN`) in the environment of the shell that runs the
  script: a fine-grained PAT with **Administration: read/write** on
  `jallamasc/vf-cmdb`, used only to fetch a fresh registration token at run
  time. Never hardcode it, never commit it.

## The two commands

1. Dry-run (prints every action; registers nothing):

   ```bash
   ./install-runner.sh --dry-run
   ```

2. Install for real:

   ```bash
   GITHUB_TOKEN=ghp_xxx ./install-runner.sh
   ```

Options: `--repo OWNER/NAME` (defaults to the git remote of the directory you
run from), `--name NAME` (defaults to hostname), `--dir DIR` (defaults to
`~/actions-runner/vf-cmdb`), `--version X.Y.Z` to pin a runner release.

Then opt in CI by setting `CI_RUNNER_LABEL=vf-cmdb` (above) and check
Settings → Actions → Runners shows the runner as **Idle**.

## Removing the runner

```bash
./install-runner.sh --uninstall
```

Stops/removes the systemd service (if installed), unregisters via the API
(needs `GITHUB_TOKEN` again), and deletes `~/actions-runner/vf-cmdb`.

## Rotating the token

Registration tokens expire after 1 hour and are only used at registration
time — there is nothing to store. To rotate:

- re-running the installer with a new `GITHUB_TOKEN` is the intended path;
  `--replace` makes re-registration safe against an existing runner of the
  same name.
- To invalidate all existing registration tokens: Settings → Actions →
  Runners → ⋯ → *Rotate registration token*. To revoke the PAT itself:
  Settings → Developer settings → Fine-grained personal access tokens.
- If the PAT leaks, revoke it immediately and re-register the runner with a
  new one; the runner's own credentials live in
  `~/actions-runner/vf-cmdb/.credentials` (chmod 0700/0600) and are rotated
  automatically by the runner.

## WSL2 specifics

The script detects systemd at runtime:

- **systemd active** (native Ubuntu, or WSL2 with systemd enabled): it installs
  and starts the service via `sudo ./svc.sh install <user> && sudo ./svc.sh start`.
- **systemd not active** (WSL2 default): it refuses to pretend it installed a
  service. It prints the exact `/etc/wsl.conf` lines to enable systemd:

  ```ini
  [boot]
  systemd=true
  ```

  …plus `wsl --shutdown` from PowerShell, and offers the documented fallbacks
  for keeping the runner alive meanwhile (`tmux` or `nohup`).

## Honest caveats

- **A self-hosted runner executes repository code on your host.** Every PR
  that opens against the repo (including from forks, if you enable fork PRs on
  this runner) can run arbitrary shell on the machine. This laptop also holds
  your WSL2 user data, dotfiles, SSH keys and any credentials in the
  environment. GitHub marks self-hosted runners as unsafe for public-repo
  fork PRs for exactly this reason. This repo is private and single-user,
  which limits exposure, but treat the runner as granting the repo full
  control of that host. Prefer a dedicated user account and, if you want
  belt-and-braces, run the runner inside a dedicated WSL distro rather than
  your daily-driver one.
- **Cache & logs**: `~/actions-runner/vf-cmdb/_diag` (diagnostics, up to 20
  `.log` files), `_work` (per-job checkouts), and systemd journal output
  (`journalctl -u github-actions-runner-<user>`) when run as a service.
- **Disk growth**: `_work` accumulates checkouts, node_modules and pip caches
  across runs and is only pruned per-job at run end — long-lived runners grow.
  The CI suites install frontend `npm ci` (~hundreds of MB) and backend pip
  deps per run. Budget a few GB and check `du -sh ~/actions-runner/vf-cmdb/_work`
  occasionally; deleting stale `_work/<n>` directories is safe.
- **Runner version**: the installer installs the latest release; it does not
  auto-update afterwards. GitHub nag-updates it on job start, but re-run the
  installer occasionally to refresh.
- **Postgres service container**: the backend suite needs Docker on the
  runner host (see Prerequisites). If Docker is missing, backend jobs fail
  there while frontend jobs still succeed — set `CI_RUNNER_LABEL` back to
  hosted until Docker is installed.
- **No automatic fallback**: while `CI_RUNNER_LABEL=vf-cmdb`, jobs queue on
  your laptop even if it is asleep — and they queue *only* there; nothing
  automatically falls back to hosted runners. When the laptop is off, clear
  the variable.
