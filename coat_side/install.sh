#!/usr/bin/env bash
# ./coat_side/install.sh [scripts] [program] [--uninstall] [--quiet]
set -euo pipefail
REPO="$(cd "$(dirname "$0")/.." && pwd)"
exec bash "$REPO/install.sh" --coat-only "" "$@"
