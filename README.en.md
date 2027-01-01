<p align="center">
  <img src="studio/resources/logo.svg" alt="ZhangXu" width="76">
</p>

<h1 align="center">ZhangXu Studio · 章序</h1>

<p align="center"><b>Format research papers and engineering reports in Word, then check what changed.</b></p>
<p align="center"><a href="https://angery1.github.io/zhangxu-studio/en/"><b>Website and live demo</b></a>　·　<a href="./README.md">简体中文</a>　·　English</p>

<p align="center">
  <a href="https://github.com/angery1/zhangxu-studio/releases/download/v7.2.3/ZhangXu-Studio-7.2.3-Windows-x64.zip"><b>Download for Windows x64</b></a>　│　
  <a href="https://github.com/angery1/zhangxu-studio/releases/download/v7.2.3/ZhangXu-Studio-7.2.3-Demo.mp4">Download the 88-second tour</a>　│　
  <a href="https://github.com/angery1/zhangxu-studio/releases/download/v7.2.3/ZhangXu-Studio-7.2.3-Example.zip">Get the sample reports</a>
</p>

[![A PNG letter, an image equation, a choice between two tables, and a comparison of updated references](docs/preview.gif)](https://github.com/angery1/zhangxu-studio/releases/download/v7.2.3/ZhangXu-Studio-7.2.3-Demo.mp4)

<p align="center"><sub>1080p60 video · English and Chinese subtitles　·　Current release 7.2.3　·　Windows 10 / 11　·　Runs locally</sub></p>

The letter `α` in a sentence might be a PNG. A paragraph starting with `1.1 GHz` might be a measurement. And when two chapters both have a Table 1, a reference typed by hand can point to either one.

ZhangXu shows you the original object, the surrounding text and the reason behind each classification. Review the ambiguous cases before applying a layout to the whole document.

**Try it first**　Extract the complete ZIP and run `章序 Studio.exe`. Choose 识别练习 for the mixed graphics example or 编号练习 for the numbering exercise. Both include pages rendered by Word. The desktop interface is in Simplified Chinese. This page and the video include English instructions.

[Numbering walkthrough](docs/numbering.md#english) · [Performance measurements](docs/resources.md) · [Verification notes](验证记录.md) · [Release files and checksums](https://github.com/angery1/zhangxu-studio/releases/tag/v7.2.3)

**New in 7.2.3**　Choose a Chinese font size and its point equivalent, or type your own value. Minimum line height, paragraph spacing and margins also have presets. Use **打开文档** (Open document) for files and practice reports, **工具与设置** (Tools and settings) for numbering, review and pagination, and **Ctrl+,** for preferences. [See the menus and equation controls](docs/manual.zh-CN.md#先找到你要的操作).

**Previously in 7.2.2**　Review repeated and out-of-order section numbers before formatting. An equation image keeps its old label and only advances the counter when that label matches the next number. If a floating picture covers text and the paragraph has room, you can move it into the side space. [See the 123 regression comparisons and four long-report tests](验证记录.md).

## A picture can be part of a sentence

<table>
<tr>
<td width="50%"><a href="docs/symbol.png"><img src="docs/symbol.png" alt="The inspector shows the image of alpha and its surrounding sentence"></a><br><b>Inline symbols</b>　The 0.28 cm image sits between words. As an inline symbol it keeps its size and flows with the sentence.</td>
<td width="50%"><a href="docs/image-math.png"><img src="docs/image-math.png" alt="A PNG equation and the sentence introducing it"></a><br><b>Image equations</b>　Check the image against its sentence. A confirmed inline equation stays in place without a figure caption.</td>
</tr>
<tr>
<td><a href="docs/floating.png"><img src="docs/floating.png" alt="A floating plot and its wrapping information"></a><br><b>Figures</b>　The review distinguishes inline and floating drawings, preserves anchors and groups SVGs with their fallback images.</td>
<td><a href="docs/measurement.png"><img src="docs/measurement.png" alt="A paragraph starting with 1.1 GHz classified as body text"></a><br><b>Numbers in prose</b>　The frequency unit in <code>1.1 GHz</code> helps distinguish a measurement from a subsection number.</td>
</tr>
</table>

The local rules look at geometry, wrapping, surrounding words, alternate text and nearby captions. For embedded PDF objects, the viewer uses the preview saved in the document. No OCR runs. Image equations remain images. You can change the proposed role or keep an uncertain object intact.

[Full recognition view](docs/mixed.png) · [Mixed graphics DOCX](studio/resources/exercise.docx) · [Original PDF](studio/resources/exercise-before.pdf) · [Formatted PDF](studio/resources/exercise-after.pdf)

## Which Table 1 did the author mean?

Press **Ctrl+6** to review numbering. Choose figures, tables and equations separately. Restart the sequence in each chapter or count continuously. The mapping is visible before anything changes.

[![Two candidate tables, their original captions, the sentence in question and the proposed new numbers](docs/renumber.png)](docs/renumber.png)

| In the sample report | After review | How the target is determined |
|---|---|---|
| Chapter 1, `表1` · Observation settings | **表1-1** | First table in Chapter 1 |
| Chapter 2, `表1` · Ranging errors | **表2-1** | The table sequence restarts in Chapter 2 |
| A typed reference to `表1` in a sentence about valid ranging samples | **表2-1** | You choose between the two captions |
| Two Word references to `图1` and `表1` in one sentence | **图1-1** and **表2-1** | Each Word bookmark identifies a different target |
| `续表1` and `式（2）` | **续表2-1** and **式（2-1）** | A continuation follows its table. Equations have their own sequence. |

The engine maps each occurrence against the original document, even when a number spans several Word runs. Supported bookmarks, REF fields and SEQ fields remain live. The review flags duplicate or missing targets, shorthand lists and possible equation references without a label. Locked fields, nested constructs and partial bookmark coverage may require a manual check in Word. If another record shares a sequence with a caption, you can keep the entire series or explicitly restart the separate counter at its displayed value. **Renumbering is opt-in and reversible.**

[**Three-page visual comparison**](docs/numbering-comparison.pdf) · [Practice DOCX](studio/resources/renumber.docx) · [Original pages](studio/resources/renumber-before.pdf) · [Layout only](studio/resources/renumber-layout.pdf) · [Renumbered pages](studio/resources/renumber-after.pdf)

### Two references in one paragraph can point to different tables

Open the [practice report](docs/chapter-review.docx), confirm recognition and press **Ctrl+6**. The chapter review pairs each sentence with the only matching caption in that chapter. No boxes are preselected. You can also find an individual target by chapter, title or either number.

[![Five possible local references with only two boxes checked](docs/chapter-review.png)](docs/chapter-review.png)

In item 69, the error statistics refer to **Table 2-1**. The sampling interval comes from **Table 1-1** in the previous chapter. Both stay in the individual review list for you to decide. [See the two sentences](docs/split-references.png) · [Download the reviewed DOCX](docs/chapter-result.docx)

## Compare the same sentence across two layouts

Press **Ctrl+7** to review changes. Filter by reference, number, heading, figure or equation. Search for an old or new number. Blue marks the original above, green marks the result below.

[![Two separate highlights on each side of a sentence with two Word cross-references](docs/focus-links.png)](docs/focus-links.png)

<table>
<tr>
<td width="50%"><a href="docs/focus.png"><img src="docs/focus.png" alt="Typed Table 1 updated to Table 2-1"></a><br><b>Verify the reference</b>　Press <kbd>Ctrl+Enter</kbd> to mark an item as checked and move to the next change.</td>
<td width="50%"><a href="docs/focus-math.png"><img src="docs/focus-math.png" alt="A native equation with a radical and sum before and after layout"></a><br><b>Check the math</b>　Compare the radical, indices and number. Switch to full pages to check spacing and page breaks.</td>
</tr>
</table>

Scroll the two documents together by content or page number, or move through them independently. When pagination is pending or a match is uncertain, the comparison switches to text. The offline HTML report distinguishes typed references, Word fields and checked items.

[![Outline, side-by-side pages rendered by Word and the layout inspector](docs/studio.png)](docs/studio.png)

[Review in dark mode](docs/ocean-links.png) · [Full-page view](docs/focus-page.png)

## Style the document and the workspace separately

**Engineering layouts use black text.** Set figure and table caption spacing separately, including `图1 Title`, `图1-1 Title` and `表2-1 Title`. Center native display equations with simple existing numbers aligned to the right. Inline math stays with the text. Landscape sections and equation layout tables receive separate handling.

<table>
<tr>
<td width="50%"><a href="docs/wizard.png"><img src="docs/wizard.png" alt="Step-by-step document profile wizard"></a><br><b>A document profile</b>　Press <kbd>Ctrl+N</kbd> to set margins, text, headings, captions and equations. You can also sample formatting from a reference document.</td>
<td width="50%"><a href="docs/custom-styles.png"><img src="docs/custom-styles.png" alt="Create, preview and name a paragraph style"></a><br><b>A reusable paragraph style</b>　Press <kbd>Ctrl+J</kbd> to create a style. Apply it to several paragraphs, export it or import it later.</td>
</tr>
</table>

[Engineering profile](docs/engineering-math.json) · [Three-line table profile](https://github.com/angery1/zhangxu-studio/releases/download/v7.2.3/ZhangXu-Studio-7.2.3-Engineering-Tables.json) · [Long report with six heading levels and landscape tables](https://github.com/angery1/zhangxu-studio/releases/download/v7.2.3/ZhangXu-Studio-7.2.3-Example.zip)

**Keep the note with its table.** Under 数据表格, enable 短表尽量同页 and the optional 短表带上首段说明. The second setting is off by default. In this sample, Table 3-4 moves to page 13 with its note, leaving more space at the bottom of page 12. File 36 in the practice ZIP shows all five affected pages.

[![Word pages before and after keeping Table 3-4 with its note](docs/table-notes.png)](docs/table-notes.png)

**Six workspace themes.** Press **Ctrl+Shift+T** for a live preview or to reduce motion. Follow the links to see the same document in each theme.

[Theme picker](docs/themes.png) · [Porcelain](docs/workspace-porcelain.png) · [Pine](docs/workspace-pine.png) · [Sand](docs/workspace-sand.png) · [Iris](docs/workspace-iris.png) · [Ocean](docs/workspace-ocean.png) · [Graphite](docs/workspace-graphite.png)

[![Ocean workspace with a white document and black text](docs/studio-dark.png)](docs/studio-dark.png)

## Before you start

- **Windows 10 or 11, x64.** Extract the entire portable ZIP. For your own reports, installed desktop Word provides Word pagination. LibreOffice can be used as a fallback and may paginate differently. Without either, you can review paragraphs and export a DOCX.
- **Document scope.** Use an editable standard DOCX. The numbering review works on existing labels and references it can locate in the main document. Check headers, footers, text boxes, notes, tracked changes and numbers inside images separately in Word. Update fields and check page breaks before submission.
- **Privacy.** Document analysis and formatting run locally on a working copy. Recent-file history is optional. Exported review reports contain document excerpts and should be handled accordingly.
- **Updates.** Press **Ctrl+U** to check for a stable release. Manual checks are the default. Daily notifications and installation on exit are optional. The updater checks the release asset, SHA-256 and the file manifest. The executable is unsigned. If you use 7.0.1 or earlier, extract the newer package manually once.
- **Help.** **F1** opens the searchable guide, **Shift+F1** starts the tour, **F5** requests pagination and **Ctrl+S** exports a Word copy.

<details>
<summary><b>Run from source and reproduce the video</b></summary>

Run these commands in Windows PowerShell from the project root with 64-bit CPython 3.12.

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
.\.venv\Scripts\python.exe main.py
.\.venv\Scripts\python.exe -m pytest -q tests
```

The [ordinary document comparison](scripts/compare_ordinary.py) runs both engines on 22 synthetic and bundled documents. It compares classifications, review prompts, numbering plans and DOCX output across all five presets. Replace the placeholder with a trusted previous checkout. The script runs code from that directory. [Verification notes](验证记录.md) cover the separate Word rendering and resource tests.

```powershell
.\.venv\Scripts\python.exe scripts/compare_ordinary.py --baseline "X:\previous-checkout"
```

The capture script uses synthetic documents and isolated settings. Choose fresh output paths.

```powershell
.\.venv\Scripts\python.exe scripts/capture_studio.py .\tour-frames
.\.venv\Scripts\python.exe -m pip install imageio-ffmpeg
.\.venv\Scripts\python.exe scripts/render_tour.py .\tour-frames .\tour.mp4
```

[Build guide in Chinese](docs/manual.zh-CN.md) · [Numbering engine](studio/renumber.py) · [Regression cases](tests/test_renumber.py) · [Release checks](验证记录.md)

</details>

This public repository contains the desktop source, synthetic examples, tests and build scripts. No separate open-source license has been specified for this project. Third-party license notices are included in the portable package.
