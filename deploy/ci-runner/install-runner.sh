#!/usr/bin/env bash
#
# install-runner.sh — install a self-hosted GitHub Actions runner for vf-cmdb.
#
# Targets Ubuntu (native or WSL2). Unprivileged by design: the only sudo use
# is installing the systemd service unit, and even that is skipped when
# systemd is not running (the common WSL2 default without systemd enabled).
#
# Usage:
#   ./install-runner.sh [--repo OWNER/REPO] [--name NAME] [--dir DIR]
#                       [--install-deps] [--dry-run] [--uninstall]
#
# Environment:
#   RUNNER_REGISTRATION_TOKEN — a short-lived (~1h, single-use) registration
#   token minted with `gh api -X POST /repos/OWNER/REPO/actions/runners/registration-token`
#   RUNNER_SHA256 — optional: the expected sha256 of the runner tarball, for hosts
#   that cannot rely on the release API (an exhausted unauthenticated rate limit
#   returns an empty body). The archive is still verified against it.
#   or
#   GITHUB_TOKEN (or GH_TOKEN) — a PAT or GitHub App token with
#   repo/administration scope, supplied by the CALLER in the environment.
#   It is used only to POST for a registration token at run time and is never
#   printed, echoed, or written to disk by this script. Do NOT commit it.
#
# Idempotent: safe to re-run. Re-registration uses `--replace` so a runner
# with the same name is taken offline and replaced rather than duplicated.
#
set -euo pipefail

# ---------------------------------------------------------------------------
# Defaults & flags
# ---------------------------------------------------------------------------
REPO="${GITHUB_REPOSITORY:-}"          # owner/name; --repo or git remote override
RUNNER_NAME="$(hostname 2>/dev/null || echo vf-cmdb-runner)"
RUNNER_DIR="${RUNNER_DIR:-$HOME/actions-runner/vf-cmdb}"
INSTALL_DEPS=0
DRY_RUN=0
UNINSTALL=0
PINNED_VERSION=""                      # e.g. 2.339.1 (without the leading v)

usage() {
  sed -n '2,22p' "$0" | sed 's/^# \{0,1\}//'
  exit 0
}

while [ $# -gt 0 ]; do
  case "$1" in
    --repo)         REPO="$2"; shift 2 ;;
    --name)         RUNNER_NAME="$2"; shift 2 ;;
    --dir)          RUNNER_DIR="$2"; shift 2 ;;
    --version)      PINNED_VERSION="$2"; shift 2 ;;
    --install-deps) INSTALL_DEPS=1; shift ;;
    --dry-run)      DRY_RUN=1; shift ;;
    --uninstall)    UNINSTALL=1; shift ;;
    -h|--help)      usage ;;
    *) echo "unknown flag: $1 (see --help)" >&2; exit 2 ;;
  esac
done

# Diagnostics go to STDERR, never stdout: several callers capture a function's stdout
# (`out="$(resolve_release)"`, `token="$(fetch_registration_token)"`), and a log line
# printed to stdout lands *inside* the captured value — which silently corrupts a
# checksum or a token instead of failing loudly. stdout is for data only.
log()  { printf '[install-runner] %s\n' "$*" >&2; }
warn() { printf '[install-runner] WARNING: %s\n' "$*" >&2; }
die()  { printf '[install-runner] ERROR: %s\n' "$*" >&2; exit 1; }

# Every privileged/network side effect goes through run_cmd so --dry-run
# prints the exact action instead of executing it.
run_cmd() {
  if [ "$DRY_RUN" -eq 1 ]; then
    log "DRY-RUN would run: $*"
  else
    log "running: $*"
    "$@"
  fi
}

# ---------------------------------------------------------------------------
# Repo slug: --repo > GITHUB_REPOSITORY > git remote of the current directory
# ---------------------------------------------------------------------------
if [ -z "$REPO" ]; then
  if command -v git >/dev/null 2>&1 && git rev-parse --is-inside-work-tree >/dev/null 2>&1; then
    remote_url="$(git remote get-url origin 2>/dev/null || true)"
    REPO="$(printf '%s' "$remote_url" | sed -E 's#^(https://github\.com/|git@github\.com:)##; s#\.git$##' || true)"
  fi
fi
if [ -z "$REPO" ] || [ "$(printf '%s' "$REPO" | awk -F/ '{print NF}')" -ne 2 ]; then
  die "cannot determine target repository. Pass --repo OWNER/REPO, set GITHUB_REPOSITORY, or run from inside the repo clone (got: '${REPO:-nothing}')."
