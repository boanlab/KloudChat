"""Which model does which job of a turn, and what an account may use."""

from __future__ import annotations

from typing import Any

from app.models.chat import ChatSession, SessionKind
from app.models.user import User
from app.routers.sessions.common import log
from app.schemas.auth import Preferences
from app.services import helper_models, illustrations, settings_store
from app.services import models as model_service
from app.services import reasoning as reasoning_service


def _strict_model(model: dict) -> bool:
    return model.get("dataBoundary") == "self_hosted" and model.get("strictLocal") is True


def _session_models(session: ChatSession, models: list[dict]) -> list[dict]:
    """The catalogue as this conversation sees it: a local-only one's `local/` models are
    strict-local there (`models.local_only_view`)."""
    return model_service.local_only_models(models) if session.local_only else models


def _combined_boundary(models: list[dict]) -> str:
    boundaries = {str(model.get("dataBoundary") or "unknown") for model in models}
    return next(iter(boundaries)) if len(boundaries) == 1 else "mixed"


def _with_actual_model(routing: dict, routed_model: str, actual_model: str) -> dict:
    """Routing metadata updated from LiteLLM's provider-reported id."""
    actual = list(routing.get("actualModels") or [])
    if actual_model not in actual:
        actual.append(actual_model)
    routes = []
    matched = False
    for route in routing.get("modelRoutes") or []:
        if route.get("routedModel") == routed_model:
            routes.append({**route, "actualModel": actual_model})
            matched = True
        else:
            routes.append(route)
    if not matched:
        routes.append(
            {
                "routedModel": routed_model,
                "actualModel": actual_model,
                "dataBoundary": "unknown",
            }
        )
    updated = {
        **routing,
        "actualModels": actual,
        "modelRoutes": routes,
    }
    if len(routing.get("routedModels") or []) == 1:
        updated["actualModel"] = actual_model
    else:
        updated.pop("actualModel", None)
    return updated


def _document_image_model(user: User, catalogue: dict, *, strict_local: bool) -> dict | None:
    """Figure model: strict-local turns take the person's strict-local pick; else the default."""
    usable = _allowed_models(user, catalogue["models"], kind="image")
    if strict_local:
        inside = sorted(model_service.strict_choices(usable), key=model_service.fallback_order)
        return model_service.strict_image_model(inside, Preferences.of(user).strict_image_model)
    return model_service.pick_default(usable, catalogue, "image")


def _auto_image_model(user: User, catalogue: dict) -> dict | None:
    """A self-hosted image model this account may use: documents then draw their own pictures
    with it, as they draw diagrams (`illustrations`); none leaves pictures to the figure card."""
    usable = _allowed_models(user, catalogue["models"], kind="image")
    inside = sorted((m for m in usable if illustrations.self_hosted(m)),
                    key=model_service.fallback_order)
    return model_service.strict_image_model(inside, Preferences.of(user).strict_image_model)


def _allowed_models(user: User, catalogue: list[dict], *, kind: str) -> list[dict]:
    """Models allowed for this account and surface; empty allowlist = whole catalogue.
    `image_edit` is no surface: the picture models that change a given picture (`editsImages`),
    edit-only ones included."""
    allowed = set(user.allowed_models or [])
    return [
        model
        for model in catalogue
        if (
            model.get("editsImages") is True if kind == _IMAGE_EDIT
            else kind in model.get("kinds", [])
        )
        and (not allowed or model.get("id") in allowed)
    ]


#: `_allowed_models` kind of an image edit
_IMAGE_EDIT = "image_edit"


#: Surfaces whose saved pick a new conversation starts on (`_personal_pick`).
_PICK_KINDS = frozenset(
    {SessionKind.chat, SessionKind.report, SessionKind.slides, SessionKind.sheet}
)
#: kinds whose picked skills stay on for later turns (a plan's approval included)
_STANDING_KINDS = frozenset({SessionKind.chat, SessionKind.report, SessionKind.slides})


def _personal_pick(user: User, kind: SessionKind) -> str:
    """The model this person picked for new conversations of `kind`, or "" (pictures and audio
    name theirs per request)."""
    if kind not in _PICK_KINDS:
        return ""
    prefs = user.preferences if isinstance(user.preferences, dict) else {}
    picks = prefs.get("model_by_kind") or prefs.get("modelByKind") or {}
    value = picks.get(kind.value) if isinstance(picks, dict) else None
    return value if isinstance(value, str) else ""


def _planner_model(
    wanted: str | None,
    *,
    user: User,
    catalogue: list[dict],
    kind: str,
    writer: dict,
    strict_local: bool,
) -> dict | None:
    """Outline-call catalogue row, or `None` to use the writer."""
    if not wanted:
        return None
    wanted = str(wanted)
    # strict-local route: a `local/` planner plans as itself, never through its twin
    allowed = _allowed_models(user, catalogue, kind=kind)
    if strict_local:
        allowed = model_service.strict_choices(allowed)
    planner = model_service.find(allowed, wanted)
    # strict-local: self-hosted planner only; internal material never leaves
    if strict_local and (planner is None or planner.get("dataBoundary") != "self_hosted"):
        return None
    if planner is None or model_service.widens_boundary(planner, writer):
        log.info("outline model %s unusable here", wanted)
        return None
    return planner


