#!/usr/bin/env python3
"""
jf_browser.py - przeglądarka i czyszczarka jellyfin.db (tylko filmy i seriale).

Uruchomienie (dodatkowe uprawnienia tylko do operacji, które ich wymagają):
    python3 jf_browser.py
    # przeglądarka otworzy się sama: http://127.0.0.1:8099

Jak to działa (oryginał jest bezpieczny):
  * program kopiuje oryginalną bazę do katalogu tymczasowego i pracuje WYŁĄCZNIE na kopii roboczej,
  * "Usuń zaznaczone" kasuje wpisy tylko w kopii roboczej,
  * "Odśwież z oryginału" odrzuca zmiany i pobiera świeżą, niezmodyfikowaną bazę,
  * "Upload" podmienia bazę Jellyfina na kopię roboczą; opcjonalnie (fistaszek) robi najpierw
    kopię zapasową oryginału obok niego: jellyfin.db-2026-11-12_22-45-10.bak
Pliki mediów nigdy nie są ruszane.

Platformy:
  * Linux: pełne wsparcie (sudo, systemd/Docker, /proc, fstab, lsblk).
  * Windows: program działa na uprawnieniach użytkownika; operacje wymagające administratora
    (usługa Jellyfina, zapis chronionej bazy, .bak) uruchamiają jednorazowy pomocnik przez UAC
    (win_elevation.py). systemctl/lsblk nie są używane, ścieżki mają format C:\\...,
    wybór pliku działa przez tkinter.
  * macOS: brak /proc (tylko brak folderu), sudo działa jak na Linuksie,
    sterowanie usługą systemd jest niedostępne.
"""
import argparse
import difflib
import http.client
import ipaddress
import jf_backup
import jf_repair
import jf_updates
import json
import gzip
import hashlib
import math
import base64
import io
import ssl
import os
import queue
import re
import secrets
import shutil
import signal
import socket
import sqlite3
import stat
import subprocess
import sys
import tempfile
import threading
import time
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor, as_completed
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, quote, unquote, urlparse

try:
    import win_elevation as welev
except Exception:  # pragma: no cover - only used on Windows
    welev = None

APP_VERSION = '1.0.5'

IMG_TYPES = {0: 'Primary', 1: 'Art', 2: 'Backdrop', 3: 'Banner', 4: 'Logo', 5: 'Thumb',
             6: 'Disc', 7: 'Box', 8: 'Screenshot', 9: 'Menu', 10: 'Chapter',
             11: 'BoxRear', 12: 'Profile'}

LIB_TYPE = "COALESCE(Type, '') LIKE '%.CollectionFolder' OR COALESCE(Type, '') = 'CollectionFolder'"
# Specialized folders, generated views and the detached UserData record belong to Jellyfin.
INTERNAL_VIEWS_PATH = '%metadatapath%/views'
USER_DATA_PLACEHOLDER_ID = '00000000-0000-0000-0000-000000000001'
USER_DATA_PLACEHOLDER_COMPACT_ID = USER_DATA_PLACEHOLDER_ID.replace('-', '')
SYSTEM_ITEM = (
    "(LOWER(COALESCE(Type, '')) LIKE '%_folder' AND LOWER(COALESCE(Type, '')) NOT LIKE '%.folder') "
    "OR LOWER(COALESCE(Type, '')) IN ('userview', 'placeholder') OR LOWER(COALESCE(Type, '')) LIKE '%.userview' "
    f"OR COALESCE(Id, '') IN ('{USER_DATA_PLACEHOLDER_ID}', '{USER_DATA_PLACEHOLDER_COMPACT_ID}') "
    f"OR (LOWER(REPLACE(COALESCE(Path, ''), CHAR(92), '/')) || '/') GLOB '{INTERNAL_VIEWS_PATH}/*'"
)

STAT_CACHE = {}      # ścieżka -> (czas sprawdzenia, istnieje True/False/None)
STAT_TTL = 8.0
STATE = {'con': None, 'tmp': None, 'src': None, 'orig': None, 'work': None,
         'dirty': 0, 'sig': None, 'problems': None, 'pmap': None, 'libs': None, 'roots': [],
         'kind': 'path', 'label': None, 'nodb_reason': None, 'unreadable': 0, 'deleted': [], 'edited': [], 'loading': False,
         'setup': False, 'sqljob': None, 'job': None, 'dialog': True,
         'session_id': secrets.token_hex(8), 'anchor_id': None, 'session_bak': None,
         'bak_cleanup': None, 'bak_prompt': None, 'nodb_reason_key': None, 'nodb_reason_args': {}}
CFG = {'service_check': True, 'token': secrets.token_hex(16)}


def app_dir():
    """Katalog, w którym fizycznie leży program (skrypt, .exe lub AppImage)."""
    ai = os.environ.get('APPIMAGE')
    if ai:
        return os.path.dirname(os.path.abspath(ai))
    if getattr(sys, 'frozen', False):
        return os.path.dirname(os.path.abspath(sys.executable))
    return os.path.dirname(os.path.abspath(__file__))


DATA_DIR = app_dir()
TMP_DIR = os.path.join(DATA_DIR, 'tmp')
HISTORY_DIR = os.path.join(DATA_DIR, 'history')
HISTORY_INDEX = os.path.join(HISTORY_DIR, 'index.json')


def _default_log_path():
    base = os.environ.get('LOCALAPPDATA') or os.path.expanduser('~')
    return os.path.join(base, 'JellyfinDBEditor', 'logs', 'app.log')


def setup_streams():
    """Windowed Windows builds have no console; keep print() working.

    In a frozen windowed EXE stdout/stderr may be None. Redirect them to a
    UTF-8 log file (or devnull) and force UTF-8 on streams inherited from a
    console whose code page cannot encode Polish characters.
    """
    logf = os.environ.get('JF_LOG_FILE')
    frozen = getattr(sys, 'frozen', False)
    if not logf and frozen:
        logf = _default_log_path()
    sink = None
    if logf and (frozen or sys.stdout is None or sys.stderr is None):
        try:
            os.makedirs(os.path.dirname(logf), exist_ok=True)
            sink = open(logf, 'a', encoding='utf-8', buffering=1)
        except OSError:
            sink = None
    if sink is None and (sys.stdout is None or sys.stderr is None):
        try:
            sink = open(os.devnull, 'w', encoding='utf-8')
        except OSError:
            sink = None
    if sink is not None:
        if logf or sys.stdout is None:
            sys.stdout = sink
        if logf or sys.stderr is None:
            sys.stderr = sink
    for stream in (sys.stdout, sys.stderr):
        if stream is None:
            continue
        try:
            stream.reconfigure(encoding='utf-8', errors='replace')
        except (AttributeError, OSError, ValueError):
            pass


def dialog_available():
    try:
        import tkinter  # noqa: F401
    except Exception:
        return False
    if os.name == 'posix' and sys.platform != 'darwin':
        if not (os.environ.get('DISPLAY') or os.environ.get('WAYLAND_DISPLAY')):
            return False
    return True


def dir_writable(path):
    try:
        if os.name == 'nt':
            # tempfile retries ACL denials up to TMP_MAX times on Windows.
            # One exclusive attempt, with deletion tied to our own handle.
            name = os.path.join(path, '.jfb-write-' + secrets.token_hex(16))
            flags = os.O_CREAT | os.O_EXCL | os.O_WRONLY | os.O_TEMPORARY | os.O_BINARY
            fd = os.open(name, flags, 0o600)
            try:
                return os.write(fd, b'ok') == 2
            finally:
                os.close(fd)
        with tempfile.NamedTemporaryFile(dir=path, prefix='.jfb-write-') as probe:
            probe.write(b'ok')
        return True
    except OSError:
        return False


def valid_data_dir(path):
    p = os.path.abspath(os.path.expanduser((path or '').strip()))
    if not p:
        raise ValueError(tr('e_dir_missing'))
    if os.path.dirname(p) == p:
        raise ValueError(tr('e_dir_root'))
    home = os.path.abspath(os.path.expanduser('~'))
    if os.path.normcase(p) == os.path.normcase(home):
        raise ValueError(tr('e_dir_home'))
    if not os.path.exists(p):
        try:
            os.makedirs(p, exist_ok=True)
        except OSError:
            raise ValueError(tr('e_dir_missing'))
    if not os.path.isdir(p):
        raise ValueError(tr('e_dir_missing'))
    try:
        os.makedirs(os.path.join(p, 'tmp', 'history'), exist_ok=True)
    except OSError:
        raise ValueError(tr('e_dir_write'))
    if not dir_writable(p):
        raise ValueError(tr('e_dir_write'))
    return p


def suggested_dir():
    cand = app_dir()
    if os.path.isdir(cand) and dir_writable(cand):
        return cand
    return os.path.join(os.path.expanduser('~'), 'JellyfinDBeditor')


def init_data_dir():
    """Folder danych: zapisany w ustawieniach; bez niego program prosi o konfigurację (instalator)."""
    p = SETTINGS.get('data_dir')
    if p:
        try:
            chosen = valid_data_dir(p)
        except ValueError:
            chosen = None
        if chosen:
            configure_data_dir(chosen)
            migrate_history()
            try:
                os.makedirs(HISTORY_DIR, exist_ok=True)
            except OSError:
                pass
            STATE['setup'] = False
            return chosen
    STATE['setup'] = True
    return None


def configure_data_dir(path):
    global DATA_DIR, TMP_DIR, HISTORY_DIR, HISTORY_INDEX
    DATA_DIR = os.path.abspath(path)
    TMP_DIR = os.path.join(DATA_DIR, 'tmp')
    HISTORY_DIR = os.path.join(DATA_DIR, 'history')
    HISTORY_INDEX = os.path.join(HISTORY_DIR, 'index.json')


def migrate_history():
    """Przenosi starą historię z tmp/history do history/ (nowe miejsce)."""
    old = os.path.join(TMP_DIR, 'history')
    if not os.path.isdir(old):
        return
    try:
        os.makedirs(HISTORY_DIR, exist_ok=True)
        for name in os.listdir(old):
            src = os.path.join(old, name)
            dst = os.path.join(HISTORY_DIR, name)
            if not os.path.exists(dst):
                shutil.move(src, dst)
        os.rmdir(old)
    except OSError:
        pass


def work_tmp():
    os.makedirs(TMP_DIR, exist_ok=True)
    return TMP_DIR


def cleanup_stale_sessions(max_age=24 * 3600):
    """Usuwa stare kopie sesji/uploadów z tmp (po SIGKILL/awarii); aktywne sesje mają świeży mtime."""
    now = time.time()
    removed = 0
    try:
        entries = list(os.scandir(TMP_DIR))
    except OSError:
        return 0
    for e in entries:
        if not e.name.startswith(('jfdb_', 'jfup_', 'jfexp_', 'import_')):
            continue
        try:
            if now - e.stat().st_mtime < max_age:
                continue
            if e.is_dir():
                shutil.rmtree(e.path, ignore_errors=True)
            else:
                os.remove(e.path)
            removed += 1
        except OSError:
            pass
    return removed


LOCK = threading.Lock()
BACKUP_LOCK = threading.RLock()
NODB_OK = ('/', '/api/info', '/api/priv', '/api/jellyfin', '/api/service', '/api/open', '/api/load', '/api/reload',
           '/api/pick', '/api/history', '/api/settings', '/api/setup', '/api/pickdir', '/api/import-sql', '/api/sqljob',
           '/api/job', '/api/backups', '/api/import-backup', '/api/pickpath', '/api/openfolder', '/api/updates')

from i18n import LANGS, LANG_NAMES, TEXT, tr, status_short, status_long, reason_text, set_lang


# ---------- wykrywanie działającego Jellyfina (GET /System/Info/Public) ----------

SETTINGS = {}                 # trwałe ustawienia (np. jf_port), plik JSON w katalogu konfiguracji użytkownika
JF = {'state': 'unknown', 'port': 8096, 'source': 'domyślny', 'info': None, 'detail': ''}


def _sudo_user_home():
    user = os.environ.get('SUDO_USER')
    if user and getattr(os, 'geteuid', lambda: 1)() == 0:
        try:
            import pwd
            pw = pwd.getpwnam(user)
            return pw.pw_dir, pw.pw_uid, pw.pw_gid
        except (KeyError, ImportError):
            pass
    return None


def config_path():
    p = os.environ.get('JF_BROWSER_CONFIG')
    if p:
        return p
    cached = CFG.get('config')
    if cached:
        return cached
    local = os.path.join(app_dir(), 'jf_browser.settings.json')
    if os.path.isdir(app_dir()) and dir_writable(app_dir()):
        CFG['config'] = local
        return local
    su = _sudo_user_home()
    base = os.path.join(su[0], '.config') if su else (
        os.environ.get('XDG_CONFIG_HOME') or os.path.join(os.path.expanduser('~'), '.config'))
    CFG['config'] = os.path.join(base, 'jf_browser', 'settings.json')
    return CFG['config']


def load_settings():
    try:
        with open(config_path(), encoding='utf-8') as f:
            d = json.load(f)
        if isinstance(d, dict):
            SETTINGS.update(d)
    except (OSError, ValueError):
        pass


def save_settings():
    """Zwraca True, jeśli zapisano na dysku."""
    path = config_path()
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, 'w', encoding='utf-8') as f:
            json.dump(SETTINGS, f, indent=1)
        su = _sudo_user_home()
        if su:  # pod sudo plik ma należeć do zwykłego użytkownika, nie do roota
            for p in (os.path.dirname(path), path):
                try:
                    os.chown(p, su[1], su[2])
                except OSError:
                    pass
        return True
    except OSError:
        return False


def read_network_xml():
    """Port i BaseUrl z network.xml Jellyfina (działa też, gdy serwer jest wyłączony)."""
    cands = []
    src = STATE.get('src')
    if src and STATE.get('kind') == 'path':
        cands.append(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(src))), 'config', 'network.xml'))
    cands += ['/etc/jellyfin/network.xml', '/var/lib/jellyfin/config/network.xml']
    if os.name == 'nt':
        program_data = os.environ.get('ProgramData') or r'C:\ProgramData'
        cands.append(os.path.join(program_data, 'Jellyfin', 'Server', 'config', 'network.xml'))
    for pth in cands:
        try:
            root = ET.parse(pth).getroot()
            port = int(root.findtext('InternalHttpPort'))
        except (OSError, ET.ParseError, TypeError, ValueError):
            continue
        base = (root.findtext('BaseUrl') or '').strip().rstrip('/')
        if base and not base.startswith('/'):
            base = '/' + base
        return port, base, pth
    return None


def jf_probe(port, base='', timeout=1.0, host='127.0.0.1'):
    """Rozróżnia odpowiedź HTTP od braku połączenia lub przerwanego żądania."""
    conn = http.client.HTTPConnection(host, port, timeout=timeout)
    try:
        conn.request('GET', base + '/System/Info/Public', headers={'Accept': 'application/json'})
        r = conn.getresponse()
        body = r.read(65536)
    except ConnectionRefusedError:
        return 'refused', None
    except (socket.timeout, TimeoutError):
        return 'timeout', None
    except (OSError, http.client.HTTPException):
        return 'unavailable', None
    finally:
        conn.close()
    try:
        d = json.loads(body.decode('utf-8', 'replace'))
    except ValueError:
        d = None
    if r.status == 200 and isinstance(d, dict) and d.get('Version') and (d.get('ProductName') or d.get('ServerName')):
        return 'jellyfin', {k: d.get(k) for k in ('Version', 'ServerName', 'ProductName', 'Id', 'LocalAddress')}
    return 'other', f'HTTP {r.status}'


def jf_detect(only_port=None):
    """Kolejność: port podany jawnie > network.xml > ostatnio wykryty > 8096."""
    nx = read_network_xml()
    xml_base = nx[1] if nx else ''
    configured = CFG.get('jf_port_override') or SETTINGS.get('jf_port')
    cands = []
    if only_port:
        cands.append((only_port, tr('src_manual')))
    elif configured:
        cands.append((int(configured), tr('src_saved')))
    else:
        if nx:
            cands.append((nx[0], 'network.xml'))
        last_port = SETTINGS.get('jf_last_port')
        if type(last_port) is int and 1 <= last_port <= 65535:
            cands.append((last_port, tr('src_detected')))
        cands.append((8096, tr('src_default')))
    primary_port, primary_source = cands[0]
    seen, wrong = set(), None
    for port, source in cands:
        if port in seen:
            continue
        seen.add(port)
        st, data = jf_probe(port, xml_base)
        if st == 'jellyfin':
            remember_jf_server(data, port if only_port is None else None)
            return {'state': 'running', 'port': port, 'source': source, 'info': data, 'detail': ''}
        if st == 'other' and port == primary_port:
            wrong = data
    if wrong is not None:
        service = win_service_status() if only_port is None else None
        if not service or not (service['stopped'] or service['stop_pending']):
            return {'state': 'wrong', 'port': primary_port, 'source': primary_source, 'info': None, 'detail': wrong}
    return {'state': 'off', 'port': primary_port, 'source': primary_source, 'info': None, 'detail': ''}


def connection_status():
    # The Windows service may answer with a startup page before its JSON API is ready.
    # This grace period is for display only. Never relax the checks before writing.
    result = jf_detect()
    if time.monotonic() < CFG.get('restart_until', 0):
        if result['state'] == 'running':
            CFG.pop('restart_until', None)
        elif result['state'] == 'off' or result.get('detail') == 'HTTP 200':
            return dict(result, state='starting', detail='')
    return result


def ensure_jf_stopped():
    """Blokuje zapis do oryginalu, gdy Jellyfin dziala (gdy wlaczony service_check)."""
    if not CFG['service_check']:
        return
    if shutil.which('systemctl'):
        try:
            if subprocess.run(['systemctl', 'is-active', '--quiet', 'jellyfin'],
                              stderr=subprocess.DEVNULL).returncode == 0:
                raise RuntimeError(tr('e_jf_running_unit'))
        except OSError:
            pass
    st = jf_detect()
    if st['state'] == 'running':
        raise RuntimeError(tr('e_jf_running_port', port=st['port'], ver=st['info']['Version']))


def listening_ports():
    ports = set()
    for f in ('/proc/net/tcp', '/proc/net/tcp6'):
        try:
            with open(f, encoding='utf-8') as fh:
                next(fh, None)
                for line in fh:
                    p = line.split()
                    if len(p) > 3 and p[3] == '0A':  # LISTEN
                        ports.add(int(p[1].rsplit(':', 1)[1], 16))
        except (OSError, ValueError):
            pass
    return sorted(ports)


def jf_scan():
    """Szuka Jellyfina wśród lokalnie nasłuchujących portów (GET tylko na 127.0.0.1), równolegle."""
    nx = read_network_xml()
    base = nx[1] if nx else ''
    ports = [p for p in listening_ports()[:300] if p != CFG.get('own_port')]
    if not ports:
        return None
    with ThreadPoolExecutor(max_workers=min(32, len(ports))) as ex:
        futs = {ex.submit(jf_probe, p, base, 0.5): p for p in ports}
        for f in as_completed(futs):
            try:
                st, data = f.result()
            except Exception:
                continue
            if st == 'jellyfin':
                return futs[f], data
    return None


def remember_jf_server(info, port=None):
    v = str((info or {}).get('Version') or '').strip()
    changed = False
    if v and SETTINGS.get('jf_version') != v:
        SETTINGS['jf_version'] = v
        changed = True
    if port is not None and SETTINGS.get('jf_last_port') != port:
        SETTINGS['jf_last_port'] = port
        changed = True
    if changed:
        try:
            save_settings()
        except OSError:
            pass


def api_jellyfin(body):
    action = (body or {}).get('action')
    if action == 'scan':
        r = jf_scan()
        if r:
            remember_jf_server(r[1])
        return {'found': r[0] if r else None, 'info': r[1] if r else None}
    try:
        port = int(body.get('port'))
    except (TypeError, ValueError):
        raise ValueError(tr('e_port_range'))
    if not 1 <= port <= 65535:
        raise ValueError(tr('e_port_range'))
    if action == 'test':
        return jf_detect(port)
    if action == 'save':
        CFG.pop('jf_port_override', None)
        SETTINGS['jf_port'] = port
        persisted = save_settings()
        res = jf_detect(port)
        JF.update(res)
        return dict(res, persisted=persisted)
    raise ValueError(tr('e_unknown_action'))


# ---------- uprawnienia: LIMITED / ADMIN (sudo) ----------

class NeedAdmin(RuntimeError):
    """Operacja wymaga uprawnień administratora (tryb ADMIN)."""


IS_ROOT = getattr(os, 'geteuid', lambda: 1)() == 0 and not os.environ.get('JF_FORCE_LIMITED')


def windows_admin():
    """Czy proces na Windows działa z podniesionymi uprawnieniami (UAC)."""
    if os.name != 'nt':
        return False
    try:
        import ctypes
        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    except Exception:
        return False


IS_WIN_ADMIN = windows_admin() and not os.environ.get('JF_FORCE_LIMITED')
SUDO = os.environ.get('JF_SUDO_CMD') or 'sudo'
IDLE_LIMIT = 15 * 60   # po tylu sekundach bezczynności sesja ADMIN wygasa
PRIV = {'proc': None, 'q': None, 'last': 0.0, 'seq': 0, 'nopw': None, 'nopw_t': 0.0}
PRIV_LOCK = threading.RLock()

# Kod współdzielony: używany lokalnie i w procesie pomocniczym uruchamianym przez sudo.
_SHARED_SRC = r"""
def expand_short_path(path):
    # Expand DOS aliases (e.g. RUNNER~1) without resolving symlinks or junctions.
    # Never probe a network share or a device path while checking image roots.
    if os.name == 'nt' and '~' in path and re.match(r'^[A-Za-z]:\\', path):
        import ctypes
        buf = ctypes.create_unicode_buffer(32768)
        size = ctypes.windll.kernel32.GetLongPathNameW(path, buf, len(buf))
        if 0 < size < len(buf):
            return buf.value
    return path


def image_bytes(path, roots):
    # Only the launcher supplies trusted directories. Never trust paths in SQLite.
    if not isinstance(path, str) or not path or '\x00' in path:
        return None
    if roots is not None:
        if not os.path.isabs(path) or '..' in path.replace('\\', '/').split('/'):
            return None
        name = os.path.normcase(expand_short_path(os.path.abspath(path)))
        if not any(name.startswith(root + os.sep) for root in roots):
            return None
        path = os.path.realpath(name, strict=True)
        if not any(os.path.normcase(path).startswith(root + os.sep) for root in roots):
            return None
    limit = 50 * 1024**2
    st = os.stat(path)
    if not stat.S_ISREG(st.st_mode) or not 0 < st.st_size <= limit:
        return None
    fd = os.open(path, os.O_RDONLY | getattr(os, 'O_BINARY', 0) |
                 getattr(os, 'O_NONBLOCK', 0) | getattr(os, 'O_NOFOLLOW', 0))
    with os.fdopen(fd, 'rb') as f:
        if not os.path.samestat(st, os.fstat(fd)):
            return None
        if roots is not None:
            if sys.platform.startswith('linux'):
                final = os.readlink('/proc/self/fd/%s' % fd)
            elif os.name == 'nt':
                import msvcrt, ctypes
                buf = ctypes.create_unicode_buffer(32768)
                n = ctypes.windll.kernel32.GetFinalPathNameByHandleW(
                    ctypes.c_void_p(msvcrt.get_osfhandle(fd)), buf, len(buf), 0)
                if not 0 < n < len(buf):
                    return None
                final = buf.value.removeprefix('\\\\?\\')
                if final.startswith('UNC\\'):
                    final = '\\\\' + final[4:]
            else:
                final = os.path.realpath(path, strict=True)
                if not os.path.samestat(st, os.stat(final)):
                    return None
            if not any(os.path.normcase(final).startswith(root + os.sep) for root in roots):
                return None
        data = f.read(limit + 1)
        return data if len(data) <= limit else None


def stat1(p):
    # e: True / False / None (brak dostępu), d: katalog, n: katalog niepusty
    try:
        st = os.stat(p)
    except (FileNotFoundError, NotADirectoryError):
        return {'e': False}
    except OSError:
        return {'e': None}
    r = {'e': True, 'd': stat.S_ISDIR(st.st_mode), 's': st.st_size, 'm': st.st_mtime_ns,
         'mode': st.st_mode & 0o7777, 'u': st.st_uid, 'g': st.st_gid}
    if r['d']:
        try:
            r['n'] = any(True for _ in os.scandir(p))
        except OSError:
            r['n'] = None
    return r


def svc_cmd(kind, name, act):
    if act not in ('start', 'stop', 'restart', 'is-active', 'list') or not re.fullmatch(r'[A-Za-z0-9_.@-]*', name or ''):
        return None
    if kind == 'systemd' and act != 'list' and name:
        return ['systemctl', act, name]
    if kind == 'docker':
        if act == 'list':
            return ['docker', 'ps', '-a', '--format', '{{.Names}}\t{{.Image}}']
        if name and act == 'is-active':
            return ['docker', 'inspect', '-f', '{{.State.Running}}', name]
        if name:
            return ['docker', act, name]
    if kind == 'windows' and name and act in ('start', 'stop', 'is-active'):
        return ['sc.exe', 'query' if act == 'is-active' else act, name]
    return None
"""
exec(_SHARED_SRC)

