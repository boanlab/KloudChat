"""The design-system layer: token normalisation, what reaches the model, what the exporters draw."""

from __future__ import annotations

import io
import re
import zipfile

import pytest
from conftest import both_passes
from fastapi import HTTPException

from app.models.chat import SessionKind
from app.models.user import User
from app.models.workspace import DesignSystem, Project
from app.routers import workspace as workspace_router
from app.services import deck as deck_service
from app.services import deck_export, design, imagegen, report_export
from app.services.workspace_context import _load_design_system

# ── tokens ─────────────────────────────────────────────────────────────


def test_absent_tokens_are_the_previous_defaults():
    assert design.normalise_tokens(None) == design.DEFAULT_TOKENS
    # The deck exporter's own default accent.
    assert design.DEFAULT_TOKENS["accent"] == deck_service.looks._ACCENT


def test_a_bad_field_falls_back_without_taking_the_good_ones_with_it():
    tokens = design.normalise_tokens({"accent": "#0F766E", "ink": "not-a-colour", "font": "comic"})
    assert tokens["accent"] == "#0f766e"
    assert tokens["ink"] == design.DEFAULT_TOKENS["ink"]
    assert tokens["font"] == design.DEFAULT_TOKENS["font"]


def test_unknown_craft_keys_are_dropped_rather_than_stored():
    assert design.craft_keys(["typography", "wharrgarbl", "typography"]) == ["typography"]


@pytest.mark.parametrize(
    ("prompt", "expected"),
    [
        ("투자 심사용으로 강렬한 피치 덱을 만들어 줘", "poster"),
        ("여백이 넓고 절제된 학술 보고서", "minimal"),
        ("분기 실적 보고서를 만들어 줘", "editorial"),
    ],
)
def test_a_stated_visual_direction_reaches_the_first_draft(prompt, expected):
    assert design.visual_style_for(prompt) == expected


# ── what reaches the model ─────────────────────────────────────────────


def _system(**kwargs) -> DesignSystem:
    return DesignSystem(owner_id="u1", name="문서용", **kwargs)


def test_a_tokens_only_design_says_nothing_to_the_model():
    """A design with tokens and no rules adds nothing to the prompt."""
    assert design.prompt_block(_system(tokens={"accent": "#0f766e"}), SessionKind.report) == ""


def test_craft_reaches_only_the_surfaces_it_can_act_on():
    row = _system(craft=["restraint", "typography"])
    report = design.prompt_block(row, SessionKind.report)
    chat = design.prompt_block(row, SessionKind.chat)

    assert "제목 단계는" in report  # typography
    assert "이모지를 쓰지 않는다" in report  # restraint
    # A chat turn has no headings.
    assert "제목 단계는" not in chat
    assert "이모지를 쓰지 않는다" in chat
    # `image_clause` composes in English; no Korean typography prose.
    assert design.prompt_block(row, SessionKind.image) == ""


def test_the_body_is_carried_under_the_design_systems_name():
    block = design.prompt_block(_system(body="한 문장에 한 사실."), SessionKind.report)
    assert block.startswith("# 디자인 시스템 — 문서용")
    assert "한 문장에 한 사실." in block


def test_no_design_system_adds_no_block():
    assert design.prompt_block(None, SessionKind.report) == ""


# ── image prompts ──────────────────────────────────────────────────────


def test_the_image_prompt_carries_the_colour_and_the_house_style():
    clause = design.image_clause(_system(tokens={"accent": "#7a1f3d"}, image_style="bold graphic"))
    composed = imagegen.compose_prompt("표지 그림", aspect="16:9", style="사진", design=clause)

    assert composed.startswith("표지 그림")
    assert "#7a1f3d" in composed
    assert "bold graphic" in composed
    # Order: the picked chip, the design's instruction, the aspect last.
    assert composed.index("photorealistic") < composed.index("bold graphic")
    # Orientation is stated, not only the ratio.
    assert composed.endswith("aspect ratio 16:9, landscape orientation, wider than it is tall")


def test_an_image_prompt_without_a_design_system_is_unchanged():
    assert imagegen.compose_prompt("표지", aspect="1:1", style="사진") == imagegen.compose_prompt(
        "표지", aspect="1:1", style="사진", design=""
    )


# ── the deck outline ───────────────────────────────────────────────────


class _OutlineClient:
    """Enough of `httpx.AsyncClient` for one outline and one slide."""

    def __init__(self, responses: list[str], posts: list[dict]):
        self.responses = responses
        self.posts = posts

    async def __aenter__(self):
        return self

    async def __aexit__(self, *_args):
        return None

    async def post(self, _path: str, *, json: dict):
        self.posts.append(json)
        return _Payload(self.responses.pop(0))


