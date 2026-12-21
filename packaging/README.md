# Building Linux and macOS packages

Run these commands from a full checkout on Linux. Use a clean tree of the release
commit. The lightweight source ZIP is for running the editor. It omits the
packaging tools. Windows has a [separate build guide](../windows/README.md).

## Linux

Install Bash, Python 3, dpkg-dev, gzip, curl, tar and squashfs-tools. The AppImage
targets x86_64. The Debian package installs the Python sources and declares its
GTK and WebKit dependencies.

```bash
version=$(sed -n "s/^APP_VERSION = '\([^']*\)'$/\1/p" jf_browser.py)
mkdir -p dist
deb="dist/jellyfin-db-editor_${version}.deb"
bash packaging/build_deb.sh "$version" "$deb"
bash packaging/build_appimage.sh "$deb" dist
dpkg-deb -f "$deb" Package Version
dist/Jellyfin-DB-Editor-"$version"-x86_64.AppImage --help
```

The AppImage build checks the runtime and Python archive against pinned SHA-256
digests. To reuse verified downloads, set `APPIMAGE_CACHE` to a directory with
`runtime` and `python.tar.gz`. The upstream continuous runtime URL can change.
Review and test a new runtime before updating its digest.

## macOS

Use Python 3.12 with pip, Go 1.24 or newer, GNU cpio, bsdtar with XAR support
and mkbom from bomutils. Put the tools on PATH. Use a separate cache for the
CPython archives and the universal Python wheels.

```bash
cache="$HOME/.cache/jellyfin-db-editor/macos"
mkdir -p "$cache/wheels" dist
python3 -m pip download --only-binary=:all: --platform macosx_11_0_arm64 \
  --python-version 3.12 --implementation cp --abi cp312 --no-deps \
  -d "$cache/wheels" pywebview==6.2.1 pyobjc-core==11.1 \
  pyobjc-framework-{Cocoa,Quartz,WebKit,Security,UniformTypeIdentifiers}==11.1 \
  typing_extensions==4.16.0 bottle==0.13.5
python3 -m pip wheel --no-deps -w "$cache/wheels" proxy_tools==0.1.0
python3 packaging/build_macos.py . dist --cache "$cache"
```

Each architecture gets a DMG and a PKG built from the same application bundle.
The images use the Go module in `dmg/` to position the app, arrow and Applications
shortcut in Finder. The installer lets macOS select the default destination.
The packages are unsigned. On a Mac, check both installation paths, WebKit
startup and shutdown, and the version displayed by the editor.
