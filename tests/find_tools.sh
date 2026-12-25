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
        local binary
        for binary in /Applications/Blender*.app/Contents/MacOS/Blender "$HOME"/Applications/Blender*.app/Contents/MacOS/Blender; do
            if [ -x "$binary" ]; then printf '%s\n' "$binary"; return 0; fi
        done
        return 1
    fi
    local -a all=()
    local drive

    # a normal installer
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
    if [[ "$(uname -s)" == Darwin ]]; then
        local mac_root="${BLENDER_CONFIG_DIR:-$HOME/Library/Application Support/Blender}"
        local version dir
        version="$(for dir in "$mac_root"/*; do
            [ -d "$dir" ] && basename "$dir"
        done | awk '/^[0-9]+\.[0-9]+$/' | sort -t. -k1,1n -k2,2n | tail -1)"
        if [ "$had_nullglob" -eq 0 ]; then shopt -u nullglob; fi
        [ -n "$version" ] || return 1
        printf '%s\n' "$mac_root/$version/scripts/addons"
        return
    fi
    local root="${BLENDER_CONFIG_DIR:-$HOME/AppData/Roaming/Blender Foundation/Blender}"
    local -a group=( "$root"/*/scripts/addons )
    if [ "$had_nullglob" -eq 0 ]; then shopt -u nullglob; fi
    if [ ${#group[@]} -eq 0 ]; then return 1; fi
    printf '%s\n' "${group[@]}" | sort -V | tail -1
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
    local -a group=( "$HOME"/Documents/3DCoat*/python-*/python.exe "$HOME"/3DCoat*/python-*/bin/python3 "$HOME"/Documents/3DCoat*/python-*/bin/python3 )
    if [ "$had_nullglob" -eq 0 ]; then shopt -u nullglob; fi
    if [ ${#group[@]} -eq 0 ]; then return 1; fi
    printf '%s\n' "${group[@]}" | sort -V | tail -1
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
