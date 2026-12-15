"""Prepare a local notebook, fit a correction, run the editor or export pages."""

import argparse
import webbrowser
from pathlib import Path

from inkleaf.assets import ROOT
from inkleaf.ingest import read_document
from inkleaf.layout import Settings
from inkleaf.pipeline import save


def main():
    cli = argparse.ArgumentParser(prog="python -m inkleaf.notebook")
    commands = cli.add_subparsers(dest="action", required=True)
    prep = commands.add_parser("prepare", help="从已标注的原笔记提取字库")
    prep.add_argument("pdf", type=Path)
    commands.add_parser("train", help="用本地字库校准缺字模型并按字交叉验证")
    serve = commands.add_parser("serve", help="本机试写页")
    serve.add_argument("--port", type=int, default=8766)
    serve.add_argument("--open", action="store_true")
    write = commands.add_parser("write", help="生成笔记")
    group = write.add_mutually_exclusive_group(required=True)
    group.add_argument("--text")
    group.add_argument("--file", type=Path, help="txt、md、docx、pdf 或图片")
    write.add_argument("--out", type=Path, default=ROOT / "output" / "notebook")
    write.add_argument("--seed", type=int, default=42)
    write.add_argument("--em", type=int, default=43)
    write.add_argument("--paper", choices=["lined", "grid", "letter", "manuscript", "plain"], default="lined")
    write.add_argument(
        "--background", choices=["print", "photo", "ink"], default="print", help="打印版、实拍版或仅笔迹"
    )
    write.add_argument("--mistake", type=int, default=0)
    write.add_argument("--position", type=int, default=10)
    write.add_argument("--roughness", type=int, default=5)
    write.add_argument("--dpi", type=int, choices=[200, 300, 600], default=200)
    write.add_argument("--ink", choices=["black", "blue"], default="black")
    write.add_argument("--size", choices=["a4", "note"], default="note")
    args = cli.parse_args()
    try:
        if args.action == "prepare":
            from .prepare import prepare

            print("字库已保存到", prepare(args.pdf))
        elif args.action == "train":
            from .train import train

            scores = train()
            print(
                f"留出 {scores['training']} 种字，平均 Dice 从 {scores['baseline']:.3f} 提高到 {scores['adjusted']:.3f}"
            )
        elif args.action == "serve":
            from .editor import make_server

            with make_server(args.port) as app:
                url = f"http://127.0.0.1:{app.server_port}"
                print(f"墨页 · 原笔迹试写  {url}  已载入 {len(app.engine.pool)} 种原字", flush=True)
                if args.open:
                    webbrowser.open(url)
                try:
                    app.serve_forever()
                except KeyboardInterrupt:
                    pass
        else:
            from .writer import Notebook, compose

            text = read_document(args.file) if args.file else args.text
            result = compose(
                Notebook(),
                text,
                Settings(
                    seed=args.seed,
                    em=args.em,
                    paper=args.paper,
                    ink=args.ink,
                    size=args.size,
                    background=args.background,
                    dpi=args.dpi, mistake=args.mistake, position=args.position, roughness=args.roughness,
                ),
            )
            save(args.out, result)
            print(f"已保存至 {args.out.resolve()}，汉字来源", result[2]["hanzi"])
    except (ValueError, OSError) as exc:
        cli.error(str(exc))


if __name__ == "__main__":
    main()
