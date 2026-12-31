"""Display the local editor in the macOS WebKit window."""
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import traceback

if not (Path(__file__).parent / 'jf_navigation.py').exists():
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import jf_navigation


def dialog(message, buttons):
    script = f'on run argv\n display dialog (item 1 of argv) with title "Jellyfin DB Editor" buttons {buttons}\nend run'
    return subprocess.run(["/usr/bin/osascript", "-e", script, message],
                          capture_output=True, text=True).stdout


def open_editor(url):
    import webview

    jf_navigation.mac_origin = url
    webview.settings["OPEN_EXTERNAL_LINKS_IN_BROWSER"] = False
    webview.settings["ALLOW_DOWNLOADS"] = True
    webview.create_window("Jellyfin DB Editor", url, width=1280, height=820,
                          min_size=(800, 600), confirm_close=False)
    webview.start(gui="cocoa", private_mode=False)


def wait_for_url(server, url_file):
    deadline = time.monotonic() + 60
    while time.monotonic() < deadline:
        if server.poll() is not None:
            raise RuntimeError("The local server stopped during startup.")
        if url_file.exists():
            url = jf_navigation.local_address(url_file.read_text())
            if url:
                return url
        time.sleep(0.1)
    raise TimeoutError("The local server did not start in time.")


def main():
    log_path = Path.home() / "Library/Logs/Jellyfin DB Editor/launcher.log"
    log_path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="jf-editor-") as folder, log_path.open("w") as log:
        url_file = Path(folder, "url")
        quit_file = Path(folder, "quit")
        env = dict(os.environ, JF_URL_FILE=str(url_file), JF_QUIT_FILE=str(quit_file))
        server = subprocess.Popen(
            [sys.executable, "-E", "-s", "-B", str(Path(__file__).with_name("jf_browser.py")),
             "--port", "0", "--no-browser"], env=env, stdout=log, stderr=subprocess.STDOUT)
        try:
            url = wait_for_url(server, url_file)
            try:
                open_editor(url)
            except Exception as error:
                traceback.print_exc(file=log)
                log.flush()
                choice = dialog(f"WebKit could not start. {error}\n\nLog: {log_path}",
                                '{"Quit", "Open in browser"}')
                if "Open in browser" in choice:
                    subprocess.run(["/usr/bin/open", url], check=True)
                    dialog("Keep this window open while using the editor.", '{"Quit editor"}')
        except Exception as error:
            traceback.print_exc(file=log)
            dialog(f"{error}\n\nLog: {log_path}", '{"Quit"}')
        finally:
            quit_file.touch()
            try:
                server.wait(timeout=10)
            except subprocess.TimeoutExpired:
                server.terminate()
                server.wait()


if __name__ == "__main__":
    main()
