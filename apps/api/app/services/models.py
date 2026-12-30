"""Merged model catalogue; zero-priced remote models hidden (fail closed)."""

from __future__ import annotations

import logging
import re
import time
from contextvars import ContextVar
from datetime import UTC, date, datetime
from typing import Any

from app.core.config import settings
from app.services import audiogen, imagegen, litellm, reasoning, settings_store
from app.services.adapters import (
    FREE_PROVIDERS,
    MODEL_OVERRIDES,
    is_internal_api_base,
)

log = logging.getLogger(__name__)

#: output tokens per image, by model family
_IMAGE_TOKENS_DEFAULT = 5450
_IMAGE_TOKENS = {
    "google/gemini-2.5-flash-image": 1290,
    "google/gemini-3-pro-image": 1290,
    "google/gemini-nano-banana-2.1": 1290,
    "openai/gpt-5-image-mini": 5450,
    "openai/gpt-5-image": 5450,
    # OpenRouter's per-1K-image price as tokens
    "bytedance-seed/seedream-5-0-flash": 4175,
    "x-ai/grok-imagine-image-2.0": 4175,
    "bytedance-seed/seedream-5-5": 4175,
    # output tokens of one 16:9 picture
    "openai/gpt-5.4-image-2": 3866,
}

#: `{model_id: provider}` hidden for missing price, rebuilt per refresh
_unpriced: dict[str, str] = {}


def unpriced() -> dict[str, str]:
    """Models hidden for missing price, latest build."""
    return dict(_unpriced)


#: LiteLLM `mode` → modality; unlisted = infrastructure
_MODE_MAP: dict[str, str] = {
    "chat": "chat",
    "completion": "chat",
    "image_generation": "image",
    "audio_speech": "audio",
}

#: modality → selectable surfaces
_KINDS_FOR: dict[str, list[str]] = {
    "chat": ["chat", "report", "slides", "sheet"],
    "image": ["image"],
    "audio": ["av"],
}

#: upper-case label tokens
_ACRONYMS = {"gpt", "ai", "llm", "xtts", "ltx", "tts", "stt", "hd", "sd", "vl", "glm"}

#: label words with their own capitalization
_BRAND_WORDS = {
    "deepseek": "DeepSeek",
    "openai": "OpenAI",
    "minimax": "MiniMax",
    "nvidia": "NVIDIA",
}


def _joined(vendor: str, name: str) -> str:
    """`Vendor · Name`, or just the name when it already starts with the vendor."""
    if name.lower().startswith(vendor.lower()):
        return name
    return f"{vendor} · {name}"


#: vendor names by id prefix; else title-cased slug
_VENDORS = {
    "openai": "OpenAI",
    "anthropic": "Anthropic",
    "google": "Google",
    "x-ai": "xAI",
    "bytedance-seed": "ByteDance",
    "perplexity": "Perplexity",
    "deepseek": "DeepSeek",
    "z-ai": "Z.ai",
    "moonshotai": "Moonshot",
    "qwen": "Qwen",
    "meta-llama": "Meta",
    "nvidia": "NVIDIA",
    "minimax": "MiniMax",
}

#: `local/<name>` vendor by name substring
_LOCAL_VENDORS = (
    ("qwen", "Qwen"),
    ("glm", "Z.ai"),
    ("gemma", "Google"),
    ("llama", "Meta"),
    ("mistral", "Mistral"),
    ("deepseek", "DeepSeek"),
    ("flux", "Black Forest Labs"),
    ("z-image", "Tongyi"),
)


#: route prefix of a self-hosted model (KloudLLM's `local/<id>`)
LOCAL_PREFIX = "local/"
_ROUTES = ("local",)


def _vendor(model_id: str, provider: str) -> str:
    """Model vendor for display."""
    head = model_id.split("/")[0] if "/" in model_id else ""
    if head and head not in _ROUTES:
        return _VENDORS.get(head, head.replace("-", " ").title())
    tail = model_id.split("/")[-1].lower()
    for needle, name in _LOCAL_VENDORS:
        if needle in tail:
            return name
    return _VENDORS.get(provider, (provider or "기타").replace("_", " ").title())


