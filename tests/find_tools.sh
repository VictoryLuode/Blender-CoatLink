#!/usr/bin/env bash
# Locate the tools this project drives.  Sourced by the scripts, not run.
#
#   source tests/find_tools.sh
#   BLENDER="$(find_blender)"
#
# Every function honours its explicit override first (BLENDER, BLENDER_ADDON_DIR,
# COAT_PYTHON, COAT_DIR, COAT_SCRIPTS_DIR), then searches the usual locations and
# returns the newest match.  Nothing here assumes a user name or a drive letter.
#
# Globs go through nullglob arrays on purpose: `compgen -G` returns only the
# first match under MSYS, which silently picks the wrong build.

# the filesystem a path lives on: ntfs for a local disk, smbfs for a mapped share
fs_type_of() {
    local drive
    drive="$(df -P "$1" 2>/dev/null | tail -1 | awk '{print $1}')"
    case "$drive" in
        [A-Za-z]:) mount 2>/dev/null | awk -v d="$drive" '$1 == d { print $5; exit }' ;;
        *) printf '%s\n' "" ;;
    esac
}

native_path() {
    if command -v cygpath >/dev/null 2>&1; then
        cygpath -m "$1"
    else
        printf '%s\n' "$1"
    fi
}

# Include extensions and Documents. Redirecting Blender scripts alone is insufficient.
isolate_profile() {
    local root
    root="$(native_path "$1")" || return 1
    mkdir -p "$root/home/Documents" "$root/extensions" "$root/config" "$root/scripts/addons" || return 1
    unset COAT_FILES_PATH COATLINK_PREFS
    export HOME="$root/home" USERPROFILE="$root/home" COATLINK_DOCS="$root/home/Documents"
    export BLENDER_USER_RESOURCES="$root/resources" BLENDER_USER_EXTENSIONS="$root/extensions"
    export BLENDER_USER_CONFIG="$root/config" BLENDER_USER_SCRIPTS="$root/scripts"
    export PYTHONUTF8=1 PYTHONDONTWRITEBYTECODE=1
}

