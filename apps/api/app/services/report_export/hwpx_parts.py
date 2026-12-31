"""Parts of a HWPX file (OWPML, KS X 6101)."""

from __future__ import annotations

import contextvars
import io
import math

import PIL.Image

from app.services import doc_type, richtext
from app.services.report_export.common import _strip_inline
from app.services.report_export.layout import (
    _HWPX_BODY_CHAR,
    _HWPX_CELL_MARGIN,
    _HWPX_TEXT_WIDTH,
    _column_weights,
    _ems,
    _numeric_columns,
    _page_header,
)
from app.services.report_export.markdown import _export_grid

# ── HWPX (OWPML, KS X 6101): stdlib zip; Hancom rejects rather than repairs ──

_HWPX_MIMETYPE = "application/hwp+zip"

_HWPX_VERSION = """<?xml version="1.0" encoding="UTF-8"?>
<hv:HCFVersion xmlns:hv="http://www.hancom.co.kr/hwpml/2011/version" tagetApplication="WORDPROCESSOR"
 major="5" minor="1" micro="1" buildNumber="0" os="1" xmlVersion="1.4" application="KloudChat"/>"""

_HWPX_CONTAINER = """<?xml version="1.0" encoding="UTF-8"?>
<ocf:container xmlns:ocf="urn:oasis:names:tc:opendocument:xmlns:container"
 xmlns:hpf="http://www.hancom.co.kr/schema/2011/hpf">
 <ocf:rootfiles>
  <ocf:rootfile full-path="Contents/content.hpf" media-type="application/hwpml-package+xml"/>
 </ocf:rootfiles>
</ocf:container>"""

_HWPX_MANIFEST = """<?xml version="1.0" encoding="UTF-8"?>
<odf:manifest xmlns:odf="urn:oasis:names:tc:opendocument:xmlns:manifest">
 <odf:file-entry odf:full-path="/" odf:media-type="application/hwp+zip"/>
 <odf:file-entry odf:full-path="Contents/header.xml" odf:media-type="application/xml"/>
 <odf:file-entry odf:full-path="Contents/section0.xml" odf:media-type="application/xml"/>
</odf:manifest>"""

_HWPX_CONTENT_HPF = """<?xml version="1.0" encoding="UTF-8"?>
<hpf:package xmlns:hpf="http://www.hancom.co.kr/schema/2011/hpf"
 xmlns:opf="http://www.idpf.org/2007/opf/" version="" unique-identifier="" id="">
 <opf:metadata><opf:title>{title}</opf:title></opf:metadata>
 <opf:manifest>
  <opf:item id="header" href="Contents/header.xml" media-type="application/xml"/>
  <opf:item id="section0" href="Contents/section0.xml" media-type="application/xml"/>
 </opf:manifest>
 <opf:spine><opf:itemref idref="header"/><opf:itemref idref="section0"/></opf:spine>
</hpf:package>"""

#: shapes referenced by index (order matters); `<hh:lineSpacing>` required; align as `<hh:align>` child
_HWPX_HEADER = """<?xml version="1.0" encoding="UTF-8"?>
<hh:head xmlns:hh="http://www.hancom.co.kr/hwpml/2011/head"
 xmlns:hc="http://www.hancom.co.kr/hwpml/2011/core"
 xmlns:hp="http://www.hancom.co.kr/hwpml/2011/paragraph" version="1.4" secCnt="1">
 <hh:beginNum page="1" footnote="1" endnote="1" pic="1" tbl="1" equation="1"/>
 <hh:refList>
{font_faces}
{border_fills}
{char_properties}
{numberings}{para_properties}
  <hh:styles itemCnt="1">
   <hh:style id="0" type="PARA" name="바탕글" engName="Normal" paraPrIDRef="3" charPrIDRef="0" nextStyleIDRef="0" langID="1042"/>
  </hh:styles>
 </hh:refList>
</hh:head>"""

#: Hancom's bundled faces, by id: 바탕 serif body, 돋움 headings/gothic body
_HWPX_FACES = ("함초롬바탕", "함초롬돋움")
_HWPX_SERIF, _HWPX_GOTHIC = 0, 1
_HWPX_HEADING_SHAPES = (2, 3, 4)
#: every `fontRef` language slot needs a list, or Hancom substitutes
_HWPX_LANGS = ("HANGUL", "LATIN", "HANJA", "JAPANESE", "OTHER", "SYMBOL", "USER")


