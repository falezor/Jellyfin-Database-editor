"""Desktop updater. The UI can request actions, never supply a URL or command."""
import hashlib
import json
import os
from pathlib import Path
import platform
import re
import subprocess
import sys
import tempfile
import threading
import time
from urllib.parse import urlsplit
from urllib.request import build_opener, HTTPRedirectHandler, Request

REPO = 'falezor/Jellyfin-Database-editor'
API = f'https://api.github.com/repos/{REPO}/releases/latest'
DAY = 86400
MAX_FILE = 512 * 1024 * 1024
INSTALLERS = ('windows', 'deb', 'pkg')
RESTART_EXIT = 73

# Only the installer runs elevated. Keep the helper and the new UI in the
# original user session. All paths are data, never interpolated into code.
WINDOWS_UPDATE = r"""
$ErrorActionPreference = 'Stop'
function Write-UpdateResult([string]$Result) {
    try {
        $folder = Join-Path ([Environment]::GetFolderPath('LocalApplicationData')) 'JellyfinDBEditor'
        [void][IO.Directory]::CreateDirectory($folder)
        $log = Join-Path $folder 'updates.log'
        $line = '{0:u} target={1} result={2}' -f [DateTime]::UtcNow,$env:JF_TARGET,$Result
        Add-Content -LiteralPath $log -Value $line -Encoding UTF8
    } catch { }
}
Write-UpdateResult 'started'
try {
    foreach ($id in @($env:JF_BACKEND, $env:JF_LAUNCHER)) {
        $process = Get-Process -Id ([int]$id) -ErrorAction SilentlyContinue
        if ($process -and !$process.WaitForExit(60000)) { throw 'Editor is still running.' }
    }
    $stream = [IO.File]::OpenRead($env:JF_INSTALLER)
    try {
        if ((Get-FileHash -InputStream $stream -Algorithm SHA256).Hash -ne $env:JF_HASH) {
            throw 'SHA-256 mismatch.'
        }
        $setup = Start-Process -FilePath $env:JF_INSTALLER -ArgumentList '/S' -Verb RunAs -Wait -PassThru
        if ($setup.ExitCode -ne 0) {
            $result = switch ($setup.ExitCode) {
                40 { 'staging-failed' }
                41 { 'rolled-back' }
                42 { 'recovery-incomplete' }
                default { 'installer-exit-' + $setup.ExitCode }
            }
            Write-UpdateResult $result
            throw $result
        }
    } finally { $stream.Dispose() }
    $info = [Diagnostics.FileVersionInfo]::GetVersionInfo($env:JF_EDITOR)
    if ($info.ProductVersion -ne $env:JF_TARGET) { throw 'Unexpected editor version.' }
    Start-Process -FilePath $env:JF_EDITOR -WorkingDirectory ([IO.Path]::GetDirectoryName($env:JF_EDITOR))
    Write-UpdateResult 'installed-and-launched'
} catch {
    Write-UpdateResult ('failed-' + $_.Exception.GetType().Name)
    Add-Type -AssemblyName System.Windows.Forms
    [void][Windows.Forms.MessageBox]::Show(($_.Exception.Message + [Environment]::NewLine + $env:JF_INSTALLER), 'Jellyfin DB Editor - Update')
    exit 1
}
"""


class InvalidRelease(ValueError):
    pass


# Pin raw Ed25519 public keys here before distributing a release.
# During rotation, ship both keys in a transition release signed by the old key.
UPDATE_KEYS = ("7d73d706103c24e550b2fc72efc2a5825060f21913917a6518b8dd730b9d62e8",)


def signature_message(version, name, size, digest):
    return f"JF-UPDATE-1\n{REPO}\n{version}\n{name}\n{size}\n{digest}\n".encode("ascii")


def verify_update(signature, version, name, size, digest):
    if not UPDATE_KEYS or len(signature) != 64:
        raise ValueError("Missing update trust key or signature")
    try:
        from cryptography.exceptions import InvalidSignature
        from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
    except ImportError as exc:
        raise ValueError("Update verification requires cryptography") from exc
    message = signature_message(version, name, size, digest)
    for key in UPDATE_KEYS:
        try:
            Ed25519PublicKey.from_public_bytes(bytes.fromhex(key)).verify(signature, message)
            return
        except InvalidSignature:
            continue
    raise ValueError("Untrusted update signature")


def version(value, *, stable=False):
    """Local X.Y.Z.N builds sort after X.Y.Z and before the next patch."""
    if not isinstance(value, str) or not re.fullmatch(r'v?[0-9]{1,6}(?:\.[0-9]{1,6}){2,3}', value):
        raise InvalidRelease()
    parts = tuple(map(int, value.lstrip('v').split('.')))
    if stable and len(parts) != 3:
        raise InvalidRelease()
    return parts


