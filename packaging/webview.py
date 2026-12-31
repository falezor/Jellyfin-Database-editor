#!/usr/bin/env python3
"""Launch Jellyfin DB Editor in a native GTK/WebKit window.

The application itself is a local server with an HTML UI. This wrapper starts
that server and displays the UI without browser chrome. If WebKitGTK is not
available or fails to load the page, it falls back to the default browser.

Wrapper options: --browser, --no-window, --help. All other options are passed
through to jf_browser.py (--db, --host, --port, --no-browser, --jf-service,
--jf-port, --no-service-check).
"""
import atexit
import os
import re
import signal
import socket
import subprocess
import sys
import threading
import tempfile
import time
import urllib.request
import webbrowser

_HERE = os.path.dirname(os.path.abspath(__file__))
APP = os.path.join(_HERE, 'jf_browser.py')
if not os.path.exists(APP):
    # Running from the source tree: packaging/webview.py -> repo root.
    APP = os.path.join(os.path.dirname(_HERE), 'jf_browser.py')
SELFTEST = os.environ.get('JF_WEBVIEW_SELFTEST') == '1'
sys.path.insert(0, os.path.dirname(APP))
from jf_navigation import local_address, local_opener, allow_navigation
# Loopback probes must not go through a configured HTTP proxy.
_OPENER = local_opener()
LOGF = None

USAGE = """Jellyfin DB Editor - local viewer and cleaner for jellyfin.db

Usage: jellyfin-db-editor [options]

Window options (this launcher):
  --browser           open the default browser instead of a native window
  --no-window         server only: no window and no browser, print the URL
  -h, --help          show this help

Server options (passed through to jf_browser.py):
  --db PATH           database path (default: saved config or auto-detect)
  --host HOST         bind address (default: 127.0.0.1)
  --port PORT         port (default: automatic free port)
  --no-browser        run jf_browser.py directly, without this launcher
  --jf-service NAME   Jellyfin service, e.g. systemd:jellyfin or docker:name
  --jf-port PORT      Jellyfin HTTP port
  --no-service-check  do not block Upload while Jellyfin is running

The launcher log is written to ~/.cache/jellyfin-db-editor/webview.log
"""


def note(msg):
    print(msg, flush=True)
    if LOGF:
        LOGF.write(msg + '\n')
        LOGF.flush()


def log_path():
    cache = os.environ.get('XDG_CACHE_HOME') or os.path.join(os.path.expanduser('~'), '.cache')
    directory = os.path.join(cache, 'jellyfin-db-editor')
    try:
        os.makedirs(directory, exist_ok=True)
        return os.path.join(directory, 'webview.log')
    except OSError:
        return None


def diagnostics():
    return 'DISPLAY={d} WAYLAND_DISPLAY={w} XDG_SESSION_TYPE={t}'.format(
        d=os.environ.get('DISPLAY') or '-',
        w=os.environ.get('WAYLAND_DISPLAY') or '-',
        t=os.environ.get('XDG_SESSION_TYPE') or '-')


def free_port():
    sock = socket.socket()
    try:
        sock.bind(('127.0.0.1', 0))
        return sock.getsockname()[1]
    finally:
        sock.close()


def find_opt(args, name):
    for i, arg in enumerate(args):
        if arg == name and i + 1 < len(args):
            return args[i + 1]
        if arg.startswith(name + '='):
            return arg.split('=', 1)[1]
    return None


def start_server(core_args):
    env = dict(os.environ, PYTHONIOENCODING='utf-8', PYTHONUTF8='1', PYTHONUNBUFFERED='1')
    quit_dir = tempfile.TemporaryDirectory(prefix='jf-editor-')
    atexit.register(quit_dir.cleanup)
    env['JF_QUIT_FILE'] = os.path.join(quit_dir.name, 'quit')
    env['JF_URL_FILE'] = os.path.join(quit_dir.name, 'url')
    proc = subprocess.Popen([sys.executable, APP, '--no-browser'] + core_args,
                            stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                            text=True, encoding='utf-8', errors='replace',
                            bufsize=1, env=env)
    proc.quit_file = env['JF_QUIT_FILE']
    state = {'file': env['JF_URL_FILE'], 'tail': []}

    def pump():
        # Tee server output to stdout and the log; capture the real URL,
        # because jf_browser.py may fall back to port+1..port+9.
        for line in proc.stdout:
            sys.stdout.write(line)
            sys.stdout.flush()
            if LOGF:
                LOGF.write(line)
                LOGF.flush()
            state['tail'].append(line.rstrip('\n'))
            del state['tail'][:-40]

    threading.Thread(target=pump, daemon=True).start()
    return proc, state