def _hwpx_font_faces() -> str:
    fonts_xml = "".join(
        f'    <hh:font id="{index}" face="{face}" type="TTF" isEmbedded="0"/>\n'
        for index, face in enumerate(_HWPX_FACES)
    )
    return (
        f'  <hh:fontfaces itemCnt="{len(_HWPX_LANGS)}">\n'
        + "".join(
            f'   <hh:fontface lang="{lang}" fontCnt="{len(_HWPX_FACES)}">\n{fonts_xml}   </hh:fontface>\n'
            for lang in _HWPX_LANGS
        )
        + "  </hh:fontfaces>"
    )


#: `borderFillIDRef` targets (1-based); undefined id breaks the file; between `fontfaces` and `charProperties`
_HWPX_BORDER_FILLS = """  <hh:borderFills itemCnt="6">
   <hh:borderFill id="1" threeD="0" shadow="0" centerLine="NONE" breakCellSeparateLine="0">
    <hh:slash type="NONE" Crooked="0" isCounter="0"/>
    <hh:backSlash type="NONE" Crooked="0" isCounter="0"/>
    <hh:leftBorder type="NONE" width="0.1 mm" color="#000000"/>
    <hh:rightBorder type="NONE" width="0.1 mm" color="#000000"/>
    <hh:topBorder type="NONE" width="0.1 mm" color="#000000"/>
    <hh:bottomBorder type="NONE" width="0.1 mm" color="#000000"/>
    <hh:diagonal type="NONE" width="0.1 mm" color="#000000"/>
   </hh:borderFill>
   <hh:borderFill id="2" threeD="0" shadow="0" centerLine="NONE" breakCellSeparateLine="0">
    <hh:slash type="NONE" Crooked="0" isCounter="0"/>
    <hh:backSlash type="NONE" Crooked="0" isCounter="0"/>
    <hh:leftBorder type="SOLID" width="0.1 mm" color="#BBBBBB"/>
    <hh:rightBorder type="SOLID" width="0.1 mm" color="#BBBBBB"/>
    <hh:topBorder type="SOLID" width="0.1 mm" color="#BBBBBB"/>
    <hh:bottomBorder type="SOLID" width="0.1 mm" color="#BBBBBB"/>
    <hh:diagonal type="NONE" width="0.1 mm" color="#000000"/>
   </hh:borderFill>
   <hh:borderFill id="3" threeD="0" shadow="0" centerLine="NONE" breakCellSeparateLine="0">
    <hh:slash type="NONE" Crooked="0" isCounter="0"/>
    <hh:backSlash type="NONE" Crooked="0" isCounter="0"/>
    <hh:leftBorder type="SOLID" width="0.1 mm" color="#BBBBBB"/>
    <hh:rightBorder type="SOLID" width="0.1 mm" color="#BBBBBB"/>
    <hh:topBorder type="SOLID" width="0.1 mm" color="#BBBBBB"/>
    <!-- 굵은 아래선만. fillBrush 머리행 음영은 한컴이 무시한다. -->
    <hh:bottomBorder type="SOLID" width="0.5 mm" color="#444444"/>
    <hh:diagonal type="NONE" width="0.1 mm" color="#000000"/>
   </hh:borderFill>
   <hh:borderFill id="4" threeD="0" shadow="0" centerLine="NONE" breakCellSeparateLine="0">
    <hh:slash type="NONE" Crooked="0" isCounter="0"/>
    <hh:backSlash type="NONE" Crooked="0" isCounter="0"/>
    <hh:leftBorder type="SOLID" width="0.25 mm" color="#000000"/>
    <hh:rightBorder type="SOLID" width="0.25 mm" color="#000000"/>
    <hh:topBorder type="SOLID" width="0.25 mm" color="#000000"/>
    <hh:bottomBorder type="SOLID" width="0.25 mm" color="#000000"/>
    <hh:diagonal type="NONE" width="0.1 mm" color="#000000"/>
   </hh:borderFill>
   <hh:borderFill id="5" threeD="0" shadow="0" centerLine="NONE" breakCellSeparateLine="0">
    <hh:slash type="NONE" Crooked="0" isCounter="0"/>
    <hh:backSlash type="NONE" Crooked="0" isCounter="0"/>
    <hh:leftBorder type="SOLID" width="0.5 mm" color="#000000"/>
    <hh:rightBorder type="SOLID" width="0.5 mm" color="#000000"/>
    <hh:topBorder type="SOLID" width="0.5 mm" color="#000000"/>
    <hh:bottomBorder type="SOLID" width="0.5 mm" color="#000000"/>
    <hh:diagonal type="NONE" width="0.1 mm" color="#000000"/>
   </hh:borderFill>
   <hh:borderFill id="6" threeD="0" shadow="0" centerLine="NONE" breakCellSeparateLine="0">
    <hh:slash type="NONE" Crooked="0" isCounter="0"/>
    <hh:backSlash type="NONE" Crooked="0" isCounter="0"/>
    <hh:leftBorder type="NONE" width="0.1 mm" color="#000000"/>
    <hh:rightBorder type="NONE" width="0.1 mm" color="#000000"/>
    <hh:topBorder type="SOLID" width="1.0 mm" color="{accent}"/>
    <hh:bottomBorder type="NONE" width="0.1 mm" color="#000000"/>
    <hh:diagonal type="NONE" width="0.1 mm" color="#000000"/>
   </hh:borderFill>
  </hh:borderFills>"""