# Proces pomocniczy działający jako root (przez sudo). Wykonuje tylko stały zestaw operacji:
# stat, odczyt pliku do katalogu tymczasowego, atomowy zapis, usunięcie, start/stop usługi.
HELPER_CODE = 'import base64, sys, os, stat, json, shutil, subprocess, re\n' + _SHARED_SRC + r"""
uid, gid = int(sys.argv[1]), int(sys.argv[2])
image_roots = json.loads(sys.argv[3])


def handle(q):
    op = q.get('op')
    if op == 'ping':
        return {'ok': True}
    if op == 'stat':
        return {'ok': True, 'r': [stat1(p) for p in q['paths']]}
    if op == 'image':
        data = image_bytes(q['src'], image_roots)
        return {'ok': bool(data), 'data': base64.b64encode(data or b'').decode('ascii')}
    if op == 'read':
        shutil.copyfile(q['src'], q['dst'])
        os.chown(q['dst'], uid, gid)
        os.chmod(q['dst'], 0o600)
        return {'ok': True}
    if op == 'install':
        dst = q['dst']
        tmp = dst + '.jfb-tmp'
        shutil.copyfile(q['src'], tmp)
        os.chmod(tmp, q['mode'])
        os.chown(tmp, q['uid'], q['gid'])
        fd = os.open(tmp, os.O_RDONLY)
        os.fsync(fd)
        os.close(fd)
        os.replace(tmp, dst)
        return {'ok': True}
    if op == 'remove':
        try:
            os.remove(q['path'])
        except FileNotFoundError:
            pass
        return {'ok': True}
    if op == 'svc':
        cmd = svc_cmd(q.get('kind'), q.get('name'), q.get('action'))
        if not cmd:
            return {'ok': False, 'err': 'niedozwolone polecenie'}
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=120)
        lim = 4000 if q.get('action') == 'list' else 400
        return {'ok': r.returncode == 0, 'rc': r.returncode, 'out': (r.stdout + r.stderr).strip()[-lim:]}
    return {'ok': False, 'err': 'nieznana operacja'}


print(json.dumps({'hello': 1}), flush=True)
for line in sys.stdin:
    try:
        q = json.loads(line)
    except ValueError:
        continue
    if not isinstance(q, dict):
        continue
    if q.get('op') == 'quit':
        break
    try:
        r = handle(q)
    except Exception as e:
        r = {'ok': False, 'err': repr(e)}
    r['id'] = q.get('id')
    print(json.dumps(r), flush=True)
"""


def sudo_available():
    if os.name == 'nt':
        return False
    return bool(shutil.which(SUDO))


def priv_alive():
    p = PRIV['proc']
    return bool(p) and p.poll() is None


def priv_mode():
    if IS_ROOT:
        return 'root'
    return 'admin' if priv_alive() else 'limited'


def _invalidate_fs_caches():
    STAT_CACHE.clear()
    STATE.update(libs=None, problems=None, pmap=None)


def _reader(p, qq):
    try:
        for line in p.stdout:
            try:
                qq.put(json.loads(line))
            except ValueError:
                pass
    finally:
        qq.put(None)


def priv_disable():
    with PRIV_LOCK:
        p, PRIV['proc'] = PRIV['proc'], None
        if p is not None and p.poll() is None:
            try:
                p.stdin.write(b'{"op": "quit"}\n')
                p.stdin.flush()
                p.stdin.close()
            except OSError:
                pass
            try:
                p.wait(3)
            except subprocess.TimeoutExpired:
                p.kill()
    _invalidate_fs_caches()


def priv_nopasswd():
    now = time.time()
    if PRIV['nopw'] is None or now - PRIV['nopw_t'] > 60:
        try:
            PRIV['nopw'] = subprocess.run([SUDO, '-n', 'true'], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                          stderr=subprocess.DEVNULL, timeout=5).returncode == 0
        except (OSError, subprocess.SubprocessError):
            PRIV['nopw'] = False
        PRIV['nopw_t'] = now
    return PRIV['nopw']


def priv_enable(password):
    """Włącza tryb ADMIN: hasło idzie wyłącznie na stdin polecenia sudo, nie jest nigdzie zapisywane."""
    if os.name == 'nt':
        raise RuntimeError(tr('e_admin_windows'))
    if IS_ROOT or priv_alive():
        return
    if not sudo_available():
        raise RuntimeError(tr('e_sudo_missing'))
    nopw = priv_nopasswd()
    wrong = tr('e_bad_sudo')
    if not nopw:
        try:
            v = subprocess.run([SUDO, '-S', '-p', '', '-v'], input=(password or '').encode('utf-8') + b'\n',
                               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=20)
        except (OSError, subprocess.SubprocessError):
            raise RuntimeError(wrong)
        if v.returncode != 0:
            raise RuntimeError(wrong)
    py = shutil.which('python3') or sys.executable
    cmd = [SUDO] + (['-n'] if nopw else ['-S', '-p', '']) + [py, '-u', '-c', HELPER_CODE,
                                                              str(os.getuid()), str(os.getgid()), json.dumps(IMAGE_ROOTS)]
    p = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    try:
        if not nopw:
            p.stdin.write((password or '').encode('utf-8') + b'\n')
            p.stdin.flush()
    except OSError:
        pass
    qq = queue.Queue()
    threading.Thread(target=_reader, args=(p, qq), daemon=True).start()
    threading.Thread(target=lambda: [None for _ in p.stderr], daemon=True).start()
    try:
        hello = qq.get(timeout=12)
    except queue.Empty:
        hello = None
    if not hello or not hello.get('hello'):
        try:
            p.kill()
        except OSError:
            pass
        raise RuntimeError(wrong)
    PRIV.update(proc=p, q=qq, last=time.time())
    _invalidate_fs_caches()


def priv_call(req, timeout=120):
    if not priv_alive():
        raise NeedAdmin(tr('e_need_admin'))
    with PRIV_LOCK:
        PRIV['seq'] += 1
        req = dict(req, id=PRIV['seq'])
        try:
            PRIV['proc'].stdin.write((json.dumps(req) + '\n').encode('utf-8'))
            PRIV['proc'].stdin.flush()
        except OSError:
            priv_disable()
            raise NeedAdmin(tr('e_admin_expired'))
        while True:
            try:
                r = PRIV['q'].get(timeout=timeout)
            except queue.Empty:
                raise RuntimeError(tr('e_admin_noanswer'))
            if r is None:
                priv_disable()
                raise NeedAdmin(tr('e_admin_closed'))
            if r.get('id') == req['id']:
                PRIV['last'] = time.time()
                return r


def priv_idle_check():
    if priv_alive() and time.time() - PRIV['last'] > IDLE_LIMIT:
        priv_disable()
        return True
    return False


def _watchdog():
    while True:
        time.sleep(30)
        priv_idle_check()


def platform_name():
    return 'windows' if os.name == 'nt' else ('macos' if sys.platform == 'darwin' else 'linux')


def priv_label(platform, mode):
    """Etykieta aktywnego trybu uprawnień: root / admin / sudo / user."""
    if os.environ.get('JF_FORCE_LIMITED'):
        return 'user'
    if platform == 'windows':
        return 'admin' if IS_WIN_ADMIN else 'user'
    if platform == 'macos':
        if IS_ROOT:
            return 'root'
        if mode == 'admin':
            return 'sudo'
        try:
            return 'admin' if 80 in os.getgroups() else 'user'
        except Exception:
            return 'user'
    if IS_ROOT or mode == 'root':
        return 'root'
    if mode == 'admin':
        return 'sudo'
    return 'user'


def priv_state():
    platform = platform_name()
    mode = 'limited' if platform == 'windows' else priv_mode()
    src = STATE.get('src')
    can_write = None
    if STATE.get('kind') == 'path' and src:
        can_write = bool(IS_ROOT or (os.access(src, os.W_OK) and os.access(os.path.dirname(os.path.abspath(src)), os.W_OK)))
    return {'mode': mode, 'platform': platform, 'label': priv_label(platform, mode),
            'sudo': False if platform == 'windows' else sudo_available(),
            'nopasswd': False if platform == 'windows' or mode != 'limited' else (priv_nopasswd() if sudo_available() else False),
            'helper': win_helper_available() if platform == 'windows' else False,
            'elevated': bool(IS_WIN_ADMIN) if platform == 'windows' else False,
            'can_write_db': can_write,
            'idle_left': max(0, int(IDLE_LIMIT - (time.time() - PRIV['last']))) if mode == 'admin' else None,
            'unreadable': STATE.get('unreadable', 0)}


SUDO_ATTEMPT_LOCK = threading.Lock()
SUDO_FAILURES = []


def api_priv(body):
    action = (body or {}).get('action')
    if action == 'enable':
        with SUDO_ATTEMPT_LOCK:
            now = time.monotonic()
            SUDO_FAILURES[:] = [t for t in SUDO_FAILURES if now - t < 60]
            if len(SUDO_FAILURES) >= 5:
                raise ValueError('Too many sudo failures. Try again in a minute.')
            try:
                priv_enable(str(body.get('password') or ''))
            except RuntimeError:
                SUDO_FAILURES.append(time.monotonic())
                raise
            SUDO_FAILURES.clear()
    elif action == 'disable':
        priv_disable()
    else:
        raise ValueError(tr('e_unknown_action'))
    return priv_state()


# ---------- Windows: jednorazowy pomocnik UAC (odpowiednik sudo dla wybranych operacji) ----------

def win_helper_available():
    return bool(os.name == 'nt' and welev is not None)


def run_elevated_helper(nonce, editor_pid):
    if welev is None:
        return 2
    return welev.run_helper(nonce, editor_pid)


def win_app_command():
    """Polecenie uruchamiajace ten sam program (dev: python + skrypt, EXE: exe)."""
    if getattr(sys, 'frozen', False):
        return [sys.executable]
    return [sys.executable, os.path.abspath(__file__)]


def win_elevate(request, timeout=300):
    """Uruchamia pomocnika przez UAC. Zwraca wynik z polami ok/error/cancelled."""
    if not win_helper_available():
        return {'ok': False, 'error': tr('e_win_unavailable')}
    try:
        return welev.elevate(request, win_app_command(), timeout=timeout)
    except Exception as exc:
        return {'ok': False, 'error': tr('e_win_helper', err=str(exc))}


def win_service_status(sv=None):
    if not win_helper_available():
        return None
    sv = sv or svc_detect()
    if sv.get('kind') != 'windows' or not sv.get('name'):
        return None
    return welev.service_query(sv['name'])


def win_service_running(sv=None):
    st = win_service_status(sv)
    return bool(st and (st.get('running') or st.get('start_pending')))


def win_write_context(manage_service):
    """(usluga, czy usluga dziala i ma byc zatrzymana przez helper)."""
    if not win_helper_available():
        return None, False
    sv = svc_detect()
    if sv.get('kind') != 'windows':
        return sv, False
    running = win_service_running(sv)
    return sv, bool(manage_service and running)


def win_service_name(sv):
    return sv['name'] if sv and sv.get('kind') == 'windows' and sv.get('name') else ''


def win_install_database(src, dst, backup=False, restart=True, service=None, bak_keep=10):
    req = {'op': 'install_db', 'src': src, 'dst': dst, 'backup': bool(backup),
           'restart': bool(restart), 'service': service or '', 'bak_keep': bak_keep}
    res = win_elevate(req, timeout=600)
    if res.get('restart_ok'):
        CFG['restart_until'] = time.monotonic() + 30
    if not res.get('ok'):
        if res.get('cancelled'):
            raise RuntimeError(tr('e_win_cancelled'))
        err = res.get('error') or tr('e_win_helper_failed')
        raise RuntimeError(tr('e_win_service', err=err))
    return res


def win_backup_database(src, dst, restart=True, service=None):
    req = {'op': 'backup_db', 'src': src, 'dst': dst, 'restart': bool(restart),
           'service': service or ''}
    res = win_elevate(req, timeout=600)
    if res.get('restart_ok'):
        CFG['restart_until'] = time.monotonic() + 30
    if not res.get('ok'):
        if res.get('cancelled'):
            raise RuntimeError(tr('e_win_cancelled'))
        err = res.get('error') or tr('e_win_helper_failed')
        raise RuntimeError(tr('e_win_backup', err=err))
    return res


def win_remove_file(path):
    """Usuwa chroniony plik (.bak / -wal / -shm) przez UAC."""
    if not win_helper_available():
        return False
    res = win_elevate({'op': 'remove_file', 'path': path}, timeout=120)
    if not res.get('ok'):
        if res.get('cancelled'):
            raise RuntimeError(tr('e_win_cancelled'))
        raise RuntimeError(res.get('error') or tr('e_remove_admin'))
    return True


# ---------- dostęp do plików: bezpośrednio albo przez proces ADMIN ----------

def fs_stat_many(paths):
    paths = list(paths)
    if priv_alive() and not IS_ROOT:
        try:
            out = []
            for i in range(0, len(paths), 400):
                out += priv_call({'op': 'stat', 'paths': paths[i:i + 400]})['r']
            return out
        except NeedAdmin:
            pass
    return [stat1(p) for p in paths]


def exists_map(paths):
    """ścieżka -> True / False / None (None = brak uprawnień, nie wiadomo); krótki cache TTL."""
    uniq = list(dict.fromkeys(paths))
    now = time.time()
    out, todo = {}, []
    for p in uniq:
        hit = STAT_CACHE.get(p)
        if hit and now - hit[0] <= STAT_TTL:
            out[p] = hit[1]
        else:
            todo.append(p)
    if todo:
        if len(STAT_CACHE) > 50000:
            STAT_CACHE.clear()
        for p, i in zip(todo, fs_stat_many(todo)):
            out[p] = i['e']
            STAT_CACHE[p] = (now, i['e'])
    return out


def annotate_exists(rows):
    ex = exists_map([r['Path'] for r in rows if r.get('Path')])
    for r in rows:
        has = bool(r.get('Path'))
        e = ex.get(r['Path']) if has else None
        r['exists'] = has and e is not False
        r['unk'] = has and e is None


def file_sig(path):
    out = []
    for suf, r in zip(('', '-wal'), fs_stat_many([path, path + '-wal'])):
        if r['e']:
            out.append((suf, r['s'], r['m']))
        elif r['e'] is False:
            out.append((suf, None, None))
        else:
            out.append((suf, '?', None))
    return out


def copy_from_protected(src, dst):
    """Kopiuje plik do dst; przy braku uprawnień używa procesu ADMIN."""
    try:
        shutil.copy2(src, dst)
        return
    except PermissionError:
        if IS_ROOT:
            raise
        if os.name == 'nt' and win_helper_available():
            res = win_elevate({'op': 'copy_file', 'src': src, 'dst': dst}, timeout=300)
            if not res.get('ok'):
                if res.get('cancelled'):
                    raise RuntimeError(tr('e_win_cancelled'))
                raise RuntimeError(res.get('error') or tr('e_read_failed'))
            return
        if not priv_alive():
            raise NeedAdmin(tr('e_no_access', src=src))
    r = priv_call({'op': 'read', 'src': src, 'dst': dst})
    if not r.get('ok'):
        raise RuntimeError(r.get('err') or tr('e_read_failed'))


def install_file(tmp_src, dst, st):
    """Atomowy zapis do (być może chronionego) miejsca; właściciel i uprawnienia jak w oryginale."""
    folder = os.path.dirname(os.path.abspath(dst))
    if os.access(folder, os.W_OK):
        tmp = dst + '.jfb-tmp'
        shutil.copyfile(tmp_src, tmp)
        try:
            os.chmod(tmp, st['mode'])
        except OSError:
            pass
        try:
            os.chown(tmp, st['u'], st['g'])
        except (OSError, AttributeError):
            pass
        try:
            os.replace(tmp, dst)
            return
        except OSError:
            try:
                os.remove(tmp)
            except OSError:
                pass
    if os.name == 'nt' and win_helper_available():
        res = win_elevate({'op': 'install_file', 'src': tmp_src, 'dst': dst}, timeout=600)
        if not res.get('ok'):
            if res.get('cancelled'):
                raise RuntimeError(tr('e_win_cancelled'))
            raise RuntimeError(res.get('error') or tr('e_write_failed'))
        return
    if not priv_alive():
        raise NeedAdmin(tr('e_write_admin'))
    r = priv_call({'op': 'install', 'src': tmp_src, 'dst': dst, 'mode': st['mode'], 'uid': st['u'], 'gid': st['g']})
    if not r.get('ok'):
        raise RuntimeError(r.get('err') or tr('e_write_failed'))


def free_backup_name(src):
    """Wolna nazwa kopii zapasowej; 'brak dostępu' (None) też traktujemy jako zajęte."""
    stamp = time.strftime('%Y-%m-%d_%H-%M-%S')
    backup = f'{src}-{stamp}.bak'
    n = 1
    while fs_stat_many([backup])[0]['e'] is not False:
        n += 1
        backup = f'{src}-{stamp}-{n}.bak'
    return backup


def remove_file(path, elevate=True):
    try:
        os.remove(path)
        return
    except FileNotFoundError:
        return
    except PermissionError:
        pass
    if elevate and os.name == 'nt' and win_helper_available():
        win_remove_file(path)
        return
    if not priv_alive():
        raise NeedAdmin(tr('e_remove_admin'))
    r = priv_call({'op': 'remove', 'path': path})
    if not r.get('ok'):
        raise RuntimeError(r.get('err') or tr('e_remove_failed'))


def approved_images(extra=()):
    if os.name == 'nt':
        defaults = [os.path.join(os.environ.get('ProgramData') or r'C:\ProgramData',
                                 'Jellyfin', 'Server', 'metadata')]
    else:
        defaults = ['/var/lib/jellyfin/metadata', '/config/metadata', '/metadata']
    roots = []
    for folder in [*defaults, *extra]:
        if not os.path.isabs(folder):
            raise ValueError('Image directories must be absolute')
        root = os.path.normcase(os.path.realpath(folder))
        if os.path.dirname(root) == root:
            raise ValueError('Select a specific image directory')
        roots.append(root)
    return tuple(roots)


IMAGE_ROOTS = approved_images()
IMAGE_SLOT = threading.BoundedSemaphore(2)


def read_protected(path):
    # Never use the UI's simulated limited mode to decide actual privileges.
    elevated = windows_admin() or getattr(os, 'geteuid', lambda: 1)() == 0
    try:
        return image_bytes(path, IMAGE_ROOTS if elevated else None)
    except PermissionError:
        if elevated or not priv_alive():
            return None
        reply = priv_call({'op': 'image', 'src': path})
        if reply.get('ok'):
            return base64.b64decode(reply['data'], validate=True)


def thumbnail(path):
    try:
        from PIL import Image, ImageOps
        with IMAGE_SLOT:
            data = read_protected(path)
            if not data:
                return None
            with Image.open(io.BytesIO(data), formats=('JPEG', 'PNG', 'WEBP', 'GIF', 'BMP')) as im:
                if im.width * im.height > 32_000_000 or max(im.size) > 16384:
                    return None
                im.thumbnail((1600, 1600))
                picture = ImageOps.exif_transpose(im).convert('RGBA')
                picture.info.clear()
                out = io.BytesIO()
                picture.save(out, 'PNG')
                return out.getvalue()
    except (ImportError, OSError, ValueError, SyntaxError, RuntimeError, NeedAdmin, OverflowError, TypeError):
        return None
    except Image.DecompressionBombError:
        return None


# ---------- usługa Jellyfina (systemd / Docker): start i stop ----------

SERVICE = {'kind': None, 'name': None, 'source': None, 't': 0.0}


def svc_detect(force=False):
    if not force and SERVICE['t'] and time.time() - SERVICE['t'] < 30:
        return SERVICE
    found = {'kind': None, 'name': None, 'source': None}
    spec = SETTINGS.get('jf_service') or ''
    if ':' in spec:
        kind, name = spec.split(':', 1)
        if kind == 'windows':
            if (win_helper_available() and welev.service_is_jellyfin(name)
                    and welev.service_query(name)):
                found = {'kind': kind, 'name': name, 'source': tr('src_settings')}
        elif svc_cmd(kind, name, 'is-active'):
            found = {'kind': kind, 'name': name, 'source': tr('src_settings')}
    if not found['kind'] and os.name == 'nt' and win_helper_available():
        name = welev.find_jellyfin_service()
        if name:
            found = {'kind': 'windows', 'name': name, 'source': tr('src_detected')}
    if not found['kind'] and shutil.which('systemctl'):
        try:
            if subprocess.run(['systemctl', 'cat', 'jellyfin.service'], stdout=subprocess.DEVNULL,
                              stderr=subprocess.DEVNULL, timeout=5).returncode == 0:
                found = {'kind': 'systemd', 'name': 'jellyfin', 'source': tr('src_detected')}
        except (OSError, subprocess.SubprocessError):
            pass
    if not found['kind'] and shutil.which('docker'):
        out = None
        try:
            r = subprocess.run(svc_cmd('docker', '', 'list'), capture_output=True, text=True, timeout=8)
            if r.returncode == 0:
                out = r.stdout
        except (OSError, subprocess.SubprocessError):
            pass
        if out is None and priv_alive() and not IS_ROOT:
            try:
                r = priv_call({'op': 'svc', 'kind': 'docker', 'name': '', 'action': 'list'})
                out = r.get('out') if r.get('ok') else None
            except NeedAdmin:
                pass
        for line in (out or '').splitlines():
            if 'jellyfin' in line.lower() and line.split('\t')[0]:
                found = {'kind': 'docker', 'name': line.split('\t')[0], 'source': tr('src_detected')}
                break
    SERVICE.update(found, t=time.time())
    return SERVICE


def run_svc(sv, action):
    if sv['kind'] == 'windows':
        if not win_helper_available():
            raise RuntimeError(tr('e_win_unavailable'))
        name = sv['name']
        if not welev.service_is_jellyfin(name):
            raise RuntimeError(tr('e_no_service'))
        ok, err = welev.service_control(name, action)
        if not ok and err == 5:
            res = win_elevate({'op': 'service_' + action, 'service': name}, timeout=180)
            if not res.get('ok'):
                if res.get('cancelled'):
                    raise RuntimeError(tr('e_win_cancelled'))
                raise RuntimeError(tr('e_service_failed',
                                      out=res.get('error') or tr('e_win_helper_failed')))
            return
        if not ok:
            raise RuntimeError(tr('e_service_failed', out=welev.error_text(err)))
        return
    cmd = svc_cmd(sv['kind'], sv['name'], action)
    if not cmd:
        raise ValueError(tr('e_service_denied'))
    if sv['kind'] == 'docker' and not IS_ROOT:  # członek grupy docker może działać bez sudo
        try:
            if subprocess.run(cmd, capture_output=True, text=True, timeout=120).returncode == 0:
                return
        except (OSError, subprocess.SubprocessError):
            pass
    if IS_ROOT:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=120)
        ok, out = r.returncode == 0, (r.stdout + r.stderr).strip()
    elif priv_alive():
        r = priv_call({'op': 'svc', 'kind': sv['kind'], 'name': sv['name'], 'action': action}, timeout=130)
        ok, out = r.get('ok'), r.get('out') or r.get('err')
    else:
        raise NeedAdmin(tr('e_service_admin'))
    if not ok:
        raise RuntimeError(tr('e_service_failed', out=out))


def api_service(body):
    action = (body or {}).get('action')
    if action not in ('start', 'stop'):
        raise ValueError(tr('e_unknown_action'))
    sv = svc_detect(True)
    if not sv['kind']:
        raise ValueError(tr('e_no_service_windows' if os.name == 'nt' else 'e_no_service'))
    run_svc(sv, action)
    CFG.pop('restart_until', None)
    deadline = time.time() + (120 if action == 'start' else 30)
    res = jf_detect()
    while time.time() < deadline:
        res = jf_detect()
        if (action == 'stop' and res['state'] != 'running') or (action == 'start' and res['state'] == 'running'):
            break
        time.sleep(1.5)
    JF.update(res)
    return {'ok': True, 'state': res['state'], 'port': res['port']}


def open_copy(src, kind='path', label=None, replay=None):
    """Pobiera świeżą kopię bazy: tmp/orig (nietknięta) + tmp/work.db (robocza).
    kind='path' - oryginał leży pod ścieżką src (Upload możliwy);
    kind='upload' - plik wczytany z komputera przez przeglądarkę (tylko eksport).
    Przy błędzie dotychczasowy stan zostaje nietknięty."""
    tmp = tempfile.mkdtemp(prefix='jfdb_', dir=work_tmp())
    try:
        sig = file_sig(src)
        od = os.path.join(tmp, 'orig')
        os.makedirs(od)
        orig = os.path.join(od, 'jellyfin.db')
        infos = fs_stat_many([src + suf for suf in ('', '-wal', '-shm')])
        if infos[0]['e'] is False:
            raise DbError('e_file_notfound', path=src)
        total = sum((i.get('s') or 0) for i in infos if i['e'])
        job_set('copy', 0, total or 1)
        for suf, inf in zip(('', '-wal', '-shm'), infos):
            if inf['e'] is not False:   # istnieje albo nie wiadomo (brak dostępu) - próbuj kopiować
                try:
                    copy_with_progress(src + suf, orig + suf, total)
                except FileNotFoundError:
                    if suf == '':
                        raise
        if file_sig(src) != sig:
            sig = None  # oryginał zmieniał się w trakcie kopiowania (działa Jellyfin?) - Upload będzie zablokowany
        work = os.path.join(tmp, 'work.db')
        o = sqlite3.connect(orig)
        w = sqlite3.connect(work)

        def _bp(status, remaining, total_pages):
            job_set('work', (total_pages - remaining) if total_pages else None, total_pages)

        o.backup(w, pages=2048, progress=_bp)
        w.close()
        o.close()
        con = sqlite3.connect(work, check_same_thread=False, isolation_level=None)
        con.row_factory = sqlite3.Row
        try:
            con.execute('SELECT 1 FROM BaseItems LIMIT 1')
        except sqlite3.OperationalError:
            con.close()
            raise DbError('e_not_jellyfin_db')
        if replay:
            try:
                if sig is None:
                    raise RuntimeError(tr('e_changing'))
                replay_basic_edits(con, replay)
            except Exception:
                con.close()
                raise
    except Exception:
        shutil.rmtree(tmp, ignore_errors=True)
        raise
    old_con, old_tmp = STATE['con'], STATE['tmp']
    STATE.update(con=con, tmp=tmp, src=src, orig=orig, work=work, dirty=len(replay or []), sig=sig,
                 problems=None, pmap=None, libs=None, roots=[], kind=kind, label=label or src,
                 nodb_reason=None, unreadable=0, deleted=[], edited=list(replay or []), repair=None)
    if old_con:
        old_con.close()
    if old_tmp:
        shutil.rmtree(old_tmp, ignore_errors=True)


