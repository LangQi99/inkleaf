"""Loopback-only editor. No document uploads or persistent output directory."""

import base64
import json
import threading
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import ClassVar

from .assets import ROOT
from .generator import Generator
from .ingest import MAX_BYTES, extract
from .layout import Settings
from .pipeline import compose

WEB = ROOT / "inkleaf" / "web"
ASSETS = {
    "/": ("index.html", "text/html; charset=utf-8"),
    "/style.css": ("style.css", "text/css"),
    "/app.js": ("app.js", "text/javascript"),
    "/capture": ("capture.html", "text/html; charset=utf-8"),
    "/capture.js": ("capture.js", "text/javascript"),
}
EXAMPLES = {"bands", "crystal"}


def encode(buf):
    return base64.b64encode(buf).decode("ascii")


class Handler(BaseHTTPRequestHandler):
    request_limits: ClassVar[dict[str, int]] = {
        "/write": 64000,
        "/import": 28_000_000,
    }
    render_document = staticmethod(compose)

    def respond(self, status, ctype, body):
        self.send_response(status)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header(
            "Content-Security-Policy",
            "default-src 'self'; img-src 'self' blob: data:; "
            "style-src 'self' 'unsafe-inline'; object-src 'none'; frame-ancestors 'none'",
        )
        self.end_headers()
        self.wfile.write(body)

    def data(self, status, obj):
        self.respond(status, "application/json", json.dumps(obj, ensure_ascii=False).encode())

    def do_GET(self):
        if self.path in ASSETS:
            name, kind = ASSETS[self.path]
            self.respond(200, kind, (WEB / name).read_bytes())
        elif self.path == "/samples":
            self.data(
                200, {k: (ROOT / "examples" / f"{k}.txt").read_text().strip() for k in EXAMPLES}
            )
        else:
            self.data(404, {})

    def do_POST(self):
        port = self.server.server_port
        origins = [f"http://{host}:{port}" for host in ("127.0.0.1", "localhost")]
        if self.path not in self.request_limits or self.headers.get("Origin") not in origins:
            return self.data(403, {"error": "请从本机编辑页生成"})
        try:
            length = int(self.headers.get("Content-Length", 0))
            if (
                not 0 < length <= self.request_limits[self.path]
                or self.headers.get_content_type() != "application/json"
            ):
                raise ValueError("无效的正文请求")
            req = json.loads(self.rfile.read(length))
            self.data(200, self.submit(req))
        except (ValueError, TypeError, KeyError, IndexError, OverflowError) as exc:
            self.data(400, {"error": str(exc)})
        except (BrokenPipeError, ConnectionResetError):
            pass
        except Exception:
            self.data(500, {"error": "生成失败，请查看本机终端。"})
            raise

    def submit(self, req):
        if self.path == "/import":
            name, encoded = req.get("name"), req.get("data")
            if not isinstance(name, str) or not isinstance(encoded, str):
                raise ValueError("无效的文件请求")
            try:
                data = base64.b64decode(encoded, validate=True)
            except ValueError as exc:
                raise ValueError("文件内容损坏") from exc
            if len(data) > MAX_BYTES:
                raise ValueError(f"文件超过 {MAX_BYTES // 1024 // 1024} MB")
            with self.server.lock:
                return {"text": extract(name, data)}
        text = req["text"]
        if not isinstance(text, str) or len(text) > 2000 or text.count("\n") > 240:
            raise ValueError("编辑器一次支持 2000 字、240 个换行，可用命令行处理更长的文章。")
        opts = Settings(**req["options"])
        # PDFium must not render multiple documents concurrently.
        with self.server.lock:
            pdf, images, meta = self.render_document(self.server.engine, text, opts)
        return {"pdf": encode(pdf), "png": [encode(img) for img in images], "meta": meta}


def run(port, open_page, model_dir):
    with ThreadingHTTPServer(("127.0.0.1", port), Handler) as http:
        http.engine = Generator(model_dir)
        http.lock = threading.Lock()
        address = f"http://127.0.0.1:{http.server_port}"
        print(f"墨页已就绪  {address}", flush=True)
        if open_page:
            webbrowser.open(address)
        try:
            http.serve_forever()
        except KeyboardInterrupt:
            pass
