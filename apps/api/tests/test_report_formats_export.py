"""Document head and heading numbers in every export of a purpose format."""

from __future__ import annotations

import io
import json
import re
import zipfile
from pathlib import Path
from xml.etree import ElementTree

import pytest
from pypdf import PdfReader

from app.services import doc_formats, placeholders, report_export

SECTIONS = [
    {
        "id": "s1",
        "heading": "서론",
        "level": 1,
        "content": "본문 한 문단.\n\n### 배경\n\n내용.\n\n### 목적\n\n내용.",
    },
    {"id": "s2", "heading": "결론", "level": 1, "content": "마무리."},
]

#: (format id, request the values come from, the model's answer)
CASES = {
    "cover": (
        "term",
        "회로이론 기말 리포트, 담당교수 김교수, 제출일 2026-10-02",
        {"fields": {"과목": "회로이론", "담당교수": "김교수", "제출일": "2026-10-02"}},
    ),
    "header": (
        "incident",
        "장애 보고서. 심각도 SEV2, 작성자 박운영",
        {"fields": {"심각도": "SEV2", "작성자": "박운영"}},
    ),
    "memo": (
        "official",
        "공문. 수신 각 학과장, 발신 교무처",
        {"fields": {"수신": "각 학과장", "발신": "교무처"}},
    ),
    "press": (
        "press",
        "보도자료. 배포일 2026-10-04, 문의처 홍보팀",
        {"fields": {"배포일": "2026-10-04", "문의처": "홍보팀"}, "subtitle": "부제"},
    ),
    "paper": (
        "paper",
        "논문 초안. 저자 이연구, 소속 단국대학교",
        {"fields": {"저자": "이연구", "소속": "단국대학교"}, "keywords": ["검색", "요약"]},
    ),
}

#: The headings each numbering style writes for SECTIONS.
NUMBERED = {
    "decimal": ["1. 서론", "1.1 배경", "1.2 목적", "2. 결론"],
    "roman": ["I. 서론", "A. 배경", "B. 목적", "II. 결론"],
    "korean": ["1. 서론", "가. 배경", "나. 목적", "2. 결론"],
    "official": ["1. 서론", "가. 배경", "나. 목적", "2. 결론"],
}


def _block(head: str) -> dict:
    format_id, request, answer = CASES[head]
    block = doc_formats.title_block(doc_formats.BY_ID[format_id], answer, request)
    assert block["head"] == head
    return block


def _text(kind: str, title: str, sections: list[dict], block: dict | None) -> str:
    """The exported file's text, whitespace folded."""
    if kind == "pdf":
        data = report_export.pdf.to_pdf(title, sections, title_block=block)
        text = "\n".join(page.extract_text() or "" for page in PdfReader(io.BytesIO(data)).pages)
    else:
        writer = report_export.docx.to_docx if kind == "docx" else report_export.hwpx.to_hwpx
        part = "word/document.xml" if kind == "docx" else "Contents/section0.xml"
        archive = zipfile.ZipFile(io.BytesIO(writer(title, sections, title_block=block)))
        xml = archive.read(part).decode()
        ElementTree.fromstring(xml)  # well-formed, or Word and Hancom refuse the file
        tag = "w:p" if kind == "docx" else "hp:p"
        # One line per paragraph; a paragraph's runs joined as they print.
        lines = []
        for paragraph in re.findall(rf"<{tag}[ >].*?</{tag}>", xml, re.S):
            runs = re.findall(r"<(?:w|hp):t(?: [^>]*)?>([^<]*)</(?:w|hp):t>", paragraph)
            lines.append("".join(runs))
        text = "\n".join(lines)
    return re.sub(r"[ \t ]+", " ", text)


@pytest.mark.parametrize("kind", ["docx", "pdf", "hwpx"])
@pytest.mark.parametrize("head", list(CASES))
def test_each_head_type_carries_its_fields_and_numbers(head: str, kind: str):
    block = _block(head)
    text = _text(kind, "시험 문서", SECTIONS, block)

    assert "시험 문서" in text
    for label, value in block["fields"]:
        # A paper names its authors and affiliation without the labels.
        if not (head == "paper" and value):
            assert label in text, (label, kind)
        if value:
            assert value in text, (value, kind)
    # A value the request never gave is a blank named by its field — never invented.
    blanks = [label for label, value in block["fields"] if not value]
    assert blanks
    assert any(doc_formats.blank(label) in text for label in blanks), (blanks, kind)

    if block["numbering"] == "none":
        assert "1. 서론" not in text and "서론" in text
    else:
        for heading in NUMBERED[block["numbering"]]:
            assert heading in text, (heading, kind)

    if head == "press":
        assert "보도자료" in text and "부제" in text
    if head == "memo":
        assert "제목" in text
    if head == "paper":
        assert "초록" in text and "핵심어" in text and "검색, 요약" in text


