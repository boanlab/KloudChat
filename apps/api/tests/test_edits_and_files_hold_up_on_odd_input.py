"""Document edits, uploads and helpers on input that used to break or misplace them."""

from __future__ import annotations

import io
import json
from types import SimpleNamespace

import pytest
from openpyxl import Workbook, load_workbook
from openpyxl.chart import BarChart, Reference
from openpyxl.worksheet.table import Table

from app.services import (
    agent,
    files,
    governance,
    research,
    sheet_patch,
    skill_import,
    storage,
    web_doc_edit,
)
from app.services.tools.base import Tool, ToolContext, ToolResult


def _report() -> dict:
    return {"sections": [{"id": n, "heading": n, "content": n} for n in "ABCDE"]}


def test_every_op_of_one_call_uses_the_numbers_that_were_read() -> None:
    made = web_doc_edit.apply(_report(), "t", [
        {"op": "delete_section", "section": "s2"},
        {"op": "set_section", "section": "s4", "text": "새 D"},
        {"op": "insert_section", "after": "s4", "heading": "X", "text": "x"},
        {"op": "insert_section", "after": "s4", "heading": "Y", "text": "y"},
    ], deck=False)
    assert [(s["heading"], s["content"]) for s in made.data["sections"]] == [
        ("A", "A"), ("C", "C"), ("D", "새 D"), ("X", "x"), ("Y", "y"), ("E", "E")]
    assert all(set(s) <= {"id", "heading", "content", "level", "status", "format"}
               for s in made.data["sections"])
    with pytest.raises(web_doc_edit.WebDocError):
        web_doc_edit.apply(_report(), "t", [
            {"op": "delete_section", "section": "s2"},
            {"op": "set_section", "section": "s2", "text": "x"}], deck=False)


def test_table_rows_of_one_call_use_the_numbers_that_were_read() -> None:
    deck = {"slides": [{"id": "a", "title": "표", "layout": "table",
                        "rows": [["h"], ["1"], ["2"], ["3"], ["4"]]}]}
    made = web_doc_edit.apply(deck, "t", [
        {"op": "delete_table_row", "slide": "s1", "row": 1},
        {"op": "delete_table_row", "slide": "s1", "row": 3},
        {"op": "set_cell", "slide": "s1", "row": 4, "col": 0, "text": "넷"},
    ], deck=True)
    assert made.data["slides"][0]["rows"] == [["h"], ["2"], ["넷"]]


async def test_a_masked_value_is_never_written_into_a_document() -> None:
    ran: list[dict] = []

    async def run(args: dict, _ctx: ToolContext) -> ToolResult:
        ran.append(args)
        return ToolResult(content="ok")

    tool = Tool(name="report_edit", description="", parameters={}, run=run, label="",
                wants_context=True)
    ctx = SimpleNamespace(request="")
    hidden = sorted(governance.PLACEHOLDERS)[0]
    call = json.dumps({"ops": [{"op": "set_section", "text": f"담당 {hidden}"}]})
    refused = await agent._run_tool(tool, call, ctx, masks={hidden})
    assert refused.failed and hidden in refused.content and not ran
    assert not (await agent._run_tool(tool, call, ctx)).failed


def test_only_a_mask_put_over_a_value_counts() -> None:
    hidden = sorted(governance.PLACEHOLDERS)[0]
    form = f"문의: {hidden}"
    assert agent._masks_added(form, form) == set()
    assert agent._masks_added(f"{form} 010-1234-5678", f"{form} {hidden}") == {hidden}


def test_a_row_added_in_a_call_is_filled_by_its_own_op() -> None:
    deck = {"slides": [{"id": "a", "title": "표", "layout": "table",
                        "rows": [["h", "v"], ["1", "2"], ["3", "4"]]}]}
    added = {"op": "insert_table_row", "slide": "s1", "after": 1, "cells": ["새", "행"]}
    made = web_doc_edit.apply(deck, "t", [added], deck=True)
    assert made.data["slides"][0]["rows"] == [["h", "v"], ["1", "2"], ["새", "행"], ["3", "4"]]
    with pytest.raises(web_doc_edit.WebDocError, match="cells"):
        web_doc_edit.apply(deck, "t", [added, {
            "op": "set_cell", "slide": "s1", "row": 2, "col": 0, "text": "x"}], deck=True)


