"""The portal as a Windows app: runs the website and shows it in its own window.

install_app.bat puts an icon for it on the desktop. It uses the same `data` folder as run.py.

Started with --phone ("College Portal for phones" on the desktop), phones on the same Wi-Fi
can open it too, at the address it shows when it starts.
"""
import ctypes
import os
import socket
import subprocess
import sys
import threading
import time
import traceback
import webbrowser
from pathlib import Path

from waitress import create_server

from portal import create_app, mailer, single

TITLE = "College Portal"
HOME = Path(__file__).resolve().parent
DATA = Path(os.environ.get("PORTAL_DATA") or HOME / "data")


def tell(text, error=False):
    ctypes.windll.user32.MessageBoxW(None, text, TITLE, 0x10 if error else 0x40)


def browser():
    """Edge comes with Windows; Chrome works the same way."""
    roots = [os.environ.get(k) for k in ("ProgramFiles(x86)", "ProgramFiles", "LocalAppData")]
    for part in (r"Microsoft\Edge\Application\msedge.exe", r"Google\Chrome\Application\chrome.exe"):
        for root in filter(None, roots):
            if (Path(root) / part).exists():
                return str(Path(root) / part)
    return None


def show(port):
    """Open the portal window and wait until it is closed. Returns False if it can't be followed."""
    url, program = f"http://localhost:{port}", browser()
    if not program:
        webbrowser.open(url)
        return False
    started = time.monotonic()
    subprocess.run([program, f"--app={url}", f"--user-data-dir={DATA / 'window'}", "--no-first-run",
                    "--no-default-browser-check", "--disable-background-mode", "--window-size=1280,860"], check=False)
    return time.monotonic() - started > 5  # a quick exit means an open window took over


def wifi_address():
    """This computer's address on the Wi-Fi. Nothing is sent: it only asks Windows which way it would go."""
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe:
            probe.connect(("8.8.8.8", 80))
            return probe.getsockname()[0]
    except OSError:
        return None


def serve(phones):
    app = create_app(DATA)
    if phones:
        if single.port_busy(5000):
            raise Busy()
        wanted = 5000  # phones remember the address, so it must not change
    else:
        wanted = 0 if single.port_busy(5000) else 5000  # 0 lets Windows pick a free one
    server = create_server(app, host="0.0.0.0" if phones else "127.0.0.1", port=wanted, threads=8)
    port = int(server.effective_port)
    single.save_port(DATA, port)
    (DATA / "phones.txt").write_text("1" if phones else "0")
    threading.Thread(target=server.run, daemon=True).start()
    mailer.start(app)
    return port


class Busy(Exception):
    pass


def tell_later(text):
    """Show a message without stopping the portal window from opening."""
    threading.Thread(target=tell, args=(text,), daemon=True).start()


def main():
    phones = "--phone" in sys.argv[1:]
    lock = single.claim(DATA)
    if not lock:
        try:
            open_for_phones = (DATA / "phones.txt").read_text() == "1"
        except OSError:
            open_for_phones = False
        if phones and not open_for_phones:
            tell_later("The portal is already open for this computer only, so phones can't reach it.\n\n"
                       "Close the College Portal window, then open \"College Portal for phones\" again.")
        show(single.running_port(DATA))
        return
    try:
        port = serve(phones)
    except Busy:
        tell("Port 5000 is already in use, maybe by the portal started from VS Code.\n\n"
             "Stop it there (Ctrl+C), then open \"College Portal for phones\" again.", True)
        return
    if phones:
        where = wifi_address()
        tell_later(f"Phones on the same Wi-Fi can now open the portal.\n\nIn the College Portal phone app, enter:\n\n"
                   f"      {where}:{port}\n\n"
                   "Keep the College Portal window open while phones use it. Use this only on your own Wi-Fi "
                   "or hotspot, never on public Wi-Fi." if where else
                   "Phones can't find this computer because it isn't connected to Wi-Fi.")
    if not show(port):
        tell("The portal is running in your browser.\n\nChoose OK when you have finished, to stop it.")


if __name__ == "__main__":
    try:
        main()
    except PermissionError:
        tell(f"The app can't save its records in this folder:\n{HOME}\n\nMove it to another folder, such as Documents, "
             "and open it again.", True)
    except Exception:
        tell("The app could not start.\n\n" + traceback.format_exc()[-900:], True)
