#!/usr/bin/env python3
"""Windows UAC helper for Jellyfin DB Editor.

The main application runs as the normal user.  Operations that need
administrator rights (stopping/starting the Jellyfin service, replacing a
database in ProgramData, removing protected .bak files) are executed by a
separate, one-shot process started through the UAC "runas" verb.

The helper only accepts a fixed set of operations and validates every path and
service name.  It never opens a shell, never accepts wildcards and never keeps
running after the request has been handled.
"""
from __future__ import annotations

import ctypes
from contextlib import closing, ExitStack, contextmanager
import json
import os
import re
import secrets
import shutil
import sqlite3
import subprocess
import sys
import stat
from pathlib import Path
import time

IS_WINDOWS = os.name == "nt"

# ShellExecuteEx flags
SEE_MASK_NOCLOSEPROCESS = 0x00000040
SEE_MASK_FLAG_NO_UI = 0x00000400
SEE_MASK_NOASYNC = 0x00000100
SW_HIDE = 0

# Service access rights / states
SC_MANAGER_CONNECT = 0x0001
SERVICE_QUERY_STATUS = 0x0004
SERVICE_START = 0x0010
SERVICE_STOP = 0x0020
SERVICE_CONTROL_STOP = 0x00000001
SERVICE_STOPPED = 0x00000001
SERVICE_START_PENDING = 0x00000002
SERVICE_STOP_PENDING = 0x00000003
SERVICE_RUNNING = 0x00000004
ERROR_ACCESS_DENIED = 5
ERROR_SERVICE_DOES_NOT_EXIST = 1060
ERROR_SERVICE_ALREADY_RUNNING = 1056
ERROR_SERVICE_NOT_ACTIVE = 1062
ERROR_CANCELLED = 1223

_WIN_API = None


def _win_api():
    """Load and cache the small subset of Win32 used by this module."""
    global _WIN_API
    if _WIN_API is not None:
        return _WIN_API
    if not IS_WINDOWS:
        raise RuntimeError("Windows only")
    from ctypes import wintypes

    class SERVICE_STATUS(ctypes.Structure):
        _fields_ = [
            ("dwServiceType", wintypes.DWORD),
            ("dwCurrentState", wintypes.DWORD),
            ("dwControlsAccepted", wintypes.DWORD),
            ("dwWin32ExitCode", wintypes.DWORD),
            ("dwServiceSpecificExitCode", wintypes.DWORD),
            ("dwCheckPoint", wintypes.DWORD),
            ("dwWaitHint", wintypes.DWORD),
        ]

    class SHELLEXECUTEINFOW(ctypes.Structure):
        _fields_ = [
            ("cbSize", wintypes.DWORD),
            ("fMask", wintypes.ULONG),
            ("hwnd", wintypes.HWND),
            ("lpVerb", wintypes.LPCWSTR),
            ("lpFile", wintypes.LPCWSTR),
            ("lpParameters", wintypes.LPCWSTR),
            ("lpDirectory", wintypes.LPCWSTR),
            ("nShow", ctypes.c_int),
            ("hInstApp", wintypes.HINSTANCE),
            ("lpIDList", ctypes.c_void_p),
            ("lpClass", wintypes.LPCWSTR),
            ("hkeyClass", wintypes.HKEY),
            ("dwHotKey", wintypes.DWORD),
            ("hIcon", wintypes.HANDLE),
            ("hProcess", wintypes.HANDLE),
        ]

    advapi32 = ctypes.WinDLL("advapi32", use_last_error=True)
    advapi32.OpenSCManagerW.argtypes = [wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.DWORD]
    advapi32.OpenSCManagerW.restype = wintypes.HANDLE
    advapi32.OpenServiceW.argtypes = [wintypes.HANDLE, wintypes.LPCWSTR, wintypes.DWORD]
    advapi32.OpenServiceW.restype = wintypes.HANDLE
    advapi32.QueryServiceStatus.argtypes = [wintypes.HANDLE, ctypes.POINTER(SERVICE_STATUS)]
    advapi32.QueryServiceStatus.restype = wintypes.BOOL
    advapi32.StartServiceW.argtypes = [wintypes.HANDLE, wintypes.DWORD, ctypes.POINTER(wintypes.LPCWSTR)]
    advapi32.StartServiceW.restype = wintypes.BOOL
    advapi32.ControlService.argtypes = [wintypes.HANDLE, wintypes.DWORD, ctypes.POINTER(SERVICE_STATUS)]
    advapi32.ControlService.restype = wintypes.BOOL
    advapi32.CloseServiceHandle.argtypes = [wintypes.HANDLE]
    advapi32.CloseServiceHandle.restype = wintypes.BOOL

    shell32 = ctypes.WinDLL("shell32", use_last_error=True)
    shell32.ShellExecuteExW.argtypes = [ctypes.POINTER(SHELLEXECUTEINFOW)]
    shell32.ShellExecuteExW.restype = wintypes.BOOL

    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
    kernel32.WaitForSingleObject.restype = wintypes.DWORD
    kernel32.GetExitCodeProcess.argtypes = [wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD)]
    kernel32.GetExitCodeProcess.restype = wintypes.BOOL
    kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
    kernel32.CloseHandle.restype = wintypes.BOOL

    _WIN_API = {
        "SERVICE_STATUS": SERVICE_STATUS,
        "SHELLEXECUTEINFOW": SHELLEXECUTEINFOW,
        "advapi32": advapi32,
        "shell32": shell32,
        "kernel32": kernel32,
    }
    return _WIN_API


