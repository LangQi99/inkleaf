"""Serve the shared UI with local, explicitly saved pen samples enabled."""

import hashlib
import json
import re
import tempfile
import threading
from http.server import ThreadingHTTPServer
from pathlib import Path
from typing import ClassVar

from inkleaf.assets import ROOT
from inkleaf.capture import decode_capture
from inkleaf.layout import Settings
from inkleaf.server import ASSETS, WEB, Handler, encode

from . import LOCAL, arrange, llm
from .writer import Notebook, compose


class Editor(Handler):
    request_limits: ClassVar[dict[str, int]] = {
        **Handler.request_limits,
        "/add": 4_000_000,
        "/studio": 22_000_000,
        "/arrange": 3_000_000,
        "/llm/test": 24_000,
        "/llm/models": 24_000,
    }
    render_document = staticmethod(compose)

    def do_GET(self):
        if self.path in ("/", "/studio.css", "/studio.js", "/llm.js"):
            name, kind = {
                "/": ("studio.html", "text/html"),
                "/studio.css": ("studio.css", "text/css"),
                "/llm.js": ("llm.js", "text/javascript"),
                "/studio.js": ("studio.js", "text/javascript"),
            }[self.path]
            return self.respond(200, kind + "; charset=utf-8", (WEB / name).read_bytes())
        if self.path == "/capture":
            name, kind = ASSETS[self.path]
            html = (WEB / name).read_bytes().replace(b"<body>", b"<body data-notebook>", 1)
            return self.respond(200, kind, html)
        if self.path == "/example":
            return self.data(
                200, {"text": (ROOT / "examples" / "study.txt").read_text(encoding="utf8").strip()}
            )
        if self.path == "/formulas":
            text = (ROOT / "examples" / "formulas.txt").read_text(encoding="utf8").strip()
            return self.data(200, {"text": text})
        if self.path == "/notebook":
            return self.data(
                200,
                {
                    "app": "inkleaf-notebook",
                    "has_openai_key": llm.has_system_key(),
                    "letters": len(self.server.engine.pool),
                    "notation": len(self.server.engine.notation.pool),
                },
            )
        return super().do_GET()

    def submit(self, req):
        if not isinstance(req, dict):
            raise TypeError("无效的请求")
        if self.path in ("/arrange", "/llm/models", "/llm/test"):
            client = llm.Client.from_form(req.get("llm"), listing=self.path == "/llm/models")
            if self.path == "/llm/models":
                return {"models": client.models()}
            if self.path == "/llm/test":
                return client.test()
            return arrange.arrange(
                req.get("source", ""),
                req.get("instruction", ""),
                req.get("pages", 0),
                client=client,
            )
        if self.path == "/studio":
            text = req["text"]
            if not isinstance(text, str) or len(text) > 8000 or text.count("\n") > 600:
                raise ValueError("本次最多生成 8000 字、600 个换行，请分段书写或使用 AI 整理")
            opts = Settings(**req["options"])
            studio = {"marks": req.get("marks", []), "objects": req.get("objects", [])}
            with self.server.lock:
                pdf, images, meta = compose(self.server.engine, text, opts, studio=studio)
            return {"pdf": encode(pdf), "png": [encode(img) for img in images], "meta": meta}
        if self.path != "/add":
            return super().submit(req)
        lines = req["lines"]
        if len(lines) != 1 or not re.fullmatch(r"[一-鿿a-zA-Z0-9]{1,8}", lines[0]["text"]):
            raise ValueError("每行可补写一至八个汉字、英文字母或数字")
        items = decode_capture(req)
        raw = json.dumps(req, ensure_ascii=False, allow_nan=False).encode()
        engine = self.server.engine
        with self.server.lock:
            folder = engine.captures
            folder.mkdir(exist_ok=True, parents=True)
            target = folder / (hashlib.sha256(raw).hexdigest() + ".json")
            if not target.exists():
                with tempfile.NamedTemporaryFile(dir=folder, delete=False) as stream:
                    stream.write(raw)
                Path(stream.name).replace(target)
                engine.update_pen(items)
        return {"ok": True}


def make_server(port, directory=LOCAL, *, motion=True):
    engine = Notebook(directory, motion=motion)
    app = ThreadingHTTPServer(("127.0.0.1", port), Editor)
    app.lock = threading.Lock()
    app.engine = engine
    return app
