#!/usr/bin/env bash
# Build the release archives into dist/.
#
#   ./package.sh [--check] [version] [ref]      version defaults to the newest CHANGELOG
#                                     heading, ref defaults to HEAD
#
#   dist/CoatLink-<version>.zip          the Blender add-on on its own:
#                                        Edit > Preferences > Add-ons > Install from Disk
#   dist/CoatLink-<version>.3dcpack      the 3D-Coat half, in 3D-Coat's own package
#                                        format: Scripts > Install Extension
#
# Two downloads, one per half, and both carry the product name and the version, so a
# folder holding two releases cannot be mixed up.  There is no archive of the whole
# project: GitHub adds its own "Source code" archives to every release, and anyone who
# wants the checkout can clone it.
#
# Both are built from the committed tree (git archive), not from the working copy, so
# what people download is exactly what the repository holds.

set -euo pipefail

REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$REPO"

CHECK=0
if [ "${1:-}" = --check ]; then CHECK=1; shift; fi
REF="$(git rev-parse --verify "${2:-HEAD}^{commit}")"
VERSION="${1:-$(git show "$REF:CHANGELOG.md" | sed -nE 's/^## +v?([0-9]+\.[0-9]+\.[0-9]+).*/\1/p' | sed -n '1p')}"
VERSION="${VERSION#v}"
if ! [[ "$VERSION" =~ ^[0-9]+\.[0-9]+\.[0-9]+$ ]]; then
    echo "expected version X.Y.Z in the selected commit or as the first argument" >&2
    exit 1
fi

source tests/find_tools.sh
PYTHON="${COATLINK_PYTHON:-$(command -v python3 || command -v python || find_coat_python || true)}"
[ -n "$PYTHON" ] || { echo "Python is required to build and check both packages" >&2; exit 1; }

ADDON="dist/CoatLink-$VERSION.zip"
PACK="dist/CoatLink-$VERSION.3dcpack"
mkdir -p dist
# Stage on the destination volume. A failed build must leave the previous pair intact.
STAGE="$(mktemp -d "dist/.stage.XXXXXX")"
cleanup_stage() {
    # Only remove the directory just created underneath this checkout's dist/.
    if [[ "$STAGE" == dist/.stage.?????? ]] && [ ! -L "$STAGE" ] &&
       [ "$(cd "$STAGE" && pwd -P)" = "$(pwd -P)/$STAGE" ]; then
        rm -rf -- "$STAGE"
    fi
}
trap cleanup_stage EXIT
STAGED_ADDON="$STAGE/${ADDON##*/}"
STAGED_PACK="$STAGE/${PACK##*/}"
ARCHIVE=(git -c core.autocrlf=false -c core.eol=lf archive --format=zip)
# Archive the commit with a pathspec so Git uses its timestamp for the ZIP entries.
"${ARCHIVE[@]}" -o "$STAGED_ADDON" "$REF" coatlink
"${ARCHIVE[@]}" -o "$STAGE/coat_side.zip" "$REF" coat_side
unzip -q "$STAGE/coat_side.zip" -d "$STAGE"
"$PYTHON" "$STAGE/coat_side/tools/pack_3dcpack.py" "$STAGE/coat_side" "$STAGED_PACK"
"$PYTHON" tests/check_packages.py "$REF" "$STAGED_ADDON" "$STAGED_PACK"
if [ "$CHECK" -eq 1 ]; then exit 0; fi

for file in "$ADDON" "$PACK"; do
    if [ -d "$file" ] || [ -L "$file" ]; then
        echo "expected a regular file at $file" >&2
        exit 1
    fi
done
if [ -f "$ADDON" ]; then cp -p "$ADDON" "$STAGE/previous.zip"; fi
mv -f "$STAGED_ADDON" "$ADDON"
if ! mv -f "$STAGED_PACK" "$PACK"; then
    if [ -f "$STAGE/previous.zip" ]; then
        mv -f "$STAGE/previous.zip" "$ADDON" || { trap - EXIT; echo "retained backup in $STAGE" >&2; }
    else
        rm -f "$ADDON"
    fi
    exit 1
fi

echo
du -h "$ADDON" "$PACK"