async def test_a_strict_turn_searches_no_titles_of_its_own(monkeypatch) -> None:
    async def config():
        raise AssertionError("no search is prepared")

    monkeypatch.setattr(research.settings_store, "tools_config", config)
    token = research.ALLOWED.set(research.Allowed(("허용한 질문",)))
    try:
        assert await research.verify_titles(["대외비 문서"]) == {}
    finally:
        research.ALLOWED.reset(token)


@pytest.mark.parametrize("head", [
    "\n".join(["a0: &a0 [x,x,x,x,x,x,x,x]", *(
        f"a{n}: &a{n} [{','.join([f'*a{n - 1}'] * 8)}]" for n in range(1, 8)), "name: *a7"]),
    "name: 2020-99-99", "name: " + "[" * 5000,
])
def test_a_hostile_skill_file_is_refused_not_expanded(head) -> None:
    preview = skill_import.inspect("SKILL.md", f"---\n{head}\n---\nbody".encode())
    assert not preview.ok


def test_a_script_the_parser_gives_up_on_is_a_finding() -> None:
    found = skill_import.scan_script("x=" + "-" * 20000 + "1", file="a.py")
    assert any(f.code == "script_syntax" for f in found)


async def test_the_disk_sweep_leaves_the_services_own_directories(tmp_path) -> None:
    (tmp_path / "branding").mkdir()
    (tmp_path / ("a" * 32)).mkdir()

    class Db:
        async def exec(self, _query):
            return SimpleNamespace(all=lambda: [])

    assert [d.name for d in await storage.orphan_directories(Db(), tmp_path)] == ["a" * 32]


def test_a_long_korean_name_fits_and_keeps_its_type() -> None:
    name = files.safe_name("가" * 200 + ".hwpx")
    assert name.endswith(".hwpx") and len(name.encode()) <= 200
    assert files.safe_name("보고서.pdf") == "보고서.pdf"


def _workbook() -> bytes:
    book = Workbook()
    sheet = book.active
    sheet.title = "실적"
    for row in (["이름", "값"], ["a", 1], ["b", 2], ["c", 3]):
        sheet.append(row)
    sheet.add_table(Table(displayName="T1", ref="A1:B4"))
    chart = BarChart()
    chart.add_data(Reference(sheet, min_col=2, min_row=2, max_row=4))
    sheet.add_chart(chart, "D2")
    out = io.BytesIO()
    book.save(out)
    return out.getvalue()


def _chart_refs(data: bytes) -> str:
    import zipfile

    with zipfile.ZipFile(io.BytesIO(data)) as z:
        return z.read("xl/charts/chart1.xml").decode()


def test_tables_and_charts_follow_inserted_rows() -> None:
    made = sheet_patch.apply(_workbook(), [{"sheet": "실적", "op": "insertRows", "at": 2,
                                            "count": 1}])
    assert load_workbook(io.BytesIO(made))["실적"].tables["T1"].ref == "A1:B5"
    assert "$B$2:$B$5" in _chart_refs(made)
    with pytest.raises(sheet_patch.PatchError, match="table_shape"):
        sheet_patch.apply(_workbook(), [{"sheet": "실적", "op": "deleteRows", "at": 0,
                                         "count": 1}])
    # a table keeps at least one row of data
    with pytest.raises(sheet_patch.PatchError, match="table_shape"):
        sheet_patch.apply(_workbook(), [{"sheet": "실적", "op": "deleteRows", "at": 1,
                                         "count": 3}])


def test_a_pasted_control_character_is_saved_as_a_line_break() -> None:
    made = sheet_patch.apply(_workbook(), [{"sheet": "실적", "r": 1, "c": 0,
                                            "v": "가\x0b나\x01"}])
    assert load_workbook(io.BytesIO(made))["실적"]["A2"].value == "가\n나"


def test_repeated_link_openings_are_read_in_linear_time() -> None:
    import time

    from app.services.output_language import reads_english

    started = time.monotonic()
    assert reads_english("](" * 200_000 + " plain words of an English answer" * 4)
    assert time.monotonic() - started < 2