_CACHE: dict[str, Any] = {"at": 0.0, "value": None}
_CACHE_TTL_SEC = 30.0
#: retry delay after a failed refresh (last catalogue served)
_RETRY_AFTER_FAILURE_SEC = 5.0

_CUTOFF_FORMAT = re.compile(r"[0-9]{4}-[0-9]{2}(?:-[0-9]{2})?")


def _knowledge_cutoff(info: dict[str, Any]) -> str | None:
    """Validated proxy-declared cutoff month (not an attestation)."""
    declared = [info[key] for key in ("knowledge_cutoff", "training_cutoff") if key in info]
    if not declared:
        return None
    cutoffs: set[str] = set()
    today = datetime.now(UTC).date()
    for raw in declared:
        if not isinstance(raw, str) or _CUTOFF_FORMAT.fullmatch(raw) is None:
            return None
        try:
            cutoff = date.fromisoformat(raw if len(raw) == 10 else f"{raw}-01")
        except ValueError:
            return None
        if cutoff > today:
            return None
        cutoffs.add(raw[:7])
    return next(iter(cutoffs)) if len(cutoffs) == 1 else None


def is_local(model_id: str) -> bool:
    """A KloudLLM self-hosted model (`local/<id>`): it runs inside the deployment."""
    return (model_id or "").startswith(LOCAL_PREFIX)


def _info(info: dict[str, Any], key: str) -> Any:
    """A KloudLLM `model_info` field (`kloudllm_<key>`)."""
    return info.get(f"kloudllm_{key}")


def openrouter_twin(info: dict[str, Any]) -> str | None:
    """The OpenRouter model a saturated `local/*` model's request may go to; None: no twin."""
    twin = _info(info, "openrouter_twin")
    return twin.strip() if isinstance(twin, str) and twin.strip() else None


def _data_boundary(model_id: str, twin: str | None) -> tuple[str, bool]:
    """`(boundary, strict_local)` from the name: a `local/` model runs inside (KloudLLM never
    sends it out); one with an OpenRouter twin is `hybrid`, as KloudChat may send its request
    to the twin when it is saturated, unless the conversation is local-only (`local_only_view`)."""
    if not is_local(model_id):
        return "external", False
    if twin:
        return "hybrid", False
    return "self_hosted", True


def _short(value: Any) -> str | None:
    return value.strip()[:60] if isinstance(value, str) and value.strip() else None


def _run_info(info: dict[str, Any]) -> dict[str, Any] | None:
    """How the model runs, as the gateway declares it (`kloudllm_*` in model_info), or None.

    Declared metadata only; nothing is guessed (`unknown` quantization = not disclosed).
    """
    zdr = _info(info, "zdr")
    out = {
        "quantization": _short(_info(info, "quantization")),
        "kvCache": _short(_info(info, "kv_cache")),
        "engine": _short(_info(info, "engine")),
        "providerPinned": _short(_info(info, "provider_pinned")),
        "zdr": zdr if isinstance(zdr, bool) else None,
        "policy": _short(_info(info, "run_policy")),
    }
    out = {k: v for k, v in out.items() if v is not None}
    return out or None


#: whether the running turn is strict-local (a local-only conversation, internal material
#: under the policy): helpers that only see a model id read it (`sessions` sets it per turn)
TURN_LOCAL_ONLY: ContextVar[bool] = ContextVar("turn_local_only", default=False)


def turn_local_only() -> bool:
    return TURN_LOCAL_ONLY.get()


#: whether the running turn was resolved as one that may leave: only then does a saturated
#: `local/` helper call go to its twin (`saturation`); unset before routing decides
TURN_MAY_LEAVE: ContextVar[bool] = ContextVar("turn_may_leave", default=False)


def local_only_view(model: dict[str, Any]) -> dict[str, Any]:
    """The row as a local-only conversation sees it: a `local/` model is strict-local there
    (no fallback to its OpenRouter twin), and nothing else changes."""
    if model.get("dataBoundary") != "hybrid":
        return model
    return {**model, "dataBoundary": "self_hosted", "strictLocal": True}


