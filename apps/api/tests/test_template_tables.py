"""Table columns in document templates: figures right, words left."""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from app.services import design_templates, table_figures

_DOCS = sorted(t.id for t in design_templates.all_templates() if t.id.startswith("doc-"))
_FOLDERS = Path(design_templates.__file__).resolve().parents[1] / "design_templates"


def test_no_document_template_sets_a_column_right_by_its_position() -> None:
    for template_id in _DOCS:
        path = _FOLDERS / template_id / "design.css"
        css = re.sub(
            r"/\*.*?\*/", "", path.read_text(encoding="utf-8") if path.exists() else "", flags=re.S
        )
        for rule in re.findall(r"([^{}]+)\{([^}]*)\}", css):
            if "text-align: right" in rule[1] and re.search(r"t[dh]:(?:not|last|nth)", rule[0]):
                pytest.fail(f"{template_id}: {rule[0].strip()} right-aligns by position")


def test_mark_html_marks_figures_and_totals_only() -> None:
    marked = table_figures.mark_html(
        "<table><thead><tr><th>기준</th><th>A사</th><th>금액</th></tr></thead><tbody>"
        "<tr><td>재택</td><td>주 3일</td><td>1,000원</td></tr>"
        "<tr><td>합계</td><td>가능</td><td>1,000원</td></tr></tbody></table>"
    )
    assert "<th>A사</th>" in marked and "<td>주 3일</td>" in marked
    assert '<th class="fig">금액</th>' in marked and '<td class="fig">1,000원</td>' in marked
    assert '<tr class="total"><td>합계</td>' in marked
    # A head block's field table is labels beside values, never figures.
    fields = (
        '<table class="tb-fields"><tr><th>조</th><td>3</td></tr>'
        "<tr><th>a</th><td>4</td></tr></table>"
    )
    assert table_figures.mark_html(fields) == fields
