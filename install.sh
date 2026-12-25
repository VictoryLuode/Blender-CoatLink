#!/usr/bin/env bash
# ./install.sh [--uninstall] [--blender-only|--coat-only] [addons] [scripts] [program]
set -euo pipefail
REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
source "$REPO/tests/find_tools.sh"
mode=both
args=()
options=()
for arg in "$@"; do
    case "$arg" in
        --blender-only|--coat-only)
            [ "$mode" = both ] || { echo "choose one target" >&2; exit 2; }
            mode="$arg" ;;
        --uninstall|--quiet) options+=("$arg") ;;
        --*) echo "unknown option $arg" >&2; exit 2 ;;
        *) args+=("$arg") ;;
    esac
done
[ "${#args[@]}" -le 3 ] || { echo "too many paths" >&2; exit 2; }
python_bin="${COATLINK_PYTHON:-$(find_coat_python || command -v python3 || command -v python || true)}"
[ -n "$python_bin" ] || { echo "Start 3D-Coat once or specify COATLINK_PYTHON" >&2; exit 1; }
if [ "$mode" != --coat-only ]; then
    addons="${args[0]:-$(find_blender_addons || true)}"
    [ -n "$addons" ] || { echo "Pass the Blender addons directory as argument 1" >&2; exit 1; }
    options+=(--addons "$(native_path "$addons")")
fi
if [ "$mode" = --blender-only ]; then
    options+=(--blender-only)
else
    scripts="${args[1]:-${COAT_SCRIPTS_DIR:-}}"
    [ -z "$scripts" ] || options+=(--scripts "$(native_path "$scripts")")
    [ -z "${args[2]:-}" ] || options+=(--coat "$(native_path "${args[2]}")")
fi
exec "$python_bin" "$(native_path "$REPO/coat_side/CoatLinkInstall.py")" ${options[@]+"${options[@]}"}
