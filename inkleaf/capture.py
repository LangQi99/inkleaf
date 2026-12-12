"""Read locally confirmed Pencil lines, retaining the unmodified source file."""

import json
from pathlib import Path

import numpy as np

from .assets import ROOT
from .geometry import normalize


def read_capture(path):
    return decode_capture(json.loads(Path(path).read_text()))


def decode_capture(doc):
    if doc.get("version") != 1 or not doc["lines"]:
        raise ValueError("需要墨页采集文件")
    records = []
    for line in doc["lines"]:
        groups = [[] for _ in line["text"]]
        for stroke, i in zip(line["strokes"], line["owners"], strict=True):
            if type(i) is not int or not 0 <= i < len(groups):
                raise ValueError("笔画归属无效")
            if len(stroke) < 2 or stroke[0]["state"] != "down" or stroke[-1]["state"] != "up":
                raise ValueError("原始笔画缺少落笔或抬笔")
            points = np.array([[p["x"], p["y"], p["pressure"], p["t"]] for p in stroke], float)
            if not np.isfinite(points).all() or (np.diff(points[:, 3]) < 0).any():
                raise ValueError("无效采样点")
            if not np.all((0 <= points[:, 2]) & (points[:, 2] <= 1)):
                raise ValueError("压力值超出范围")
            points[-1, 2] = points[-2, 2]
            points = points[np.r_[True, np.any(np.diff(points[:, :2], axis=0) != 0, axis=1)]]
            if len(points) > 1:
                groups[i].append(points[:, :3])
        for char, paths in zip(line["text"], groups, strict=True):
            if not paths or np.ptp(np.concatenate(paths)[:, :2], axis=0).max() < 2:
                raise ValueError(f"「{char}」缺少有效笔画")
            records.append((char, normalize(paths)))
    return records


def save_form(path):
    web = ROOT / "inkleaf" / "web"
    html = (web / "capture.html").read_text()
    html = html.replace(
        '<link rel="stylesheet" href="/style.css">',
        "<style>" + (web / "style.css").read_text() + "</style>",
    )
    html = html.replace('<script src="/capture.js" defer></script>', "")
    html = html.replace(
        "</body>", "<script>" + (web / "capture.js").read_text() + "</script></body>"
    )
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(html)


if __name__ == "__main__":
    save_form(ROOT / "output" / "capture.html")
