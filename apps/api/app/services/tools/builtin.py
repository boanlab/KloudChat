"""Built-in tools: search, fetch, code, artifacts, charts, notes; unconfigured ones hidden."""

from __future__ import annotations

import asyncio
import base64
import logging
import math
import re
from datetime import date
from html import unescape
from typing import Any
from urllib.parse import urlsplit

import httpx

from app.core import logs
from app.core.config import settings
from app.services import (
    credibility,
    index_client,
    knowledge,
    korean_papers,
    netguard,
    query_terms,
    sandbox,
    settings_store,
    tools_gateway,
)
from app.services.tools.arithmetic import CALCULATE
from app.services.tools.base import SearchEvidence, Tool, ToolContext, ToolResult
from app.services.tools.sandbox_tools import (
    EXECUTE_CODE,
    RUN_CODE,
    RUN_SKILL_SCRIPT,
    execute_code,  # noqa: F401 — re-exported; services.calc calls builtin.execute_code
)

log = logging.getLogger(__name__)

_FETCH_TIMEOUT = httpx.Timeout(45.0, connect=10.0)


def _truncate(text: str, limit: int) -> str:
    if len(text) <= limit:
        return text
    return text[:limit] + f"\n\n…(이하 {len(text) - limit:,}자 생략)"


# ── web search ─────────────────────────────────────────────────────────


def _terms(query: str) -> list[str]:
    """Query words for scoring."""
    words = re.findall(r"[\w가-힣-]+", query.lower())
    return [w for w in words if len(w) >= 2 and not w.isdigit()]


def _covers(text: str, term: str) -> bool:
    if term in text:
        return True
    # Strip trailing Korean particle/counter (청소년의 → 청소년, 2026년 → 2026).
    return len(term) >= 3 and term[-1] in "의은는이가을를과와에로도년월일" and term[:-1] in text


def _rank(rows: list[dict[str, str]], query: str) -> list[dict[str, str]]:
    """More query words first; own-lane hits get a half-query head start."""
    terms = _terms(query)
    names, _ = _anchors(query)
    head_start = len(terms) // 2 + 1

    def score(row: dict[str, str]) -> int:
        overlap = _overlap(row, terms)
        # Lane hit judged against its own lane query; English lane gets one step.
        lane_query = row.get("lane_query")
        if lane_query:
            lane_terms = _terms(lane_query) or terms
            fits = _overlap(row, lane_terms) * 2 >= len(lane_terms)
            boosted = head_start if row.get("lane") in ("kind", "official") else 1
        else:
            fits = boosted = False
        # Community threads one step down; subject's own site first.
        community = any(_host(row["url"]).endswith(h) for h in _COMMUNITY_HOSTS)
        return (
            overlap
            + (boosted if fits else 0)
            + (2 if _own_site(row, names) else 0)
            - (1 if community else 0)
        )

    if len(terms) < 2 and not names:
        return rows
    return sorted(rows, key=score, reverse=True)


def _overlap(row: dict[str, str], terms: list[str]) -> int:
    text = f"{row['title']} {row['snippet']} {row['url']}".lower()
    return sum(1 for t in terms if _covers(text, t))


def _off_topic(rows: list[dict[str, str]], query: str) -> bool:
    """No result shares a word with the query (engine suspended/captcha)."""
    terms = _terms(query)
    return len(terms) >= 2 and all(_overlap(row, terms) == 0 for row in rows)


#: Front-page paths; answer nothing.
_INDEX_LEAVES = {
    "index",
    "index.html",
    "index.htm",
    "index.do",
    "index.asp",
    "index.php",
    "main.do",
}
#: Per-host hit cap.
_PER_HOST = 2


def _front_page(url: str) -> bool:
    from urllib.parse import urlparse

    parsed = urlparse(url)
    if parsed.query:
        return False
    path = parsed.path.rstrip("/")
    return not path or path.rsplit("/", 1)[-1].lower() in _INDEX_LEAVES


def _host(url: str) -> str:
    from urllib.parse import urlparse

    return urlparse(url).netloc.lower().removeprefix("www.").removeprefix("m.")


#: Korean boards/Q&A: kept, ranked lower.
_COMMUNITY_HOSTS = (
    "instiz.net",
    "dcinside.com",
    "fmkorea.com",
    "ppomppu.co.kr",
    "clien.net",
    "kin.naver.com",
    "a-ha.io",
    "cafe.daum.net",
    "cafe.naver.com",
)

#: Subjectless Latin words.
_LATIN_STOPWORDS = frozenset(
    "the a an and or of to in on for with is are was be do does how what when where "
    "which who why can i my me you your it its this that these those need needed current "
    "latest new best top vs from by at as into about".split()
)
#: Never-useful hosts: social feeds, foreign Q&A, adult sites.
_UNWANTED_HOSTS = (
    "tiktok.com",
    "instagram.com",
    "pinterest.",
    "facebook.com",
    "x.com",
    "twitter.com",
    "threads.net",
    "teamblind.com",
    "hinative.com",
    "reddit.com",
    "quora.com",
)
_UNWANTED = re.compile(r"야동|섹스|성인\s*(?:사이트|영상)|19금|porn|xxx|hentai|에로|성인야", re.I)


#: Korean places used without 시·구·동 suffix.
_KR_TOWNS = frozenset(
    "분당 판교 강남 홍대 잠실 일산 광교 동탄 송도 해운대 서면 명동 이태원 여의도 마곡 상암 위례 "
    "목동 노원 수지 죽전 정자 서현 야탑 미금 평촌 산본 부평 성남 용인 수원 화성 오산 평택 천안 "
    "세종 대전 대구 부산 광주 울산 인천 서울 제주 강릉 속초 춘천 원주 청주 전주 여수 순천 포항 "
    "경주 창원 김해 진주 목포 군산 안산 시흥 김포 파주 남양주 구리 하남 고양 의정부 광명 안양 "
    "군포 의왕 과천 양주 포천 동두천 이천 여주 안성 양평 가평 연천".split()
)
_KR_PLACE = re.compile(r"[가-힣]{1,4}(?:특별시|광역시|시|구|군|읍|면|동|리)(?=\s|$)")


def _places(query: str) -> list[str]:
    """Korean place stems in the query (성남시 → 성남)."""
    found: list[str] = []
    for token in re.findall(r"[가-힣]+", query):
        if token in _KR_TOWNS:
            found.append(token)
        elif _KR_PLACE.fullmatch(token) and len(token) >= 3:
            stem = re.sub(r"(?:특별시|광역시|시|구|군|읍|면|동|리)$", "", token)
            if len(stem) >= 2:
                found.append(stem)
    return found


def _anchors(query: str) -> tuple[list[str], list[str]]:
    """Query proper nouns as `(names, versions)`; hits need one name and every version."""
    names: list[str] = []
    versions: list[str] = []
    for token in re.findall(r"[A-Za-z][A-Za-z0-9.+#_-]*|\d+(?:\.\d+)+|[A-Za-z]-\d+", query):
        lowered = token.lower().strip(".-")
        if lowered in _LATIN_STOPWORDS:
            continue
        if any(ch.isdigit() for ch in lowered):
            versions.append(lowered)
        elif len(lowered) >= 4:
            names.append(lowered)
    # Bare major version after a name (Node.js 22).
    for match in re.finditer(r"[A-Za-z][A-Za-z.+#_-]*\s+(\d{1,3})(?![\d.])", query):
        versions.append(match.group(1))
    return names, versions


#: Titles mostly in other scripts.
_OTHER_SCRIPTS = re.compile(r"[\u0400-\u04FF\u0E00-\u0E7F\u0600-\u06FF\u0590-\u05FF]")


def _foreign_script(title: str) -> bool:
    letters = [ch for ch in title if ch.isalpha()]
    return bool(letters) and sum(1 for ch in letters if _OTHER_SCRIPTS.match(ch)) * 3 > len(letters)


def _anchored(
    row: dict[str, str], anchors: tuple[list[str], list[str]], places: list[str] = ()
) -> bool:
    names, versions = anchors
    text = f"{row['title']} {row['snippet']} {row['url']}".lower()
    if names and not any(name in text for name in names):
        return False
    if not all(version in text for version in versions):
        return False
    return all(place in text for place in places)


def _own_site(row: dict[str, str], names: list[str]) -> bool:
    """Subject's own domain (nodejs.org for Node.js)."""
    host = _host(row["url"]).replace("-", "")
    return any(re.sub(r"[^a-z0-9]", "", name) in host for name in names if len(name) >= 4)


def _unwanted(row: dict[str, str]) -> bool:
    host = _host(row["url"])
    if any(host == h or host.endswith("." + h) or h in host for h in _UNWANTED_HOSTS):
        return True
    return bool(_UNWANTED.search(f"{row['title']} {row['url']}")) or _foreign_script(row["title"])


def _select(rows: list[dict[str, str]], query: str, count: int) -> list[dict[str, str]]:
    """Best `count` rows: filtered, front pages benched, per-host cap, then `_rank`."""
    seen: set[str] = set()
    per_host: dict[str, int] = {}
    kept: list[dict[str, str]] = []
    benched: list[dict[str, str]] = []
    anchors = _anchors(query)
    places = _places(query)
    for row in rows:
        url = row["url"].rstrip("/")
        if not url or url in seen:
            continue
        seen.add(url)
        if _unwanted(row) or not _anchored(row, anchors, places):
            continue
        host = _host(url)
        if _front_page(url) or per_host.get(host, 0) >= _PER_HOST:
            benched.append(row)
            continue
        per_host[host] = per_host.get(host, 0) + 1
        kept.append(row)
    # Pad a thin list with benched hits.
    kept.extend(benched[: max(0, count - len(kept))])
    return _rank(kept, query)[:count]


