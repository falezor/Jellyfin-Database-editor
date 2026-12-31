#!/usr/bin/env bash
# Usage: bash build_appimage.sh path/to/package.deb [output-directory]
set -euo pipefail
deb=${1:?Pass the Jellyfin DB Editor .deb}
out=${2:-.}
[[ $(dpkg-deb -f "$deb" Package) == jellyfin-db-editor ]]
version=$(dpkg-deb -f "$deb" Version)
build=$(mktemp -d)
trap 'rm -rf -- "$build"' EXIT
app="$build/AppDir"
dpkg-deb -x "$deb" "$app"
ln -s usr/share/applications/jellyfin-db-editor.desktop "$app/jellyfin-db-editor.desktop"
ln -s usr/share/icons/hicolor/256x256/apps/jellyfin-db-editor.png "$app/jellyfin-db-editor.png"
ln -s jellyfin-db-editor.png "$app/.DirIcon"

fetch() {
    local file=$1 url=$2 hash=$3
    if [[ -n ${APPIMAGE_CACHE:-} && -f $APPIMAGE_CACHE/$file ]]; then
        cp "$APPIMAGE_CACHE/$file" "$build/$file"
    else
        curl -fsSL --retry 2 "$url" -o "$build/$file"
    fi
    echo "$hash  $build/$file" | sha256sum -c -
}
fetch runtime https://github.com/AppImage/type2-runtime/releases/download/continuous/runtime-x86_64 \
    617aa77314d57c8b8e4fae9c3f0b35af7b30d5529cb69e98f64f92510ed98a46
fetch python.tar.gz https://github.com/astral-sh/python-build-standalone/releases/download/20261215/cpython-3.12.16%2B20261215-x86_64-unknown-linux-gnu-install_only_stripped.tar.gz \
    482ab7e324d42b0701f9ae88a8a86e9591b84a9a89d69e91d760796474609aad
tar -xzf "$build/python.tar.gz" -C "$app/usr"

python3 -m pip install --only-binary=:all: --platform manylinux_2_28_x86_64 \
    --platform manylinux_2_17_x86_64 --python-version 3.12 --implementation cp --abi cp312 \
    --no-compile --target "$app/usr/python/lib/python3.12/site-packages" Pillow cryptography

# The UI lives inside the image. Keep the existing external data directory logic.
sed -i "s/base = getattr(sys, '_MEIPASS', app_dir())/base = os.path.dirname(os.path.abspath(__file__))/" \
    "$app/usr/share/jellyfin-db-editor/jf_browser.py"
cat > "$app/AppRun" <<'EOF'
#!/bin/sh
set -eu
editor="$APPDIR/usr/share/jellyfin-db-editor"
export JF_BROWSER_CONFIG="${JF_BROWSER_CONFIG:-${XDG_CONFIG_HOME:-$HOME/.config}/jf_browser/settings.json}"
export PYTHONDONTWRITEBYTECODE=1
unset PYTHONHOME PYTHONPATH
python="$APPDIR/usr/python/bin/python3"
if /usr/bin/python3 -c 'import sys, sqlite3, gi, tkinter, PIL.Image, cryptography.hazmat.primitives.asymmetric.ed25519
assert sys.version_info >= (3, 10)
try:
    gi.require_version("WebKit2", "4.1")
except ValueError:
    gi.require_version("WebKit2", "4.0")' 2>/dev/null; then
    python=/usr/bin/python3
else
    export PATH="$APPDIR/usr/python/bin:$PATH"
fi
exec "$python" "$editor/webview.py" "$@"
EOF
chmod 755 "$app/AppRun"
image="$build/Jellyfin-DB-Editor-$version-x86_64.AppImage"
mksquashfs "$app" "$build/root.squashfs" -comp zstd -noappend -all-root -no-progress -quiet
cat "$build/runtime" "$build/root.squashfs" > "$image"
chmod 755 "$image"
mkdir -p "$out"
cp "$image" "$out/"
