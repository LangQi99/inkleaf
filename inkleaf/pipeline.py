import json
from dataclasses import asdict
from pathlib import Path

from .layout import layout
from .render import render
from .vision import plan_layout, review


def compose(generator, text, settings, client=None):
    text = text.replace("\r\n", "\n").replace("\r", "\n").strip("\n").expandtabs(4)
    if not text.strip():
        raise ValueError("先写一段文字吧")
    glyphs, log = generator.generate(text, settings.seed, roughness=settings.roughness)
    if client is None:
        pages = layout(text, glyphs, generator.profile, settings)
    else:
        review(client, generator, glyphs, log)
        pages = plan_layout(client, text, glyphs, generator.profile, settings, log)
    pdf, images = render(pages, glyphs, settings)
    meta = {
        "text": text,
        "settings": asdict(settings),
        "dpi": settings.dpi,
        "coordinate_dpi": 200,
        "coordinates": "[x_px, y_px, estimated_pressure], top-left origin, before smoothing",
        "adapter_sha256": generator.profile["adapter_sha256"],
        "intensity": generator.intensity,
        "vision": client is not None,
        "review": log,
        "pages": pages,
    }
    return pdf, images, meta


def save(dest, result):
    pdf, images, meta = result
    dest = Path(dest)
    dest.mkdir(parents=True, exist_ok=True)
    (dest / "note.pdf").write_bytes(pdf)
    for i, png in enumerate(images, 1):
        (dest / f"page-{i:03d}.png").write_bytes(png)
    (dest / "strokes.json").write_text(json.dumps(meta, ensure_ascii=False, allow_nan=False) + "\n")