def _latin_only(query: str) -> str:
    """Latin/numeric tokens, or whole query if fewer than two."""
    tokens = [
        t
        for t in re.findall(r"[A-Za-z][A-Za-z0-9.+#_'-]*|\d[\d.]*", query)
        if t.lower() not in ("arxiv", "doi", "paper", "preprint")
    ]
    return " ".join(tokens) if len(tokens) >= 2 else query


#: Korean intent words → English for the English lane.
_INTENT_EN = [
    # Specific intents first; only first two travel.
    (re.compile(r"지원\s*종료|서비스\s*종료|종료일|EOL", re.I), "end of life"),
    (re.compile(r"마감일|마감|제출\s*기한"), "deadline"),
    (re.compile(r"최신\s*버전|최신\s*판"), "latest version"),
    (re.compile(r"릴리스|출시"), "release"),
    (re.compile(r"가격|요금|비용"), "price"),
    (re.compile(r"취약점|보안\s*권고"), "vulnerability"),
    (re.compile(r"오류|에러"), "error"),
    (re.compile(r"설치"), "install"),
    (re.compile(r"사양|스펙"), "specs"),
    (re.compile(r"비교|차이"), "vs"),
    (re.compile(r"공식"), "official"),
    (re.compile(r"등록|신청"), "registration"),
    (re.compile(r"비자|비자\s*면제"), "visa"),
    (re.compile(r"지원\s*정책|정책"), "support policy"),
    (re.compile(r"일정|날짜"), "dates"),
]

#: Time words that empty a `site:go.kr` search.
_TIME_NOISE = re.compile(r"\b20\d\d년?\b|올해|작년|내년|최근|지금|현재|오늘|요즘")


def _core_query(query: str) -> str:
    return re.sub(r"\s+", " ", _TIME_NOISE.sub(" ", query)).strip() or query


#: dates and framing words a broader retry drops (「2026년 10월 초 … 금리 비교」)
_RETRY_NOISE = re.compile(
    r"\d{1,2}월\s{0,2}(?:초|중순|말)?|\d{1,2}일|이번\s{0,2}(?:주|달)|"
    r"(?<!\S)(?:비교|정리|현황|수준|추천|방법|알려\s{0,2}줘|기준)(?!\S)")


def _broader_query(query: str) -> str:
    """One broader query after an empty search: no dates or framing words, at most five
    words."""
    words = re.sub(r"\s+", " ", _RETRY_NOISE.sub(" ", _core_query(query))).strip().split()
    return " ".join(words[-5:]) if words else query


def _english_query(query: str) -> str:
    """English-lane query: Latin tokens plus intent words, else whole query."""
    tokens = [
        t
        for t in re.findall(r"[A-Za-z][A-Za-z0-9.+#_'-]*|\d[\d.]*", query)
        if t.lower() not in ("arxiv", "doi", "paper", "preprint")
    ]
    if not tokens or all(t[0].isdigit() for t in tokens):
        return query
    extras = [word for pattern, word in _INTENT_EN if pattern.search(query)]
    if len(tokens) < 2 and not extras:
        return query
    return " ".join([*tokens, *extras[:2]])


#: Paper-question cues.
_PAPER_CUES = re.compile(r"논문|arxiv|\bdoi\b|preprint|학술지|저널|\bpaper\b", re.I)

#: SearXNG params per search kind lane; "web" none.
_LANES: dict[str, dict[str, str]] = {
    "news": {"categories": "news", "time_range": "month"},
    "papers": {"categories": "science"},
    "code": {"categories": "it"},
}


#: Caller search hints (`context.search_hints` or model).
_TIME_RANGES = ("day", "week", "month", "year")
_LANGUAGES = {"ko": "ko-KR", "ko-KR": "ko-KR", "en": "en"}


async def _searxng(
    base_url: str,
    query: str,
    count: int,
    *,
    fresh: bool = False,
    kind: str = "web",
    hints: dict[str, Any] | None = None,
) -> list[dict[str, str]]:
    """Hits from general plus kind/English/official lanes; fitting lane hits first."""
    from app.services.context import search_site_scope

    hints = hints or {}
    search_url = f"{base_url.rstrip('/')}/search"
    query, site = search_site_scope(query, hints.get("site"))
    q = f"{query} site:{site}" if site else query
    base: dict[str, Any] = {"q": q, "format": "json", "safesearch": 2, "language": "ko-KR"}
    if hints.get("language") in _LANGUAGES:
        base["language"] = _LANGUAGES[str(hints["language"])]
    if hints.get("time_range") in _TIME_RANGES:
        base["time_range"] = hints["time_range"]
    lane_requests: list[tuple[str, dict[str, Any]]] = []
    lane = _LANES.get("news" if fresh and kind == "web" else kind)
    if lane:
        lane_params = {**base, **lane}
        if hints.get("time_range") in _TIME_RANGES:
            lane_params["time_range"] = hints["time_range"]
        if kind == "papers":
            # English titles; Korean locale pulls unrelated journals.
            paper_query = _latin_only(query)
            lane_params.update(
                q=f"{paper_query} site:{site}" if site else paper_query, language="en"
            )
        lane_requests.append(("kind", lane_params))
    if kind == "web" and base["language"] != "en" and not site:
        names, _ = _anchors(query)
        english = _english_query(query)
        if names and english != query:
            lane_requests.append(("english", {**base, "q": english, "language": "en"}))
    if hints.get("official") and not site:
        lane_requests.append(("official", {**base, "q": f"{_core_query(query)} site:go.kr"}))
    async with tools_gateway.client(timeout=_FETCH_TIMEOUT) as client:
        responses = await asyncio.gather(
            client.get(search_url, params=base),
            *(client.get(search_url, params=params) for _, params in lane_requests),
            return_exceptions=True,
        )
    general = responses[0]
    if isinstance(general, BaseException):
        raise general
    general.raise_for_status()
    hits: list[dict[str, str]] = []

    def collect(payload: dict[str, Any], *, lane: str = "", lane_query: str = "") -> None:
        # Over-fetch, then `_select`.
        for row in (payload.get("results") or [])[: count * 3]:
            hits.append(
                {
                    "title": row.get("title") or "",
                    "url": row.get("url") or "",
                    "snippet": row.get("content") or "",
                    "published": str(row.get("publishedDate") or "")[:10],
                    **{key: row[key] for key in ("authors", "journal", "doi")
                       if row.get(key)},
                    **({"lane": lane, "lane_query": lane_query} if lane else {}),
                }
            )

    for (tag, params), laned in zip(lane_requests, responses[1:], strict=True):
        if not isinstance(laned, BaseException) and laned.status_code < 400:
            collect(laned.json(), lane=tag, lane_query=str(params["q"]))
    collect(general.json())
    if site:
        scoped_hits = []
        for hit in hits:
            try:
                host = urlsplit(hit["url"]).hostname or ""
            except ValueError:
                continue
            if host == site or host.endswith("." + site):
                scoped_hits.append(hit)
        hits = scoped_hits
    terms = _terms(query)
    # Official lane hits need query-word overlap.
    hits = [h for h in hits if h.get("lane") != "official" or _overlap(h, terms) > 0]
    return _select(hits, query, count)


async def _read(base_url: str, url: str, formats: list[str], **options: Any) -> dict[str, Any]:
    """Shim `data` for `url`; `{}` on failure."""
    if not base_url:
        return {}
    # SSRF guard: no fetching the deployment's own network.
    if reason := await netguard.refusal(url):
        log.info("scrape refused: %s", reason)
        return {}
    try:
        async with tools_gateway.client(timeout=_FETCH_TIMEOUT) as client:
            response = await client.post(
                f"{base_url.rstrip('/')}/v1/scrape",
                headers={"Authorization": f"Bearer {settings.scraper_api_key}"},
                json={"url": url, "formats": formats, **options},
            )
            response.raise_for_status()
            payload = response.json()
    except (httpx.HTTPError, ValueError) as exc:
        log.info("scrape failed: %s", logs.safe(exc))
        return {}
    if isinstance(payload, dict) and payload.get("success") is False:
        # Reader up but failing: logged loudly, else searches read nothing silently.
        log.warning(
            "scrape reported failure: %s", logs.safe(str(payload.get("error") or "")[:200]),
        )
        _scrape_failures[0] += 1
        if _scrape_failures[0] == _SCRAPE_ALARM:
            # Health check can pass while reads fail; only this counter notices.
            log.error(
                "the page reader has failed %d times in a row — searches are reading no "
                "pages; check the crawl4ai shim", _SCRAPE_ALARM,
            )
        return {}
    _scrape_failures[0] = 0
    data = payload.get("data") or payload if isinstance(payload, dict) else {}
    return data if isinstance(data, dict) else {}


async def _scrape(base_url: str, url: str) -> str:
    """Page Markdown via shim; "" on failure. Key sent for bare-shim deployments."""
    data = await _read(base_url, url, ["markdown"])
    return str(data.get("markdown") or data.get("content") or "").strip()


async def scrape_html(base_url: str, url: str) -> str:
    """Raw page HTML incl. head; "" on failure."""
    data = await _read(base_url, url, ["rawHtml"], onlyMainContent=False)
    return str(data.get("rawHtml") or "")


#: Consecutive reader failures and outage threshold.
_scrape_failures = [0]
_SCRAPE_ALARM = 20


#: Shared with shelf ingestion and `services.research`.
scrape = _scrape
searxng = _searxng