def error_text(code):
    try:
        return ctypes.FormatError(int(code)).strip() or str(code)
    except Exception:
        return str(code)


def local_path(path, exts=None):
    """Return a normalized local drive path, or raise ValueError.

    The helper deliberately rejects relative paths, UNC/device paths and
    alternate data streams.  A user who needs a database on a network share
    can still open it in the viewer; only the elevated write operation needs a
    local path.
    """
    if not isinstance(path, str) or not path.strip():
        raise ValueError("invalid path")
    raw = path.replace("/", "\\")
    if (not re.match(r"^[A-Za-z]:\\", raw) or any(
            not part or part.endswith((" ", ".")) or
            re.search(r'[\x00-\x1f:*?"<>|]', part) or
            re.match(r"^(CON|PRN|AUX|NUL|COM[1-9]|LPT[1-9])(\.|$)", part, re.I)
            for part in raw[3:].split("\\"))):
        raise ValueError("path must be absolute")
    p = os.path.abspath(raw)
    if not os.path.isabs(p):
        raise ValueError("path must be absolute")
    if p.startswith("\\\\") or p.startswith("//"):
        raise ValueError("UNC/device paths are not allowed")
    if not re.match(r"^[A-Za-z]:\\", p):
        raise ValueError("path must be on a local drive")
    if ":" in p[2:]:
        raise ValueError("alternate data streams are not allowed")
    if exts and not p.lower().endswith(tuple(exts)):
        raise ValueError("unexpected file type")
    target = Path(p)
    if ctypes.windll.kernel32.GetDriveTypeW(target.anchor) not in (2, 3):
        raise ValueError("Expected a local drive")
    for item in (*reversed(target.parents), target):
        try:
            info = item.lstat()
        except FileNotFoundError:
            if item == target:
                break
            raise
        if info.st_file_attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT:
            raise ValueError("Reparse points are not supported for elevated operations")
        if item == target and (not stat.S_ISREG(info.st_mode) or info.st_nlink != 1):
            raise ValueError("Expected a regular database file")
    return p


@contextmanager
def _hold_directories(req):
    """Keep path components open without FILE_SHARE_DELETE across service stops."""
    import _winapi as win
    with ExitStack() as stack:
        held = set()
        for key in ("src", "dst", "path", "db", "current"):
            if not req.get(key):
                continue
            target = Path(local_path(req[key]))
            for folder in reversed(target.parents):
                if folder in held or folder == folder.parent:
                    continue
                # FILE_FLAG_BACKUP_SEMANTICS | FILE_FLAG_OPEN_REPARSE_POINT
                handle = win.CreateFile(str(folder), 0, 3, win.NULL, win.OPEN_EXISTING,
                                        0x02000000 | 0x00200000, win.NULL)
                stack.callback(win.CloseHandle, handle)
                if folder.lstat().st_file_attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT:
                    raise ValueError("Unexpected reparse point")
                held.add(folder)
        yield