fi
log "target repository: $REPO"

# ---------------------------------------------------------------------------
# Uninstall path
# ---------------------------------------------------------------------------
uninstall_runner() {
  log "uninstalling runner in $RUNNER_DIR"
  if [ -f "$RUNNER_DIR/svc.sh" ] && command -v systemctl >/dev/null 2>&1 && [ -d /run/systemd/system ]; then
    run_cmd sudo "$RUNNER_DIR/svc.sh" stop
    run_cmd sudo "$RUNNER_DIR/svc.sh" uninstall
  elif [ "$DRY_RUN" -eq 1 ] && [ -f "$RUNNER_DIR/svc.sh" ]; then
    log "DRY-RUN would stop/remove the systemd service (if systemd is running)"
  fi
  if [ -f "$RUNNER_DIR/config.sh" ]; then
    if [ "$DRY_RUN" -eq 1 ]; then
      log "DRY-RUN would run: $RUNNER_DIR/config.sh remove --token <registration-token>"
    else
      log "removing runner registration"
      token="$(fetch_registration_token)" || die "could not fetch registration token to unregister; remove manually via GitHub UI → Settings → Actions → Runners"
      (cd "$RUNNER_DIR" && ./config.sh remove --token "$token")
    fi
  fi
  run_cmd rm -rf "$RUNNER_DIR"
  log "uninstall complete. The runner entry disappears from the repo's runner list once GitHub marks it offline."
  [ "$DRY_RUN" -eq 1 ] && exit 0 || exit 0
}

[ "$UNINSTALL" -eq 1 ] && uninstall_runner

# ---------------------------------------------------------------------------
# Prerequisites — clear per-package message; --install-deps apt-installs
# ---------------------------------------------------------------------------
REQUIRED_BINS=(curl tar git node python3 sha256sum)
# binary name -> apt package name where they differ
PKG_OF() {
  case "$1" in
    sha256sum) echo coreutils ;;
    node)      echo nodejs ;;
    *)         echo "$1" ;;
  esac
}
MISSING=()
for bin in "${REQUIRED_BINS[@]}"; do
  command -v "$bin" >/dev/null 2>&1 || MISSING+=("$bin")
done

if [ "${#MISSING[@]}" -gt 0 ]; then
  msg="missing required tools: ${MISSING[*]}"
  apt_pkgs=()
  for bin in "${MISSING[@]}"; do apt_pkgs+=("$(PKG_OF "$bin")"); done
  if [ "$INSTALL_DEPS" -eq 1 ]; then
    warn "$msg — attempting apt install (sudo required)"
    run_cmd sudo apt-get update
    run_cmd sudo apt-get install -y "${apt_pkgs[@]}"
    for bin in "${MISSING[@]}"; do
      command -v "$bin" >/dev/null 2>&1 || die "$bin still missing after apt install"
    done
    log "all missing tools installed"
  else
    die "$msg
  Install with:  sudo apt-get install -y ${apt_pkgs[*]}
  or re-run with --install-deps to let this script apt-install them."
  fi
fi

SYSTEMD_ACTIVE=0
if command -v systemctl >/dev/null 2>&1 && [ -d /run/systemd/system ]; then
  SYSTEMD_ACTIVE=1
fi

# Extract the published sha256 digest of one release asset from release JSON
asset_digest() {
  python3 -c '
import json, sys
rel = json.loads(sys.argv[1])
asset = sys.argv[2]
for a in rel.get("assets", []):
    if a.get("name") == asset:
        d = a.get("digest", "")
        print(d[len("sha256:"):] if d.startswith("sha256:") else d)
        break
' "$1" "$2"
}