def _search_source_url(value: Any) -> str | None:
    """Structurally valid HTTP(S) URL; network checks are netguard's."""
    if not isinstance(value, str):
        return None
    url = value.strip()
    if not url or "\\" in url or any(c.isspace() or ord(c) < 32 or ord(c) == 127 for c in url):
        return None
    try:
        parsed = urlsplit(url)
        if parsed.scheme not in {"http", "https"} or not parsed.hostname:
            return None
        if parsed.username is not None or parsed.password is not None:
            return None
        # Port access validates the port.
        _ = parsed.port
    except ValueError:
        return None
    return url


_SURVEY = re.compile(r"\b(?:survey|sok|systematization|review|overview|taxonomy)\b", re.I)

#: Method/benchmark name pattern (StruQ, CaMeL).
_WORK_NAME = re.compile(
    r"(?<![\w-])([A-Z][a-z]{1,12}[A-Z][A-Za-z0-9]{0,12}|[A-Z]{4,10}[a-z]{0,3}[A-Z]?[A-Za-z]{0,6})(?![\w-])"
)
#: Non-work names: acronyms, companies, venues, formats.
_NOT_A_WORK = frozenset("""
LLM LLMs MLLM MLLMs ASR ASRs SOTA OpenAI NeurIPS ICLR ICML USENIX IEEE SIGSAC ACL EMNLP NAACL
AAAI KDD COLM HTML JSON URL URLs API APIs GPU GPUs CPU USA OWASP MITRE GitHub ArXiv PyTorch
HuggingFace LangChain ChatGPT DeepSeek RLHF SFT DPO KTO PPO LoRA BERT RoBERTa DeBERTa MacBook
TODO NOTE FAQ RGB PGD GCG AUROC AUC ROC TPR FPR BLEU ROUGE ReAct CoT RAG SQL XSS PDF CSV
""".split())
_CHASE_PAPERS = 4
_CHASE_NAMES = 6


def _arxiv_html(url: str) -> str | None:
    """arXiv full-text HTML URL."""
    m = re.search(r"arxiv\.org/(?:abs|pdf|html)/(\d{4}\.\d{4,5})", url or "")
    return f"https://arxiv.org/html/{m.group(1)}" if m else None


def cited_works(texts: list[str], known: str, limit: int = _CHASE_NAMES) -> list[str]:
    """Works cited by several papers; single-paper and already-hit names excluded."""
    docs = []
    for text in texts:
        names = {n for n in _WORK_NAME.findall(text or "") if n not in _NOT_A_WORK}
        docs.append(names)
    counts: dict[str, int] = {}
    for names in docs:
        for n in names:
            counts[n] = counts.get(n, 0) + 1
    lowered = (known or "").lower()
    ranked = sorted(
        (n for n, c in counts.items() if c >= 2 and n.lower() not in lowered),
        key=lambda n: (-counts[n], n),
    )
    return ranked[:limit]


async def _chase_citations(
    backends: Any, hits: list[dict[str, Any]], topic: str, hints: dict[str, Any]
) -> list[dict[str, Any]]:
    """Hits for commonly cited works, one per name."""
    pages = [u for u in (_arxiv_html(str(h.get("url") or "")) for h in hits) if u]
    pages = list(dict.fromkeys(pages))[:_CHASE_PAPERS]
    if len(pages) < 2:
        return []
    texts = await asyncio.gather(*(_scrape(backends.fetch, u) for u in pages))
    known = " ".join(str(h.get("title") or "") for h in hits)
    names = cited_works([t for t in texts if isinstance(t, str)], known)
    if not names:
        return []
    words = " ".join([w for w in topic.split() if w.lower() not in ("survey", "sok")][:3])
    found = await asyncio.gather(
        *(_searxng(backends.search, f"{n} {words}", 5, kind="papers", hints=hints) for n in names),
        return_exceptions=True,
    )
    out = []
    for name, batch in zip(names, found, strict=True):
        if not isinstance(batch, list):
            continue
        match = next(
            (
                h for h in batch
                if isinstance(h, dict) and name.lower() in str(h.get("title") or "").lower()
            ),
            None,
        )
        if match:
            out.append(match)
    return out


#: Literature lookup: queries per call, hits kept.
_MAX_PLANNED = 6
_MAX_PLANNED_HITS = 24


def _interleave(batches: list[list[dict[str, Any]]], limit: int) -> list[dict[str, Any]]:
    """Round-robin hits across queries, unique URLs, up to `limit`."""
    out: list[dict[str, Any]] = []
    seen: set[str] = set()
    for rank in range(max((len(b) for b in batches), default=0)):
        for batch in batches:
            if rank < len(batch) and isinstance(batch[rank], dict):
                url = str(batch[rank].get("url") or "")
                if url and url not in seen:
                    seen.add(url)
                    out.append(batch[rank])
                    if len(out) >= limit:
                        return out
    return out


def _usable_hits(hits: list[Any]) -> list[dict[str, Any]]:
    """Hits with a fetchable source URL, title and snippet as strings."""
    return [
        {
            **hit,
            "url": url,
            "title": hit.get("title") if isinstance(hit.get("title"), str) else "",
            "snippet": hit.get("snippet") if isinstance(hit.get("snippet"), str) else "",
        }
        for hit in hits
        if isinstance(hit, dict) and (url := _search_source_url(hit.get("url")))
    ]


async def web_search(args: dict[str, Any]) -> ToolResult:
    query = str(args.get("query") or "").strip()
    # A JSON-encoded string is parsed, never iterated character by character.
    planned = query_terms.query_list(args.get("queries"))[:_MAX_PLANNED]
    if not query and planned:
        query = planned[0]
    # Names whose presence in the read text decides the answer (「OpenRouter를 쓴 논문」).
    verify = query_terms.query_list(args.get("verify"))[:3]
    if not query:
        return ToolResult(content="오류: query 가 비었습니다.", failed=True)
    kind = str(args.get("kind") or "web")
    if kind in ("korean_papers", "kci"):  # "kci": alias
        return await _korean_papers_search(query)
    if kind not in ("web", *_LANES):
        kind = "web"
    if kind == "web" and _PAPER_CUES.search(query):
        # Paper question: science lane, not blogs.
        kind = "papers"

    backends = await settings_store.tools_config()
    # Time-sensitive → news lane too.
    from app.services.context import needs_web_search

    hints = {k: args.get(k) for k in ("site", "time_range", "language", "official") if args.get(k)}
    try:
        if planned:
            batches = await asyncio.gather(
                *(
                    _searxng(backends.search, q, 8, kind="papers", hints=hints)
                    for q in planned
                ),
                return_exceptions=True,
            )
            hits = _interleave([b for b in batches if isinstance(b, list)], _MAX_PLANNED_HITS)
            # Surveys first: read in full, name foundational papers.
            hits.sort(key=lambda h: not _SURVEY.search(str(h.get("title") or "")))
            # Commonly cited works up front; not for a named-entity check.
            chased = [] if verify else await _chase_citations(
                backends, hits, planned[1] if len(planned) > 1 else planned[0], hints
            )
            seen = {str(h.get("url") or "") for h in hits}
            chased = [h for h in chased if str(h.get("url") or "") not in seen]
            hits = (chased + hits)[: _MAX_PLANNED_HITS + len(chased)]
            query = " · ".join(planned)
        else:
            hits = await _searxng(
                backends.search,
                query,
                (
                    max(settings.web_search_results, 8)
                    if args.get("scholarly")
                    else settings.web_search_results
                ),
                fresh=needs_web_search(query),
                kind=kind,
                hints=hints,
            )
    except (httpx.HTTPError, ValueError) as exc:
        return ToolResult(content=f"오류: 검색에 실패했습니다 ({exc}).", failed=True)
    if kind == "papers" and korean_papers.wanted(query):
        # Korean research: KCI·DBpia·RISS first.
        found = await korean_papers.search(query, 4)
        seen = {str(h.get("url") or "") for h in found}
        hits = [*found, *(h for h in hits if str(h.get("url") or "") not in seen)]
    hits = _usable_hits(hits)
    if (not hits and not planned and kind == "web"
            and (broader := _broader_query(query)) != query):
        # one reformulated retry, without the date window, before the empty answer
        try:
            retried = await _searxng(
                backends.search, broader, settings.web_search_results, kind=kind,
                hints={k: v for k, v in hints.items() if k != "time_range"},
            )
        except (httpx.HTTPError, ValueError):
            retried = []
        if hits := _usable_hits(retried):
            query = broader
    # Low-credibility sites withheld while three others remain.
    trusted = [hit for hit in hits if credibility.tier(hit["url"]) > 0]
    if len(trusted) >= 3:
        hits = trusted
    hits.sort(key=lambda hit: credibility.tier(hit["url"]) < 2)
    if not hits:
        # what to do next, as for unrelated results: answer from what is known, not refuse
        return ToolResult(
            content=(
                f"'{query}' 에 대한 검색 결과가 없습니다. 같은 검색을 되풀이하지 말고, 아는 것과 "
                "밝힌 가정으로 답하되 검색으로 확인하지 못한 수치·사실은 그렇다고 밝히세요."
            ),
            detail="0개 결과", empty=True,
        )
    if not planned and _off_topic(hits, query):
        return ToolResult(
            content=(
                f"'{query}' 검색 결과가 질문과 무관한 것뿐입니다 — 검색 엔진이 제대로 "
                "응답하지 않는 것 같습니다. 같은 검색을 되풀이하지 말고, 아는 것으로 답하되 "
                "검색으로 확인하지 못했다고 밝히세요."
            ),
            detail=f"{len(hits)}개 결과 · 모두 무관",
            empty=True,
        )

    reads = max(settings.web_search_scrape, 5) if planned else settings.web_search_scrape
    if verify:
        # Paper pages and PDFs first: the named entity is checked in their full text.
        hits.sort(key=lambda hit: _verify_rank(hit, verify))
        bodies = await asyncio.gather(*(_full_text(backends.fetch, h["url"]) for h in hits[:reads]))
        hits, bodies = _confirmed_first(hits, list(bodies), verify)
    else:
        # Top few read in full; rest as fetchable titles.
        bodies = await asyncio.gather(*(_scrape(backends.fetch, h["url"]) for h in hits[:reads]))

    lines = [f"'{query}' 검색 결과:\n"]
    usable_sources: list[str] = []
    for i, hit in enumerate(hits):
        dated = f"게시일 {hit['published']} · " if hit.get("published") else ""
        lines.append(f"[{i + 1}] {hit['title']}\n{hit['url']}\n{dated}{hit['snippet']}")
        body = bodies[i] if i < len(bodies) and isinstance(bodies[i], str) else ""
        if hit["snippet"].strip() or body.strip():
            usable_sources.append(hit["url"])
        if verify and i < len(bodies):
            lines.append(_verify_note(body, verify))
        if body:
            lines.append(f"본문 발췌:\n{_truncate(_around(body, verify), 4000)}")
        lines.append("")

    scraped = sum(1 for b in bodies if b)
    return ToolResult(
        content="\n".join(lines),
        detail=f"{len(hits)}개 결과 · {scraped}개 본문 읽음",
        # Link-only results can't release the current-fact gate.
        search_evidence=SearchEvidence(tuple(usable_sources)) if usable_sources else None,
    )


