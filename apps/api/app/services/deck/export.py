"""A deck as Markdown."""

from __future__ import annotations

from app.services.deck.fields import _PAIRED
from app.services.deck.notes import _entry_line


def to_markdown(title: str, slides: list[dict]) -> str:
    """Deck as Markdown."""
    parts = [f"# {title}", ""]
    for index, slide in enumerate(slides):
        if slide.get("layout") == "title" and index == 0:
            continue
        parts.append(f"## {slide.get('title') or ''}")
        if slide.get("body"):
            parts.append(f"\n> {slide['body']}")
        for bullet in slide.get("bullets") or []:
            parts.append(f"- {bullet}")
        for row in slide.get("rows") or []:
            parts.append("| " + " | ".join(str(cell) for cell in row) + " |")
        for pair in slide.get("metrics") or []:
            if isinstance(pair, list) and len(pair) >= 2:
                parts.append(f"- **{pair[0]}** {pair[1]}")
        for key in _PAIRED:
            for pair in slide.get(key) or []:
                if isinstance(pair, (list, tuple)) and len(pair) >= 2:
                    parts.append(f"- {pair[0]} — {pair[1]}")
        # pattern slides (`slide_patterns`): items and columns are their whole screen
        for item in slide.get("items") or []:
            cells = ([str(c).strip() for c in item if str(c).strip()]
                     if isinstance(item, list) else [_entry_line(item)])
            if cells and cells[0]:
                parts.append("- " + " — ".join(cells))
        for column in slide.get("columns") or []:
            if isinstance(column, dict):
                entries = [str(i).strip() for i in column.get("items") or [] if str(i).strip()]
                parts.append(f"- **{column.get('title') or ''}** " + " · ".join(entries))
        if chart := slide.get("chart"):
            # chart data as a table, not a 「P1: 0 · 7 · 0」 line
            categories = [str(c) for c in chart.get("categories") or []]
            series = [item for item in chart.get("series") or [] if isinstance(item, dict)]
            if series:
                unit = f" ({chart['unit']})" if chart.get("unit") else ""
                head = ["항목" + unit, *(categories or [str(n + 1) for n in range(
                    max(len(item.get("values") or []) for item in series))])]
                parts.append("\n| " + " | ".join(head) + " |")
                parts.append("|" + "---|" * len(head))
                for item in series:
                    values = [str(v) for v in item.get("values") or []]
                    values += [""] * (len(head) - 1 - len(values))
                    parts.append(f"| {item.get('name') or '계열'} | " + " | ".join(values) + " |")
        if slide.get("notes"):
            parts.append(f"\n발표 노트: {slide['notes']}")
        parts.append("")
    return "\n".join(parts).strip() + "\n"
