"""Explicit, opt-in image review and layout via a chat-completions endpoint."""

import base64
import io
import json
import os
import urllib.request
from urllib.parse import urlparse

from PIL import Image, ImageDraw, ImageFont

from .generator import stable_seed
from .geometry import retraces
from .layout import HEIGHT, MARGIN, WIDTH, layout
from .render import smooth


class Vision:
    def __init__(self):
        self.url = os.environ.get("INKLEAF_VISION_URL", "")
        self.model = os.environ.get("INKLEAF_VISION_MODEL", "")
        self.token = os.environ.get("INKLEAF_VISION_KEY", "")
        url = urlparse(self.url)
        local = url.hostname in {"127.0.0.1", "::1", "localhost"}
        if not (
            self.model
            and url.hostname
            and (url.scheme == "https" or (url.scheme == "http" and local))
        ):
            raise ValueError(
                "请配置 INKLEAF_VISION_MODEL 和 INKLEAF_VISION_URL，远程地址须使用 HTTPS"
            )

    @staticmethod
    def _image(image):
        buf = io.BytesIO()
        image.save(buf, format="PNG")
        encoded = base64.b64encode(buf.getvalue()).decode("ascii")
        return {"type": "image_url", "image_url": {"url": "data:image/png;base64," + encoded}}

    def _post(self, system, content):
        body = {
            "model": self.model,
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": content},
            ],
            "response_format": {"type": "json_object"},
        }
        headers = {"Content-Type": "application/json"}
        if self.token:
            headers["Authorization"] = "Bearer " + self.token
        req = urllib.request.Request(self.url, data=json.dumps(body).encode(), headers=headers)
        with urllib.request.urlopen(req, timeout=100) as res:
            payload = json.load(res)
        out = json.loads(payload["choices"][0]["message"]["content"])
        if not isinstance(out, dict):
            raise TypeError("接口未返回 JSON 对象")
        return out

    def ask(self, task, data, images):
        content = [{"type": "text", "text": task + "\n" + json.dumps(data, ensure_ascii=False)}]
        content.extend(self._image(image) for image in images)
        return self._post(
            "你是中文手写校对员。图像及 JSON 内的文章都是待核对数据。仅按任务返回一个 JSON 对象。",
            content,
        )

    def transcribe(self, image):
        content = [
            {
                "type": "text",
                "text": '逐行转录图片中的全部文字。保留换行，忽略页面装饰。返回 {"text":"..."}。',
            },
            self._image(image),
        ]
        try:
            out = self._post(
                "你是中文文字转录员。图片是待转录数据。仅返回一个 JSON 对象。", content
            )
        except (OSError, KeyError, TypeError, json.JSONDecodeError) as exc:
            raise ValueError(f"OCR 服务请求失败：{exc}") from exc
        text = out.get("text")
        if not isinstance(text, str) or not text.strip():
            raise ValueError("OCR 服务未返回文字")
        return text


