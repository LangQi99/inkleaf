import argparse
from pathlib import Path

from .generator import Generator
from .ingest import read_document
from .layout import Settings
from .pipeline import compose, save
from .train import MODELS
from .vision import Vision


def main():
    cli = argparse.ArgumentParser(prog="python -m inkleaf", description="墨页 · 个性化中文手写")
    commands = cli.add_subparsers(dest="action", required=True)
    serve = commands.add_parser("serve", help="本机编辑器")
    serve.add_argument("--port", type=int, default=8765)
    serve.add_argument("--open", action="store_true")
    write = commands.add_parser("write", help="生成手写页")
    group = write.add_mutually_exclusive_group(required=True)
    group.add_argument("--text")
    group.add_argument("--file", type=Path, help="txt、md、docx、pptx、pdf 或图片")
    write.add_argument("--out", type=Path, default=Path("output"))
    write.add_argument("--em", type=int, default=56)
    write.add_argument("--seed", type=int, default=42)
    write.add_argument(
        "--paper", choices=["lined", "grid", "letter", "manuscript", "plain"], default="lined"
    )
    write.add_argument(
        "--background",
        choices=["print", "photo", "ink"],
        default="print",
        help="打印版、实拍版或仅笔迹",
    )
    write.add_argument("--mistake", type=int, default=0)
    write.add_argument("--position", type=int, default=10)
    write.add_argument("--roughness", type=int, default=0)
    write.add_argument("--dpi", type=int, choices=[200, 300, 600], default=200)
    write.add_argument("--ink", choices=["black", "blue"], default="black")
    write.add_argument("--size", choices=["a4", "note"], default="note")
    write.add_argument("--pen", type=float, default=1.0)
    write.add_argument("--no-heading", action="store_true")
    write.add_argument(
        "--vision", action="store_true", help="向已配置的多模态端点发送正文和笔迹进行审校排版"
    )
    for parser in (serve, write):
        parser.add_argument("--model-dir", type=Path, default=MODELS)
    args = cli.parse_args()
    if args.action == "serve":
        from .server import run

        run(args.port, args.open, args.model_dir)
        return
    client = Vision() if args.vision else None
    opts = Settings(
        seed=args.seed,
        em=args.em,
        paper=args.paper,
        ink=args.ink,
        size=args.size,
        heading=not args.no_heading,
        pen=args.pen,
        background=args.background,
        dpi=args.dpi,
        mistake=args.mistake,
        position=args.position,
        roughness=args.roughness,
    )
    try:
        text = read_document(args.file, client) if args.file else args.text
        result = compose(Generator(args.model_dir), text, opts, client)
    except ValueError as exc:
        cli.error(str(exc))
    save(args.out, result)
    print(f"共 {len(result[1])} 页，已保存至 {args.out.resolve()}")


if __name__ == "__main__":
    main()