# ---------------------------------------------------------------------------
# Registration token — two ways in, both avoiding a long-lived PAT on the host:
#   1. RUNNER_REGISTRATION_TOKEN=<token> (or --reg-token) — a short-lived token
#      (valid ~1h, single use) minted by whoever runs this. Preferred when the
#      host is not fully trusted with the caller's PAT.
#   2. GITHUB_TOKEN / GH_TOKEN — a PAT or App token this script exchanges for a
#      fresh registration token here.
# Never hardcode a token; never write one to disk; never print one.
# ---------------------------------------------------------------------------
fetch_registration_token() {
  if [ -n "${RUNNER_REGISTRATION_TOKEN:-}" ]; then
    log "using the registration token supplied via RUNNER_REGISTRATION_TOKEN (expires in ~1h)"
    printf '%s' "$RUNNER_REGISTRATION_TOKEN"
    return 0
  fi
  : "${GITHUB_TOKEN:=${GH_TOKEN:-}}"
  [ -n "${GITHUB_TOKEN:-}" ] || die "set RUNNER_REGISTRATION_TOKEN=<short-lived token>, or GITHUB_TOKEN (or GH_TOKEN) — the caller supplies it; this script never stores it. Create a fine-grained PAT with 'Administration: read/write' on $REPO."
  resp="$(curl -sS -X POST \
    -H "Authorization: Bearer ${GITHUB_TOKEN}" \
    -H "Accept: application/vnd.github+json" \
    "https://api.github.com/repos/${REPO}/actions/runners/registration-token")"
  token="$(printf '%s' "$resp" | python3 -c 'import json,sys; print(json.load(sys.stdin).get("token",""))')"
  [ -n "$token" ] || die "could not obtain a registration token. API said: ${resp}"
  printf '%s' "$token"
}

# ---------------------------------------------------------------------------
# GitHub API GET, authenticated when a token is available. The unauthenticated
# limit is 60 requests/hour per IP, and a lab host behind a shared NAT can hit it
# — which shows up as an empty body and, before this, an empty digest.
# ---------------------------------------------------------------------------
api_get() {
  if [ -n "${GITHUB_TOKEN:-}" ]; then
    curl -sS -H "Authorization: Bearer ${GITHUB_TOKEN}" -H "Accept: application/vnd.github+json" "$1"
  else
    curl -sS -H "Accept: application/vnd.github+json" "$1"
  fi
}

# ---------------------------------------------------------------------------
# Resolve the latest release + published SHA-256 digest for linux x64.
# Sets TAG and DIGEST as globals ON PURPOSE and prints nothing: the caller used to do
# `out="$(resolve_release)"` and then split two lines out of it with
# `IFS=$'\n' read -r tag digest <<<"$out"` — but `read` stops at the first newline, so
# `digest` was always empty and any log line on stdout became the "version". A function
# whose caller must not capture its stdout cannot be corrupted by logging at all.
# ---------------------------------------------------------------------------
resolve_release() {
  local rel_json tag ver asset
  rel_json="$(api_get https://api.github.com/repos/actions/runner/releases/latest)"
  tag="$(printf '%s' "$rel_json" | python3 -c 'import json,sys; print(json.load(sys.stdin)["tag_name"])' 2>/dev/null || true)"
  [ -n "$tag" ] || die "could not resolve the latest actions/runner release (API said: $(printf '%s' "$rel_json" | head -c 200))"
  ver="${tag#v}"
  asset="actions-runner-linux-x64-${ver}.tar.gz"
  if [ -n "${RUNNER_SHA256:-}" ]; then
    DIGEST="$RUNNER_SHA256"
    log "using the sha256 supplied via RUNNER_SHA256 (still verified, just resolved elsewhere)"
  else
    DIGEST="$(asset_digest "$rel_json" "$asset")"
    [ -n "$DIGEST" ] || die "no published digest found for $asset. The release API returns one normally; an empty answer usually means the unauthenticated rate limit (60/hour) was hit. Supply RUNNER_SHA256=<sha256 from the release asset> or set GITHUB_TOKEN and re-run — this script will not download unverified."
  fi
  TAG="$tag"
}

if [ -n "$PINNED_VERSION" ]; then
  ver="$PINNED_VERSION"
  tag="v${ver#v}"
  asset="actions-runner-linux-x64-${ver#v}.tar.gz"
  # For a pinned version we still verify: fetch that release's asset digest.
  rel_json="$(api_get "https://api.github.com/repos/actions/runner/releases/tags/${tag}")"
  if [ -n "${RUNNER_SHA256:-}" ]; then
    digest="$RUNNER_SHA256"
  else
    digest="$(asset_digest "$rel_json" "$asset")"
    [ -n "$digest" ] || die "no published digest for $asset in release $tag (supply RUNNER_SHA256=<sha256>, or set GITHUB_TOKEN and re-run)"
  fi
else
  if [ "$DRY_RUN" -eq 1 ]; then
    # Dry-run needs no network: describe what would happen with placeholders.
    log "DRY-RUN would GET https://api.github.com/repos/actions/runner/releases/latest"
    tag="<latest-tag>"; asset="actions-runner-linux-x64-<version>.tar.gz"; digest="<published-sha256>"
  else
    resolve_release          # sets TAG/DIGEST; nothing on stdout to capture or corrupt
    tag="$TAG"
    digest="$DIGEST"
    ver="${tag#v}"
    asset="actions-runner-linux-x64-${ver}.tar.gz"
  fi