def _verify_rank(hit: dict[str, Any], names: list[str]) -> tuple[bool, bool]:
    """Sort key: hits naming the entity, then scholarly hosts, first."""
    text = f"{hit.get('title') or ''} {hit.get('snippet') or ''}"
    named = any(query_terms.mentions(text, name) for name in names)
    scholarly = any(host in str(hit.get("url") or "") for host in _FULL_TEXT_HOSTS)
    return (not named, not scholarly)


#: Hosts whose papers have a readable full text.
_FULL_TEXT_HOSTS = (
    "arxiv.org", "aclanthology.org", "openreview.net", "proceedings.", "papers.nips.cc",
    "neurips.cc", "mlr.press", "dl.acm.org", "usenix.org", "ojs.aaai.org",
)
_ACL_PAGE = re.compile(r"^(https?://aclanthology\.org/(?:\d{4}\.[\w-]+\.\d+|[A-Z]\d{2}-\d{4}))/?$")
_OPENREVIEW_PAGE = re.compile(r"^https?://openreview\.net/forum\?id=([\w-]+)")


def full_text_url(url: str) -> str | None:
    """Full-text address of a paper landing page (arXiv HTML, ACL/OpenReview PDF), or None."""
    if (url or "").lower().endswith(".pdf"):
        return None
    if found := _arxiv_html(url):
        return found
    if match := _ACL_PAGE.match(url or ""):
        return match.group(1) + ".pdf"
    if match := _OPENREVIEW_PAGE.match(url or ""):
        return f"https://openreview.net/pdf?id={match.group(1)}"
    return None


async def _full_text(base_url: str, url: str) -> str:
    """Paper full text when a full-text address exists, else the page itself."""
    if (full := full_text_url(url)) and (body := await _scrape(base_url, full)):
        return body
    return await _scrape(base_url, url)


def _confirmed_first(
    hits: list[dict[str, Any]], bodies: list[Any], names: list[str]
) -> tuple[list[dict[str, Any]], list[Any]]:
    """Read hits whose text names the entity first; bodies stay aligned, unread hits last."""
    def named(i: int) -> bool:
        body = bodies[i]
        return isinstance(body, str) and any(query_terms.mentions(body, n) for n in names)

    read = sorted(range(len(bodies)), key=lambda i: not named(i))
    return [hits[i] for i in read] + hits[len(bodies):], [bodies[i] for i in read]


def _verify_note(body: Any, names: list[str]) -> str:
    """One line saying whether the read text names the entity."""
    label = ", ".join(f"'{n}'" for n in names)
    if not isinstance(body, str) or not body:
        return f"본문 확인: 본문을 읽지 못해 {label} 언급 여부를 확인하지 못함"
    found = [n for n in names if query_terms.mentions(body, n)]
    if found:
        return "본문 확인: " + ", ".join(f"'{n}'" for n in found) + " 언급 있음"
    return f"본문 확인: 읽은 본문에 {label} 언급 없음"


def _around(body: str, names: list[str]) -> str:
    """Excerpt starting near the first mention of a name, so the cut keeps it."""
    if not names or not isinstance(body, str):
        return body
    lowered = body.lower()
    spots = [lowered.find(n.lower()) for n in names if lowered.find(n.lower()) >= 0]
    if not spots or min(spots) < 3000:
        return body
    start = max(0, min(spots) - 1500)
    return body[:800] + "\n…\n" + body[start:]


async def _korean_papers_search(query: str) -> ToolResult:
    """Korean papers via search backend, with landing-page metadata."""
    hits = await korean_papers.search(query, max(settings.web_search_results, 8))
    if not hits:
        return ToolResult(content=f"'{query}' 에 대한 국내 학술 논문 검색 결과가 없습니다.",
                          detail="국내 논문 0개 결과", empty=True)
    lines = [f"'{query}' 국내 학술 논문(KCI·DBpia·RISS 등) 검색 결과:\n"]
    usable: list[str] = []
    for i, hit in enumerate(hits, 1):
        volume = str(hit.get("volume") or "")
        venue = str(hit.get("journal") or "") + (
            f" {volume}권" if volume and hit.get("journal") else "") + (
            f" {hit['issue']}호" if volume and hit.get("journal") and hit.get("issue") else "")
        meta = " · ".join(x for x in (
            ", ".join(hit.get("authors") or []), str(hit.get("published") or ""), venue,
            f"DOI {hit['doi']}" if hit.get("doi") else "") if x)
        lines.append(f"[{i}] {hit['title']}\n{hit['url']}\n" + (f"{meta}\n" if meta else "")
                     + str(hit.get("snippet") or ""))
        lines.append("")
        if (url := _search_source_url(hit.get("url"))) is not None:
            usable.append(url)
    return ToolResult(
        content="\n".join(lines),
        detail=f"국내 논문 {len(hits)}개 결과",
        search_evidence=SearchEvidence(tuple(usable)) if usable else None,
    )


#: Links read in one call (the user's own message, read before answering).
MAX_GIVEN_LINKS = 6


async def _fetch_urls(urls: list[str]) -> ToolResult:
    """Several links read together, each numbered with its address for citation."""
    backends = await settings_store.tools_config()

    async def one(url: str) -> str:
        if not url.startswith(("http://", "https://")) or await netguard.refusal(url):
            return ""
        return await _full_text(backends.fetch, url)

    bodies = await asyncio.gather(*(one(u) for u in urls))
    share = 20_000 // max(len(urls), 1)
    lines = ["사용자가 준 링크를 읽은 결과:\n"]
    for i, (url, body) in enumerate(zip(urls, bodies, strict=True), 1):
        lines.append(f"[{i}] 사용자가 준 링크\n{url}")
        lines.append(_truncate(body, share) if body else "(이 링크는 읽지 못했습니다.)")
        lines.append("")
    read = sum(1 for b in bodies if b)
    if not read:
        return ToolResult(
            content="\n".join(lines) + "\n오류: 준 링크를 하나도 읽지 못했습니다.",
            detail=f"링크 {len(urls)}개 · 읽지 못함", failed=True,
        )
    return ToolResult(content="\n".join(lines), detail=f"링크 {read}/{len(urls)}개 읽음")


async def fetch_url(args: dict[str, Any]) -> ToolResult:
    urls = [u for u in query_terms.query_list(args.get("urls")) if "://" in u]
    if len(urls) > 1:
        return await _fetch_urls(list(dict.fromkeys(urls))[:MAX_GIVEN_LINKS])
    url = str(args.get("url") or (urls[0] if urls else "")).strip()
    if not url.startswith(("http://", "https://")):
        return ToolResult(content="오류: http(s) URL 이 필요합니다.", failed=True)
    # Distinct from unreadable so the model won't retry.
    if reason := await netguard.refusal(url):
        return ToolResult(content=f"오류: {reason} ({url})", failed=True)
    backends = await settings_store.tools_config()
    body = await _scrape(backends.fetch, url)
    if not body:
        return ToolResult(content=f"오류: {url} 을 읽지 못했습니다.", failed=True)
    return ToolResult(content=_truncate(body, 20_000), detail=f"{len(body):,}자")


# ── registry ───────────────────────────────────────────────────────────