def local_only_models(models: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Every row through `local_only_view`."""
    return [local_only_view(m) for m in models]


def strict_choices(models: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The models a strict-local turn may run on: every self-hosted row, as strict."""
    inside = ("self_hosted", "hybrid")
    return [local_only_view(m) for m in models if m.get("dataBoundary") in inside]


def _credits(usd: float) -> int:
    """USD → credits, rounded up (priced never free)."""
    if usd <= 0:
        return 0
    return max(1, round(usd * settings.credits_per_usd))


#: build/date tail (`-0902`, `-20241022`), active-parameter tag (`-a3b`), instruct tag (`-it`)
_BUILD_WORD = re.compile(r"[0-9]{4,8}")
_ACTIVE_PARAMS = re.compile(r"a[0-9]+(?:\.[0-9]+)?b", re.IGNORECASE)
_SIZE_WORD = re.compile(r"[0-9]+(?:\.[0-9]+)?[bm]", re.IGNORECASE)


def _noise(word: str, position: int, last: bool) -> bool:
    """A word the shown name leaves out: a build/date number, `a3b`, a trailing `it`."""
    if position == 0:
        return False
    low = word.lower()
    return bool(
        _BUILD_WORD.fullmatch(word)
        or _ACTIVE_PARAMS.fullmatch(word)
        or (last and low == "it")
    )


def _label(model_id: str, tidy: bool = True) -> str:
    """`anthropic/claude-opus-4.8` → `Claude Opus 4.8`; route prefixes in brackets.
    `tidy` leaves out build numbers, active-parameter tags and `it` (display only; the id stays)."""
    head, _, tail = model_id.rpartition("/")
    # OpenRouter `:free` = zero cost
    if tail.endswith(":free"):
        tail = tail[: -len(":free")]
    if not tail:
        return model_id
    route = f" ({head})" if head in _ROUTES else ""
    words = [w for w in tail.replace("_", "-").split("-") if w]
    out: list[str] = []
    for i, word in enumerate(words):
        if tidy and _noise(word, i, i == len(words) - 1):
            continue
        # `seedream-5-5` is version 5.5, not "5 5"
        if word.isdigit() and len(word) == 1 and out and out[-1].isdigit():
            out[-1] += f".{word}"
            continue
        if word.lower() in _BRAND_WORDS:
            out.append(_BRAND_WORDS[word.lower()])
        elif word.lower() in _ACRONYMS:
            out.append(word.upper())
        elif tidy and _SIZE_WORD.fullmatch(word):
            out.append(word.upper())
        elif any(ch.isdigit() for ch in word):
            # version-ish tokens keep shape (4.8, v2)
            out.append(word[0].upper() + word[1:] if word[0].isalpha() else word)
        else:
            out.append(word.capitalize())
    return (" ".join(out) or model_id) + route


def _keep_names_apart(rows: list[dict[str, Any]]) -> None:
    """Two models must not show one name: a tidied name that collides goes back to the full
    one, and a still-equal one gets the id's tail."""
    for step in range(2):
        groups: dict[tuple[str, str], list[dict[str, Any]]] = {}
        for row in rows:
            if "vendor" in row and "name" in row:
                groups.setdefault((row["vendor"], row["name"]), []).append(row)
        for group in groups.values():
            if len(group) < 2:
                continue
            for row in group:
                tail = row["id"].rpartition("/")[2]
                if step == 0 and row["name"] == _label(row["id"]):
                    row["name"] = _label(row["id"], tidy=False)
                elif step == 1:
                    row["name"] = f"{row['name']} ({tail})"
                else:
                    continue
                row["label"] = _joined(row["vendor"], row["name"])


def _shape(entry: dict[str, Any]) -> dict[str, Any] | None:
    """`/model/info` row → `ModelInfo`, or None if unlisted."""
    model_id = entry.get("model_name")
    if not model_id:
        return None

    info = entry.get("model_info") or {}
    override = MODEL_OVERRIDES.get(model_id, {})

    # override, then LiteLLM `mode`, then chat
    if "modality" in override:
        modality = override["modality"]
    else:
        mode = (info.get("mode") or "").lower()
        mapped = _MODE_MAP.get(mode)
        if mode and mapped is None:
            return None
        modality = mapped if mapped else "chat"

    kinds = override.get("kinds") or _KINDS_FOR.get(modality, ["chat"])
    # a picture model that only changes a given picture is on no surface: nothing asks it for a
    # new picture, and edits find it by `editsImages`
    draws = modality != "image" or imagegen.draws_images(model_id, info)
    if not draws:
        kinds = [kind for kind in kinds if kind != "image"]
    provider = (
        override.get("provider")
        or info.get("litellm_provider")
        or entry.get("litellm_params", {}).get("custom_llm_provider")
        or (model_id.split("/")[0] if "/" in model_id else "unknown")
    )

    # input billed separately
    input_credit_cost = 0
    if "input_credit_cost" in override:
        input_credit_cost = int(override["input_credit_cost"])
    elif modality == "chat":
        input_credit_cost = _credits(float(info.get("input_cost_per_token") or 0) * 1000)

    if "credit_cost" in override:
        credit_cost = int(override["credit_cost"])
    elif modality == "chat":
        # per 1k output tokens
        credit_cost = _credits(float(info.get("output_cost_per_token") or 0) * 1000)
    elif modality == "image":
        # picture models bill output tokens; `output_cost_per_image` is zero
        credit_cost = _credits(float(info.get("output_cost_per_image") or 0)) or _credits(
            float(info.get("output_cost_per_token") or 0) * 1000
        )
    else:
        # audio: per char (TTS, 900 ≈ 1 min), per output token, per request
        credit_cost = (
            _credits(float(info.get("output_cost_per_character") or 0) * 900)
            or _credits(float(info.get("output_cost_per_token") or 0) * 1000)
            or _credits(float(info.get("output_cost_per_request") or 0))
        )

    # KloudLLM's `local/` models are its own hardware and cost nothing, whatever the node's name
    local_model = model_id.startswith("local/")
    if local_model and "credit_cost" not in override:
        credit_cost = 0
    if local_model and "input_credit_cost" not in override:
        input_credit_cost = 0
    # zero trusted only for self-hosting, internal api_base, `:free`, or override
    self_hosted = (
        local_model
        or provider in FREE_PROVIDERS
        or model_id.endswith(":free")
        or is_internal_api_base(entry.get("litellm_params", {}).get("api_base"))
    )
    if credit_cost == 0 and not self_hosted and "credit_cost" not in override:
        _unpriced[model_id] = provider
        log.warning(
            "model %r priced at 0 by provider %r — hidden from the catalogue. "
            "Add it to MODEL_OVERRIDES with a real credit_cost to list it.",
            model_id,
            provider,
        )
        return None

    context = (
        override.get("context_window")
        or info.get("max_input_tokens")
        or info.get("actual_ctx_tokens")
        or info.get("max_tokens")
    )
    supported = info.get("supported_openai_params") or []

    # `label` = "Vendor · Model"; `name`/`vendor` kept separate
    name = override.get("label") or _label(model_id)
    vendor = override.get("vendor") or _vendor(model_id, provider)
    twin = openrouter_twin(info) if modality == "chat" else None
    data_boundary, strict_local = _data_boundary(model_id, twin)
    return {
        "id": model_id,
        "label": _joined(vendor, name),
        "name": name,
        "vendor": vendor,
        "provider": provider,
        "dataBoundary": data_boundary,
        "strictLocal": strict_local,
        "privacyOnly": False,
        # OpenRouter model a saturated request may go to (`kloudllm_openrouter_twin`)
        "openrouterTwin": twin,
        "knowledgeCutoff": _knowledge_cutoff(info),
        "runInfo": _run_info(info),
        "modality": modality,
        "kinds": kinds,
        # narration voices of an audio model (empty for music and non-audio models)
        "voices": (
            list(
                audiogen.voices_for(
                    model_id, speech_endpoint=(info.get("mode") or "").lower() == "audio_speech"
                )
            )
            if modality == "audio"
            else []
        ),
        # served at /audio/speech rather than chat/completions
        "speechEndpoint": (info.get("mode") or "").lower() == "audio_speech",
        # per-call/per-image prices for near-zero-output models
        "creditPerCall": 0 if local_model else _credits(
            float(info.get("output_cost_per_request") or 0)),
        "creditPerImage": (
            0 if local_model else _credits(
                float(info.get("output_cost_per_token") or 0)
                * _IMAGE_TOKENS.get(model_id, _IMAGE_TOKENS_DEFAULT)
            )
            if modality == "image"
            else 0
        ),
        "aspects": imagegen.aspects_for(model_id) if modality == "image" else [],
        # changes a given picture (`imagegen.edits_images`); generation-only models do not
        "editsImages": modality == "image" and imagegen.edits_images(model_id, info),
        # draws a new picture from a prompt (`imagegen.draws_images`); false for edit-only models
        "drawsImages": modality == "image" and draws,
        "creditCost": credit_cost,
        "inputCreditCost": input_credit_cost,
        "contextWindow": context,
        "supportsVision": bool(override.get("supports_vision", info.get("supports_vision"))),
        # `supported_openai_params` lists `tools` even for image endpoints
        "supportsTools": bool(
            override.get(
                "supports_tools",
                modality == "chat"
                and (info.get("supports_function_calling") or "tools" in supported),
            )
        ),
        # Effort levels the model takes; None where it takes none (`/llm/v1/models` shows it).
        "reasoning": reasoning.of(info) if modality == "chat" else None,
        # Whether the composer's 빠르게/깊게 can change this model's reasoning
        "reasoningControl": modality == "chat" and reasoning.controllable(
            model_id, reasoning.of(info)),
        "description": override.get("description", ""),
    }


_MODALITY_ORDER = {"chat": 0, "image": 1, "audio": 2}


def fallback_order(model: dict[str, Any]) -> int:
    """Sort key when no configured default serves: non-strict-local first, catalogue order kept."""
    return 1 if model.get("strictLocal") else 0


#: Surfaces that fall back to the chat default and, past it, to any allowed model.
CHAT_SURFACES = frozenset({"chat", "report", "slides", "sheet"})


def configured_defaults(catalogue: dict[str, Any], kind: str) -> tuple[str, ...]:
    """Served admin defaults for `kind`, in order: the surface's, then the chat default
    for report and slides. Image and av have only their own; empty when unset or unserved."""
    by_kind = catalogue.get("defaultModelByKind") or {}
    chat = catalogue.get("defaultChatModel") or ""
    if kind == "chat":
        wanted: tuple[str, ...] = (chat,)
    elif kind in CHAT_SURFACES:
        wanted = (by_kind.get(kind) or "", chat)
    else:
        wanted = (by_kind.get(kind) or "",)
    return tuple(dict.fromkeys(w for w in wanted if w))


def pick_default(
    usable: list[dict[str, Any]], catalogue: dict[str, Any], kind: str
) -> dict[str, Any] | None:
    """The model a call runs on when nobody picked one: the admin's default for `kind`.

    `usable`: the account's allowed models. A default outside it, or an unserved chat default,
    gives way to the first allowed model (`fallback_order`); image and av then have none.
    """
    defaults = configured_defaults(catalogue, kind)
    for wanted in defaults:
        found = find(usable, wanted)
        if found is not None:
            return found
    if not defaults and kind not in CHAT_SURFACES:
        return None
    ordered = sorted(usable, key=fallback_order)
    return ordered[0] if ordered else None


#: hybrid (mid-turn fallback) and unknown rank as external
_BOUNDARY_RANK = {"self_hosted": 0, "hybrid": 1, "external": 1, "unknown": 1}


def widens_boundary(candidate: dict[str, Any], chosen: dict[str, Any]) -> bool:
    """True when `candidate` widens the data boundary beyond `chosen` (never allowed)."""
    if _BOUNDARY_RANK.get(str(candidate.get("dataBoundary")), 1) > _BOUNDARY_RANK.get(
        str(chosen.get("dataBoundary")), 1
    ):
        return True
    # strict-local: no external fallback at all
    return bool(chosen.get("strictLocal")) and not candidate.get("strictLocal")


def find(models: list[dict[str, Any]], model_id: str) -> dict[str, Any] | None:
    return next((m for m in models if m["id"] == model_id), None)


#: Picture model of a strict-local turn when the person has not picked one.
STRICT_IMAGE_DEFAULT = "local/z-image-turbo"


def strict_image_model(models: list[dict[str, Any]], wanted: str) -> dict[str, Any] | None:
    """Strict-local picture model: the person's pick if served, else the default, else the first."""
    chosen = find(models, wanted) or find(models, STRICT_IMAGE_DEFAULT)
    return chosen or (models[0] if models else None)


async def list_models(force: bool = False) -> dict[str, Any]:
    """Merged catalogue plus LiteLLM availability (unavailable is a result, not an error)."""
    now = time.monotonic()
    if not force and _CACHE["value"] is not None and now - _CACHE["at"] < _CACHE_TTL_SEC:
        return _CACHE["value"]

    proxied: list[dict[str, Any]] = []
    #: speech-to-text models served (no surface of their own: dictation reads this)
    transcribers: set[str] = set()
    available = True
    _unpriced.clear()
    try:
        # first row wins, except cutoff: all deployments (incl. hidden twins) must agree
        proxied_ids: set[str] = set()
        declared_cutoffs: dict[str, set[str | None]] = {}
        for entry in await litellm.model_info():
            model_id = entry.get("model_name")
            if isinstance(model_id, str) and str(
                    (entry.get("model_info") or {}).get("mode") or "").lower() \
                    == "audio_transcription":
                transcribers.add(model_id)
            if isinstance(model_id, str):
                declared_cutoffs.setdefault(model_id, set()).add(
                    _knowledge_cutoff(entry.get("model_info") or {})
                )
            shaped = _shape(entry)
            if shaped and shaped["id"] not in proxied_ids:
                proxied_ids.add(shaped["id"])
                proxied.append(shaped)
        _keep_names_apart(proxied)
        for model in proxied:
            cutoffs = declared_cutoffs.get(model["id"], set())
            model["knowledgeCutoff"] = next(iter(cutoffs)) if len(cutoffs) == 1 else None
    except litellm.LiteLLMError as exc:
        cached = _CACHE["value"]
        if not force and cached is not None and cached.get("litellmAvailable"):
            # keep last catalogue on transient gateway failure (forced reads fail closed)
            log.warning("model catalogue refresh failed, keeping the last one: %s", exc)
            _CACHE["at"] = now - _CACHE_TTL_SEC + _RETRY_AFTER_FAILURE_SEC
            return cached
        log.warning("model catalogue is empty: %s", exc)
        available = False

    merged = sorted(proxied, key=lambda m: (
        _MODALITY_ORDER.get(m["modality"], 9), m["provider"], m["id"]))

    def served(model_id: str, kind: str) -> str:
        """`model_id` if served for `kind`, else ``."""
        ok = any(m["id"] == model_id and kind in m["kinds"] for m in merged)
        return model_id if ok else ""

    roles = await settings_store.model_roles()
    default_chat = served(roles.chat, "chat")
    by_kind = {
        # chat fallback rechecked per surface
        kind: served(chosen, kind) or served(default_chat, kind)
        for kind, chosen in (
            ("report", roles.report),
            ("slides", roles.slides),
            ("sheet", roles.sheet),
        )
    }
    # no chat fallback for images
    if image_default := served(roles.image, "image"):
        by_kind["image"] = image_default
    if audio_default := served(roles.audio, "av"):
        by_kind["av"] = audio_default
    strict_images = sorted(
        (
            m for m in merged
            if "image" in m["kinds"]
            and m.get("strictLocal")
            and m.get("dataBoundary") == "self_hosted"
        ),
        key=fallback_order,
    )
    strict_image = strict_image_model(strict_images, "")
    result = {
        "models": merged,
        "litellmAvailable": available,
        "defaultChatModel": default_chat,
        "defaultModelByKind": by_kind,
        "strictImageDefault": strict_image["id"] if strict_image else "",
        "transcriptionModels": sorted(transcribers),
    }
    if not available and (_CACHE["value"] or {}).get("litellmAvailable"):
        # a failed forced read stays its caller's own; other readers keep the last catalogue
        return result
    _CACHE.update(at=now, value=result)
    return result


async def list_models_for_egress() -> dict[str, Any]:
    """Uncached catalogue for privacy/routing; empty on gateway failure (fail closed)."""
    catalogue = await list_models(force=True)
    if catalogue.get("litellmAvailable") is not True:
        return {
            **catalogue,
            "models": [],
            "defaultChatModel": "",
            "defaultModelByKind": {},
            "strictImageDefault": "",
        }
    return catalogue


def invalidate_cache() -> None:
    _CACHE.update(at=0.0, value=None)
