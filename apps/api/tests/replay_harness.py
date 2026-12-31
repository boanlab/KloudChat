"""Report and chat turn replay from recorded model calls, without a live model."""

from __future__ import annotations

import collections
import datetime as _datetime
import hashlib
import json
import re
import sys
import types
import uuid
from collections.abc import Callable
from pathlib import Path
from typing import Any

import httpx
from patching import holders

FIXTURES = Path(__file__).parent / "fixtures" / "replay"

Patch = Callable[[Any, str, Any], None]


#: the records were made when a self-hosted model was called as `strict-local/<id>`; the same
#: model is `local/<id>` now
_RECORDED_PREFIX = "strict-local/"


def call_key(body: dict) -> str:
    kept = {k: body.get(k) for k in ("model", "messages", "max_tokens", "stream")}
    model = kept["model"]
    if isinstance(model, str) and model.startswith("local/"):
        kept["model"] = _RECORDED_PREFIX + model.removeprefix("local/")
    raw = json.dumps(kept, ensure_ascii=False, sort_keys=True)
    return hashlib.sha256(raw.encode()).hexdigest()[:24]


def prompt_of(body: dict) -> str:
    """The last user message as text."""
    for message in reversed(body.get("messages") or []):
        if message.get("role") != "user":
            continue
        content = message.get("content")
        if isinstance(content, list):
            return "\n".join(str(p.get("text") or "") for p in content if isinstance(p, dict))
        return str(content or "")
    return ""


def whole_prompt(body: dict) -> str:
    return "\n".join(
        str(m.get("content") or "") if not isinstance(m.get("content"), list)
        else "\n".join(str(p.get("text") or "") for p in m["content"] if isinstance(p, dict))
        for m in body.get("messages") or []
    )


def _completion(reply: str, usage: dict) -> dict:
    return {
        "choices": [{"index": 0, "finish_reason": "stop",
                     "message": {"role": "assistant", "content": reply}}],
        "usage": usage,
    }


#: the odd-word pass's prompt (`word_fix.PROMPT`), newer than the recorded turns
_UNRECORDED_PROOFREAD = "You proofread Korean prose a writer model produced."