_BAK = re.compile(r"jellyfin\.db-\d{4}-\d\d-\d\d_\d\d-\d\d-\d\d(?:-\d+)?\.bak", re.I)


def _live(path):
    if os.path.basename(path).lower() != "jellyfin.db" or not os.path.isfile(path):
        raise ValueError("Expected an existing Jellyfin database")
    for suffix in ("-wal", "-shm", "-journal"):
        local_path(path + suffix)
    return path


def _check_database(path):
    with closing(sqlite3.connect(Path(path).as_uri() + "?mode=ro&immutable=1", uri=True)) as db:
        db.execute("PRAGMA trusted_schema=OFF")
        if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='BaseItems'").fetchone():
            raise ValueError("Expected a Jellyfin database")
        if db.execute("PRAGMA quick_check").fetchone() != ("ok",):
            raise ValueError("Invalid replacement database")


def service_query(name):
    """Return service status or None.  Does not require administrator rights."""
    if not IS_WINDOWS or not name:
        return None
    api = _win_api()
    adv = api["advapi32"]
    status = api["SERVICE_STATUS"]()
    scm = adv.OpenSCManagerW(None, None, SC_MANAGER_CONNECT)
    if not scm:
        return None
    try:
        svc = adv.OpenServiceW(scm, name, SERVICE_QUERY_STATUS)
        if not svc:
            return None
        try:
            if not adv.QueryServiceStatus(svc, ctypes.byref(status)):
                return None
            state = int(status.dwCurrentState)
            return {
                "name": name,
                "state": state,
                "running": state == SERVICE_RUNNING,
                "stopped": state == SERVICE_STOPPED,
                "start_pending": state == SERVICE_START_PENDING,
                "stop_pending": state == SERVICE_STOP_PENDING,
            }
        finally:
            adv.CloseServiceHandle(svc)
    finally:
        adv.CloseServiceHandle(scm)


def service_control(name, action):
    """Start/stop a service.  Returns (ok, winerror)."""
    if action not in ("start", "stop"):
        raise ValueError("invalid service action")
    if not IS_WINDOWS or not name:
        return False, ERROR_SERVICE_DOES_NOT_EXIST
    api = _win_api()
    adv = api["advapi32"]
    current = service_query(name)
    if current is None:
        return False, ERROR_SERVICE_DOES_NOT_EXIST
    if action == "start" and current["running"]:
        return True, 0
    if action == "stop" and current["stopped"]:
        return True, 0
    access = SERVICE_QUERY_STATUS | (SERVICE_START if action == "start" else SERVICE_STOP)
    scm = adv.OpenSCManagerW(None, None, SC_MANAGER_CONNECT)
    if not scm:
        return False, ctypes.get_last_error()
    try:
        svc = adv.OpenServiceW(scm, name, access)
        if not svc:
            return False, ctypes.get_last_error()
        try:
            status = api["SERVICE_STATUS"]()
            if action == "start":
                ok = adv.StartServiceW(svc, 0, None)
                err = ctypes.get_last_error()
                if not ok and err == ERROR_SERVICE_ALREADY_RUNNING:
                    return True, 0
                return bool(ok), 0 if ok else err
            ok = adv.ControlService(svc, SERVICE_CONTROL_STOP, ctypes.byref(status))
            err = ctypes.get_last_error()
            if not ok and err == ERROR_SERVICE_NOT_ACTIVE:
                return True, 0
            return bool(ok), 0 if ok else err
        finally:
            adv.CloseServiceHandle(svc)
    finally:
        adv.CloseServiceHandle(scm)


