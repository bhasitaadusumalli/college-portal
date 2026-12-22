"""Run the portal online, for example on PythonAnywhere (see "Put it online" in README.md).

The host's WSGI file only needs these two lines, with your own username:

    import sys; sys.path.insert(0, "/home/USERNAME/college-portal")
    from hosted import application

Only use this behind a host's front server: it trusts the visitor address that server passes on.
"""
import os
import sys
from pathlib import Path

HOME = Path(__file__).resolve().parent
if str(HOME) not in sys.path:
    sys.path.insert(0, str(HOME))
os.environ.setdefault("HTTPS", "1")  # sign-in cookies only travel over https
os.environ.setdefault("PORTAL_HOSTED", "1")  # no background threads: email goes out after each page

from portal import create_app  # noqa: E402


def _real_address(wsgi_app):
    """Every visit arrives from the host's front server, so take the visitor's own address from it.

    Sign-in limits count wrong passwords per address; without this, everyone would share one.
    """
    def middleware(environ, start_response):
        real = environ.get("HTTP_X_REAL_IP", "").strip()
        if real:
            environ["REMOTE_ADDR"] = real
        return wsgi_app(environ, start_response)
    return middleware


application = create_app(Path(os.environ.get("PORTAL_DATA") or HOME / "data"))
application.wsgi_app = _real_address(application.wsgi_app)
