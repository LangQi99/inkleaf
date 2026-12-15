# 墨页 · InkLeaf

把课件、笔记和公式写成手写页。你可以自己排版，也可以让选定的 AI 模型整理初稿，再亲手圈重点、画箭头、补旁注。导出整本 PDF 或单页 PNG。

![墨页手写样张，横线纸上写着晶体能带笔记和一句校园随笔](examples/handwriting-d857ffd3.png)

![数字、大小写英文字母与公式手写样张，含晶体能带、求和、积分和一元二次方程](examples/formulas-a76d0cfd.png)

[快速开始](#快速开始) · [两种写法](#两种写法) · [导入文件](#导入文件) · [补写自己的字](#补写自己的字) · [公式](#数字字母与公式) · [命令行导出](#命令行导出) · [训练与评测](#训练与评测)

## 快速开始

**没有原始 PDF 也能直接试写，无需训练。** 仓库已包含示例笔迹、适配器和校准参数。

首次启动需安装 [uv](https://docs.astral.sh/uv/) 和 `curl`，并能访问 PyPI、Google Drive 和 npm。项目默认使用 Python 3.12，可在 CPU 上运行。

**macOS** 用户下载并解压项目后，双击 `启动原笔迹试写.command`。也可以在终端运行以下命令。

```bash
git clone https://github.com/LangQi99/inkleaf.git
cd inkleaf
uv run --frozen --extra notebook --extra ocr python -m inkleaf.assets
uv run --frozen --extra notebook --extra ocr python -m inkleaf.notebook serve --open
```

浏览器会打开 [本机试写页](http://127.0.0.1:8766)。模型和字形会缓存在 `.cache/`，后续启动只需运行最后一条命令。按 `Ctrl+C` 停止服务。

## 两种写法

选择 **自己编辑**，可直接写正文，或从「示例」打开[课堂笔记](examples/study.txt)。选中几个字，给它们涂荧光、换墨色、画圈或加下划线。正文上方可以插入公式、表格、流程图、大括号分组和 UML 类图。把光标放进已有表格，再点表格图标，就能逐格修改。

选择 **AI 整理**，可以导入文件、粘贴材料，或点「使用当前正文」。写下整理要求，选择目标篇幅，点「整理成笔记」。例如可以这样写。

> 用一页比较满带、空带和部分填充的能带。定义用蓝色荧光，区别放进表格，最后用一句话总结。

生成后会回到「自己编辑」。AI 加的荧光和下划线也能用选区工具修改。原材料仍在「AI 整理」页，点撤销能找回整理前的正文。目标页数是估计值，导出前请对照原文核对公式、数据和结论。

### 在网页配置模型

打开「AI 整理 → [模型设置](http://127.0.0.1:8766/#models)」，直接在网页里填好接口信息即可。手动编辑、文件导入和手写排版可独立使用。

1. 选择 OpenAI 或自定义接口。OpenAI 预设使用 [Responses API](https://developers.openai.com/api/reference/resources/responses/methods/create)，自定义服务可选 Responses 或 [Chat Completions](https://developers.openai.com/api/reference/resources/chat/subresources/completions/methods/create)。
2. 填写服务商的 Base URL 和 API Key。通常地址形如 `https://example.com/v1`，也可粘贴与协议相符的完整请求地址。远程地址使用 HTTPS，本机回环地址可使用 HTTP。
3. 点「读取模型」选择模型，或手动填写模型 ID。「测试连接」只发送简短的测试词，不会附带笔记。测试通过后点「保存设置」。

模型和地址保存在当前浏览器。手填的 API Key 使用 `sessionStorage`，当前标签页刷新后仍有效。点「清除密钥」可以立即移除，切换接口地址时也会清空输入框。如果启动墨页的电脑已配置 `OPENAI_API_KEY`，可勾选使用本机密钥，仅用于 OpenAI 官方接口。网页不会读取这枚密钥的内容。

### 批注与导出

- 点「生成手写页」更新预览。在纸面上拖动画箭头、直线、虚线、方框和圆圈，或点击纸面写批注。切回选择工具，可以移动批注、调节箭头两端和插图大小。
- 「更多设置」里可以选打印、实拍或透明背景，调整位置起伏和笔画扰动。随机划掉文字默认关闭。400 字稿纸会给公式留出连续格子，遇到表格和图示时会让出整块空间。
- PDF 包含全部页面，PNG 下载当前页，支持 200、300 和 600 dpi。文件菜单可下载字形来源。网页每次最多生成 8,000 字、600 个换行。
- 点「文件 → 保存草稿」下载 `.ink.json`，下次用「打开草稿」继续改。草稿包含当前正文、标注、插图和排版设置。草稿不包含接口设置、密钥、AI 原材料和整理要求，刷新前请自行保留原文件。

直接输入文本也能排版。行首 `# ` 和 `## ` 表示标题，`> ` 表示旁注，单独一行 `---` 分页。可以用 `==黄色荧光==`、`[[蓝色荧光]]`、`**粉色荧光**`、`__下划线__`、`~~波浪线~~` 标记重点。

## 导入文件

在「自己编辑」点 **导入文件**，或把文件拖入「AI 整理」的材料区。命令行把 `--text` 换成 `--file`，按扩展名自动识别。

```bash
uv run --frozen --extra notebook --extra ocr python -m inkleaf.notebook write --file 作业.docx --out output/homework
```

- 支持 `.txt`、`.md`、`.docx`、`.pptx`、`.pdf` 和常见图片格式（`.png`、`.jpg`、`.webp`、`.tif` 等）。
- Word 和 PPTX 可提取正文、表格和常用原生公式。复杂版面、图片中的文字和特殊公式需要手动核对。
- PDF 逐页读取，混排的扫描页和图片使用本机 OCR。运行 `uv sync --frozen --extra notebook --extra ocr --inexact` 安装识别组件，启动时保留两个 extra。一次最多识别 60 个扫描页。
- 仅轨迹版命令行支持可选的远程审校。已配置 `INKLEAF_VISION_*` 时，命令行加 `--vision` 可由多模态接口转录扫描页，图片会发送到该服务。
- 旧版 `.doc` 请先用 Word 另存为 `.docx`。文件上限 20 MB，可完整导入至多 20 万字，长文可以分段生成。

## 补写自己的字

试试输入「春风吹过山谷」，生成后点右上角的 **补写**。如果只想替换「春」，在落笔前把「本行文字」改成「春」即可。

1. 每格写一个字。对照下方的小字预览，必要时展开「调整笔画归属」。
2. 点 **保存到本机字库**，回到试写页查看结果。保存后即可使用，无需重新训练。
3. 再写一句「春天来了」，看看同一个「春」在新句子里的效果。

同一个字只需补写一次。补写列表会自动去重，正文统计则按每个字出现的次数计算。笔迹保存在 `local/ink-study/captures/`，下次启动会自动载入。

## 数字、字母与公式

数字和英文字母可以直接输入。想试试分数、根号和上下标，点试写页的 **示例 → 数字与公式**。也可以在正文中用一对 `$` 标出公式。

```text
能带的周期性 $E(k)=E(k+\frac{2n\pi}{a})$
$x_{1,2}=\frac{-b\pm\sqrt{b^2-4ac}}{2a}$
$\sum_{n=1}^{N} n=\frac{N(N+1)}{2}$
$\int_0^1 x^3\,dx=\frac{1}{4}$
```

支持常用 LaTeX 数学写法和 `x²`、`a₁` 等字符。每个公式写在同一行里，暂不支持矩阵和多行对齐。更多写法见[公式示例](examples/formulas.txt)。

补写页也能录入数字和英文字母，区分大小写。保存后，正文和公式都会优先用亲笔字形。没有数理字库时会使用通用笔形。

## 命令行导出

在项目根目录运行。第一条命令直接写一句话，第二条从文本文件读取《能带的分类》并生成整页笔记。

```bash
uv run --frozen --extra notebook python -m inkleaf.notebook write --text "春风吹过山谷，天光落在纸上。" --out output/demo
uv run --frozen --extra notebook python -m inkleaf.notebook write --file examples/bands.txt --em 53 --seed 42 --out output/bands
```

| 文件 | 内容 |
| --- | --- |
| `note.pdf` | 所有页面，保留矢量笔迹 |
| `page-001.png` 等 | 每页一张 PNG，默认 200 dpi，可用 `--dpi 300` 或 `--dpi 600` 调整 |
| `strokes.json` | 正文、排版参数、逐字位置和来源。来自笔记的字还带有原稿页码和绘制对象编号 |

### 需要逐笔坐标时

使用轨迹版。macOS 可以双击 `启动墨页.command`，或在终端运行以下命令。服务默认监听 `127.0.0.1:8765`。

```bash
uv run --frozen python -m inkleaf serve --open
```

轨迹版还支持在命令行指定纸张、墨色、笔宽和标题高亮。纸张可选横线（`lined`）、方格（`grid`）或白纸（`plain`）。

```bash
uv run --frozen python -m inkleaf write --file examples/crystal.txt --em 66 --out output/crystal
uv run --frozen python -m inkleaf write --file examples/bands.txt --paper grid --size a4 --ink blue --pen 0.9 --no-heading --out output/blue
```

轨迹版的 `strokes.json` 额外包含渲染前的逐笔采样点 `[x, y, pressure]`。坐标以页面左上角为原点，单位为像素。模型估计的压力范围为 0 到 1。截图和 PDF 轮廓无法还原真实笔顺、速度和压力。

[查看示例笔迹](data/figure2.png) · [同题复写](examples/crystal.png) · [换一段正文](examples/bands.png)

## 训练与评测

### 哪些字来自原笔迹

以仓库中的 [《能带的分类》](examples/bands.txt) 为例，正文共 112 个汉字，重复字按出现次数计，标点另计。

| 运行条件 | 这 112 个字怎样写出来 |
| --- | --- |
| 仅使用公开仓库和下载的模型 | 30 个字使用示例描线，82 个字由模型补齐，其中 10 个经过结构修正 |
| 加载项目作者的本地矢量字库 | 111 个字直接取自原稿。「供」由「体」的单人旁和「共」组合 |

公开仓库中的[手写样本](data/figure2.png)提供了 34 个汉字样本，覆盖 21 种汉字。项目根据[分字表](data/lines.json)和[笔画标注](data/medians.json)估计笔宽，冻结 SDT 主干，训练小型适配器和压力估计头。模型会为结构异常的字生成额外候选，必要时用标准笔画修正。[查看训练记录](models/profile.json)

页首样张使用了作者的本地矢量字库。字库从一份 25 页笔记的 8 页中选取了 646 个字样，覆盖 222 种汉字。墨页直接绘制原稿中的曲线，尽量保留转折、笔画粗细和相邻字的间距。

公开仓库包含[分字索引](data/notebook-index.json)和[校准参数](models/notebook.json)。**原始 PDF 和矢量字库留在作者本机。**

### 没见过的字能写得多像

排除适配器训练用过的 21 种字后，剩余 201 种字按字分成五组。每次留出一组测试，同一个字的所有写法都放在同一组。用其余四组拟合字形宽度、倾斜、纵向变化和笔画粗细。

校准后，平均前景 Dice 从 **0.415 提升到 0.448**，其中 166 种字有所改善。Dice 衡量居中、等比缩放后的墨迹重叠程度。换到字库覆盖较少的题材时，新字的写法仍可能和本人有明显差异。

<details>
<summary>用自己的采集记录训练轨迹版</summary>

在轨迹版的「采集笔迹」里保存每行并导出 `capture.json`。也可以先运行下方命令生成独立采集页 `output/capture.html`，再用支持触控笔的浏览器打开。

```bash
uv run --frozen python -m inkleaf.capture
```

将导出的文件放在 `local/capture.json`。下面的命令会把补写记录和示例笔迹一起用于训练，结果单独保存在 `local/personal/`。训练用的补写汉字须在 SDT 中文字表内。

```bash
uv run --frozen python -m inkleaf.train --capture local/capture.json --dest local/personal
uv run --frozen python -m inkleaf serve --model-dir local/personal --open
```

只用仓库里的示例重新训练，可运行以下命令。

```bash
uv run --frozen python -m inkleaf.train --seed 2026 --steps 100 --dest local/retrained
```

</details>

<details>
<summary>从已标注的原始 PDF 重建矢量字库</summary>

`prepare` 依赖这份原稿的绘制对象编号，会核对文件的 SHA-256。只有与索引匹配的原始文件能直接导入。其他 PDF 需要单独标注。日常使用可直接在试写页补写。

```bash
uv run --frozen --extra notebook python -m inkleaf.notebook prepare "/路径/固体物理.pdf"
uv run --frozen --extra notebook python -m inkleaf.notebook train
```

重建的字库和校准报告分别保存在 `local/ink-study/pdf/ink.json.gz` 和 `local/ink-study/pdf/summary.json`。重启试写页服务后生效。

还可以用同一批原稿微调 SDT 预测笔尖横向、纵向位移的权重。程序先按字汇总所有写法，再把预测轨迹绘成墨迹，和原稿轮廓比较。原模型负责决定何时提笔、何时结束，微调只改变笔尖的移动。PDF 里的轮廓无法还原实际书写时的速度和压力。

```bash
uv run --frozen --extra notebook python -m inkleaf.notebook finetune
```

`finetune` 会在本机生成 `local/ink-study/pdf/motion.pt`。下次启动 `serve` 或 `write` 时，如果原稿、分字索引、底模和适配器版本都匹配，程序会自动加载。给这两个命令加上 `--no-motion` 可以用同一种子对照微调前的结果。字库里的原字和你亲笔补写的字仍会优先使用。

</details>

### 训练数理笔迹

这一步需要带矢量笔画的笔记和对应的逐字符标注。默认读取 `local/ink-study/pdf/` 下的 `notebook.pdf` 和 `notation-index.json`，也可用 `--pdf` 和 `--index` 指定文件。标注里的 `sha256` 对应原始 PDF，`page` 从 1 开始，`ids` 是 PyMuPDF `get_cdrawings()` 中组成该字的填充路径 `seqno`。下面仅展示一条标注的格式。

```json
{"sha256":"…","samples":[{"ch":"x","page":1,"ids":[12,13]}]}
```

```bash
uv run --frozen --extra notebook python -m inkleaf.notebook train-math
```

训练需至少五种字符。验证时，同一字符的不同写法放在同一组，分五次留出评测。之后用全部样本拟合轮廓校正模型，并从原稿估计字距、上下标大小和分式间距。生成公式时按表达式结构排版，优先复用原字和分数线，缺字用模型调整通用笔形。原稿、数理标注和生成的 `notation.json.gz` 都留在本机。训练完成后重启试写服务即可使用。

## 数据与隐私

编辑器仅监听本机。输入、文件解析、OCR、字迹渲染和导出都在本机完成。点「整理成笔记」后，本机服务会把材料中提取的文字、整理要求和篇幅发给界面标出的模型服务，原文件、插图和个人字库不会随请求发送。长材料会分段整理，可能产生多次 API 费用。请确认服务商和材料适合共享后再使用。

仓库公开了示例截图、标注、模型适配器和示例输出。`local/`、`output/` 和 `.cache/` 已加入 [.gitignore](.gitignore)。采集文件可能包含笔画坐标、时间、压力和倾角，分享前请检查内容。

<details>
<summary>可选的远程审校</summary>

轨迹版命令行显式加上 `--vision` 后，会把正文、笔迹索引图、待审笔画及排版信息发送到指定服务。服务需兼容 Chat Completions，支持内嵌 PNG 和 JSON 输出。通过环境变量设置 `INKLEAF_VISION_URL`、`INKLEAF_VISION_MODEL` 和 `INKLEAF_VISION_KEY`，远程地址须使用 HTTPS。

```bash
uv run --frozen python -m inkleaf write --file examples/bands.txt --vision --out output/reviewed
```

仓库测试使用模拟响应，实际效果取决于接入的模型。

</details>

## 测试

准备好模型后，在项目根目录运行测试。测试可以在没有原始 PDF 的环境里执行。

```bash
uv run --frozen --extra notebook --extra ocr python -m pytest -q
```

## 模型与数据来源

- SDT 实现参考 [Dai 等人的论文](https://openaccess.thecvf.com/content/CVPR2023/html/Dai_Disentangling_Writer_and_Character_Styles_for_Handwriting_Generation_CVPR_2023_paper.html) 和[官方代码](https://github.com/dailenson/SDT/tree/ba1da572c5c9947a192672e7de639987b878603f)，保留了 [SDT 的 MIT 许可](LICENSE-SDT)。
- [模型准备脚本](inkleaf/assets.py)下载[官方中文权重](https://drive.google.com/drive/folders/164kJ6VbRUBoOgLDnRVj1iyTLju35LErk)，从官方数据包中读取 6,763 个印刷体结构输入，并校验文件。
- 9,574 个结构模板来自 [Hanzi Writer Data](https://github.com/chanind/hanzi-writer-data)，上游为 [Make Me a Hanzi](https://github.com/skishore/makemeahanzi)。这些模板用于结构校验、修正和扩展字表。参见[文鼎公众授权书](https://github.com/chanind/hanzi-writer-data/blob/master/ARPHICPL.TXT)。