class _Payload:
    def __init__(self, text: str):
        self._text = text
        self.status_code = 200

    def raise_for_status(self):
        return None

    def json(self):
        return {
            "choices": [{"message": {"content": self._text}}],
            "usage": {"prompt_tokens": 1, "completion_tokens": 1},
        }


async def _run_deck(monkeypatch, tokens):
    responses = [
        (
            '{"title":"검증 발표","subtitle":"부제","theme":"청록",'
            '"slides":[{"title":"검증 발표","layout":"title"},'
            '{"title":"핵심","layout":"bullets"}]}'
        ),
        '{"bullets":["하나","둘"],"notes":"설명"}',
    ]
    posts: list[dict] = []

    async def litellm_config():
        return "http://mock-litellm", "unused"

    monkeypatch.setattr(deck_service.calls.settings_store, "litellm_config", litellm_config)
    monkeypatch.setattr(
        deck_service.calls.httpx, "AsyncClient", lambda **_kwargs: _OutlineClient(responses, posts)
    )
    events = await both_passes(
        deck_service, request="발표 자료를 만들어줘", model="m", api_key="k", tokens=tokens
    )
    return events, posts


@pytest.mark.asyncio
async def test_the_design_systems_accent_replaces_the_models_choice(monkeypatch):
    # Not one of `deck.looks._THEMES`, so a palette colour cannot pass by accident.
    events, posts = await _run_deck(monkeypatch, {"accent": "#7a1f3d", "font": "gothic"})

    deck = next(event for event in events if event["type"] == "deck")
    assert {slide["accent"] for slide in deck["slides"]} == {"#7a1f3d"}
    # the model answered "청록" but was not consulted
    outline_prompt = posts[0]["messages"][-1]["content"]
    assert "theme is one colour name that suits the topic" not in outline_prompt
    assert "청록" not in outline_prompt


@pytest.mark.asyncio
async def test_without_a_design_system_the_model_still_picks_the_colour(monkeypatch):
    events, posts = await _run_deck(monkeypatch, None)

    deck = next(event for event in events if event["type"] == "deck")
    assert {slide["accent"] for slide in deck["slides"]} == {deck_service.looks._THEMES["청록"]}
    assert "theme is one colour name that suits the topic" in posts[0]["messages"][-1]["content"]


# ── exports ────────────────────────────────────────────────────────────

_SLIDES = [
    {"layout": "title", "title": "표지", "body": "부제", "accent": "#7a1f3d"},
    {"layout": "bullets", "title": "본문", "bullets": ["하나", "둘"], "accent": "#7a1f3d"},
]
_SECTIONS = [{"heading": "요약", "content": "본문 한 줄.\n\n- 항목"}]
_TOKENS = {"accent": "#7a1f3d", "ink": "#111827", "muted": "#6b7280", "font": "serif"}


def _pptx_xml(blob: bytes) -> str:
    with zipfile.ZipFile(io.BytesIO(blob)) as archive:
        return "".join(
            archive.read(name).decode("utf-8", "replace")
            for name in archive.namelist()
            if name.startswith("ppt/slides/slide")
        )


def _pptx_parts(blob: bytes) -> dict[str, bytes]:
    """Package contents without ZIP member timestamps."""
    with zipfile.ZipFile(io.BytesIO(blob)) as archive:
        return {name: archive.read(name) for name in archive.namelist()}


#: reportlab stamps a creation date and document id into every file; stripped for comparison.
_PDF_STAMPS = re.compile(rb"/(?:CreationDate|ModDate)\s*\([^)]*\)|/ID\s*\[[^]]*\]")


def _drawn(blob: bytes) -> bytes:
    return _PDF_STAMPS.sub(b"", blob)


def test_a_deck_without_a_design_system_exports_exactly_what_it_did_before():
    """A deck with no design system exports byte-identically to the default."""
    assert _pptx_parts(deck_export.pptx.to_pptx("제목", _SLIDES)) == _pptx_parts(
        deck_export.pptx.to_pptx("제목", _SLIDES, tokens=None)
    )
    assert _drawn(deck_export.pdf.to_pdf("제목", _SLIDES)) == _drawn(
        deck_export.pdf.to_pdf("제목", _SLIDES, tokens=None)
    )


