#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

VERSION="${1:-$(sed -n "s/^APP_VERSION = '\([^']*\)'$/\1/p" jf_browser.py)}"
: "${VERSION:?Cannot determine APP_VERSION from jf_browser.py}"
OUT="${2:-$ROOT/jellyfin-db-editor_${VERSION}_all.deb}"
BUILD="$ROOT/.deb-build"
PKG="$BUILD/jellyfin-db-editor_${VERSION}_all"
DOC="$PKG/usr/share/doc/jellyfin-db-editor"
MAINTAINER='falezor <falezor@users.noreply.github.com>'

rm -rf "$BUILD"
mkdir -p "$PKG/DEBIAN" \
         "$PKG/usr/bin" \
         "$PKG/usr/share/jellyfin-db-editor/ui" \
         "$PKG/usr/share/applications" \
         "$PKG/usr/share/icons/hicolor/256x256/apps" \
         "$PKG/usr/share/man/man1" \
         "$DOC"

cp jf_browser.py jf_backup.py jf_repair.py jf_updates.py jf_navigation.py i18n.py "$PKG/usr/share/jellyfin-db-editor/"
cp packaging/webview.py "$PKG/usr/share/jellyfin-db-editor/webview.py"
cp ui/index.html ui/repair.js "$PKG/usr/share/jellyfin-db-editor/ui/"
cp README.md README-extensive.md LICENSE "$DOC/"
chmod 644 "$PKG/usr/share/jellyfin-db-editor/jf_browser.py" \
           "$PKG/usr/share/jellyfin-db-editor/jf_backup.py" \
           "$PKG/usr/share/jellyfin-db-editor/jf_repair.py" \
           "$PKG/usr/share/jellyfin-db-editor/ui/repair.js" \
           "$PKG/usr/share/jellyfin-db-editor/jf_updates.py" "$PKG/usr/share/jellyfin-db-editor/jf_navigation.py" \
           "$PKG/usr/share/jellyfin-db-editor/i18n.py" \
           "$PKG/usr/share/jellyfin-db-editor/ui/index.html"
chmod 644 "$DOC/README.md" "$DOC/README-extensive.md" "$DOC/LICENSE"
chmod 755 "$PKG/usr/share/jellyfin-db-editor/webview.py"

# Normalize line endings so the package is byte-identical to a clean Git
# checkout/Linux source tree even when built from a Windows working tree.
for f in "$PKG/usr/share/jellyfin-db-editor/jf_browser.py" \
         "$PKG/usr/share/jellyfin-db-editor/jf_backup.py" \
         "$PKG/usr/share/jellyfin-db-editor/jf_repair.py" \
         "$PKG/usr/share/jellyfin-db-editor/ui/repair.js" \
         "$PKG/usr/share/jellyfin-db-editor/jf_updates.py" "$PKG/usr/share/jellyfin-db-editor/jf_navigation.py" \
         "$PKG/usr/share/jellyfin-db-editor/i18n.py" \
         "$PKG/usr/share/jellyfin-db-editor/webview.py" \
         "$PKG/usr/share/jellyfin-db-editor/ui/index.html" \
         "$DOC/README.md" "$DOC/README-extensive.md" "$DOC/LICENSE"; do
    sed -i 's/\r$//' "$f"
done

cat > "$PKG/usr/bin/jellyfin-db-editor" <<'EOF'
#!/bin/sh
exec python3 /usr/share/jellyfin-db-editor/webview.py "$@"
EOF
chmod 755 "$PKG/usr/bin/jellyfin-db-editor"

cat > "$PKG/usr/share/applications/jellyfin-db-editor.desktop" <<'EOF'
[Desktop Entry]
Type=Application
Name=Jellyfin DB Editor
Comment=Jellyfin database viewer and cleaner
Exec=jellyfin-db-editor
Icon=jellyfin-db-editor
Categories=Utility;
Keywords=Jellyfin;Database;SQLite;
Terminal=false
StartupNotify=true
StartupWMClass=jellyfin-db-editor
EOF

# Placeholder icon (blue square with white rows) until real artwork exists.
python3 - "$PKG/usr/share/icons/hicolor/256x256/apps/jellyfin-db-editor.png" <<'PY'
import struct
import sys
import zlib

path = sys.argv[1]
w = h = 256
rows = []
for y in range(h):
    row = bytearray([0])
    for x in range(w):
        r = g = b = a = 0
        if 24 <= x < 232 and 24 <= y < 232:
            r, g, b, a = 21, 101, 192, 255
        if 64 <= x < 192 and (70 <= y < 92 or 112 <= y < 134 or 154 <= y < 176):
            r, g, b, a = 255, 255, 255, 255
        row += bytes((r, g, b, a))
    rows.append(bytes(row))

raw = b''.join(rows)

def chunk(tag, data):
    return (struct.pack('>I', len(data)) + tag + data +
            struct.pack('>I', zlib.crc32(tag + data) & 0xffffffff))

png = (b'\x89PNG\r\n\x1a\n' +
       chunk(b'IHDR', struct.pack('>IIBBBBB', w, h, 8, 6, 0, 0, 0)) +
       chunk(b'IDAT', zlib.compress(raw, 9)) +
       chunk(b'IEND', b''))
with open(path, 'wb') as f:
    f.write(png)
PY