def service_wait(name, running, timeout=60):
    deadline = time.time() + timeout
    while time.time() < deadline:
        st = service_query(name)
        if st is None:
            return False
        if running and st["running"]:
            return True
        if not running and st["stopped"]:
            return True
        time.sleep(0.5)
    return False


def service_is_jellyfin(name):
    """Only allow services whose registry entry clearly belongs to Jellyfin."""
    if not IS_WINDOWS or not name or not re.fullmatch(r"[A-Za-z0-9_.-]{1,64}", name):
        return False
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE,
                            r"SYSTEM\CurrentControlSet\Services" + "\\" + name) as key:
            values = []
            for value_name in ("DisplayName", "ImagePath"):
                try:
                    value, _ = winreg.QueryValueEx(key, value_name)
                    values.append(str(value))
                except OSError:
                    pass
        text = " ".join(values).lower()
        if name.lower() in ("jellyfinserver", "jellyfin") and "jellyfin" in text:
            return True
        return bool(re.search(r'[\\/]jellyfin(?:server)?\.exe(?:"|\s|$)', text))
    except OSError:
        pass
    return False


def find_jellyfin_service():
    """Find the standard NSSM service or any service whose name/path says Jellyfin."""
    for name in ("JellyfinServer", "Jellyfin", "jellyfin"):
        if service_query(name) and service_is_jellyfin(name):
            return name
    if not IS_WINDOWS:
        return None
    try:
        import winreg
    except ImportError:
        return None
    try:
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE,
                            r"SYSTEM\CurrentControlSet\Services") as root:
            index = 0
            while True:
                try:
                    name = winreg.EnumKey(root, index)
                except OSError:
                    break
                index += 1
                if service_is_jellyfin(name):
                    return name
    except OSError:
        pass
    return None


def _backup_name(dst):
    stamp = time.strftime("%Y-%m-%d_%H-%M-%S")
    path = f"{dst}-{stamp}.bak"
    n = 1
    while os.path.exists(path):
        n += 1
        path = f"{dst}-{stamp}-{n}.bak"
    return path


def _copy_sqlite(src, dst):
    for suffix in ("-wal", "-shm", "-journal"):
        if os.path.lexists(dst + suffix):
            raise ValueError("Unexpected backup sidecar")
    with open(dst, "xb"), closing(sqlite3.connect(Path(src).as_uri() + "?mode=ro", uri=True)) as source:
        source.execute("PRAGMA query_only=ON")
        with closing(sqlite3.connect(dst)) as target:
            source.backup(target, pages=2048)


def _copy_security(src, dst):
    """Best effort: keep the destination file's owner/group/DACL."""
    if not IS_WINDOWS or not os.path.exists(src) or not os.path.exists(dst):
        return
    try:
        from ctypes import wintypes
        adv = ctypes.WinDLL("advapi32", use_last_error=True)
        adv.GetFileSecurityW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD,
                                         ctypes.c_void_p, wintypes.DWORD,
                                         ctypes.POINTER(wintypes.DWORD)]
        adv.GetFileSecurityW.restype = wintypes.BOOL
        adv.SetFileSecurityW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD,
                                         ctypes.c_void_p, wintypes.DWORD]
        adv.SetFileSecurityW.restype = wintypes.BOOL
        for info in (0x00000001 | 0x00000002 | 0x00000004,  # owner | group | DACL
                     0x00000004):                             # DACL only
            needed = wintypes.DWORD(0)
            adv.GetFileSecurityW(src, info, None, 0, ctypes.byref(needed))
            if needed.value <= 0:
                continue
            buf = ctypes.create_string_buffer(needed.value)
            if adv.GetFileSecurityW(src, info, buf, needed.value, ctypes.byref(needed)):
                if adv.SetFileSecurityW(dst, info, buf, needed.value):
                    return
    except Exception:
        pass


