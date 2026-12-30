"""User-made document 템플릿 built as DesignTemplate; no user HTML/CSS reaches pages."""

from __future__ import annotations

import dataclasses
import re
from typing import Any

from sqlmodel import col, select

from app.services import design_templates, doc_formats

PREFIX = design_templates.USER_PREFIX
NUMBERINGS = ("decimal", "roman", "korean", "official", "none")
HEADS = ("cover", "header", "memo", "press", "paper", "draft")
LISTS = ("", "gaejo")

MAX_FILLS = 6
MAX_FIELDS = 10
_LIMITS = {
    "name": 60, "description": 200, "category": 20, "example_prompt": 1000,
    "instructions": 8000, "checklist": 4000, "genre": 4000, "form_text": 20000,
    "form_name": 200, "label": 30, "field": 20, "fill": 30,
}
#: control (except tab/newline), zero-width and bidi chars: dropped
_HIDDEN = re.compile(r"[\x00-\x08\x0b-\x1f\x7f​-‏‪-‮⁠-⁩﻿]")


class TemplateError(ValueError):
    """Field the editor may not store; code is the wire detail."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


def plain(raw: Any, limit: int, *, lines: bool = False) -> str:
    """Stored text: hidden chars dropped, bounded; one line unless lines."""
    text = _HIDDEN.sub("", str(raw or ""))
    if lines:
        # kept as written, CRLF → LF
        text = text.replace("\r\n", "\n").replace("\r", "\n")
    else:
        text = " ".join(text.split())
    return text[:limit]


def _format(raw: Any) -> dict[str, Any]:
    data = raw if isinstance(raw, dict) else {}
    label = plain(data.get("label"), _LIMITS["label"])
    fields = [plain(f, _LIMITS["field"]) for f in data.get("fields") or [] if plain(f, 1)]
    if len(fields) > MAX_FIELDS:
        raise TemplateError("template_fields",
                            f"머리 항목은 {MAX_FIELDS}개까지 추가할 수 있습니다.")
    numbering = str(data.get("numbering") or "decimal")
    head = str(data.get("head") or "header")
    lists = str(data.get("lists") or "")
    if numbering not in NUMBERINGS:
        raise TemplateError("template_numbering", "번호 매기기를 선택하세요.")
    if head not in HEADS:
        raise TemplateError("template_head", "머리 모양을 선택하세요.")
    if lists not in LISTS:
        raise TemplateError("template_lists", "목록 모양을 선택하세요.")
    return {"label": label, "fields": list(dict.fromkeys(fields)), "numbering": numbering,
            "head": head, "lists": lists, "closing": bool(data.get("closing")),
            "subtitle": bool(data.get("subtitle"))}


def template_id(row) -> str:
    return f"{PREFIX}{row.id}"


def row_id(template: str | None) -> str:
    return (template or "").removeprefix(PREFIX) if is_user(template) else ""


def is_user(template: str | None) -> bool:
    return bool(template) and str(template).startswith(PREFIX)


def doc_format_of(row) -> doc_formats.DocFormat:
    data = _format(row.doc_format or {})
    return doc_formats.DocFormat(
        id=template_id(row), label=data["label"] or row.name, match="",
        fields=tuple(data["fields"]), numbering=data["numbering"], head=data["head"],
        lists=data["lists"], closing=data["closing"], subtitle=data["subtitle"])


def build(row) -> design_templates.DesignTemplate:
    """DesignTemplate for a row: shared seed plus row fields."""
    from app.services import gap_questions, process_settings

    cover = "cover cover-page" if row.cover_page else "cover"
    base = design_templates.generic_with({
        "kind": "document", "name": row.name, "description": row.description,
        "category": row.category or "내 템플릿", "fills": list(row.fills or []),
        "example_prompt": row.example_prompt, "layouts": ["cover", "section"],
        "wrap": {"cover": f'<div class="{cover}"><h1>{{title}}</h1>{{body}}</div>',
                 "block": "<section><h2>{title}</h2>{body}</section>"},
        "cover_page": bool(row.cover_page), "body_face": row.body_face or "",
        "skills": [], "check_skills": list(row.check_skills or []),
    })
    fmt = doc_format_of(row)
    try:
        questions = tuple(gap_questions.clean(row.questions or []))
    except gap_questions.QuestionError:
        questions = ()
    return dataclasses.replace(
        base, id=template_id(row), instructions=row.instructions or "",
        checklist=row.checklist or "", genre=row.genre or "", doc_format=fmt.id,
        doc_format_def=fmt, questions=questions,
        process=process_settings.stored(row.process or {}),
        check_options=tuple(str(k) for k in row.check_options or []),
        form_reference=row.form_text or "", owner_id=row.owner_id,
        visibility=row.visibility or "private")


#: updated_at per loaded row
_LOADED: dict[str, Any] = {}


async def ensure(db, ids) -> None:
    """Load/reload the person's templates among ids into this process; deleted ones dropped."""
    from sqlmodel import col, select

    from app.models.workspace import UserTemplate

    wanted = sorted({row_id(i) for i in ids if is_user(i)} - {""})
    if not wanted:
        return
    rows = {r.id: r for r in (await db.exec(
        select(UserTemplate).where(col(UserTemplate.id).in_(wanted)))).all()}
    for rid in wanted:
        row = rows.get(rid)
        key = f"{PREFIX}{rid}"
        if row is None:
            design_templates.forget(key)
            _LOADED.pop(key, None)
        elif _LOADED.get(key) != row.updated_at or design_templates.get(key) is None:
            design_templates.remember(build(row))
            _LOADED[key] = row.updated_at