WEB_SEARCH = Tool(
    name="web_search",
    description=(
        "웹을 검색하고 상위 결과의 본문을 읽어 옵니다. 최신 정보, 뉴스, 통계처럼 "
        "바깥세상의 사실을 확인할 때 사용하세요. 이 대화 안의 내용이나 사용자가 준 "
        "자료를 찾는 데는 쓰지 않습니다. 논문·학술 자료는 kind=papers, "
        "코드·라이브러리·오류 메시지는 kind=code, 시사·사건은 kind=news 로 검색하면 "
        "그 분야 엔진이 함께 답합니다. 국내 학술 논문(한국 연구·국내 동향)은 "
        "kind=korean_papers 로 KCI·DBpia·RISS 등의 논문을 저자·연도·학술지와 함께 찾습니다. "
        "공식 출처가 필요하면 site 나 official 을, "
        "최근 것만 필요하면 time_range 를, 해외 자료는 language=en 을 주세요."
    ),
    parameters={
        "type": "object",
        "properties": {
            "query": {
                "type": "string",
                "description": "검색어. 자연어 질문보다 핵심 키워드가 낫습니다.",
            },
            "kind": {
                "type": "string",
                "enum": ["web", "news", "papers", "korean_papers", "code"],
                # what each kind is for is in the tool's description; said once per hop
                "description": "검색 종류. 생략하면 web(일반).",
            },
            "site": {
                "type": "string",
                "description": "이 도메인 안에서만 찾습니다. 예: neurips.cc, kosaf.go.kr",
            },
            "official": {
                "type": "boolean",
                "description": "정부·공공기관(go.kr) 자료를 함께 찾습니다. 제도·신청·기한 질문에.",
            },
            "time_range": {
                "type": "string",
                "enum": ["day", "week", "month", "year"],
                "description": "이 기간 안의 자료만. 최신 소식은 week, 올해 제도는 year.",
            },
            "language": {
                "type": "string",
                "enum": ["ko", "en"],
                "description": "결과 언어. 해외 제품·논문·표준은 en.",
            },
        },
        "required": ["query"],
    },
    run=web_search,
    label="웹 검색 중",
    title="웹 검색",
)

FETCH_URL = Tool(
    name="fetch_url",
    description=(
        "특정 URL 의 본문을 마크다운으로 읽어 옵니다. 검색 결과의 출처를 직접 확인할 때 사용하세요."
    ),
    parameters={
        "type": "object",
        "properties": {"url": {"type": "string", "description": "읽을 페이지의 전체 URL"}},
        "required": ["url"],
    },
    run=fetch_url,
    label="문서 읽는 중",
    title="문서 읽기",
)

#: Nominatim geocoding (reads Korean names) and Open-Meteo forecast; both keyless.
_GEOCODE_URL = "https://nominatim.openstreetmap.org/search"
_FORECAST_URL = "https://api.open-meteo.com/v1/forecast"
_WEATHER_AGENT = "KloudChat/1.0 (weather tool)"
_WMO = {
    0: "맑음",
    1: "대체로 맑음",
    2: "구름 조금",
    3: "흐림",
    45: "안개",
    48: "안개",
    51: "약한 이슬비",
    53: "이슬비",
    55: "강한 이슬비",
    56: "어는 이슬비",
    57: "어는 이슬비",
    61: "약한 비",
    63: "비",
    65: "강한 비",
    66: "어는 비",
    67: "어는 비",
    71: "약한 눈",
    73: "눈",
    75: "강한 눈",
    77: "싸락눈",
    80: "약한 소나기",
    81: "소나기",
    82: "강한 소나기",
    85: "소낙눈",
    86: "강한 소낙눈",
    95: "뇌우",
    96: "우박 동반 뇌우",
    99: "강한 우박 동반 뇌우",
}
#: Beyond these, raw dates.
_DAY_NAMES = ("오늘", "내일", "모레")
_WEEKDAYS = ("월", "화", "수", "목", "금", "토", "일")


def _sky(code: Any) -> str:
    try:
        return _WMO.get(int(code), "확인 불가")
    except (TypeError, ValueError):
        return "확인 불가"


def _day_label(i: int, iso_date: str) -> str:
    """`오늘(2026-09-11)` near, `9월 15일(화)` beyond."""
    if i < len(_DAY_NAMES):
        return f"{_DAY_NAMES[i]}({iso_date})"
    try:
        d = date.fromisoformat(iso_date)
    except ValueError:
        return iso_date
    return f"{d.month}월 {d.day}일({_WEEKDAYS[d.weekday()]})"


def format_weather(place: str, data: dict[str, Any]) -> str:
    """Forecast for the model: source line, current, one line per day."""
    current = data.get("current") or {}
    daily = data.get("daily") or {}
    lat, lon = data.get("latitude"), data.get("longitude")
    lines = [
        f"[1] Open-Meteo 날씨 예보 · {place}",
        f"https://open-meteo.com/en/docs#latitude={lat}&longitude={lon}",
        f"기준 시각: {current.get('time', '?')} ({data.get('timezone', '')})",
        (
            f"현재: {current.get('temperature_2m')}°C"
            f"(체감 {current.get('apparent_temperature')}°C), {_sky(current.get('weather_code'))}, "
            f"습도 {current.get('relative_humidity_2m')}%, "
            f"바람 {current.get('wind_speed_10m')} km/h, "
            f"강수 {current.get('precipitation')} mm"
        ),
    ]
    for i, day in enumerate(daily.get("time") or []):

        def at(key: str, i: int = i) -> Any:
            values = daily.get(key) or []
            return values[i] if i < len(values) else "?"

        lines.append(
            f"{_day_label(i, day)}: {_sky(at('weather_code'))}, "
            f"최고 {at('temperature_2m_max')}°C / 최저 {at('temperature_2m_min')}°C, "
            f"강수 확률 {at('precipitation_probability_max')}%"
        )
    return "\n".join(lines)


async def weather(args: dict[str, Any]) -> ToolResult:
    place = str(args.get("location") or "").strip()
    if not place:
        return ToolResult(content="오류: location 이 비었습니다.", failed=True)
    try:
        async with httpx.AsyncClient(timeout=12) as client:
            geo = await client.get(
                _GEOCODE_URL,
                params={"q": place, "format": "jsonv2", "limit": 5, "accept-language": "ko"},
                headers={"User-Agent": _WEATHER_AGENT},
            )
            geo.raise_for_status()
            hits = geo.json()
            if not hits:
                return ToolResult(
                    content=(
                        f"오류: '{place}' 의 위치를 찾지 못했습니다. "
                        "시·구 이름으로 다시 시도하세요."
                    ),
                    failed=True,
                )
            # Nominatim ranks by relevance; pick top-few by importance.
            hit = max(hits, key=lambda h: float(h.get("importance") or 0))
            forecast = await client.get(
                _FORECAST_URL,
                params={
                    "latitude": float(hit["lat"]),
                    "longitude": float(hit["lon"]),
                    "current": (
                        "temperature_2m,apparent_temperature,relative_humidity_2m,"
                        "precipitation,weather_code,wind_speed_10m"
                    ),
                    "daily": (
                        "weather_code,temperature_2m_max,temperature_2m_min,"
                        "precipitation_probability_max"
                    ),
                    "timezone": "auto",
                    # 10 days: covers weekend/next-week questions, avoids unreliable tail (max 16).
                    "forecast_days": 10,
                },
            )
            forecast.raise_for_status()
            data = forecast.json()
    except (httpx.HTTPError, ValueError, KeyError, TypeError) as exc:
        return ToolResult(
            content=f"오류: 날씨를 가져오지 못했습니다 ({exc.__class__.__name__}).", failed=True
        )
    name = str(hit.get("display_name") or place)
    return ToolResult(content=format_weather(name, data), detail=name.split(",")[0].strip())


WEATHER = Tool(
    name="weather",
    description=(
        "특정 지역의 현재 날씨와 최대 10일 예보를 가져옵니다. 날씨·기온·비나 눈 소식·우산 여부를 "
        "물으면 web_search 대신 이 도구를 쓰세요."
    ),
    parameters={
        "type": "object",
        "properties": {
            "location": {
                "type": "string",
                "description": "지역 이름. 예: 분당, 성남시, 서울 강남구, Tokyo",
            }
        },
        "required": ["location"],
    },
    run=weather,
    label="날씨 확인 중",
    title="날씨",
)

#: Report and deck have their own pipelines.
_ARTIFACT_KINDS = {"html", "code"}

#: Inline-only tags; HTML with just these is prose.
_PROSE_TAGS = frozenset(
    {
        "p",
        "br",
        "hr",
        "span",
        "a",
        "b",
        "i",
        "u",
        "em",
        "strong",
        "small",
        "ul",
        "ol",
        "li",
        "blockquote",
        "h1",
        "h2",
        "h3",
        "h4",
        "h5",
        "h6",
    }
)

#: Prose languages; honoured only when stated.
_PROSE_LANGUAGES = frozenset({"text", "txt", "plain", "md", "markdown"})

#: Shorter prose returned as answer.
_PROSE_MAX_CHARS = 1000

#: Below this, artifact body echoed in answer.
_ECHO_MAX_CHARS = 600

_TAG_NAME = re.compile(r"<\s*/?\s*([A-Za-z][\w-]*)")
_ANY_TAG = re.compile(r"<[^>]*>")


def _visible_length(kind: str, content: str) -> int:
    """Visible chars, markup and entities discounted."""
    text = _ANY_TAG.sub(" ", content) if kind == "html" else content
    return len(" ".join(unescape(text).split()))


#: File/document request words.
_FILE_WORDS = re.compile(
    r"파일|문서로|문서를|다운로드|내려받|내보내|첨부|저장해|"
    r"\.(?:txt|md|docx|pptx|xlsx|csv|pdf|html|ya?ml|json)\b|"
    r"\bfile\b|\bdocument\b|\bdownload\b|\bexport\b|\battach",
    re.I,
)


def _asked_for_a_file(request: str) -> bool:
    """User's own words asked for a file; `userRequested` alone untrusted."""
    return bool(_FILE_WORDS.search(request or ""))


def _is_prose(kind: str, content: str, language: str) -> bool:
    """Prose for reading, not a program's file."""
    if kind == "code":
        return language in _PROSE_LANGUAGES
    if "<!doctype" in content.lower():
        return False
    return {tag.group(1).lower() for tag in _TAG_NAME.finditer(content)} <= _PROSE_TAGS


