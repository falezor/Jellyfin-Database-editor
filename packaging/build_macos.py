"""Build unsigned .dmg and .pkg files on Linux with Go, bsdtar, cpio and mkbom."""
import argparse
import gzip
import hashlib
import io
import json
from urllib.parse import urlsplit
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
DEPENDENCIES = {
    "pywebview-6.2.1-py3-none-any.whl": "9d07275f53894ab4d5e2e0e996227193e7187dec276d9b624dccbce029216b46",
    "pyobjc_core-11.1-cp312-cp312-macosx_10_13_universal2.whl": "765b97dea6b87ec4612b3212258024d8496ea23517c95a1c5f0735f96b7fd529",
    "pyobjc_framework_cocoa-11.1-cp312-cp312-macosx_10_13_universal2.whl": "806de56f06dfba8f301a244cce289d54877c36b4b19818e3b53150eb7c2424d0",
    "pyobjc_framework_quartz-11.1-cp312-cp312-macosx_10_13_universal2.whl": "9ac806067541917d6119b98d90390a6944e7d9bd737f5c0a79884202327c9204",
    "pyobjc_framework_security-11.1-cp312-cp312-macosx_10_13_universal2.whl": "2eb4ba6d8b221b9ad5d010e026247e8aa26ee43dcaf327e848340ed227d22d7e",
    "pyobjc_framework_uniformtypeidentifiers-11.1-py2.py3-none-any.whl": "6e2e8ea89eb8ca03bc2bc8e506fff901e71d916276475c8d81fbf0280059cb4c",
    "pyobjc_framework_webkit-11.1-cp312-cp312-macosx_10_13_universal2.whl": "1a6e6f64ca53c4953f17e808ecac11da288d9a6ade738156ba161732a5e0c96a",
    "typing_extensions-4.16.0-py3-none-any.whl": "481caa481374e813c1b176ada14e97f1f67a4539ce9cfeb3f350d78d6370c2e8",
    "bottle-0.13.5-py2.py3-none-any.whl": "34b4b21ca35a387d7870a5d05550620eb4eedc19210b8746040f809358f7ffa8",
    "pillow-13.0.0-cp312-cp312-macosx_10_13_x86_64.whl": "67c8d44ad89fa7eb88de5d6ef6199b1e03dd24974f85a67639fc8badb801fe79",
    "pillow-13.0.0-cp312-cp312-macosx_11_0_arm64.whl": "fc481f742ccda20e9ed760b8f978dff50f2a4e9bc253ac167fb0a05b0783ef52",
    "cffi-2.1.1-cp312-cp312-macosx_10_15_x86_64.whl": "c8c69575568085ba0b1b10c0249d779a214aea6f6522e949a0fc9fb0fcb449d0",
    "cffi-2.1.1-cp312-cp312-macosx_11_0_arm64.whl": "f81b3b8f3d4e343550fa4baa0e479bba9f2d29ce9c2e9b51d1ce1718d7442fcf",
    "pycparser-3.0-py3-none-any.whl": "b727414169a36b7d524c1c3e31839a521725078d7b2ff038656844266160a992",
    "proxy_tools-0.1.0.tar.gz": "ccb3751f529c047e2d8a58440d86b205303cf0fe8146f784d1cbcd94f0a28010",
    "cryptography-48.0.1-cp311-abi3-macosx_10_9_universal2.whl": "3e4a1a3232eef2e6c732827d5722db29a0cc8b27af2a4d865b094cf954be9ca1"
}


class VerifiedRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        origin = urlsplit(req.full_url).netloc
        valid = {'github.com', 'release-assets.githubusercontent.com'} if origin == 'github.com' else {origin}
        dest = urlsplit(newurl)
        if dest.scheme != 'https' or dest.netloc not in valid:
            raise ValueError('Untrusted dependency redirect')
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def fetch(url, limit):
    target = urlsplit(url)
    if target.scheme != 'https' or target.netloc not in {'github.com', 'pypi.org', 'files.pythonhosted.org'}:
        raise ValueError('Unexpected dependency host')
    with urllib.request.build_opener(VerifiedRedirect()).open(url, timeout=90) as response:
        data = response.read(limit + 1)
    if len(data) > limit:
        raise ValueError('Oversized dependency')
    return data