def wait_server(proc, state, timeout=30):
    deadline = time.time() + timeout
    while time.time() < deadline:
        if proc.poll() is not None:
            return None
        # Only trust the URL announced by the server itself; probing the
        # expected port could hit an unrelated listener.
        try:
            with open(state['file'], encoding='ascii') as f:
                url = local_address(f.read(256))
        except (OSError, UnicodeError):
            url = None
        if url:
            try:
                with _OPENER.open(url, timeout=0.5) as response:
                    response.read(1)
                return url
            except Exception:
                pass
        time.sleep(0.2)
    return None


def stop_server(proc):
    if proc.poll() is not None:
        return
    try:
        with open(proc.quit_file, 'a'):
            pass
        proc.wait(timeout=5)
        return
    except (OSError, subprocess.TimeoutExpired):
        pass
    proc.terminate()
    try:
        proc.wait(timeout=5)
    except subprocess.TimeoutExpired:
        proc.kill()
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            pass


def run_browser(url, proc):
    try:
        opened = webbrowser.open(url)
    except Exception as exc:
        opened = False
        note(f'Could not open a browser: {exc}')
    if not opened:
        note('No browser opened automatically; open the URL manually.')
    print(f'Open: {url}', flush=True)
    print('Press Ctrl+C to stop the server.', flush=True)
    try:
        proc.wait()
    except KeyboardInterrupt:
        pass


def run_headless(url, proc):
    print(f'Open: {url}', flush=True)
    print('Server only (--no-window). Press Ctrl+C to stop.', flush=True)
    try:
        proc.wait()
    except KeyboardInterrupt:
        pass


def run_window(url, proc):
    """Show the native window. Return (status, detail): ok | fallback | fail."""
    os.environ.setdefault('WEBKIT_DISABLE_COMPOSITING_MODE', '1')
    try:
        import gi
        try:
            gi.require_version('WebKit2', '4.1')
        except ValueError:
            gi.require_version('WebKit2', '4.0')
        gi.require_version('Gtk', '3.0')
        from gi.repository import Gtk, WebKit2, GLib, Gdk
    except Exception as exc:
        if SELFTEST:
            print(f'WEBVIEW_IMPORT_FAILED: {exc}', flush=True)
        return 'fallback', f'WebKitGTK unavailable ({exc})'

    window = Gtk.Window(title='Jellyfin DB Editor')
    window.set_default_size(1280, 820)
    # Without a minimum size the WM lets the user shrink the window to a few
    # pixels, leaving no usable WebKit viewport.
    window.set_size_request(800, 600)
    window.set_icon_name('jellyfin-db-editor')
    try:
        window.set_wmclass('jellyfin-db-editor', 'jellyfin-db-editor')
    except Exception:
        pass
    web = WebKit2.WebView()

    def theme_background():
        # Match the GTK theme so the WebView does not flash white before HTML.
        try:
            color = window.get_style_context().get_background_color(Gtk.StateFlags.NORMAL)
            if color.alpha > 0:
                color.alpha = 1.0
                return color
        except Exception:
            pass
        try:
            dark = bool(Gtk.Settings.get_default().get_property('gtk-application-prefer-dark-theme'))
        except Exception:
            dark = False
        return Gdk.RGBA(0.12, 0.12, 0.12, 1.0) if dark else Gdk.RGBA(1.0, 1.0, 1.0, 1.0)

    background = theme_background()
    try:
        web.set_background_color(background)
    except Exception:
        pass
    dark = (0.299 * background.red + 0.587 * background.green + 0.114 * background.blue) < 0.5
    view_url = url
    if 'system_theme=' not in view_url:
        view_url += ('&' if '?' in view_url else '?') + 'system_theme=' + ('dark' if dark else 'light')

    state = {'stop': False, 'load_failed': None, 'server_died': False}

    def on_sig(*_):
        state['stop'] = True

    signal.signal(signal.SIGINT, on_sig)
    signal.signal(signal.SIGTERM, on_sig)
    if hasattr(signal, 'SIGBREAK'):
        signal.signal(signal.SIGBREAK, on_sig)

    def poll():
        # Python signal handlers only run when control returns to Python;
        # this GLib timeout gives them a chance while Gtk.main() blocks.
        if state['stop']:
            Gtk.main_quit()
            return False
        if proc.poll() is not None:
            state['server_died'] = True
            Gtk.main_quit()
            return False
        return True

    GLib.timeout_add(500, poll)

    def on_load_failed(_view, _event, uri, error):
        if uri.rstrip('/') == view_url.rstrip('/'):
            state['load_failed'] = f'{uri}: {error.message}'
            note(f'WEBVIEW_LOAD_FAILED: {state["load_failed"]}')
            Gtk.main_quit()
        return True

    def policy(_view, decision, kind):
        if kind not in (WebKit2.PolicyDecisionType.NAVIGATION_ACTION, WebKit2.PolicyDecisionType.NEW_WINDOW_ACTION):
            return False
        action = decision.get_navigation_action()
        uri = action.get_request().get_uri()
        if not allow_navigation(url, uri, action.is_user_gesture()):
            decision.ignore()
            return True
        return False

    web.connect('decide-policy', policy)
    web.connect('load-failed', on_load_failed)
    if SELFTEST:
        def loaded(_view, event):
            if event == WebKit2.LoadEvent.FINISHED:
                print('WEBVIEW_OK', flush=True)
                Gtk.main_quit()
        web.connect('load-changed', loaded)
    web.load_uri(view_url)
    window.add(web)
    window.connect('destroy', Gtk.main_quit)
    window.show_all()
    # Start maximized. The first call covers WMs that honour it right after
    # mapping; the idle repeat covers Wayland compositors and WMs that ignore
    # a maximize request made before the first map. With no WM (Xvfb) this is
    # a harmless no-op.
    window.maximize()
    GLib.idle_add(window.maximize)
    Gtk.main()
    if state['server_died']:
        return 'fail', 'the server exited while the window was open'
    if state['load_failed']:
        if SELFTEST:
            return 'fail', state['load_failed']
        return 'fallback', f'WebKit failed to load the page ({state["load_failed"]})'
    return 'ok', None