def _install_file(src, dst):
    folder = os.path.dirname(os.path.abspath(dst))
    if not os.path.isdir(folder):
        raise RuntimeError(f"target folder does not exist: {folder}")
    tmp = dst + ".jfb-tmp-" + secrets.token_hex(16)
    out = open(tmp, "xb")
    try:
        with out, open(src, "rb") as inp:
            shutil.copyfileobj(inp, out)
            out.flush()
            os.fsync(out.fileno())
        _check_database(tmp)
        _copy_security(dst, tmp)
        last_error = None
        for attempt in range(20):
            try:
                os.replace(tmp, dst)
                break
            except PermissionError as exc:
                last_error = exc
                if attempt == 19:
                    raise
                time.sleep(0.5)
        else:
            raise last_error or PermissionError("could not replace database")
    finally:
        try:
            if os.path.exists(tmp):
                os.remove(tmp)
        except OSError:
            pass
    for suffix in ("-wal", "-shm"):
        try:
            os.remove(dst + suffix)
        except FileNotFoundError:
            pass
        except OSError:
            pass


def _prune_backups(dst, keep, current=None):
    """Remove old program-made .bak files, keeping the newest `keep`."""
    try:
        keep = max(0, min(50, int(keep)))
    except (TypeError, ValueError):
        keep = 10
    if not keep:
        return 0
    folder = os.path.dirname(os.path.abspath(dst))
    prefix = os.path.basename(dst) + "-"
    current_key = os.path.normcase(os.path.abspath(current)) if current else ""
    try:
        names = os.listdir(folder)
    except OSError:
        return 0
    files = []
    for name in names:
        if not (name.startswith(prefix) and _BAK.fullmatch(name)):
            continue
        path = os.path.join(folder, name)
        try:
            if os.path.isfile(path) and local_path(path):
                files.append((os.path.getmtime(path), path))
        except (OSError, ValueError):
            pass
    files.sort(reverse=True)
    removed = 0
    current_exists = bool(current_key and any(
        os.path.normcase(os.path.abspath(path)) == current_key for _, path in files))
    keep_others = max(0, keep - (1 if current_exists else 0))
    for _, path in files:
        if current_key and os.path.normcase(os.path.abspath(path)) == current_key:
            continue  # the new session backup is protected, like in the main app
        if keep_others > 0:
            keep_others -= 1
            continue
        try:
            os.remove(path)
            removed += 1
        except OSError:
            pass
    return removed


def _stop_service(name):
    st = service_query(name)
    if st is None:
        raise RuntimeError(f"service not found: {name}")
    if st["stopped"]:
        return False
    ok, err = service_control(name, "stop")
    if not ok:
        raise RuntimeError(f"cannot stop service {name}: {error_text(err)}")
    if not service_wait(name, False, 60):
        raise RuntimeError(f"service {name} did not stop in time")
    return True


def _start_service(name):
    ok, err = service_control(name, "start")
    if not ok:
        return False, error_text(err)
    if not service_wait(name, True, 120):
        return False, "service did not start in time"
    return True, ""


