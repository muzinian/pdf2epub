# pdf2epub

将带文字层的 PDF 转为 EPUB。每本书使用单独目录，原 PDF 只读。内置 generic 恢复普通正文、目录、部分双栏、等宽代码、简单表格和[行内数学排版](docs/REFLOW.md)。结构不确定时优先保留局部图像。复杂公式、跨页段落和多栏页面需要抽查。程序不运行 OCR。

## 从仓库根目录开始

```sh
cd src
python3 -B -m pdf2epub --doctor
python3 -B -m pdf2epub ~/books/example/book.pdf
python3 -B -m pdf2epub ~/books/example/book.pdf -o ~/books/example/review.epub
python3 -B -m pdf2epub --verify ~/books/example/review.epub
python3 -B -m unittest discover -s tests
```

首次使用请先检查下方的 macOS 本机依赖。`--doctor` 单独运行，不读书籍、不加载插件、不安装依赖。必需工具失败时退出码为 1。pdftohtml 和系统词典缺失时仅提示 WARN。通用转换使用 pdftohtml 辅助恢复字体和局部样式，缺失时沿用原文字和链接。

默认输出在 PDF 旁。同名文件存在时交互确认，非交互调用返回 3。可用 -o 另存或用 --overwrite 明确授权覆盖。--reference 指定独立的基准 EPUB，严格比较解压后的条目名与内容，忽略 ZIP 元数据和 OPF 修改时间。发布前检查失败不会替换旧成品。

## 多轮修订

- 加 --prepare-only 只分析并准备配置。在 PDF 旁的 .pdf2epub 中查看 analysis.json 和 report.json。保留已有 configs/插件ID.toml，人工调整后重跑原命令。
- 默认使用 generic。--plugin 指定可信的 Python 文件或含 __init__.py 的目录。插件在当前进程运行，可访问本地文件。绑定仅记录选择，后续调用仍需传入路径。已绑定专版却使用 generic 时会提示未应用该插件，继续转换并保留绑定。切换已有绑定时加 --bind，成功发布才更新绑定。
- 临时渲染目录默认随任务结束清理。下一次构建会在锁内回收带有本书标识的中断缓存，保留无法确认归属的目录。--work 选择独立空目录以便复用，同一目录只用于同一 PDF，使用后自行清理。
- 确认不再修订时可执行 `python3 -B -m pdf2epub ~/books/example/book.pdf --clean`。这会删除该书已识别的 .pdf2epub，包括人工配置和其中的本地插件。外部插件、外部工作目录、原 PDF 和 EPUB 保留。

配置不是合法的 UTF-8 TOML 或插件不支持其 schema 时停止转换。按提示修复后重跑。单项错误仅影响相应设置，未知字段被忽略并告警，详情见 report.json。普通正文引用无法解析时保留文字并告警，必需人工目标失效时停止发布。

### 通用裁图修正

