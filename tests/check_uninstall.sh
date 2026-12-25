
# Both entry points must remove only known files, even if an extension folder is shared.
if [ "$1" = ps1 ]; then
    cleanup_root="$B"
else
    cleanup_root="$TMP"
fi
remove_addons="$cleanup_root/blender/5.2/scripts/addons"
remove_scripts="$cleanup_root/Documents/3DCoat/UserPrefs/Scripts"
mkdir -p "$remove_scripts/ExtraMenuItems" "$remove_scripts/cExtensions/CoatLink" "$remove_addons/coatlink"
custom=("$remove_scripts/ExtraMenuItems/CoatLink_custom_notes.txt"
        "$remove_scripts/ExtraMenuItems/CoatLink_notes.xml"
        "$remove_scripts/cExtensions/CoatLink/note.txt" "$remove_addons/coatlink/local.py")
for file in "${custom[@]}"; do printf 'keep me\n' > "$file"; done
for pass in 1 2; do
    if [ "$1" = ps1 ]; then
        MSYS2_ARG_CONV_EXCL='*' "$PS" -NoProfile -ExecutionPolicy Bypass \
            -File "$(cygpath -w "$REPO/install.ps1")" -Uninstall \
            -BlenderAddons "$(cygpath -w "$remove_addons")" -CoatScripts "$(cygpath -w "$remove_scripts")" || failed=1
    else
        bash "$REPO/install.sh" --uninstall "$remove_addons" "$remove_scripts" || failed=1
    fi
    if [ ! -e "$remove_addons/coatlink/__init__.py" ] && \
       [ ! -e "$remove_scripts/cExtensions/CoatLink/CoatLinkLib.py" ] && \
       ! grep -qi '^CoatLink' "$remove_scripts/cExtensions/startup.txt"; then
        check "uninstall pass $pass removes both halves" yes
    else
        check "uninstall pass $pass removes both halves" no
    fi
    for file in "${custom[@]}"; do
        cmp -s "$file" <(printf 'keep me\n') || check "uninstall preserves $file" no
    done
done