def helper_handle(req):
    if not isinstance(req, dict):
        raise ValueError("request must be a JSON object")
    nonce = str(req.get("nonce") or "")
    if not re.fullmatch(r"[0-9a-f]{32,64}", nonce):
        raise ValueError("invalid nonce")
    op = req.get("op")
    result = {"ok": False, "nonce": nonce, "op": op}

    if op == "ping":
        return {"ok": True, "nonce": nonce, "op": op}

    if op in ("service_start", "service_stop", "service_query"):
        name = str(req.get("service") or "")
        if not service_is_jellyfin(name):
            raise ValueError("not a Jellyfin service")
        action = op.split("_", 1)[1]
        if action == "query":
            result.update(ok=True, service=service_query(name))
            return result
        ok, err = service_control(name, action)
        if not ok:
            raise RuntimeError(f"{action} failed: {error_text(err)}")
        if not service_wait(name, action == "start", 120 if action == "start" else 60):
            raise RuntimeError(f"service did not {action} in time")
        result.update(ok=True, service=service_query(name))
        return result

    if op in ("install_db", "backup_db"):
        src = local_path(req.get("src"), (".db",))
        dst = local_path(req.get("dst"), (".db",))
        if os.path.normcase(src) == os.path.normcase(dst):
            raise ValueError("source and target are the same file")
        if not os.path.isfile(src):
            raise RuntimeError(f"source file does not exist: {src}")
        _live(dst if op == "install_db" else src)
        if op == "backup_db" and (os.path.lexists(dst) or not re.fullmatch(
                r"jellyfin-\d{4}-\d\d-\d\d_\d\d-\d\d-\d\d(?:-\d+)?\.db",
                os.path.basename(dst), re.I)):
            raise ValueError("Expected a new manual backup")
        service = str(req.get("service") or "")
        if service and not service_is_jellyfin(service):
            raise ValueError("not a Jellyfin service")
        stopped = False
        backup = None
        try:
            if service:
                stopped = _stop_service(service)
            if op == "install_db":
                if req.get("backup"):
                    backup = _backup_name(dst)
                    _copy_sqlite(dst, backup)
                _install_file(src, dst)
                if backup:
                    result["pruned"] = _prune_backups(dst, req.get("bak_keep", 10), backup)
            else:
                _copy_sqlite(src, dst)  # backup_db: src is the live DB, dst is the output
                result["path"] = dst
            result.update(ok=True, backup=backup, stopped=stopped)
        except Exception as exc:
            result.update(ok=False, error=str(exc))
        finally:
            if stopped and req.get("restart", True):
                ok, err = _start_service(service)
                result["restart_ok"] = ok
                result["restart_error"] = err
                result["service_running"] = ok
        return result
    if op in ("copy_file", "install_file"):
        src = local_path(req.get("src"), (".db", ".bak", ".db-wal", ".db-shm"))
        dst = local_path(req.get("dst"), (".db", ".bak", ".db-wal", ".db-shm"))
        if op == "install_file" and dst.lower().endswith(".db"):
            _install_file(src, _live(dst))
        else:
            if op == "install_file":
                if not _BAK.fullmatch(os.path.basename(dst)) or os.path.basename(src) != "backup.db":
                    raise ValueError("Invalid backup destination")
                _live(os.path.join(os.path.dirname(dst), "jellyfin.db"))
            else:
                suffix = next((s for s in ("-wal", "-shm") if src.lower().endswith(s)), "")
                base = src.removesuffix(suffix)
                if not _BAK.fullmatch(os.path.basename(base)):
                    _live(base)
                if os.path.basename(dst).lower() not in {
                        n + suffix for n in ("jellyfin.db", "live.db", "b.db", "backup.db")}:
                    raise ValueError("Invalid snapshot destination")
            with open(src, "rb") as inp, open(dst, "xb") as out:
                shutil.copyfileobj(inp, out)
        result.update(ok=True)
        return result
    if op == "prune_baks":
        db = _live(local_path(req.get("db"), (".db",)))
        current = req.get("current") or ""
        if current:
            current = local_path(current, (".bak",))
        try:
            keep = int(req.get("keep", 10))
        except (TypeError, ValueError):
            keep = 10
        removed = _prune_backups(db, keep, current)
        result.update(ok=True, removed=removed)
        return result
    if op == "remove_file":
        path = local_path(req.get("path"), (".bak", ".db-wal", ".db-shm"))
        if not (_BAK.fullmatch(os.path.basename(path)) or
                os.path.basename(path).lower() in ("jellyfin.db-wal", "jellyfin.db-shm")):
            raise ValueError("Not a Jellyfin backup or sidecar")
        _live(os.path.join(os.path.dirname(path), "jellyfin.db"))
        try:
            os.remove(path)
        except FileNotFoundError:
            pass
        result.update(ok=True)
        return result
    raise ValueError("unknown operation")


def _pipe_name(nonce):
    if not re.fullmatch(r"[0-9a-f]{32}", nonce):
        raise ValueError("Invalid channel")
    return "\\\\.\\pipe\\JellyfinDBEditor-" + nonce