#: Image reference by file name.
_IMAGE_REF = re.compile(
    r"""(?P<head><img\b[^>]*?\bsrc\s*=\s*)(?P<q>["']?)(?P<src>[^"'\s>]+)(?P=q)"""
    r"|(?P<mhead>!\[[^\]]*\]\()(?P<msrc>[^)\s]+)(?=[)\s])",
    re.I,
)
_IMAGE_TYPES = {
    "png": "image/png",
    "jpg": "image/jpeg",
    "jpeg": "image/jpeg",
    "gif": "image/gif",
    "webp": "image/webp",
    "svg": "image/svg+xml",
}
#: Max inlined chart size.
_INLINE_IMAGE_MAX = 4 * 1024 * 1024


def _local_name(src: str) -> str | None:
    """File name of a relative image ref; None for URL/data URI."""
    if re.match(r"^(?:[a-z][\w+.-]*:|//|#)", src, re.I):
        return None
    name = src.split("?")[0].split("#")[0].rstrip("/").rsplit("/", 1)[-1]
    return name or None


async def _inline_images(content: str, ctx: ToolContext) -> tuple[str, list[str]]:
    """Embed referenced chat images; returns missing names."""
    refs = {
        name
        for m in _IMAGE_REF.finditer(content)
        if (name := _local_name(m.group("src") or m.group("msrc") or ""))
    }
    if not refs:
        return content, []
    files = await sandbox.session_files(ctx.user_id, ctx.session_id)
    by_name: dict[str, sandbox.InputFile] = {}
    for file in files:  # newest first: latest chart of a name wins
        by_name.setdefault(file.name, file)
        by_name.setdefault(file.name.lower(), file)
    uris: dict[str, str] = {}
    missing: list[str] = []
    for name in sorted(refs):
        file = by_name.get(name) or by_name.get(name.lower())
        mime = _IMAGE_TYPES.get(name.rsplit(".", 1)[-1].lower()) if "." in name else None
        if file is None or mime is None or file.size > _INLINE_IMAGE_MAX:
            missing.append(name)
            continue
        try:
            data = sandbox.read_input(file)
        except OSError:
            missing.append(name)
            continue
        uris[name] = f"data:{mime};base64,{base64.b64encode(data).decode('ascii')}"

    def swap(m: re.Match[str]) -> str:
        src = m.group("src") or m.group("msrc") or ""
        uri = uris.get(_local_name(src) or "")
        if uri is None:
            return m.group(0)
        if m.group("head") is not None:
            return f'{m.group("head")}"{uri}"'
        return f"{m.group('mhead')}{uri}"

    return _IMAGE_REF.sub(swap, content), missing


async def create_artifact(args: dict[str, Any], ctx: ToolContext) -> ToolResult:
    """Queue an artifact for storage after the turn."""
    kind = str(args.get("kind") or "").strip().lower()
    title = str(args.get("title") or "").strip()
    content = str(args.get("content") or "")
    language = str(args.get("language") or "").strip().lower()

    if kind not in _ARTIFACT_KINDS:
        return ToolResult(
            content=f"오류: kind 는 {' 또는 '.join(sorted(_ARTIFACT_KINDS))} 여야 합니다.",
            failed=True,
        )
    if not content.strip():
        return ToolResult(content="오류: content 가 비어 있습니다.", failed=True)
    if not title:
        return ToolResult(content="오류: title 이 필요합니다.", failed=True)

    # Tagless "html" relabelled as Markdown.
    if kind == "html" and not _TAG_NAME.search(content):
        kind = "code"
        language = "markdown"

    visible = _visible_length(kind, content)
    # Short prose → answer unless a file was asked; not `failed` (would mark turn 중단됨).
    requested = bool(args.get("userRequested")) and _asked_for_a_file(ctx.request)
    if not requested and visible < _PROSE_MAX_CHARS and _is_prose(kind, content, language):
        return ToolResult(
            content=(
                f"'{title}' 은 문서로 만들지 않았습니다. 실행하거나 다른 프로그램이 "
                f"읽어 갈 파일이 아니라 {visible}자 남짓한 글이라, 옆 패널에 두면 "
                "읽으려고 패널을 여는 수고만 늘어납니다. 본문을 답변에 그대로 "
                "적어 주고, 끝에 한 줄로 파일이나 문서로 따로 만들어 드릴 수도 "
                "있다고 덧붙이세요. 사용자가 그렇게 해 달라고 하면 그때 "
                "userRequested 를 true 로 두고 다시 부르세요."
            ),
            detail="답변에 직접 작성",
        )

    content, missing = await _inline_images(content, ctx)
    if missing:
        have = [
            f.name for f in await sandbox.session_files(ctx.user_id, ctx.session_id)
            if "." in f.name and f.name.rsplit(".", 1)[-1].lower() in _IMAGE_TYPES
        ]
        listed = ", ".join(f"「{n}」" for n in dict.fromkeys(have)) or "없음"
        return ToolResult(
            content=(
                f"'{title}' 은 만들지 않았습니다. 문서가 가리키는 그림 "
                f"{', '.join(f'「{n}」' for n in missing)} 이 이 대화의 파일에 없습니다(있는 그림: "
                f"{listed}). 코드로 그린 그림은 outputs/ 에 쓴 파일 이름 그대로 src 에 적으면 "
                "문서 안에 넣어 드립니다. 그림을 다시 그리거나 이름을 맞춰 다시 부르세요. 그림 "
                "없이 만든다면 답변에 그림을 넣었다고 쓰지 마세요."
            ),
            detail="이미지 파일을 찾지 못함",
        )

    ctx.pending_artifacts.append(
        {
            "kind": kind,
            "title": title[:200],
            "data": {
                "kind": kind,
                "content": content,
                "language": "html" if kind == "html" else (language or "text"),
            },
        }
    )
    if visible < _ECHO_MAX_CHARS:
        carry = (
            "짧으니 답변에도 본문을 그대로 옮겨 적으세요. 패널은 내보내고 버전을 "
            "남기려고 있는 것이고, 읽는 일은 대화 안에서 끝나야 합니다."
        )
    else:
        carry = (
            "길이가 있으니 본문을 다시 옮길 필요는 없지만, 무엇을 만들었고 그 안에 "
            "무엇이 들어 있는지는 답변에 적으세요. '만들었습니다' 한 줄로 끝내지 "
            "마세요."
        )
    return ToolResult(
        content=f"'{title}' 문서를 만들어 사용자 화면에 띄웠습니다. {carry}",
        detail=title,
    )


CREATE_ARTIFACT = Tool(
    name="create_artifact",
    description=(
        "완성된 내용을 별도 문서(아티팩트)로 만들어 사용자 화면 옆에 띄웁니다. 기준은 "
        "길이가 아니라 쓰임새입니다. 대화 밖으로 나가 파일로 저장되거나 실행·"
        "렌더링·불러오기 되는 것만 문서입니다. 웹페이지, 스크립트, 설정 파일, "
        "데이터 파일이 그렇고, 네 줄짜리 docker-compose.yml 도 문서입니다. "
        "읽고 나면 쓰임이 끝나는 글은 사용자가 '만들어 달라'고 했어도 답변에 "
        "그대로 적으세요. 메일 초안, 요약, 번역, 개요, 사과문, 회신 문구가 "
        "그렇습니다. 예외는 절이 여러 개로 나뉜 긴 문서처럼 대화에 그대로 실으면 "
        "읽기 어려운 분량뿐입니다. 애매하면 이렇게 물어 보세요. 사용자가 이 "
        "결과를 다른 프로그램에 넣습니까, 읽고 끝냅니까. 읽고 끝나면 답변입니다. "
        "설명을 위한 짧은 예시 코드에도 쓰지 마세요. 표도 마찬가지입니다 — 「표로 "
        "정리해 달라」는 답변 안의 마크다운 표를 뜻하지 HTML 문서를 뜻하지 않습니다. "
        "앞선 답을 표·목록·다른 길이로 바꿔 달라는 후속 요청은 늘 답변입니다."
    ),
    parameters={
        "type": "object",
        "properties": {
            "kind": {
                "type": "string",
                "enum": ["html", "code"],
                "description": (
                    "html 은 브라우저에서 미리보기가 되는 한 페이지, code 는 그 외 소스."
                ),
            },
            "title": {"type": "string", "description": "문서 이름. 파일명처럼 짧게."},
            "content": {
                "type": "string",
                "description": (
                    "문서 전체 내용. 마크다운 코드펜스로 감싸지 마세요. "
                    'kind=html일 때 미리보기는 sandbox="allow-scripts"입니다. '
                    "form submit과 이를 통한 외부 요청은 차단되므로 "
                    'type="button"과 click/input 이벤트로 계산·검증을 구현하세요. '
                    "localStorage나 부모 창(parent) 접근에 의존하지 말고, "
                    "내려받은 파일도 작동하도록 CSS/JS를 같은 문서에 담으세요. "
                    "코드 실행으로 만든 그림은 그 파일 이름 그대로 "
                    '<img src="chart.png"> 처럼 적으면 문서 안에 넣어 드립니다.'
                ),
            },
            "language": {
                "type": "string",
                "description": (
                    "kind 가 code 일 때 원본 다운로드의 확장자를 결정하는 언어. "
                    "CSV는 csv, JSON은 json, YAML은 yaml, Python은 python으로 지정하세요. "
                    "생략하거나 지원하지 않는 언어면 text로 취급해 .txt로 다운로드합니다."
                ),
            },
            "userRequested": {
                "type": "boolean",
                "description": (
                    "사용자가 **파일이나 문서 자체를** 달라고 했을 때만 true. "
                    "'메일 초안 써 줘' 는 글을 부탁한 것이지 파일을 부탁한 것이 "
                    "아니므로 false 입니다. '그 메일 txt 파일로 만들어 줘' 가 "
                    "true 입니다. 짧은 글은 이 값이 true 이고 사용자가 실제로 "
                    "파일을 말했을 때만 문서가 됩니다 — 스스로 판단해 켜도 "
                    "되돌아옵니다."
                ),
            },
        },
        "required": ["kind", "title", "content"],
    },
    run=create_artifact,
    label="아티팩트 생성 중",
    title="아티팩트 생성",
    read_only=False,
    wants_context=True,
)


