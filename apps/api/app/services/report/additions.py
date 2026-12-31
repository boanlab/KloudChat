"""What an amendment has to add."""

from __future__ import annotations

import re

from app.services import research
from app.services.context import instruction_part
from app.services.report.genres import _REFERENCE_HEADING
from app.services.report.references import _AUTHOR_YEAR

_CITATION_ASK = re.compile(r"저자\s{0,2}연도|괄호\s{0,2}인용|본문\s{0,2}인용|(?<![A-Za-z])APA(?![A-Za-z])")
_ENDPOINT = re.compile(r"(GET|POST|PUT|PATCH|DELETE)\s{0,3}\|?\s{0,3}`?(/[\w/{}:.-]{1,120})")


def _works(sections: list[dict], material: str) -> list[str]:
    """Citable works: reference entries, else author-year-title material lines."""
    refs = next(
        (str(s.get("content") or "") for s in sections
         if _REFERENCE_HEADING.search(str(s.get("heading") or ""))),
        "",
    )
    pool = refs.splitlines() if refs.strip() else (material or "").splitlines()
    out = []
    for line in pool:
        line = line.strip(" -*·\t").replace("**", "")
        if re.search(r"(?:1[5-9]|20)\d{2}", line) and re.search(r"[『「]|\*[^*]{2,}\*", line) \
                and re.match(r"[가-힣A-Z]", line) and len(line) <= 200 and line not in out:
            out.append(line)
    return out[:20]


_UNCONFIRMED = " (검색으로 확인되지 않음)"


async def _mark_unverified_references(sections: list[dict]) -> list[dict]:
    index = next(
        (i for i, s in enumerate(sections)
         if _REFERENCE_HEADING.search(str(s.get("heading") or ""))
         and str(s.get("format") or "markdown") == "markdown"),
        None,
    )
    if index is None:
        return sections
    entries = [line for line in str(sections[index].get("content") or "").split("\n")]
    titles: dict[int, str] = {}
    for n, line in enumerate(entries):
        m = re.search(r"[『「]([^』」]{3,120})[』」]|\*([^*]{3,120})\*", line)
        # web sources carry links: only memory-named works
        if m and "http" not in line and _UNCONFIRMED.strip() not in line:
            titles[n] = (m.group(1) or m.group(2)).strip()
    if not titles:
        return sections
    found = await research.verify_titles(list(dict.fromkeys(titles.values())))
    for n, title in titles.items():
        if found.get(title) is False:
            entries[n] = entries[n].rstrip() + _UNCONFIRMED
    out = list(sections)
    out[index] = {**sections[index], "content": "\n".join(entries)}
    return out


def additions_needed(
    sections: list[dict], request: str, material: str
) -> list[tuple[int, str]]:
    """`(section index, addition)` for asked-for content the draft omitted."""
    instruction = instruction_part(request)
    body_idx = [
        i for i, s in enumerate(sections)
        if not _REFERENCE_HEADING.search(str(s.get("heading") or ""))
        and str(s.get("format") or "markdown") == "markdown"
    ]
    out: list[tuple[int, str]] = []
    body = "\n".join(str(sections[i].get("content") or "") for i in body_idx)
    if _CITATION_ASK.search(instruction) and not _AUTHOR_YEAR.search(body):
        works = _works(sections, material)
        if works:
            listing = "\n".join(f"- {w}" for w in works)
            ask = (
                "Append a (저자 연도) citation to the end of each claim in this section that a "
                "work below supports. Do not use works not on the list. Add nothing to a "
                "sentence no work fits.\n" + listing
            )
            for i in body_idx:
                if len(str(sections[i].get("content") or "")) >= 300:
                    out.append((i, ask))
    return out


def add_missing_endpoints(sections: list[dict], material: str) -> list[dict]:
    """Omitted material API endpoints added to the API section."""
    given: dict[tuple[str, str], str] = {}
    for line in (material or "").splitlines():
        for m, path in _ENDPOINT.findall(line):
            if re.match(r"/(?:GET|POST|PUT|PATCH|DELETE)\b", path):
                continue  # 「GET/POST/PUT」: a list of verbs, not a path
            key = (m, path.rstrip("/"))
            if key not in given:
                rest = line.split(path, 1)[-1]
                note = re.sub(r"^[\s`|:：—–-]{1,200}|[\s`|]{1,200}$", "", rest)
                note = re.sub(r"\s{0,16}\|\s{0,16}", " · ", note)
                given[key] = note[:80]
    body_idx = [
        i for i, s in enumerate(sections)
        if not _REFERENCE_HEADING.search(str(s.get("heading") or ""))
        and str(s.get("format") or "markdown") == "markdown"
    ]
    if len(given) < 5 or not body_idx:
        return sections
    body = "\n".join(str(sections[i].get("content") or "") for i in body_idx)
    written = {(m, p.rstrip("/")) for m, p in _ENDPOINT.findall(body)}
    missing = [k for k in given if k not in written]
    if len(given) - len(missing) >= 0.9 * len(given):
        return sections
    target = max(
        body_idx,
        key=lambda i: (
            len(_ENDPOINT.findall(str(sections[i].get("content") or ""))),
            bool(re.search(r"API|설계|인터페이스", str(sections[i].get("heading") or ""))),
        ),
    )
    rows = "\n".join(f"| {m} | `{p}` | {given[(m, p)] or '-'} |" for m, p in missing[:40])
    addition = (
        "\n\n대화에서 정리한 API 가운데 위에 없는 것은 다음과 같다.\n\n"
        "| 메서드 | 경로 | 설명 |\n|---|---|---|\n" + rows
    )
    out = list(sections)
    out[target] = {**sections[target], "content": str(sections[target]["content"]).rstrip() + addition}
    return out


def only_added(before: str, after: str) -> bool:
    """`after` keeps every line of `before` and is longer."""
    norm = lambda t: re.sub(r"\s+", " ", t).strip()  # noqa: E731
    kept_lines = [norm(line) for line in before.splitlines() if norm(line)]
    after_norm = norm(re.sub(r"\s{0,2}\([^()]{2,60}?(?:1[5-9]|20)\d{2}[a-z]?\)", "", after))
    after_full = norm(after)
    if not after.strip() or len(after) <= len(before):
        return False
    present = sum(
        1 for line in kept_lines
        if line in after_full
        or norm(re.sub(r"\s{0,2}\([^()]{2,60}?(?:1[5-9]|20)\d{2}[a-z]?\)", "", line)) in after_norm
        or all(part.strip() in after_norm for part in re.split(r"(?<=[.!?다])\s", line) if part.strip())
    )
    return present >= 0.95 * len(kept_lines)
