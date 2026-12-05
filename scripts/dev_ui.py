"""Local stand-in for the `ui` nginx container, for development without Docker.

    .venv\\Scripts\\python.exe scripts\\dev_ui.py          -> http://localhost:3000

It does the same two things as ui/nginx.conf: serves ui/public/ and forwards /api/* to the API on
http://127.0.0.1:8000 (start that with uvicorn first). Standard library only. Not for production:
it reads whole requests into memory and has no TLS.
"""
import http.server
import mimetypes
import sys
import urllib.error
import urllib.request
from pathlib import Path

UI_DIR = Path(__file__).resolve().parent.parent / "ui" / "public"
API = "http://127.0.0.1:8000"
PORT = int(sys.argv[1]) if len(sys.argv) > 1 else 3000

# Windows can map .js to text/plain in the registry; browsers refuse ES modules served like that.
mimetypes.add_type("text/javascript", ".js")
mimetypes.add_type("text/css", ".css")

CSP = ("default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; connect-src 'self'; "
       "object-src 'none'; base-uri 'none'; form-action 'self'; frame-ancestors 'none'")
HOP_BY_HOP = {"connection", "keep-alive", "transfer-encoding", "te", "trailer", "upgrade", "proxy-authorization",
              "proxy-authenticate", "host", "content-length"}


class Handler(http.server.SimpleHTTPRequestHandler):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=str(UI_DIR), **kwargs)

    def end_headers(self):
        if not self.path.startswith("/api/"):
            self.send_header("Content-Security-Policy", CSP)
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Cache-Control", "no-cache")
        super().end_headers()

    # ---- /api/* -> the FastAPI service
    def _proxy(self):
        length = int(self.headers.get("Content-Length") or 0)
        body = self.rfile.read(length) if length else None
        headers = {k: v for k, v in self.headers.items() if k.lower() not in HOP_BY_HOP}
        request = urllib.request.Request(API + self.path[len("/api"):], data=body, headers=headers, method=self.command)
        try:
            response = urllib.request.urlopen(request, timeout=300)
        except urllib.error.HTTPError as err:  # 4xx/5xx still carry a useful body
            response = err
        except urllib.error.URLError as err:
            self.send_error(502, f"API not reachable at {API}: {err.reason}")
            return
        data = response.read()
        self.send_response(response.status)
        for key, value in response.headers.items():
            if key.lower() not in HOP_BY_HOP:
                self.send_header(key, value)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        self._proxy() if self.path.startswith("/api/") else super().do_GET()

    def do_POST(self):
        self._proxy() if self.path.startswith("/api/") else self.send_error(405)

    def do_DELETE(self):
        self._proxy() if self.path.startswith("/api/") else self.send_error(405)


if __name__ == "__main__":
    server = http.server.ThreadingHTTPServer(("127.0.0.1", PORT), Handler)
    print(f"UI on http://localhost:{PORT}  (API expected at {API})")
    server.serve_forever()