@pytest.mark.parametrize("kind", ["docx", "pdf", "hwpx"])
def test_a_document_without_a_title_block_is_unnumbered(kind: str):
    text = _text(kind, "시험 문서", SECTIONS, None)
    for heading in ("서론", "배경", "목적", "결론"):
        assert heading in text
    for numbered in ("1. 서론", "1.1 배경", "I. 서론", "가. 배경"):
        assert numbered not in text
    assert not placeholders.found([text])


def test_no_title_block_leaves_the_files_as_they_were():
    plain = zipfile.ZipFile(io.BytesIO(report_export.docx.to_docx("제목", SECTIONS)))
    empty = zipfile.ZipFile(
        io.BytesIO(report_export.docx.to_docx("제목", SECTIONS, title_block={}))
    )
    assert plain.read("word/document.xml") == empty.read("word/document.xml")
    plain = zipfile.ZipFile(io.BytesIO(report_export.hwpx.to_hwpx("제목", SECTIONS)))
    empty = zipfile.ZipFile(
        io.BytesIO(report_export.hwpx.to_hwpx("제목", SECTIONS, title_block=None))
    )
    assert plain.read("Contents/section0.xml") == empty.read("Contents/section0.xml")


def test_a_cover_head_owns_page_one():
    """A cover page: label, title and the head table alone on page one, the title on its
    upper third, the table narrower than the text; the first section opens page two."""
    data = report_export.pdf.to_pdf("시험 문서", SECTIONS, title_block=_block("cover"))
    pdf = PdfReader(io.BytesIO(data))
    first, second = (pdf.pages[0].extract_text() or ""), (pdf.pages[1].extract_text() or "")
    assert "대학 과제 리포트" in first and "시험 문서" in first and "담당교수" in first
    assert "서론" not in first and "1. 서론" in second
    lines: list[tuple[float, str]] = []

    def visit(text, cm, tm, _font, _size):
        if text.strip():  # the text's baseline on the page: the text matrix in the CTM
            lines.append((tm[4] * cm[1] + tm[5] * cm[3] + cm[5], text.strip()))

    pdf.pages[0].extract_text(visitor_text=visit)
    height = float(pdf.pages[0].mediabox.height)
    title_at = next(y for y, text in lines if "시험 문서" in text)
    assert 0.58 < title_at / height < 0.72  # 28–42 % down the sheet

    docx = (
        zipfile.ZipFile(
            io.BytesIO(
                report_export.docx.to_docx("시험 문서", SECTIONS, title_block=_block("cover"))
            )
        )
        .read("word/document.xml")
        .decode()
    )
    head = docx[: docx.index("서론")]
    assert 'w:type="page"' in head
    assert head.index("대학 과제 리포트") < head.index("시험 문서") < head.index("담당교수")
    wide = re.search(r'<w:tblW [^>]*w:w="(\d+)"', head)
    assert wide and int(wide.group(1)) < 0.7 * 9638  # A4 less 2 cm margins, in twips

    hwpx = (
        zipfile.ZipFile(
            io.BytesIO(
                report_export.hwpx.to_hwpx("시험 문서", SECTIONS, title_block=_block("cover"))
            )
        )
        .read("Contents/section0.xml")
        .decode()
    )
    head = hwpx[: hwpx.index("서론")]
    assert 'pageBreak="1"' in head
    assert 'borderFillIDRef="6"' in head  # the accent bar
    assert 'horzAlign="CENTER"' in head  # the head table, centred


def test_the_web_mirror_is_the_same_table():
    source = (
        Path(__file__).resolve().parents[3] / "apps/web/src/components/report/docFormats.ts"
    ).read_text(encoding="utf-8")
    table = re.search(r"/\* wire:begin \*/(.*?)/\* wire:end \*/", source, re.S)
    assert table, "docFormats.ts must keep the table between wire markers"
    assert json.loads(table.group(1)) == doc_formats.wire()
    assert "export { blankFor }" in source
    # The web marks the same placeholders the checks count.
    mirror = (Path(__file__).resolve().parents[3] / "apps/web/src/lib/placeholders.ts").read_text(
        encoding="utf-8")
    assert f"/{placeholders.PLACEHOLDER.pattern}/g" in mirror