def _document_role(roles: settings_store.ModelRoles) -> str:
    """Planning and judging model when the governance row names none: the report writer's,
    not the faster chat default."""
    return roles.report or roles.chat


def _local_planner(
    *, user: User, catalogue: list[dict], kind: str, writer: dict, strict_local: bool
) -> dict | None:
    """Default local model as judge for an external writer; `None` if self-hosted."""
    if strict_local or writer.get("dataBoundary") in ("self_hosted", "hybrid"):
        return None
    return _planner_model(
        _document_role(settings_store.cached_model_roles()), user=user, catalogue=catalogue,
        kind=kind,
        writer=writer, strict_local=strict_local,
    )


async def _rescue_model(
    *, user: User, catalogue: list[dict], writer: dict, strict_local: bool,
    outline: dict | None,
) -> dict | None:
    """Rescue writer for an empty or announced-only answer: the other self-hosted model, else None.

    Read from the helper models (the surfaces' internal defaults), else the outline model;
    an external writer gets the chat model."""
    roles = await settings_store.model_roles()
    if not str(writer.get("id") or "").startswith("local/"):
        if strict_local or not roles.chat or roles.chat == writer.get("id"):
            return None
        return _planner_model(roles.chat, user=user, catalogue=catalogue, kind="chat",
                              writer=writer, strict_local=strict_local)

    def bare(model_id: str) -> str:
        return model_id.split("/", 1)[-1]

    for wanted in (*helper_models.ranked(roles), (outline or {}).get("id")):
        if not wanted or not str(wanted).startswith("local/") or (
                bare(str(wanted)) == bare(str(writer["id"]))):
            continue
        found = _planner_model(wanted, user=user, catalogue=catalogue, kind="chat",
                               writer=writer, strict_local=strict_local)
        # called directly: a `local/` rescue writes inside even when its turns may be twinned
        if found is not None and found.get("dataBoundary") in ("self_hosted", "hybrid"):
            return found
    return None


async def _enrichment_model(writer: dict, *, strict_local: bool, disable_fallbacks: bool) -> dict:
    """Catalogue row for titles and memory extraction: a helper model (internal only; as
    strict-local on a strict-local turn), else the writer."""
    if disable_fallbacks:
        return writer
    catalogue = await model_service.list_models()
    for wanted in helper_models.ranked(await settings_store.model_roles()):
        if wanted == writer["id"]:
            return writer
        found = model_service.find(catalogue["models"], wanted)
        if found is not None and "chat" in (found.get("kinds") or []):
            return model_service.local_only_view(found) if strict_local else found
    return writer


def _stored_reasoning(mode: str | None) -> str | None:
    """The reasoning choice as the conversation keeps it: None for `auto`."""
    return mode if mode in (reasoning_service.FAST, reasoning_service.DEEP) else None


def _turn_reasoning_fields(
    mode: str, model: dict,
) -> tuple[dict[str, dict[str, Any]] | None, dict[str, Any]]:
    """`(fields by model, note)`: reasoning fields for `thinking.TURN_REASONING` (None keeps the
    deployment's) and the answer line's note (`routing.reasoning`). A 빠르게 or 깊게 the writer
    cannot act on is marked `unsupported`."""
    wanted = reasoning_service.chip_fields(mode, model)
    note: dict[str, Any] = {"mode": mode, "effort": reasoning_service.applied_effort(wanted)}
    if mode != reasoning_service.AUTO and not reasoning_service.controllable(
            str(model["id"]), model.get("reasoning")):
        # the chip asked for something this model cannot do: the line says so, not a level
        note["unsupported"] = True
    return ({str(model["id"]): wanted} if wanted else None), note


def _apply_effective_model(routing: dict[str, Any], model: dict) -> dict[str, Any]:
    """Updates privacy routing after a clean Auto decision."""
    model_id = model["id"]
    return {
        **routing,
        "routedModels": [model_id],
        "effectiveModels": [model_id],
        "actualModels": [],
        "dataBoundary": model.get("dataBoundary") or "unknown",
        "modelRoutes": [
            {
                "routedModel": model_id,
                "actualModel": None,
                "dataBoundary": model.get("dataBoundary") or "unknown",
            }
        ],
    }


def _substitution_routing(requested: dict, effective: dict) -> dict[str, Any]:
    """Routing metadata for a non-privacy fallback (report, slides)."""
    effective_id = effective["id"]
    boundary = effective.get("dataBoundary") or "unknown"
    return {
        "requestedModels": [requested["id"]],
        "routedModels": [effective_id],
        "effectiveModels": [effective_id],
        # document runners: no provider-reported id
        "actualModels": [effective_id],
        "actualModel": effective_id,
        "action": "none",
        "dataBoundary": boundary,
        "modelRoutes": [
            {
                "routedModel": effective_id,
                "actualModel": effective_id,
                "dataBoundary": boundary,
            }
        ],
    }
