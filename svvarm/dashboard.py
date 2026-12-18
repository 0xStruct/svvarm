"""Read-only localhost viewer. No uploads, external assets or inference endpoint."""

import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.parse import parse_qs, urlparse

from .connect import configs
from .memory import Memory
from .replay import replay, reports

WEB = Path(__file__).parent / "web"
ASSETS = {
    "/": ("index.html", "text/html"),
    "/app.js": ("app.js", "text/javascript"),
    "/app.css": ("app.css", "text/css"),
}


def handler(store, synthetic):
    class Viewer(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_GET(self):
            if self.headers.get(
                "Host"
            ) != f"127.0.0.1:{self.server.server_port}" or self.headers.get(
                "Sec-Fetch-Site", "none"
            ) not in ("none", "same-origin"):
                return self.send_error(403)
            url = urlparse(self.path)
            if url.path in ASSETS:
                file, mime = ASSETS[url.path]
                data = (WEB / file).read_bytes()
            else:
                mime = "application/json"
                if url.path == "/state":
                    state = store.snapshot()
                    for a in state["alerts"]:
                        a["records"] = [store.event(i) for i in a["refs"]]
                    obj = dict(
                        **state,
                        synthetic=synthetic,
                        agents=sorted(
                            {r["agent"] for r in state["events"]}
                            | {
                                e["agent"]
                                for a in state["alerts"]
                                for e in a["records"]
                            }
                        ),
                    )
                    if synthetic:
                        from .synthetic import AGENTS

                        obj["agents"] = AGENTS
                elif url.path == "/benchmark":
                    obj = reports()
                elif url.path == "/config":
                    obj = configs(Path.cwd())
                elif url.path == "/search":
                    q = parse_qs(url.query).get("q", [""])[0][:200]
                    obj = store.search(q, limit=60, include_closed=True)
                else:
                    return self.send_error(404)
                data = json.dumps(obj).encode()
            self.send_response(200)
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Type", mime + "; charset=utf-8")
            self.send_header("Content-Length", str(len(data)))
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header(
                "Content-Security-Policy",
                "default-src 'self'; style-src 'self' 'unsafe-inline'; frame-ancestors 'none'; object-src 'none'; base-uri 'none'",
            )
            self.end_headers()
            self.wfile.write(data)

    return Viewer


def run(port, db):
    with TemporaryDirectory() as tmp:
        if db is None:
            file = Path(tmp) / "replay.sqlite"
            replay(file, True)
        else:
            file = db
        server = ThreadingHTTPServer(
            ("127.0.0.1", port), handler(Memory(file), db is None)
        )
        print(f"http://127.0.0.1:{server.server_port}", flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
        finally:
            server.server_close()
