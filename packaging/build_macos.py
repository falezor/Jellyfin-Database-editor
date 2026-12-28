"""Build unsigned .dmg and .pkg files on Linux with Go, bsdtar, cpio and mkbom."""
import argparse
import gzip
import hashlib
import os
from pathlib import Path
import plistlib
import shutil
import struct
import subprocess
import tarfile
import tempfile
import urllib.request
import zipfile

RUNTIMES = {
    "aarch64": "608715a9847420a9928bdf8d2fb8138b85fdd688880a5f957c25513160597255",
    "x86_64": "c6383b7e07bfda82bde259e716b1a66b57e794601bc883c4a60a14d5685fa995",
}
NAME = "Jellyfin DB Editor"
IDENTIFIER = "com.github.falezor.jellyfin-db-editor"
WEBVIEW_WHEELS = {
    "pywebview": "6.2.1",
    "pyobjc_core": "11.1",
    "pyobjc_framework_cocoa": "11.1",
    "pyobjc_framework_quartz": "11.1",
    "pyobjc_framework_security": "11.1",
    "pyobjc_framework_uniformtypeidentifiers": "11.1",
    "pyobjc_framework_webkit": "11.1",
    "proxy_tools": "0.1.0",
    "typing_extensions": "4.16.0",
    "bottle": "0.13.5",
}

LAUNCH = """#!/bin/sh
set -eu
cd "$(dirname "$0")/../Resources"
export TCL_LIBRARY="$PWD/python/lib/tcl9.0"
export TK_LIBRARY="$PWD/python/lib/tk9.0"
export JF_BROWSER_CONFIG="$HOME/Library/Application Support/Jellyfin DB Editor/settings.json"
exec "$PWD/python/bin/python3.12" -E -s -B "$PWD/macos_launcher.py"
"""


def runtime(arch, cache, resources):
    filename = f"cpython-3.12.16+20261215-{arch}-apple-darwin-install_only_stripped.tar.gz"
    archive = cache / filename
    if not archive.exists():
        base = "https://github.com/astral-sh/python-build-standalone/releases/download/20261215/"
        urllib.request.urlretrieve(base + filename, archive)
    if hashlib.sha256(archive.read_bytes()).hexdigest() != RUNTIMES[arch]:
        raise ValueError(f"Incorrect checksum for {filename}")
    with tarfile.open(archive) as source:
        source.extractall(resources, filter="data")
    # Use pure Python and universal2 wheels so the same cache serves both Macs.
    site = resources / "python/lib/python3.12/site-packages"
    for package, version in WEBVIEW_WHEELS.items():
        wheels = list((cache / "wheels").glob(f"{package}-{version}-*.whl"))
        if len(wheels) != 1 or not wheels[0].name.endswith(("none-any.whl", "universal2.whl")):
            raise ValueError(f"Expected a universal wheel for {package} {version} in {cache}/wheels")
        with zipfile.ZipFile(wheels[0]) as wheel:
            for entry in wheel.namelist():
                if ".data/scripts/" not in entry:
                    wheel.extract(entry, site)
    # mkbom skips hidden files. This is only a build-time directory marker.
    (resources / "python/lib/python3.12/lib-dynload/.empty").unlink(missing_ok=True)
    for path in (resources / "python").rglob("*"):
        if not path.is_symlink():
            path.chmod(path.stat().st_mode & 0o755)


def bundle(root, source, version, arch, cache):
    contents = root / (NAME + ".app") / "Contents"
    resources = contents / "Resources"
    resources.mkdir(parents=True)
    runtime(arch, cache, resources)
    launcher = contents / "MacOS" / "JellyfinDBEditor"
    launcher.parent.mkdir()
    launcher.write_text(LAUNCH)
    launcher.chmod(0o755)
    shutil.copyfile(Path(__file__).with_name("macos_launcher.py"), resources / "macos_launcher.py")
    for name in ("jf_browser.py", "jf_backup.py", "jf_repair.py", "ui/repair.js", "jf_updates.py", "i18n.py", "ui/index.html", "LICENSE"):
        target = resources / name
        target.parent.mkdir(exist_ok=True)
        shutil.copyfile(source / name, target)
    # A user-owned portable bundle can be writable. Keep working copies outside it.
    core = resources / "jf_browser.py"
    code = core.read_text()
    original = "def suggested_dir():\n    cand = app_dir()"
    if original not in code:
        raise ValueError("Check data directory handling before packaging")
    core.write_text(code.replace(original, 'def suggested_dir():\n    cand = os.path.expanduser("~/JellyfinDBeditor")'))
    png = (source / "windows/jellyfin-db-editor.png").read_bytes()
    icon = struct.pack(">4sI4sI", b"icns", len(png) + 16, b"ic08", len(png) + 8)
    (resources / "Editor.icns").write_bytes(icon + png)
    info = dict(CFBundleName=NAME, CFBundleDisplayName=NAME, CFBundleExecutable=launcher.name,
                CFBundleIdentifier=IDENTIFIER, CFBundlePackageType="APPL", CFBundleVersion=version,
                CFBundleShortVersionString=version, CFBundleIconFile="Editor.icns",
                NSHighResolutionCapable=True, LSMinimumSystemVersion="11.0")
    (contents / "Info.plist").write_bytes(plistlib.dumps(info))


