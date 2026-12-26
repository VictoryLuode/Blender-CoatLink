#!/usr/bin/env bash
# Live round trip against the real, running 3D-Coat.
#
#   tests/live_roundtrip.sh [timeout-seconds] [path/to/blender.exe] [--origin]
#
# Uses the REAL user script folder (this checkout has to be installed there, on both
# sides) and the REAL exchange folder, and never writes user preferences.  The exchange
# is the one the add-on itself detects; COATLINK_EXCHANGE overrides it.
#
# Exit status: 0 passed, 1 failed or timed out, 2 not started.  Only a 0 is evidence.

set -euo pipefail

TIMEOUT=""
BLENDER_ARG=""
EXTRA=()
for arg in "$@"; do
    case "$arg" in
        --origin) EXTRA+=(--origin) ;;
        --*) echo "unknown option $arg" >&2; exit 2 ;;
        *)  if [ -z "$TIMEOUT" ]; then TIMEOUT="$arg"
            elif [ -z "$BLENDER_ARG" ]; then BLENDER_ARG="$arg"
            fi ;;
    esac
done
TIMEOUT="${TIMEOUT:-900}"
REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
# shellcheck source=tests/find_tools.sh
source "$REPO/tests/find_tools.sh"
BLENDER="${BLENDER_ARG:-$(find_blender || true)}"
if [ -z "$BLENDER" ]; then
    echo "no Blender found - pass one: live_roundtrip.sh <timeout> /path/to/blender.exe" >&2
    exit 2
fi
if [ -n "${COATLINK_EXCHANGE:-}" ]; then
    EXTRA+=(--exchange "$(native_path "$COATLINK_EXCHANGE")")
fi
REPORT="$(native_path "$(mktemp -d "${LOCALAPPDATA:-/tmp}/coatlink_live.XXXXXX")")/report.json"

echo "blender : $BLENDER"
echo "timeout : ${TIMEOUT}s"
echo

status=0
"$BLENDER" --background --factory-startup --python-exit-code 1 \
    --python "$(native_path "$REPO")/tests/live_roundtrip.py" -- \
    --timeout "$TIMEOUT" --report "$REPORT" ${EXTRA[@]+"${EXTRA[@]}"} || status=$?

echo
echo "report: $REPORT"
# Require agreement between the host exit and the fresh report. Some Blender
# builds mask the script's exit code or return zero before it has run.
if [ ! -f "$REPORT" ]; then exit 1; fi
if grep -Eq '^[[:space:]]*"exit": 2[[:space:]]*$' "$REPORT"; then exit 2; fi
if [ "$status" -eq 0 ] && grep -Eq '^[[:space:]]*"exit": 0[[:space:]]*$' "$REPORT"; then
    exit 0
fi
exit 1
