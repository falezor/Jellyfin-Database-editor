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
import json
import os
import re
import secrets
import shutil
import sqlite3
import subprocess
import tempfile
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
    raw = os.path.expandvars(path.strip())
    if not os.path.isabs(raw):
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
    return p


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
        if "jellyfin" in text:
            return True
    except OSError:
        pass
    # The standard installer uses JellyfinServer; keep working even if the
    # service registry entry cannot be read by this process.
    return name.lower() in ("jellyfinserver", "jellyfin")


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
    source = sqlite3.connect(src)
    try:
        source.execute("PRAGMA query_only=ON")
        target = sqlite3.connect(dst)
        try:
            source.backup(target, pages=2048)
        finally:
            target.close()
    finally:
        source.close()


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
    tmp = dst + ".jfb-tmp-" + secrets.token_hex(4)
    try:
        shutil.copy2(src, tmp)
        with open(tmp, "rb+") as f:
            f.flush()
            os.fsync(f.fileno())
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
        if not (name.startswith(prefix) and name.endswith(".bak")):
            continue
        path = os.path.join(folder, name)
        try:
            if os.path.isfile(path):
                files.append((os.path.getmtime(path), path))
        except OSError:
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
            _install_file(src, dst)
        else:
            shutil.copy2(src, dst)
        result.update(ok=True)
        return result
    if op == "prune_baks":
        db = local_path(req.get("db"), (".db",))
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
        path = local_path(req.get("path"), (".bak", ".db-wal", ".db-shm", ".jfb-tmp"))
        try:
            os.remove(path)
        except FileNotFoundError:
            pass
        result.update(ok=True)
        return result
    raise ValueError("unknown operation")


def run_helper(request_path, result_path):
    """Entry point for the elevated process.  Always writes a result file."""
    nonce = ""
    result = {"ok": False}
    try:
        with open(request_path, encoding="utf-8") as f:
            req = json.load(f)
        if isinstance(req, dict):
            nonce = str(req.get("nonce") or "")
        result = helper_handle(req)
    except Exception as exc:
        result = {"ok": False, "nonce": nonce, "error": str(exc)}
    try:
        tmp = result_path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(result, f, ensure_ascii=False, indent=1)
        _copy_security(request_path, tmp)
        os.replace(tmp, result_path)
    except OSError:
        return 1
    return 0 if result.get("ok") else 1


def elevation_dir():
    """Prefer ProgramData so an over-the-shoulder admin can read the request."""
    candidates = []
    program_data = os.environ.get("ProgramData") or r"C:\ProgramData"
    candidates.append(os.path.join(program_data, "JellyfinDBEditor", "elevated"))
    local = os.environ.get("LOCALAPPDATA")
    if local:
        candidates.append(os.path.join(local, "JellyfinDBEditor", "elevated"))
    candidates.append(os.path.join(tempfile.gettempdir(), "JellyfinDBEditor-elevated"))
    for folder in candidates:
        try:
            os.makedirs(folder, exist_ok=True)
            test = os.path.join(folder, ".write-test")
            with open(test, "w", encoding="utf-8") as f:
                f.write("ok")
            os.remove(test)
            return folder
        except OSError:
            continue
    raise RuntimeError("no writable elevation directory")


def _shell_execute(exe, params, workdir, timeout):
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
    finally:
        if com_ready and ole32 is not None:
            ole32.CoUninitialize()
    if not ok:
        err = ctypes.get_last_error()
        return {"launched": False, "cancelled": err == ERROR_CANCELLED,
                "error": error_text(err) if err else "UAC launch failed",
                "winerror": err}
    handle = info.hProcess
    if not handle:
        return {"launched": True, "exit_code": 0}
    try:
        wait = api["kernel32"].WaitForSingleObject(handle, int(timeout * 1000))
        if wait == 0x00000102:  # WAIT_TIMEOUT
            return {"launched": True, "timed_out": True,
                    "error": "elevated helper timed out"}
        if wait == 0xFFFFFFFF:  # WAIT_FAILED
            return {"launched": True, "error": error_text(ctypes.get_last_error())}
        code = ctypes.c_ulong(0)
        if not api["kernel32"].GetExitCodeProcess(handle, ctypes.byref(code)):
            return {"launched": True, "timed_out": False,
                    "error": error_text(ctypes.get_last_error())}
        return {"launched": True, "exit_code": int(code.value)}
    finally:
        api["kernel32"].CloseHandle(handle)


def elevate(request, argv_prefix, timeout=300):
    """Run one helper request through UAC.

    `argv_prefix` is the command that starts this application, e.g.
    [python.exe, jf_browser.py] in development or [app.exe] when frozen.
    """
    if not IS_WINDOWS:
        raise RuntimeError("Windows only")
    if not argv_prefix:
        raise ValueError("empty application command")
    nonce = secrets.token_hex(16)
    req = dict(request)
    req["nonce"] = nonce
    base = elevation_dir()
    os.makedirs(base, exist_ok=True)
    folder = tempfile.mkdtemp(prefix="jf-elev-", dir=base)
    request_path = os.path.join(folder, "request.json")
    result_path = os.path.join(folder, "result.json")
    try:
        with open(request_path, "w", encoding="utf-8") as f:
            json.dump(req, f, ensure_ascii=False)
        exe = argv_prefix[0]
        params = list(argv_prefix[1:]) + ["--elevated-helper", request_path, result_path]
        run = _shell_execute(exe, params, folder, timeout)
        try:
            with open(result_path, encoding="utf-8") as f:
                result = json.load(f)
        except (OSError, ValueError):
            result = {"ok": False, "nonce": nonce,
                      "error": run.get("error") or "elevated helper produced no result"}
        if not isinstance(result, dict):
            result = {"ok": False, "nonce": nonce, "error": "invalid helper response"}
        if result.get("nonce") != nonce:
            result = {"ok": False, "nonce": nonce, "error": "invalid helper response"}
        result.update({k: v for k, v in run.items() if k not in result})
        return result
    finally:
        shutil.rmtree(folder, ignore_errors=True)