def reset_work():
    """Odrzuca zmiany: kopia robocza odtwarzana z nietkniętego snapshotu (działa też dla plików z komputera)."""
    work = STATE['work'] + '.new'
    for suf in ('', '-wal', '-shm'):
        if os.path.exists(work + suf):
            os.remove(work + suf)
    o = sqlite3.connect(STATE['orig'])
    w = sqlite3.connect(work)
    try:
        o.backup(w)
    finally:
        w.close()
        o.close()
    old = STATE['con']
    if old:
        old.close()
    try:
        os.replace(work, STATE['work'])          # nadpisuje atomowo, stare pliki zostają do czasu sukcesu
        for suf in ('-wal', '-shm'):
            p = STATE['work'] + suf
            if os.path.exists(p):
                os.remove(p)
        con = sqlite3.connect(STATE['work'], check_same_thread=False, isolation_level=None)
        con.row_factory = sqlite3.Row
    except Exception:
        try:
            con = sqlite3.connect(STATE['work'], check_same_thread=False, isolation_level=None)
            con.row_factory = sqlite3.Row
            STATE['con'] = con
        except sqlite3.Error:
            STATE['con'] = None
        raise
    STATE.update(con=con, dirty=0, deleted=[], edited=[], problems=None, pmap=None, libs=None, repair=None)


def q(sql, args=()):
    with LOCK:
        return [dict(r) for r in STATE['con'].execute(sql, args).fetchall()]


def short(t):
    return (t or '').split('.')[-1]


def images_for(ids):
    out = {}
    ids = list(ids)
    for i in range(0, len(ids), 500):
        part = ids[i:i + 500]
        ph = ','.join('?' * len(part))
        for r in q(f'SELECT Id, ItemId, ImageType FROM BaseItemImageInfos '
                   f'WHERE ItemId IN ({ph}) ORDER BY ImageType', part):
            out.setdefault(r['ItemId'], []).append(
                {'id': r['Id'], 'type': IMG_TYPES.get(r['ImageType'], str(r['ImageType']))})
    return out


# ---------- problemy (brakujące pliki, duplikaty) ----------

def norm(x):
    return (x or '').replace('-', '').lower()


def real_path(p):
    return bool(p) and (p.startswith('/') or (len(p) > 2 and p[1] == ':'))


def _decode_mp(x):
    return x.replace('\\040', ' ').replace('\\011', '\t').replace('\\134', '\\')


def parse_mounts(lines):
    out = set()
    for l in lines:
        p = l.split()
        if len(p) >= 2:
            out.add(_decode_mp(p[1]))
    return out


def read_mounts():
    """Aktualnie zamontowane punkty (Linux: /proc/mounts); None gdy się nie da."""
    for f in ('/proc/mounts', '/proc/self/mounts'):
        try:
            with open(f, encoding='utf-8', errors='replace') as fh:
                return parse_mounts(fh)
        except OSError:
            continue
    return None


def parse_fstab(lines):
    out = set()
    for l in lines:
        p = l.split('#')[0].split()
        if len(p) >= 4 and p[1].startswith('/') and p[1] != '/' and p[2] != 'swap':
            if 'noauto' in p[3].split(','):
                continue
            out.add(_decode_mp(p[1]))
    return out


def read_fstab():
    """Punkty montowania, które system powinien mieć (/etc/fstab); pusty zbiór gdy brak pliku."""
    try:
        with open('/etc/fstab', encoding='utf-8', errors='replace') as f:
            return parse_fstab(f)
    except OSError:
        return set()


def under(p, mp):
    return p == mp or p.startswith(mp.rstrip('/') + '/')


STATUS_SHORT = {
    'unmounted_fstab': 'dysk niezamontowany',
    'unmounted': 'dysk obecny, niezamontowany',
    'detached': 'brak dysku (odłączony)',
    'empty': 'pusty punkt montowania (dysk niezamontowany?)',
    'missing': 'folder główny nie istnieje',
    'missing_mounted': 'folder główny usunięty (dysk zamontowany)',
    'empty_mounted': 'folder główny pusty (dysk zamontowany)',
}
STATUS_LONG = {
    'ok': 'dysk i folder są dostępne',
    'unmounted': 'urządzenie jest w systemie, ale nie jest zamontowane',
    'detached': 'urządzenie zniknęło z systemu (dysk odłączony)',
    'unknown': 'nie sprawdzono (brak dostępu do dysków na tym komputerze)',
    'unmounted_fstab': 'dysk niezamontowany (jest w /etc/fstab, nie ma go w /proc/mounts)',
    'empty': 'folder pusty, bez osobnego montowania - wygląda na punkt montowania bez dysku',
    'missing': 'folder nie istnieje (dysk niezamontowany albo folder usunięty - brak wpisu w fstab, nie rozróżnię)',
    'missing_mounted': 'dysk jest zamontowany, ale folderu nie ma (usunięty lub przeniesiony)',
    'empty_mounted': 'dysk jest zamontowany, ale folder jest pusty (pliki usunięte lub przeniesione)',
}


def job_set(phase=None, done=None, total=None, msg=None):
    j = STATE.get('job') or {}
    if phase:
        j['phase'] = phase
    if done is not None:
        j['done'] = done
    if total is not None:
        j['total'] = total
    if msg is not None:
        j['msg'] = msg
    STATE['job'] = j
    return j


def copy_db_files(src, dst):
    """Kopiuje bazę + -wal/-shm i pilnuje, żeby źródło nie zmieniło się w trakcie kopiowania."""
    sig = file_sig(src)
    infos = fs_stat_many([src + suf for suf in ('', '-wal', '-shm')])
    if infos[0]['e'] is False:
        raise DbError('e_file_notfound', path=src)
    total = sum((i.get('s') or 0) for i in infos if i['e'])
    for suf, inf in zip(('', '-wal', '-shm'), infos):
        if inf['e'] is not False:
            try:
                copy_with_progress(src + suf, dst + suf, total)
            except FileNotFoundError:
                if suf == '':
                    raise
    if file_sig(src) != sig:
        raise RuntimeError(tr('e_changing'))
    return sig


def copy_with_progress(src, dst, total=0):
    try:
        f = open(src, 'rb')
    except OSError:
        copy_from_protected(src, dst)
        return
    done = 0
    with f, open(dst, 'wb') as out:
        while True:
            b = f.read(1 << 20)
            if not b:
                break
            out.write(b)
            done += len(b)
            job_set('copy', done, total or done)
    try:
        shutil.copystat(src, dst)
    except OSError:
        pass


def parse_lsblk(text):
    data = json.loads(text)
    mounts, devs = {}, set()

    def walk(items):
        for it in items or []:
            name = it.get('name')
            mp = it.get('mountpoint')
            if name:
                devs.add(name)
            if name and mp:
                mounts[mp] = name
            walk(it.get('children'))

    walk(data.get('blockdevices'))
    return {'mounts': mounts, 'devices': devs}


def read_lsblk():
    exe = shutil.which('lsblk')
    if not exe:
        return None
    try:
        r = subprocess.run([exe, '-J', '-o', 'NAME,MOUNTPOINT,TYPE'], capture_output=True, timeout=5)
        if r.returncode != 0:
            return None
        return parse_lsblk(r.stdout.decode('utf-8', 'replace'))
    except (OSError, subprocess.SubprocessError, ValueError):
        return None


def best_mount(path, mounts, fstab, dmap):
    cands = []
    for src in (mounts, fstab, dmap):
        if src:
            cands += [mp for mp in src if under(path, mp)]
    return max(cands, key=len) if cands else ''


def root_status(path, mounts, fstab, trust, lsblk, dmap):
    """Status folderu głównego: montowania z /proc + lsblk + zapamiętana mapa ścieżka->urządzenie."""
    mp = best_mount(path, mounts, fstab, dmap)
    mounted = mounts is not None
    if mp and mounted and mp in mounts:
        return disk_status(path, mounts, fstab, trust)
    if mp and (mp in fstab or mp in dmap):
        if lsblk is None:
            return disk_status(path, mounts, fstab, trust)
        dev = dmap.get(mp)
        if dev:
            return 'unmounted' if dev in lsblk['devices'] else 'detached'
        return 'unmounted_fstab'
    return disk_status(path, mounts, fstab, trust)


def disk_status(path, mounts, fstab, trust):
    """Heurystyka: dlaczego folder główny jest (nie)dostępny. Pewność największa dla 'unmounted_fstab'."""
    if not trust and mounts is None:
        return 'unknown'
    p = path.rstrip('/') or '/'
    fs = [mp for mp in fstab if under(p, mp)]
    if fs and mounts is not None and max(fs, key=len) not in mounts:
        return 'unmounted_fstab'
    mounted_here = mounts is not None and any(mp != '/' and under(p, mp) for mp in mounts)
    inf = fs_stat_many([p])[0]
    if inf['e'] is None:
        return 'unknown'
    if inf['e'] is False or not inf['d']:
        return 'missing_mounted' if mounted_here else 'missing'
    if inf.get('n') is None:
        return 'unknown'
    if inf['n']:
        return 'ok'
    return 'empty_mounted' if mounted_here else 'empty'


def qi(name):
    """Bezpieczny identyfikator SQL (nazwa tabeli/kolumny z bazy)."""
    return '"' + str(name).replace('"', '""') + '"'


def orphan_targets():
    """Tabele/kolumny powiązane z BaseItems, które mogą zawierać sieroty (bez UserData)."""
    con = STATE['con']
    tables = [r[0] for r in con.execute(
        "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'")]
    out = []
    for t in tables:
        if t in ('BaseItems', 'UserData'):
            continue
        cols = set()
        try:
            for fk in con.execute(f'PRAGMA foreign_key_list({qi(t)})'):
                if fk[2] == 'BaseItems' and fk[3]:
                    cols.add(fk[3])
        except sqlite3.Error:
            pass
        if not cols and t.startswith('BaseItem'):
            try:
                names = {r[1] for r in con.execute(f'PRAGMA table_info({qi(t)})')}
                cols.update(names & {'ItemId', 'BaseItemId'})
            except sqlite3.Error:
                pass
        for col in sorted(cols):
            out.append((t, col))
    return out


def orphan_groups():
    groups = {}
    for table, column in orphan_targets():
        groups.setdefault(table, []).append(column)
    return [(table, sorted(cols)) for table, cols in sorted(groups.items())]


NO_REF_GUID = '00000000-0000-0000-0000-000000000000'


def orphan_ref_sql(col):
    """Kolumna zawiera referencję, która nie jest pusta ani pustym GUID-em."""
    c = qi(col)
    return (f"{c} IS NOT NULL AND TRIM({c}) <> '' "
            f"AND LOWER(TRIM({c})) <> '{NO_REF_GUID}'")


def orphan_where_sql(table, columns):
    t = qi(table)
    return ' OR '.join(
        f'({orphan_ref_sql(col)} AND NOT EXISTS '
        f'(SELECT 1 FROM BaseItems b WHERE b.Id = {t}.{qi(col)}))'
        for col in columns)


def orphan_count(con, table, columns):
    """Liczba unikalnych wierszy tabeli, w których dowolna kolumna wskazuje brakujący BaseItems.Id."""
    return con.execute(
        f'SELECT COUNT(*) FROM {qi(table)} WHERE {orphan_where_sql(table, columns)}').fetchone()[0]


def _sample_text(v):
    if isinstance(v, (bytes, bytearray)):
        return f'<BLOB {len(v)} B>'
    if v is None:
        return 'NULL'
    s = str(v).replace('\r', ' ').replace('\n', ' ').replace('\t', ' ')
    return s if len(s) <= 80 else s[:77] + '...'


def orphan_samples(con, table, columns, limit=3):
    """Kilka przykładowych wierszy sierot do podglądu w UI (bez BLOB-ów i długich wartości)."""
    try:
        rows = con.execute(
            f'SELECT * FROM {qi(table)} WHERE {orphan_where_sql(table, columns)} LIMIT {int(limit)}'
        ).fetchall()
    except sqlite3.Error:
        return []
    if not rows:
        return []
    try:
        keys = list(rows[0].keys())
    except AttributeError:
        keys = [r[1] for r in con.execute(f'PRAGMA table_info({qi(table)})')]
    order = list(columns)
    for name in ('Name', 'Path', 'ProviderId', 'ProviderValue', 'ImageType',
                 'StreamType', 'IndexNumber', 'ParentIndexNumber', 'ChapterType',
                 'PersonId', 'ItemValueId', 'Value'):
        if name in keys and name not in order:
            order.append(name)
    for name in keys:
        if len(order) >= 8:
            break
        if name not in order:
            order.append(name)
    selected = order[:8]
    out = []
    for row in rows:
        item = {}
        for idx, name in enumerate(keys):
            if name in selected:
                item[name] = _sample_text(row[idx])
        out.append(item)
    return out


def repair_work(plan):
    """Caller holds LOCK. Keep a repair separate so a rebase can replay it exactly."""
    db = STATE['con']
    if STATE['dirty']:
        raise ValueError(tr('repair_separate'))
    db.execute('BEGIN IMMEDIATE')
    try:
        try:
            remaining = jf_repair.apply_repair(db, plan)
        except ValueError as exc:
            if str(exc) == 'repairConflict':
                raise ValueError(tr('repair_separate')) from exc
            raise
        db.commit()
    except Exception:
        db.rollback()
        raise
    STATE.update(repair=dict(plan), dirty=plan['total'], problems=None, pmap=None, libs=None)
    return {'ok': True, 'remaining': remaining}


def api_repair(body):
    with LOCK:
        if STATE['con'] is None:
            raise ValueError(tr('e_no_db'))
        if not isinstance(body, dict):
            raise ValueError('Invalid request')
        if 'plan' in body:
            return repair_work(body['plan'])
        return {'report': jf_repair.inspect_repair(STATE['con']), 'pending': bool(STATE['dirty'])}


def api_orphans(clean=False):
    removed, remaining = [], []
    with LOCK:
        con = STATE['con']
        if clean:
            if STATE.get('repair'):
                raise ValueError(tr('repair_separate'))
            targets = orphan_targets()
            con.execute('BEGIN')
            try:
                for t, col in targets:
                    where = orphan_where_sql(t, [col])
                    cur = con.execute(f'DELETE FROM {qi(t)} WHERE {where}')
                    if cur.rowcount:
                        removed.append({'table': t, 'column': col, 'rows': cur.rowcount})
                con.execute('COMMIT')
            except Exception:
                con.execute('ROLLBACK')
                raise
        for t, cols in orphan_groups():
            n = orphan_count(con, t, cols)
            if n:
                remaining.append({'table': t, 'columns': cols, 'rows': n,
                                  'samples': orphan_samples(con, t, cols)})
        total = sum(x['rows'] for x in remaining)
        removed_total = sum(x['rows'] for x in removed)
        if removed_total:
            STATE['dirty'] += removed_total
            STATE['problems'] = None
            STATE['pmap'] = None
    return {'tables': remaining, 'total': total, 'removed': removed, 'removed_total': removed_total}


def ids_in(ids):
    """Bezpieczne 'IN (?,?,...)' dla listy identyfikatorów (bez tabel tymczasowych)."""
    ids = list(dict.fromkeys(i for i in ids if i))
    if not ids:
        return '(NULL)', []
    return '(' + ','.join('?' * len(ids)) + ')', ids


def libfolders_cte(libs):
    """CTE _libfolders(LibId,FolderId) z par biblioteka→folder (zamiast tabeli tymczasowej)."""
    pairs = list(dict.fromkeys((l['Id'], f) for l in libs for f in l.get('folders', []) if f))
    if not pairs:
        return '', []
    sql = 'WITH _libfolders(LibId,FolderId) AS (VALUES ' + ','.join('(?,?)' for _ in pairs) + ') '
    return sql, [v for p in pairs for v in p]


def libraries():
    """Biblioteki z bazy. Foldery fizyczne bierzemy z pola Data wiersza CollectionFolder
    (PhysicalFolderIds / PhysicalLocationsList). Dodatkowo wyznaczamy foldery osierocone
    (fizyczne, ale bez biblioteki) i stan każdego folderu (dysk zamontowany / brak)."""
    if STATE['libs'] is not None:
        return STATE['libs']
    cfs = q(f"SELECT Id, Name, Path, Data FROM BaseItems WHERE {LIB_TYPE} ORDER BY Name COLLATE NOCASE")
    phys = q(f"SELECT Id, Path FROM BaseItems WHERE TopParentId = Id AND NOT ({SYSTEM_ITEM})")
    by_norm = {norm(r['Id']): r['Id'] for r in phys}
    by_path = {}
    for r in phys:
        if r['Path']:
            by_path.setdefault(r['Path'].rstrip('/'), []).append(r['Id'])
    libs, pairs = [], []
    for cf in cfs:
        try:
            d = json.loads(cf['Data'] or '{}')
        except ValueError:
            d = {}
        fids = {by_norm[norm(x)] for x in d.get('PhysicalFolderIds', []) if norm(x) in by_norm}
        for pth in d.get('PhysicalLocationsList', []):
            fids.update(by_path.get(pth.rstrip('/'), []))
        libs.append({'Id': cf['Id'], 'Name': cf['Name'], 'Path': cf['Path'],
                     'CollectionType': d.get('CollectionType'), 'folders': sorted(fids)})
        pairs += [(cf['Id'], f) for f in fids]
    usable = bool(pairs)

    roots = []
    if usable:
        lib_of = {}
        for lid, f in pairs:
            lib_of.setdefault(f, lid)
        cand = [r for r in phys if real_path(r['Path'])]
        mounts, fstab = read_mounts(), read_fstab()
        ls = read_lsblk()
        if ls and ls.get('mounts'):
            dmap = dict(SETTINGS.get('disk_map') or {})
            changed = False
            for mp, dev in ls['mounts'].items():
                if dmap.get(mp) != dev:
                    dmap[mp] = dev
                    changed = True
            if changed:
                SETTINGS['disk_map'] = dmap
                save_settings()
        dmap = SETTINGS.get('disk_map') or {}
        trust = any(i['e'] and i['d'] for i in fs_stat_many([r['Path'] for r in cand]))  # żaden folder nie istnieje -> to chyba nie serwer
        seen = set()
        for r in cand:
            seen.add(r['Id'])
            roots.append({'Id': r['Id'], 'Path': r['Path'], 'LibId': lib_of.get(r['Id']),
                          'Kind': 'lib' if r['Id'] in lib_of else 'orph',
                          'Status': root_status(r['Path'], mounts, fstab, trust, ls, dmap)})
        for f, lid in lib_of.items():
            if f not in seen:
                roots.append({'Id': f, 'Path': '', 'LibId': lid, 'Kind': 'lib', 'Status': 'unknown'})
    STATE['roots'] = roots
    STATE['libs'] = libs if usable else []
    return STATE['libs']


def get_problems():
    if STATE['problems'] is not None:
        return STATE['problems']
    cols = ('Id, Name, Type, Path, ParentId, TopParentId, SeriesId, SeriesName, IndexNumber, '
            'ParentIndexNumber, ProductionYear, Size')
    bcols = ', '.join('b.' + c.strip() for c in cols.split(','))
    libs = libraries()
    has_libs = bool(libs)
    roots = STATE['roots']
    if has_libs:
        scope_ids, scope_args = ids_in([r['Id'] for r in roots])
        scope = f'TopParentId IN {scope_ids}'
    else:
        scope, scope_args = '1=1', []   # brak bibliotek w bazie -> skanuj wszystko
    items = {}
    status_of = {r['Id']: r['Status'] for r in roots}

    def add(r, reason):
        kind = short(r['Type']).lower()
        path = (r['Path'] or '').replace('\\', '/').lower()
        if (kind == 'userview' or (r['Type'] or '').lower() == 'placeholder'
                or r['Id'] in (USER_DATA_PLACEHOLDER_ID, USER_DATA_PLACEHOLDER_COMPACT_ID)
                or (kind.endswith('folder') and kind != 'folder')
                or (path + '/').startswith(INTERNAL_VIEWS_PATH + '/')):
            return
        e = items.setdefault(r['Id'], dict(r, reasons=[]))
        if reason not in e['reasons']:
            e['reasons'].append(reason)

    if has_libs:  # wpisy pod folderami, których żadna biblioteka już nie obejmuje
        orph = [r['Id'] for r in roots if r['Kind'] == 'orph']
        if orph:
            ph, pa = ids_in(orph)
            for r in q(f"SELECT {cols} FROM BaseItems WHERE TopParentId IN {ph}", pa):
                add(r, 'r_orphan')
    cand = [r for r in q(f"SELECT {cols} FROM BaseItems WHERE {scope} AND NOT ({SYSTEM_ITEM}) AND Path IS NOT NULL AND Path != ''",
                         scope_args)
            if real_path(r['Path'])]
    ex = exists_map([r['Path'] for r in cand])
    STATE['unreadable'] = sum(1 for r in cand if ex[r['Path']] is None)
    for r in cand:
        if ex[r['Path']] is False:   # None (brak uprawnień) NIE jest uznawane za brak pliku
            st = status_of.get(r['TopParentId'])
            add(r, 'r_missing' if st in (None, 'ok', 'unknown')
                else 'r_root_down:' + st)
    for r in q(f"""SELECT {cols} FROM BaseItems WHERE {scope} AND (Path, Type) IN (
                     SELECT Path, Type FROM BaseItems
                     WHERE {scope} AND Path IS NOT NULL AND Path != ''
                     GROUP BY Path, Type HAVING COUNT(*) > 1)""", scope_args + scope_args):
        add(r, 'r_dup_path')
    if has_libs:  # ta sama pozycja (typ + nazwa + rok) dwa razy w jednej bibliotece, także na różnych dyskach
        cte, cte_args = libfolders_cte(libs)
        if cte:
            for r in q(cte + f"""SELECT {bcols} FROM BaseItems b JOIN _libfolders f ON f.FolderId = b.ParentId
                         WHERE (f.LibId, b.Type, lower(b.Name), COALESCE(b.ProductionYear, 0)) IN (
                           SELECT f2.LibId, b2.Type, lower(b2.Name), COALESCE(b2.ProductionYear, 0)
                           FROM BaseItems b2 JOIN _libfolders f2 ON f2.FolderId = b2.ParentId
                           GROUP BY f2.LibId, b2.Type, lower(b2.Name), COALESCE(b2.ProductionYear, 0)
                           HAVING COUNT(*) > 1)""", cte_args):
                add(r, 'r_dup_item')
    for r in q(f"""SELECT {cols} FROM BaseItems WHERE Type LIKE '%.Episode' AND PrimaryVersionId IS NULL
                     AND (SeriesId, ParentIndexNumber, IndexNumber) IN (
                       SELECT SeriesId, ParentIndexNumber, IndexNumber FROM BaseItems
                       WHERE Type LIKE '%.Episode' AND PrimaryVersionId IS NULL
                         AND SeriesId IS NOT NULL AND IndexNumber IS NOT NULL
                       GROUP BY SeriesId, ParentIndexNumber, IndexNumber HAVING COUNT(*) > 1)"""):
        add(r, 'r_dup_episode')

    out = list(items.values())

    def key(r):
        return ((r['SeriesName'] or r['Name'] or '').lower(),
                r['ParentIndexNumber'] if r['ParentIndexNumber'] is not None else -1,
                r['IndexNumber'] if r['IndexNumber'] is not None else -1,
                r['ProductionYear'] or 0,
                r['Id'])

    out.sort(key=key)
    STATE['problems'] = out
    return out


def problem_map():
    """id pozycji najwyższego poziomu (bezpośrednio w folderze fizycznym) oraz id samego folderu
    -> liczba i powody problemów pod nimi."""
    if STATE['pmap'] is not None:
        return STATE['pmap']
    libs = libraries()
    has_libs = bool(libs)
    phys, parent = set(), {}
    if has_libs:
        phys = {r['Id'] for r in STATE['roots']}
        ph, pa = ids_in(phys)
        parent = {r['Id']: r['ParentId'] for r in q(
            f"SELECT Id, ParentId FROM BaseItems WHERE TopParentId IN {ph}", pa)}

    def top(i):
        cur = i
        for _ in range(60):
            p = parent.get(cur)
            if p is None or p in phys or p not in parent:
                return cur
            cur = p
        return cur

    pm = {}

    def bump(k, reasons):
        e = pm.setdefault(k, {'n': 0, 'reasons': set()})
        e['n'] += 1
        e['reasons'].update(reasons)

    for r in get_problems():
        if has_libs:
            bump(top(r['Id']), r['reasons'])
            root = r.get('TopParentId')
            if root and root != r['Id'] and root in phys:
                bump(root, r['reasons'])
        else:
            bump(r['SeriesId'] or r['Id'], r['reasons'])
    STATE['pmap'] = pm
    return pm


def api_problems(params):
    allp = get_problems()
    out = [dict(r) for r in allp[:5000]]
    for r in out:
        r['reasons'] = [reason_text(x) for x in r['reasons']]
    imgs = images_for([r['Id'] for r in out])
    for r in out:
        r['depth'] = 0
        r['short'] = short(r['Type'])
        r['images'] = imgs.get(r['Id'], [])
    annotate_exists(out)
    annotate_disks(out)
    annotate_suggest(out)
    return {'items': out, 'total': len(allp), 'limit': 5000}


# ---------- lista i drzewo ----------

def disk_color(status, items):
    if items == 0:
        return 'blue'
    if status == 'ok':
        return 'green'
    if status == 'unknown':
        return 'gray'
    if status in ('missing', 'detached'):
        return 'red'
    return 'orange'


