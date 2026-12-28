# 章序 Studio

在 Windows 上排版带公式、图表和多级标题的 Word 论文与工程报告。先看原稿与排版稿的真实分页，再逐段修改、逐页核对，最后另存为可编辑的 DOCX。文稿在本机处理，无需登录。

[**下载 Windows x64 便携版**](https://github.com/angery1/zhangxu-studio/releases/download/v6.0.0/ZhangXu-Studio-6.0.0-Windows-x64.zip)　·　[下载长篇工程报告和逐页对照](https://github.com/angery1/zhangxu-studio/releases/download/v6.0.0/ZhangXu-Studio-6.0.0-Example.zip)　·　[6.0.0 发布说明与校验值](https://github.com/angery1/zhangxu-studio/releases/tag/v6.0.0)　·　[验证记录](验证记录.md)

![章序 Studio 对照原稿与排版稿，按内容联动](docs/workspace.png)

## 先用示例试一次

完整解压下载的 ZIP，保留 `_internal` 文件夹，双击 **章序 Studio.exe**。便携版内附离线图文指南和三份可编辑示例文稿。启动后点右上角的 **操作教程**，或按 **F1** 搜索使用手册。

1. 按 **Ctrl+T** 打开方案库。选择「工程报告」，比较标题、正文、图题和页边距，再应用。
2. 展开「多星观测与参数估计」，点击六级标题「缺测标记」。两侧定位到第 2 页。
3. 在右侧选「仅此段」，把字号改成小三。点「逐处查看」检查这次修改，用 **Alt+↑ / ↓** 在改动间跳转。按 **Ctrl+Z** 回退，**Ctrl+Y** 重做。
4. 按 **F6** 检查有疑问的标题或题注，按 **Ctrl+S** 另存副本。正式交付前，在 Word 中更新并核对目录、编号和交叉引用。

也可以直接查看[示例原稿](studio/resources/demo.docx)、[原稿分页](studio/resources/original.pdf)、[科研论文版](studio/resources/typeset.pdf)和[工程报告版](studio/resources/engineering.pdf)。示例为专门生成的模拟数据。

<details>
<summary>展开查看界面内的七步操作教程</summary>

![引导直接指向实际控件](docs/tutorial.png)

</details>

## 试排一份含横向长表的工程报告

[工程报告示例包](https://github.com/angery1/zhangxu-studio/releases/download/v6.0.0/ZhangXu-Studio-6.0.0-Example.zip)中的数据由本地程序模拟生成。解压后直接打开 **逐页对照.html**，无需安装软件即可切换原稿、5.1 版和 6.0 版，放大检查每一页。新版第 13 页能看到短表的同页处理，第 15 页是横向长表的起点，第 7 页有六级标题和编号公式。

想自己试排时，拖入 **01 原稿.docx**，应用「工程报告」。本机 Word 2021 将原稿的 23 页排成 28 页。按 F7 选中检查到的 5 段、将字距各收紧 0.2 磅后得到 27 页。字距微调由使用者决定，字体、Word 版本及本机设置都会影响分页。旧版记忆的方案保留原有设置，重新应用内置方案即可使用新选项。

| 要检查的内容 | 操作 |
|---|---|
| 公式与编号 | **Ctrl+4** 查看能定位的编号公式，双击跳到整页。示例第 7 页同时有矩阵、分式、制表位编号和公式布局表 |
| 插图和表格 | **Ctrl+5** 对照图题上方和表格开头的实际节选，查看插图缩放前后的尺寸。点右侧「图表」可设置三线表和跨页重复表头 |
| 横竖页和漏看的页面 | **Ctrl+3** 展开缩略图，选「仅横向页」。在排版后或对照视图按 **Ctrl+Enter** 确认当前页并继续，选「未确认」检查剩余页面 |
| 目录和交叉引用 | 点击分页中的内部链接跳转，按 **Alt+← / →** 返回或前进。按 **Ctrl+G** 输入页码 |
| 段尾孤字 | 最新分页定位完成后按 **F7**，只调整勾选正文段的普通文字。按 **Ctrl+Z** 撤销 |
| 交稿前复查 | 底栏「检查结果」区分结构校验与人工确认。导出的 HTML 清单可按页码、类别和关键词筛选，确认进度只对应当前会话和当前版式 |

![六级标题与独立公式的实际分页对照](docs/math.png)

<details>
<summary>查看横向长表、原生图表和逐页确认</summary>

![在横向分节间按实际版心适配长表](docs/long-pages.png)

![排版前后核对表格开头和原生图表](docs/gallery.png)

![区分文档结构校验和人工确认进度](docs/audit.png)

</details>

## 选择排版范围

| 方案 | 适合的文稿 | 主要处理 |
|---|---|---|
| 科研论文 | 含公式、图表和参考文献的论文 | 黑字，标题分级，正文小四宋体，保留原稿分节和页边距 |
| 工程报告 | 需要统一黑字和页面边距的技术文档 | 正文首行缩进两字符，图表题注居中，横向页自动交换边距 |
| 仅规范标题 | 正文和图表已经排好的长稿 | 只处理一至九级标题和大纲级别 |
| 按需排版 | 已按单位模板定稿，需要局部修整 | 从保留原稿开始，按类别启用所需规则 |

### 工程报告的内置设置

| 部位 | 字体和段落 |
|---|---|
| 正文 | 宋体、Times New Roman，小四 12 磅，两端对齐，1.5 倍行距，首行两字符 |
| 一级标题 | 黑体四号加粗，段前和段后各 0.5 行，Word 行距值为 578/240 行 |
| 二、三级标题 | 黑体四号加粗，行距值为 415/240 行 |
| 四至九级标题 | 延用小四宋体加粗、1.5 倍行距，按项目规范自行调整 |
| 图题、表题 | 黑体小四，居中，固定行距 30 磅 |
| 普通表格文字 | 宋体小四，居中，1.5 倍行距 |
| 竖向分节 | 上下各 2.54 厘米，左右各 3.175 厘米。横向分节默认交换长短边的边距 |

这是一套可调的起始值。工程报告的普通文字显式使用黑色。已排好的编号、超链接、域、图形内部配色、页眉页脚及受保护内容可能保留原来的显示。采用其他方案时，可点击「统一黑字」。

![工程报告方案预览和参数](docs/library.png)

## 处理自己的文稿

- **打开**　按 Ctrl+O 或将已保存的 DOCX 拖入窗口。只打开可信的文件。旧版 .doc 会先提示在本机转换副本。
- **提取样式**　如有校方或单位样稿，点击「提取样式」。选择需要的类别、统一黑字和页边距。应用只保存方案名称与格式参数，默认名为「样稿方案」，不会把取样文件名、路径或内容写入方案。
- **局部调整**　单击页面或大纲条目，在底部更正段落类别，右侧选择「同类段落」或「仅此段」。Ctrl、Shift 可多选，右击后批量调整。若之前保存过旧版设置，可在方案库重新应用新版方案。
- **对照**　「逐段」按最新结果比较原稿与排版稿。「本次改动」只筛出最近一步涉及的段落。「对照」查看本机分页，链条图标控制联动，右击切换按内容或按页码。Ctrl+滚轮缩放，双击适合宽度，F11 专注预览，F5 刷新。
- **等待分页**　底部显示当前阶段和已用时间。取消勾选「完成后打开对照」可继续留在逐段视图。还在显示「上次分页」时请先刷新，再核对最新效果。
- **减少动态效果**　点击「打开文档」旁的箭头，勾选同名选项。淡出高亮和页边提示只出现在界面里。
- **导出**　可另存 Word、PDF、原稿副本和带摘录的 HTML 清单。若原稿已从外部更新，请先重新读取。清单应与原稿同等保管。

<details>
<summary>查看逐段对照与样式提取</summary>

![标出本次改动并定位正文](docs/revision.png)

![逐段比较字号和行距](docs/comparison.png)

![按类别选择格式](docs/sampling.png)

</details>

## 使用边界

- 识别使用本地 Word 结构、样式继承、编号定义及中英文文本特征。可识别一至九级标题和部分附录编号。缺乏层级证据的短段、列表、跳级或缺题注的图表会进入人工核对。特殊编号或重启规则以 Word 中实际显示为准。
- 直接修改工作副本的正文 XML 版式属性。已有自动编号定义不改写。若主动把内置标题改为别的层级，必要时会切换该段的样式引用并保留原编号层次。请在 Word 中核对更正过的段落。
- 原有公式和嵌入图表保留其对象格式。Word 数学对象、MathType/OLE、公式布局表、目录域、文本框、修订和浮动锚点采用保护策略。图片形式的公式不会自动转为可编辑公式。行内公式的固定行距默认改用最小值，以降低裁切风险。
- 「工程报告」按各节的实际版心收窄过宽的普通表格，按比例缩小独立嵌入图和图表，并尽量将短表排在同页。原图、图表数据、嵌入工作簿保留在文件中。浮动、裁剪、旋转或图文混排等复杂对象会跳过部分调整。分栏、合并单元格和跨页表仍需复查。
- 三线表、跨页重复首行和新增题注需要主动启用。工程报告方案默认开启统一页边距，可在「页面」关闭。新增 SEQ 题注只生成编号，已有同类题注时避免混排。
- 「页面」可让现有目录的右制表位适应版心，导出时按当前 Word 分页同步能确认的内部十进制 PAGEREF 页码。程序不执行通用域更新。没有当前 Word 分页、目标不明确或使用锁定域、复杂域、非十进制编号时，请在 Word 中核对。页码同步不会重建目录条目或改写题名。
- 逐段的公式、图表节选来自当前 PDF。无法可靠定位的对象回到整页检查。重复段落、单元格和跨页图片可能只能定位到邻近位置。离线清单只标出直接定位到的物理页。
- 屏幕上的“内容校验通过”表示受保护的文档结构、文字和包部件通过了比对。请在输出的 Word 中检查图文位置、公式、分页、引用、页眉页脚及封面，更新目录与相关域后再交付。如果更新导致分页变化，请从最终 Word 稿生成正式 PDF。
- 只处理可编辑的常规 DOCX，不直接处理数字签名、宏、加密、启用编辑保护的文件或严格版 OOXML。为避免加载外部对象，部分带外链模板、外部数据域、ActiveX 和外部正文块的稿件只能逐段对照。

## 性能与存储

- Windows 64 位独立桌面程序，界面使用 PyQt6 和 Qt PDF。无需账号，不需要大模型或联网接口。内置样稿默认预览来自同一 DOCX 的 Word 输出，只有原稿及实际排版 XML 校验一致时才复用。
- 自有文稿优先调用本机 Microsoft Word 生成分页，Windows 下创建独立不可见实例，关闭宏执行，不回写原稿。没有 Word 时尝试 LibreOffice，可能与 Word 的版面有差异。没有可用分页引擎仍能排版 DOCX 并使用逐段预览。
- 连续调整短暂复用同一份文稿的独立分页进程。空闲约 8 秒后请求退出，Office 加载项可能额外占用几秒。大文件建议在“打开文档”右侧菜单关闭“自动生成本机分页预览”，调完后按 F5 集中刷新。分页结果只缓存最近几版，当前可见页按需渲染。
- 设置默认保存在 `%LOCALAPPDATA%\ZhangXuStudio\preferences.json`。最近路径和最多 10 份文稿的调节记录可在打开菜单中关闭或清空。记录包括原文件 SHA-256、方案参数和段落序号，不存原稿正文。文件内容变动会阻止套用旧定位。每份文稿从只读快照重新计算，正常退出时清理临时文件。
- 现场复测可设置当前进程的 `ZHANGXU_HOME` 指向独立的设置目录，无需修改真实偏好。

## 源码与验证

建议使用与已测试环境相同的 CPython 3.12 x64。以下命令从本项目根目录在 PowerShell 中运行。已打包的版本日常使用无需 Python。

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
.\.venv\Scripts\python.exe main.py
.\.venv\Scripts\python.exe -m pytest -q tests
.\.venv\Scripts\python.exe main.py --self-check .\build\qa
.\.venv\Scripts\python.exe main.py --office-check .\build\qa
.\.venv\Scripts\python.exe scripts\benchmark.py --office
```

- `--self-check` 使用隔离偏好和内置稿，不启动 Word，生成全新的 `studio-check-*` 文件夹，包含结果、截图和导出副本。
- `--office-check` 只用内置稿的新副本，绕开示例分页缓存，调用本机 Office 实测改行距、重新分页、导出、撤销及关闭清理。不要把个人文件作为检查目录传入。
- `scripts/benchmark.py` 生成 3,025 段压力稿。省略 `--office` 只测本地引擎，可用 `--chapters 5` 快速测试。
- 引擎、打印版式与交互回归位于 `tests/`。合成文稿在测试时临时生成，不依赖本机旧项目。维护者已有旧版三份回归稿时，可额外指定 `--legacy-dir .\test`。

### 复现长报告

安装上面的开发依赖和 Microsoft Word。以下命令从零生成测试信号、图表、公式和交叉引用，目标目录需为新目录。首次生成只对新建的模拟稿计算域。也可以使用发布页的工程报告示例包，跳过生成步骤。

```powershell
$py = ".\.venv\Scripts\python.exe"
& $py scripts\make_field_report.py ".\build\模拟工程报告"
```

在 Studio 中对生成的原稿应用「工程报告」，等待 Word 分页完成，另存 DOCX 和 PDF。以下命令示范用示例包中的文件比对文字、对象、六级大纲、页码链接和 48 行长表。仅在安装了开发依赖的环境中运行。校验器针对这份测试稿，参数和数量约束不适用于其他文稿。

```powershell
$demo = ".\工程报告示例"
& $py scripts\verify_field_report.py "$demo\01 原稿.docx" "$demo\05 试排稿.docx" "$demo\06 试排稿.pdf"
```

可追加 `--reopened "从试排稿重新生成的分页.pdf"` 做逐页文字、跳转与像素比较。请使用相同的 Word、字体和打印选项。验证器的 PyMuPDF 只用于开发测试，便携版使用 Qt PDF。

### 重新构建便携版

```powershell
$py = ".\.venv\Scripts\python.exe"
& $py -m PyInstaller --clean --workpath .\build\studio-v6 --distpath .\build\release-v6 .\build_exe.spec
$app = ".\build\release-v6\章序 Studio"
$qa = ".\build\qa"
Start-Process -FilePath "$app\章序 Studio.exe" -ArgumentList "--self-check",$qa -WindowStyle Hidden -Wait
$check = Get-ChildItem -Path $qa -Directory -Filter "studio-check-*" | Sort-Object LastWriteTime -Descending | Select-Object -First 1
& $py scripts\package_release.py $app $check.FullName --zip .\build\ZhangXu-Studio-6.0.0-Windows-x64.zip
```

打包脚本要求 ZIP 路径尚不存在，会核验应用资源和自检输出，并附上离线指南、示例和随包第三方许可。Windows 便携版未进行代码签名，下载后可与发布页的 SHA-256 比对。

图标和内置示例资源已随源码提供。仅修改相应资源时才运行 `scripts/prepare_assets.py` 或 `scripts/make_demo.py <新建的练习稿目录>`。后者会写入示例文件并替换内置样稿，需要本机 Microsoft Word、Office 的 MML2OMML.XSL 及开发依赖。不要把私人文稿目录作为目标。

### 代码位置

| 模块 | 用途 |
|---|---|
| `studio/docxio.py`、`formatter.py` | 工作副本、XML 局部调整、内容校验和原子导出 |
| `studio/analysis.py`、`numbering.py`、`presets.py` | 段落识别、自动序号、样稿分析和 v4 模板迁移 |
| `studio/proof.py`、`session.py` | Word 子进程、分页队列、历史记录和用户偏好 |
| `studio/flow.py`、`wordattrs.py`、`references.py` | 分节版心、图表尺寸、目录和页码同步 |
| `studio/paper.py`、`anchors.py`、`linking.py`、`stage.py` | 混排翻页、文字定位、双侧联动和逐段对照 |
| `studio/thumbnails.py`、`fragments.py`、`polish.py`、`specimens.py` | 缩略图、公式与图表节选、孤字试排和格式预览 |
| `studio/app.py`、`navigation.py`、`inspector.py`、`sampling.py`、`review.py`、`visual.py` | 桌面工作台、样式面板、样稿选择、核对和视觉组件 |
| `studio/coach.py`、`library.py`、`changes.py` | 操作引导、方案预览和相邻两次排版的改动定位 |
| `studio/diagnostics.py`、`scripts/` | 应用自检、真实 Office 验证、压力测试和打包 |

## 发布范围

仓库公开提供当前桌面版源码、自制示例、自动化测试和构建脚本。旧版程序、个人设置、实际测试稿和工作目录不随仓库发布。项目未另行指定开源许可证。第三方组件适用各自的许可，便携包内附第三方许可文本。
