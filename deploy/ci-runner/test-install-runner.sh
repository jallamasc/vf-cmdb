#!/usr/bin/env bash
# Regression test for install-runner.sh: a function whose stdout is CAPTURED must not
# print diagnostics to stdout.
#
# Why this exists: `out="$(resolve_release)"` and `tok="$(fetch_registration_token)"`
# capture a function's stdout as data. When the log helper wrote to stdout, the captured
# "digest" became the text "using the sha256 supplied via RUNNER_SHA256..." — the installer
# then built a nonsense download URL and refused to run with an empty checksum. It failed
# safely, but it failed for a reason that looked like a network problem.
#
# Run:  bash deploy/ci-runner/test-install-runner.sh [path-to-install-runner.sh]
set -uo pipefail

INSTALLER="${1:-$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/install-runner.sh}"
[ -r "$INSTALLER" ] || { echo "FAIL cannot read $INSTALLER"; exit 1; }

# Everything up to the main flow is definitions + a no-argument option loop.
# shellcheck disable=SC2016  # the pattern is deliberately literal: we grep for the exact source text
CUT=$(grep -n 'if \[ -n "\$PINNED_VERSION" \]' "$INSTALLER" | head -1 | cut -d: -f1)
[ -n "$CUT" ] || { echo "FAIL could not locate the main flow in $INSTALLER"; exit 1; }
TMP=$(mktemp)
trap 'rm -f "$TMP"' EXIT
sed -n "1,$((CUT - 1))p" "$INSTALLER" > "$TMP"

cat >> "$TMP" <<'EOF'

# --- harness: stub the network, then assert what each captured call returns ----
api_get() { printf '%s' '{"tag_name":"v2.339.1"}'; }
DRY_RUN=0
PINNED_VERSION=""
rc=0

RUNNER_SHA256=deadbeefcafe
out="$(resolve_release)"
if [ "$out" = "v2.339.1
deadbeefcafe" ]; then
  echo "PASS | resolve_release stdout is exactly tag+digest"
else
  echo "FAIL | resolve_release stdout carries a log line: [$(printf '%s' "$out" | tr '\n' '|')]"
  rc=1
fi

RUNNER_REGISTRATION_TOKEN=abc123
tok="$(fetch_registration_token)"
if [ "$tok" = "abc123" ]; then
  echo "PASS | fetch_registration_token stdout is exactly the token (no log text)"
else
  echo "FAIL | fetch_registration_token stdout is polluted: [$tok]"
  rc=1
fi

stderr_diag=$( { RUNNER_SHA256=deadbeefcafe resolve_release >/dev/null; } 2>&1 | grep -c '^\[install-runner\]' )
if [ "$stderr_diag" -ge 1 ]; then
  echo "PASS | diagnostics are written to stderr ($stderr_diag line(s))"
else
  echo "FAIL | no diagnostics on stderr - logging regressed to stdout"
  rc=1
fi

[ "$rc" -eq 0 ] && echo "RESULT | stdout/stderr separation is intact" || echo "RESULT | separation is broken"
exit "$rc"
EOF

bash "$TMP"