def disk_counts():
    rows = q('SELECT TopParentId, COUNT(*) AS n FROM BaseItems WHERE TopParentId IS NOT NULL GROUP BY TopParentId')
    return {r['TopParentId']: r['n'] for r in rows}


def disk_mount_point(path, mounts):
    """Punkt montowania dysku dla ścieżki (np. /mnt/SG1/Films -> /mnt/SG1)."""
    if not path:
        return ''
    if mounts:
        cands = [mp for mp in mounts if mp != '/' and under(path.rstrip('/'), mp)]
        if cands:
            return max(cands, key=len)
    p = path.rstrip('/')
    if p.startswith('/'):
        parts = p.split('/')
        if len(parts) >= 3:
            return '/'.join(parts[:3])
    if len(p) > 2 and p[1] == ':':
        return p[:3]
    return p


def disk_list():
    libs = libraries()
    if not STATE['roots']:
        return []
    cnt = disk_counts()
    names = {l['Id']: (l['Name'] or l['Id']) for l in libs}
    mounts = read_mounts()
    out = []
    for r in STATE['roots']:
        n = cnt.get(r['Id'], 0)
        out.append({'id': r['Id'], 'path': r['Path'], 'lib': r['LibId'], 'libname': names.get(r['LibId']),
                    'kind': r['Kind'], 'status': r['Status'], 'items': n,
                    'mount': disk_mount_point(r['Path'], mounts),
                    'color': disk_color(r['Status'], n)})
    order = {'red': 0, 'orange': 1, 'gray': 2, 'green': 3, 'blue': 4}
    out.sort(key=lambda x: (order.get(x['color'], 9), (x['path'] or '').lower()))
    return out


def mount_list(disks):
    """Dyski fizyczne: grupowanie folderów bibliotek po punkcie montowania."""
    worst = {'red': 4, 'orange': 3, 'gray': 2, 'green': 1, 'blue': 0}
    order = {'red': 0, 'orange': 1, 'gray': 2, 'green': 3, 'blue': 4}
    by = {}
    for d in disks:
        mp = d.get('mount') or d.get('path') or d.get('id')
        e = by.setdefault(mp, {'path': mp, 'items': 0, 'color': 'green', 'status': 'ok'})
        e['items'] += d['items']
        if worst.get(d['color'], 0) > worst.get(e['color'], 0):
            e['color'] = d['color']
            e['status'] = d['status']
    out = list(by.values())
    for e in out:
        if e['items'] == 0:
            e['color'] = 'blue'
    out.sort(key=lambda x: (order.get(x['color'], 9), (x['path'] or '').lower()))
    return out


def disk_color_map():
    if not STATE['roots']:
        return {}
    return {d['id']: d['color'] for d in disk_list()}


def annotate_disks(rows):
    cols = disk_color_map()
    for r in rows:
        r['dcolor'] = cols.get(r.get('TopParentId')) if cols else None


def annotate_suggest(rows):
    """Dla grup duplikatów: wpisy bez istniejących plików sugerujemy do usunięcia."""
    groups = {}
    for r in rows:
        t = short(r.get('Type'))
        if t == 'Episode' and r.get('SeriesId') and r.get('IndexNumber') is not None:
            k = ('ep', r.get('SeriesId'), r.get('ParentIndexNumber'), r.get('IndexNumber'))
        else:
            k = ('it', r.get('Type'), (r.get('Name') or '').lower(), r.get('ProductionYear') or 0)
        groups.setdefault(k, []).append(r)
    for g in groups.values():
        if len(g) < 2:
            continue
        ex = [r for r in g if r.get('exists')]
        if not ex or len(ex) == len(g):
            continue
        for r in g:
            r['suggest'] = not r.get('exists')


def risky_disks(ids):
    """Dyski o statusie innym niż ok/unknown, na których leżą wybrane wpisy."""
    roots = {r['Id']: r for r in STATE['roots']}
    if not roots:
        return []
    ids = list(ids)
    found = {}
    for i in range(0, len(ids), 400):
        part = ids[i:i + 400]
        ph = ','.join('?' * len(part))
        for r in q(f'SELECT Id, TopParentId FROM BaseItems WHERE Id IN ({ph})', part):
            root = roots.get(r['TopParentId'])
            if not root or root['Status'] in ('ok', 'unknown'):
                continue
            e = found.setdefault(r['TopParentId'], {'path': root['Path'], 'status': root['Status'], 'n': 0})
            e['n'] += 1
    out = list(found.values())
    out.sort(key=lambda x: (x['status'] != 'missing', x['path'] or ''))
    return out


def api_disks(params):
    if params.get('refresh'):
        _invalidate_fs_caches()
    disks = disk_list()
    return {'disks': disks, 'mounts': mount_list(disks)}


def api_types():
    libs = libraries()
    if libs:
        cte, cte_args = libfolders_cte(libs)
        cnt = ({r['LibId']: r['n'] for r in q(
            cte + "SELECT f.LibId, COUNT(*) AS n FROM BaseItems b JOIN _libfolders f ON f.FolderId = b.ParentId "
                  f"WHERE NOT ({SYSTEM_ITEM}) GROUP BY f.LibId", cte_args)} if cte else {})
        items = [{'key': 'lib:' + l['Id'], 'label': l['Name'] or l['Id'], 'n': cnt.get(l['Id'], 0)}
                 for l in libs]
        roots = STATE['roots']
        ph, pa = ids_in([r['Id'] for r in roots])
        kids = {r['ParentId']: r['n'] for r in q(
            f"SELECT ParentId, COUNT(*) AS n FROM BaseItems WHERE ParentId IN {ph} "
            f"AND NOT ({SYSTEM_ITEM}) GROUP BY ParentId", pa)}
        bad = [r for r in roots if r['Kind'] == 'lib' and r['Status'] not in ('ok', 'unknown')]
        orph = [r for r in roots if r['Kind'] == 'orph']
        if bad:
            items.append({'key': 'nodisk', 'label': tr('cat_nodisk'),
                          'n': sum(kids.get(r['Id'], 0) for r in bad)})
            for r in sorted(bad, key=lambda x: x['Path']):
                items.append({'key': 'root:' + r['Id'], 'n': kids.get(r['Id'], 0),
                              'label': tr('cat_root_bad', path=r['Path'], status=status_short(r['Status']))})
        if orph:
            items.append({'key': 'orph', 'label': tr('cat_orph'), 'n': len(orph)})
            for r in sorted(orph, key=lambda x: x['Path']):
                items.append({'key': 'root:' + r['Id'], 'n': kids.get(r['Id'], 0),
                              'label': tr('cat_root_orph', path=r['Path'], status=status_long(r['Status']))})
        return {'mode': 'library', 'items': items}
    rows = q(f'SELECT Type, COUNT(*) AS n FROM BaseItems WHERE NOT ({SYSTEM_ITEM}) GROUP BY Type ORDER BY n DESC')
    return {'mode': 'type',
            'items': [{'key': 'type:' + r['Type'], 'label': short(r['Type']), 'n': r['n']} for r in rows]}


def api_list(params):
    t = params.get('type', [''])[0]
    text = params.get('q', [''])[0]
    sort = params.get('sort', ['name'])[0]
    try:
        limit = int(params.get('limit', ['2000'])[0])
    except (TypeError, ValueError):
        limit = 2000
    limit = max(1, min(5000, limit))
    try:
        offset = int(params.get('offset', ['0'])[0])
    except (TypeError, ValueError):
        offset = 0
    offset = max(0, offset)
    libs = libraries()
    where, args = [f'NOT ({SYSTEM_ITEM})'], []
    if t.startswith('lib:'):
        lib = next((l for l in libs if l['Id'] == t[4:]), None) if t[4:] else None
        ph, pa = ids_in(lib['folders'] if lib else [])
        where.append(f'ParentId IN {ph}')
        args += pa
    elif t.startswith('type:'):
        where.append('Type = ?')
        args.append(t[5:])
    elif t == 'nodisk':
        ids = [r['Id'] for r in STATE['roots']
               if r['Kind'] == 'lib' and r['Status'] not in ('ok', 'unknown')]
        ph, pa = ids_in(ids)
        where.append(f'ParentId IN {ph}')
        args += pa
    elif t == 'orph':
        ph, pa = ids_in([r['Id'] for r in STATE['roots'] if r['Kind'] == 'orph'])
        where.append(f'Id IN {ph}')
        args += pa
    elif t.startswith('root:'):
        where.append('ParentId = ?')
        args.append(t[5:])
    elif libs:
        ph, pa = ids_in(f for l in libs for f in l.get('folders', []))
        where.append(f'ParentId IN {ph}')
        args += pa
    disk = params.get('disk', [''])[0]
    if disk:
        where.append('TopParentId = ?')
        args.append(disk)
    if text:
        where.append('(Name LIKE ? OR Path LIKE ? OR SeriesName LIKE ?)')
        args += [f'%{text}%'] * 3
    w = ('WHERE ' + ' AND '.join(where)) if where else ''
    scan_all = sort in ('only', 'problems')  # te tryby muszą znać problemy wszystkich pozycji
    sql = ('SELECT Id, Name, Type, Path, TopParentId, ProductionYear, SeriesName FROM BaseItems ' + w
           + ' ORDER BY lower(COALESCE(NULLIF(Name, \'\'), SortName)), COALESCE(ProductionYear,0), Id')
    if scan_all:
        rows = q(sql, args)
    else:
        rows = q(sql + ' LIMIT ? OFFSET ?', args + [limit, offset])
    pm = problem_map()
    for r in rows:
        e = pm.get(r['Id'])
        r['problems'] = e['n'] if e else 0
        r['reasons'] = sorted(reason_text(x) for x in e['reasons']) if e else []
    annotate_disks(rows)
    if scan_all:
        if sort == 'only':
            rows = [r for r in rows if r['problems']]
        rows.sort(key=lambda r: -r['problems'])  # sort stabilny: w grupie zostaje kolejność alfabetyczna
        rows = rows[offset:offset + limit]
    imgs = images_for([r['Id'] for r in rows])
    for r in rows:
        r['short'] = short(r['Type'])
        r['images'] = imgs.get(r['Id'], [])
    annotate_exists(rows)
    annotate_suggest(rows)
    return rows


def api_tree(params):
    root_id = params.get('id', [''])[0]
    root = q(f'SELECT Id FROM BaseItems WHERE Id = ? AND NOT ({SYSTEM_ITEM})', (root_id,))
    if not root:
        return []
    cols = 'Id, Name, Type, Path, ParentId, TopParentId, SeriesId, IndexNumber, ParentIndexNumber, ProductionYear, Size'
    desc = q(f'''WITH RECURSIVE t(DescendantId) AS (
                   SELECT Id FROM BaseItems WHERE Id = ?
                   UNION
                   SELECT b.Id FROM BaseItems b JOIN t ON b.ParentId = t.DescendantId WHERE NOT ({SYSTEM_ITEM}))
                 SELECT {cols} FROM BaseItems WHERE Id IN (SELECT DescendantId FROM t)''', (root_id,))
    in_tree = {r['Id'] for r in desc}
    extra = q(f'SELECT {cols} FROM BaseItems WHERE (SeriesId = ? OR SeasonId = ?) AND NOT ({SYSTEM_ITEM})',
              (root_id, root_id))
    extra = [r for r in extra if r['Id'] not in in_tree]
    for r in extra:
        r['extra'] = True

    children = {}
    for r in desc:
        children.setdefault(r['ParentId'], []).append(r)

    def key(r):
        return (r['ParentIndexNumber'] if r['ParentIndexNumber'] is not None else -1,
                r['IndexNumber'] if r['IndexNumber'] is not None else -1,
                (r['Name'] or '').lower())

    ordered = []

    def walk(node, depth):
        node['depth'] = depth
        ordered.append(node)
        for c in sorted(children.get(node['Id'], []), key=key):
            walk(c, depth + 1)

    walk(next(r for r in desc if r['Id'] == root_id), 0)
    for r in sorted(extra, key=key):
        r['depth'] = 1
        ordered.append(r)

    by_id = {r['Id']: r['reasons'] for r in get_problems()}
    imgs = images_for([r['Id'] for r in ordered])
    for r in ordered:
        r['short'] = short(r['Type'])
        r['images'] = imgs.get(r['Id'], [])
        r['reasons'] = [reason_text(x) for x in by_id.get(r['Id'], [])]
    annotate_exists(ordered)
    annotate_disks(ordered)
    annotate_suggest(ordered)
    return ordered


# ---------- usuwanie (kopia robocza) i upload (oryginał) ----------

def api_delete(ids, force=False):
    if not isinstance(ids, list) or not ids or not all(isinstance(x, str) for x in ids):
        raise ValueError(tr('e_no_ids'))
    if len(ids) > 50000:
        raise ValueError(tr('e_too_many'))
    risky = risky_disks(ids)
    red = [d for d in risky if d['status'] == 'missing']
    if red and not force:
        lst = ', '.join(f"{d['path'] or d['status']} ({d['n']})" for d in red)
        raise ValueError(tr('e_disk_blocked', disks=lst))
    with LOCK:
        con = STATE['con']
        if STATE.get('repair'):
            raise ValueError(tr('repair_separate'))
        con.execute('BEGIN')
        deleted = 0
        try:
            for i in range(0, len(ids), 500):
                part = ids[i:i + 500]
                placeholders = ','.join('?' for _ in part)
                if con.execute(f'SELECT 1 FROM BaseItems WHERE Id IN ({placeholders}) AND ({SYSTEM_ITEM})',
                               part).fetchone():
                    raise ValueError(tr('e_system_record'))
                cur = con.execute(f'DELETE FROM BaseItems WHERE Id IN ({placeholders})', part)
                deleted += cur.rowcount
            con.execute('COMMIT')
        except Exception:
            con.execute('ROLLBACK')
            raise
        edited = set(STATE.get('edited') or [])
        removed_edited = edited.intersection(ids)
        STATE['edited'] = sorted(edited - removed_edited)
        STATE['dirty'] += deleted - len(removed_edited)
        STATE['deleted'] = list(dict.fromkeys(STATE['deleted'] + ids))
        STATE['problems'] = None
        STATE['pmap'] = None
        STATE['libs'] = None
        return {'deleted': deleted, 'requested': len(ids), 'dirty': STATE['dirty']}


EDIT_FIELDS = {
    'name': 'Name',
    'sortname': 'SortName',
    'productionyear': 'ProductionYear',
    'indexnumber': 'IndexNumber',
    'parentindexnumber': 'ParentIndexNumber',
    'seriesname': 'SeriesName',
}


ADV_FIELDS = {
    'parentid': 'ParentId',
    'topparentid': 'TopParentId',
    'seriesid': 'SeriesId',
    'seasonid': 'SeasonId',
    'primaryversionid': 'PrimaryVersionId',
}


def api_item(params):
    rid = params.get('id', [''])[0]
    rows = q('SELECT * FROM BaseItems WHERE Id=?', (rid,))
    if not rows:
        raise ValueError(tr('e_item_missing'))
    return rows[0]


def _base_item_columns(con):
    try:
        return {row[1] for row in con.execute('PRAGMA table_info(BaseItems)')}
    except sqlite3.Error:
        return set()


def _json_constant(name):
    raise ValueError(f'{name} is not valid JSON')


def _adv_text(value, field, maxlen=500):
    if value is None:
        return None
    if not isinstance(value, str):
        raise ValueError(tr('e_edit_invalid', field=field))
    value = value.strip()
    if len(value) > maxlen:
        raise ValueError(tr('e_edit_invalid', field=field))
    return value or None


def _advanced_updates(con, rid, fields, columns):
    updates, values = [], []
    if 'path' in fields and 'Path' in columns:
        value = fields['path']
        if value is None:
            value = ''
        if not isinstance(value, str):
            raise ValueError(tr('e_edit_invalid', field='Path'))
        value = value.strip()
        if len(value) > 4096:
            raise ValueError(tr('e_edit_invalid', field='Path'))
        updates.append(f'{qi("Path")}=?')
        values.append(value or None)
    if 'data' in fields and 'Data' in columns:
        value = fields['data']
        if value is None:
            value = ''
        if not isinstance(value, str):
            raise ValueError(tr('e_edit_invalid', field='Data'))
        value = value.strip()
        if value:
            try:
                parsed = json.loads(value, parse_constant=_json_constant)
            except ValueError as exc:
                raise ValueError(tr('e_edit_json', err=str(exc)))
            if not isinstance(parsed, dict):
                raise ValueError(tr('e_edit_data_object'))
            value = json.dumps(parsed, ensure_ascii=False, separators=(',', ':'))
        else:
            value = None
        updates.append(f'{qi("Data")}=?')
        values.append(value)
    for key, column in ADV_FIELDS.items():
        if key not in fields or column not in columns:
            continue
        value = _adv_text(fields[key], column)
        if value:
            if value == rid:
                raise ValueError(tr('e_edit_invalid', field=column))
            if not con.execute('SELECT 1 FROM BaseItems WHERE Id=?', (value,)).fetchone():
                raise ValueError(tr('e_edit_ref_missing', field=column, id=value))
            if column == 'ParentId':
                seen = set()
                current = value
                while current and current not in seen:
                    if current == rid:
                        raise ValueError(tr('e_edit_cycle'))
                    seen.add(current)
                    row = con.execute('SELECT ParentId FROM BaseItems WHERE Id=?', (current,)).fetchone()
                    current = (row[0] if row else None) or None
        updates.append(f'{qi(column)}=?')
        values.append(value)
    for key, column in (('forcedsortname', 'ForcedSortName'), ('originaltitle', 'OriginalTitle')):
        if key in fields and column in columns:
            value = _adv_text(fields[key], column)
            updates.append(f'{qi(column)}=?')
            values.append(value)
    return updates, values


def api_edit(body):
    """Edytuje bezpieczne i zaawansowane pola BaseItems w kopii roboczej."""
    if STATE['con'] is None:
        raise ValueError(tr('e_no_db'))
    body = body or {}
    rid = body.get('id')
    fields = body.get('fields')
    if not isinstance(rid, str) or not rid or not isinstance(fields, dict):
        raise ValueError(tr('e_edit_no_fields'))
    advanced = bool(body.get('advanced'))
    updates, values = [], []
    for key, column in EDIT_FIELDS.items():
        if key not in fields:
            continue
        value = fields[key]
        if column in ('ProductionYear', 'IndexNumber', 'ParentIndexNumber'):
            if value is None or (isinstance(value, str) and not value.strip()):
                value = None
            else:
                if isinstance(value, bool):
                    raise ValueError(tr('e_edit_number', field=column))
                try:
                    if isinstance(value, float) and not value.is_integer():
                        raise ValueError
                    value = int(value)
                except (TypeError, ValueError, OverflowError):
                    raise ValueError(tr('e_edit_number', field=column))
                limit = 9999 if column == 'ProductionYear' else 1000000
                if not 0 <= value <= limit:
                    raise ValueError(tr('e_edit_number', field=column))
        else:
            if value is None:
                value = ''
            if not isinstance(value, str):
                raise ValueError(tr('e_edit_invalid', field=column))
            value = value.strip()
            if column == 'Name' and not value:
                raise ValueError(tr('e_edit_name'))
            if len(value) > 500:
                raise ValueError(tr('e_edit_invalid', field=column))
            value = value or None
        updates.append(f'{qi(column)}=?')
        values.append(value)
    with LOCK:
        con = STATE['con']
        if STATE.get('repair'):
            raise ValueError(tr('repair_separate'))
        if con.execute(f'SELECT 1 FROM BaseItems WHERE Id=? AND ({SYSTEM_ITEM})', (rid,)).fetchone():
            raise ValueError(tr('e_system_record'))
        if advanced:
            au, av = _advanced_updates(con, rid, fields, _base_item_columns(con))
            updates += au
            values += av
        if not updates:
            raise ValueError(tr('e_edit_no_fields'))
        values.append(rid)
        con.execute('BEGIN')
        try:
            cur = con.execute('UPDATE BaseItems SET ' + ', '.join(updates) + ' WHERE Id=?', values)
            if cur.rowcount != 1:
                raise ValueError(tr('e_item_missing'))
            con.execute('COMMIT')
        except Exception:
            con.execute('ROLLBACK')
            raise
        edited = set(STATE.get('edited') or [])
        if rid not in edited:
            STATE['dirty'] += 1
            STATE['edited'] = sorted(edited | {rid})
        STATE['problems'] = None
        STATE['pmap'] = None
        STATE['libs'] = None
        STATE['roots'] = []
    return {'ok': True, 'id': rid, 'dirty': STATE['dirty'], 'edited': len(STATE['edited'])}


def replay_basic_edits(fresh, ids):
    """Apply simple metadata changes to a fresh private copy, before swapping sessions."""
    original = ro_connect(STATE['orig'])
    try:
        original.row_factory = sqlite3.Row
        if fresh.execute("SELECT 1 FROM sqlite_master WHERE type='trigger' AND lower(tbl_name)='baseitems'").fetchone():
            raise RuntimeError(tr('e_rebase_edited'))
        for rid in ids:
            rows = [db.execute("SELECT * FROM BaseItems WHERE Id=?", (rid,)).fetchone()
                    for db in (original, STATE['con'], fresh)]
            if any(row is None for row in rows):
                raise RuntimeError(tr('e_rebase_edited'))
            old, edited, current = map(dict, rows)
            if old != current or old.keys() != edited.keys():
                raise RuntimeError(tr('e_rebase_edited'))
            changes = [k for k in old if old[k] != edited[k]]
            if not changes or not set(changes).issubset(EDIT_FIELDS.values()):
                raise RuntimeError(tr('e_rebase_edited'))
            fields = ', '.join(qi(k) + '=?' for k in changes)
            if fresh.execute(f"UPDATE BaseItems SET {fields} WHERE Id=?",
                             [edited[k] for k in changes] + [rid]).rowcount != 1:
                raise RuntimeError(tr('e_rebase_edited'))
    finally:
        original.close()


def rebase_work():
    """Oryginał zmienił się od pobrania kopii (typowo: Jellyfin zapisuje bazę przy zamykaniu).
    Pobiera go ponownie i stosuje te same usunięcia (po GUID), więc zmiany Jellyfina zostają zachowane."""
    ids = list(STATE['deleted'])
    before = STATE['dirty']
    if STATE.get('edited'):
        if ids or STATE.get('repair') or STATE['sig'] is None:
            raise RuntimeError(tr('e_rebase_edited'))
        with LOCK:
            open_copy(STATE['src'], replay=STATE['edited'])
        return {'before': before, 'after': STATE['dirty']}
    with LOCK:
        plan = STATE.get('repair')
        open_copy(STATE['src'])
        if plan and STATE['sig'] is not None:
            repair_work(plan)
    if STATE['sig'] is None:
        raise RuntimeError(tr('e_changing'))
    if ids:
        api_delete(ids)
    if STATE['dirty'] == 0:
        raise ValueError(tr('e_nothing_left'))
    return {'before': before, 'after': STATE['dirty']}


class SchemaWarning(RuntimeError):
    """Baza nie zawiera tabel obecnych w oryginale — wymaga potwierdzenia (force_schema)."""

    def __init__(self, msg, missing=None):
        super().__init__(msg)
        self.missing = list(missing or [])


def schema_missing(orig_path, new_path):
    """Tabele obecne w oryginale, których brakuje w nowej bazie (bez sqlite_*)."""
    def names(p):
        con = ro_connect(p)
        try:
            return {r[0] for r in con.execute(
                "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'")}
        finally:
            con.close()
    try:
        a = names(orig_path)
        b = names(new_path)
    except sqlite3.Error:
        return []
    return sorted(a - b)


class DbError(ValueError):
    """Błąd otwarcia bazy z kluczem tłumaczenia (powód lokalizowany przy żądaniu)."""

    def __init__(self, key, **kw):
        super().__init__(tr(key, **kw))
        self.key = key
        self.kw = kw


