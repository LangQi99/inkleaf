"""Extract editable text from plain text, Word, PDF and image input."""

import codecs
import io
import re
from functools import lru_cache
from pathlib import Path
from statistics import median

import numpy as np
from PIL import Image, ImageSequence

from .office import office

MAX_BYTES = 20 * 1024 * 1024
MAX_CHARS = 200_000
MAX_OCR_PAGES = 60
TEXT = {".txt", ".text", ".md"}
WORD = {".docx", ".pptx"}
PDF = {".pdf"}
IMAGE = {".png", ".jpg", ".jpeg", ".webp", ".bmp", ".tif", ".tiff"}
DOC = {".doc"}
OCR_HELP = (
    "图片或扫描版 PDF 需要 OCR：请安装 rapidocr-onnxruntime"
    "（uv pip install rapidocr-onnxruntime），"
    "或配置 INKLEAF_VISION_* 后在命令行加 --vision"
)


def read_document(path, client=None):
    path = Path(path)
    suffix = path.suffix.lower()
    if suffix in DOC:
        raise ValueError("不支持旧版 .doc，请用 Word 另存为 .docx")
    try:
        size = path.stat().st_size
        if size > MAX_BYTES:
            raise ValueError(f"文件超过 {MAX_BYTES // 1024 // 1024} MB")
        data = path.read_bytes()
    except OSError as exc:
        raise ValueError(f"无法读取文件：{path}") from exc
    return extract(path.name, data, client)


def extract(name, data, client=None):
    """Return cleaned text for a file name and its raw bytes."""
    if not data:
        raise ValueError("文件是空的")
    if len(data) > MAX_BYTES:
        raise ValueError(f"文件超过 {MAX_BYTES // 1024 // 1024} MB")
    suffix = Path(name).suffix.lower()
    if suffix in TEXT or not suffix:
        text = _plain(data)
    elif suffix in WORD:
        text = office(data, MAX_BYTES, slides=suffix == ".pptx")
    elif suffix in DOC:
        raise ValueError("不支持旧版 .doc，请用 Word 另存为 .docx")
    elif suffix in PDF:
        text = _pdf(data, client)
    elif suffix in IMAGE:
        text = _image(data, client)
    else:
        raise ValueError(
            f"不支持 {suffix or '无扩展名'} 文件，可导入 txt、md、docx、pptx、pdf 或图片"
        )
    text = _clean(text)
    if not text:
        raise ValueError("没有识别到文字")
    if len(text) > MAX_CHARS:
        raise ValueError(f"文档超过 {MAX_CHARS} 字，请分段导入")
    return text


def _clean(text):
    text = text.replace("\r\n", "\n").replace("\r", "\n").replace("\u0000", "")
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip("\n")


def _plain(data):
    if data.startswith((codecs.BOM_UTF16_LE, codecs.BOM_UTF16_BE)):
        return data.decode("utf-16")
    for encoding in ("utf-8-sig", "gb18030"):
        try:
            return data.decode(encoding)
        except UnicodeDecodeError:
            continue
    raise ValueError("无法识别文本编码，请另存为 UTF-8")


def _pdf(data, client):
    import pypdfium2 as pdfium

    try:
        document = pdfium.PdfDocument(data)
    except (pdfium.PdfiumError, OSError, ValueError) as exc:
        raise ValueError("不是有效的 PDF 文件") from exc
    try:
        if not len(document):
            raise ValueError("PDF 没有页面")
        pages, scanned, total = [], 0, 0
        for index in range(len(document)):
            text = _page_text(document, index).strip()
            # An image page may still contain a selectable page number.
            if not text or re.fullmatch(r"[-— ·]*\d{1,4}[-— ·]*", text):
                page = document[index]
                try:
                    has_content = next(page.get_objects(), None) is not None
                finally:
                    page.close()
                if has_content or len(document) == 1:
                    scanned += 1
                    if scanned > MAX_OCR_PAGES:
                        raise ValueError(f"一次最多识别 {MAX_OCR_PAGES} 个扫描页，请分段导入")
                    try:
                        detected = _render_ocr(document, index, client).strip()
                    except ValueError as exc:
                        raise ValueError(f"第 {index + 1} 页识别失败，{exc}") from exc
                    if detected:
                        text = detected
                    elif has_content and not text:
                        text = f"［第 {index + 1} 页未识别到文字，请核对原文］"
            if text:
                total += len(text)
                if total > MAX_CHARS:
                    raise ValueError("文档超过导入字数上限，请分段导入")
                pages.append(text)
    finally:
        document.close()
    return "\n\n".join(pages)


def _page_text(document, index):
    page = document[index]
    try:
        textpage = page.get_textpage()
        try:
            return textpage.get_text_bounded(0, 0, *page.get_size())
        finally:
            textpage.close()
    finally:
        page.close()


def _render_ocr(document, index, client):
    page = document[index]
    try:
        width, height = page.get_size()
        bitmap = page.render(scale=min(200 / 72, 3200 / max(width, height, 1)))
        try:
            image = bitmap.to_pil().convert("RGB")
        finally:
            bitmap.close()
    finally:
        page.close()
    return _ocr_image(image, client)


def _image(data, client):
    try:
        image = Image.open(io.BytesIO(data))
        image.load()
    except (OSError, ValueError, Image.DecompressionBombError) as exc:
        raise ValueError("不是有效的图片文件") from exc
    pages = []
    try:
        for frame in ImageSequence.Iterator(image):
            if len(pages) >= MAX_OCR_PAGES:
                raise ValueError(f"图片最多识别 {MAX_OCR_PAGES} 帧")
            pages.append(_ocr_image(frame.convert("RGB"), client))
    finally:
        image.close()
    return "\n\n".join(pages)


def _ocr_image(image, client):
    if client is not None:
        return client.transcribe(image)
    engine = _local_engine()
    output = engine(np.asarray(image.convert("RGB")))
    return _rows_text(_ocr_rows(output))


@lru_cache(maxsize=1)
def _local_engine():
    try:
        from rapidocr_onnxruntime import RapidOCR
    except ImportError:
        try:
            from rapidocr import RapidOCR
        except ImportError as exc:
            raise ValueError(OCR_HELP) from exc
    return RapidOCR()


def _ocr_rows(output):
    """Normalize the legacy tuple API and the newer result object."""
    if isinstance(output, tuple):
        output = output[0]
    if output is None:
        return []
    if hasattr(output, "txts"):
        texts = list(output.txts or [])
        boxes = getattr(output, "boxes", None)
        if boxes is None:
            return [(None, text) for text in texts]
        return [(box, text) for box, text in zip(boxes, texts)]
    rows = []
    for item in output:
        if isinstance(item, (list, tuple)) and len(item) >= 2:
            rows.append((item[0], item[1]))
    return rows


def _rows_text(rows):
    rows = [(box, text) for box, text in rows if isinstance(text, str) and text.strip()]
    if not rows:
        return ""
    if all(box is None for box, _ in rows):
        return "\n".join(text for _, text in rows)
    entries = []
    for box, text in rows:
        if box is None:
            continue
        points = np.asarray(box, dtype=float).reshape(-1, 2)
        entries.append(
            (float(points[:, 1].min()), float(points[:, 1].max()), float(points[:, 0].min()), text)
        )
    entries.sort(key=lambda entry: (entry[0], entry[2]))
    height = median(entry[1] - entry[0] for entry in entries) or 1.0
    lines = []
    for top, _, _, text in entries:
        if lines and abs(top - lines[-1][0]) <= height * 0.6:
            lines[-1][1] += text
        else:
            lines.append([top, text])
    return "\n".join(line for _, line in lines)
