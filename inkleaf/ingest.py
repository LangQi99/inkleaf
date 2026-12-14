"""Extract editable text from plain text, Word, PDF and image input."""

import codecs
import io
import re
import zipfile
from functools import lru_cache
from pathlib import Path
from statistics import median
from xml.etree import ElementTree

import numpy as np
from PIL import Image, ImageSequence

MAX_BYTES = 20 * 1024 * 1024
MAX_CHARS = 200_000
MAX_OCR_PAGES = 20
TEXT = {".txt", ".text", ".md"}
WORD = {".docx"}
PDF = {".pdf"}
IMAGE = {".png", ".jpg", ".jpeg", ".webp", ".bmp", ".tif", ".tiff"}
DOC = {".doc"}
W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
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
        text = _word(data)
    elif suffix in DOC:
        raise ValueError("不支持旧版 .doc，请用 Word 另存为 .docx")
    elif suffix in PDF:
        text = _pdf(data, client)
    elif suffix in IMAGE:
        text = _image(data, client)
    else:
        raise ValueError(f"不支持 {suffix or '无扩展名'} 文件，可导入 txt、md、docx、pdf 或图片")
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


def _word(data):
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            info = archive.getinfo("word/document.xml")
            if info.file_size > MAX_BYTES:
                raise ValueError("Word 文档内容过大")
            xml = archive.read(info)
    except (zipfile.BadZipFile, KeyError, OSError) as exc:
        raise ValueError("不是有效的 .docx 文件；旧版 .doc 请先另存为 .docx") from exc
    try:
        root = ElementTree.fromstring(xml)
    except ElementTree.ParseError as exc:
        raise ValueError("Word 文档内容损坏") from exc
    paragraphs = [_paragraph_text(paragraph) for paragraph in root.iter(W + "p")]
    return "\n".join(paragraphs)


def _paragraph_text(paragraph):
    """Collect runs without letting a text box duplicate its outer paragraph."""
    pieces = []

    def walk(node):
        for child in node:
            if child.tag == W + "p":
                continue
            if child.tag == W + "t":
                pieces.append(child.text or "")
            elif child.tag == W + "tab":
                pieces.append("\t")
            elif child.tag in (W + "br", W + "cr"):
                pieces.append("\n")
            else:
                walk(child)

    walk(paragraph)
    return "".join(pieces)


def _pdf(data, client):
    import pypdfium2 as pdfium

    try:
        document = pdfium.PdfDocument(data)
    except (pdfium.PdfiumError, OSError, ValueError) as exc:
        raise ValueError("不是有效的 PDF 文件") from exc
    try:
        texts = [_page_text(document, index) for index in range(len(document))]
        if any(text.strip() for text in texts):
            return "\n\n".join(text for text in texts if text.strip())
        if not texts:
            raise ValueError("PDF 没有页面")
        if len(texts) > MAX_OCR_PAGES:
            raise ValueError(f"扫描版 PDF 共 {len(texts)} 页，最多识别 {MAX_OCR_PAGES} 页")
        pages = [_render_ocr(document, index, client) for index in range(len(texts))]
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
        bitmap = page.render(scale=200 / 72)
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