def pinned_file(cache, name, digest, url=None):
    path = cache / name
    if path.exists():
        data = path.read_bytes()
    else:
        if not url:
            package, version = name.removesuffix('.tar.gz').split('-')[:2]
            meta = json.loads(fetch(f'https://pypi.org/pypi/{package}/{version}/json', 4 << 20))
            url = next(a['url'] for a in meta['urls'] if a['filename'] == name)
        data = fetch(url, 160 << 20)
    if hashlib.sha256(data).hexdigest() != digest:
        raise ValueError(f'Incorrect checksum for {name}')
    if not path.exists():
        cache.mkdir(exist_ok=True, parents=True)
        with path.open('xb') as f:
            f.write(data)
    return io.BytesIO(data)


def guard_webkit(source):
    # Apply before PyObjC registers the delegate class from the pinned wheel.
    hook = '            # The event that might have triggered the navigation'
    popup = "            if action.navigationType() == getattr(WebKit, 'WKNavigationTypeLinkActivated', 0):"
    if source.count(hook) != 1 or source.count(popup) != 1:
        raise ValueError('Review pywebview navigation delegate before building')
    check = """            import jf_navigation as nav
            target = str(action.request().URL().absoluteString())
            if not nav.allow_navigation(nav.mac_origin, target, action.navigationType() == 0):
                handler(WebKit.WKNavigationActionPolicyCancel)
                return
"""
    end = source.index("            return nil", source.index(popup)) + len("            return nil")
    return source[:source.index(popup)].replace(hook, check + hook) + """            import jf_navigation as nav
            nav.allow_navigation(nav.mac_origin, str(action.request().URL().absoluteString()), action.navigationType() == 0)
            return nil""" + source[end:].replace(hook, check + hook)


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
    base = "https://github.com/astral-sh/python-build-standalone/releases/download/20261215/"
    archive = pinned_file(cache, filename, RUNTIMES[arch], base + filename)
    with tarfile.open(fileobj=archive) as source:
        source.extractall(resources, filter="data")
    site = resources / "python/lib/python3.12/site-packages"
    for name, digest in DEPENDENCIES.items():
        if name.endswith(('_arm64.whl', '_x86_64.whl')) and name.endswith('_arm64.whl') != (arch == 'aarch64'):
            continue
        data = pinned_file(cache / "wheels", name, digest)
        if name.endswith('.tar.gz'):
            with tarfile.open(fileobj=data) as archive:
                module = site / "proxy_tools/__init__.py"
                module.parent.mkdir(exist_ok=True, parents=True)
                module.write_bytes(archive.extractfile("proxy_tools-0.1.0/proxy_tools/__init__.py").read())
            continue
        with zipfile.ZipFile(data) as wheel:
            for entry in wheel.namelist():
                if ".data/scripts/" not in entry:
                    wheel.extract(entry, site)
    cocoa = site / "webview/platforms/cocoa.py"
    cocoa.write_text(guard_webkit(cocoa.read_text()))
    # mkbom skips hidden files. This is only a build-time directory marker.
    (resources / "python/lib/python3.12/lib-dynload/.empty").unlink(missing_ok=True)
    for path in (resources / "python").rglob("*"):
        if not path.is_symlink():
            path.chmod(path.stat().st_mode & 0o755)


def short_version(version):
    # Keep the full build in CFBundleVersion and the installer receipt.
    return ".".join(version.split(".")[:3])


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
    for name in ("jf_browser.py", "jf_backup.py", "jf_repair.py", "ui/repair.js", "jf_updates.py", "jf_navigation.py", "i18n.py", "ui/index.html", "LICENSE"):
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
                CFBundleShortVersionString=short_version(version), CFBundleIconFile="Editor.icns",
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
            CFBundleShortVersionString="{short_version(version)}" path="./{NAME}.app"/>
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
