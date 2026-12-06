"""The window's page in the default browser, for systems without pywebview (or `obdmind ui --browser`).

A small server on 127.0.0.1, on a random port, serves the page and answers its calls
(POST /api/<method>). Only that page can call it:
- every call carries a random token that is only in the page's address and the page itself;
- the Host header must be 127.0.0.1:<port> (stops DNS rebinding), and a call from another web page
  is refused by its Origin header.
Only the methods in METHODS can be called.
"""
from __future__ import annotations

import http.server
import json
import secrets
import webbrowser
from typing import Any, Optional, Tuple

from . import METHODS, PAGE, Api


def make_server(api: Api, port: int = 0) -> Tuple[http.server.ThreadingHTTPServer, str]:
    token = secrets.token_urlsafe(24)
    page = PAGE.read_text(encoding="utf-8").replace("__OBDMIND_TOKEN__", token)

    class Handler(http.server.BaseHTTPRequestHandler):
        server_version = "obdmind"

        def log_message(self, *args: Any) -> None:      # quiet
            pass

        def _own(self) -> str:
            return f"127.0.0.1:{self.server.server_address[1]}"

        def _reply(self, code: int, body: bytes, kind: str = "application/json") -> None:
            self.send_response(code)
            self.send_header("Content-Type", kind)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.end_headers()
            self.wfile.write(body)

        def _host_ok(self) -> bool:
            return self.headers.get("Host") == self._own()

        def do_GET(self) -> None:
            if not self._host_ok():
                return self._reply(403, b"{}")
            if self.path == f"/?t={token}":
                return self._reply(200, page.encode("utf-8"), "text/html; charset=utf-8")
            self._reply(404, b"{}")

        def do_POST(self) -> None:
            n = min(int(self.headers.get("Content-Length") or 0), 1 << 20)
            body = self.rfile.read(n)                    # read before any answer, refused or not
            origin: Optional[str] = self.headers.get("Origin")
            if (not self._host_ok() or self.headers.get("X-OBDMind-Token") != token
                    or (origin is not None and origin != f"http://{self._own()}")):
                return self._reply(403, b'{"ok": false, "error": "refused"}')
            name = self.path.removeprefix("/api/")
            if name not in METHODS:
                return self._reply(404, b'{"ok": false, "error": "no such call"}')
            try:
                args = json.loads(body or b"{}").get("args") or []
                result = getattr(api, name)(*args)
            except Exception as e:
                result = {"ok": False, "error": str(e)}
            self._reply(200, json.dumps(result, default=str).encode("utf-8"))

    server = http.server.ThreadingHTTPServer(("127.0.0.1", port), Handler)
    server.daemon_threads = True
    return server, f"http://127.0.0.1:{server.server_address[1]}/?t={token}"


def serve(api: Api, open_browser: bool = True) -> int:
    server, url = make_server(api)
    print(f"OBDMind is open in your browser: {url}\nKeep this window open while you use it; "
          "press Ctrl+C here to stop.")
    if open_browser:
        webbrowser.open(url)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
        api.close()
    return 0
