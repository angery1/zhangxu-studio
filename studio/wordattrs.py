"""WordprocessingML 直接格式属性及子节点顺序。"""

from lxml import etree as ET
from .docxio import W

# 子节点按 WordprocessingML 顺序插入，原来存在的节点不重排。
_ORDERS = {
    "p": "pPr",
    "r": "rPr",
    "tbl": "tblPr tblGrid",
    "tr": "tblPrEx trPr",
    "tc": "tcPr",
    "pPr": (
        "pStyle keepNext keepLines pageBreakBefore framePr widowControl numPr suppressLineNumbers "
        "pBdr shd tabs suppressAutoHyphens kinsoku wordWrap overflowPunct topLinePunct autoSpaceDE "
        "autoSpaceDN bidi adjustRightInd snapToGrid spacing ind contextualSpacing mirrorIndents "
        "suppressOverlap jc textDirection textAlignment textboxTightWrap outlineLvl divId cnfStyle "
        "rPr sectPr pPrChange"
    ),
    "rPr": (
        "rStyle rFonts b bCs i iCs caps smallCaps strike dstrike outline shadow emboss imprint noProof "
        "snapToGrid vanish webHidden color spacing w kern position sz szCs highlight u effect bdr shd "
        "fitText vertAlign rtl cs em lang eastAsianLayout specVanish oMath rPrChange"
    ),
    "tblPr": (
        "tblStyle tblpPr tblOverlap bidiVisual tblStyleRowBandSize tblStyleColBandSize "
        "tblW jc tblCellSpacing tblInd tblBorders shd tblLayout tblCellMar tblLook tblCaption "
        "tblDescription tblPrChange"
    ),
    "trPr": (
        "cnfStyle divId gridBefore gridAfter wBefore wAfter cantSplit trHeight tblHeader "
        "tblCellSpacing jc hidden ins del trPrChange"
    ),
    "tcPr": (
        "cnfStyle tcW gridSpan hMerge vMerge tcBorders shd noWrap tcMar textDirection "
        "tcFitText vAlign hideMark headers cellIns cellDel cellMerge tcPrChange"
    ),
    "tblBorders": "top left start bottom right end insideH insideV",
    "tcBorders": "top left start bottom right end insideH insideV tl2br tr2bl",
    "sectPr": "headerReference footerReference footnotePr endnotePr type pgSz pgMar paperSrc pgBorders lnNumType pgNumType cols",
}
ORDER = {W + k: {W + t: i for i, t in enumerate(tags.split())} for k, tags in _ORDERS.items()}


def ensure(parent, tag):
    full = W + tag
    elem = parent.find(full)
    if elem is not None:
        return elem
    order = ORDER.get(parent.tag, {})
    elem = ET.Element(full)
    priority = order.get(full, 900)
    for i, sibling in enumerate(parent):
        if order.get(sibling.tag, 1000) > priority:
            parent.insert(i, elem)
            return elem
    parent.append(elem)
    return elem


def attr(n, key, x):
    if x is None:
        if W + key in n.attrib:
            del n.attrib[W + key]
            return True
        return False
    v = str(x)
    if n.get(W + key) != v:
        n.set(W + key, v)
        return True
    return False


def put(n, tag, x="1"):
    return attr(ensure(n, tag), "val", x)
