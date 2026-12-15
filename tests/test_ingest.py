import io
import zipfile
from pathlib import Path

import pytest
from PIL import Image, ImageDraw, ImageFont
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.cidfonts import UnicodeCIDFont
from reportlab.pdfgen.canvas import Canvas

from inkleaf import ingest

FONTS = (
    "C:/Windows/Fonts/msyh.ttc",
    "/System/Library/Fonts/PingFang.ttc",
    "/System/Library/Fonts/STHeiti Medium.ttc",
    "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
)


class Client:
    def __init__(self, text):
        self.text = text
        self.images = []

    def transcribe(self, image):
        self.images.append(image.size)
        return self.text


def docx(*paragraphs):
    body = "".join(f"<w:p><w:r><w:t>{text}</w:t></w:r></w:p>" for text in paragraphs)
    xml = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
        f"<w:body>{body}</w:body></w:document>"
    )
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as archive:
        archive.writestr("word/document.xml", xml)
    return buf.getvalue()


def pdf(*lines):
    pdfmetrics.registerFont(UnicodeCIDFont("STSong-Light"))
    buf = io.BytesIO()
    canvas = Canvas(buf)
    canvas.setFont("STSong-Light", 18)
    for index, line in enumerate(lines):
        canvas.drawString(60, 760 - index * 30, line)
    canvas.save()
    return buf.getvalue()


def png():
    buf = io.BytesIO()
    Image.new("RGB", (24, 24), "white").save(buf, "PNG")
    return buf.getvalue()


def test_plain_text_encodings():
    assert ingest.extract("a.txt", "春风吹过".encode()) == "春风吹过"
    assert ingest.extract("a.md", "春风吹过".encode("gb18030")) == "春风吹过"
    assert ingest.extract("a", b"plain") == "plain"


def test_word_paragraphs_and_breaks(tmp_path):
    data = docx("第一段", "第二段")
    assert ingest.extract("作业.docx", data) == "第一段\n第二段"
    path = tmp_path / "作业.docx"
    path.write_bytes(data)
    assert ingest.read_document(path) == "第一段\n第二段"
    with pytest.raises(ValueError, match="docx"):
        ingest.extract("旧版.doc", b"not a docx")


def test_word_text_box_is_not_duplicated():
    xml = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
        "<w:body><w:p><w:r><w:t>正文</w:t></w:r>"
        "<w:r><w:pict><w:txbxContent><w:p><w:r><w:t>框内</w:t></w:r></w:p>"
        "</w:txbxContent></w:pict></w:r></w:p></w:body></w:document>"
    )
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as archive:
        archive.writestr("word/document.xml", xml)
    assert ingest.extract("文本框.docx", buf.getvalue()) == "正文\n框内"


def test_pdf_text_layer():
    text = ingest.extract("文章.pdf", pdf("第一行：春风吹过山谷", "第二行：你好，明天。"))
    assert text == "第一行：春风吹过山谷\n第二行：你好，明天。"


def test_pdf_ignores_blank_pages_when_text_exists():
    pdfmetrics.registerFont(UnicodeCIDFont("STSong-Light"))
    buf = io.BytesIO()
    canvas = Canvas(buf)
    canvas.setFont("STSong-Light", 18)
    canvas.drawString(60, 760, "有文字")
    canvas.showPage()
    canvas.save()
    client = Client("不应调用")
    assert ingest.extract("文章.pdf", buf.getvalue(), client) == "有文字"
    assert client.images == []


def test_image_and_scanned_pdf_use_client():
    client = Client("第一行\n第二行")
    assert ingest.extract("扫描.png", png(), client) == "第一行\n第二行"
    assert client.images == [(24, 24)]

    blank = io.BytesIO()
    canvas = Canvas(blank)
    canvas.showPage()
    canvas.save()
    assert ingest.extract("扫描.pdf", blank.getvalue(), client) == "第一行\n第二行"
    assert len(client.images) == 2