def api_upload(do_backup, ver='', force_schema=False, manage_service=False):
    ver = str(ver or last_known_jf_version() or '').strip()
    if STATE['kind'] == 'upload':
        raise ValueError(tr('e_upload_mode'))
    src = STATE['src']
    if STATE['dirty'] == 0:
        raise ValueError(tr('e_no_changes'))
    win_svc, win_managed = win_write_context(manage_service)
    if not win_managed:
        ensure_jf_stopped()
    folder = os.path.dirname(os.path.abspath(src))
    writable = IS_ROOT or (os.access(src, os.W_OK) and os.access(folder, os.W_OK))
    if not writable and not priv_alive() and not win_helper_available():
        raise NeedAdmin(tr('e_write_src', src=src))
    rebased = None
    if STATE['sig'] is None or file_sig(src) != STATE['sig']:
        rebased = rebase_work()
    if (STATE.get('repair') or {}).get('mode') == 'purge':
        do_backup = True
        STATE['session_bak'] = None
    st = fs_stat_many([src])[0]
    if not st['e']:
        raise RuntimeError(tr('e_read_src', src=src))
    if not STATE.get('anchor_id'):
        history_add_anchor(ver)  # główny backup sesji, poza limitem historii

    scratch = tempfile.mkdtemp(prefix='jfup_', dir=work_tmp())
    hist = None
    try:
        backup = None
        restart_ok = None
        restart_error = ''
        sig_live = file_sig(src)
        if sig_live != STATE['sig']:
            raise RuntimeError(tr('e_changing'))
        use_helper = bool(os.name == 'nt' and win_helper_available()
                          and (win_managed or not writable))
        if not use_helper and do_backup and not STATE.get('session_bak'):
            backup = free_backup_name(src)
            tb = os.path.join(scratch, 'backup.db')
            live = os.path.join(scratch, 'live.db')
            sig_live = copy_db_files(src, live)  # kopia z żywego pliku, nie ze snapshotu
            o = ro_connect(live)
            b = sqlite3.connect(tb)
            o.backup(b)
            b.close()
            o.close()
            install_file(tb, backup, st)
            STATE['session_bak'] = backup
            prune_bak_files(src)
            STATE['bak_prompt'] = bak_prompt_state(src)

        tn = os.path.join(scratch, 'new.db')
        with LOCK:
            w = sqlite3.connect(tn)
            STATE['con'].backup(w)
            w.close()
        c = sqlite3.connect(tn)
        res = c.execute('PRAGMA quick_check').fetchone()[0]
        c.close()
        if res != 'ok':
            raise RuntimeError(tr('e_quickcheck', res=str(res)))
        missing = schema_missing(STATE['orig'], tn)
        if missing and not force_schema:
            raise SchemaWarning(tr('e_schema_blocked', tables=', '.join(missing)), missing)
        if use_helper:
            helper_res = win_install_database(
                tn, src, backup=bool(do_backup and not STATE.get('session_bak')),
                restart=True, service=win_service_name(win_svc),
                bak_keep=bak_keep_limit())
            backup = helper_res.get('backup') or backup
            if backup:
                STATE['session_bak'] = backup
                STATE['bak_prompt'] = bak_prompt_state(src)
            restart_ok = helper_res.get('restart_ok')
            restart_error = helper_res.get('restart_error') or ''
        if not use_helper and file_sig(src) != sig_live:
            raise RuntimeError(tr('e_changing'))  # Jellyfin zdążył zapisać bazę przed podmianą
        if not use_helper:
            install_file(tn, src, st)          # atomowa podmiana (zapis obok + rename)
            for suf in ('-wal', '-shm'):       # stare pliki WAL/SHM oryginału nie mogą zostać przy nowej bazie
                remove_file(src + suf)
        try:
            hist = history_add(ver, tn)
        except (OSError, sqlite3.Error):
            hist = None
    finally:
        shutil.rmtree(scratch, ignore_errors=True)
    sent = STATE['dirty']
    with LOCK:
        open_copy(src)
    return {'sent': sent, 'backup': backup, 'rebased': rebased,
            'session_backup_used': bool(do_backup and not backup and STATE.get('session_bak')),
            'history': hist['id'] if hist else None,
            'managed': bool(win_managed), 'restart_ok': restart_ok,
            'restart_error': restart_error}


# ---------- historia uploadów ----------

def history_limit():
    try:
        n = int(SETTINGS.get('history_max', 5))
    except (TypeError, ValueError):
        n = 5
    return max(1, min(50, n))


def history_file(rec):
    rid = rec.get('id') if isinstance(rec, dict) else None
    if not isinstance(rid, str) or not re.fullmatch(r'[A-Za-z0-9_-]{1,128}', rid):
        raise ValueError('Invalid history ID')
    rel = rec.get('file') or rid + '.db'
    if not isinstance(rel, str) or any(c in rel for c in '\\:\x00\r\n'):
        raise ValueError('Invalid history path')
    parts = rel.split('/')
    if rel != rid + '.db' and (len(parts) != 2 or parts[0] != rid or
            not parts[1] or parts[1].endswith((' ', '.')) or parts[1] != rec.get('db_name', parts[1])):
        raise ValueError('Invalid history filename')
    path = os.path.abspath(os.path.join(HISTORY_DIR, *parts))
    expected = os.path.join(expand_short_path(os.path.abspath(HISTORY_DIR)), *parts)
    if (os.path.normcase(os.path.realpath(path)) != os.path.normcase(expected)
            or (os.path.exists(path) and not os.path.isfile(path))):
        raise ValueError('Unsafe history link')
    return path


def history_load():
    try:
        if os.path.islink(HISTORY_DIR) or os.path.islink(HISTORY_INDEX):
            return []
        with open(HISTORY_INDEX, encoding='utf-8') as f:
            d = json.load(f)
        valid = []
        for record in d if isinstance(d, list) else ():
            try:
                history_file(record)
                valid.append(record)
            except (ValueError, OSError):
                continue
        return valid
    except (OSError, ValueError):
        return []


def history_save(recs):
    os.makedirs(HISTORY_DIR, exist_ok=True)
    if os.path.islink(HISTORY_DIR):
        raise ValueError('Unsafe history directory')
    fd, tmp = tempfile.mkstemp(dir=HISTORY_DIR)
    try:
        with os.fdopen(fd, 'w', encoding='utf-8') as f:
            json.dump(recs, f, ensure_ascii=False, indent=1)
        os.replace(tmp, HISTORY_INDEX)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)


def history_max_size_mb():
    try:
        n = int(SETTINGS.get('history_max_size_mb', 0))
    except (TypeError, ValueError):
        n = 0
    return max(0, min(1000000, n))


def history_protected(rec):
    return rec.get('role') == 'anchor' and rec.get('session') == STATE.get('session_id')


def history_record_size(rec):
    size = rec.get('size')
    if isinstance(size, int) and size >= 0:
        return size
    try:
        return os.path.getsize(history_file(rec))
    except OSError:
        return 0


def history_delete_record(rec):
    f = history_file(rec)
    try:
        os.remove(f)
    except FileNotFoundError:
        pass
    except OSError:
        return False
    try:
        if os.path.dirname(f) != os.path.abspath(HISTORY_DIR):
            os.rmdir(os.path.dirname(f))
    except OSError:
        pass
    return True


def history_prune():
    """Limity liczby i rozmiaru dotyczą zwykłych wpisów; anchor sesji jest chroniony."""
    recs = history_load()
    if not recs:
        return recs
    normal = [r for r in recs if not history_protected(r)]
    keep = normal[:history_limit()]
    drop = normal[history_limit():]
    max_size = history_max_size_mb()
    if max_size:
        cap = max_size * 1024 * 1024
        total = sum(history_record_size(r) for r in keep)
        while len(keep) > 1 and total > cap:
            old = keep.pop()
            total -= history_record_size(old)
            drop.append(old)
    dropped = set()
    for r in drop:
        if history_delete_record(r):
            dropped.add(r.get('id'))
    if dropped:
        recs = [r for r in recs if r.get('id') not in dropped]
        history_save(recs)
    return recs


def history_clear():
    """Czyści automatyczną historię; bieżący anchor sesji zostaje do zamknięcia programu."""
    recs = history_load()
    kept, cleared = [], 0
    for r in recs:
        if history_protected(r):
            kept.append(r)
            continue
        if history_delete_record(r):
            cleared += 1
        else:
            kept.append(r)
    if kept:
        history_save(kept)
    else:
        try:
            os.remove(HISTORY_INDEX)
        except OSError:
            pass
        try:
            os.rmdir(HISTORY_DIR)
        except OSError:
            pass
    return {'cleared': cleared, 'kept': len(kept)}


def history_verify():
    """Przy starcie sprawdza, czy pliki kopii nadal istnieją."""
    missing = [r.get('id', '?') for r in history_load() if not os.path.exists(history_file(r))]
    if missing:
        print('Historia: brak pliku kopii dla wpisów: ' + ', '.join(missing))
    return missing


def ro_connect(path):
    p = path.replace('\\', '/')
    return sqlite3.connect('file:' + quote(p, safe='/:') + '?mode=ro', uri=True)


def db_ids(path):
    con = ro_connect(path)
    try:
        return {r[0] for r in con.execute('SELECT Id FROM BaseItems')}
    finally:
        con.close()


def db_rows(path, ids):
    out = []
    con = ro_connect(path)
    try:
        ids = list(ids)
        for i in range(0, len(ids), 400):
            part = ids[i:i + 400]
            ph = ','.join('?' * len(part))
            for r in con.execute(f'SELECT Id, Name, Type, Path FROM BaseItems WHERE Id IN ({ph})', part):
                out.append({'Id': r[0], 'Name': r[1] or '', 'Type': short(r[2]), 'Path': r[3] or ''})
    finally:
        con.close()
    return out


COMPARE_MAX_CHANGES = 1000
COMPARE_IGNORE_COLUMNS = {'DateLastSaved', 'DateLastRefreshed'}
_COMPARE_DEVICE_RE = re.compile(r'^[0-9a-fA-F-]{32,36}$')


def _cmp_ident(name):
    return '"' + str(name).replace('"', '""') + '"'


def _cmp_text(value):
    if value is None:
        return ''
    if isinstance(value, bytes):
        return value.decode('utf-8', 'replace')
    return str(value)


def _cmp_table_columns(con, table='BaseItems'):
    try:
        return [r[1] for r in con.execute(f'PRAGMA table_info({_cmp_ident(table)})')]
    except sqlite3.Error:
        return []


def _cmp_table_ids(con, table):
    try:
        return {r[0] for r in con.execute(f'SELECT Id FROM {_cmp_ident(table)}')}
    except (sqlite3.Error, TypeError):
        return set()


def _cmp_last_migrations(con):
    try:
        rows = [r[0] for r in con.execute('SELECT MigrationId FROM __EFMigrationsHistory ORDER BY MigrationId')]
        return rows[-3:]
    except sqlite3.Error:
        return []


def _cmp_device_id(db_path):
    """Jellyfin trzyma ID instancji w data/device.txt, nie w jellyfin.db."""
    if not db_path:
        return None
    try:
        path = os.path.join(os.path.dirname(os.path.abspath(db_path)), 'device.txt')
        with open(path, encoding='utf-8', errors='replace') as f:
            value = f.read().strip()
    except OSError:
        return None
    return value.lower() if _COMPARE_DEVICE_RE.fullmatch(value) else None


def _cmp_normalize(column, value):
    if value is None:
        return None
    if column == 'Data' and isinstance(value, str):
        text = value.strip()
        if not text:
            return ''
        try:
            obj = json.loads(text)
        except (TypeError, ValueError):
            return value
        try:
            return 'json:' + json.dumps(obj, ensure_ascii=False, sort_keys=True, separators=(',', ':'))
        except (TypeError, ValueError):
            return value
    if isinstance(value, bytes):
        return 'bytes:' + value.hex()
    if isinstance(value, float):
        if math.isnan(value):
            return 'nan'
        if math.isinf(value):
            return 'inf' if value > 0 else '-inf'
    return value


def _cmp_display(value, limit=20000):
    if value is None:
        return None
    if isinstance(value, bytes):
        text = value.hex()
    elif isinstance(value, float):
        if math.isnan(value):
            text = 'NaN'
        elif math.isinf(value):
            text = 'Infinity' if value > 0 else '-Infinity'
        else:
            text = str(value)
    else:
        text = str(value)
    if len(text) > limit:
        return text[:limit] + '…'
    return text


def _cmp_hash(values):
    h = hashlib.sha1()
    for value in values:
        h.update(repr(value).encode('utf-8', 'replace'))
        h.update(b'\x1f')
    return h.digest()


def _cmp_rows(con, columns):
    """Id -> hash + lekkie pola opisowe; pełne wiersze pobieramy tylko dla różnic."""
    select = ', '.join(_cmp_ident(c) for c in columns)
    pos = {c: i for i, c in enumerate(columns)}
    compare_cols = [c for c in columns if c != 'Id']
    out = {}
    for row in con.execute(f'SELECT {select} FROM BaseItems'):
        rid = row[pos['Id']]
        values = [_cmp_normalize(c, row[pos[c]]) for c in compare_cols]
        out[rid] = {
            'hash': _cmp_hash(values),
            'name': _cmp_text(row[pos['Name']]) if 'Name' in pos else '',
            'type': short(_cmp_text(row[pos['Type']])) if 'Type' in pos else '',
            'path': _cmp_text(row[pos['Path']]) if 'Path' in pos else '',
        }
    return out


def _cmp_fetch(con, columns, ids):
    if not ids or not columns:
        return {}
    select = ', '.join(_cmp_ident(c) for c in columns)
    out = {}
    ids = list(ids)
    for start in range(0, len(ids), 400):
        part = ids[start:start + 400]
        marks = ','.join('?' * len(part))
        for row in con.execute(f'SELECT {select} FROM BaseItems WHERE Id IN ({marks})', part):
            out[row[0]] = {c: row[i] for i, c in enumerate(columns)}
    return out


def _cmp_json_text(value):
    if value is None:
        return ''
    if isinstance(value, bytes):
        value = value.decode('utf-8', 'replace')
    if isinstance(value, str):
        text = value.strip()
        if not text:
            return ''
        try:
            obj = json.loads(text)
        except (TypeError, ValueError):
            return value
        try:
            return json.dumps(obj, ensure_ascii=False, sort_keys=True, indent=2)
        except (TypeError, ValueError):
            return value
    return str(value)


def _cmp_diff_text(a, b, limit=60000):
    left = _cmp_json_text(a).splitlines()
    right = _cmp_json_text(b).splitlines()
    text = '\n'.join(difflib.unified_diff(left, right, fromfile='A', tofile='B', lineterm=''))
    if len(text) > limit:
        return text[:limit] + '\n… [diff truncated]'
    return text


def _cmp_key_fields(row, columns):
    out = []
    for name in ('Name', 'Type', 'Path', 'ParentId', 'SeriesId', 'SeasonId', 'IndexNumber', 'ProductionYear'):
        if name not in columns or name == 'Id':
            continue
        value = row.get(name)
        if name == 'Type':
            value = short(_cmp_text(value))
        out.append({'name': name, 'value': _cmp_display(value), 'null': value is None})
    return out


def _cmp_schema(con, columns):
    try:
        user_version = con.execute('PRAGMA user_version').fetchone()[0]
    except (sqlite3.Error, TypeError):
        user_version = None
    return {'column_count': len(columns), 'migrations': _cmp_last_migrations(con),
            'user_version': user_version}


def _cmp_instance(a_origin, b_path, a_ids, b_ids, a_users, b_users):
    dev_a = _cmp_device_id(a_origin)
    dev_b = _cmp_device_id(b_path)
    common_items = len(a_ids & b_ids)
    common_users = len(a_users & b_users)
    item_ratio = common_items / min(len(a_ids), len(b_ids)) if a_ids and b_ids else None
    user_ratio = common_users / min(len(a_users), len(b_users)) if a_users and b_users else None
    if dev_a and dev_b and dev_a != dev_b:
        verdict, reason = 'different', 'device'
    elif dev_a and dev_b:
        if a_ids and b_ids and common_items == 0:
            verdict, reason = 'different', 'ids'
        else:
            verdict, reason = 'same', 'device'
    elif a_ids and b_ids:
        if item_ratio >= 0.5:
            verdict, reason = 'same', 'ids'
        elif item_ratio == 0:
            verdict, reason = 'different', 'ids'
        else:
            verdict, reason = 'unknown', 'partial'
    elif a_users and b_users:
        if user_ratio >= 0.5:
            verdict, reason = 'same', 'users'
        elif user_ratio == 0:
            verdict, reason = 'different', 'users'
        else:
            verdict, reason = 'unknown', 'partial'
    else:
        verdict, reason = 'unknown', 'insufficient'
    return {
        'verdict': verdict,
        'reason': reason,
        'device_a': bool(dev_a),
        'device_b': bool(dev_b),
        'device_match': (dev_a == dev_b) if (dev_a and dev_b) else None,
        'items_a': len(a_ids),
        'items_b': len(b_ids),
        'common_items': common_items,
        'items_ratio': round(item_ratio, 4) if item_ratio is not None else None,
        'users_a': len(a_users),
        'users_b': len(b_users),
        'common_users': common_users,
        'users_ratio': round(user_ratio, 4) if user_ratio is not None else None,
    }


def compare_databases(a_path, b_path, a_origin=None, include_technical=False, max_changes=COMPARE_MAX_CHANGES):
    """Porównuje BaseItems w dwóch bazach; tylko odczyt, B jest kopiowana do snapshotu."""
    if not a_path:
        raise ValueError(tr('e_no_db'))
    if not b_path:
        raise ValueError(tr('e_empty_path'))
    max_changes = max(1, min(5000, int(max_changes or COMPARE_MAX_CHANGES)))
    tmp = tempfile.mkdtemp(prefix='jfcmp_', dir=work_tmp())
    b_snapshot = os.path.join(tmp, 'b.db')
    con_a = con_b = None
    try:
        copy_db_files(b_path, b_snapshot)
        con_a = ro_connect(a_path)
        con_b = ro_connect(b_snapshot)
        cols_a = _cmp_table_columns(con_a)
        cols_b = _cmp_table_columns(con_b)
        if not cols_a or not cols_b:
            raise ValueError(tr('e_compare_no_table'))
        if 'Id' not in cols_a or 'Id' not in cols_b:
            raise ValueError(tr('e_compare_no_id'))
        common = ['Id'] + [c for c in cols_a if c != 'Id' and c in cols_b]
        compare_cols = [c for c in common if include_technical or c not in COMPARE_IGNORE_COLUMNS]
        a_rows = _cmp_rows(con_a, compare_cols)
        b_rows = _cmp_rows(con_b, compare_cols)
        a_ids, b_ids = set(a_rows), set(b_rows)
        common_ids = a_ids & b_ids
        added_ids = b_ids - a_ids
        removed_ids = a_ids - b_ids
        changed_ids = {rid for rid in common_ids if a_rows[rid]['hash'] != b_rows[rid]['hash']}

        def order(rid, rows):
            row = rows[rid]
            return (row['name'].casefold(), row['name'], rid)

        added_order = sorted(added_ids, key=lambda rid: order(rid, b_rows))
        removed_order = sorted(removed_ids, key=lambda rid: order(rid, a_rows))
        changed_order = sorted(changed_ids, key=lambda rid: order(rid, a_rows))
        added_show = added_order[:max_changes]
        removed_show = removed_order[:max_changes]
        changed_show = changed_order[:max_changes]
        added_full = _cmp_fetch(con_b, compare_cols, added_show)
        removed_full = _cmp_fetch(con_a, compare_cols, removed_show)
        changed_a = _cmp_fetch(con_a, compare_cols, changed_show)
        changed_b = _cmp_fetch(con_b, compare_cols, changed_show)

        added = []
        for rid in added_show:
            row = added_full.get(rid, {})
            meta = b_rows[rid]
            added.append({'id': rid, 'name': meta['name'], 'type': meta['type'], 'path': meta['path'],
                          'fields': _cmp_key_fields(row, compare_cols)})
        removed = []
        for rid in removed_show:
            row = removed_full.get(rid, {})
            meta = a_rows[rid]
            removed.append({'id': rid, 'name': meta['name'], 'type': meta['type'], 'path': meta['path'],
                            'fields': _cmp_key_fields(row, compare_cols)})
        changed = []
        for rid in changed_show:
            row_a = changed_a.get(rid, {})
            row_b = changed_b.get(rid, {})
            fields = []
            for name in compare_cols:
                if name == 'Id':
                    continue
                value_a, value_b = row_a.get(name), row_b.get(name)
                if _cmp_normalize(name, value_a) == _cmp_normalize(name, value_b):
                    continue
                field = {'name': name, 'a': _cmp_display(value_a), 'b': _cmp_display(value_b),
                         'a_null': value_a is None, 'b_null': value_b is None}
                if name == 'Data':
                    field['diff'] = _cmp_diff_text(value_a, value_b)
                fields.append(field)
            type_a = short(_cmp_text(row_a.get('Type')))
            type_b = short(_cmp_text(row_b.get('Type')))
            name = _cmp_text(row_a.get('Name')) or _cmp_text(row_b.get('Name'))
            path = _cmp_text(row_a.get('Path')) or _cmp_text(row_b.get('Path'))
            changed.append({'id': rid, 'name': name,
                            'type': type_a if type_a == type_b else f'{type_a} → {type_b}',
                            'path': path, 'fields': fields})

        a_users = _cmp_table_ids(con_a, 'Users')
        b_users = _cmp_table_ids(con_b, 'Users')
        schema_a = _cmp_schema(con_a, cols_a)
        schema_b = _cmp_schema(con_b, cols_b)
        only_a = [c for c in cols_a if c not in cols_b]
        only_b = [c for c in cols_b if c not in cols_a]
        migration_mismatch = schema_a['migrations'][-1:] != schema_b['migrations'][-1:]
        unchanged = len(common_ids) - len(changed_ids)
        return {
            'ok': True,
            'a': {'path': a_origin or a_path, 'items': len(a_ids), 'users': len(a_users)},
            'b': {'path': os.path.abspath(b_path), 'items': len(b_ids), 'users': len(b_users)},
            'instance': _cmp_instance(a_origin or a_path, b_path, a_ids, b_ids, a_users, b_users),
            'schema': {'a': schema_a, 'b': schema_b, 'only_a': only_a, 'only_b': only_b,
                       'mismatch': bool(only_a or only_b or migration_mismatch),
                       'migration_mismatch': migration_mismatch},
            'counts': {'added': len(added_ids), 'removed': len(removed_ids), 'changed': len(changed_ids),
                       'unchanged': unchanged, 'items_a': len(a_ids), 'items_b': len(b_ids)},
            'added': added,
            'removed': removed,
            'changed': changed,
            'truncated': {'added': len(added_order) > max_changes,
                          'removed': len(removed_order) > max_changes,
                          'changed': len(changed_order) > max_changes},
            'include_technical': bool(include_technical),
        }
    finally:
        if con_a is not None:
            con_a.close()
        if con_b is not None:
            con_b.close()
        shutil.rmtree(tmp, ignore_errors=True)


def work_ids():
    with LOCK:
        return {r[0] for r in STATE['con'].execute('SELECT Id FROM BaseItems')}


def history_add(ver, snapshot_path):
    """Zapisuje kopię wgranej bazy i wpis w historii (różnica względem snapshotu orig)."""
    try:
        orig_ids = db_ids(STATE['orig'])
    except sqlite3.Error:
        orig_ids = set()
    cur_ids = work_ids()
    rem_ids = orig_ids - cur_ids
    add_ids = cur_ids - orig_ids
    removed = db_rows(STATE['orig'], rem_ids)
    added = db_rows(STATE['work'], add_ids)
    edited_ids = sorted(STATE.get('edited') or [])
    edited = db_rows(STATE['work'], edited_ids) if edited_ids else []

    os.makedirs(HISTORY_DIR, exist_ok=True)
    rid = time.strftime('%Y%m%d-%H%M%S')
    n = 1
    while os.path.exists(os.path.join(HISTORY_DIR, rid)):
        n += 1
        rid = time.strftime('%Y%m%d-%H%M%S') + '-' + str(n)
    base = os.path.basename(STATE.get('src') or '') or 'jellyfin.db'
    folder = os.path.join(HISTORY_DIR, rid)
    os.mkdir(folder, 0o700)
    dst = history_file(dict(id=rid, file=rid + "/" + base))
    shutil.copyfile(snapshot_path, dst)
    rec = {'id': rid, 'ts': time.strftime('%Y-%m-%d %H:%M:%S'), 'ver': (ver or '').strip(),
           'removed': len(rem_ids), 'added': len(add_ids), 'edited': len(edited_ids),
           'items_removed': removed[:1000], 'items_added': added[:1000],
           'items_edited': edited[:1000],
           'size': os.path.getsize(dst), 'file': rid + '/' + base, 'db_name': base}
    history_save([rec] + history_load())
    history_prune()
    return rec


def history_add_anchor(ver=''):
    """Główny backup sesji: kopia oryginału sprzed pierwszego Uploadu w procesie."""
    if STATE.get('anchor_id'):
        return None
    os.makedirs(HISTORY_DIR, exist_ok=True)
    rid = time.strftime('%Y%m%d-%H%M%S')
    n = 1
    while os.path.exists(os.path.join(HISTORY_DIR, rid)):
        n += 1
        rid = time.strftime('%Y%m%d-%H%M%S') + '-' + str(n)
    base = os.path.basename(STATE.get('src') or '') or 'jellyfin.db'
    folder = os.path.join(HISTORY_DIR, rid)
    os.mkdir(folder, 0o700)
    dst = history_file(dict(id=rid, file=rid + "/" + base))
    con = sqlite3.connect(STATE['orig'])
    out = sqlite3.connect(dst)
    try:
        con.backup(out)
    finally:
        out.close()
        con.close()
    rec = {'id': rid, 'ts': time.strftime('%Y-%m-%d %H:%M:%S'), 'ver': (ver or '').strip(),
           'removed': 0, 'added': 0, 'edited': 0, 'items_removed': [], 'items_added': [], 'items_edited': [],
           'size': os.path.getsize(dst), 'file': rid + '/' + base, 'db_name': base,
           'role': 'anchor', 'session': STATE.get('session_id')}
    history_save([rec] + history_load())
    STATE['anchor_id'] = rid
    history_prune()
    return rec


def api_history(params):
    rid = params.get('id', [''])[0]
    recs = history_load()
    if rid:
        for r in recs:
            if r.get('id') == rid:
                return r
        raise ValueError(tr('e_history_missing'))
    out = [{k: v for k, v in r.items() if k not in ('items_removed', 'items_added')} for r in recs]
    for r in out:
        r['exists'] = os.path.exists(history_file(r))
        r['protected'] = history_protected(r)
    return {'limit': history_limit(), 'max_size_mb': history_max_size_mb(),
            'bak_keep': bak_keep_limit(), 'records': out}


def api_history_post(body):
    action = (body or {}).get('action')
    if action == 'clear':
        return {'ok': True, **history_clear()}
    raise ValueError(tr('e_unknown_action'))


def bak_keep_limit():
    try:
        n = int(SETTINGS.get('bak_keep', 10))
    except (TypeError, ValueError):
        n = 10
    return max(0, min(10, n))


def bak_files(db_path):
    """Programowe kopie <baza>-*.bak jako (mtime, ścieżka), najnowsze pierwsze."""
    if not db_path:
        return []
    folder = os.path.dirname(os.path.abspath(db_path))
    prefix = os.path.basename(db_path) + '-'
    try:
        names = os.listdir(folder)
    except OSError:
        return []
    files = []
    for name in names:
        if not (name.startswith(prefix) and name.endswith('.bak')):
            continue
        path = os.path.join(folder, name)
        try:
            if os.path.isfile(path):
                files.append((os.path.getmtime(path), path))
        except OSError:
            pass
    files.sort(reverse=True)
    return files