fi

[ -n "${digest:-}" ] || die "internal error: no sha256 was resolved (tag='${tag:-}', digest='${digest:-}') — refusing to download unverified"
[ -n "${tag:-}" ] || die "internal error: no runner tag was resolved"

download_url="https://github.com/actions/runner/releases/download/${tag}/${asset}"
log "runner version: $tag  asset: $asset"
log "download URL:   $download_url"
log "expected sha256: $digest"

# ---------------------------------------------------------------------------
# Download, verify, unpack
# ---------------------------------------------------------------------------
tmpdir="${TMPDIR:-/tmp}/install-runner.$$"
archive="$tmpdir/$asset"

run_cmd mkdir -p "$tmpdir" "$RUNNER_DIR"
if [ "$DRY_RUN" -eq 1 ]; then
  log "DRY-RUN would download: curl -fSL -o $archive $download_url"
  log "DRY-RUN would verify:   sha256sum -c  (expected $digest)"
  log "DRY-RUN would unpack:   tar xzf $archive -C $RUNNER_DIR"
else
  [ -n "$digest" ] || die "no sha256 to verify against — refusing to install the runner unverified"
  curl -fSL --retry 3 -o "$archive" "$download_url"
  printf '%s  %s\n' "$digest" "$archive" | sha256sum -c - || die "SHA-256 mismatch for $asset — do not install a tampered archive"
  log "checksum verified OK"
  tar xzf "$archive" -C "$RUNNER_DIR"
fi

# ---------------------------------------------------------------------------
# Register: idempotent thanks to --replace (same name ⇒ old runner replaced)
# ---------------------------------------------------------------------------
if [ "$DRY_RUN" -eq 1 ]; then
  log "DRY-RUN would POST $REPO/actions/runners/registration-token using \$GITHUB_TOKEN (token never printed)"
  run_cmd "$RUNNER_DIR/config.sh" --url "https://github.com/$REPO" --token '<fresh-registration-token>' \
    --name "$RUNNER_NAME" --labels "self-hosted,linux,x64,vf-cmdb" --replace --unattended
else
  token="$(fetch_registration_token)"
  log "registering runner '$RUNNER_NAME' with labels self-hosted,linux,x64,vf-cmdb (--replace: safe to re-run)"
  (cd "$RUNNER_DIR" && ./config.sh \
    --url "https://github.com/$REPO" \
    --token "$token" \
    --name "$RUNNER_NAME" \
    --labels "self-hosted,linux,x64,vf-cmdb" \
    --replace \
    --unattended)
fi

# ---------------------------------------------------------------------------
# Service installation: systemd if present, else honest WSL2 fallback
# ---------------------------------------------------------------------------
if [ "$SYSTEMD_ACTIVE" -eq 1 ]; then
  log "systemd detected — installing as a system service (sudo: writes /etc/systemd/system)"
  run_cmd bash -c "cd '$RUNNER_DIR' && sudo ./svc.sh install '$(id -un)' && sudo ./svc.sh start"
  log "service installed and started: the systemd unit is named by svc.sh (actions.runner.<owner>-<repo>.<name>.service) - 'systemctl status actions.runner.*' shows it"
else
  warn "systemd is NOT running — common under default WSL2. Not pretending it is a service."
  cat <<'WSLEOF'
WSL2: enable systemd by adding exactly these lines to /etc/wsl.conf:
  [boot]
  systemd=true
then from PowerShell run:  wsl --shutdown   (and reopen your WSL session)
and re-run this script — it will then install the systemd service.

Until then, keep the runner alive with one of these documented fallbacks:
  tmux:   tmux new-session -d -s gh-runner "cd ~/actions-runner/vf-cmdb && ./run.sh"
          reattach with: tmux attach -t gh-runner
  nohup:  nohup ~/actions-runner/vf-cmdb/run.sh > ~/actions-runner/vf-cmdb/nohup.log 2>&1 &
WSLEOF
  if [ "$DRY_RUN" -eq 1 ]; then
    log "DRY-RUN would suggest: tmux new-session -d -s gh-runner \"cd $RUNNER_DIR && ./run.sh\""
  fi
fi

log "done. Verify in GitHub → $REPO → Settings → Actions → Runners → the runner should be Idle."