def test_ocr_result_shapes():
    box = [[0, 0], [10, 0], [10, 10], [0, 10]]
    legacy = ([(box, "第一行", 0.9), ([[0, 20], [10, 20], [10, 30], [0, 30]], "第二行", 0.8)], [])
    assert ingest._rows_text(ingest._ocr_rows(legacy)) == "第一行\n第二行"

    class Result:
        txts = ("第一行", "第二行")
        boxes = (box, [[0, 20], [10, 20], [10, 30], [0, 30]])

    assert ingest._rows_text(ingest._ocr_rows(Result())) == "第一行\n第二行"


def test_image_without_ocr(monkeypatch):
    def missing():
        raise ValueError(ingest.OCR_HELP)

    monkeypatch.setattr(ingest, "_local_engine", missing)
    with pytest.raises(ValueError, match="OCR"):
        ingest.extract("扫描.png", png())


def test_local_ocr_end_to_end():
    pytest.importorskip("rapidocr_onnxruntime")
    font = next((path for path in FONTS if Path(path).is_file()), None)
    if font is None:
        pytest.skip("需要中文字体")
    image = Image.new("RGB", (720, 190), "white")
    ImageDraw.Draw(image).text(
        (40, 30), "春风吹过山谷", font=ImageFont.truetype(font, 42), fill="black"
    )
    buf = io.BytesIO()
    image.save(buf, "PNG")
    assert "春风吹过山谷" in ingest.extract("照片.png", buf.getvalue())


def test_rejects_unknown_and_empty():
    with pytest.raises(ValueError, match="不支持"):
        ingest.extract("表格.xlsx", b"data")
    with pytest.raises(ValueError, match="空"):
        ingest.extract("空.txt", b"")


def test_mixed_pdf_scans_the_image_page_in_order():
    from reportlab.lib.utils import ImageReader

    buf = io.BytesIO()
    canvas = Canvas(buf, pagesize=(180, 90))
    canvas.drawString(10, 45, "First")
    canvas.showPage()
    canvas.drawImage(ImageReader(io.BytesIO(png())), 10, 10, width=100, height=60)
    canvas.showPage()
    canvas.drawString(10, 45, "Last")
    canvas.showPage()
    canvas.save()
    client = Client("Middle")
    assert ingest.extract("mixed.pdf", buf.getvalue(), client) == "First\n\nMiddle\n\nLast"
    assert len(client.images) == 1


def test_word_math_and_table_structure():
    data = io.BytesIO()

    def cell(t):
        return f"<w:tc><w:p><w:r><w:t>{t}</w:t></w:r></w:p></w:tc>"

    with zipfile.ZipFile(data, "w") as archive:
        archive.writestr(
            "word/document.xml",
            f"""<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"
         xmlns:m="http://schemas.openxmlformats.org/officeDocument/2006/math"><w:body>
         <w:p><m:oMath><m:f><m:num><m:r><m:t>a</m:t></m:r></m:num>
         <m:den><m:r><m:t>b</m:t></m:r></m:den></m:f></m:oMath></w:p>
         <w:tbl><w:tr>{cell("A")}{cell("B")}</w:tr><w:tr>{cell("1")}{cell("2")}</w:tr></w:tbl>
         </w:body></w:document>""",
        )
    assert ingest.extract("a.docx", data.getvalue()).splitlines() == [
        r"$\frac{a}{b}$",
        "| A | B |",
        "| --- | --- |",
        "| 1 | 2 |",
    ]


def test_slide_text_in_numeric_order():
    data = io.BytesIO()
    with zipfile.ZipFile(data, "w") as archive:
        for n in [10, 2]:
            archive.writestr(
                f"ppt/slides/slide{n}.xml",
                f'<s xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main"><a:p><a:r><a:t>课件 {n}</a:t></a:r></a:p></s>',
            )
    assert ingest.extract("lecture.pptx", data.getvalue()) == "课件 2\n\n课件 10"
