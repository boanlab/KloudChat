"""Per-model usage and latency from the LiteLLM request log."""

from __future__ import annotations

import logging
from collections import defaultdict
from datetime import UTC, datetime, timedelta

import httpx

from app.services import settings_store
from app.services.perf.host import Row

log = logging.getLogger(__name__)

def _when(value) -> datetime | None:
    if not isinstance(value, str) or not value:
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=UTC)


def _pct(values: list[float], q: float) -> float:
    ordered = sorted(values)
    index = min(len(ordered) - 1, max(0, round(q * (len(ordered) - 1))))
    return ordered[index]


def _turned_away(row: dict) -> bool:
    """KloudLLM's `local_saturated` refusal: asked again or sent to the twin, no model failure."""
    meta = row.get("metadata")
    error = meta.get("error_information") if isinstance(meta, dict) else None
    return isinstance(error, dict) and error.get("error_class") == "LocalSaturatedError"


def model_rows(logs: list[dict], start: datetime, end: datetime) -> list[Row]:
    """Per-model stats in [start, end); a "*" `calls` row marks the minute read."""
    groups: dict[str, list[dict]] = defaultdict(list)
    for row in logs:
        began = _when(row.get("startTime"))
        if began is None or not (start <= began < end) or _turned_away(row):
            continue
        model = str(row.get("model_group") or row.get("model") or "?")[:120]
        groups[model].append(row)
    out: list[Row] = [("model", "calls", "*", float(sum(len(v) for v in groups.values())))]
    for model, rows in groups.items():
        latency: list[float] = []
        first: list[float] = []
        errors = tokens = 0
        for row in rows:
            if row.get("status") not in (None, "", "success"):
                errors += 1
            began, ended = _when(row.get("startTime")), _when(row.get("endTime"))
            ms = row.get("request_duration_ms")
            if isinstance(ms, int | float) and ms >= 0:
                latency.append(ms / 1000)
            elif began and ended:
                latency.append(max((ended - began).total_seconds(), 0.0))
            token_at = _when(row.get("completionStartTime"))
            if began and token_at and token_at >= began:
                first.append((token_at - began).total_seconds())
            tokens += int(row.get("completion_tokens") or 0)
        out += [
            ("model", "calls", model, float(len(rows))),
            ("model", "errors", model, float(errors)),
            ("model", "out_tokens", model, float(tokens)),
        ]
        if latency:
            out += [
                ("model", "latency_p50", model, _pct(latency, 0.5)),
                ("model", "latency_p95", model, _pct(latency, 0.95)),
            ]
        if first:
            out += [
                ("model", "ttft_p50", model, _pct(first, 0.5)),
                ("model", "ttft_p95", model, _pct(first, 0.95)),
            ]
    return out


async def model_logs(start: datetime, end: datetime, max_pages: int = 30) -> list[dict] | None:
    """LiteLLM spend log rows in [start, end), or None; no prompts/responses."""
    base, key = await settings_store.litellm_config()
    if not base or not key:
        return None
    fmt = "%Y-%m-%d %H:%M:%S"
    rows: list[dict] = []
    async with httpx.AsyncClient(
        base_url=base.rstrip("/"),
        headers={"Authorization": f"Bearer {key}"},
        timeout=httpx.Timeout(15.0, connect=4.0),
    ) as client:
        for page in range(1, max_pages + 1):
            try:
                response = await client.get(
                    "/spend/logs/v2",
                    params={
                        "start_date": start.strftime(fmt),
                        # inclusive to the second; `model_rows` drops rows past `end`
                        "end_date": (end + timedelta(seconds=1)).strftime(fmt),
                        "page": page,
                        "page_size": 100,
                        "sort_by": "startTime",
                        "sort_order": "asc",
                    },
                )
            except httpx.HTTPError as exc:
                log.info("perf model log unreadable: %s", type(exc).__name__)
                return None if page == 1 else rows
            if response.status_code != 200:
                log.info("perf model log answered %s", response.status_code)
                return None if page == 1 else rows
            body = response.json()
            data = body.get("data") if isinstance(body, dict) else body
            if not isinstance(data, list):
                return rows
            rows += [r for r in data if isinstance(r, dict)]
            total_pages = body.get("total_pages") if isinstance(body, dict) else None
            if len(data) < 100 or (isinstance(total_pages, int) and page >= total_pages):
                break
    return rows