def test_the_design_systems_face_reaches_powerpoint():
    plain = _pptx_xml(deck_export.pptx.to_pptx("제목", _SLIDES))
    styled = _pptx_xml(deck_export.pptx.to_pptx("제목", _SLIDES, tokens=_TOKENS))

    assert "맑은 고딕" in plain and "바탕" not in plain
    assert "바탕" in styled and "Georgia" in styled
    # Ink follows the design too, not only the typeface.
    assert "111827" in styled


def test_the_deck_pdf_changes_only_when_a_design_system_is_given():
    assert _drawn(deck_export.pdf.to_pdf("제목", _SLIDES)) != _drawn(
        deck_export.pdf.to_pdf("제목", _SLIDES, tokens=_TOKENS)
    )


def test_one_deck_can_export_in_three_distinct_visual_styles():
    base = {**_TOKENS}
    editorial = _pptx_xml(
        deck_export.pptx.to_pptx("제목", _SLIDES, tokens={**base, "visualStyle": "editorial"})
    )
    poster = _pptx_xml(
        deck_export.pptx.to_pptx("제목", _SLIDES, tokens={**base, "visualStyle": "poster"})
    )
    minimal = _pptx_xml(
        deck_export.pptx.to_pptx("제목", _SLIDES, tokens={**base, "visualStyle": "minimal"})
    )

    assert len({editorial, poster, minimal}) == 3
    assert "F7F3ED" in poster  # warm paper and a vertical accent rail
    assert "F7F3ED" not in editorial
    assert (
        len(
            {
                _drawn(
                    deck_export.pdf.to_pdf("제목", _SLIDES, tokens={**base, "visualStyle": style})
                )
                for style in ("editorial", "poster", "minimal")
            }
        )
        == 3
    )


def test_one_report_can_export_in_three_distinct_visual_styles():
    docx_files = [
        report_export.docx.to_docx("제목", _SECTIONS, tokens={**_TOKENS, "visualStyle": style})
        for style in ("editorial", "poster", "minimal")
    ]
    document_xml = []
    for blob in docx_files:
        with zipfile.ZipFile(io.BytesIO(blob)) as archive:
            document_xml.append(archive.read("word/document.xml"))
    assert len(set(document_xml)) == 3
    assert b'w:fill="7a1f3d"' in document_xml[1]
    assert (
        len(
            {
                _drawn(
                    report_export.pdf.to_pdf(
                        "제목", _SECTIONS, tokens={**_TOKENS, "visualStyle": style}
                    )
                )
                for style in ("editorial", "poster", "minimal")
            }
        )
        == 3
    )
    hwpx_headers = []
    for visual_style in ("editorial", "poster", "minimal"):
        built = report_export.hwpx.to_hwpx(
            "제목", _SECTIONS, tokens={**_TOKENS, "visualStyle": visual_style}
        )
        with zipfile.ZipFile(io.BytesIO(built)) as archive:
            hwpx_headers.append(archive.read("Contents/header.xml"))
    assert len(set(hwpx_headers)) == 3
    assert b'height="2400" textColor="#FFFFFF" shadeColor="#7a1f3d"' in hwpx_headers[1]


def test_report_headings_take_the_accent_and_the_body_stays_black():
    with zipfile.ZipFile(
        io.BytesIO(report_export.hwpx.to_hwpx("제목", _SECTIONS, tokens=_TOKENS))
    ) as archive:
        header = archive.read("Contents/header.xml").decode()

    # Title (id 2) and section heading (id 3) carry it; body (id 0) does not. Heights are
    # the document scale in 1/100 pt.
    from app.services import doc_type

    assert f'id="2" height="{doc_type.hwp("title")}" textColor="#7a1f3d"' in header
    assert f'id="3" height="{doc_type.hwp("h1")}" textColor="#7a1f3d"' in header
    assert f'id="0" height="{doc_type.hwp("body")}" textColor="#000000"' in header


def test_a_report_without_a_design_system_stays_black():
    with zipfile.ZipFile(io.BytesIO(report_export.hwpx.to_hwpx("제목", _SECTIONS))) as archive:
        header = archive.read("Contents/header.xml").decode()
    assert "#7a1f3d" not in header
    assert header.count('textColor="#000000"') == len(report_export.hwpx_parts._HWPX_CHAR_SHAPES)


def test_every_report_format_still_produces_a_file_with_a_design_system():
    assert report_export.pdf.to_pdf("제목", _SECTIONS, tokens=_TOKENS)[:4] == b"%PDF"
    assert report_export.docx.to_docx("제목", _SECTIONS, tokens=_TOKENS)[:2] == b"PK"
    assert report_export.hwpx.to_hwpx("제목", _SECTIONS, tokens=_TOKENS)[:2] == b"PK"