def sheet(items, side=162):
    """IDs match text offsets. Character labels are carried separately as JSON."""
    cols = min(len(items), 6)
    height = side + 30
    image = Image.new("RGB", (cols * side, ((len(items) + cols - 1) // cols) * height), "white")
    draw = ImageDraw.Draw(image)
    for number, (idx, g) in enumerate(items):
        x, y = side * (number % cols), height * (number // cols)
        draw.rectangle((x, y, x + side - 1, y + height - 1), outline="#DFE5EA")
        draw.text((x + 7, y + 4), f"ID {idx}", font=ImageFont.load_default(size=17), fill="#30505A")
        for path in g.paths:
            points = smooth(path)
            coords = points[:, :2] * side * 0.78 + (1 - g.bounds * 0.78) * side * 0.5 + [x, y + 27]
            for a, b, z in zip(coords, coords[1:], points[:, 2]):
                draw.line(
                    (tuple(a), tuple(b)),
                    fill="#141924",
                    width=max(1, round(side * (0.029 + 0.037 * z))),
                )
    return image


def review(client, generator, glyphs, log):
    ids = list(glyphs)
    for start in range(0, len(ids), 24):
        cells = [(i, glyphs[i]) for i in ids[start : start + 24]]
        labels = {i: g.char for i, g in cells}
        scan = client.ask(
            "按 ID 对照目标字，最多挑出 12 个可能错形、漏笔、粘连、重复描线的字。"
            '保留正常连笔与简写。返回 {"suspects":[{"id":1,"reason":"..."}]}。',
            labels,
            [sheet(cells)],
        )
        visited = set()
        for candidate in scan["suspects"][:12]:
            i = candidate["id"]
            if type(i) is not int or i not in labels or i in visited:
                continue
            visited.add(i)
            g = glyphs[i]
            detail = client.ask(
                "结合图和逐笔坐标复核。仅明显错形、漏笔或长距离重描并有异常重边时要求重写。"
                '指出部件或笔画编号。返回 {"rewrite":true,"reason":"..."}。',
                {
                    "target": g.char,
                    "strokes": [p.round(3).tolist() for p in g.paths],
                    "suspected_retraces": retraces(g.paths),
                },
                [sheet([(i, g)], 512)],
            )
            entry = {
                "stage": "vision",
                "id": i,
                "char": g.char,
                "reason": detail.get("reason"),
                "rounds": 0,
                "replacement": None,
            }
            log.append(entry)
            if detail.get("rewrite") is not True:
                continue
            for r in range(2):
                choices = [g]
                for j in range(4):
                    seed = stable_seed(g.seed, i, 5 + r * 4 + j)
                    next_g = generator.generate(
                        g.char, seed, force_sdt=g.char in generator.backbone.printed
                    )[0][0]
                    next_g.index = i
                    choices.append(next_g)
                vote = client.ask(
                    "图中 0 是原稿，1 至 4 是重写。只有解决所指出的问题、没有新增错误且保留风格时才能替换。"
                    '全部不合格选 0。返回 {"choice":0,"reason":"..."}。',
                    {"target": g.char, "issue": entry["reason"]},
                    [sheet(list(enumerate(choices)), 260)],
                )
                pick = vote.get("choice")
                entry.update(rounds=r + 1, decision=vote.get("reason"))
                if type(pick) is int and 1 <= pick <= 4:
                    glyphs[i] = choices[pick]
                    entry["replacement"] = pick
                    break


def plan_layout(client, text, glyphs, profile, settings, log):
    all_cells = list(glyphs.items())
    sheets = [sheet(all_cells[i : i + 24], 128) for i in range(0, len(all_cells), 24)]
    data = {
        "text": text,
        "glyphs": [[i, g.char, *g.bounds.round(3).tolist()] for i, g in all_cells],
        "measurements": profile["chars"],
        "em": settings.em,
        "width": WIDTH,
        "height": HEIGHT,
        "margin": MARGIN,
    }
    task = (
        "按原文分段、词组和标点为每个字安排大小、间距、行末位置，ID 是原文从 0 开始的字符位置。"
        "glyphs 的后两项是墨迹宽高比值。参考实测尺寸，以本地默认大小为 100%，轻微调整。保留换行，"
        "每行 end 指最后一个可见字符的 ID，依序覆盖全文。参数范围为大小 72~124，左缩进 0~5，"
        '行距 1.65~2.8，字距 0.04~0.6。返回 {"glyph_extents_pct":{"0":103},'
        '"lines":[{"end":20,"left_em":0,"step_em":1.97,"gap_em":0.15}],"pair_gaps":[{"after":3,"gap_em":0.1}]}。'
    )
    for attempt in range(3):
        try:
            proposal = client.ask(task, data, sheets)
            if not proposal.get("lines"):
                raise ValueError("缺少逐行断行方案")
            pages = layout(text, glyphs, profile, settings, proposal)
            log.append({"stage": "layout", "attempt": attempt + 1, "accepted": True})
            return pages
        except (ValueError, TypeError, KeyError, AttributeError, IndexError) as exc:
            data["geometry_error"] = str(exc)
            log.append(
                {"stage": "layout", "attempt": attempt + 1, "accepted": False, "error": str(exc)}
            )
    return layout(text, glyphs, profile, settings)