def bak_prompt_state(db_path):
    """Prompt przy starcie: .bak jest co najmniej dwukrotnie więcej niż limit."""
    keep = bak_keep_limit()
    if not keep or not db_path:
        return None
    files = bak_files(db_path)
    if len(files) < keep * 2:
        return None
    return {'count': len(files), 'limit': keep, 'src': os.path.abspath(db_path)}


def prune_bak_files(db_path, details=False, elevate=False):
    """Opcjonalnie zostawia N najnowszych plików <baza>-*.bak; ręcznych kopii nie rusza."""
    result = {'removed': 0, 'failed': 0}
    keep = bak_keep_limit()
    if not keep or not db_path:
        return result if details else 0
    files = bak_files(db_path)
    current = STATE.get('session_bak') or ''
    current_key = os.path.normcase(os.path.abspath(current)) if current else ''
    keep_others = max(0, keep - (1 if current and os.path.isfile(current) else 0))
    to_remove = []
    for _, path in files:
        if current_key and os.path.normcase(os.path.abspath(path)) == current_key:
            continue
        if keep_others > 0:
            keep_others -= 1
            continue
        to_remove.append(path)
    if not to_remove:
        return result if details else 0
    if elevate and os.name == 'nt' and win_helper_available():
        denied = 0
        for path in to_remove:
            try:
                os.remove(path)
                result['removed'] += 1
            except FileNotFoundError:
                pass
            except PermissionError:
                denied += 1
            except OSError:
                result['failed'] += 1
        if not denied:
            return result if details else result['removed']
        res = win_elevate({'op': 'prune_baks', 'db': os.path.abspath(db_path),
                           'keep': keep, 'current': current}, timeout=300)
        if not res.get('ok'):
            if res.get('cancelled'):
                raise RuntimeError(tr('e_win_cancelled'))
            raise RuntimeError(res.get('error') or tr('e_remove_admin'))
        result['removed'] += int(res.get('removed') or 0)
        return result if details else result['removed']
    for path in to_remove:
        try:
            remove_file(path, elevate=elevate)
            result['removed'] += 1
        except NeedAdmin:
            result['failed'] += 1
            result['need_admin'] = True
        except (OSError, RuntimeError):
            result['failed'] += 1
    return result if details else result['removed']


def _is_within(child, parent):
    child = os.path.normcase(os.path.abspath(child))
    parent = os.path.normcase(os.path.abspath(parent))
    return child == parent or child.startswith(parent + os.sep)


def _dir_entries(path):
    try:
        return os.listdir(path)
    except FileNotFoundError:
        return []
    except OSError:
        return ['?']


def _tree_bytes(path):
    total = 0
    for dirpath, _dirnames, filenames in os.walk(path):
        for name in filenames:
            try:
                total += os.path.getsize(os.path.join(dirpath, name))
            except OSError:
                pass
    return total


def change_data_dir(path, force=False):
    """Przenosi historie/backupy do nowego folderu i przeladowuje baze ze zrodla."""
    old = os.path.abspath(DATA_DIR)
    new = os.path.abspath(os.path.expanduser((path or '').strip()))
    if not new:
        raise ValueError(tr('e_dir_missing'))
    if os.path.normcase(new) == os.path.normcase(old):
        return {'ok': True, 'data_dir': old, 'persisted': True,
                'moved': {'history': 0, 'backups': 0}, 'reloaded': False}
    if _is_within(new, old) or _is_within(old, new):
        raise ValueError(tr('e_data_dir_nested'))
    if STATE.get('kind') == 'upload' and STATE.get('con') is not None:
        raise ValueError(tr('e_data_dir_upload'))
    if STATE.get('dirty') and not force:
        raise ValueError(tr('e_data_dir_dirty'))
    new = valid_data_dir(new)
    for sub in ('history', 'backups'):
        target = os.path.join(new, sub)
        if os.path.exists(target) and not os.path.isdir(target):
            raise ValueError(tr('e_data_dir_not_empty', path=target))
        if _dir_entries(target):
            raise ValueError(tr('e_data_dir_not_empty', path=target))
    legacy = os.path.join(new, 'tmp', 'history')
    if _dir_entries(legacy):
        raise ValueError(tr('e_data_dir_not_empty', path=legacy))

    with LOCK:
        total = _tree_bytes(os.path.join(old, 'history')) + _tree_bytes(os.path.join(old, 'backups'))
        job_set('move', 0, total or 1)
        done = 0
        moved = {'history': 0, 'backups': 0}
        moved_files = []
        try:
            for sub in ('history', 'backups'):
                src = os.path.join(old, sub)
                dst = os.path.join(new, sub)
                if not os.path.isdir(src):
                    continue
                entries = []
                for dirpath, _dirnames, filenames in os.walk(src):
                    for name in filenames:
                        entries.append((dirpath, name))
                # index.json last: a crash cannot leave an index pointing at unmoved files
                entries.sort(key=lambda item: (item[1] == 'index.json', item[0], item[1]))
                for dirpath, name in entries:
                    rel = os.path.relpath(dirpath, src)
                    target = dst if rel == '.' else os.path.join(dst, rel)
                    os.makedirs(target, exist_ok=True)
                    source = os.path.join(dirpath, name)
                    dest = os.path.join(target, name)
                    size = os.path.getsize(source)
                    shutil.move(source, dest)
                    moved_files.append((source, dest))
                    done += size
                    moved[sub] += 1
                    job_set('move', done, total or 1)
                shutil.rmtree(src, ignore_errors=True)
        except Exception:
            for source, dest in reversed(moved_files):
                try:
                    if os.path.exists(dest) and not os.path.exists(source):
                        os.makedirs(os.path.dirname(source), exist_ok=True)
                        shutil.move(dest, source)
                except OSError:
                    pass
            job_set('done', 1, 1)
            raise

        SETTINGS['data_dir'] = new
        persisted = save_settings()
        configure_data_dir(new)
        migrate_history()
        for sub in ('history', 'backups'):
            try:
                os.makedirs(os.path.join(new, sub), exist_ok=True)
            except OSError:
                pass
        STATE['setup'] = False

        reloaded = False
        reload_error = ''
        con = STATE.get('con')
        try:
            if con is not None:
                src = STATE.get('src')
                kind = STATE.get('kind')
                STATE.update(con=None, dirty=0, deleted=[], edited=[], problems=None, pmap=None)
                try:
                    con.close()
                except sqlite3.Error:
                    pass
                if kind == 'path' and src:
                    STATE['loading'] = True
                    try:
                        open_copy(src)
                        reloaded = True
                    except (OSError, ValueError, RuntimeError, sqlite3.Error) as e:
                        reload_error = str(e)
                        STATE['nodb_reason'] = reload_error
                        STATE['nodb_reason_key'] = e.key if isinstance(e, DbError) else None
                        STATE['nodb_reason_args'] = e.kw if isinstance(e, DbError) else {}
                    finally:
                        STATE['loading'] = False
        finally:
            job_set('done', 1, 1)
        return {'ok': True, 'data_dir': new, 'persisted': persisted,
                'moved': moved, 'reloaded': reloaded, 'reload_error': reload_error}


UPDATER = None
UPDATE_LOCK = threading.Lock()
ACTIVE_POSTS = 0
RESTARTING = False


def update_blocked():
    sql = STATE.get('sqljob') or {}
    if STATE.get('dirty') or STATE.get('loading') or LOCK.locked() or sql.get('phase') not in (None, 'done', 'error'):
        return True
    if not BACKUP_LOCK.acquire(blocking=False):
        return True
    BACKUP_LOCK.release()
    return False


def api_updates(body):
    global UPDATER, RESTARTING
    action = body.get('action', 'status')
    with UPDATE_LOCK:
        if UPDATER is None:
            UPDATER = jf_updates.Updater(APP_VERSION, config_path() + '.updates.json',
                                         os.path.expanduser('~/Downloads'))
        updater = UPDATER
        elevated = getattr(os, 'geteuid', lambda: 1)() == 0 or windows_admin()
        can_install = updater.kind in jf_updates.INSTALLERS and bool(os.environ.get('JF_QUIT_FILE'))
        with updater.lock:
            blocked = update_blocked() or ACTIVE_POSTS > 0
            if RESTARTING:
                raise ValueError('Update already in progress')
            if action == 'preferences' and type(body.get('enabled')) is bool:
                updater.enabled = body['enabled']
                updater.save()
            elif action in ('auto', 'check'):
                updater.start(action)
            elif action == 'download' and not elevated:
                updater.start(action)
            elif action == 'folder' and updater.path and not elevated:
                open_folder(str(updater.path.parent))
            elif action == 'cancel':
                updater.armed = False
            elif (action == 'install' and not elevated and updater.phase == 'idle'
                  and updater.path and can_install
                  and body.get('version') == updater.asset.get('version')):
                updater.armed = not blocked
                if updater.armed and updater.kind == 'windows':
                    updater.finish()
                    RESTARTING = True
            elif action != 'status':
                raise ValueError('Invalid update request')
            return dict(updater.status(), elevated=elevated, blocked=blocked, installable=can_install,
                        restarting=RESTARTING)


def api_settings(body):
    body = body or {}
    if 'theme' in body:
        theme = body['theme']
        if theme not in ('auto', 'light', 'dark'):
            raise ValueError(tr('e_unknown_action'))
        SETTINGS['theme'] = theme
        return {'ok': True, 'persisted': save_settings()}
    if 'service_auto' in body:
        SETTINGS['service_auto'] = bool(body.get('service_auto'))
        persisted = save_settings()
        return {'ok': True, 'persisted': persisted, 'service_auto': SETTINGS['service_auto']}
    if any(k in body for k in ('history_max', 'history_max_size_mb', 'bak_keep')):
        if 'history_max' in body:
            try:
                n = int(body['history_max'])
            except (TypeError, ValueError):
                raise ValueError(tr('e_history_max'))
            if not 1 <= n <= 50:
                raise ValueError(tr('e_history_max'))
            SETTINGS['history_max'] = n
        if 'history_max_size_mb' in body:
            try:
                n = int(body['history_max_size_mb'])
            except (TypeError, ValueError):
                raise ValueError(tr('e_history_size'))
            if not 0 <= n <= 1000000:
                raise ValueError(tr('e_history_size'))
            SETTINGS['history_max_size_mb'] = n
        old_bak_keep = bak_keep_limit()
        bak_changed = False
        if 'bak_keep' in body:
            try:
                n = int(body['bak_keep'])
            except (TypeError, ValueError):
                raise ValueError(tr('e_bak_keep'))
            if not 0 <= n <= 10:
                raise ValueError(tr('e_bak_keep'))
            bak_changed = n != old_bak_keep
            SETTINGS['bak_keep'] = n
        persisted = save_settings()
        if 'history_max' in body or 'history_max_size_mb' in body:
            history_prune()
        cleanup = {'removed': 0, 'failed': 0}
        if bak_changed:
            cleanup = prune_bak_files(STATE.get('src'), details=True, elevate=True)
            STATE['bak_cleanup'] = cleanup
            STATE['bak_prompt'] = None
        return {'ok': True, 'persisted': persisted, 'history_max': history_limit(),
                'history_max_size_mb': history_max_size_mb(), 'bak_keep': bak_keep_limit(),
                'bak_removed': cleanup['removed'], 'bak_failed': cleanup['failed']}
    if 'data_dir' in body:
        return change_data_dir(str(body.get('data_dir') or ''), bool(body.get('force')))
    raise ValueError(tr('e_unknown_action'))


def api_bak(body):
    """Czyszczenie .bak na żądanie użytkownika (prompt przy starcie)."""
    action = (body or {}).get('action')
    if action == 'dismiss':
        STATE['bak_prompt'] = None
        return {'ok': True}
    if action == 'cleanup':
        cleanup = prune_bak_files(STATE.get('src'), details=True, elevate=True)
        if cleanup.get('need_admin') and not (IS_ROOT or priv_alive()):
            raise NeedAdmin(tr('e_remove_admin'))
        STATE['bak_cleanup'] = cleanup
        STATE['bak_prompt'] = None
        return {'ok': True, 'removed': cleanup['removed'], 'failed': cleanup['failed']}
    raise ValueError(tr('e_unknown_action'))


def api_compare_options():
    if STATE['con'] is None:
        raise ValueError(tr('e_no_db'))
    src = STATE.get('src') or ''
    baks = []
    for mtime, path in bak_files(src)[:50]:
        try:
            size = os.path.getsize(path)
        except OSError:
            size = 0
        baks.append({'path': path, 'name': os.path.basename(path), 'mtime': mtime, 'size': size})
    return {'a': src, 'baks': baks}


def api_compare(body):
    if STATE['con'] is None:
        raise ValueError(tr('e_no_db'))
    body = body or {}
    path = os.path.expanduser(str(body.get('path') or '').strip())
    if not path:
        raise ValueError(tr('e_empty_path'))
    if foreign_path_style(path):
        raise ValueError(tr('e_path_style'))
    inf = fs_stat_many([path])[0]
    if inf['e'] is False or (inf['e'] and inf['d']):
        raise ValueError(tr('e_file_notfound', path=path))
    try:
        max_changes = int(body.get('max_changes') or COMPARE_MAX_CHANGES)
    except (TypeError, ValueError):
        max_changes = COMPARE_MAX_CHANGES
    return compare_databases(STATE.get('orig'), os.path.abspath(path),
                             a_origin=STATE.get('src'),
                             include_technical=bool(body.get('include_technical')),
                             max_changes=max_changes)


def setup_state():
    cands = default_db_candidates()
    found = detect_db_path()
    saved = SETTINGS.get('db_path')
    if saved and foreign_path_style(saved):
        saved = None
    return {'setup': STATE.get('setup', False), 'data_dir': DATA_DIR, 'default': suggested_dir(),
            'dialog': STATE.get('dialog', True), 'platform': platform_name(),
            'db': saved or found or (cands[0][0] if cands else ''),
            'db_default': cands[0][0] if cands else '',
            'db_found': found,
            'db_options': [{'path': p, 'exists': ok} for p, ok in cands]}


def api_setup_save(body):
    body = body or {}
    p = body.get('path')
    if not isinstance(p, str) or not p.strip():
        raise ValueError(tr('e_dir_missing'))
    p = valid_data_dir(p)
    db = body.get('db')
    if isinstance(db, str) and db.strip():
        db = valid_db_file(db)
    else:
        db = SETTINGS.get('db_path') or detect_db_path() or (default_db_candidates()[0][0] if default_db_candidates() else '')
    SETTINGS['data_dir'] = p
    SETTINGS['db_path'] = db
    persisted = save_settings()
    configure_data_dir(p)
    migrate_history()
    try:
        os.makedirs(HISTORY_DIR, exist_ok=True)
    except OSError:
        pass
    STATE['setup'] = False
    STATE['src'] = db
    if db:
        STATE['loading'] = True
        threading.Thread(target=_load_db, args=(db,), daemon=True).start()
    return {'ok': True, 'data_dir': p, 'db': db, 'persisted': persisted}


def backups_dir():
    d = os.path.join(DATA_DIR, 'backups')
    os.makedirs(d, exist_ok=True)
    return d


def working_backups_dir():
    d = os.path.join(backups_dir(), 'working-copy')
    os.makedirs(d, exist_ok=True)
    return d


def backups_index_path():
    return os.path.join(backups_dir(), 'index.json')


def backups_load():
    try:
        with open(backups_index_path(), encoding='utf-8') as f:
            d = json.load(f)
        return d if isinstance(d, list) else []
    except (OSError, ValueError):
        return []


def backups_save(recs):
    p = backups_index_path()
    tmp = p + '.tmp'
    with open(tmp, 'w', encoding='utf-8') as f:
        json.dump(recs, f, ensure_ascii=False, indent=1)
    os.replace(tmp, p)


def backup_record_folder(rec):
    """Folder for a backup record; only known locations are accepted."""
    if str((rec or {}).get('folder') or '') == 'working-copy':
        return working_backups_dir()
    return backups_dir()


def backup_record_path(rec):
    """Absolute path of a backup record, with the filename kept as a basename."""
    name = os.path.basename(str((rec or {}).get('file') or ''))
    return os.path.join(backup_record_folder(rec), name) if name else ''


def backups_sync_working(recs=None):
    """Add working-copy files created by older builds to the backup index."""
    recs = list(recs if recs is not None else backups_load())
    known = {(str(r.get('folder') or ''), os.path.basename(str(r.get('file') or '')))
             for r in recs}
    ids = {str(r.get('id') or '') for r in recs}
    changed = False
    try:
        entries = list(os.scandir(working_backups_dir()))
    except OSError:
        entries = []
    for entry in entries:
        try:
            if not entry.is_file() or not entry.name.lower().endswith('.db'):
                continue
            if ('working-copy', entry.name) in known:
                continue
            st = entry.stat()
        except OSError:
            continue
        ts = time.strftime('%Y-%m-%d %H:%M:%S', time.localtime(st.st_mtime))
        base = 'working-' + time.strftime('%Y%m%d-%H%M%S', time.localtime(st.st_mtime))
        rid = base
        n = 1
        while rid in ids:
            n += 1
            rid = f'{base}-{n}'
        recs.append({'id': rid, 'ts': ts, 'ver': '', 'source': 'working',
                     'size': st.st_size, 'file': entry.name, 'folder': 'working-copy'})
        ids.add(rid)
        known.add(('working-copy', entry.name))
        changed = True
    if changed:
        recs.sort(key=lambda r: str(r.get('ts') or ''), reverse=True)
        backups_save(recs)
    return recs


def open_folder(path):
    """Open a folder in the desktop file manager (best effort)."""
    path = os.path.abspath(path)
    if not os.path.isdir(path):
        raise ValueError(tr('e_dir_missing'))
    try:
        if os.name == 'nt':
            os.startfile(path)
            return
        if sys.platform == 'darwin':
            cmd = ['open', path]
        else:
            if not (os.environ.get('DISPLAY') or os.environ.get('WAYLAND_DISPLAY')):
                raise RuntimeError(tr('e_open_folder_unavailable'))
            opener = shutil.which('xdg-open')
            if not opener:
                raise RuntimeError(tr('e_open_folder_unavailable'))
            cmd = [opener, path]
        subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                         stderr=subprocess.DEVNULL, start_new_session=True)
    except OSError as exc:
        raise RuntimeError(tr('e_open_folder_failed', err=str(exc)))


def last_known_jf_version():
    v = str(SETTINGS.get('jf_version') or '').strip()
    if v:
        return v
    for recs in (history_load(), backups_load()):
        for r in recs:
            v = str(r.get('ver') or '').strip()
            if v:
                return v
    return ''


def api_backup(body):
    if STATE['con'] is None:
        raise ValueError(tr('e_no_db'))
    body = body or {}
    working = bool(body.get('working'))
    win_svc, win_managed = win_write_context(bool(body.get('manage_service')))
    if not working and STATE.get('kind') != 'upload' and not win_managed:
        ensure_jf_stopped()
    ver = str(body.get('ver') or last_known_jf_version() or '').strip()
    stamp = time.strftime('%Y-%m-%d_%H-%M-%S')
    base_rid = time.strftime('%Y%m%d-%H%M%S')
    rid = base_rid
    existing = backups_sync_working()
    existing_ids = {str(r.get('id') or '') for r in existing}
    folder = working_backups_dir() if working else backups_dir()
    path = os.path.join(folder, f'jellyfin-{stamp}.db')
    n = 1
    while os.path.exists(path) or rid in existing_ids:
        n += 1
        path = os.path.join(folder, f'jellyfin-{stamp}-{n}.db')
        rid = f'{base_rid}-{n}'
    if not working and win_managed:
        src = STATE.get('src')
        if STATE.get('kind') == 'path' and src and os.path.exists(src):
            try:
                job_set('backup', 0, 1)
                res = win_backup_database(src, path, restart=True, service=win_svc['name'])
            except Exception:
                try:
                    os.remove(path)
                except OSError:
                    pass
                raise
            job_set('done', 1, 1)
            rec = {'id': rid, 'ts': time.strftime('%Y-%m-%d %H:%M:%S'),
                   'ver': ver, 'source': 'original',
                   'size': os.path.getsize(path), 'file': os.path.basename(path)}
            backups_save([rec] + existing)
            return {'ok': True, 'path': path, 'dir': folder, 'managed': True,
                    'restart_ok': res.get('restart_ok'),
                    'restart_error': res.get('restart_error') or '', **rec}
    if working:
        with LOCK:
            job_set('backup', 0, 1)
            w = sqlite3.connect(path)
            try:
                def _bp(status, remaining, total_pages):
                    job_set('backup', (total_pages - remaining) if total_pages else None, total_pages)
                STATE['con'].backup(w, pages=2048, progress=_bp)
                w.execute('PRAGMA journal_mode=DELETE')
            finally:
                w.close()
        job_set('done', 1, 1)
        rec = {'id': rid, 'ts': time.strftime('%Y-%m-%d %H:%M:%S'),
               'ver': ver, 'source': 'working',
               'size': os.path.getsize(path), 'file': os.path.basename(path),
               'folder': 'working-copy'}
        backups_save([rec] + existing)
        return {'ok': True, 'path': path, 'dir': folder, **rec}
    source = 'working'
    with LOCK:
        job_set('backup', 0, 1)
        src = STATE.get('src')
        # Ręczny backup kopiuje ŻYWY oryginał (db + -wal/-shm), nie kopię roboczą.
        # Tryb upload nie ma oryginału, więc tam pozostaje snapshot kopii roboczej.
        if STATE.get('kind') == 'path' and src and os.path.exists(src):
            scratch = tempfile.mkdtemp(prefix='jfbak_', dir=work_tmp())
            try:
                live = os.path.join(scratch, 'live.db')
                copy_db_files(src, live)
                o = ro_connect(live)
                w = sqlite3.connect(path)
                try:
                    def _bp(status, remaining, total_pages):
                        job_set('backup', (total_pages - remaining) if total_pages else None, total_pages)
                    o.backup(w, pages=2048, progress=_bp)
                finally:
                    w.close()
                    o.close()
                source = 'original'
            except Exception:
                try:
                    os.remove(path)
                except OSError:
                    pass
                raise
            finally:
                shutil.rmtree(scratch, ignore_errors=True)
        else:
            w = sqlite3.connect(path)
            try:
                def _bp(status, remaining, total_pages):
                    job_set('backup', (total_pages - remaining) if total_pages else None, total_pages)
                STATE['con'].backup(w, pages=2048, progress=_bp)
            finally:
                w.close()
    job_set('done', 1, 1)
    rec = {'id': rid, 'ts': time.strftime('%Y-%m-%d %H:%M:%S'),
           'ver': ver, 'source': source,
           'size': os.path.getsize(path), 'file': os.path.basename(path)}
    backups_save([rec] + existing)
    return {'ok': True, 'path': path, 'dir': folder, **rec}


def api_backups(params):
    recs = backups_sync_working()
    rid = params.get('id', [''])[0]

    def public(rec):
        path = backup_record_path(rec)
        return {**rec, 'path': path, 'exists': bool(path and os.path.exists(path))}

    if not rid:
        return {'dir': backups_dir(), 'working_dir': working_backups_dir(),
                'records': [public(r) for r in recs]}
    rec = next((r for r in recs if r.get('id') == rid), None)
    if not rec:
        raise ValueError(tr('e_backup_missing'))
    path = backup_record_path(rec)
    if not path or not os.path.exists(path):
        raise ValueError(tr('e_backup_file_missing'))
    if STATE['con'] is None:
        raise ValueError(tr('e_no_db'))
    b_ids = db_ids(path)
    cur_ids = work_ids()
    in_backup = sorted(b_ids - cur_ids)
    in_cur = sorted(cur_ids - b_ids)
    out = public(rec)
    out['items_backup'] = db_rows(path, in_backup)[:1000]
    out['items_current'] = db_rows(STATE['work'], in_cur)[:1000]
    out['added'] = len(in_backup)
    out['removed'] = len(in_cur)
    return out


def import_backup_file(stream, size, portable=False):
    folder = backups_dir()
    stamp = time.strftime('%Y%m%d-%H%M%S')
    rid = stamp + '-' + secrets.token_hex(6)
    name = 'jellyfin-import-' + rid + '.db'
    path = os.path.join(folder, name)
    fd, temp = tempfile.mkstemp(dir=folder, prefix='.import-', suffix='.tmp')
    try:
        with os.fdopen(fd, 'wb') as out:
            origin = jf_backup.receive(stream, size, out, folder, portable=portable)
        length = jf_backup.validate_database(temp)
        with BACKUP_LOCK:
            if folder != backups_dir():
                raise ValueError(tr('e_backup_file_missing'))
            existing = backups_sync_working()
            rec = dict(id=rid, ts=time.strftime('%Y-%m-%d %H:%M:%S'), ver='', source='imported',
                       origin=origin, size=length, file=name)
            os.replace(temp, path)
            try:
                backups_save([rec] + existing)
            except Exception:
                os.remove(path)
                raise
        return dict(ok=True, path=path, **rec)
    finally:
        if os.path.exists(temp):
            os.remove(temp)