def readable(row, user_id: str) -> bool:
    return row is not None and (row.owner_id == user_id or row.visibility == "org")


async def accessible(db, user_id: str, template: str | None):
    """Row behind template if usable (own or shared), else None."""
    from app.models.workspace import UserTemplate

    if not is_user(template):
        return None
    row = await db.get(UserTemplate, row_id(template))
    return row if readable(row, user_id) else None


async def usable(db, user_id: str, template: str | None) -> bool:
    """Whether the person may use template (loads it); shipped ids → True."""
    if not is_user(template):
        return True
    row = await accessible(db, user_id, template)
    if row is None:
        return False
    await ensure(db, [template])
    return True


async def load(db, user_id: str, ids) -> None:
    """Load each usable template among ids."""
    for template in {i for i in ids if is_user(i)}:
        await usable(db, user_id, template)


def agent_fields(row) -> dict[str, Any]:
    """Agent fields from a template; writing rules, genre and checklist become instructions."""
    from app.services import doc_formats

    fmt = dict(row.doc_format or {})
    label = str(fmt.get("label") or "").strip()
    format_id = next((f.id for f in doc_formats.FORMATS if label and f.label == label
                      and f.id not in doc_formats.RETIRED), None)
    parts = [f"# {row.name}"]
    if row.description.strip():
        parts.append(row.description.strip())
    if row.instructions.strip():
        parts.append("## 쓰는 법\n" + row.instructions.strip())
    if row.genre.strip():
        parts.append("## 문서의 결\n" + row.genre.strip())
    if format_id is None and fmt:
        head = ", ".join(str(f) for f in fmt.get("fields") or [] if str(f).strip())
        lines = [f"- 문서 이름: {label}"] if label else []
        if head:
            lines.append(f"- 머리에 적을 칸: {head}")
        if fmt.get("numbering"):
            lines.append(f"- 번호: {fmt['numbering']}")
        if lines:
            parts.append("## 문서 형식\n" + "\n".join(lines))
    if row.checklist.strip():
        parts.append("## 다 쓴 뒤 확인할 것\n" + row.checklist.strip())
    brief = {"serif": "본문은 명조.", "gothic": "본문은 고딕."}.get(row.body_face, "")
    return {
        "name": row.name[:120], "description": row.description,
        "system_prompt": "\n\n".join(parts)[:24_000],
        "kinds": ["report"], "surface": "report", "doc_format": format_id,
        "gap_questions": [dict(q) for q in row.questions or []] or None,
        "process_settings": dict(row.process) if row.process else None,
        "check_skills": list(row.check_skills or []) or None,
        "check_options": {key: True for key in row.check_options or []} or None,
        "starters": [row.example_prompt.strip()] if row.example_prompt.strip() else [],
        "design_brief": brief,
    }


async def move_to_agents(session_local) -> int:
    """Every template not yet moved becomes a private agent of its owner's; the row stays for the
    documents and conversations made with it. A row is taken once across replicas."""
    from app.models.workspace import Agent, UserTemplate
    from app.routers.workspace import _slug

    moved = 0
    async with session_local() as db:
        rows = (await db.exec(select(UserTemplate).where(col(UserTemplate.agent_id).is_(None))
                              .order_by(UserTemplate.id).with_for_update(skip_locked=True))).all()
        for row in rows:
            made = agent_fields(row)
            mine = (await db.exec(select(Agent).where(Agent.owner_id == row.owner_id))).all()
            # already made into an agent by its owner, unchanged since
            agent = next((a for a in mine if a.system_prompt == made["system_prompt"]), None)
            if agent is None:
                taken, base, n = {a.slug for a in mine}, _slug(made["name"]), 2
                slug = base
                while slug in taken:
                    slug, n = f"{base}-{n}", n + 1
                agent = Agent(owner_id=row.owner_id, slug=slug, **made)
                db.add(agent)
                await db.flush()
                moved += 1
            row.agent_id = agent.id
            db.add(row)
        await db.commit()
    return moved


def catalogue() -> dict[str, Any]:
    """Editor options: formats, check skills, strictness, detectors, stages, shipped 서식."""
    from app.services import check_skills, gap_questions, process_settings, skill_packages

    checks = [{"key": p.key, "name": p.name, "stage": p.stage}
              for p in skill_packages.packages().values() if p.stage and not p.own_stage]
    return {
        "numberings": list(NUMBERINGS), "heads": list(HEADS), "lists": list(LISTS),
        "checkSkills": checks, "checkOptions": list(check_skills.CHECK_OPTIONS),
        "detectors": gap_questions.detector_catalogue(),
        "process": process_settings.catalogue(),
        "starts": [{"id": t.id, "name": t.name, "description": t.description}
                   for t in design_templates.listed() if t.kind == "document"],
        "limits": {k: v for k, v in _LIMITS.items()} | {"fills": MAX_FILLS,
                                                         "fields": MAX_FIELDS},
    }


__all__ = ["HEADS", "LISTS", "NUMBERINGS", "PREFIX", "TemplateError", "accessible", "build",
           "agent_fields", "catalogue", "doc_format_of", "ensure", "is_user", "load",
           "move_to_agents", "plain", "readable", "row_id", "template_id", "usable"]
