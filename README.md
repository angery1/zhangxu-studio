<p align="center">
  <img src="studio/resources/logo.svg" alt="章序图标" width="76">
</p>

<h1 align="center">章序 Studio</h1>

<p align="center"><b>为写科研论文和工程报告的人，整理一份复杂的 Word 文稿。</b></p>
<p align="center"><a href="https://angery1.github.io/zhangxu-studio/"><b>官网与在线演示</b></a>　·　简体中文　·　<a href="./README.en.md">English</a></p>

<p align="center">
  <a href="https://github.com/angery1/zhangxu-studio/releases/download/v7.2.3/ZhangXu-Studio-7.2.3-Windows-x64.zip"><b>下载 Windows x64 便携版</b></a>　│　
  <a href="https://github.com/angery1/zhangxu-studio/releases/download/v7.2.3/ZhangXu-Studio-7.2.3-Demo.mp4">下载 88 秒高清演示</a>　│　
  <a href="https://github.com/angery1/zhangxu-studio/releases/download/v7.2.3/ZhangXu-Studio-7.2.3-Example.zip">下载可编辑示例</a>
</p>

[![章序操作演示。识别 PNG 字母和图片公式，选择同名表，核对更新后的手打引用和公式](docs/preview.gif)](https://github.com/angery1/zhangxu-studio/releases/download/v7.2.3/ZhangXu-Studio-7.2.3-Demo.mp4)

<p align="center"><sub>点击动图下载演示（1080p60，可选中英字幕）　·　正式版 7.2.3　·　Windows 10 / 11　·　本地处理　·　无需登录</sub></p>

一篇工程报告里，`α` 可能是一张 PNG，`1.1 GHz` 可能是一整段正文，第二章的「表1」又可能和第一章重号。章序把这些判断放在排版之前。你能看到原图、上下文和判定理由，先处理拿不准的地方，再让模板作用到全文。

**先试内置稿**　完整解压，运行 `章序 Studio.exe`，点「识别练习」或「编号练习」。软件附带示例和对应的 Word 分页，可以直接体验。

[图文手册](docs/manual.zh-CN.md)　·　[重编号指南](docs/numbering.md)　·　[性能实测](docs/resources.md)　·　[验证记录](验证记录.md)　·　[版本与校验值](https://github.com/angery1/zhangxu-studio/releases/tag/v7.2.3)

**7.2.3 更新**　右栏的字号、最小行距、段距和页边距可以从列表选择，也可以直接输入。左上角「打开文档」集中处理文稿和练习。右上角「工具与设置」提供编号、逐项校对和分页操作，按 **Ctrl+,** 管理偏好。[查看菜单、公式选项和操作说明](docs/manual.zh-CN.md#先找到你要的操作)

**7.2.2 回顾**　手写节号重复、倒序时，先核对再排版。图片公式保留旧号，仅当它与下一个待分配编号相同时才占用该号。遇到遮字的浮图，符合条件时可选择移到段落侧面的留白。默认模板保持不变。[查看 123 组普通文稿对照与 4 份长稿复测](验证记录.md)

## 同样是图片，在文稿里有三种用法

<table>
<tr>
<td width="50%"><a href="docs/symbol.png"><img src="docs/symbol.png" alt="检查器显示段落中的字母 alpha、尺寸和上下文"></a><br><b>行内字母</b>　0.28 cm 的小图夹在句子里。判为行内符号后，保留它的尺寸和位置，随文字换行。</td>
<td width="50%"><a href="docs/image-math.png"><img src="docs/image-math.png" alt="检查器显示由图片插入的时间差公式和相邻文字"></a><br><b>图片公式</b>　长条图片可能是表达式。看过原图和所在句子再确认，避免居中、放大或添上图题。</td>
</tr>
<tr>
<td><a href="docs/floating.png"><img src="docs/floating.png" alt="环绕型插图的缩略图与锚点信息"></a><br><b>真正的插图</b>　区分嵌入与环绕。识别 SVG 与备用图之间的关系，保留浮动对象的锚点。</td>
<td><a href="docs/measurement.png"><img src="docs/measurement.png" alt="1.1 GHz 参考频率在正文分类下，右侧显示判断理由"></a><br><b>数字开头的正文</b>　相同的 `1.1` 开头，后接频率单位和后接章节题名，处理方式不同。</td>
</tr>
</table>

图形判断结合位置、尺寸、环绕方式、所在句子、替代文字及题注关系。内嵌 PDF 优先用文稿保存的预览。软件不做 OCR，也不会把图片公式转换为可编辑公式。证据不足时，你可以重新分类，或保留原样。

[看完整识别页](docs/mixed.png)　·　[下载两页混排练习稿](studio/resources/exercise.docx)　·　[看原稿](studio/resources/exercise-before.pdf)　·　[看排版后](studio/resources/exercise-after.pdf)

## 两章都有「表1」，这句引用指哪张表？

按 **Ctrl+6** 打开「重排编号与引用」。图、表、公式可单独勾选，按章重新计数或全文连续计数。先看完整的新旧编号表，再决定是否应用。

[![同名表1有两个目标，右侧可读原句并选择第一章的观测条件或第二章的测距误差统计](docs/renumber.png)](docs/renumber.png)

| 原稿 | 选定目标后 | 判断依据 |
|---|---|---|
| 第一章 `表1 统一观测条件` | **表1-1** 统一观测条件 | 第一章第一张表 |
| 第二章 `表1 各站测距误差统计` | **表2-1** 各站测距误差统计 | 第二章重新计数 |
| 手打的「表1中的数据只包含测距有效样本」 | **表2-1** 中的数据只包含测距有效样本 | 两个候选，等你确认第二章 |
| 一句话里的两个 Word 引用 `图1` 和 `表1` | **图1-1** 和 **表2-1** | 按各自的书签解析 |
| `续表1` 和 `式（2）` | **续表2-1** 和 **式（2-1）** | 续表沿用主表号，公式独立计数 |

所有匹配基于原稿，能处理跨多个文字片段的手打编号。保留可支持的 Word 书签、REF 和 SEQ 域。重复旧号、缺失目标、省略标签的连写或没有「式」的括号引用，需要核对。遇到锁定域、复杂嵌套或只覆盖一部分编号的书签，会保留并提示。其他记录与题注共用 Word 计数器时，可以整组保留，也能在确认后为独立记录设置计数起点。**默认关闭重编号，应用后可以撤销。**

[**三页并排校对 PDF**](docs/numbering-comparison.pdf)　·　[练习稿 DOCX](studio/resources/renumber.docx)　·　[原稿 PDF](studio/resources/renumber-before.pdf)　·　[只排版](studio/resources/renumber-layout.pdf)　·　[同步编号后](studio/resources/renumber-after.pdf)

### 同一段里，两处「表1」可以指向不同章节

[打开练习稿](docs/chapter-review.docx)后完成全文识别，按 **Ctrl+6**。在「按章核对」中，先看原句和对应的表题，再勾选确定的引用。初始没有勾选任何项。题名、章节和新旧编号都可以查找。

[![五处手打引用在各自章节只有一个同号目标。仅勾选确认的两处](docs/chapter-review.png)](docs/chapter-review.png)

第 69 项里，前一句说的是本章的误差，后一句提到上一章的采样间隔。这两处会留在逐条核对列表，选择后分别变成 **表2-1** 和 **表1-1**。[查看分句核对界面](docs/split-references.png)　·　[下载参考结果](docs/chapter-result.docx)

## 把同一句放到一起校对

按 **Ctrl+7** 打开「逐项校对」。按编号、引用、标题、图表或公式筛选，搜旧号或新号。原稿在上，排版稿在下。蓝框和绿框分别标出改前、改后的位置。

[![在真实 Word 分页上分别框出一句中两处交叉引用](docs/focus-links.png)](docs/focus-links.png)

<table>
<tr>
<td width="50%"><a href="docs/focus.png"><img src="docs/focus.png" alt="手打的表1更新为表2-1"></a><br><b>校对一个词</b>　确认改的是目标引用。按 <kbd>Ctrl+Enter</kbd> 记录进度并看下一项。</td>
<td width="50%"><a href="docs/focus-math.png"><img src="docs/focus-math.png" alt="带根号和求和的公式在排版前后的局部对比"></a><br><b>再看公式</b>　上下对照根号、上下标和编号，切到整页检查分页与行距。</td>
</tr>
</table>

[深色工作台中的引用校对](docs/ocean-links.png)　·　[整页校对](docs/focus-page.png)

全文双栏支持联动翻页和独立滚动。遇到页面重排，按内容寻找对应位置。尚未生成分页或定位证据不足时，逐项校对会显示文字。可以导出离线 HTML 清单，区分手打引用、Word 引用和已核对项。

[![长篇 Word 稿的双栏分页、标题导航和右侧排版设置](docs/studio.png)](docs/studio.png)

## 排版方案和工作台外观分开设置

**工程报告用黑字。** 「工程图表与公式」方案分别设置图题和表题，支持 `图1 标题`、`图1-1 标题`、`表2-1 标题`。原生独立公式可以居中，已有的简单编号可排到右侧。行内公式随正文。横向页保留分节，公式布局表单独保护。

<table>
<tr>
<td width="50%"><a href="docs/wizard.png"><img src="docs/wizard.png" alt="分步设置排版模板"></a><br><b>定义整份文稿</b>　按 <kbd>Ctrl+N</kbd> 从页面、正文、标题一路设到图表与公式。也能从一份合格样稿提取样式。</td>
<td width="50%"><a href="docs/custom-styles.png"><img src="docs/custom-styles.png" alt="命名、保存和预览段落风格"></a><br><b>只调整选中段落</b>　按 <kbd>Ctrl+J</kbd> 建立可复用风格，可多选应用、导入或导出。</td>
</tr>
</table>

[工程图表与公式模板](docs/engineering-math.json)　·　[下载工程三线长表模板](https://github.com/angery1/zhangxu-studio/releases/download/v7.2.3/ZhangXu-Studio-7.2.3-Engineering-Tables.json)　·　[六级标题与横向长表实操包](https://github.com/angery1/zhangxu-studio/releases/download/v7.2.3/ZhangXu-Studio-7.2.3-Example.zip)

**表在页末，解释却去了下一页？** 在「数据表格」下勾选「短表尽量同页」和「短表带上首段说明」。后者默认关闭。合成报告里的表 3-4 和说明移到了第 13 页，前一页的留白随之增加。示例包的第 36 号文件列出所有变化页。

[![表 3-4 与说明从分处两页变为同页的 Word 实测](docs/table-notes.png)](docs/table-notes.png)

**工作台有六套外观。** 按 **Ctrl+Shift+T** 实时预览，可减少动画。点击下面的名称看同一份稿件在各主题下的效果。

[外观设置](docs/themes.png)　·　[瓷白](docs/workspace-porcelain.png)　·　[青松](docs/workspace-pine.png)　·　[暖砂](docs/workspace-sand.png)　·　[鸢尾](docs/workspace-iris.png)　·　[深海](docs/workspace-ocean.png)　·　[石墨](docs/workspace-graphite.png)

[![深海主题下的工程稿，文档本身保留白纸黑字](docs/studio-dark.png)](docs/studio-dark.png)

## 使用前了解这几件事

- **运行环境**　Windows 10 / 11 x64。便携版完整解压后直接运行。自有文稿的精确分页优先使用已安装的桌面版 Word。没有 Word 时可尝试 LibreOffice，版面可能不同。两者都没有时仍可逐段校对和导出 DOCX。
- **处理范围**　面向可编辑的常规 DOCX。对正文中可可靠定位的已有编号和引用生效。页眉页脚、文本框、脚注、尾注、修订内容及图片像素内的编号请在 Word 中检查。交稿前更新相关域并检查分页。
- **本地数据**　打开原稿时创建工作副本。识别和排版在本机完成。可以关闭最近记录，导出的清单包含文稿摘录，请按原稿的保密要求保存。
- **更新**　按 **Ctrl+U** 检查正式版，可选每日提醒或退出后安装。默认手动检查。自动安装会核对发行资产、SHA-256 和逐文件清单。程序没有 Windows 代码签名。7.0.1 及更早版本需先手动完整解压新版。
- **帮助**　按 **F1** 搜索手册，**Shift+F1** 打开操作教程，**F5** 生成分页，**Ctrl+S** 导出 Word 副本。

<details>
<summary><b>从源码运行和复现演示</b></summary>

在项目根目录使用 Windows PowerShell 和 64 位 CPython 3.12。

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
.\.venv\Scripts\python.exe main.py
.\.venv\Scripts\python.exe -m pytest -q tests
```

[普通文稿对照](scripts/compare_ordinary.py) 会在临时目录生成 22 份文稿，用两版引擎比较识别类别、复核提示、编号计划和五套模板的 DOCX。将下面的占位路径替换为受信任的旧版源码根目录。脚本会运行其中的代码。Word 逐页对照和资源实测另见[验证记录](验证记录.md)。

```powershell
.\.venv\Scripts\python.exe scripts/compare_ordinary.py --baseline "X:\previous-checkout"
```

场景拍摄只使用内置模拟数据与隔离配置。以下命令请指定尚未存在的输出路径。

```powershell
.\.venv\Scripts\python.exe scripts/capture_studio.py .\tour-frames
.\.venv\Scripts\python.exe -m pip install imageio-ffmpeg
.\.venv\Scripts\python.exe scripts/render_tour.py .\tour-frames .\tour.mp4
```

[项目结构与构建方法](docs/manual.zh-CN.md)　·　[重编号引擎](studio/renumber.py)　·　[回归用例](tests/test_renumber.py)　·　[发布校验](验证记录.md)

</details>

公开仓库收录桌面版源码、模拟示例、测试与构建脚本。项目未另行指定开源许可证。第三方组件各自的许可文本随便携版提供。