def _peer_pid(handle, server):
    from ctypes import wintypes as w
    kernel = _win_api()["kernel32"]
    get_pid = kernel.GetNamedPipeServerProcessId if server else kernel.GetNamedPipeClientProcessId
    get_pid.argtypes = [w.HANDLE, ctypes.POINTER(w.DWORD)]
    pid = w.DWORD()
    if not get_pid(handle, ctypes.byref(pid)):
        raise ctypes.WinError(ctypes.get_last_error())
    return pid.value


def _check_editor(handle, expected_pid):
    from ctypes import wintypes as w
    pid = _peer_pid(handle, True)
    if pid != expected_pid:
        raise PermissionError("Unexpected editor process")
    kernel = _win_api()["kernel32"]
    kernel.OpenProcess.argtypes = [w.DWORD, w.BOOL, w.DWORD]
    kernel.OpenProcess.restype = w.HANDLE
    kernel.QueryFullProcessImageNameW.argtypes = [w.HANDLE, w.DWORD, w.LPWSTR, ctypes.POINTER(w.DWORD)]
    def image(process_id):
        proc = kernel.OpenProcess(0x1000, False, process_id)  # PROCESS_QUERY_LIMITED_INFORMATION
        if not proc:
            raise ctypes.WinError(ctypes.get_last_error())
        try:
            size = w.DWORD(32768)
            path = ctypes.create_unicode_buffer(size.value)
            if not kernel.QueryFullProcessImageNameW(proc, 0, path, ctypes.byref(size)):
                raise ctypes.WinError(ctypes.get_last_error())
            return path.value
        finally:
            kernel.CloseHandle(proc)

    # sys.executable can be an App Execution Alias on Microsoft Store Python.
    if not os.path.samefile(image(pid), image(os.getpid())):
        raise PermissionError("Editor executable mismatch")


def _confirm_source_request(req):
    # For source builds the process image identifies Python, not the script.
    # Require explicit approval of the concrete operation inside the helper.
    if getattr(sys, "frozen", False):
        return
    details = "\n".join(f"{key}: {req[key]}" for key in
                        ("op", "service", "src", "dst", "path", "db", "keep", "backup") if key in req)
    if ctypes.windll.user32.MessageBoxW(None, "Allow this administrator operation?\n\n" + details,
                                       "Jellyfin DB Editor (Python)", 0x134) != 6:
        raise PermissionError("Operation cancelled")


def run_helper(nonce, editor_pid):
    """One local JSON exchange. Never read or write a caller-supplied IPC path."""
    if not IS_WINDOWS or not re.fullmatch(r"[0-9a-f]{32}", nonce) or not editor_pid.isdecimal():
        return 1
    import _winapi as win
    from multiprocessing.connection import PipeConnection
    try:
        # SECURITY_SQOS_PRESENT | SECURITY_ANONYMOUS prevents impersonation.
        handle = win.CreateFile(_pipe_name(nonce), win.GENERIC_READ | win.GENERIC_WRITE,
                                0, win.NULL, win.OPEN_EXISTING,
                                win.FILE_FLAG_OVERLAPPED | 0x100000, win.NULL)
        with PipeConnection(handle) as pipe:
            win.SetNamedPipeHandleState(handle, win.PIPE_READMODE_MESSAGE, None, None)
            _check_editor(handle, int(editor_pid))
            if not pipe.poll(15):
                return 1
            req = json.loads(pipe.recv_bytes(65536))
            if not isinstance(req, dict) or req.get("nonce") != nonce:
                return 1
            try:
                with _hold_directories(req):
                    _confirm_source_request(req)
                    result = helper_handle(req)
            except Exception as exc:
                result = {"ok": False, "nonce": nonce, "error": str(exc)}
            pipe.send_bytes(json.dumps(result).encode())
            return 0 if result.get("ok") else 1
    except (OSError, EOFError, ValueError) as exc:
        if sys.stderr:
            print(f"UAC communication failed: {exc}", file=sys.stderr)
        return 1