def main():
    global LOGF
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(errors='replace')
        except Exception:
            pass
    args = sys.argv[1:]
    if any(arg in ('-h', '--help') for arg in args):
        print(USAGE)
        return 0
    force_browser = '--browser' in args
    no_window = '--no-window' in args
    core_args = [arg for arg in args if arg not in ('--browser', '--no-window')]
    if '--no-browser' in core_args or find_opt(core_args, '--host') not in (None, '127.0.0.1'):
        os.execv(sys.executable, [sys.executable, APP] + core_args)

    port = find_opt(core_args, '--port')
    if port is None:
        port = str(free_port())
        core_args += ['--port', port]

    path = log_path()
    if path:
        try:
            if os.path.exists(path) and os.path.getsize(path) > 1000000:
                LOGF = open(path, 'w', encoding='utf-8')
            else:
                LOGF = open(path, 'a', encoding='utf-8')
        except OSError:
            LOGF = None
    note(f'--- launch {time.strftime("%Y-%m-%d %H:%M:%S")} ---')
    note(diagnostics())

    proc, state = start_server(core_args)
    atexit.register(stop_server, proc)
    url = wait_server(proc, state)
    if url is None:
        stop_server(proc)
        print('SERVER_FAILED', flush=True)
        for line in state['tail'][-20:]:
            print(line, flush=True)
        if path:
            print(f'Log: {path}', flush=True)
        return 1

    try:
        if no_window:
            run_headless(url, proc)
            return 0
        if force_browser:
            run_browser(url, proc)
            return 0
        if not (os.environ.get('DISPLAY') or os.environ.get('WAYLAND_DISPLAY')):
            if SELFTEST:
                print('WEBVIEW_NO_DISPLAY', flush=True)
                return 1
            note('No graphical session detected; opening the browser.')
            run_browser(url, proc)
            return 0
        status, detail = run_window(url, proc)
        if status == 'ok':
            return 0
        if SELFTEST:
            return 1
        note(f'{detail}; opening the browser.')
        run_browser(url, proc)
        return 0
    finally:
        stop_server(proc)
        if LOGF:
            LOGF.close()


if __name__ == '__main__':
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))
    if hasattr(signal, 'SIGBREAK'):
        signal.signal(signal.SIGBREAK, lambda *_: sys.exit(0))
    try:
        raise SystemExit(main())
    except KeyboardInterrupt:
        raise SystemExit(130)
