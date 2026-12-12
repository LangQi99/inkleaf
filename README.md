# 墨页

在本机把一段中文写成手写笔记。打开编辑器，输入正文，选好纸张和墨色，点「生成手写页」。点「重写」可以保留正文，换一组笔迹。点击预览可放大。

![用图 2 的笔迹试写另一段文字](examples/bands.png)

[查看图 2 原始样本](data/figure2.png) · [查看同题复写](examples/crystal.png) · [训练记录](models/profile.json)

## 原笔迹试写

双击 `启动原笔迹试写.command` 打开 [本机试写页](http://127.0.0.1:8766)。写完一段话后，点「来源」可查看每个字的出处。右上角的「补写」按正文列出缺字。每格写一个字，检查预览再保存，新写法会立即生效。补写数据保存在 `local/ink-study/captures/`。

新版优先使用笔记里的矢量轮廓和相邻字的间距。仓库包含分字索引与校准参数，原笔记、提取出的笔迹和补写记录保留在本机。已有本地字库的电脑可以直接使用。新克隆的项目会先用图 2 的描线、SDT 和本机补写记录，导入原稿后即可使用全部原字。

在项目根目录运行以下命令即可从原稿重建字库。将 PDF 路径改成本机原文件的位置。索引按原文件的绘制对象编号建立，导入前会核对 SHA-256，适用于这份 25 页的原始文件。

```bash
uv sync --frozen --extra notebook
uv run --extra notebook python -m inkleaf.assets
uv run --extra notebook python -m inkleaf.notebook prepare "/路径/固体物理.pdf"
uv run --extra notebook python -m inkleaf.notebook serve --open
```

可以单独导出样文、重新拟合校准参数或运行测试。复训使用本地字库，结果写入 `local/ink-study/pdf/summary.json`，保留仓库内的默认模型。

```bash
uv run --extra notebook python -m inkleaf.notebook write --file examples/bands.txt
uv run --extra notebook python -m inkleaf.notebook train
uv run --extra notebook python -m pytest -q
```

- 从 8 页中核对了 646 个字样，覆盖 222 种汉字。例文《能带的分类》共 112 个汉字位置，111 个沿用原字。「供」用「体」的单人旁和「共」组合，补写后会使用新字。
- 按汉字划分五组，排除原适配器用过的 21 种字。其余 201 种字轮流留出，以笔迹轮廓监督拟合宽度、倾斜、纵向变化和笔画粗细。平均前景 Dice 从 0.415 提升到 0.448。这个指标衡量归一化后的墨迹重叠，跨题材的字形仍有差距。
- 新版的 `strokes.json` 记录每个字的来源、位置、原稿页码与绘制对象编号。PDF 轮廓无法恢复实际书写时间和压力。原版的中线轨迹导出仍由下面的命令提供。

## 启动图 2 版

macOS 装好 [uv](https://docs.astral.sh/uv/) 后双击 `启动墨页.command`。已经下载好依赖的机器可以离线使用。关掉启动窗口即可停止这次服务。

也可以在项目目录运行以下命令。首次准备需要 Python 3.12、uv、curl，以及能访问 PyPI、Google Drive 和 npm 的网络。训练好的适配器已经在仓库中。

```bash
uv sync --frozen
uv run python -m inkleaf.assets
uv run python -m inkleaf serve --open
```

服务只监听本机。默认地址为 [http://127.0.0.1:8765](http://127.0.0.1:8765)，双击启动时会自动选择空闲端口。网页一次可处理 2,000 字，长文可走命令行。多页时 PNG 下载当前页，PDF 和轨迹包含全文。

## 命令行

```bash
uv run python -m inkleaf write --text '春风吹过山谷，天光落在纸上。'
uv run python -m inkleaf write --file examples/crystal.txt --em 66 --out output/crystal
uv run python -m inkleaf write --file examples/bands.txt --em 50 --out output/bands
uv run python -m inkleaf write --file examples/bands.txt --paper grid --size a4 --ink blue --seed 127 --pen 0.9 --out output/blue
```

输出目录里有矢量 `note.pdf`、每页一张 200 dpi 的 `page-001.png` 等图片，以及 `strokes.json`。轨迹文件含正文、每字位置、种子、来源、审校记录和渲染前的各笔坐标。点按 `[x, y, pressure]` 排列，以页左上角为原点，单位为像素。压力为 0 到 1 的估计值。保留相同环境、适配器和种子可以复现结果。

纸张可选 `lined`、`grid`、`plain`。默认按内容收短末页，`--size a4` 保留整页。多行输入会给第一行画粉色高亮，可用 `--no-heading` 关闭。公式按纯文本逐符号书写。遇到字表外的字符会指出对应字符和码位。

## 图 2 版的训练方法

原版个人字迹只取自 [图 2](data/figure2.png)。这张 400 × 384 的截图提供了 34 个汉字样本，覆盖 21 个不同汉字。另有 27 个数字、字母和符号样本用于拟合字形和排版。图 1 的文字整理为试写材料，图 1 的笔迹没有进入训练。

1. [分字表](data/lines.json) 标出原图中每行的位置、字符和左右边界。[笔画标注](data/medians.json) 对应按阅读顺序从 0 起编的单字编号。每笔以一串 0 至 100 的局部横纵坐标表示，竖线分隔各笔。程序抑制横线与粉色底纹，在中心线两侧采样墨迹宽度。
2. 冻结 [SDT 中文模型](https://github.com/dailenson/SDT) 的主干。书写者、字形和解码器各加一个秩为 8 的残差适配器，另训练压力估计头。每次从目标字以外抽取 12 个样本。共训练 36,913 个参数、100 步，默认推理强度 0.48。训练目标值只反映对样本轨迹的拟合程度。
3. 已采集的字优先从标注笔画中取样并作小幅变化。新字由 SDT 逐点生成。程序比对结构覆盖、笔画长度和回描，对可疑字重写 4 份并择优。仍有异常时保留结构模板的完整笔画，参考模型预测调整位置和笔宽。
4. 排版结合实测字宽、重心、间距和断行规则，检查是否漏字、越界或重叠。矢量笔画按压力改变粗细，PDF 和 PNG 共用同一份绘制结果。

截图没有原始笔顺、书写速度或真实压力。手标轨迹是推断，复杂字仍可能错形、漏笔。用 [能带分类](examples/bands.png) 看新字表现更合适。该页的 126 个非空白字符中，72 个由 SDT 直接生成、10 个经过结构修正、30 个来自样本笔画、14 个来自符号表。

| 轨迹来源 | 含义 |
| --- | --- |
| `trace` | 本人样本的笔画变体 |
| `sdt` | 个性化模型预测 |
| `guided` | 结构修正后的模型输出 |
| `structure` | 超出 SDT 中文字表的汉字，使用标准笔画变体 |
| `symbol` | 补充的手绘符号笔画 |

## 复训和采集

```bash
uv run python -m inkleaf.train --seed 2026 --steps 100 --dest local/retrained
uv run python -m inkleaf serve --model-dir local/retrained --open
uv run python -m pytest -q
```

默认模型在 `models/`。训练可在 CPU 上完成。若要补充真实笔迹，打开网页右上角「采集笔迹」，每格写一个汉字，校对笔画归属，保存每一行后导出 `capture.json`。下列命令也可生成单文件采集页，供能运行本地 HTML 和 Pointer Events 的平板浏览器使用。

```bash
uv run python -m inkleaf.capture
uv run python -m inkleaf.train --capture local/capture.json --dest local/personal
uv run python -m inkleaf serve --model-dir local/personal --open
```

第一条命令生成 `output/capture.html`。将导出的采集文件放在 `local/capture.json` 后运行后两条命令。原始文件保留整行笔画、归属、时间、压力、倾角和落抬笔状态。设备能否提供真实压力和倾角取决于浏览器及硬件。训练使用分字坐标和压力，补充样本须在 SDT 的中文词表内。

## 可选的多模态审校

网页与普通命令行均在本机完成审校。只有使用 `write --vision` 时，程序才会把正文、生成的笔迹索引图、待审笔画及排版统计发送给指定服务。连接兼容 Chat Completions 的多模态端点，需支持内嵌 PNG 和 JSON 输出。通过环境变量提供完整的 `INKLEAF_VISION_URL`、`INKLEAF_VISION_MODEL` 和可选的 `INKLEAF_VISION_KEY`。远程服务需使用 HTTPS。

```bash
uv run python -m inkleaf write --file examples/bands.txt --vision --out output/reviewed
```

每批最多 24 个字，先筛出至多 12 个可疑字再看高清图和分笔轨迹。确需改写时，每轮在原稿和 4 个候选中选择，最多两轮。字形定稿后按整篇文字规划排版，几何校验失败会反馈原因，最多尝试 3 次后改用本地排版。仓库测试使用模拟响应，实际效果取决于所接模型。

## 数据和来源

这是含个人字迹的私有仓库。原图、标注、适配器和示例已纳入版本控制。新采集数据及生成结果请放在忽略的 `local/`、`output/` 下，密钥留在环境变量中。

- SDT 实现参考 [Dai 等人的论文](https://openaccess.thecvf.com/content/CVPR2023/html/Dai_Disentangling_Writer_and_Character_Styles_for_Handwriting_Generation_CVPR_2023_paper.html) 和 [官方代码](https://github.com/dailenson/SDT/tree/ba1da572c5c9947a192672e7de639987b878603f)。保留了 [MIT 许可](LICENSE-SDT)。
- 准备脚本获取 [官方中文权重](https://drive.google.com/drive/folders/164kJ6VbRUBoOgLDnRVj1iyTLju35LErk) 和官方数据包中的 6,763 个印刷体结构输入。通过区间请求仅读取 `Chinese_content.pkl`，下载后校验 SHA-256。权重和字形包留在本机缓存中。
- 9,574 个结构模板来自 [Hanzi Writer Data](https://github.com/chanind/hanzi-writer-data)，上游为 [Make Me a Hanzi](https://github.com/skishore/makemeahanzi)，参见 [文鼎公众授权书](https://github.com/chanind/hanzi-writer-data/blob/master/ARPHICPL.TXT)。这些模板仅用于结构校验、修正和扩展字表。