#: Series colours, assigned not model-chosen.
_SERIES_COLOURS = ("#5b5bd6", "#e8834a", "#2ea88a", "#c74e8e", "#6b7280")


def _chart_table(series: list[dict], x_label: str) -> dict:
    """Table rows from the chart's points."""
    keys: list[str] = []
    for one in series:
        for point in one["points"]:
            if point["x"] not in keys:
                keys.append(point["x"])
    rows: list[list] = []
    for key in keys:
        row: list = [key]
        for one in series:
            match = next((p["y"] for p in one["points"] if p["x"] == key), "")
            row.append(match)
        rows.append(row)
    return {"columns": [x_label or "항목", *[s["name"] for s in series]], "rows": rows}


#: caption saying points are marked on the chart
_MARKED = re.compile(r"표시|강조|주석|하이라이트")
_MAX_MARKS = 6


#: a mark meant as a value line (「적정 75%」 「목표 80」): the chart draws marks at categories only
_VALUE_LINE = re.compile(r"\d[\d,.]*\s{0,2}(?:%|퍼센트)|(?:기준|목표|적정|평균|한도)\s{0,2}\d")


def _value_line(item: dict, x: str) -> bool:
    """Whether a mark is a horizontal reference value put on a category (「적정 75%」 on
    「해외 단기연수」)."""
    label = str(item.get("label") or "")
    return item.get("y") is not None or bool(_VALUE_LINE.search(label) and not any(
        n in x for n in re.findall(r"\d[\d,.]*", label)))


def _chart_marks(raw: Any, series: list[dict], caption: str,
                 refused: list[str] | None = None) -> list[dict]:
    """Marked x values ({x, label}) on the chart's own categories; a caption that says
    「…에 표시」 without them marks the categories it names. A value line (no such drawing)
    is left off and its label put in `refused`."""
    keys = [p["x"] for one in series for p in one["points"]]
    out: list[dict] = []
    for item in raw if isinstance(raw, list) else []:
        if not isinstance(item, dict):
            continue
        x = str(item.get("x") or "").strip()[:40]
        if _value_line(item, x):
            if refused is not None:
                refused.append(str(item.get("label") or item.get("y") or "").strip()[:30])
            continue
        if x in keys and all(m["x"] != x for m in out):
            out.append({"x": x, "label": str(item.get("label") or "").strip()[:30]})
    if not out and _MARKED.search(caption):
        out = [{"x": x, "label": ""} for x in dict.fromkeys(keys) if x in caption]
    return out[:_MAX_MARKS]



#: tool-call markup a model wrote into an argument: 「…</caption>\n<parameter name="xLabel">」
_CALL_MARKUP = re.compile(
    r"</?(?:parameter|invoke|function|caption|title|xLabel|yLabel)\b[^>]*>", re.I)


def _plain_arg(value: object) -> str:
    """A text argument cut where leaked tool-call markup starts."""
    text = str(value or "")
    if m := _CALL_MARKUP.search(text):
        text = text[:m.start()]
    return text.strip()


async def create_chart(args: dict[str, Any], ctx: ToolContext) -> ToolResult:
    """Queue a chart artifact; colours and table derived here."""
    chart_type = str(args.get("chartType") or "bar").strip().lower()
    if chart_type not in ("bar", "line", "stacked"):
        chart_type = "bar"
    title = _plain_arg(args.get("title"))
    if not title:
        return ToolResult(content="오류: title 이 필요합니다.", failed=True)

    raw = args.get("series")
    if not isinstance(raw, list) or not raw:
        return ToolResult(content="오류: series 가 비어 있습니다.", failed=True)

    series: list[dict] = []
    for index, item in enumerate(raw[: len(_SERIES_COLOURS)]):
        if not isinstance(item, dict):
            continue
        points = []
        for point in item.get("points") or []:
            if not isinstance(point, dict):
                continue
            try:
                value = float(point.get("y"))
                if not math.isfinite(value):
                    raise ValueError
            except (TypeError, ValueError):
                # Dropped, not zero.
                continue
            label = str(point.get("x") or "").strip()
            if label:
                points.append({"x": label[:40], "y": value})
        if points:
            series.append(
                {
                    "name": str(item.get("name") or f"계열 {index + 1}").strip()[:40],
                    "color": _SERIES_COLOURS[index],
                    "points": points[:40],
                }
            )

    if not series:
        return ToolResult(
            content="오류: 그릴 수 있는 값이 없습니다. 각 point 는 x(이름)와 y(숫자)가 필요합니다.",
            failed=True,
        )

    x_label = _plain_arg(args.get("xLabel"))[:40]
    caption = _plain_arg(args.get("caption"))[:300]
    refused: list[str] = []
    marks = _chart_marks(args.get("marks"), series, caption, refused)
    ctx.pending_artifacts.append(
        {
            "kind": "chart",
            "title": title[:200],
            "data": {
                "kind": "chart",
                "chartType": chart_type,
                "caption": caption,
                "xLabel": x_label,
                "marks": marks,
                "yLabel": _plain_arg(args.get("yLabel"))[:40],
                "series": series,
                "table": _chart_table(series, x_label),
                "sourceFile": str(args.get("sourceFile") or "").strip()[:200],
            },
        }
    )
    note = (
        f" 기준선({', '.join(r for r in refused if r) or '세로축 값'})은 그리지 못해 표시에서 "
        "뺐습니다. 이 차트에 기준선이 있다고 쓰지 말고, 기준은 문장에 적으세요."
        if refused else ""
    )
    return ToolResult(
        content=(
            f"'{title}' 차트를 만들었습니다. 사용자 화면에 이미 열려 있으니 수치를 다시 "
            "나열하지 말고, 이 차트가 무엇을 보여 주는지만 한두 문장으로 설명하세요." + note
        ),
        detail=title,
    )


CREATE_CHART = Tool(
    name="create_chart",
    description=(
        "수치를 막대/선 그래프로 그려 사용자 화면 옆에 띄웁니다. 사용자가 그래프·차트·"
        "시각화를 요청했거나 분명히 기대할 때만 쓰세요. 경향을 묻는 질문에는 말로 답하고 "
        "그리지 않습니다. 표로 충분한 두세 개 값이나, 근거 없이 지어낸 수치에는 쓰지 마세요."
    ),
    parameters={
        "type": "object",
        "properties": {
            "chartType": {
                "type": "string",
                "enum": ["bar", "line", "stacked"],
                "description": "bar 는 비교, line 은 시간에 따른 추이.",
            },
            "title": {"type": "string", "description": "차트 이름. 짧게."},
            "caption": {"type": "string", "description": "이 차트가 무엇을 보여 주는지 한 줄."},
            "xLabel": {"type": "string", "description": "가로축이 무엇인지 (연도, 모델 등)."},
            "yLabel": {"type": "string", "description": "세로축의 단위 (건, %, 초 등)."},
            "sourceFile": {
                "type": "string",
                "description": "수치의 출처. 첨부 파일 이름이나 자료 이름.",
            },
            "marks": {
                "type": "array",
                "description": "특정 가로축 값을 차트 위에 세로선과 이름으로 표시합니다. "
                               "캡션에 「…에 표시」라고 쓰려면 여기에 넣으세요. 세로축 값의 "
                               "기준선(적정 75% 등)은 그리지 않으니 넣지 말고 캡션에 적으세요.",
                "items": {
                    "type": "object",
                    "properties": {
                        "x": {"type": "string", "description": "표시할 가로축 값(points 의 x)."},
                        "label": {"type": "string", "description": "짧은 이름(예: 폭염 특보)."},
                    },
                    "required": ["x"],
                },
            },
            "series": {
                "type": "array",
                "description": "계열 목록. 하나면 단일 그래프, 여럿이면 나란히 그립니다.",
                "items": {
                    "type": "object",
                    "properties": {
                        "name": {"type": "string", "description": "범례에 쓸 이름."},
                        "points": {
                            "type": "array",
                            "items": {
                                "type": "object",
                                "properties": {
                                    "x": {"type": "string", "description": "가로축 값의 이름."},
                                    "y": {"type": "number", "description": "숫자 값."},
                                },
                                "required": ["x", "y"],
                            },
                        },
                    },
                    "required": ["name", "points"],
                },
            },
        },
        "required": ["title", "series"],
    },
    run=create_chart,
    label="차트 그리는 중",
    title="차트 그리기",
    read_only=False,
    wants_context=True,
)


_NOTE_MAX_CHARS = 4000