def installer(root, target, version):
    work = root.parent
    component = work / "Editor.pkg"
    component.mkdir()
    files = [Path(".")] + sorted(p.relative_to(root) for p in root.rglob("*"))
    size = sum((root / p).lstat().st_size for p in files)
    kb = (size + 1023) // 1024
    subprocess.run(["mkbom", "-u", "0", "-g", "80", root, component / "Bom"], check=True)
    names = b".\0" + b"".join(b"./" + os.fsencode(p) + b"\0" for p in files[1:])
    with (work / "archive.cpio").open("wb") as stream:
        subprocess.run(["cpio", "--null", "-o", "-H", "odc", "--owner=0:80"],
                       input=names, cwd=root, stdout=stream, check=True)
    with (work / "archive.cpio").open("rb") as src, gzip.open(component / "Payload", "wb") as dst:
        shutil.copyfileobj(src, dst)
    (component / "PackageInfo").write_text(f'''<?xml version="1.0" encoding="utf-8"?>
<pkg-info format-version="2" identifier="{IDENTIFIER}" version="{version}"
          install-location="/Applications" auth="root" relocatable="false">
  <payload numberOfFiles="{len(files)}" installKBytes="{kb}"/>
  <bundle-version>
    <bundle id="{IDENTIFIER}" CFBundleIdentifier="{IDENTIFIER}" CFBundleVersion="{version}"
            CFBundleShortVersionString="{version}" path="./{NAME}.app"/>
  </bundle-version>
  <upgrade-bundle><bundle id="{IDENTIFIER}"/></upgrade-bundle>
</pkg-info>
''')
    (work / "Distribution").write_text(f'''<?xml version="1.0" encoding="utf-8"?>
<installer-gui-script minSpecVersion="2">
  <title>{NAME}</title>
  <options customize="never" require-scripts="false"/>
  <domains enable_anywhere="true" enable_currentUserHome="true" enable_localSystem="true"/>
  <choices-outline><line choice="editor"/></choices-outline>
  <choice id="editor" title="{NAME}" visible="false"><pkg-ref id="{IDENTIFIER}"/></choice>
  <pkg-ref id="{IDENTIFIER}" version="{version}" installKBytes="{kb}">#Editor.pkg</pkg-ref>
</installer-gui-script>
''')
    # Installer reads the gzip-compressed cpio payload directly from the XAR.
    subprocess.run(["bsdtar", "--format", "xar", "--options", "xar:compression=none",
                    "--uid", "0", "--gid", "0", "--uname", "root", "--gname", "wheel",
                    "-cf", target, "Distribution", component.name], cwd=work, check=True)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("source", type=Path, help="Clean export of the application tag")
    parser.add_argument("output", type=Path)
    parser.add_argument("--cache", type=Path, default=Path.cwd())
    args = parser.parse_args()
    version = next(line.split("'")[1] for line in (args.source / "jf_browser.py").read_text().splitlines()
                   if line.startswith("APP_VERSION = "))
    args.output.mkdir(parents=True, exist_ok=True)
    for arch in RUNTIMES:
        label = "arm64" if arch == "aarch64" else arch
        base = args.output.resolve() / f"Jellyfin-DB-Editor-{version}-macOS-{label}"
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder) / "root"
            bundle(root, args.source, version, arch, args.cache)
            subprocess.run(["go", "run", ".", root / (NAME + ".app"), str(base) + ".dmg"],
                           cwd=Path(__file__).resolve().with_name("dmg"), check=True)
            installer(root, str(base) + ".pkg", version)


if __name__ == "__main__":
    main()