_HWPX_THIN_BOX, _HWPX_HEAVY_BOX, _HWPX_COVER_BAR = 4, 5, 6
#: max inline table height; taller ones anchored to split across pages
_HWPX_INLINE_TABLE = 25000
_HWPX_ROW_HEIGHT = 2000


def _hwpx_char_shapes(scale: dict[str, float]) -> tuple[tuple[int, int, bool], ...]:
    """`(id, height, bold)` per base character shape at `scale`."""

    def hwp(name: str) -> int:
        return int(round(scale[name] * 100))

    return (
        (0, hwp("body"), False),
        (1, hwp("body"), True),  # body bold
        (2, hwp("title"), True),
        (3, hwp("h1"), True),
        (4, hwp("h2"), True),
        (5, hwp("note"), False),  # footnote
    )


_HWPX_CHAR_SHAPES = _hwpx_char_shapes(doc_type.TYPE)

#: (id, align, left indent, space-before, space-after) in HWPUNIT (1000 = 10 pt)
_HWPX_PARA_SHAPES = (
    (0, "CENTER", 0, 0, 600),  # title
    (1, "LEFT", 0, 600, 300),  # h1
    (2, "LEFT", 0, 400, 200),  # h2
    (3, "JUSTIFY", 0, 0, 150),  # body
    (4, "JUSTIFY", 1000, 0, 100),  # bullet
    (5, "CENTER", 0, 300, 100),  # figure, caption
    (6, "CENTER", 0, 0, 0),  # centred cell
    # left: justified Hangul spreads in narrow cells
    (7, "LEFT", 0, 0, 0),
    # sub-bullets appended: ids are positions, tests read by index
    (8, "JUSTIFY", 2000, 0, 100),
    (9, "JUSTIFY", 3000, 0, 100),
)

_HWPX_LINE_SPACING = 160


def _hwpx_para_shapes(space: dict[str, float] | None) -> tuple[tuple, ...]:
    """`_HWPX_PARA_SHAPES` with a format's own spacing."""
    if space is None:
        return _HWPX_PARA_SHAPES
    before, after = round(space["headingBefore"] * 100), round(space["headingAfter"] * 100)
    item = round(space["item"] * 100)
    own = {
        0: (0, "CENTER", 0, 0, 0),
        1: (1, "LEFT", 0, before, after),
        3: (3, "JUSTIFY", 0, 0, item),
        4: (4, "JUSTIFY", 1000, 0, item),
        8: (8, "JUSTIFY", 2000, 0, item),
        9: (9, "JUSTIFY", 3000, 0, item),
    }
    return tuple(own.get(shape[0], shape) for shape in _HWPX_PARA_SHAPES)


_HWPX_ACCENT_SHAPES = (2, 3)