def export_backup_file(rid, history=False):
    records = history_load() if history else backups_sync_working()
    rec = next((r for r in records if r.get('id') == rid), None)
    if not rec:
        raise ValueError(tr('e_backup_missing'))
    source = history_file(rec) if history else backup_record_path(rec)
    folder = backups_dir()
    # history_file validates both legacy <id>.db and <id>/<database> records.
    # Keep the canonical parent check for ordinary backups and both layouts.
    if history:
        parent = os.path.join(HISTORY_DIR, rid) if '/' in (rec.get('file') or '') else HISTORY_DIR
    else:
        parent = backup_record_folder(rec)
    if not source or os.path.dirname(os.path.realpath(source)) != os.path.realpath(parent):
        raise ValueError(tr('e_backup_file_missing'))
    if not os.path.isfile(source) or os.path.islink(source):
        raise ValueError(tr('e_backup_file_missing'))
    name = time.strftime('jellyfin-%Y%m%d-%H%M%S-') + secrets.token_hex(4) + '.jfbackup'
    path = os.path.join(folder, name)
    fd, temp = tempfile.mkstemp(dir=folder, prefix='.export-', suffix='.tmp')
    try:
        with os.fdopen(fd, 'wb') as out:
            size = jf_backup.export_file(source, out, 1)
            out.flush()
            os.fsync(out.fileno())
        os.replace(temp, path)
        return dict(ok=True, path=path, size=size)
    finally:
        if os.path.exists(temp):
            os.remove(temp)


def api_backups_post(body):
    body = body or {}
    action = body.get('action')
    rid = body.get('id')
    if action == 'export':
        return export_backup_file(rid, body.get('history') is True)
    recs = backups_sync_working()
    if action == 'delete':
        rec = next((r for r in recs if r.get('id') == rid), None)
        if not rec:
            raise ValueError(tr('e_backup_missing'))
        path = backup_record_path(rec)
        working = rec.get('folder') == 'working-copy'
        if working and (not path.lower().endswith('.db') or os.path.islink(path)
                        or os.path.normcase(os.path.realpath(os.path.dirname(path))) !=
                           os.path.normcase(os.path.join(os.path.realpath(DATA_DIR), 'backups', 'working-copy'))
                        or os.path.normcase(os.path.realpath(path)) == os.path.normcase(os.path.realpath(STATE.get('src') or '.'))):
            raise ValueError(tr('e_backup_file_missing'))
        for suffix in (('', '-wal', '-shm') if working else ('',)):
            try:
                os.remove(path + suffix)
            except FileNotFoundError:
                pass
        backups_save([r for r in recs if r.get('id') != rid])
        return {'ok': True, 'deleted': rid, 'path': path}
    if action == 'revert':
        rec = next((r for r in recs if r.get('id') == rid), None)
        if not rec:
            raise ValueError(tr('e_backup_missing'))
        path = backup_record_path(rec)
        if not path or not os.path.exists(path):
            raise ValueError(tr('e_backup_file_missing'))
        backup, meta = revert_database(path, bool(body.get('force_schema')),
                                       bool(body.get('backup')),
                                       bool(body.get('manage_service')))
        return {'ok': True, 'id': rid, 'backup': backup, **meta}
    raise ValueError(tr('e_unknown_action'))


def api_open_folder(body):
    body = body or {}
    folder = working_backups_dir() if body.get('working') else backups_dir()
    open_folder(folder)
    return {'ok': True, 'path': folder}


def api_job():
    return STATE.get('job') or {}


def revert_database(source, force_schema=False, make_backup=False, manage_service=False):
    """Podmienia oryginalną bazę plikiem źródłowym (historia lub ręczna kopia)."""
    if STATE['kind'] == 'upload':
        raise ValueError(tr('e_upload_mode'))
    src = STATE['src']
    if STATE['con'] is None or not STATE.get('orig') or not src:
        raise ValueError(tr('e_no_db'))
    win_svc, win_managed = win_write_context(manage_service)
    if not win_managed:
        ensure_jf_stopped()
    folder = os.path.dirname(os.path.abspath(src))
    writable = IS_ROOT or (os.access(src, os.W_OK) and os.access(folder, os.W_OK))
    if not writable and not priv_alive() and not win_helper_available():
        raise NeedAdmin(tr('e_write_src', src=src))
    st = fs_stat_many([src])[0]
    if not st['e']:
        raise RuntimeError(tr('e_read_src', src=src))

    c = ro_connect(source)
    try:
        res = c.execute('PRAGMA quick_check').fetchone()[0]
    finally:
        c.close()
    if res != 'ok':
        raise RuntimeError(tr('e_quickcheck', res=str(res)))

    missing = schema_missing(STATE['orig'], source)
    if missing and not force_schema:
        raise SchemaWarning(tr('e_schema_blocked', tables=', '.join(missing)), missing)

    scratch = tempfile.mkdtemp(prefix='jfup_', dir=work_tmp())
    backup = None
    restart_ok = None
    restart_error = ''
    use_helper = bool(os.name == 'nt' and win_helper_available()
                      and (win_managed or not writable))
    try:
        if use_helper:
            helper_res = win_install_database(
                source, src, backup=bool(make_backup), restart=True,
                service=win_service_name(win_svc), bak_keep=bak_keep_limit())
            backup = helper_res.get('backup')
            restart_ok = helper_res.get('restart_ok')
            restart_error = helper_res.get('restart_error') or ''
        else:
            if make_backup:
                backup = free_backup_name(src)
                tb = os.path.join(scratch, 'backup.db')
                copy_from_protected(src, tb)
                install_file(tb, backup, st)
            install_file(source, src, st)      # atomowa podmiana (zapis obok + rename)
            for suf in ('-wal', '-shm'):       # stare pliki WAL/SHM nie mogą zostać przy nowej bazie
                remove_file(src + suf)
    finally:
        shutil.rmtree(scratch, ignore_errors=True)
    with LOCK:
        open_copy(src)
    return backup, {'managed': bool(win_managed), 'restart_ok': restart_ok,
                    'restart_error': restart_error}


def api_revert(body):
    """Przywraca bazę z wpisu historii — podmiana oryginału jak przy Uploadzie."""
    body = body or {}
    rid = body.get('id')
    rec = next((r for r in history_load() if r.get('id') == rid), None) if isinstance(rid, str) else None
    if not rec:
        raise ValueError(tr('e_history_missing'))
    hist = history_file(rec)
    if not os.path.exists(hist):
        raise ValueError(tr('e_history_file_missing'))
    backup, meta = revert_database(hist, bool(body.get('force_schema')),
                                   bool(body.get('backup')),
                                   bool(body.get('manage_service')))
    return {'ok': True, 'id': rid, 'backup': backup, **meta}


def sql_job(phase=None, done=None, total=None, msg=None):
    j = STATE.get('sqljob') or {}
    if phase:
        j['phase'] = phase
    if done is not None:
        j['done'] = done
    if total is not None:
        j['total'] = total
    if msg is not None:
        j['msg'] = msg
    STATE['sqljob'] = j
    return j


def clean_err(s):
    s = ''.join(ch if (' ' <= ch <= '~' or ch in '\n\t') else ' ' for ch in (s or ''))
    lines = [l.strip() for l in s.splitlines() if l.strip()]
    return '\n'.join(lines)[-600:]


def _import_authorizer(action, arg, value, database, trigger):
    # Authorize parsed statements, including implicit ATTACH from VACUUM INTO.
    if action in (sqlite3.SQLITE_ATTACH, sqlite3.SQLITE_DETACH,
                  sqlite3.SQLITE_CREATE_VTABLE, sqlite3.SQLITE_DROP_VTABLE):
        return sqlite3.SQLITE_DENY
    if action == sqlite3.SQLITE_PRAGMA and (arg or '').lower() not in (
            'foreign_keys', 'defer_foreign_keys', 'user_version', 'application_id',
            'encoding', 'auto_vacuum', 'page_size'):
        return sqlite3.SQLITE_DENY
    if action == sqlite3.SQLITE_FUNCTION and (value or '').lower() in (
            'load_extension', 'readfile', 'writefile'):
        return sqlite3.SQLITE_DENY
    return sqlite3.SQLITE_OK


IMPORTS = {'/api/load', '/api/import-backup', '/api/import-sql'}
IMPORT_SLOT = threading.Lock()
MAX_IMPORT = 32 * 1024**3
MAX_STATEMENT = 16 * 1024**2
SPACE_RESERVE = 256 * 1024**2


def require_space(folder, needed):
    if needed + SPACE_RESERVE > shutil.disk_usage(folder).free:
        raise ValueError('Insufficient free space for import')