cat > "$PKG/usr/share/man/man1/jellyfin-db-editor.1" <<'EOF'
.TH JELLYFIN-DB-EDITOR 1 "November 2026" "jellyfin-db-editor" "User Commands"
.SH NAME
jellyfin-db-editor \- local viewer and cleaner for Jellyfin's jellyfin.db
.SH SYNOPSIS
.B jellyfin-db-editor
.RB [ \-\-browser | \-\-no\-window ]
.RI [ server\-options ]
.SH DESCRIPTION
Starts a local HTTP server on 127.0.0.1 and shows the interface in a native
GTK/WebKit window. If WebKitGTK is unavailable or fails, the default browser
is used instead. The original database and media files stay untouched until
Upload or Revert.
.SH OPTIONS
.TP
.B \-\-browser
Open the default browser instead of a native window.
.TP
.B \-\-no\-window
Run the server only: no window and no browser; print the URL and wait.
.TP
.B \-\-no\-browser
Run jf_browser.py directly, without the window launcher.
.TP
.BI \-\-db " PATH"
Database path (default: saved config or auto-detect).
.TP
.BI \-\-host " HOST"
Bind address (default: 127.0.0.1).
.TP
.BI \-\-port " PORT"
Port (default: an automatic free port).
.TP
.BI \-\-jf\-service " NAME"
Jellyfin service, e.g. systemd:jellyfin or docker:name.
.TP
.BI \-\-jf\-port " PORT"
Jellyfin HTTP port.
.TP
.B \-\-no\-service\-check
Do not block Upload while Jellyfin is running.
.TP
.B \-h ", " \-\-help
Show help.
.SH FILES
.TP
.I ~/.cache/jellyfin-db-editor/webview.log
Launcher log (server output and diagnostics).
.SH SEE ALSO
https://github.com/falezor/Jellyfin-Database-editor
EOF
gzip -9n "$PKG/usr/share/man/man1/jellyfin-db-editor.1"

cat > "$DOC/copyright" <<'EOF'
Format: https://www.debian.org/doc/packaging-manuals/copyright-format/1.0/
Upstream-Name: jellyfin-db-editor
Upstream-Contact: falezor <falezor@users.noreply.github.com>
Source: https://github.com/falezor/Jellyfin-Database-editor

Files: *
Copyright: 2026 Jellyfin DB Editor contributors
License: MIT

License: MIT
 Permission is hereby granted, free of charge, to any person obtaining a copy
 of this software and associated documentation files (the "Software"), to deal
 in the Software without restriction, including without limitation the rights
 to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
 copies of the Software, and to permit persons to whom the Software is
 furnished to do so, subject to the following conditions:
 .
 The above copyright notice and this permission notice shall be included in all
 copies or substantial portions of the Software.
 .
 THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
 IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
 FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
 AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
 LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
 OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
 SOFTWARE.
EOF

cat > "$BUILD/changelog.Debian" <<EOF
jellyfin-db-editor ($VERSION) unstable; urgency=low

  * Release build of the pure-Python package with a native GTK/WebKit
    window, browser fallback, launcher log and --browser / --no-window modes.
    Backup folders are visible in History; working-copy backups are indexed;
    the desktop entry uses the Jellyfin DB Editor name.

 -- $MAINTAINER  $(date -R)
EOF
gzip -9n "$BUILD/changelog.Debian"
mv "$BUILD/changelog.Debian.gz" "$DOC/changelog.Debian.gz"
changelog=versions.md
if [[ ! -f "$changelog" ]]; then
    changelog=Versions.md
fi
gzip -9n -c "$changelog" > "$DOC/changelog.gz"

cat > "$PKG/DEBIAN/postinst" <<'EOF'
#!/bin/sh
set -e
if [ "$1" = configure ]; then
    if command -v update-desktop-database >/dev/null 2>&1; then
        update-desktop-database -q /usr/share/applications || true
    fi
    if command -v gtk-update-icon-cache >/dev/null 2>&1; then
        gtk-update-icon-cache -q /usr/share/icons/hicolor || true
    fi
fi
exit 0
EOF
cat > "$PKG/DEBIAN/postrm" <<'EOF'
#!/bin/sh
set -e
if [ "$1" = remove ] || [ "$1" = deconfigure ]; then
    if command -v update-desktop-database >/dev/null 2>&1; then
        update-desktop-database -q /usr/share/applications || true
    fi
    if command -v gtk-update-icon-cache >/dev/null 2>&1; then
        gtk-update-icon-cache -q /usr/share/icons/hicolor || true
    fi
fi
exit 0
EOF
chmod 755 "$PKG/DEBIAN/postinst" "$PKG/DEBIAN/postrm"
chmod 644 "$PKG/usr/share/applications/jellyfin-db-editor.desktop" \
           "$PKG/usr/share/icons/hicolor/256x256/apps/jellyfin-db-editor.png" \
           "$PKG/usr/share/man/man1/jellyfin-db-editor.1.gz" \
           "$DOC/copyright" "$DOC/changelog.Debian.gz" "$DOC/changelog.gz"

SIZE="$(du -sk "$PKG" | awk '{print $1}')"
cat > "$PKG/DEBIAN/control" <<EOF
Package: jellyfin-db-editor
Version: $VERSION
Section: utils
Priority: optional
Architecture: all
Installed-Size: $SIZE
Depends: python3 (>= 3.10), python3-pil, python3-cryptography, python3-gi, gir1.2-gtk-3.0, gir1.2-webkit2-4.0 | gir1.2-webkit2-4.1, python3-tk, sudo, xdg-utils
Maintainer: $MAINTAINER
Homepage: https://github.com/falezor/Jellyfin-Database-editor
Description: Local viewer and cleaner for Jellyfin's jellyfin.db
 Starts a local server and displays the interface in a native GTK/WebKit
 window (falls back to the default browser). The original database and
 media files stay untouched until Upload or Revert.
EOF

(cd "$PKG" && find usr -type f -print0 | sort -z | xargs -0 md5sum) > "$PKG/DEBIAN/md5sums"

chmod 755 "$PKG/DEBIAN"
dpkg-deb --build --root-owner-group "$PKG" "$OUT"
echo "Built $OUT"