def distribution():
    if os.name == 'nt' and getattr(sys, 'frozen', False):
        return 'windows' if (Path(sys.executable).parent / 'Uninstall.exe').is_file() else 'portable'
    if sys.platform == 'darwin' and '.app/Contents/' in __file__:
        return 'pkg'
    if sys.platform.startswith('linux'):
        if os.environ.get('APPIMAGE'):
            return 'appimage'
        if Path(__file__).parent == Path('/usr/share/jellyfin-db-editor'):
            return 'deb'
    return 'source'


def filenames(kind, v):
    lower = 'jellyfin-db-editor_' + v
    upper = 'Jellyfin-DB-Editor-' + v
    arch = platform.machine().lower()
    if kind == 'windows':
        return [lower + suffix for suffix in ('_windows_x64_setup.exe', '_windows_x86_x64_setup.exe')]
    if kind == 'portable':
        return [lower + '_windows_x64_portable.zip']
    if kind == 'pkg' and arch in ('arm64', 'x86_64'):
        return [upper + '-macOS-' + arch + '.pkg']
    if kind == 'appimage' and arch in ('x86_64', 'amd64'):
        return [upper + '-x86_64.AppImage']
    if kind == 'deb':
        return [lower + '.deb']
    return [lower + '.zip'] if kind == 'source' else []


class GitHubRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        dest = urlsplit(newurl)
        if dest.scheme != 'https' or dest.netloc not in (
                'release-assets.githubusercontent.com', 'objects.githubusercontent.com'):
            raise InvalidRelease()
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def request(url):
    req = Request(url, headers={'User-Agent': 'Jellyfin-DB-Editor', 'Accept':
                  'application/vnd.github+json' if url == API else 'application/octet-stream'})
    return build_opener(GitHubRedirect()).open(req, timeout=15)


def latest(current, kind):
    with request(API) as response:
        raw = response.read(1024 * 1024 + 1)
    if len(raw) > 1024 * 1024:
        raise InvalidRelease()
    data = json.loads(raw)
    if not isinstance(data, dict) or data.get('draft') is not False or data.get('prerelease') is not False:
        raise InvalidRelease()
    tag = data.get('tag_name')
    newer = version(tag, stable=True) > version(current)
    v = tag.lstrip('v')
    result = dict(version=v, newer=newer, notes=str(data.get('body') or '')[:12000])
    if not newer:
        return result
    for name in filenames(kind, v):
        url = f'https://github.com/{REPO}/releases/download/{tag}/{name}'
        for asset in data.get('assets', []):
            if asset.get('name') != name:
                continue
            digest = asset.get('digest')
            size = asset.get('size')
            if (asset.get('browser_download_url') == url and asset.get('state') == 'uploaded'
                    and type(size) is int and 0 < size <= MAX_FILE
                    and re.fullmatch(r'sha256:[a-f0-9]{64}', str(digest))):
                result.update(name=name, size=size, digest=digest[7:], url=url)
                return result
    return result


def download(asset, folder, progress):
    folder.mkdir(parents=True, exist_ok=True)
    with request(asset['url'] + '.sig') as response:
        signature = response.read(65)
    verify_update(signature, asset['version'], asset['name'], asset['size'], asset['digest'])
    target = Path(tempfile.mkdtemp(prefix='Jellyfin-DB-Editor-', dir=folder))
    path = target / asset['name']
    part = target / 'download.part'
    digest = hashlib.sha256()
    count = 0
    try:
        with request(asset['url']) as response, part.open('xb') as out:
            while True:
                block = response.read(256 * 1024)
                if not block:
                    break
                count += len(block)
                if count > asset['size']:
                    raise InvalidRelease()
                digest.update(block)
                out.write(block)
                progress(count)
        if count != asset['size'] or digest.hexdigest() != asset['digest']:
            raise InvalidRelease()
        part.replace(path)
        if path.suffix == '.AppImage':
            path.chmod(0o700)
        return path
    except Exception:
        part.unlink(missing_ok=True)
        target.rmdir()
        raise