async def share_note(args: dict, ctx: ToolContext) -> ToolResult:
    """Queue a shared note (project, else session); same `key` overwrites."""
    title = str(args.get("title") or "").strip()
    body = str(args.get("body") or "").strip()
    if not title:
        return ToolResult(content="오류: title 이 필요합니다.", failed=True)
    if not body:
        return ToolResult(content="오류: body 가 비어 있습니다.", failed=True)
    if len(body) > _NOTE_MAX_CHARS:
        return ToolResult(
            content=(
                f"오류: body 가 {_NOTE_MAX_CHARS}자를 넘습니다. 다음 단계가 바로 쓸 수 "
                "있는 결론만 남기고, 근거 전체는 답변이나 아티팩트에 두세요."
            ),
            failed=True,
        )

    key = str(args.get("key") or "").strip() or title
    ctx.pending_notes.append(
        {
            "key": key[:120],
            "title": title[:120],
            "body": body,
            "author": ctx.agent_name,
        }
    )
    where = "이 프로젝트의 모든 대화와 에이전트" if ctx.project_id else "이 대화의 다음 요청"
    return ToolResult(
        content=(
            f"'{title}' 을 메모리에 저장했습니다. {where}가 다음 요청부터 이 내용을 "
            "함께 받습니다. 사용자에게는 무엇을 남겼는지 한 줄로 알려 주세요."
        ),
        detail=title,
    )


SHARE_NOTE = Tool(
    name="share_note",
    description=(
        "다음 단계나 다른 에이전트가 이어받아야 할 결론을 메모리에 저장합니다. "
        "프로젝트 안에서는 그 프로젝트의 모든 대화와 에이전트가, 프로젝트 밖에서는 "
        "이 대화의 다음 요청이 이 내용을 자동으로 받습니다. "
        "조사 결과, 확정된 사실, 정해진 방침, 다음 사람이 지켜야 할 제약처럼 "
        "이 요청이 끝난 뒤에도 유효한 것만 남기세요. "
        "이번 답변으로 끝나는 설명이나 사용자에게 할 말은 남기지 마세요. "
        "사용자가 이 대화에서 정한 답의 형식·길이·언어·말투 규칙도 남기지 마세요 — "
        "대화 자체가 기억하므로, 그냥 그 규칙대로 답하면 됩니다. "
        "같은 key 로 다시 부르면 이전 내용을 덮어씁니다."
    ),
    parameters={
        "type": "object",
        "properties": {
            "title": {
                "type": "string",
                "description": "한 줄 제목. 목록에서 이것만 보고 고를 수 있게.",
            },
            "body": {
                "type": "string",
                "description": (
                    "다음 단계가 그대로 쓸 수 있는 결론. 과정이 아니라 결과를 적으세요."
                ),
            },
            "key": {
                "type": "string",
                "description": (
                    "고쳐 쓸 수 있게 하는 이름. 같은 key 는 덮어씁니다. 비우면 title 을 씁니다."
                ),
            },
        },
        "required": ["title", "body"],
    },
    run=share_note,
    label="메모리에 저장하는 중",
    title="메모리에 저장",
    read_only=False,
    wants_context=True,
)


async def available_builtins(web_search_enabled: bool) -> list[Tool]:
    """Local tools plus configured backends; web search also per-turn toggle."""
    backends = await settings_store.tools_config()
    tools: list[Tool] = [CALCULATE]
    if backends.fetch:
        tools.append(FETCH_URL)
        if web_search_enabled and backends.search:
            # No fetch → snippets only.
            tools.insert(0, WEB_SEARCH)
    if web_search_enabled:
        # External; follows fetch toggle, dropped on strict-local.
        tools.append(WEATHER)
    if backends.exec:
        tools.append(EXECUTE_CODE)
        tools.append(RUN_SKILL_SCRIPT)
        tools.append(RUN_CODE)
    tools.append(CREATE_ARTIFACT)
    tools.append(CREATE_CHART)
    tools.append(SHARE_NOTE)
    return tools


def skill_tool(skills: list[tuple[str, str, str]]) -> Tool:
    """`use_skill` over installed, not-enabled skills by `when_to_use`."""
    by_name = {name: (when, body) for name, when, body in skills}
    listed = "; ".join(
        f"「{name}」 — {' '.join((when or '').split())[:120] or '설명 없음'}"
        for name, when, _ in skills
    )

    async def run(args: dict[str, Any]) -> ToolResult:
        name = str(args.get("name") or "").strip().strip("「」\"'")
        if name not in by_name:
            return ToolResult(
                content=(
                    f"'{name}' 이라는 스킬은 없습니다. 쓸 수 있는 스킬: "
                    + ", ".join(by_name) + "."
                ),
                failed=True,
            )
        when, body = by_name[name]
        text = body.strip() or when.strip()
        return ToolResult(
            content=(
                f"# 스킬 「{name}」의 지침\n"
                "사용자가 설치해 둔 스킬입니다. 이 턴의 답은 아래 지침을 따라 쓰되, 사용자가 "
                "이 대화에서 정한 길이·형식·언어 규칙이 있으면 그 규칙이 우선합니다. "
                "지침이 이번 요청에 맞지 않으면 그냥 무시하고 평소대로 답합니다. 스킬을 "
                "썼다, 안 맞았다, 다른 형식으로 하겠다 같은 말은 답에 쓰지 않습니다 — "
                "사용자는 결과만 봅니다.\n\n"
                + text
            ),
            detail=f"「{name}」 적용",
        )

    return Tool(
        name="use_skill",
        description=(
            "사용자가 설치해 둔 스킬 중 이번 요청에 맞는 것을 골라 그 지침을 받아 옵니다. "
            "요청이 아래 어느 스킬의 쓸 때에 분명히 해당하면 답을 쓰기 전에 한 번 호출하세요; "
            "해당하는 것이 없거나 요청이 아직 모호하면 호출하지 마세요. 스킬 이름을 답에서 "
            "언급하거나 권하지 않습니다 — 조용히 쓰거나 쓰지 않을 뿐입니다. 스킬: " + listed
        ),
        parameters={
            "type": "object",
            "properties": {
                "name": {"type": "string", "description": "스킬 이름(목록의 「」 안 그대로)"}
            },
            "required": ["name"],
        },
        run=run,
        label="스킬 적용 중",
        title="스킬 적용",
        read_only=True,
    )


def _squeezed(text: str) -> str:
    return " ".join(text.split())


def _living_hits(hits: list[dict], documents: list[tuple[str, str, str | None]]) -> list[dict]:
    """Vector hits a shelf document still holds: same name and its passage still in that text.
    An entry left by a deleted (or since edited) file is not evidence, though a living file
    shares its name."""
    texts: dict[str, list[str]] = {}
    for name, text, _ in documents:
        texts.setdefault(name, []).append(_squeezed(text))
    kept = []
    for hit in hits:
        passage = _squeezed(str(hit.get("text") or ""))
        if passage and any(passage in body for body in texts.get(str(hit.get("document") or ""),
                                                                  ())):
            kept.append(hit)
    return kept


def knowledge_tool(documents: list[tuple[str, str, str | None]], collection: str = "") -> Tool:
    """Search over preloaded documents (tools hold no DB session); `collection` comma-separated."""
    collections = [key for key in (collection or "").split(",") if key.strip()]

    # Headings in description show shelf coverage.
    def _outline(text: str, limit: int = 12) -> str:
        seen: list[str] = []
        for line in text.splitlines():
            stripped = line.strip()
            if not stripped.startswith("#"):
                continue
            heading = stripped.lstrip("#").strip()
            if heading and heading not in seen:
                seen.append(heading)
            if len(seen) >= limit:
                break
        if not seen:
            first = next((ln.strip() for ln in text.splitlines() if ln.strip()), "")
            seen = [first[:60]] if first else []
        return f" — {' / '.join(seen)}" if seen else ""

    listed = "; ".join(f"{name}{_outline(text)}" for name, text, _ in documents[:6])
    more = "" if len(documents) <= 6 else f" 외 {len(documents) - 6}건"

    async def run(args: dict[str, Any]) -> ToolResult:
        query = str(args.get("query") or "").strip()
        if not query:
            return ToolResult(content="검색어가 비어 있습니다.", failed=True)
        passages, ranked = knowledge.gather(documents, query)
        # Vector hits merged, not preferred.
        if collections and ranked:
            hits = []
            for key in collections:
                hits.extend(await index_client.search(collection=key, query=query) or [])
            hits = _living_hits(hits, documents)
            if hits:
                passages = knowledge.merge(hits, passages)
        if not passages:
            return ToolResult(
                content=(
                    f"자료 {len(documents)}건을 찾아봤지만 '{query}' 와 겹치는 대목이 "
                    "없습니다. 자료에 없는 내용을 지어내지 말고, 자료에 없다고 답하세요."
                ),
                detail="해당 없음",
                empty=True,
            )
        # a vector hit names its document only: a video's player link comes from the shelf
        links = {name: url for name, _, url in documents if url}
        for passage in passages:
            if not passage.source_url:
                passage.source_url = links.get(passage.document)
        body = knowledge.render(passages)
        detail = f"{len(passages)}개 대목" if ranked else f"자료 {len(passages)}건 전문"
        return ToolResult(content=body, detail=detail)

    return Tool(
        name="search_knowledge",
        description=(
            "이 대화나 에이전트에 첨부된 자료 안에서 검색합니다. 붙어 있는 자료: "
            f"{listed}{more}. "
            "위 목록은 각 자료의 목차일 뿐 내용이 아닙니다. 목차만 보고 "
            "'자료에 없다'고 판단하지 말고, 이 자료가 다룰 만한 주제이면 반드시 "
            "먼저 이 도구를 부르세요. 기억에 의존해 답하지 마세요. 웹 검색이 아니라 "
            "첨부 자료 전용입니다."
        ),
        parameters={
            "type": "object",
            "properties": {
                "query": {
                    "type": "string",
                    "description": "찾을 내용. 문서에 쓰였을 법한 낱말로 적으세요.",
                }
            },
            "required": ["query"],
        },
        run=run,
        label="자료 찾는 중",
        title="자료 찾기",
    )
