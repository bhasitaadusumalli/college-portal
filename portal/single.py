"""Make sure only one copy of the portal uses a data folder at a time.

Two copies would both send the waiting emails, so people would get them twice.
"""
import os
import socket
from pathlib import Path


def claim(folder):
    """Return an open lock file, or None when another copy is already using the folder.

    Keep the result for as long as the portal runs. Windows and Linux free the lock by
    themselves when the program ends, even after a crash.
    """
    Path(folder).mkdir(parents=True, exist_ok=True)
    handle = open(Path(folder) / "running.lock", "a+")
    try:
        if os.name == "nt":
            import msvcrt
            handle.seek(0)
            msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        handle.close()
        return None
    return handle


def port_busy(port):
    """Windows lets two programs open the same port, so look before using it."""
    with socket.socket() as probe:
        probe.settimeout(1)
        return probe.connect_ex(("127.0.0.1", port)) == 0


def save_port(folder, port):
    (Path(folder) / "port.txt").write_text(str(port))


def running_port(folder):
    try:
        return int((Path(folder) / "port.txt").read_text())
    except (OSError, ValueError):
        return 5000
