"""Page counts of an exported file."""

from __future__ import annotations

import io
import re

from app.services.report_export.layout import _format_page
from app.services.report_export.pdf import _ATTACH_START, _FRAME_PADDING_MM, to_pdf


def pdf_pages(data: bytes, until: re.Pattern[str] | None = _ATTACH_START) -> tuple[int, int]:
    """`(total, body)` PDF pages; body ends at the first `until` match."""
    from pypdf import PdfReader

    reader = PdfReader(io.BytesIO(data))
    total = len(reader.pages)
    if until is not None:
        for number, page in enumerate(reader.pages, 1):
            if until.search(page.extract_text() or ""):
                return total, number
    return total, total


def hwpx_pages(
    title: str,
    sections: list[dict],
    *,
    tokens: dict[str, str] | None = None,
    page_settings: dict | None = None,
    title_block: dict | None = None,
    until: re.Pattern[str] | None = _ATTACH_START,
) -> tuple[int, int]:
    """Estimated `.hwpx` page count via `to_pdf` in the hwpx page box; approximate (Nanum vs 함초롬)."""
    settings = dict(_format_page(page_settings, title_block) or {})
    given = settings.get("margins") if isinstance(settings.get("margins"), dict) else {}
    margins = {}
    for side, fallback in (("top", 20.0), ("bottom", 15.0), ("left", 30.0), ("right", 30.0)):
        try:
            value = max(10.0, min(35.0, float(given.get(side, fallback))))
        except (TypeError, ValueError):
            value = fallback
        margins[side] = value - _FRAME_PADDING_MM
    settings["margins"] = margins
    data = to_pdf(title, sections, tokens=tokens, page_settings=settings, title_block=title_block)
    return pdf_pages(data, until)