# newest Blender executable
find_blender() {
    if [ -n "${BLENDER:-}" ] && [ -f "$BLENDER" ]; then
        printf '%s\n' "$BLENDER"
        return 0
    fi
    local had_nullglob=0
    if shopt -q nullglob; then had_nullglob=1; fi
    shopt -s nullglob

    if [[ "$(uname -s)" == Darwin ]]; then
        local -a apps=( /Applications/Blender*.app/Contents/MacOS/Blender
                        "$HOME"/Applications/Blender*.app/Contents/MacOS/Blender )
        if [ "$had_nullglob" -eq 0 ]; then shopt -u nullglob; fi
        local binary
        for binary in ${apps[@]+"${apps[@]}"}; do
            if [ -x "$binary" ]; then printf '%s\n' "$binary"; return 0; fi
        done
        return 1
    fi
    local -a all=()
    local drive

    # a normal installer
    all+=( "${PROGRAMFILES:-/c/Program Files}/Blender Foundation"/Blender*/blender.exe )
    all+=( "${LOCALAPPDATA:-$HOME/AppData/Local}/Programs/Blender Foundation"/Blender*/blender.exe )
    all+=( "$HOME"/AppData/Local/Programs/Blender*/*/blender.exe )
    all+=( "/c/Program Files/Blender Foundation"/Blender*/*/blender.exe )
    all+=( "/d/Program Files/Blender Foundation"/Blender*/*/blender.exe )

    # Blender Launcher keeps its build library under Scoop's persist folder
    for drive in /c /d /e /f /g /h; do
        [ -d "$drive" ] || continue
        all+=( $drive/Scoop/persist/blender-launcher/BlenderBuilds/*/*/blender.exe )
        all+=( $drive/Scoop/apps/blender-launcher/current/BlenderBuilds/*/*/blender.exe )
    done

    # a build folder of its own, wherever the documents tree currently lives:
    # that tree gets reorganised from time to time, so walk the drives instead of
    # assuming one layout
    all+=( "$HOME"/BlenderBuilds/*/*/blender.exe )
    all+=( "$HOME"/Documents/Blender/BlenderBuilds/*/*/blender.exe )
    for drive in /c /d /e /f /g /h; do
        [ -d "$drive" ] || continue
        all+=( $drive/home/Documents/Blender/BlenderBuilds/*/*/blender.exe )
        all+=( $drive/Documents/Blender/BlenderBuilds/*/*/blender.exe )
    done

    if [ "$had_nullglob" -eq 0 ]; then shopt -u nullglob; fi
    if [ ${#all[@]} -eq 0 ]; then return 1; fi

    # A build on a mapped network drive cannot be started here at all - Windows
    # fails with "side-by-side configuration is incorrect" - so when both kinds
    # are present, the local ones win.
    local -a local=()
    local candidate
    for candidate in "${all[@]}"; do
        case "$(fs_type_of "$candidate")" in
            smbfs|nfs|cifs|net) continue ;;
        esac
        local+=( "$candidate" )
    done
    if [ ${#local[@]} -gt 0 ]; then
        all=( "${local[@]}" )
    fi

    printf '%s\n' "${all[@]}" | sort -V | tail -1
}

# newest Blender user "scripts/addons" folder - where an add-on gets installed
find_blender_addons() {
    if [ -n "${BLENDER_ADDON_DIR:-}" ]; then
        printf '%s\n' "$BLENDER_ADDON_DIR"
        return 0
    fi
    local had_nullglob=0
    if shopt -q nullglob; then had_nullglob=1; fi
    shopt -s nullglob
    local root version dir mac=0
    if [[ "$(uname -s)" == Darwin ]]; then
        mac=1
        root="${BLENDER_CONFIG_DIR:-$HOME/Library/Application Support/Blender}"
    else
        root="${BLENDER_CONFIG_DIR:-${APPDATA:-$HOME/AppData/Roaming}/Blender Foundation/Blender}"
    fi
    # All leaves are called "addons". Compare the actual numeric versions.
    version="$(for dir in "$root"/*; do
        [ -d "$dir" ] || continue
        # Before a user's first add-on install only the profile's config folder may exist.
        [ "$mac" = 1 ] || [ -d "$dir/config" ] || [ -d "$dir/scripts/addons" ] || continue
        printf '%s\n' "${dir##*/}"
    done | awk '/^[0-9]+\.[0-9]+(\.[0-9]+)?$/' | sort -t. -k1,1n -k2,2n -k3,3n | tail -1)"
    if [ "$had_nullglob" -eq 0 ]; then shopt -u nullglob; fi
    [ -n "$version" ] || return 1
    printf '%s\n' "$root/$version/scripts/addons"
}

# 3D-Coat's own bundled Python, which the 3D-Coat side tests run on
find_coat_python() {
    if [ -n "${COAT_PYTHON:-}" ] && [ -f "$COAT_PYTHON" ]; then
        printf '%s\n' "$COAT_PYTHON"
        return 0
    fi
    local had_nullglob=0
    if shopt -q nullglob; then had_nullglob=1; fi
    shopt -s nullglob
    local documents="${COATLINK_DOCS:-}" base
    if [ -z "$documents" ] && [[ "$(uname -s)" != Darwin ]] && command -v powershell.exe >/dev/null 2>&1; then
        documents="$(powershell.exe -NoProfile -NonInteractive -Command \
            '[Console]::OutputEncoding=[Text.UTF8Encoding]::new($false); [Environment]::GetFolderPath("MyDocuments")' \
            2>/dev/null | tr -d '\r' || true)"
    fi
    local -a group=()
    if [ -n "${COAT_FILES_PATH:-}" ]; then
        group=( "$COAT_FILES_PATH"/python-*/python.exe "$COAT_FILES_PATH"/python-*/bin/python3 )
    fi
    local -a bases=("$documents")
    if [[ "$(uname -s)" == Darwin ]]; then bases+=("$HOME"); fi
    bases+=("$HOME/Documents")
    local drive
    for drive in "${OneDrive:-$HOME/OneDrive}" "${OneDriveCommercial:-}" "${OneDriveConsumer:-}"; do
        if [ -n "$drive" ]; then bases+=("$drive/Documents" "$drive"); fi
    done
    for base in "${bases[@]}"; do
        if [ "${#group[@]}" -gt 0 ]; then break; fi
        [ -n "$base" ] && [ -d "$base" ] || continue
        group=( "$base"/3DCoat*/python-*/python.exe "$base"/3DCoat*/python-*/bin/python3
                "$base"/3D-Coat*/python-*/python.exe "$base"/3D-Coat*/python-*/bin/python3 )
    done
    if [ "$had_nullglob" -eq 0 ]; then shopt -u nullglob; fi
    if [ "${#group[@]}" -eq 0 ]; then return 1; fi
    # Use numeric fields rather than GNU version sort, which isn't universal on macOS.
    printf '%s\n' "${group[@]}" | awk -F/ '{
        app=$(NF-2); py=$(NF-1);
        if (py=="bin") {app=$(NF-3); py=$(NF-2)}
        app=tolower(app); sub(/^3d-?coat-?/, "", app); sub(/^python-/, "", py);
        split(py, v, "."); print app+0, v[1]+0, v[2]+0, v[3]+0, $0
    }' | sort -k1,1n -k2,2n -k3,3n -k4,4n | tail -1 | cut -d' ' -f5-
}

# the 3D-Coat program folder (only used to drop the button icons beside its own)
find_coat_dir() {
    if [ -n "${COAT_DIR:-}" ] && [ -d "$COAT_DIR" ]; then
        printf '%s\n' "$COAT_DIR"
        return 0
    fi
    local had_nullglob=0
    if shopt -q nullglob; then had_nullglob=1; fi
    shopt -s nullglob
    local -a group=( "/c/Program Files"/3DCoat* )
    if [ ${#group[@]} -eq 0 ]; then group=( "/d/Program Files"/3DCoat* ); fi
    if [ ${#group[@]} -eq 0 ]; then group=( "/e/Program Files"/3DCoat* ); fi
    if [ ${#group[@]} -eq 0 ]; then group=( "/c/Program Files (x86)"/3DCoat* ); fi
    if [ ${#group[@]} -eq 0 ]; then group=( "$HOME"/AppData/Local/Programs/3DCoat* ); fi
    if [ ${#group[@]} -eq 0 ]; then group=( "$HOME"/AppData/Local/3DCoat* ); fi
    if [ "$had_nullglob" -eq 0 ]; then shopt -u nullglob; fi
    if [ ${#group[@]} -eq 0 ]; then return 1; fi
    printf '%s\n' "${group[@]}" | sort -V | tail -1
}

# 3D-Coat's script folder (where the 3D-Coat side of the bridge is installed).
# Empty when it is not where it usually is: the installer looks for it itself, and it knows
# that recent builds name the folder after the version (3DCoat2025, 3DCoat2026) and that
# Documents may have been moved to OneDrive.  A wrong guess handed over as --scripts is
# worse than no guess at all, because it overrides that search.
find_coat_scripts() {
    if [ -n "${COAT_SCRIPTS_DIR:-}" ]; then
        printf '%s\n' "$COAT_SCRIPTS_DIR"
        return 0
    fi
    if [[ "$(uname -s)" == Darwin ]]; then
        # Let the Python installer choose the active version under home or Documents.
        return 0
    fi
    for base in "$HOME/Documents" "$HOME/OneDrive/Documents"; do
        [ -d "$base" ] || continue
        for data in "$base"/3DCoat "$base"/3DCoat* "$base"/3D-Coat*; do
            if [ -d "$data/UserPrefs/Scripts" ]; then
                printf '%s\n' "$data/UserPrefs/Scripts"
                return 0
            fi
        done
    done
    return 0
}