def _hwpx_char_properties(
    accent: str | None = None,
    extras: list[tuple] | None = None,
    visual_style: str = "editorial",
    body_face: int = _HWPX_SERIF,
    base: tuple[tuple[int, int, bool], ...] = _HWPX_CHAR_SHAPES,
) -> str:
    """`charPr` per shape; optional ninth field is a face id."""
    items = []
    shapes = [
        (
            cid,
            height,
            bold,
            False,
            False,
            False,
            accent if (accent and cid in _HWPX_ACCENT_SHAPES) else "#000000",
            "none",
        )
        for cid, height, bold in base
    ]
    if visual_style == "poster":
        shapes = [
            (
                cid,
                2400 if cid == 2 else 1600 if cid == 3 else height,
                bold,
                italic,
                underline,
                strike,
                "#FFFFFF" if cid == 2 else colour,
                accent if cid == 2 and accent else shade,
            )
            for cid, height, bold, italic, underline, strike, colour, shade in shapes
        ]
    elif visual_style == "minimal":
        shapes = [
            (
                cid,
                1800 if cid == 2 else 1100 if cid == 3 else height,
                bold if cid != 3 else False,
                italic,
                underline,
                strike,
                "#666666" if cid == 3 else colour,
                shade,
            )
            for cid, height, bold, italic, underline, strike, colour, shade in shapes
        ]
    shapes += list(extras or [])
    for cid, height, bold, italic, underline, strike, colour, shade, *face in shapes:
        ref = face[0] if face else _HWPX_GOTHIC if cid in _HWPX_HEADING_SHAPES else body_face
        items.append(
            f'   <hh:charPr id="{cid}" height="{height}" textColor="{colour}"'
            f' shadeColor="{shade}" useFontSpace="0" useKerning="0">\n'
            f'    <hh:fontRef hangul="{ref}" latin="{ref}" hanja="{ref}" japanese="{ref}"'
            f' other="{ref}" symbol="{ref}" user="{ref}"/>\n'
            '    <hh:ratio hangul="100" latin="100" hanja="100" japanese="100" other="100" symbol="100" user="100"/>\n'
            '    <hh:spacing hangul="0" latin="0" hanja="0" japanese="0" other="0" symbol="0" user="0"/>\n'
            '    <hh:relSz hangul="100" latin="100" hanja="100" japanese="100" other="100" symbol="100" user="100"/>\n'
            '    <hh:offset hangul="0" latin="0" hanja="0" japanese="0" other="0" symbol="0" user="0"/>\n'
            + ("    <hh:bold/>\n" if bold else "")
            + ("    <hh:italic/>\n" if italic else "")
            + (
                '    <hh:underline type="BOTTOM" shape="SOLID" color="#000000"/>\n'
                if underline
                else ""
            )
            + ('    <hh:strikeout shape="SOLID" color="#000000"/>\n' if strike else "")
            + "   </hh:charPr>"
        )
    return (
        f'  <hh:charProperties itemCnt="{len(items)}">\n'
        + "\n".join(items)
        + "\n  </hh:charProperties>"
    )


def _hwpx_para_properties(
    extras: list[tuple[int, ...]] | None = None,
    base: tuple[tuple, ...] = _HWPX_PARA_SHAPES,
) -> str:
    """`paraPr` per shape; margins as `hp:switch` (true lengths, doubled default) per Hancom's storage."""

    def margin(intent: int, left: int, prev: int, nxt: int, scale: int, line_spacing: int) -> str:
        return (
            "<hh:margin>"
            f'<hc:intent value="{intent * scale}" unit="HWPUNIT"/>'
            f'<hc:left value="{left * scale}" unit="HWPUNIT"/>'
            '<hc:right value="0" unit="HWPUNIT"/>'
            f'<hc:prev value="{prev * scale}" unit="HWPUNIT"/>'
            f'<hc:next value="{nxt * scale}" unit="HWPUNIT"/>'
            "</hh:margin>"
            f'<hh:lineSpacing type="PERCENT" value="{line_spacing}" unit="HWPUNIT"/>'
        )

    items = []
    shapes = [(*shape, _HWPX_LINE_SPACING) for shape in base] + list(extras or [])
    for pid, align, left, prev, nxt, line_spacing, *hang in shapes:
        intent = hang[0] if hang else 0
        # a numbered paragraph's numbering (`_hwpx_numberings`) and level
        numbered = hang[1] if len(hang) > 1 else None
        heading = (f'    <hh:heading type="NUMBER" idRef="{numbered[0]}" level="{numbered[1]}"/>\n'
                   if numbered else '    <hh:heading type="NONE" idRef="0" level="0"/>\n')
        items.append(
            f'   <hh:paraPr id="{pid}" tabPrIDRef="0" condense="0" fontLineHeight="0"'
            ' snapToGrid="1" suppressLineNumbers="0" checked="0">\n'
            f'    <hh:align horizontal="{align}" vertical="BASELINE"/>\n'
            + heading +
            '    <hh:breakSetting breakLatinWord="KEEP_WORD" breakNonLatinWord="KEEP_WORD"'
            f' widowOrphan="0" keepWithNext="{1 if pid in (1, 2) else 0}" keepLines="0" pageBreakBefore="0"'
            ' lineWrap="BREAK"/>\n'
            '    <hh:autoSpacing eAsianEng="0" eAsianNum="0"/>\n'
            "    <hp:switch>"
            '<hp:case hp:required-namespace="http://www.hancom.co.kr/hwpml/2016/HwpUnitChar">'
            f"{margin(intent, left, prev, nxt, 1, line_spacing)}</hp:case>"
            f"<hp:default>{margin(intent, left, prev, nxt, 2, line_spacing)}</hp:default>"
            "</hp:switch>\n"
            "   </hh:paraPr>"
        )
    return (
        f'  <hh:paraProperties itemCnt="{len(items)}">\n'
        + "\n".join(items)
        + "\n  </hh:paraProperties>"
    )