def launch(path, digest, kind, target=None):
    # Recheck the file at handoff. Windows setup must wait for the frozen
    # launcher and its backend to release the executables in Program Files.
    if kind not in INSTALLERS or path.is_symlink() or not path.is_file():
        raise InvalidRelease()
    check = hashlib.sha256()
    with path.open('rb') as src:
        for chunk in iter(lambda: src.read(1024 * 1024), b''):
            check.update(chunk)
    if check.hexdigest() != digest:
        raise InvalidRelease()
    if kind == 'windows':
        shell = Path(os.environ['SystemRoot']) / 'System32/WindowsPowerShell/v1.0/powershell.exe'
        version(target, stable=True)
        env = dict(os.environ, JF_BACKEND=str(os.getpid()), JF_LAUNCHER=str(os.getppid()),
                   JF_INSTALLER=str(path), JF_HASH=digest, JF_EDITOR=sys.executable,
                   JF_TARGET=target, PYINSTALLER_RESET_ENVIRONMENT='1')
        for key in ('JF_QUIT_FILE', 'JF_URL_FILE', 'JF_LOG_FILE'):
            env.pop(key, None)
        subprocess.Popen([str(shell), '-NoProfile', '-NonInteractive', '-Command', WINDOWS_UPDATE],
                         cwd=str(shell.parent), env=env, creationflags=subprocess.CREATE_NO_WINDOW, stdin=subprocess.DEVNULL,
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    else:
        subprocess.Popen(['/usr/bin/open' if kind == 'pkg' else '/usr/bin/xdg-open', str(path)],
                         stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                         start_new_session=True)


class Updater:
    def __init__(self, current, cache, folder, kind=None):
        self.current = current
        self.cache = Path(cache)
        self.folder = Path(folder)
        self.kind = kind or distribution()
        self.lock = threading.RLock()
        self.phase = 'idle'
        self.error = ''
        self.done = 0
        self.path = None
        self.armed = False
        self.asset = {}
        self.last = 0
        self.enabled = True
        self.saved = True
        try:
            data = json.loads(self.cache.read_text(encoding='utf-8'))
            self.enabled = data.get('enabled') is not False
            self.last = max(0, int(data.get('last', 0)))
            if data.get('current') == current and data.get('kind') == self.kind:
                cached = data.get('asset')
                self.asset = cached if isinstance(cached, dict) else {}
                if self.asset:
                    self.asset['newer'] = version(self.asset['version'], stable=True) > version(current)
                self.error = 'offline' if data.get('failed') else ''
            else:
                self.last = 0
        except (OSError, ValueError, TypeError, KeyError, AttributeError, OverflowError):
            self.asset = {}
            self.last = 0

    def save(self):
        try:
            self.cache.parent.mkdir(parents=True, exist_ok=True)
            with tempfile.NamedTemporaryFile('w', encoding='utf-8', dir=self.cache.parent,
                                             delete=False) as out:
                json.dump(dict(current=self.current, kind=self.kind, enabled=self.enabled,
                               last=self.last, asset=self.asset, failed=bool(self.error)), out)
            try:
                os.replace(out.name, self.cache)
            finally:
                Path(out.name).unlink(missing_ok=True)
            self.saved = True
        except OSError:
            self.saved = False

    def status(self):
        with self.lock:
            a = self.asset
            return dict(current=self.current, kind=self.kind, enabled=self.enabled, saved=self.saved,
                        last=self.last, phase=self.phase, error=self.error, done=self.done,
                        available=bool(a.get('newer')), latest=a.get('version'), notes=a.get('notes'),
                        name=a.get('name'), size=a.get('size'), path=str(self.path or ''),
                        armed=self.armed)

    def start(self, action):
        with self.lock:
            if self.phase != 'idle' or self.armed:
                return
            if action == 'auto' and (not self.enabled or 0 <= time.time() - self.last < DAY):
                return
            if action == 'download' and not (self.asset.get('newer') and self.asset.get('name')):
                raise InvalidRelease()
            self.error = ''
            self.done = 0
            self.phase = 'downloading' if action == 'download' else 'checking'
            threading.Thread(target=self.worker, args=(action,), daemon=True).start()

    def worker(self, action):
        try:
            # Cached metadata is display-only. Never execute or fetch a cached URL.
            asset = latest(self.current, self.kind)
            with self.lock:
                changed = asset != self.asset
                if changed:
                    self.path = None
                self.asset = asset
                self.last = int(time.time())
                self.save()
            if action == 'download':
                if changed:
                    raise InvalidRelease()
                path = download(asset, self.folder, self.progress)
                with self.lock:
                    self.path = path
        except Exception as exc:
            with self.lock:
                self.error = ('invalid' if isinstance(exc, (ValueError, KeyError, TypeError))
                              else 'download_error' if action == 'download' else 'offline')
                if action != 'download':
                    self.last = int(time.time())
                    self.save()
        finally:
            with self.lock:
                self.phase = 'idle'

    def progress(self, count):
        with self.lock:
            self.done = count

    def log_handoff(self, result):
        # Record only the selected version and the handoff, never tokens or URLs.
        target = self.cache.with_name(self.cache.name + '.result')
        try:
            self.cache.parent.mkdir(parents=True, exist_ok=True)
            with tempfile.NamedTemporaryFile('w', dir=self.cache.parent, delete=False) as out:
                json.dump(dict(time=int(time.time()), current=self.current, kind=self.kind,
                               target=self.asset['version'], result=result), out)
            try:
                os.replace(out.name, target)
            finally:
                Path(out.name).unlink(missing_ok=True)
        except OSError:
            self.saved = False

    def finish(self):
        with self.lock:
            if self.armed and self.path and self.phase == 'idle':
                self.armed = False
                try:
                    launch(self.path, self.asset['digest'], self.kind, self.asset['version'])
                except (ValueError, OSError, subprocess.SubprocessError):
                    self.log_handoff('handoff-failed')
                    raise
                self.log_handoff('installer-started')
