"""Read text, editable tables and common native equations in Office documents."""

import io
import re
import zipfile
from xml.etree import ElementTree

W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
M = "{http://schemas.openxmlformats.org/officeDocument/2006/math}"
A = "{http://schemas.openxmlformats.org/drawingml/2006/main}"


def _math(node):
    """Keep OMML grouping, e.g. x squared inside the numerator of a fraction."""
    if node is None:
        return ""

    def field(name):
        return _math(node.find(M + name))

    if node.tag == M + "t":
        return (node.text or "").replace(" ", "")
    if node.tag == M + "f":
        return r"\frac{" + field("num") + "}{" + field("den") + "}"
    if node.tag == M + "rad":
        degree = field("deg")
        return r"\sqrt" + (f"[{degree}]" if degree else "") + "{" + field("e") + "}"
    if node.tag in (M + "sSub", M + "sSup", M + "sSubSup"):
        result = field("e")
        for name, op in (("sub", "_"), ("sup", "^")):
            part = field(name)
            if part:
                result += op + "{" + part + "}"
        return result
    if node.tag == M + "d":
        return "(" + field("e") + ")"
    if node.tag == M + "nary":
        op = node.find(M + "naryPr/" + M + "chr")
        result = op.get(M + "val", "∫") if op is not None else "∫"
        for name, sign in (("sub", "_"), ("sup", "^")):
            if field(name):
                result += sign + "{" + field(name) + "}"
        return result + field("e")
    return "".join(_math(child) for child in node)


def _paragraph(node):
    if node.tag == M + "oMath":
        value = _math(node)
        return "$" + value + "$" if value else ""
    if node.tag in (W + "t", A + "t"):
        return node.text or ""
    if node.tag == W + "tab":
        return "\t"
    if node.tag in (W + "br", W + "cr", A + "br"):
        return "\n"
    if node.tag in (W + "del", W + "instrText"):
        return ""
    return "".join(_paragraph(c) for c in node if c.tag not in (W + "p", A + "p"))


def _table(node, ns):
    rows = []
    for row in node.findall(ns + "tr"):
        cells = []
        for cell in row.findall(ns + "tc"):
            text = " ".join(_paragraph(p) for p in cell.iter(ns + "p"))
            cells.append(text.replace("\n", " ").replace("|", "｜").strip())
        if cells:
            rows.append(cells)
    if not rows:
        return ""
    width = max(map(len, rows))
    rows.insert(1, ["---"] * width)
    return "\n".join("| " + " | ".join(r + [""] * (width - len(r))) + " |" for r in rows)


def _blocks(node, ns):
    if node.tag == ns + "tbl":
        yield _table(node, ns)
        return
    if node.tag == ns + "p":
        yield _paragraph(node)
    if node.tag.endswith("}AlternateContent"):
        # Word can store the same text box in both Choice and Fallback.
        if len(node):
            yield from _blocks(node[0], ns)
        return
    for child in node:
        yield from _blocks(child, ns)


def office(data, limit, slides=False):
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            if slides:
                parts = sorted(
                    (int(m[1]), name)
                    for name in archive.namelist()
                    if (m := re.fullmatch(r"ppt/slides/slide(\d+)\.xml", name))
                )
                if not parts:
                    raise ValueError("演示文稿中没有幻灯片")
            else:
                parts = [(1, "word/document.xml")]
            if sum(archive.getinfo(name).file_size for _, name in parts) > limit:
                raise ValueError("Office 文档解压后内容过大")
            result = []
            for i, name in parts:
                root = ElementTree.fromstring(archive.read(name))
                text = "\n".join(_blocks(root, A if slides else W))
                if slides and not text.strip():
                    text = f"［第 {i} 页无可编辑文字，请把图片页转成 PDF 后识别］"
                result.append(text)
            return "\n\n".join(result)
    except (
        zipfile.BadZipFile,
        KeyError,
        OSError,
        ElementTree.ParseError,
        RuntimeError,
        RecursionError,
    ) as exc:
        raise ValueError("无法读取 Office 文档，请确认文件完整且未加密") from exc