def _exchange(pipe, process, request, timeout):
    import _winapi as win
    from ctypes import wintypes as w
    kernel = _win_api()["kernel32"]
    kernel.GetProcessId.argtypes = [w.HANDLE]
    kernel.GetProcessId.restype = w.DWORD
    pending = win.ConnectNamedPipe(pipe.fileno(), overlapped=True)
    try:
        if win.WaitForMultipleObjects([pending.event, process], False, 30000) != win.WAIT_OBJECT_0:
            raise TimeoutError("Helper did not connect")
    finally:
        pending.cancel()
        _, error = pending.GetOverlappedResult(True)
    if error or _peer_pid(pipe.fileno(), False) != kernel.GetProcessId(process):
        raise PermissionError("Unexpected helper process")
    pipe.send_bytes(json.dumps(request).encode())
    if not pipe.poll(timeout):
        raise TimeoutError("Elevated helper timed out")
    result = json.loads(pipe.recv_bytes(65536))
    if not isinstance(result, dict) or result.get("nonce") != request["nonce"]:
        raise ValueError("Invalid helper response")
    return result


def _shell_execute(exe, params, workdir, timeout, pipe, request):
    """Run exe through UAC and wait.  Returns a small status dict."""
    if not IS_WINDOWS:
        return {"launched": False, "error": "Windows only"}
    api = _win_api()
    info = api["SHELLEXECUTEINFOW"]()
    info.cbSize = ctypes.sizeof(info)
    info.fMask = SEE_MASK_NOCLOSEPROCESS | SEE_MASK_FLAG_NO_UI | SEE_MASK_NOASYNC
    info.lpVerb = "runas"
    info.lpFile = exe
    info.lpParameters = subprocess.list2cmdline(params)
    info.lpDirectory = workdir
    info.nShow = SW_HIDE
    com_ready = False
    ole32 = None
    try:
        from ctypes import wintypes
        ole32 = ctypes.WinDLL("ole32", use_last_error=True)
        ole32.CoInitializeEx.argtypes = [ctypes.c_void_p, wintypes.DWORD]
        ole32.CoInitializeEx.restype = ctypes.c_long
        ole32.CoUninitialize.argtypes = []
        ole32.CoUninitialize.restype = None
        com_ready = ole32.CoInitializeEx(None, 0x2) in (0, 1)  # S_OK / S_FALSE
    except Exception:
        com_ready = False
    try:
        ok = api["shell32"].ShellExecuteExW(ctypes.byref(info))
        # COM cleanup can overwrite ctypes' saved Windows error.
        err = 0 if ok else ctypes.get_last_error()
    finally:
        if com_ready and ole32 is not None:
            ole32.CoUninitialize()
    if not ok:
        return {"launched": False, "cancelled": err == ERROR_CANCELLED,
                "error": error_text(err) if err else "UAC launch failed",
                "winerror": err}
    handle = info.hProcess
    if not handle:
        return {"ok": False, "error": "Missing helper process handle"}
    try:
        return _exchange(pipe, handle, request, timeout)
    finally:
        api["kernel32"].CloseHandle(handle)


def elevate(request, argv_prefix, timeout=300):
    if not IS_WINDOWS or not argv_prefix:
        raise RuntimeError("Missing Windows editor command")
    import _winapi as win
    from multiprocessing.connection import PipeConnection
    nonce = secrets.token_hex(16)
    handle = win.CreateNamedPipe(
        _pipe_name(nonce),
        win.PIPE_ACCESS_DUPLEX | win.FILE_FLAG_OVERLAPPED | win.FILE_FLAG_FIRST_PIPE_INSTANCE,
        win.PIPE_TYPE_MESSAGE | win.PIPE_READMODE_MESSAGE | 0x8,  # PIPE_REJECT_REMOTE_CLIENTS
        1, 65536, 65536, 0, win.NULL)
    with PipeConnection(handle) as pipe:
        exe = argv_prefix[0]
        params = list(argv_prefix[1:]) + ["--elevated-helper", nonce, str(os.getpid())]
        return _shell_execute(exe, params, os.path.dirname(exe), timeout, pipe, dict(request, nonce=nonce))
