"""Fetch only the frozen SDT model and printed character templates."""

import hashlib
import io
import json
import pickle
import struct
import subprocess
import tarfile
import tempfile
import zlib
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
CACHE = ROOT / ".cache"
WEIGHTS = CACHE / "ck.pth"
CONTENT = CACHE / "content.npz"
MEDIANS = CACHE / "structure.json"
STRUCT_URL = "https://registry.npmjs.org/hanzi-writer-data/-/hanzi-writer-data-2.0.1.tgz"
STRUCT_SHA = "72baf3d82b114e60d6e40ea05f24d2262a05cd39d544e2f322ba2fceb7beff15"
MODEL = "1OAjW463bVgreCuDKT_aT8a94Cx-53ZKu"
CASIA = "1-1XO8Mluy0Z9DVCpviWUPKfqZsHJ4f7z"
MODEL_SHA = "e23ae03af8099c9fa09bc4f1b80dad3f3457cc73e651e4f6e23ff6aa1e41aa89"
PRINT_SHA = "374779cb759382e3c440c7d689ad280799c72b5d3ca9c63a7cb9b8efaa865047"


def sha256(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def download(path, file_id, limit, byte_range=None):
    url = (
        file_id
        if file_id.startswith("https://")
        else f"https://drive.usercontent.google.com/download?id={file_id}&export=download&confirm=t"
    )
    args = ["curl", "-fSL", "--retry", "2", "--max-time", "600", "--max-filesize", str(limit)]
    if byte_range:
        args.extend(["--range", byte_range])
    subprocess.run([*args, "-o", str(path), url], check=True)


class _PrintedGlyphs(pickle.Unpickler):
    """The upstream array file is a pickle. Load only pinned data and NumPy types."""

    def find_class(self, module, name):
        allowed = {
            ("numpy", "ndarray"): np.ndarray,
            ("numpy", "dtype"): np.dtype,
            ("numpy.core.multiarray", "_reconstruct"): np._core.multiarray._reconstruct,
        }
        if (module, name) not in allowed:
            raise pickle.UnpicklingError(f"Unknown array type: {module}.{name}")
        return allowed[module, name]


def decode_templates(part):
    # Local file header of Chinese_content.pkl in the official ZIP, then raw DEFLATE.
    if not part.startswith(b"PK\x03\x04"):
        raise ValueError("未取得字形数据，请检查下载地址")
    filename, extra = struct.unpack_from("<HH", part, 26)
    start = 30 + filename + extra
    content = zlib.decompressobj(-15).decompress(part[start:], 28_000_000)
    if hashlib.sha256(content).hexdigest() != PRINT_SHA:
        raise ValueError("标准字形包校验失败")
    templates = _PrintedGlyphs(io.BytesIO(content)).load()
    return "".join(templates), np.stack(list(templates.values()))


def setup():
    CACHE.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(dir=CACHE) as tmp:
        if not WEIGHTS.exists() or sha256(WEIGHTS) != MODEL_SHA:
            path = Path(tmp) / "sdt.pth"
            download(path, MODEL, 273587031)
            if sha256(path) != MODEL_SHA:
                raise ValueError("SDT 权重校验失败")
            path.replace(WEIGHTS)
        if not CONTENT.exists():
            path = Path(tmp) / "templates.zip.part"
            download(path, CASIA, 1200000, "5754819617-5756014855")
            chars, images = decode_templates(path.read_bytes())
            archive = Path(tmp) / "content.npz"
            np.savez_compressed(archive, chars=chars, images=images)
            archive.replace(CONTENT)
        if not MEDIANS.exists():
            path = CACHE / "hanzi.tgz"
            if not path.exists() or sha256(path) != STRUCT_SHA:
                download(path, STRUCT_URL, 14000000)
            if sha256(path) != STRUCT_SHA:
                raise ValueError("结构数据校验失败")
            strokes = {}
            with tarfile.open(path, "r:gz") as archive:
                for member in archive:
                    name = Path(member.name)
                    if member.isfile() and name.suffix == ".json" and len(name.stem) == 1:
                        strokes[name.stem] = json.load(archive.extractfile(member))["medians"]
            tmpfile = Path(tmp) / "medians"
            tmpfile.write_text(json.dumps(strokes, ensure_ascii=False, separators=(",", ":")))
            tmpfile.replace(MEDIANS)
    print("SDT 中文权重和字形就绪。")


def templates():
    if not CONTENT.is_file() or not WEIGHTS.is_file():
        raise RuntimeError("请先运行 uv run python -m inkleaf.assets")
    with np.load(CONTENT, allow_pickle=False) as data:
        return dict(zip(str(data["chars"]), data["images"], strict=True))


if __name__ == "__main__":
    setup()
