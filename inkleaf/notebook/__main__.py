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
    commands.add_parser("finetune", help="用本地原笔迹微调 SDT 的笔尖位移预测层")
    math = commands.add_parser("train-math", help="从本地标注训练数理笔迹和公式间距")
    math.add_argument("--pdf", type=Path)
    math.add_argument("--index", type=Path)
    serve = commands.add_parser("serve", help="本机试写页")
    serve.add_argument("--port", type=int, default=8766)
    serve.add_argument("--open", action="store_true")
    write = commands.add_parser("write", help="生成笔记")
    group = write.add_mutually_exclusive_group(required=True)
    group.add_argument("--text")
    group.add_argument("--file", type=Path, help="txt、md、docx、pptx、pdf 或图片")
    write.add_argument("--out", type=Path, default=ROOT / "output" / "notebook")
    write.add_argument("--seed", type=int, default=42)
    write.add_argument("--em", type=int, default=43)
    for command in (serve, write):
        command.add_argument(
            "--no-motion", action="store_true", help="跳过笔尖位移微调，保留原校正网络"
        )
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
    args = cli.parse_args()
    try:
        if args.action == "prepare":
            from .prepare import prepare

            print("字库已保存到", prepare(args.pdf))
        elif args.action == "train":
            from .train import train

            scores = train()
            print(
                f"用 {scores['variants']} 份笔迹训练，按字留出 {scores['tested']} 种字，"
                f"平均 Dice 旧版 {scores['previous']:.3f}，本次 {scores['adjusted']:.3f}"
            )
        elif args.action == "finetune":
            from .motion import finetune

            print("笔尖位移权重已保存到", finetune())
        elif args.action == "train-math":
            from .train_math import train_math

            info = train_math(pdf=args.pdf, index=args.index)
            result = info["validation"]
            print(
                f"已用 {len(info['pages'])} 页的 {info['count']} 个样本训练 {result['identities']} 种数理字符。"
                f"按字符留出的平均 Dice 从 {result['before']:.3f} 到 {result['after']:.3f}"
            )
        elif args.action == "serve":
            from .editor import make_server

            with make_server(args.port, motion=not args.no_motion) as app:
                url = f"http://127.0.0.1:{app.server_port}"
                print(
                    f"墨页 · 原笔迹试写  {url}  已载入 {len(app.engine.pool)} 种原字，"
                    f"{len(app.engine.notation.pool)} 种数理符号",
                    flush=True,
                )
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
                Notebook(motion=not args.no_motion),
                text,
                Settings(
                    seed=args.seed,
                    em=args.em,
                    paper=args.paper,
                    ink=args.ink,
                    size=args.size,
                    background=args.background,
                    dpi=args.dpi,
                    mistake=args.mistake,
                    position=args.position,
                    roughness=args.roughness,
                ),
            )
            save(args.out, result)
            meta = result[2]
            print(f"已保存至 {args.out.resolve()}，汉字来源", meta["hanzi"])
            if meta["notation"]:
                print(f"共 {meta['formulas']} 个公式，数理符号来源", meta["notation"])
    except (ValueError, OSError) as exc:
        cli.error(str(exc))


if __name__ == "__main__":
    main()