# ── who may wear what ──────────────────────────────────────────────────


class _Rows:
    """`db.get` and nothing else."""

    def __init__(self, rows: dict):
        self.rows = rows

    async def get(self, _model, row_id):
        return self.rows.get(row_id)


def _user(user_id: str) -> User:
    return User(id=user_id, email=f"{user_id}@x.io", password_hash="x", name=user_id)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("owner", "shared", "expected"),
    [("u1", False, None), ("u1", True, None), ("u2", True, None), ("u2", False, 404)],
)
async def test_a_design_system_must_be_one_the_caller_can_see(owner, shared, expected):
    """A design system id from another account is refused."""
    row = DesignSystem(id="d1", owner_id=owner, name="x", shared=shared)
    db = _Rows({"d1": row})

    if expected is None:
        assert await workspace_router._validate_design_system_id(db, _user("u1"), "d1") is None
    else:
        with pytest.raises(HTTPException) as raised:
            await workspace_router._validate_design_system_id(db, _user("u1"), "d1")
        assert raised.value.status_code == expected


@pytest.mark.asyncio
async def test_no_design_system_asked_for_is_not_a_lookup():
    assert await workspace_router._validate_design_system_id(_Rows({}), _user("u1"), None) is None


@pytest.mark.asyncio
async def test_a_look_that_stopped_being_shared_drops_out_rather_than_failing_the_turn():
    """A design system no longer visible drops out without failing the turn."""
    project = Project(id="p1", user_id="u1", name="p", design_system_id="d1")
    unshared = DesignSystem(id="d1", owner_id="u2", name="x", shared=False)

    assert await _load_design_system(_Rows({"d1": unshared}), _user("u1"), project) is None
    # And a deleted one is the same story.
    assert await _load_design_system(_Rows({}), _user("u1"), project) is None


# ── the project column ─────────────────────────────────────────────────


def test_a_project_wears_nothing_by_default():
    """A project has no design system by default."""
    assert Project(user_id="u1", name="p").design_system_id is None


def test_the_outline_picks_a_look_when_nobody_described_one() -> None:
    """The outline call picks `visual_style` from the subject when the request names none."""
    from app.services import deck

    # The look the outline picked is used as is.
    assert deck.looks._theme_style('{"theme": "청록", "style": "포스터형"}') == "poster"
    assert deck.looks._theme_style('{"style": "미니멀"}') == "minimal"
    assert deck.looks._theme_style('{"style": "편집형"}') == "editorial"
    # An unknown name reads as no pick; the caller sets the default.
    assert deck.looks._theme_style('{"style": "무지개"}') == ""
    assert deck.looks._theme_style("{}") == ""


def test_a_request_that_names_a_look_still_wins() -> None:
    """What the person said comes before what the model picked."""
    from app.services import design

    # A look named in the request is read as is.
    assert design.visual_style_for("포스터처럼 강렬하게 만들어 줘") == "poster"
    assert design.visual_style_for("담백하고 절제된 학술 발표") == "minimal"
    # With nothing said it is the default, and the outline fills it in.
    assert design.visual_style_for("전사 교육 계획 발표자료") == "editorial"


def test_a_document_also_picks_its_look_from_the_subject() -> None:
    """A report picks its look by the same rule as a deck."""
    from app.services import report

    assert report.outline._outline_style('{"title": "…", "style": "미니멀"}') == "minimal"
    assert report.outline._outline_style('{"style": "포스터형"}') == "poster"
    assert report.outline._outline_style('{"style": "편집형"}') == "editorial"
    assert report.outline._outline_style('{"style": "없는이름"}') == ""
    assert report.outline._outline_style("{}") == ""


def test_both_surfaces_name_the_looks_the_renderers_know() -> None:
    """Both surfaces name only looks `normalise_tokens` recognises."""
    from app.services import deck, design, report

    # A deck has seven looks; a report the three without a cover.
    assert set(deck.looks._STYLES.values()) == set(design.VISUAL_STYLES)
    assert set(report.outline._STYLES.values()) == {"editorial", "poster", "minimal"}
    assert all(deck.looks._STYLES[name] == value for name, value in report.outline._STYLES.items())
    # A value `normalise_tokens` does not recognise falls back to the default.
    for stored in deck.looks._STYLES.values():
        assert design.normalise_tokens({"visualStyle": stored})["visualStyle"] == stored