class Gateway:
    """Answers model calls from a responder (recording) or from recorded calls (replay)."""

    def __init__(self, calls: list[dict] | None = None,
                 responder: Callable[[dict], tuple[str, str]] | None = None) -> None:
        self.responder = responder
        self.replies: dict[str, collections.deque] = collections.defaultdict(collections.deque)
        for call in calls or []:
            self.replies[call["key"]].append(call)
        #: Calls made this run, in order: what `calls.json` holds after recording.
        self.made: list[dict] = []
        #: Replay only: prompts with no recorded reply.
        self.misses: list[str] = []

    async def answer(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if not path.endswith("/chat/completions"):
            self.made.append({"key": f"offline {request.method} {path}", "kind": "offline"})
            raise httpx.ConnectError("replay: offline", request=request)
        from app.pipeline.runner import CURRENT_STAGE

        body = json.loads(request.content or b"{}")
        key = call_key(body)
        prompt = prompt_of(body)
        stage = CURRENT_STAGE.get()
        if self.responder is not None:
            kind, reply = self.responder(body)
            usage = {"prompt_tokens": len(whole_prompt(body)) // 4 + 1,
                     "completion_tokens": len(reply) // 4 + 1}
            self.made.append({"key": key, "stage": stage, "kind": kind, "head": prompt[:160],
                              "reply": reply, "usage": usage})
        else:
            queue = self.replies.get(key)
            if not queue and prompt.startswith(_UNRECORDED_PROOFREAD):
                # the odd-word pass came after the records: it finds nothing to swap, and is
                # no recorded call
                return httpx.Response(200, json=_completion('{"fixes": []}', {}), request=request)
            if not queue:
                self.misses.append(prompt[:300])
                raise httpx.ConnectError("replay: no recorded reply", request=request)
            call = queue.popleft()
            reply, usage = call["reply"], call["usage"]
            self.made.append({"key": key, "stage": stage, "kind": call.get("kind", "")})
        return httpx.Response(200, json=_completion(reply, usage), request=request)

    def install(self, patch: Patch) -> None:
        gateway = self

        async def send(client, request, **_kwargs):
            return await gateway.answer(request)

        patch(httpx.AsyncClient, "send", send)
        install_renderer(patch)


#: What the figure renderer returns offline: one white pixel, the same for every figure.
FIGURE_PNG = bytes.fromhex(
    "89504e470d0a1a0a0000000d4948445200000001000000010806000000"
    "1f15c4890000000d49444154789c63f8ffffff7f0009fb03fd2a86e38a0000000049454e44ae426082"
)


def patch_all(patch: Patch, package: types.ModuleType, name: str, value: Any) -> None:
    for module in holders(package, name):
        patch(module, name, value)


def install_renderer(patch: Patch) -> None:
    """Figures drawn as shapes render offline to `FIGURE_PNG`; one the shapes cannot read
    renders to nothing, as the sidecar would."""
    from app.services import diagram_render, diagram_shapes

    async def render_png(source: str, accent: str = "#2563EB") -> bytes | None:
        return FIGURE_PNG if diagram_shapes.parse(source) is not None else None

    patch(diagram_render, "render_png", render_png)


def pin_recorded_defaults(patch: Patch) -> None:
    from app.services import context, report, settings_store

    pin_recorded_templates(patch)

    # Model roles are read from the database first; a replay has none, so the pinned
    # environment above is what is in force, whatever another test left in the cache.
    async def model_roles():
        return settings_store.model_roles_from({})

    patch(settings_store, "model_roles", model_roles)

    # The tie-break model of the records: the 122B (a separate setting then, the Super Agent's
    # `document_hard` row now); a `local/` model, strict on a strict-local turn too.
    def recorded_tiebreak(model: str) -> str:
        return "local/qwen3.5-122b"

    patch_all(patch, report, "_tiebreak_model", recorded_tiebreak)
    patch(settings_store, "cached_model_roles", lambda: settings_store.model_roles_from({}))
    # Genre is read from the whole instruction, memo lines included, as when recorded.
    patch_all(patch, report, "lead_instruction", context.instruction_part)
    # The records predate the Korean-output rule for a Korean ask over English material.
    patch(context, "korean_over_foreign_material", lambda request, material: "")
    pin_recorded_prompts(patch)


#: Pre-pass prompts as they were when the records were made (`_pinned_prompts/`): a call's key
#: holds its prompt. The records carry no first/next-year or gap lines in the cost block.
PINNED_PROMPTS = FIXTURES / "_pinned_prompts"


def _recorded_page_rule(request: str) -> str:
    """`report.length.page_length_rule` as the records were made."""
    from app.services import report

    pages = report.length.requested_pages(request)
    if pages is None:
        return ""
    lo, hi = pages
    least, most = lo * report.length.PAGE_CHARS[0], hi * report.length.PAGE_CHARS[1]
    span = f"{lo}–{hi}" if lo != hi else f"{hi}"
    return (f"Length: the request sets about {span} A4 pages for the whole document — about "
            f"{least:,}–{most:,} Korean characters of body text across all sections together "
            "(a table counts as the space it takes). Plan the sections and write to that length: "
            "fewer, fuller sections rather than many, and leave out detail that does not fit "
            "rather than run past the pages asked (「A4 2~3쪽」 is never five).")


def pin_recorded_prompts(patch: Patch) -> None:
    from app.pipeline import report_stages
    from app.services import calc, checks, figure_kinds, report, report_checks, verify

    def pinned(name: str) -> str:
        return (PINNED_PROMPTS / name).read_text(encoding="utf-8")

    patch(calc, "PROMPT", pinned("calc.txt"))
    patch_all(patch, report_checks, "_COST_PROMPT", pinned("compare_cost.txt"))
    patch_all(patch, report_checks, "year_lines", lambda label, totals: [])
    # The writing prompts as recorded, before their blank rule asked for sentences that hold
    # without a missing value instead of bracket blanks.
    patch_all(patch, report, "_SECTION_PROMPT", pinned("report_section.txt"))
    patch_all(patch, report, "_DRAFT_PROMPT", pinned("report_draft.txt"))
    patch_all(patch, report, "_TABLE_FIX_PROMPT", pinned("report_table_fix.txt"))
    patch_all(patch, report, "_AMEND_PROMPT", pinned("report_amend.txt"))
    patch(verify, "_REPAIR_PROMPT", pinned("verify_repair.txt"))
    # The figure shape choice before stages and lanes had their own labels.
    patch(figure_kinds, "_CHOOSE", pinned("figure_choose.txt"))
    patch(report_stages, "DERIVED_NOTE", pinned("derived_note.txt"))
    patch_all(
        patch,
        report,
        "PLACEHOLDER_LEFT",
        "자리표시(「(미정)」, 「(여기에 …)」 등)가 남아 있다. "
        "자료에 있는 값으로 채우고, 없으면 그 자리 이름을 「[담당자]」 「[금액]」처럼 "
        "대괄호로 남겨라.",
    )
    patch_all(
        patch, report_checks, "EMPTY_OWNER", "담당 칸이 비었다 — 이름, 자료에 없으면 「[담당자]」"
    )
    # The records lack the repair calls of section_targets and the item-attribute / owner-blank
    # checks.
    patch_all(patch, report, "section_targets", lambda request, headings: {})
    patch_all(patch, report, "page_length_rule", _recorded_page_rule)
    patch(checks, "CODE_CHECKS", [c for c in checks.CODE_CHECKS
                                  if c is not checks.item_attributes])

    async def no_owner_findings(doc):
        return [], {}

    patch(checks, "owner_cells", no_owner_findings)
    # The restatement trim before 「이는 …」 kept the sentence it points at.
    patch_all(patch, report, "_LEANS_BACK", re.compile(
        r"^(?:[-*+]\s+)?(?:이|그|저|이런|이러한|이와|그런|그러한|그와|두|세|네|이때|그때|이에|이로써|"
        r"따라서|그러므로|그래서|그러나|하지만|다만|또한|즉|한편|반면|둘째|셋째|넷째|다섯째|"
        r"마지막으로|나머지)(?=[\s,])"))
    patch_all(
        patch, report_checks, "EMPTY_DUE", "기한 칸이 비었다 — 날짜, 자료에 없으면 「[기한]」"
    )


#: Shipped templates pinned as recorded (`_pinned_templates/<id>/`); only folders kept there are
#: pinned.
PINNED_TEMPLATES = FIXTURES / "_pinned_templates"


def pin_recorded_templates(patch: Patch) -> None:
    import dataclasses
    import tomllib

    from app.services import design_templates, report

    templates = dict(design_templates._TEMPLATES)
    for folder in sorted(p for p in PINNED_TEMPLATES.iterdir() if p.is_dir()):
        shipped = templates.get(folder.name)
        if shipped is None:
            continue
        meta = tomllib.loads((folder / "template.toml").read_text(encoding="utf-8"))
        templates[folder.name] = dataclasses.replace(
            shipped,
            instructions=design_templates._read(folder, "instructions.md"),
            checklist=design_templates._read(folder, "checklist.md"),
            genre=design_templates._read(folder, "genre.md").strip(),
            questions=design_templates._questions(folder, meta),
            process=design_templates._process(folder, meta),
            check_skills=tuple(str(k) for k in (meta.get("check_skills") or [])),
            check_options=design_templates._check_options(folder, meta),
        )
    patch(design_templates, "_TEMPLATES", templates)
    patch_all(patch, report, "_FORMAT_GENRES", design_templates.format_genres())


# ── a fixed clock and fixed ids ─────────────────────────────────────────


def freeze(patch: Patch, now_iso: str) -> None:
    """Every `app` module sees `now_iso` as the current time and gets counted uuids."""
    # Loaded first, so their module globals are the ones patched: a stage module first
    # imported mid-run would read the wall clock (a cold run's checks dated today).
    import importlib
    import pkgutil

    import app.pipeline
    import app.routers.sessions  # noqa: F401
    import app.services.report  # noqa: F401

    for found in pkgutil.iter_modules(app.pipeline.__path__):
        importlib.import_module(f"app.pipeline.{found.name}")

    now = _datetime.datetime.fromisoformat(now_iso)

    class FrozenDateTime(_datetime.datetime):
        @classmethod
        def now(cls, tz=None):
            return now.astimezone(tz) if tz is not None else now.replace(tzinfo=None)

        @classmethod
        def utcnow(cls):
            return now.astimezone(_datetime.UTC).replace(tzinfo=None)

        @classmethod
        def today(cls):
            return now.replace(tzinfo=None)

    class FrozenDate(_datetime.date):
        @classmethod
        def today(cls):
            return now.date()

    shim = types.ModuleType("datetime")
    shim.__dict__.update(_datetime.__dict__)
    shim.datetime = FrozenDateTime
    shim.date = FrozenDate
    for name, module in list(sys.modules.items()):
        if module is None or not (name.startswith("app.") or "/app/skills/" in str(
                getattr(module, "__file__", "") or "")):
            continue
        for attr, value in list(vars(module).items()):
            if value is _datetime:
                patch(module, attr, shim)
            elif value is _datetime.datetime:
                patch(module, attr, FrozenDateTime)
            elif value is _datetime.date:
                patch(module, attr, FrozenDate)

    counter = iter(range(1, 1 << 30))
    patch(uuid, "uuid4", lambda: uuid.UUID(int=next(counter)))


# ── fixtures ────────────────────────────────────────────────────────────


def load(case: str) -> tuple[dict, list[dict], Any]:
    root = FIXTURES / case
    return (json.loads((root / "input.json").read_text()),
            json.loads((root / "calls.json").read_text()),
            json.loads((root / "golden.json").read_text()))


def cases() -> list[str]:
    return sorted(p.name for p in FIXTURES.iterdir() if (p / "golden.json").exists())


# ── running a case ──────────────────────────────────────────────────────


async def run_report(case: dict) -> list[dict]:
    """Both passes of `report.writing.write`, as `conftest.both_passes` drives them."""
    from app.services import report

    events: list[dict] = []
    kwargs = dict(case["write"])
    async for event in report.writing.write(**kwargs):
        events.append(event)
    plan = next((e["plan"] for e in events if e["type"] == "proposal"), None)
    if plan is None:
        return events
    # The person approves the plan as shown; figures were declined on the card.
    approved = case.get("approved_plan") or plan
    async for event in report.writing.write(**kwargs, approved_plan=approved, figures_plan=[]):
        events.append(event)
    return events


def sse_events(chunks: list[str]) -> list[dict]:
    out = []
    for chunk in chunks:
        for line in chunk.splitlines():
            if line.startswith("data: "):
                try:
                    out.append(json.loads(line[6:]))
                except json.JSONDecodeError:
                    out.append({"raw": line[6:]})
    return out


async def run_chat(case: dict, patch: Patch) -> dict:
    """One chat turn through `sessions.answer._run_turn`: the agent loop is the recorded answer (its
    tool outputs and the text it streamed); everything after it is the code under test."""
    from app.models.chat import ChatSession, Message
    from app.models.user import User
    from app.routers import sessions
    from app.services import agent

    user = User(id="replay-user", email="replay@example.test", password_hash="hash")
    session = ChatSession(id="replay-session", user_id=user.id, title="replay")
    added: list = []

    class Db:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *_args):
            return None

        async def get(self, model, key):
            return session if model is ChatSession else user if model is User else None

        def add(self, row):
            added.append(row)

        async def delete(self, row):
            return None

        async def commit(self):
            return None

    turn = case["turn"]

    async def run_turn(model, messages, tools, ctx, **_kwargs):
        ctx.outputs.extend(turn.get("tool_outputs") or [])
        for step in turn.get("steps") or []:
            yield {"type": "step", **step}
        yield {"type": "delta", "text": turn["answer"]}
        yield {"type": "usage", "inputTokens": 100, "outputTokens": 50}

    async def nothing(*_args, **_kwargs):
        return None

    patch_all(patch, sessions, "SessionLocal", Db)
    patch(agent, "run_turn", run_turn)
    patch(sessions.answer.agent_service, "run_turn", run_turn)
    patch_all(patch, sessions, "_store_artifacts", nothing)
    patch_all(patch, sessions, "_enrich_memory", nothing)
    patch_all(patch, sessions, "record_searches", lambda *_a, **_k: None)
    patch_all(patch, sessions, "settle", lambda *_a, **_k: None)
    model = {"id": turn["model"], "label": turn["model"], "dataBoundary": "self_hosted",
             "strictLocal": True, "kinds": ["chat"], "creditCost": 0}
    chunks = [chunk async for chunk in sessions.answer._run_turn(
        user_id=user.id, api_key="k", auto_memory=False, session_id=session.id, model=model,
        messages=turn["messages"], tools=[], first_user_message=turn["first_user_message"],
        is_first_turn=False, check_keys=tuple(turn.get("check_keys") or ()),
        check_material=turn.get("check_material") or "",
        check_options=turn.get("check_options") or {},
        judge_model=turn.get("judge_model") or "", agent_key=turn.get("agent_key") or "",
    )]
    stored = next((row for row in added if isinstance(row, Message)), None)
    events = [e for e in sse_events(chunks) if e.get("type") != "done"]
    return {
        "events": events,
        "stored": {
            "content": stored.content if stored else None,
            "steps": stored.steps if stored else None,
            "lengthCheck": (stored.routing or {}).get("lengthCheck") if stored else None,
            # Only with the records on (`KLOUDCHAT_PIPELINE_STEPS`): the goldens predate them.
            **({"run": stored.routing["run"]}
               if stored and (stored.routing or {}).get("run") else {}),
        },
    }


async def run_revise(case: dict, patch: Patch) -> list[dict]:
    """One revision turn through `sessions.revisions._revise_document` on the recorded document."""
    from app.models.chat import ChatSession, Message, Role
    from app.models.user import User
    from app.models.workspace import Artifact, ArtifactKind
    from app.routers import sessions

    turn = case["revise"]
    user = User(id="replay-user", email="replay@example.test", password_hash="hash")
    session = ChatSession(id="replay-session", user_id=user.id, title="replay",
                          artifact_id="replay-artifact")
    artifact = Artifact(id="replay-artifact", user_id=user.id, kind=ArtifactKind.report,
                        title=turn["title"], data=turn["data"])
    asked = [Message(session_id=session.id, role=Role.user, content=turn["request"])]
    stored: list[dict] = []

    class Rows:
        def __init__(self, rows):
            self.rows = rows

        def all(self):
            return self.rows

    class Db:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *_args):
            return None

        async def get(self, model, key):
            return {ChatSession: session, User: user, Artifact: artifact}.get(model)

        async def exec(self, statement):
            return Rows(asked if "message" in str(statement).lower() else [])

        def add(self, row):
            if isinstance(row, Message):
                stored.append({"content": row.content, "steps": row.steps})

        async def flush(self):
            return None

        async def commit(self):
            return None

    async def store_document(db, session, **kwargs):
        stored.append({"sections": kwargs["data"].get("sections")})
        return "replay-artifact-2"

    patch_all(patch, sessions, "SessionLocal", Db)
    patch_all(patch, sessions, "_store_document", store_document)
    patch_all(patch, sessions, "settle", lambda *_a, **_k: None)
    model = {"id": turn["model"], "label": turn["model"], "dataBoundary": "self_hosted",
             "strictLocal": True, "kinds": ["report"], "creditCost": 0}
    chunks = [chunk async for chunk in sessions.revisions._revise_document(
        user_id=user.id, api_key="k", session_id=session.id, model=model,
        instruction=turn["instruction"],
        planner={"id": turn["planner"]} if turn.get("planner") else None,
    )]
    return [*sse_events(chunks), {"type": "stored", "rows": stored}]
