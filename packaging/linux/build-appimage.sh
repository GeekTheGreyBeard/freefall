#!/usr/bin/env bash
# Build a local x86-64 type 2 AppImage. Never publish or install it.
set -euo pipefail
cd "$(dirname "$0")/../.."
[[ $(uname -m) == x86_64 ]]
make linux
mkdir -p dist
work=$(mktemp -d "$PWD/dist/stage.XXXXXXXX")
trap 'rm -rf -- "$work"' EXIT
app=$work/AppDir
mkdir -p "$app/usr/bin"
runtime=$work/runtime
if [[ -n ${APPIMAGE_RUNTIME:-} ]]; then
    cp "$APPIMAGE_RUNTIME" "$runtime"
else
    curl --fail --location --silent --show-error --proto '=https' \
        https://github.com/AppImage/type2-runtime/releases/download/continuous/runtime-x86_64 -o "$runtime"
fi
echo "617aa77314d57c8b8e4fae9c3f0b35af7b30d5529cb69e98f64f92510ed98a46  $runtime" | sha256sum -c -

# Use a relocatable uv-managed interpreter with an isolated, non-editable install.
uv python install 3.12 --no-bin
python=$(uv python find --managed-python --no-project --no-python-downloads 3.12)
prefix=$("$python" -I -c 'import sys; print(sys.base_prefix)')
cp -a "$prefix/lib" "$app/usr/"
install -m755 "$prefix/bin/python3.12" "$app/usr/bin/"
uv pip install --link-mode copy --python "$python" --target "$app/usr/lib/python3.12/site-packages" '.[linux]'
install -m755 clients/target/release/freefall-linux "$app/usr/bin/"
for tray in "${FREEFALL_TRAY:-}" ui/linux/freefall-tray ui/linux/build/freefall-tray \
            ui/linux/target/release/freefall-tray clients/target/release/freefall-tray; do
    if [[ -f $tray && -x $tray ]]; then
        install -m755 "$tray" "$app/usr/bin/freefall-tray"
        break
    fi
done
install -m755 packaging/linux/AppRun "$app/"
cp packaging/linux/ai.freefall.app.desktop "$app/"
cp docs/favicon.svg "$app/ai.freefall.app.svg"
ln -s ai.freefall.app.svg "$app/.DirIcon"
mkdir -p "$app/usr/share/licenses/freefall"
install -Dm644 -t "$app/usr/share/freefall" packaging/linux/demo.py clients/scripts/fake_brain.py
cp LICENSE "$app/usr/share/licenses/freefall/"
"$app/AppRun" --version
mksquashfs "$app" "$work/image" -noappend -root-owned -no-progress -processors 2 -comp zstd
cat "$runtime" "$work/image" > "$work/Freefall.AppImage"
chmod 755 "$work/Freefall.AppImage"
mv "$work/Freefall.AppImage" dist/Freefall-x86_64.AppImage