def build_sql_db(sqlpath, dbpath):
    """Stream plain SQLite statements. Never pass a dump to a command shell."""
    total = max(1, os.path.getsize(sqlpath))
    sql_job('import', 0, total)
    con = sqlite3.connect(dbpath, isolation_level=None)
    done = 0
    last = 0
    buf = ''
    try:
        directory = os.path.dirname(os.path.abspath(dbpath))
        budget = min(MAX_IMPORT, (shutil.disk_usage(directory).free - SPACE_RESERVE) // 2)
        if budget < 4096:
            raise ValueError('Insufficient free space for database')
        page = con.execute('PRAGMA page_size').fetchone()[0]
        con.execute(f'PRAGMA max_page_count={budget // page}')
        if hasattr(con, 'setlimit'):
            con.setlimit(sqlite3.SQLITE_LIMIT_LENGTH, MAX_STATEMENT)
        con.execute('PRAGMA trusted_schema=OFF')
        # A dump may change page_size. Enforce a byte budget as well as a page limit.
        def over_budget():
            try:
                return int(os.path.getsize(dbpath) > budget or
                           shutil.disk_usage(directory).free < SPACE_RESERVE)
            except OSError:
                return 1
        con.set_progress_handler(over_budget, 100000)
        con.set_authorizer(_import_authorizer)
        with open(sqlpath, encoding='utf-8-sig') as f:
            for line in iter(lambda: f.readline(MAX_STATEMENT + 1), ''):
                if len(line) + len(buf) > MAX_STATEMENT:
                    raise ValueError('SQL line or statement exceeds limit')
                done += len(line)
                start = 0
                for end in re.finditer(';', line):
                    buf += line[start:end.end()]
                    start = end.end()
                    if sqlite3.complete_statement(buf):
                        con.execute(buf)
                        buf = ''
                buf += line[start:]
                if done - last > (1 << 20):
                    sql_job('import', done, total)
                    last = done
        if buf.strip():
            con.execute(buf)
        con.commit()
        if over_budget():
            raise ValueError('SQL database exceeds available space')
    except sqlite3.Error as e:
        raise RuntimeError(tr('e_sql_failed', err=clean_err(str(e))))
    finally:
        con.close()
    sql_job('import', total, total)


def api_import_sql(h, n):
    if not 0 < n <= MAX_IMPORT:
        raise ValueError('Invalid SQL size')
    name = unquote(h.headers.get('X-Filename') or 'import.sql')
    work = work_tmp()
    require_space(work, 2 * n)
    raw = os.path.join(work, 'import_%s.bin' % secrets.token_hex(4))
    sql = raw
    db = os.path.join(work, 'import_%s.db' % secrets.token_hex(4))
    try:
        sql_job('upload', 0, max(1, n), name)
        with open(raw, 'wb') as f:
            left = n
            done = 0
            try:
                h.connection.settimeout(30)
            except OSError:
                pass
            try:
                while left > 0:
                    chunk = h.rfile.read(min(1 << 20, left))
                    if not chunk:
                        raise ValueError('Incomplete SQL upload')
                    f.write(chunk)
                    left -= len(chunk)
                    done += len(chunk)
                    sql_job('upload', done, max(1, n))
            except (socket.timeout, TimeoutError):
                raise ValueError(tr('e_upload_timeout'))
        with open(raw, 'rb') as f:
            magic = f.read(16)
        if magic.startswith(b'SQLite format 3'):
            raise ValueError(tr('e_sql_is_db'))
        if magic[:2] == b'\x1f\x8b' or name.lower().endswith('.gz'):
            total = max(1, os.path.getsize(raw))
            sql = raw + '.sql'
            done = 0
            with gzip.open(raw, 'rb') as src, open(sql, 'wb') as dst:
                while True:
                    b = src.read(1 << 20)
                    if not b:
                        break
                    done += len(b)
                    if done > MAX_IMPORT:
                        raise ValueError('Expanded SQL exceeds limit')
                    require_space(work, done + len(b))
                    dst.write(b)
                    sql_job('unzip', min(done, total), total)
        with open(sql, 'rb') as f:
            if b'\x00' in f.read(4096):
                raise ValueError(tr('e_not_sql'))
        if os.path.exists(db):
            os.remove(db)
        build_sql_db(sql, db)
        c = sqlite3.connect(db)
        try:
            c.execute('SELECT 1 FROM BaseItems LIMIT 1')
        except sqlite3.OperationalError:
            raise RuntimeError(tr('e_sql_no_base'))
        finally:
            c.close()
        with LOCK:
            open_copy(db, 'upload', name)
        sql_job('done', 1, 1, name)
        return {'ok': True, 'label': name}
    except Exception as e:
        sql_job('error', 0, 0, str(e))
        raise
    finally:
        for p in {raw, sql, db, db + '-wal', db + '-shm', db + '-journal'}:
            try:
                os.remove(p)
            except OSError:
                pass


def serve_export_sql(h, params):
    gz = params.get('gz', [''])[0] == '1'
    stamp = time.strftime('%Y-%m-%d_%H-%M-%S')
    suffix = '.sql.gz' if gz else '.sql'
    fd, tmpf = tempfile.mkstemp(prefix='jfsql_', suffix=suffix, dir=work_tmp())
    os.close(fd)
    try:
        src = sqlite3.connect(STATE['work'])
        try:
            fh = gzip.open(tmpf, 'wt', encoding='utf-8', newline='\n') if gz else open(tmpf, 'w', encoding='utf-8', newline='\n')
            try:
                for line in src.iterdump():
                    fh.write(line)
                    fh.write('\n')
            finally:
                fh.close()
        finally:
            src.close()
        size = os.path.getsize(tmpf)
        h.send_response(200)
        h.send_header('Content-Type', 'application/gzip' if gz else 'text/plain; charset=utf-8')
        h.send_header('Content-Length', str(size))
        h.send_header('Content-Disposition',
                      f'attachment; filename="jellyfin-{stamp}{suffix}"')
        h.end_headers()
        with open(tmpf, 'rb') as f:
            shutil.copyfileobj(f, h.wfile, 1 << 20)
    finally:
        try:
            os.remove(tmpf)
        except OSError:
            pass


def default_db_candidates():
    """Typowe lokalizacje jellyfin.db (platforma + kontener + folder programu)."""
    cands = []

    def add(p):
        if not p:
            return
        ap = os.path.abspath(os.path.expanduser(p))
        if ap not in [c[0] for c in cands]:
            cands.append((ap, os.path.isfile(ap)))

    if os.name == 'nt':
        for env, rest in ((os.environ.get('ProgramData'), ('Jellyfin', 'Server', 'data')),
                          (os.environ.get('LOCALAPPDATA'), ('jellyfin', 'data')),
                          (os.environ.get('APPDATA'), ('Jellyfin', 'Server', 'data'))):
            if env:
                add(os.path.join(env, *rest, 'jellyfin.db'))
    else:
        add('/var/lib/jellyfin/data/jellyfin.db')
        add('/config/data/jellyfin.db')          # Docker (linuxserver)
        add('/data/jellyfin.db')
        add(os.path.expanduser('~/jellyfin/data/jellyfin.db'))
    add(os.path.join(DATA_DIR, 'jellyfin.db'))
    return cands


def detect_db_path():
    for p, ok in default_db_candidates():
        if ok:
            return p
    return None


def resolve_db_path(cli_path=None):
    if cli_path:
        if foreign_path_style(cli_path):
            print(f'Pomijam --db w formacie innego systemu: {cli_path}')
            cands = default_db_candidates()
            return cands[0][0] if cands else ''
        return cli_path
    saved = SETTINGS.get('db_path')
    if saved and not foreign_path_style(saved):
        return saved
    return detect_db_path() or (default_db_candidates()[0][0] if default_db_candidates() else '')


def foreign_path_style(p):
    """Ścieżka absolutna w stylu innego systemu (np. /... na Windows, C:\\... na Linuksie)."""
    if os.name == 'nt':
        return p.startswith('/') and not p.startswith('//')
    return len(p) >= 3 and p[1] == ':' and p[2] in '\\/'


def valid_db_file(path):
    raw = os.path.expanduser((path or '').strip())
    if foreign_path_style(raw):
        raise ValueError(tr('e_path_style'))
    p = os.path.abspath(raw)
    if not p or not os.path.isfile(p):
        raise ValueError(tr('e_db_missing', path=p or '(pusta)'))
    try:
        with open(p, 'rb') as f:
            hdr = f.read(16)
    except PermissionError:
        return p          # plik istnieje, ale odczyt wymaga ADMIN — zostaw ścieżkę
    except OSError:
        raise ValueError(tr('e_db_missing', path=p))
    if hdr != b'SQLite format 3\x00':
        raise ValueError(tr('e_not_sqlite'))
    try:
        con = ro_connect(p)
        try:
            con.execute('SELECT 1 FROM BaseItems LIMIT 1')
        finally:
            con.close()
    except sqlite3.Error as e:
        msg = str(e).lower()
        # Read-only SQLite może nie widzieć schematu z -wal, gdy brak dostępu
        # do -wal/-shm. Nie skazuj takiej bazy na "to nie Jellyfin" — otwarcie
        # kopii roboczej/ADMIN zweryfikuje ją właściwie.
        wal = p + '-wal'
        deferred = (
            ('no such table' in msg and os.path.exists(wal))
            or any(x in msg for x in ('unable to open', 'permission', 'readonly',
                                      'locked', 'shm', 'wal', 'disk i/o'))
        )
        if deferred:
            print(f'Walidacja bazy odroczona ({p}): {e}', file=sys.stderr)
            return p
        raise ValueError(tr('e_not_jellyfin_db'))
    return p


def api_pick_path():
    path = pick_db_dialog()
    if not path:
        raise ValueError(tr('e_pick_cancelled'))
    return {'path': os.path.abspath(path)}


def api_open(path, copy_only=False):
    path = os.path.expanduser((path or '').strip())
    if not path:
        raise ValueError(tr('e_empty_path'))
    if foreign_path_style(path):
        raise ValueError(tr('e_path_style'))
    inf = fs_stat_many([path])[0]
    if inf['e'] is False or (inf['e'] and inf['d']):
        raise ValueError(tr('e_file_notfound', path=path))
    path = os.path.abspath(path)
    if copy_only:
        open_copy(path, 'upload', os.path.basename(path))
        STATE['src'] = STATE['orig']
    else:
        open_copy(path)     # brak uprawnień -> NeedAdmin
    return {'ok': True, 'src': STATE['src']}


def serve_export(h):
    stamp = time.strftime('%Y-%m-%d_%H-%M-%S')
    fd, tmpf = tempfile.mkstemp(prefix='jfexp_', suffix='.db', dir=work_tmp())
    os.close(fd)
    try:
        with LOCK:
            w = sqlite3.connect(tmpf)
            STATE['con'].backup(w)
            w.close()
        size = os.path.getsize(tmpf)
        h.send_response(200)
        h.send_header('Content-Type', 'application/octet-stream')
        h.send_header('Content-Length', str(size))
        h.send_header('Content-Disposition', f'attachment; filename="jellyfin-kopia-robocza_{stamp}.db"')
        h.end_headers()
        with open(tmpf, 'rb') as f:
            shutil.copyfileobj(f, h.wfile, 1 << 20)
    finally:
        os.remove(tmpf)


def serve_image(h, params):
    iid = params.get('id', [''])[0]
    rows = q('SELECT Path FROM BaseItemImageInfos WHERE Id = ?', (iid,))
    data = thumbnail(rows[0]['Path']) if rows else None
    if data is None:
        h.send_error(404)
        return
    ctype = 'image/png'
    h.send_response(200)
    h.send_header('Content-Type', ctype)
    h.send_header('Content-Length', str(len(data)))
    h.send_header('X-Content-Type-Options', 'nosniff')
    h.send_header('Cache-Control', 'private, no-store')
    h.end_headers()
    h.wfile.write(data)


def _set_lang(headers):
    set_lang(headers.get('X-Lang'))


TOKEN_COOKIE = 'jfb_token'


def cookie_authorized(h):
    """Czy żądanie ma ciasteczko sesji ustawione przez stronę programu."""
    for part in (h.headers.get('Cookie') or '').split(';'):
        name, _, value = part.strip().partition('=')
        if name == TOKEN_COOKIE and token_ok(value):
            return True
    return False


def get_authorized(h, params):
    return token_ok(h.headers.get('X-Token')) or cookie_authorized(h)


def host_ok(value):
    match = re.fullmatch(r'(\[[0-9a-fA-F:]+\]|[a-zA-Z0-9.-]+)(?::([0-9]{1,5}))?', value or '')
    if not match:
        return False
    host, port = match.groups()
    if port and (not 0 < int(port) <= 65535 or
                 (CFG.get('own_port') and int(port) != CFG['own_port'])):
        return False
    host = host.strip('[]').lower()
    own = (CFG.get('own_host') or '').lower()
    if host in ('localhost', '127.0.0.1', '::1'):
        return True
    try:
        ipaddress.ip_address(host)
    except ValueError:
        return False
    return host == own or own in ('0.0.0.0', '::')


def token_ok(value):
    return isinstance(value, str) and value.isascii() and secrets.compare_digest(value, CFG['token'])


class RemoteAuth:
    def __init__(self, password):
        self.expected = 'Basic ' + base64.b64encode(('editor:' + password).encode()).decode()
        self.failures = {}
        self.lock = threading.Lock()

    def status(self, ip, value):
        now = time.monotonic()
        with self.lock:
            self.failures = {k: v for k, v in self.failures.items() if v[1] > now}
            attempts, until = self.failures.get(ip, (0, now + 60))
            if attempts >= 5 or (not attempts and len(self.failures) >= 512):
                return 429
            if value and value.isascii() and secrets.compare_digest(value, self.expected):
                self.failures.pop(ip, None)
                return 200
            if value:
                self.failures[ip] = (attempts + 1, until)
            return 401


def script_json(value):
    return json.dumps(value, ensure_ascii=True).replace('<', r'\u003c').replace('>', r'\u003e').replace('&', r'\u0026')


def page_html():
    theme = SETTINGS.get('theme')
    platform = platform_name()
    mode = 'limited' if platform == 'windows' else priv_mode()
    label = priv_label(platform, mode)
    values = {'SAVED_THEME': theme if theme in ('auto', 'light', 'dark') else '',
              'PRIV_CLASS': label, 'PRIV_LABEL': label.upper(), 'TOKEN': CFG['token'],
              'I18N': script_json(TEXT), 'LANGS': script_json(list(LANGS)),
              'LANGNAMES': script_json(LANG_NAMES), 'VERSION': APP_VERSION}
    return re.sub(r'__([A-Z0-9_]+?)__', lambda m: values.get(m[1], m[0]), html_template())


class Handler(BaseHTTPRequestHandler):
    timeout = 30

    def access(self):
        if len(self.headers.get_all('Host', [])) != 1 or not host_ok(self.headers['Host']):
            self.send_json({'error': tr('e_bad_host')}, 403)
            return False
        auth = CFG.get('remote_auth')
        if not auth:
            return True
        host = urlparse('https://' + self.headers['Host'])
        if host.hostname != self.connection.getsockname()[0] or (host.port or 443) != CFG['own_port']:
            self.send_error(403)
            return False
        status = auth.status(self.client_address[0], self.headers.get('Authorization'))
        if status != 200:
            self.send_response(status)
            if status == 401:
                self.send_header('WWW-Authenticate', 'Basic realm="Jellyfin DB Editor", charset="UTF-8"')
            else:
                self.send_header('Retry-After', '60')
            self.send_header('Content-Length', '0')
            self.end_headers()
            return False
        return True

    def body_size(self, path):
        lengths = self.headers.get_all('Content-Length', [])
        if 'Transfer-Encoding' in self.headers or len(lengths) != 1 or not re.fullmatch(r'[0-9]{1,12}', lengths[0]):
            raise ValueError('Invalid Content-Length')
        n = int(lengths[0])
        if path in IMPORTS:
            if not 0 < n <= MAX_IMPORT:
                raise ValueError('Invalid import size')
            if path != '/api/import-backup':
                require_space(work_tmp(), 2 * n)
        elif n > (65536 if path.startswith('/api/export') else 16 << 20):
            raise ValueError('Request too large')
        return n

    def read_body(self, n):
        data = self.rfile.read(n)
        if len(data) != n:
            raise ValueError('Incomplete request')
        return data

    def log_message(self, *a):
        pass

    def report_failure(self, exc, code=500):
        ref = secrets.token_hex(5)
        print(f'Editor request {ref}: {type(exc).__name__}', file=sys.stderr)
        self.send_json({'error': f'Operation failed ({ref})'}, code)

    def send_json(self, obj, code=200):
        data = json.dumps(obj, ensure_ascii=False).encode('utf-8')
        self.send_response(code)
        self.send_header('Content-Type', 'application/json; charset=utf-8')
        self.send_header('Content-Length', str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_POST(self):
        _set_lang(self.headers)
        if not self.access():
            return
        # Refuse a restart while another tab is changing the working copy,
        # including requests still reading their body before acquiring LOCK.
        if urlparse(self.path).path in IMPORTS:
            if not IMPORT_SLOT.acquire(blocking=False):
                self.send_json({'error': 'Import already in progress'}, 409)
                return
            try:
                return self.tracked_post()
            finally:
                IMPORT_SLOT.release()
        return self.tracked_post()

    def tracked_post(self):
        global ACTIVE_POSTS
        if urlparse(self.path).path == '/api/updates':
            return self.handle_post()
        with UPDATE_LOCK:
            if RESTARTING:
                self.send_json({'error': 'Restarting'}, 409)
                return
            ACTIVE_POSTS += 1
        try:
            self.handle_post()
        finally:
            with UPDATE_LOCK:
                ACTIVE_POSTS -= 1

    def handle_post(self):
        u = urlparse(self.path)
        try:
            if u.path not in ('/api/delete', '/api/upload', '/api/reload', '/api/open', '/api/load', '/api/jellyfin',
                              '/api/priv', '/api/service', '/api/pick', '/api/settings', '/api/history', '/api/revert',
                              '/api/setup', '/api/pickdir', '/api/import-sql', '/api/backup', '/api/backups', '/api/pickpath',
                              '/api/openfolder', '/api/export', '/api/export-sql', '/api/orphans', '/api/edit',
                              '/api/bak', '/api/compare', '/api/import-backup', '/api/updates', '/api/repair'):
                self.send_error(404)
                return
            if u.path in ('/api/export', '/api/export-sql'):
                # Pobieranie przez formularz POST: token nie trafia do URL/historii przeglądarki.
                n = self.body_size(u.path)
                form = parse_qs((self.read_body(n) if n else b'').decode('utf-8', 'replace'))
                token = self.headers.get('X-Token') or (form.get('t') or [''])[0]
                if not token_ok(token):
                    self.send_json({'error': tr('e_bad_token')}, 403)
                    return
                if STATE['con'] is None:
                    self.send_json({'error': tr('e_no_db'), 'nodb': True, 'loading': STATE.get('loading', False)}, 409)
                    return
                if u.path == '/api/export':
                    serve_export(self)
                else:
                    serve_export_sql(self, form)
                return
            if not token_ok(self.headers.get('X-Token')):
                self.send_json({'error': tr('e_bad_token')}, 403)
                return
            if STATE['con'] is None and u.path not in NODB_OK:
                self.send_json({'error': tr('e_no_db'), 'nodb': True, 'loading': STATE.get('loading', False)}, 409)
                return
            n = self.body_size(u.path)
            if u.path == '/api/load':  # plik bazy z komputera (surowe bajty)
                fd, path = tempfile.mkstemp(prefix='jfup_', suffix='.db', dir=work_tmp())
                try:
                    with os.fdopen(fd, 'wb') as f:
                        left = n
                        try:
                            self.connection.settimeout(30)
                        except OSError:
                            pass
                        try:
                            while left > 0:
                                chunk = self.rfile.read(min(1 << 20, left))
                                if not chunk:
                                    raise ValueError('Incomplete database upload')
                                f.write(chunk)
                                left -= len(chunk)
                        except (socket.timeout, TimeoutError):
                            raise ValueError(tr('e_upload_timeout'))
                    with open(path, 'rb') as f:
                        if f.read(16) != b'SQLite format 3\x00':
                            raise ValueError(tr('e_not_sqlite'))
                    name = unquote(self.headers.get('X-Filename') or 'baza.db')
                    with LOCK:
                        open_copy(path, 'upload', name)
                finally:
                    os.remove(path)
                self.send_json({'ok': True, 'label': STATE['label']})
                return
            if u.path == '/api/import-backup':
                self.connection.settimeout(90)
                self.send_json(import_backup_file(self.rfile, n, self.headers.get('X-Backup-Format') == 'jfbackup'))
                return
            if u.path == '/api/import-sql':  # dump SQL z komputera (surowe bajty)
                self.send_json(api_import_sql(self, n))
                return
            body = json.loads(self.read_body(n) or b'{}')
            if u.path == '/api/updates':
                if (CFG.get('own_host') not in ('127.0.0.1', 'localhost', '::1')
                        or not ipaddress.ip_address(self.client_address[0]).is_loopback):
                    self.send_json({'error': 'Local updates only'}, 403)
                    return
                result = api_updates(body)
                try:
                    self.send_json(result)
                finally:
                    if result['restarting']:
                        self.server.shutdown()
            elif u.path == '/api/delete':
                self.send_json(api_delete(body.get('ids'), bool(body.get('force'))))
            elif u.path == '/api/edit':
                self.send_json(api_edit(body))
            elif u.path == '/api/upload':
                self.send_json(api_upload(bool(body.get('backup')), str(body.get('ver') or ''),
                                          bool(body.get('force_schema')),
                                          bool(body.get('manage_service'))))
            elif u.path == '/api/jellyfin':
                self.send_json(api_jellyfin(body))
            elif u.path == '/api/priv':
                self.send_json(api_priv(body))
            elif u.path == '/api/service':
                self.send_json(api_service(body))
            elif u.path == '/api/open':
                with LOCK:
                    self.send_json(api_open(body.get('path'), body.get('copy_only') is True))
            elif u.path == '/api/pick':
                with LOCK:
                    self.send_json(api_pick())
            elif u.path == '/api/openfolder':
                self.send_json(api_open_folder(body))
            elif u.path == '/api/settings':
                self.send_json(api_settings(body))
            elif u.path == '/api/bak':
                self.send_json(api_bak(body))
            elif u.path == '/api/compare':
                self.send_json(api_compare(body))
            elif u.path == '/api/history':
                self.send_json(api_history_post(body))
            elif u.path == '/api/revert':
                self.send_json(api_revert(body))
            elif u.path == '/api/setup':
                self.send_json(api_setup_save(body))
            elif u.path == '/api/pickdir':
                self.send_json(api_pickdir())
            elif u.path == '/api/pickpath':
                self.send_json(api_pick_path())
            elif u.path == '/api/backup':
                with BACKUP_LOCK:
                    self.send_json(api_backup(body))
            elif u.path == '/api/backups':
                with BACKUP_LOCK:
                    self.send_json(api_backups_post(body))
            elif u.path == '/api/repair':
                self.send_json(api_repair(body))
            elif u.path == '/api/orphans':
                self.send_json(api_orphans(bool(body.get('clean'))))
            else:
                with LOCK:
                    if STATE['kind'] == 'upload' and STATE['con'] is not None:
                        reset_work()
                    else:
                        open_copy(STATE['src'])
                self.send_json({'ok': True})
        except NeedAdmin as e:
            self.send_json({'error': str(e), 'need_admin': True}, 403)
        except SchemaWarning as e:
            self.send_json({'error': str(e), 'schema': True, 'schema_missing': getattr(e, 'missing', [])}, 409)
        except (sqlite3.Error, OSError) as e:
            self.report_failure(e, 400)
        except (ValueError, RuntimeError) as e:
            self.send_json({'error': str(e)[:512]}, 400)
        except Exception as e:
            self.report_failure(e)

    def do_GET(self):
        _set_lang(self.headers)
        if not self.access():
            return
        u = urlparse(self.path)
        p = parse_qs(u.query)
        try:
            if u.path != '/' and (u.path.startswith('/api/') or u.path == '/img') and not get_authorized(self, p):
                self.send_json({'error': tr('e_bad_token')}, 403)
                return
            if STATE['con'] is None and u.path not in NODB_OK:
                self.send_json({'error': tr('e_no_db'), 'nodb': True, 'loading': STATE.get('loading', False)}, 409)
                return
            if u.path == '/':
                nonce = secrets.token_hex(18)
                data = page_html().replace('<script>', f'<script nonce="{nonce}">').encode('utf-8')
                self.send_response(200)
                self.send_header('Content-Type', 'text/html; charset=utf-8')
                self.send_header('Content-Length', str(len(data)))
                self.send_header('Set-Cookie', f'{TOKEN_COOKIE}={CFG["token"]}; Path=/; HttpOnly; SameSite=Strict' + ('; Secure' if CFG.get('remote_auth') else ''))
                self.send_header('X-Frame-Options', 'DENY')
                self.send_header('Content-Security-Policy', f"default-src 'none'; script-src 'nonce-{nonce}'; "
                                 "style-src 'self' 'unsafe-inline'; img-src 'self' data: blob:; "
                                 "connect-src 'self'; form-action 'self'; base-uri 'none'; frame-ancestors 'none'")
                self.send_header('Referrer-Policy', 'no-referrer')
                self.send_header('Cache-Control', 'no-store')
                self.end_headers()
                self.wfile.write(data)
            elif u.path == '/api/info':
                self.send_json({'src': STATE['src'], 'dirty': STATE['dirty'], 'kind': STATE['kind'], 'label': STATE['label'],
                                'repair': STATE.get('repair'),
                                'session_backup': bool(STATE.get('session_bak')),
                                'nodb': STATE['con'] is None,
                                'platform': platform_name(),
                                'nodb_reason': (tr(STATE['nodb_reason_key'], **STATE.get('nodb_reason_args', {}))
                                                if STATE.get('nodb_reason_key') else STATE['nodb_reason']),
                                'loading': STATE.get('loading', False), 'setup': STATE.get('setup', False),
                                'dialog': STATE.get('dialog', True),
                                'service_auto': bool(SETTINGS.get('service_auto')),
                                'bak_removed': (STATE.get('bak_cleanup') or {}).get('removed', 0),
                                'bak_failed': (STATE.get('bak_cleanup') or {}).get('failed', 0),
                                'bak_prompt': STATE.get('bak_prompt')})
            elif u.path == '/api/compare':
                self.send_json(api_compare_options())
            elif u.path == '/api/setup':
                self.send_json(setup_state())
            elif u.path == '/api/types':
                self.send_json(api_types())
            elif u.path == '/api/list':
                self.send_json(api_list(p))
            elif u.path == '/api/tree':
                self.send_json(api_tree(p))
            elif u.path == '/api/problems':
                self.send_json(api_problems(p))
            elif u.path == '/api/item':
                self.send_json(api_item(p))
            elif u.path == '/api/disks':
                self.send_json(api_disks(p))
            elif u.path == '/api/history':
                self.send_json(api_history(p))
            elif u.path == '/api/jellyfin':
                if p.get('refresh') or JF['state'] in ('unknown', 'starting'):
                    JF.update(connection_status())
                self.send_json(JF)
            elif u.path == '/api/priv':
                self.send_json(priv_state())
            elif u.path == '/api/service':
                sv = svc_detect()
                out = {'kind': sv['kind'], 'name': sv['name'], 'source': sv['source']}
                if sv['kind'] == 'windows' and win_helper_available():
                    st = win_service_status(sv)
                    out['running'] = bool(st and (st.get('running') or st.get('start_pending')))
                    out['state'] = st.get('state') if st else None
                self.send_json(out)
            elif u.path == '/api/sqljob':
                self.send_json(STATE.get('sqljob') or {})
            elif u.path == '/api/job':
                self.send_json(api_job())
            elif u.path == '/api/backups':
                with BACKUP_LOCK:
                    self.send_json(api_backups(p))
            elif u.path == '/api/orphans':
                self.send_json(api_orphans())
            elif u.path == '/img':
                serve_image(self, p)
            else:
                self.send_error(404)
        except NeedAdmin as e:
            self.send_json({'error': str(e), 'need_admin': True}, 403)
        except ValueError as e:
            self.send_json({'error': str(e)}, 400)
        except RuntimeError as e:
            self.send_json({'error': str(e)[:512]}, 400)
        except (sqlite3.Error, OSError) as e:
            self.report_failure(e, 400)
        except Exception as e:  # log po stronie serwera, klient dostaje ogólny komunikat
            print('GET failed:', type(e).__name__, file=sys.stderr)
            try:
                self.send_response(500)
                self.send_header('Content-Type', 'text/plain; charset=utf-8')
                self.end_headers()
                self.wfile.write(tr('e_internal').encode('utf-8'))
            except OSError:
                pass


def html_path():
    base = getattr(sys, '_MEIPASS', app_dir())
    return os.path.join(base, 'ui', 'index.html')


_HTML_CACHE = None


def html_template():
    global _HTML_CACHE
    if _HTML_CACHE is None:
        with open(html_path(), encoding='utf-8') as f:
            with open(os.path.join(os.path.dirname(html_path()), 'repair.js'), encoding='utf-8') as js:
                _HTML_CACHE = f.read().replace('/*__REPAIR_JS__*/', js.read())
    return _HTML_CACHE




PICK_CODE = r"""
print('__NOGUI__')
import tkinter as tk
from tkinter import filedialog
try:
    root = tk.Tk()
except Exception:
    raise SystemExit(0)
root.withdraw()
try:
    root.attributes('-topmost', True)
except Exception:
    pass
p = filedialog.askopenfilename(title='jellyfin.db',
                               filetypes=[('SQLite / Jellyfin', '*.db'), ('Jellyfin backup', '*.bak'), ('*', '*')])
root.destroy()
print(p or '')
"""


def _gui_subprocess_flags():
    """Na Windows ukrywa okno konsoli towarzyszące procesowi z oknem Tk."""
    return {'creationflags': 0x08000000} if os.name == 'nt' else {}


def _tk_pick_dialog(kind):
    """Okno Tk w wątku głównym procesu-pomocnika (działa też w zamrożonym EXE)."""
    import tkinter as tk
    from tkinter import filedialog
    root = tk.Tk()
    root.withdraw()
    try:
        root.attributes('-topmost', True)
    except Exception:
        pass
    try:
        if kind == 'dir':
            return filedialog.askdirectory(parent=root, title='Folder danych') or ''
        return filedialog.askopenfilename(
            parent=root, title='jellyfin.db',
            filetypes=[('SQLite / Jellyfin', '*.db'),
                       ('Jellyfin backup', '*.bak'), ('*', '*')]) or ''
    finally:
        try:
            root.destroy()
        except Exception:
            pass


def _write_pick_result(result):
    path = os.environ.get('JF_PICK_OUT')
    if not path:
        return
    try:
        with open(path, 'w', encoding='utf-8') as f:
            f.write(result)
    except OSError:
        pass


def run_pick_dialog(kind):
    """Punkt wejścia procesu-pomocnika wyboru pliku/folderu."""
    try:
        result = _tk_pick_dialog(kind) or ''
    except Exception:
        result = '__NOGUI__'
    _write_pick_result(result)
    print(result, flush=True)
    return 0


def _pick_subprocess(kind):
    """Uruchamia wybór pliku w osobnym procesie (obsługuje zamrożony EXE)."""
    frozen = bool(getattr(sys, 'frozen', False))
    cmd = [sys.executable] + ([] if frozen else [os.path.abspath(__file__)])
    cmd += ['--pick-dialog', kind]
    fd, out = tempfile.mkstemp(prefix='jfpick_', suffix='.txt')
    os.close(fd)
    env = dict(os.environ, PYTHONUTF8='1', PYTHONIOENCODING='utf-8', JF_PICK_OUT=out)
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, encoding='utf-8',
                           errors='replace', timeout=300, env=env,
                           **_gui_subprocess_flags())
        picked = ''
        try:
            with open(out, encoding='utf-8') as f:
                picked = f.read().strip('\r\n')
        except OSError:
            lines = [x for x in (r.stdout or '').splitlines() if x.strip()]
            picked = lines[-1] if lines else ''
        if r.returncode != 0 or picked == '__NOGUI__':
            raise RuntimeError(tr('e_tk_missing'))
        return picked
    except (OSError, subprocess.SubprocessError):
        raise RuntimeError(tr('e_tk_missing'))
    finally:
        try:
            os.remove(out)
        except OSError:
            pass


def pick_db_dialog():
    """Systemowe okno wyboru pliku (osobny proces, żeby nie blokować serwera)."""
    if os.name == 'nt' or getattr(sys, 'frozen', False):
        return _pick_subprocess('db')
    try:
        r = subprocess.run([sys.executable, '-c', PICK_CODE], capture_output=True, text=True,
                           timeout=300, **_gui_subprocess_flags())
    except (OSError, subprocess.SubprocessError):
        raise RuntimeError(tr('e_tk_missing'))
    out = [x for x in (r.stdout or '').splitlines() if x.strip() and x.strip() != '__NOGUI__']
    if '__NOGUI__' in (r.stdout or ''):
        raise RuntimeError(tr('e_tk_missing'))
    return out[-1] if out else ''


def api_pick():
    path = pick_db_dialog()
    if not path:
        raise ValueError(tr('e_pick_cancelled'))
    open_copy(os.path.abspath(path))
    return {'ok': True, 'src': STATE['src']}


PICK_DIR_CODE = r"""
print('__NOGUI__')
import tkinter as tk
from tkinter import filedialog
try:
    root = tk.Tk()
except Exception:
    raise SystemExit(0)
root.withdraw()
try:
    root.attributes('-topmost', True)
except Exception:
    pass
p = filedialog.askdirectory(title='Folder danych')
root.destroy()
print(p or '')
"""


def pick_dir_dialog():
    if os.name == 'nt' or getattr(sys, 'frozen', False):
        return _pick_subprocess('dir')
    try:
        r = subprocess.run([sys.executable, '-c', PICK_DIR_CODE], capture_output=True, text=True,
                           timeout=300, **_gui_subprocess_flags())
    except (OSError, subprocess.SubprocessError):
        raise RuntimeError(tr('e_tk_missing'))
    if '__NOGUI__' in (r.stdout or ''):
        raise RuntimeError(tr('e_tk_missing'))
    out = [x for x in (r.stdout or '').splitlines() if x.strip()]
    return out[-1] if out else ''


def api_pickdir():
    path = pick_dir_dialog()
    if not path:
        raise ValueError(tr('e_pick_cancelled'))
    return {'path': os.path.abspath(path)}


def open_ui(url):
    """Otwiera przeglądarkę GRAFICZNĄ przez xdg-open (nigdy tekstowej w3m/lynx - ta nie obsłuży interfejsu).
    Pod sudo uruchamia ją jako zwykły użytkownik. Gdy się nie da, tylko wypisuje adres."""
    if os.name == 'nt':
        try:
            os.startfile(url)
            return
        except OSError:
            pass
        try:
            import webbrowser
            if webbrowser.open(url):
                return
        except Exception:
            pass
        print(f'Otwórz ręcznie w przeglądarce: {url}')
        return
    disp, wayl = os.environ.get('DISPLAY'), os.environ.get('WAYLAND_DISPLAY')
    if not (disp or wayl) or not shutil.which('xdg-open'):
        print(f'Otwórz ręcznie w przeglądarce: {url}')
        return
    cmd = ['xdg-open', url]
    user = os.environ.get('SUDO_USER')
    try:
        if user and os.geteuid() == 0:
            import pwd
            uid = pwd.getpwnam(user).pw_uid
            env = [f'XDG_RUNTIME_DIR=/run/user/{uid}',
                   f'DBUS_SESSION_BUS_ADDRESS=unix:path=/run/user/{uid}/bus']
            if disp:
                env.append(f'DISPLAY={disp}')
                xa = os.path.join(pwd.getpwnam(user).pw_dir, '.Xauthority')
                if os.path.exists(xa):
                    env.append(f'XAUTHORITY={xa}')
            if wayl:
                env.append(f'WAYLAND_DISPLAY={wayl}')
            cmd = ['sudo', '-u', user, 'env'] + env + cmd
        subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                         stderr=subprocess.DEVNULL, start_new_session=True)
    except (OSError, KeyError):
        print(f'Otwórz ręcznie w przeglądarce: {url}')


def startup_db(path):
    """Start bez wczytanej bazy jest dozwolony: interfejs pozwoli włączyć tryb ADMIN albo wskazać plik."""
    STATE['src'] = path
    STATE['bak_prompt'] = None
    try:
        open_copy(path)
        STATE['bak_prompt'] = bak_prompt_state(path)
        if STATE['bak_prompt']:
            STATE['bak_cleanup'] = {'removed': 0, 'failed': 0}
            print(f'Wykryto {STATE["bak_prompt"]["count"]} plikow .bak (limit {STATE["bak_prompt"]["limit"]}): '
                  'czekam na decyzje uzytkownika.')
        else:
            cleanup = prune_bak_files(path, details=True)
            STATE['bak_cleanup'] = cleanup
            if cleanup.get('failed'):
                print(f'Nie usunieto {cleanup["failed"]} starych .bak (brak uprawnien? wlacz ADMIN).')
    except (OSError, ValueError, RuntimeError, sqlite3.Error) as e:
        STATE['nodb_reason'] = str(e)
        STATE['nodb_reason_key'] = getattr(e, 'key', None) if isinstance(e, DbError) else None
        STATE['nodb_reason_args'] = getattr(e, 'kw', {}) if isinstance(e, DbError) else {}
        print(f'Nie wczytano bazy: {e}\nOtwórz program w przeglądarce: włącz tryb ADMIN albo wskaż inny plik.')


def _load_db(path):
    try:
        with LOCK:
            startup_db(path)
    finally:
        STATE['loading'] = False


def cleanup_session():
    """Zamyka bazę i usuwa kopie robocze z katalogu tmp (idempotentne)."""
    priv_disable()
    con, tmp = STATE['con'], STATE['tmp']
    STATE.update(con=None, tmp=None)
    if con:
        try:
            con.close()
        except sqlite3.Error:
            pass
    if tmp:
        shutil.rmtree(tmp, ignore_errors=True)
    try:
        os.rmdir(TMP_DIR)
    except OSError:
        pass


def _on_signal(signum, frame):
    raise SystemExit(0)


def main():
    setup_streams()
    ap = argparse.ArgumentParser()
    ap.add_argument('--elevated-helper', nargs=2, metavar=('CHANNEL', 'EDITOR_PID'),
                    help=argparse.SUPPRESS)
    ap.add_argument('--pick-dialog', choices=('db', 'dir'), help=argparse.SUPPRESS)
    ap.add_argument('--db', default=None,
                    help='ścieżka bazy (domyślnie: zapisana w configu lub automatycznie wykryta)')
    ap.add_argument('--image-dir', action='append', default=[], help='Trusted extra directory for elevated image reads (repeatable)')
    ap.add_argument('--tls-cert')
    ap.add_argument('--tls-key')
    ap.add_argument('--host', default='127.0.0.1')
    ap.add_argument('--port', type=int, default=8099)
    ap.add_argument('--no-browser', action='store_true')
    ap.add_argument('--jf-service', help='usługa Jellyfina, np. systemd:jellyfin albo docker:nazwa_kontenera')
    ap.add_argument('--jf-port', type=int, help='port HTTP Jellyfina (domyślnie: z network.xml albo 8096)')
    ap.add_argument('--no-service-check', action='store_true',
                    help='nie blokuj Upload, gdy Jellyfin działa')
    a = ap.parse_args()
    global IMAGE_ROOTS
    IMAGE_ROOTS = approved_images(a.image_dir)
    if a.elevated_helper:
        return run_elevated_helper(a.elevated_helper[0], a.elevated_helper[1])
    if a.pick_dialog:
        return run_pick_dialog(a.pick_dialog)
    try:
        _loopback = ipaddress.ip_address(a.host).is_loopback
    except ValueError:
        _loopback = a.host.lower() == 'localhost'
    tls = None
    CFG.pop('remote_auth', None)
    if not _loopback:
        if not (a.tls_cert and a.tls_key):
            ap.error('LAN requires --tls-cert and --tls-key. Alternatively use Cockpit or an SSH tunnel.')
        try:
            ipaddress.IPv4Address(a.host)
        except ValueError:
            ap.error('Use a numeric IPv4 address for LAN access')
        import getpass
        tls = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        tls.minimum_version = ssl.TLSVersion.TLSv1_2
        tls.load_cert_chain(a.tls_cert, a.tls_key)
        password = getpass.getpass('HTTPS password for editor (minimum 16 characters): ')
        if len(password.strip()) < 16:
            ap.error('Password too short')
        CFG['remote_auth'] = RemoteAuth(password)
        del password
    STATE['dialog'] = dialog_available()
    try:
        html_template()
    except OSError as e:
        raise SystemExit(f'Nie można wczytać interfejsu ({html_path()}): {e}')
    CFG['service_check'] = not a.no_service_check
    load_settings()
    chosen = init_data_dir()
    if chosen:
        stale = cleanup_stale_sessions()
        if stale:
            print(f'Usunięto starych plików tymczasowych: {stale}')
    history_prune()
    history_verify()
    if a.jf_port:
        CFG['jf_port_override'] = a.jf_port
    if a.jf_service:
        SETTINGS['jf_service'] = a.jf_service
    db_path = resolve_db_path(a.db)
    STATE['src'] = db_path
    if chosen and db_path:
        STATE['loading'] = True
        threading.Thread(target=_load_db, args=(db_path,), daemon=True).start()
    else:
        STATE['loading'] = False
    threading.Thread(target=_watchdog, daemon=True).start()
    import atexit
    atexit.register(cleanup_session)
    for name in ('SIGINT', 'SIGTERM', 'SIGHUP'):
        if hasattr(signal, name):
            signal.signal(getattr(signal, name), _on_signal)
    srv = None
    ports = [0] if a.port == 0 else range(a.port, a.port + 10)
    for port in ports:
        try:
            srv = ThreadingHTTPServer((a.host, port), Handler)
            break
        except OSError:
            continue
    if srv is None:
        raise SystemExit(tr('e_no_port'))
    CFG['own_port'] = srv.server_address[1]
    CFG['own_host'] = a.host
    if tls:
        srv.socket = tls.wrap_socket(srv.socket, server_side=True, do_handshake_on_connect=False)
    url = ('https' if tls else 'http') + f'://{a.host}:{srv.server_address[1]}'
    url_file = os.environ.get('JF_URL_FILE')
    if url_file:
        try:
            with open(url_file, 'w', encoding='utf-8') as f:
                f.write(url)
        except OSError:
            pass
    print(f'Kopia bazy: {STATE["tmp"]}\nOtwórz: {url}  (Ctrl+C kończy)')
    if not a.no_browser:
        threading.Timer(0.8, lambda: open_ui(url)).start()
    quit_file = os.environ.get('JF_QUIT_FILE')
    if quit_file:
        def _watch_quit():
            while not os.path.exists(quit_file):
                time.sleep(0.5)
            try:
                srv.shutdown()
            except Exception:
                pass
        threading.Thread(target=_watch_quit, daemon=True).start()
    try:
        with srv:
            srv.serve_forever()
        if UPDATER and UPDATER.armed and not update_blocked():
            try:
                UPDATER.finish()
            except (OSError, ValueError, subprocess.SubprocessError) as exc:
                print('Update handoff failed:', exc)
    except (KeyboardInterrupt, SystemExit):
        pass
    finally:
        cleanup_session()
    if RESTARTING:
        return jf_updates.RESTART_EXIT


if __name__ == '__main__':
    main()