在已有配置中追加 `[[render.overrides]]`。填写物理页 `page` 和整数 `dpi`，只修正局部图时加上 `bounds`，按左、上、右、下填写可见页左上角起算的 PDF 点坐标。坐标取自成功报告的 `kind=image` 记录。命中顺序为唯一矩形、整页、全书。旧的 `region` 序号会使该条规则跳过并告警。完整示例见[裁图规则](docs/DECISION-RULES.md#8-人工裁图与输出分辨率)。

## 如何阅读报告

`.pdf2epub/report.json` 记录最近一次进入处理流程的尝试，`published.json` 只在成功发布时更新。仅分析和失败不会覆盖上次成功的证据。`--verify` 只采用与成品摘要匹配的发布记录，兼容旧版成功报告。`--clean` 会一并清理两份报告。

`status` 区分 prepared、published 和 failed。`quality` 为 ok、warning、partial_fallback、generic_fallback 或 failed。局部或整书回退时 `degraded` 为 true。插件调用 `context.warn(page, reason, degraded=True)` 标记实际回退，普通提示只需提供页码和原因。检查 `effective_plugin` 了解实际编译器。

查阅 `records` 时，`blank_page` 标识确认纯白且保留页锚点的页面。`layout.coverage` 按输出块给出原提取行下标，`recovery` 记录结构恢复，`annotation` 按来源物理页和页内顺序给出绑定情况。无法绑定的注释保留可见内容，不追加数字或网址段落。复查 `link.page_only` 可定位有原目的页、缺少唯一页内锚点的跳转。目录印刷数字只用于显示。

## 校验

结构检查始终运行。通用编译在发布前还会核对来源行和打包后的内容，独立检查可用 `--pass ownership` 复核匹配的发布记录。-C0 只保留基础和插件必需项，默认 -C1 增加正文与图像解码，-C2 再加原文和版面检查，-C3 增加裁剪与 Calibre。可重复传入 --pass，例如 --pass source --pass crop。独立 --verify 也可同时提供原 PDF 和插件，缺少必要证据的检查标记 SKIP。启发式警告供人工复核。

## 插件开发

外部插件从 pdf2epub.api 导入类型，声明 api_version = 2、id、generate_config 和 compile。配置由插件解释。可调用 context.compile_generic() 局部修订，或返回自建 Compilation。引擎统一解析引用、打包、校验与发布。编译上下文提供 source、scratch、jobs 和 images。通过 images.scan_rows 批量扫描已有页面图，用 read_scan 复用同一批次的行统计，crop_many 批量裁图，或用 crop、detect_graphics、is_pure_white 处理单页。单页裁图传入 Crop，旋转和编码由参数指定。校验 Pass 返回 CheckResult，状态与诊断文案独立。参见[可运行样例](src/tests/plugins/)、[架构设计](src/ARCHITECTURE.md)和[术语表](GLOSSARY.md)。

### 配置与诊断接口

采用整数版本号的插件声明 `config_schema = 1`。引擎在读取 TOML 时校验该版本，已有配置在分析 PDF 前预检。未声明版本的插件仍可自定义结构，兼容原有无 schema 的配置。插件通过 `read_config(context.config, config_schema)` 获取数据，使用 `setting_warning(context.warn, field, value, reason, action)` 报告可隔离的字段错误。插件负责决定保留哪些规则和使用哪些默认值。

### 新插件的坐标和引用约定

- 使用可见页面左上角为原点的 PDF 点坐标。根据原始区域宽度设置阅读器中的显示比例。通过 `context.render(page, box, dpi)` 从 PDF 渲染，传入从 1 开始的物理页和 Rect。仅在栅格处理边界调用 `box.pixels(dpi)`。
- 优先通过节点查找和替换修订内容。为跨文档目的地注册唯一的 Symbol，通过 `book.add_reference` 将 Reference 绑定到链接节点。正文、目录和回链共享同一逻辑目标，不硬编码生成的文件名。
- 用[独立编译样例](src/tests/plugins/independent.py)和[重新切分测试](src/tests/test_plugins.py)检查修改后的目标、导航和回链。调整 DPI 时分别验证裁剪范围、像素尺寸和显示宽度。

## 本机依赖

| 组件 | 用途与查找位置 |
| --- | --- |
| Python 3.11 或更新版本 | 主流程使用标准库，部分插件使用系统词典 `/usr/share/dict/words` |
| Swift、PDFKit、clang++ | 读取书签、构建 C++17 图像处理工具 |
| libpng 和 libjpeg | 默认从 `/opt/homebrew` 的 include 和 lib 子目录读取，可设置 `BREW_PREFIX` |
| Calibre 9.18.0 | 使用随附的 Poppler、calibre-debug 内的 Pillow、Pygments 和可选的 Calibre 检查器，默认目录为 `/Applications/calibre.app/Contents`，可设置 `CALIBRE_CONTENTS` |

程序不会安装软件。Calibre 校验使用工作目录内的独立配置。不同版本的 Poppler、压缩库和词典可能改变排版、图像字节或断词结果。

### 选择识别能力

通用转换和委托通用编译的专版支持 `--profile auto|general|mathematics|computer-science`。用 `--recognize` 单独设置 `math`、`math_diagrams`、`code`、`tables`，可选 `on`、`auto` 或 `off`。不传参数时沿用已有配置。以下示例先查看推荐，再尝试计算机类预设并保留数学图形。

```bash
python3 -B -m pdf2epub book.pdf --prepare-only --profile auto
python3 -B -m pdf2epub book.pdf --profile computer-science --recognize math_diagrams=off
```

命令行选择仅对本次运行有效。详见[预设和配置优先级](docs/OPTIONAL-PASSES.md)与[专版协作](docs/REFLOW.md#识别范围与专版边界)。独立编译插件继续按自身规则处理，显式传入通用识别选项会报错。