#: a numbered list's levels as 한글 writes them: 1. / 1) / (1)
_HWPX_NUMBER_LEVELS = ("^1.", "^2)", "(^3)")


def _hwpx_numberings(count: int) -> str:
    """`count` numbering definitions (ids from 1), one per numbered list, so each list starts
    from 1 and 한글 renumbers it as items come and go; `` for none."""
    if not count:
        return ""
    heads = "".join(
        f'<hh:paraHead start="1" level="{level + 1}" align="LEFT" useInstWidth="1"'
        ' autoIndent="1" widthAdjust="0" textOffsetType="PERCENT" textOffset="50"'
        f' numFormat="DIGIT" charPrIDRef="4294967295" checkable="0">{text}</hh:paraHead>'
        for level, text in enumerate(_HWPX_NUMBER_LEVELS)
    )
    items = "".join(f'   <hh:numbering id="{n}" start="0">{heads}</hh:numbering>\n'
                    for n in range(1, count + 1))
    return f'  <hh:numberings itemCnt="{count}">\n{items}  </hh:numberings>\n'


def _hwpx_escape(text: str) -> str:
    return (text or "").replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


#: 머리말·꼬리말 area, 10 mm
_HWPX_FURNITURE = round(10 * 7200 / 25.4)


def _hwpx_text_width(page_settings: dict | None = None) -> int:
    """Text column width in HWPUNIT."""
    margins = (page_settings or {}).get("margins")
    margins = margins if isinstance(margins, dict) else {}

    def side(name: str) -> float:
        try:
            return max(10.0, min(35.0, float(margins.get(name, 30))))
        except (TypeError, ValueError):
            return 30.0

    return 59528 - round(side("left") * 7200 / 25.4) - round(side("right") * 7200 / 25.4)


