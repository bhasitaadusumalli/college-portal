"""Start the college portal.

By default only this computer can open it. To let other computers on the same
network use it, set HOST=0.0.0.0 before starting (see README).
"""
import os
from pathlib import Path

from waitress import create_server

from portal import create_app, mailer, single


if __name__ == "__main__":
    host = os.environ.get("HOST", "127.0.0.1")
    port = int(os.environ.get("PORT", "5000"))
    folder = Path(os.environ.get("PORTAL_DATA") or Path(__file__).resolve().parent / "data")
    print("Starting the college portal...", flush=True)
    lock = single.claim(folder)
    if not lock:
        print(f"The portal is already running. Open http://localhost:{single.running_port(folder)}")
    elif single.port_busy(port):
        print(f"Something is already running on port {port}, most likely the portal. Open http://localhost:{port}")
    else:
        app = create_app(folder)
        server = create_server(app, host=host, port=port, threads=8)
        single.save_port(folder, port)
        mailer.start(app)
        print(f"College portal is running. Open http://localhost:{port} in your browser.")
        print("Press Ctrl+C to stop.", flush=True)
        server.run()
