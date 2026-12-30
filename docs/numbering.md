# 两章都有表1，怎样改对正文里的引用？

[返回首页](../README.md)　·　[English](#english)　·　[85 秒操作演示](https://github.com/angery1/zhangxu-studio/releases/download/v7.2.2/ZhangXu-Studio-7.2.2-Demo.mp4)

## 先用内置的三页报告试一次

1. 打开「编号练习」。如果首页提示已关闭，在「打开文档」旁点击下拉箭头，选「示例与练习」里的「编号练习」。第一章有「表1 统一观测条件」，第二章也有「表1 各站测距误差统计」。
2. 在「全文识别」确认章节和题注。一个要单独计数的章节，应该识别为一级标题。点击「确认并进入排版」，按 **Ctrl+6**。保持按章、短横线、首章号自动。
3. 看第 46 项「表1中的数据只包含测距有效样本」。只有你知道作者想引用哪一张表。点击「第 2 章 → 表2-1 各站测距误差统计」，再点「采用该目标」。小窗口中可从下拉框选择。选择第一章则改为「表1-1」。保留原文则这一处仍写「表1」。

![手工选择第二章的测距误差表](choose-table.png)

4. 待确认清零后，检查新旧编号列。按上面的选择，本例改变 9 处编号（含续表），同步 5 处手打引用和 2 处 Word 引用。点「应用重编号」。
5. 按 **Ctrl+7**，筛选「仅引用」，点第 46 项。蓝框内是原文的「表1」，绿框内是核对后的「表2-1」。按 **Ctrl+Enter** 标记已核对。第 47 项有两处书签引用，应该分别指向图1-1 和表2-1。

![双重书签引用](focus-links.png)

6. 切换「整页」检查表格、表题和附近的页边距。按 **Ctrl+L** 返回文稿位置。按 **Ctrl+Z** 可以撤销整次重编号。按 **Ctrl+S** 另存 DOCX 副本。

![整页查看两处编号及附近的表格](focus-page.png)

[三页并排校对](numbering-comparison.pdf)　·　[打开原稿](../studio/resources/renumber.docx)　·　[看原页](../studio/resources/renumber-before.pdf)　·　[看只排版的版本](../studio/resources/renumber-layout.pdf)　·　[看重编号版本](../studio/resources/renumber-after.pdf)

## 两句都写表1，如何分别指定

1. 用[第二份练习](chapter-review.docx)进入排版，按 **Ctrl+6**。练习里有七处待核对的「表1」。其中五处在本章只找到一张同号表。点击「按章核对 5 处」，先看原句和题注，再逐项勾选。初始不勾选，切换筛选会保留已有的勾选。确认这五处都指本章后点「采用 5 处」。
2. 第 69 项有两处引用，提到了「上一章」。左侧列表按分句显示，右侧高亮本次要确定的编号。第一处选测距误差统计，第二处选统一观测条件。两处可分别修改或保留。
3. 查找任意目标时，在下拉框输入章节、题名或新旧编号，按上下键选择，Enter 预选，Esc 关闭。点「采用该目标」确认，按 **Ctrl+Z** 撤销刚才的确认。「应用重编号」只在疑点清零后可用。

![同一段内的两处表1分别核对](split-references.png)

[查看参考结果](chapter-result.docx)　·　[查看原句与本章建议](chapter-review.png)

## 在自己的工程报告上操作

| 遇到的情况 | 建议操作 |
|---|---|
| 只拿到了第二章，一级标题是「试验结果」 | 在「首章号」输入 `2`。自动识别时保持 `0`。手动指定首章号会按出现的一级标题顺序递增。 |
| 全文从头到尾依次编号 | 选「全文连续」。图、表、公式分别计数。 |
| 学校要求 `表2.1` | 选「按章」，连接符选「圆点」。图题、表题和题名的留白在模板向导里设置。 |
| 只需要重排表号 | 仅保留表题类别。核对表题、续表及其引用。 |
| 想把无编号的图变成新图题 | 重编号针对原稿已有的可定位编号。先补齐缺失的题注，再打开补齐后的副本。 |
| 看到 `表1和2`、`式（3）、（4）` 或 `由（3）可得` | 后一个省略标签的序号或裸括号需要人工判断。属于普通正文时选「保留原文」。 |
| 图号写作 `图5a`、`图5b` | 核对是否为连续分图。同一组按一个图号处理，保留字母。紧跟的字母也可能是单位或型号，请核实原句。 |
| 手打区间写作 `图1–3` | 如果只有图1和图3能匹配，起点和终点需要分开确认。如果还有一张图1-3，先核实它是否为完整编号，无法确定就保留。 |
| 需要核对跨章节的旧号 | 确认章序和原题。像「第二章的表1」这样明确写出章节的引用，会先按该章找同号目标。 |
| 修改了段落分类、排除项或编号规则 | 回到「核对编号」确认映射。原有记录与当前结构不匹配时，不能沿用失效的定位导出。 |
| 稿件很长 | 先用文字模式核对手打引用，最后按 **F5** 生成分页。按 **Ctrl+7** 可只看尚未核对的改动。 |

## 保留什么，检查什么

- **手打引用**　按原文位置一次建立映射。同一句出现两次相同旧号时，可以分开指定目标。段内跨多个文字片段的编号也能处理。手打文字更新后仍是普通文字。日后继续增删图表时，需要重新核对。
- **Word 动态域**　支持能验证书签范围、域结构和开关的 REF、SEQ，保留可用的链接及书签。必要时调整序列计数。遇到部分覆盖书签、受保护文字、锁定域或复杂嵌套时，保留相关位置并交给 Word 复查。
- **题注和引用间距**　例如「表 1」按章变成「表2-1」时，如果原来的 Word REF 显示完整对应原书签，且题注、引用都改了号，排版后会按实际书签同步「表」和数字之间的空格。只指向数字、包含整段题名或原显示与书签不一致时，保留原引用间距。手打引用只改已确认的编号。
- **独立序号共用计数器**　正文里的记录流水号可能与表题共用同一 SEQ 序列。遇到「独立序号」，可以整组保留。若确认该处应永久从当前值重新起算，选「保持此值并设置计数起点」，软件会给这一处 SEQ 设置 `\r` 计数开关。锁定域或受保护位置只能整组保留。
- **带图形的题注**　已确认为题注，且图形为安全的行内符号或图片公式时，需另行确认能否修改独立的文字编号。图形夹在编号内部、浮动或嵌入对象、复杂域等情况保留原样。
- **可能是公式的引用**　「第 2 式」「（2）式」和推导中的省略编号需要核对。「参见文献[3]」「步骤（1）」「矩阵 A(1)」等不作为公式线索。直接写出的「式[3]」或 Word 书签引用仍可按原有方式定位。
- **图片公式的旧号**　若第三章下一条原生公式应为（3-3），中间夹有保留（97）的图片公式，下一条仍用（3-3）。若该图已标为（3-3），就从（3-4）继续。原号与其他对象冲突时，请在待确认列表核对。图像内的字不会被读取或改写。
- **手写章节号**　遇到同一节号重复、倒序或连续小节后跳号，请先在「全文识别」里核对层级。确认只表示保留文稿现有顺序和章号。请在 Word 中纠正录入错误后再按章编号。
- **公式**　独立公式和可定位的公式表编号可跟随章节变化。数学对象里的字符、图片内部的数字及 OLE 对象内容不参与替换。分组的公式要先检查分项字母。行内字母图片和公式图片在全文识别页核对。
- **范围**　不做整篇数字替换。没有标签或上下文的孤立数字、扫描页、页眉页脚、文本框、脚注尾注和修订内容都请另行核查。明确保留的旧引用不会强行改写。可能存在软件没有发现的手打引用。
- **交稿**　导出离线改动清单，检查手打引用和 Word 引用，再在 Word 副本中更新相关域并复核分页、目录、链接及图表位置。用最终确认的 Word 稿导出正式 PDF。

## English

[Back to the project](../README.en.md) · [Compare all pages](numbering-comparison.pdf) · [Practice document](../studio/resources/renumber.docx) · [Video with English captions](https://github.com/angery1/zhangxu-studio/releases/download/v7.2.2/ZhangXu-Studio-7.2.2-Demo.mp4)

1. Select **编号练习** or open the menu beside **打开文档** and select **示例与练习 → 编号练习**. Check the top-level headings and captions. The two chapters both contain a table called `表1`.
2. Enter layout and press **Ctrl+6**. Keep **按章** for chapter numbering, **短横线** for the hyphen, and **自动** for detected chapter numbers. Choose **全文连续** to count continuously instead. For an isolated chapter with no numeric heading, set **首章号** to its actual chapter number.
3. The typed sentence in item 46 describes ranging errors. Pick the second caption, `表2-1 各站测距误差统计`. Select **采用该目标** to accept it. **保留原文** leaves that occurrence untouched.
4. Review the mapping. For this choice the sample changes 9 labels, 5 typed references and 2 Word references. Click **应用重编号**. Press **Ctrl+7**, select **仅引用** and open item 46.
5. Press **Ctrl+Enter** to mark it as reviewed. Item 47 shows two Word references to different targets. Select **整页** to see the surrounding page. **Ctrl+L** returns to the document, **Ctrl+Z** undoes the operation and **Ctrl+S** saves a separate DOCX.

Review duplicate or out-of-order headings in **全文识别**. Confirming a level keeps the original text and order. Correct mistyped section numbers in Word before numbering by chapter.

If the next equation should be (3-3), an image equation with a separate, preserved (97) label leaves (3-3) available. If its preserved label is (3-3), the next equation gets (3-4). Review any conflicts before applying the plan.

If a separate record number shares a sequence with a caption, choose **整组保留** to leave the series untouched. **保持此值并设置计数起点** sets that SEQ field to restart at its displayed value. The reset persists after later edits. Protected fields only allow the first option.

Typed references remain text. The engine handles supported bookmarks and REF and SEQ fields and may adjust sequence counters. It does not read labels inside image pixels. Check ambiguous shorthand, fields with unusual switches, notes, headers, footers, revision markup and text boxes yourself. Refresh the relevant fields and check the resulting layout in Word before submitting the report.

### More than one reference in the same paragraph

Try the [chapter exercise](chapter-review.docx) after confirming recognition. Press **Ctrl+6** and click **按章核对 5 处**. The five rows pair the original sentence with a possible caption in the same chapter. The list starts with no boxes checked. Filter by chapter or title, inspect each pair, then accept only the matches you intend. Changing a filter retains your checked items. Ctrl+Z undoes the last decision or batch.

In this exercise the five suggestions are correct. Both references in item 69 stay in the individual review list because the paragraph mentions a previous chapter. Choose **表2-1** for the error statistics and **表1-1** for the sampling interval. To find targets, open the dropdown and search by chapter, title or number. Enter previews a candidate. Select **采用该目标** to commit the choice.

[See the two occurrences](split-references.png) · [Download the expected result](chapter-result.docx)

The review flags possible equation references such as `第 2 式` and `（2）式`. Ordinary bibliography markers, list steps and units have separate checks. When a caption contains a recognized inline symbol or an equation image, a separate decision is required before changing a plain text number. Numbers inside the image stay untouched.