def _hwpx_secpr(page_settings: dict | None = None) -> str:
    """OWPML section properties (A4, margins, header, page numbers); required for sized pictures."""
    settings = page_settings or {}
    margins = settings.get("margins") if isinstance(settings.get("margins"), dict) else {}

    def unit(name: str, fallback: float) -> int:
        try:
            value = max(10.0, min(35.0, float(margins.get(name, fallback))))
        except (TypeError, ValueError):
            value = fallback
        return round(value * 7200 / 25.4)

    first_header = "0" if bool(settings.get("firstPageHeader", False)) else "1"
    hide_page_number = "1" if str(settings.get("pageNumbers") or "page-total") == "none" else "0"
    # Hancom body spans `top + header` to `bottom + footer`: margin split between them
    top, bottom = unit("top", 20), unit("bottom", 15)
    header, footer = min(_HWPX_FURNITURE, top // 2), min(_HWPX_FURNITURE, bottom // 2)
    return (
        '<hp:secPr id="" textDirection="HORIZONTAL" spaceColumns="1134" tabStop="8000"'
        ' tabStopVal="4000" tabStopUnit="HWPUNIT" outlineShapeIDRef="0" memoShapeIDRef="0"'
        ' textVerticalWidthHead="0" masterPageCnt="0">'
        '<hp:grid lineGrid="0" charGrid="0" wonggojiFormat="0"/>'
        '<hp:startNum pageStartsOn="BOTH" page="0" pic="0" tbl="0" equation="0"/>'
        f'<hp:visibility hideFirstHeader="{first_header}" hideFirstFooter="0" hideFirstMasterPage="0"'
        f' border="SHOW_ALL" fill="SHOW_ALL" hideFirstPageNum="{hide_page_number}" hideFirstEmptyLine="0"'
        ' showLineNumber="0"/>'
        '<hp:pagePr landscape="WIDELY" width="59528" height="84188" gutterType="LEFT_ONLY">'
        f'<hp:margin header="{header}" footer="{footer}" gutter="0"'
        f' left="{unit("left", 30)}" right="{unit("right", 30)}"'
        f' top="{top - header}" bottom="{bottom - footer}"/></hp:pagePr>'
        "</hp:secPr>"
    )


#: Hancom reads pixels at 96 DPI regardless of metadata: 75 HWPUNIT each
_HWPUNIT_PER_PIXEL = 75

_HWPX_MAX_WIDTH = 59528 - 8504 * 2
_HWPX_MAX_HEIGHT = int(170 / 25.4 * 7200)

#: `binaryItemIDRef` resolves to the `<opf:item>` id in `content.hpf`
_HWPX_PIC = (
    '<hp:pic id="{n}" zOrder="0" numberingType="PICTURE" textWrap="SQUARE"'
    ' textFlow="BOTH_SIDES" lock="0" dropcapstyle="None" href="" groupLevel="0"'
    ' instid="{n}" reverse="0">'
    '<hp:offset x="0" y="0"/>'
    '<hp:orgSz width="{w}" height="{h}"/>'
    '<hp:curSz width="{w}" height="{h}"/>'
    '<hp:flip horizontal="0" vertical="0"/>'
    '<hp:rotationInfo angle="0" centerX="{cx}" centerY="{cy}" rotateimage="1"/>'
    "<hp:renderingInfo>"
    '<hc:transMatrix e1="1" e2="0" e3="0" e4="0" e5="1" e6="0"/>'
    '<hc:scaMatrix e1="1" e2="0" e3="0" e4="0" e5="1" e6="0"/>'
    '<hc:rotMatrix e1="1" e2="0" e3="0" e4="0" e5="1" e6="0"/>'
    "</hp:renderingInfo>"
    '<hp:imgRect><hc:pt0 x="0" y="0"/><hc:pt1 x="{w}" y="0"/>'
    '<hc:pt2 x="{w}" y="{h}"/><hc:pt3 x="0" y="{h}"/></hp:imgRect>'
    '<hp:imgClip left="0" right="{dw}" top="0" bottom="{dh}"/>'
    '<hp:inMargin left="0" right="0" top="0" bottom="0"/>'
    '<hp:imgDim dimwidth="{dw}" dimheight="{dh}"/>'
    '<hc:img binaryItemIDRef="{ref}" bright="0" contrast="0" effect="REAL_PIC" alpha="0"/>'
    "<hp:effects/>"
    '<hp:sz width="{w}" widthRelTo="ABSOLUTE" height="{h}" heightRelTo="ABSOLUTE" protect="0"/>'
    '<hp:pos treatAsChar="1" affectLSpacing="0" flowWithText="1" allowOverlap="0"'
    ' holdAnchorAndSO="0" vertRelTo="PARA" horzRelTo="PARA" vertAlign="TOP"'
    ' horzAlign="LEFT" vertOffset="0" horzOffset="0"/>'
    '<hp:outMargin left="0" right="0" top="0" bottom="0"/>'
    "</hp:pic>"
)


def _hwpx_picture(index: int, data: bytes) -> str:
    """Picture paragraph; `imgDim`/`imgClip` in source pixels, sizes on the page."""
    try:
        with PIL.Image.open(io.BytesIO(data)) as picture:
            pixels_wide, pixels_high = picture.size
    except Exception:  # noqa: BLE001 — an unreadable picture gets a plain box
        pixels_wide, pixels_high = 480, 320
    native_w = max(1, pixels_wide) * _HWPUNIT_PER_PIXEL
    native_h = max(1, pixels_high) * _HWPUNIT_PER_PIXEL
    scale = min(1.0, _HWPX_MAX_WIDTH / native_w, _HWPX_MAX_HEIGHT / native_h)
    width, height = int(native_w * scale), int(native_h * scale)
    return (
        '<hp:p paraPrIDRef="5" styleIDRef="0"><hp:run charPrIDRef="0">'
        + _HWPX_PIC.format(
            n=index,
            ref=f"image{index}",
            w=width,
            h=height,
            dw=native_w,
            dh=native_h,
            cx=width // 2,
            cy=height // 2,
        )
        + "<hp:t/></hp:run></hp:p>"
    )


def _hwpx_para(text: str, para_pr: int, char_pr: int = 0) -> str:
    """One `<hp:p>`; empty runs need `<hp:t/>` or Hancom drops the line."""
    return (
        f'<hp:p paraPrIDRef="{para_pr}" styleIDRef="0">'
        f'<hp:run charPrIDRef="{char_pr}">'
        f"<hp:t>{_hwpx_escape(text)}</hp:t>"
        f"</hp:run></hp:p>"
    )


def _hwpx_auto_number(kind: str) -> str:
    """A live page number (`PAGE`) or page count (`TOTAL_PAGE`) in a run."""
    return (
        '<hp:run charPrIDRef="5"><hp:ctrl>'
        f'<hp:autoNum num="1" numType="{kind}">'
        '<hp:autoNumFormat type="DIGIT" userChar="" prefixChar="" suffixChar="" supscript="0"/>'
        "</hp:autoNum></hp:ctrl></hp:run>"
    )


def _hwpx_page_furniture(title: str, page_settings: dict | None) -> str:
    """Header, footer and page-number controls; 「현재 / 전체」 is a live page and page count."""
    if not page_settings:
        return ""
    header = _page_header(page_settings, title)
    footer = str(page_settings.get("footer") or "").strip()
    numbering = str(page_settings.get("pageNumbers") or "page-total")
    # current / total in the footer; Hancom's page-number control draws the page alone
    count = (
        '<hp:p paraPrIDRef="5" styleIDRef="0">'
        + _hwpx_auto_number("PAGE")
        + '<hp:run charPrIDRef="5"><hp:t> / </hp:t></hp:run>'
        + _hwpx_auto_number("TOTAL_PAGE")
        + "</hp:p>"
        if numbering == "page-total"
        else ""
    )

    def control(kind: str, text: str, identifier: int, extra: str = "") -> str:
        if not text and not extra:
            return ""
        paragraph = (_hwpx_para(text, 3, 5) if text else "") + extra
        return (
            f'<hp:ctrl><hp:{kind} id="{identifier}" applyPageType="BOTH">'
            '<hp:subList id="" textDirection="HORIZONTAL" lineWrap="BREAK"'
            ' vertAlign="TOP" linkListIDRef="0" linkListNextIDRef="0"'
            ' textWidth="0" textHeight="0" hasTextRef="0" hasNumRef="0">'
            f"{paragraph}</hp:subList></hp:{kind}></hp:ctrl>"
        )

    page_number = (
        '<hp:ctrl><hp:pageNum pos="BOTTOM_RIGHT" formatType="DIGIT" sideChar=""/></hp:ctrl>'
        if numbering == "page"
        else ""
    )
    return (
        control("header", header, 10001)
        + control("footer", footer, 10002, count)
        + page_number
    )


_HWPX_COLUMN: contextvars.ContextVar[int] = contextvars.ContextVar(
    "hwpx_column", default=_HWPX_TEXT_WIDTH
)
_HWPX_CHAR: contextvars.ContextVar[int] = contextvars.ContextVar(
    "hwpx_char", default=_HWPX_BODY_CHAR
)


def _hwpx_table(
    rows: richtext.Grid | list[list[str]],
    *,
    char_pr: int = 0,
    head_char_pr: int = 1,
    widths: list[int] | None = None,
    cell_para_pr: int | list[int] = 7,
    header_row: bool = True,
    figure_para_pr: int | None = None,
    cell_char_pr: list[int] | None = None,
    border_fill: int = 2,
    title_char_pr: int | None = None,
) -> str:
    """GFM table as an OWPML table paragraph; child order load-bearing; raises for line fallback.
    `title_char_pr`: each cell's first line in that shape (a card's or box's title in bold)."""
    grid = _export_grid(rows)
    if not grid.rows:
        raise ValueError("빈 표")
    kept = grid.flat()
    cols = grid.width
    if cols < 1 or cols > 12:
        raise ValueError(f"열이 {cols}개")
    text_width = _HWPX_COLUMN.get()
    # exact text width; rounding remainder shows
    weights = (widths or _column_weights(kept, cols, text_width))[:cols]
    weights += [1] * (cols - len(weights))
    total = sum(weights) or cols
    room = max(0, text_width - cols * _HWPX_CELL_MARGIN * 2)
    column_widths = [_HWPX_CELL_MARGIN * 2 + room * w // total for w in weights]
    column_widths[-1] += text_width - sum(column_widths)
    numeric = _numeric_columns(kept) if figure_para_pr is not None and header_row else set()

    # declared row heights place and split the table (rhwp trusts them)
    em = _HWPX_CHAR.get()
    pitch = em * _HWPX_LINE_SPACING // 100

    def lines(text: str, width: int) -> int:
        room = max(em, width - _HWPX_CELL_MARGIN * 2)
        return sum(
            max(1, math.ceil(_ems(_strip_inline(line)) * em / room))
            for line in text.split("\n")
        )

    row_heights = [_HWPX_ROW_HEIGHT] * len(grid.rows)
    taken: set[tuple[int, int]] = set()
    for r, row in enumerate(grid.rows):
        column = 0
        for cell in row:
            while (r, column) in taken:
                column += 1
            if column >= cols:
                break
            across = min(cell.colspan, cols - column)
            down = min(cell.rowspan, len(grid.rows) - r)
            for dr in range(down):
                for dc in range(across):
                    taken.add((r + dr, column + dc))
            if down == 1:
                width = sum(column_widths[column : column + across])
                need = lines(cell.text, width) * pitch + _HWPX_CELL_MARGIN * 2
                row_heights[r] = max(row_heights[r], need)
            column += across

    body: list[str] = []
    #: merge-covered addresses; OWPML wants them absent
    covered: set[tuple[int, int]] = set()
    for r, row in enumerate(grid.rows):
        cells: list[str] = []
        column = 0
        for cell in row:
            while (r, column) in covered:
                column += 1
            if column >= cols:
                break
            across = min(cell.colspan, cols - column)
            down = min(cell.rowspan, len(grid.rows) - r)
            for dr in range(down):
                for dc in range(across):
                    if (dr, dc) != (0, 0):
                        covered.add((r + dr, column + dc))
            head = r == 0 and header_row
            fill = 3 if head else border_fill
            shape = cell_para_pr[column] if isinstance(cell_para_pr, list) else cell_para_pr
            if column in numeric and across == 1:
                shape = figure_para_pr
            lines = [_strip_inline(line) for line in cell.text.split("\n")] or [""]
            char = head_char_pr if head else char_pr
            if cell_char_pr is not None and column < len(cell_char_pr):
                char = cell_char_pr[column]
            para = "".join(
                _hwpx_para(line, shape,
                           title_char_pr if title_char_pr is not None and at == 0 else char)
                for at, line in enumerate(lines)
            )
            width = sum(column_widths[column : column + across])
            cells.append(
                f'<hp:tc name="" header="{1 if head else 0}" hasMargin="1" protect="0"'
                f' editable="0" dirty="0" borderFillIDRef="{fill}">'
                '<hp:subList id="" textDirection="HORIZONTAL" lineWrap="BREAK"'
                ' vertAlign="TOP" linkListIDRef="0" linkListNextIDRef="0" textWidth="0"'
                ' textHeight="0" hasTextRef="0" hasNumRef="0">'
                f"{para}"
                "</hp:subList>"
                f'<hp:cellAddr colAddr="{column}" rowAddr="{r}"/>'
                f'<hp:cellSpan colSpan="{across}" rowSpan="{down}"/>'
                f'<hp:cellSz width="{width}" height="{sum(row_heights[r : r + down])}"/>'
                f'<hp:cellMargin left="{_HWPX_CELL_MARGIN}" right="{_HWPX_CELL_MARGIN}"'
                f' top="{_HWPX_CELL_MARGIN}" bottom="{_HWPX_CELL_MARGIN}"/>'
                "</hp:tc>"
            )
            column += across
        body.append("<hp:tr>" + "".join(cells) + "</hp:tr>")

    height = sum(row_heights)
    # inline tables never split (rhwp drops rows): tall ones anchored, head row repeated
    inline = "1" if height <= _HWPX_INLINE_TABLE else "0"
    table = (
        f'<hp:tbl id="0" zOrder="0" numberingType="TABLE" textWrap="TOP_AND_BOTTOM"'
        ' textFlow="BOTH_SIDES" lock="0" dropcapstyle="None" pageBreak="CELL"'
        f' repeatHeader="1" rowCnt="{len(grid.rows)}" colCnt="{cols}" cellSpacing="0"'
        ' borderFillIDRef="1" noAdjust="0">'
        f'<hp:sz width="{text_width}" widthRelTo="ABSOLUTE" height="{height}"'
        ' heightRelTo="ABSOLUTE" protect="0"/>'
        f'<hp:pos treatAsChar="{inline}" affectLSpacing="0" flowWithText="1" allowOverlap="0"'
        ' holdAnchorAndSO="0" vertRelTo="PARA" horzRelTo="COLUMN" vertAlign="TOP"'
        ' horzAlign="LEFT" vertOffset="0" horzOffset="0"/>'
        '<hp:outMargin left="0" right="0" top="0" bottom="283"/>'
        f'<hp:inMargin left="{_HWPX_CELL_MARGIN}" right="{_HWPX_CELL_MARGIN}"'
        f' top="{_HWPX_CELL_MARGIN}" bottom="{_HWPX_CELL_MARGIN}"/>' + "".join(body) + "</hp:tbl>"
    )
    return f'<hp:p paraPrIDRef="3" styleIDRef="0"><hp:run charPrIDRef="{char_pr}">{table}</hp:run></hp:p>'
