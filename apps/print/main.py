"""HTML in, PDF out: prints the self-contained documents `design_templates.render` produces.
Also figure slides (.pptx) to PNG, and figure layouts by ELK (`/layout`).

**Nothing here reaches the network.** Every request is aborted except the starting `about:blank`;
seeds embed pictures as `data:` URIs. The markup is model-authored, so an `<img src="http://...">`
must not become a request from inside the deployment.
"""

from __future__ import annotations

import asyncio
import base64
import json
import os
import shutil
import signal
import tempfile
import zipfile
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, HTTPException, Response
from playwright.async_api import Browser, BrowserContext, Error as PlaywrightError
from playwright.async_api import TimeoutError as PlaywrightTimeout, async_playwright
from pydantic import BaseModel, Field

#: Well past any real document; bounds this container's memory.
MAX_HTML = 32 * 1024 * 1024

#: A pathological document (CSS animation, million-row table) fails as 504
#: rather than holding the worker.
TIMEOUT_MS = 30_000


#: elkjs (Dockerfile): the layered layout figures with groups are placed by.
ELK_JS = Path("/opt/elk/elk.bundled.js")
#: A figure has at most a few dozen boxes; this bounds a hostile request.
MAX_LAYOUTS, MAX_LAYOUT_CHARS = 16, 256 * 1024
LAYOUT_TIMEOUT_MS = 10_000


class Job(BaseModel):
    html: str = Field(max_length=MAX_HTML)


#: A one-slide figure deck is tens of kilobytes; this bounds a hostile one.
MAX_PPTX_B64 = 8 * 1024 * 1024


class SlideJob(BaseModel):
    #: The .pptx, base64-encoded; its first slide is rendered.
    pptx: str = Field(max_length=MAX_PPTX_B64)
    #: Output resolution; 192 dpi draws a 10-inch figure 1920 px wide.
    dpi: int = Field(default=192, ge=72, le=300)


class LayoutJob(BaseModel):
    #: ELK graphs (JSON: children, edges, layoutOptions), each laid out on its own.
    graphs: list[dict] = Field(min_length=1, max_length=MAX_LAYOUTS)


#: LibreOffice runs one conversion at a time: its user profile is not shared safely.
_office = asyncio.Lock()


class _Chromium:
    """One browser, started on first use (~300 ms) and relaunched if it dies."""

    def __init__(self) -> None:
        self._playwright = None
        self._browser: Browser | None = None
        self._lock = asyncio.Lock()
        #: A page with elkjs loaded (~0.4 s to load), kept for the next layout.
        self._elk = None
        self._elk_lock = asyncio.Lock()

    async def elk_page(self):
        """The ELK page, loaded on first use and again after a failure (`drop_elk`)."""
        async with self._elk_lock:
            if self._elk is None or self._elk.is_closed():
                context = await self.new_context()
                page = await context.new_page()
                await page.route("**/*", lambda route: asyncio.ensure_future(route.abort()))
                page.set_default_timeout(LAYOUT_TIMEOUT_MS)
                await page.add_script_tag(content=ELK_JS.read_text())
                self._elk = page
            return self._elk

    async def drop_elk(self) -> None:
        async with self._elk_lock:
            if self._elk is not None:
                try:
                    await self._elk.context.close()
                except PlaywrightError:
                    pass
                self._elk = None

    async def page_context(self):
        async with self._lock:
            if self._playwright is None:
                self._playwright = await async_playwright().start()
            if self._browser is None or not self._browser.is_connected():
                self._browser = await self._playwright.chromium.launch()
        return self._browser

    async def new_context(self) -> BrowserContext:
        """Isolated context; relaunches once if Chromium died since `is_connected`."""
        async with self._lock:
            for attempt in range(2):
                if self._playwright is None:
                    self._playwright = await async_playwright().start()
                if self._browser is None or not self._browser.is_connected():
                    self._browser = await self._playwright.chromium.launch()
                try:
                    return await self._browser.new_context()
                except PlaywrightError:
                    if attempt:
                        raise
                    try:
                        await self._browser.close()
                    except PlaywrightError:
                        pass
                    self._browser = None
            raise RuntimeError("unreachable")

    async def close(self) -> None:
        self._elk = None
        if self._browser is not None:
            await self._browser.close()
            self._browser = None
        if self._playwright is not None:
            await self._playwright.stop()
            self._playwright = None


chromium = _Chromium()


@asynccontextmanager
async def lifespan(_: FastAPI):
    yield
    await chromium.close()


app = FastAPI(title="KloudChat printer", lifespan=lifespan)


#: Defunct processes tolerated before /health fails: with no init to reap soffice's orphans they
#: exhaust the pid limit, after which soffice exits 0 without writing anything.
MAX_ZOMBIES = 200


def zombie_count(proc: Path = Path("/proc")) -> int:
    """Processes in state Z, read from /proc (this container's pid namespace only)."""
    count = 0
    for entry in proc.iterdir():
        if not entry.name.isdigit():
            continue
        try:
            stat = (entry / "stat").read_text()
        except OSError:  # gone while scanning
            continue
        # "pid (comm) S ...": comm may hold spaces and parentheses, so split after the last ")"
        if stat.rpartition(")")[2].split(maxsplit=1)[:1] == ["Z"]:
            count += 1
    return count


@app.get("/health")
async def health() -> dict[str, bool | int]:
    """Whether a browser can be started, not merely whether the port is open, and whether
    defunct processes are piling up (503 above `MAX_ZOMBIES`, so the healthcheck notices)."""
    zombies = zombie_count()
    if zombies > MAX_ZOMBIES:
        raise HTTPException(status_code=503, detail=f"zombies:{zombies}")
    browser = await chromium.page_context()
    return {"ok": browser.is_connected(), "zombies": zombies}


@app.post("/pdf")
async def pdf(job: Job) -> Response:
    # A context per request: no storage, service worker or dialog survives.
    context = await chromium.new_context()
    try:
        page = await context.new_page()
        await page.route("**/*", lambda route: asyncio.ensure_future(route.abort()))
        page.set_default_timeout(TIMEOUT_MS)
        await page.set_content(job.html, wait_until="load")
        # The seed's `@page` rule sets the paper; without this Chromium uses Letter.
        # `pdf()` takes no timeout: a script looping after load would hold it for good
        out = await asyncio.wait_for(
            page.pdf(print_background=True, prefer_css_page_size=True), TIMEOUT_MS / 1000)
    except (asyncio.TimeoutError, PlaywrightTimeout) as err:
        raise HTTPException(status_code=504, detail="print_timeout") from err
    finally:
        await context.close()
    return Response(content=out, media_type="application/pdf")


@app.post("/layout")
async def layout(job: LayoutJob) -> dict[str, list[dict]]:
    """Each graph laid out by ELK (positions, sizes, edge routes), in the order sent.

    The graphs are data passed to `ELK.layout`, never script; the page loads nothing."""
    if any(len(json.dumps(g)) > MAX_LAYOUT_CHARS for g in job.graphs):
        raise HTTPException(status_code=413, detail="layout_too_large")
    page = await chromium.elk_page()
    try:
        # `set_default_timeout` does not bound a script; a heavy graph would hold the shared page
        out = await asyncio.wait_for(page.evaluate(
            "graphs => Promise.all(graphs.map(g => new ELK().layout(g)))", job.graphs
        ), LAYOUT_TIMEOUT_MS / 1000)
    except TimeoutError as exc:
        await chromium.drop_elk()
        raise HTTPException(status_code=504, detail="layout_timeout") from exc
    except PlaywrightError as exc:
        # a graph ELK rejects, or the page gone: a fresh page for the next request
        await chromium.drop_elk()
        raise HTTPException(status_code=422, detail=f"layout_failed: {str(exc)[-300:]}") from exc
    return {"graphs": out}


#: The .odp paragraph property behind the gap, and its off value.
_AUTOSPACE = (b'style:text-autospace="ideograph-alpha"', b'style:text-autospace="none"')


def _without_autospace(odp: Path) -> None:
    """Rewrites `odp` in place with no Asian–Latin autospacing in its styles."""
    fixed = odp.with_suffix(".fixed")
    with zipfile.ZipFile(odp) as src, zipfile.ZipFile(fixed, "w") as out:
        for item in src.infolist():
            data = src.read(item.filename)
            if item.filename in ("content.xml", "styles.xml"):
                data = data.replace(*_AUTOSPACE)
            # ODF: `mimetype` first and stored.
            stored = item.filename == "mimetype"
            out.writestr(item, data,
                         compress_type=zipfile.ZIP_STORED if stored else zipfile.ZIP_DEFLATED)
    fixed.replace(odp)


def _kill_group(process: asyncio.subprocess.Process) -> None:
    """SIGKILL to the child's whole process group: soffice is a launcher (oosplash) that
    starts soffice.bin, and a plain `process.kill()` leaves that grandchild running."""
    try:
        os.killpg(process.pid, signal.SIGKILL)
    except (ProcessLookupError, PermissionError):
        pass


async def _run(*command: str, timeout: float) -> None:
    # Its own session, so the group id is the child's pid and `_kill_group` reaches every
    # descendant, however deep.
    process = await asyncio.create_subprocess_exec(
        *command, stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.PIPE,
        start_new_session=True,
    )
    try:
        _, err = await asyncio.wait_for(process.communicate(), timeout)
    except asyncio.TimeoutError as exc:
        raise HTTPException(status_code=504, detail="render_timeout") from exc
    finally:
        # Also on timeout and on a dropped client (cancellation): kill leftovers, then reap
        # the child, or it stays defunct until the process exits.
        _kill_group(process)
        await process.wait()
    if process.returncode:
        raise HTTPException(status_code=422, detail=f"render_failed: {err.decode()[-300:]}")


async def _convert(work: Path, fmt: str, source: Path, output: Path) -> None:
    """`soffice --convert-to fmt`; `output` must exist after. soffice exits 0 without writing
    anything when it cannot start (pid limit, a profile left locked), so a missing file is
    retried once with a fresh profile, then answered as 503."""
    for attempt in range(2):
        profile = work / ("profile" if attempt == 0 else "profile-retry")
        await _run("soffice", f"-env:UserInstallation=file://{profile}", "--headless",
                   "--norestore", "--convert-to", fmt, "--outdir", str(work), str(source),
                   timeout=60)
        if output.exists():
            return
    raise HTTPException(status_code=503, detail="render_unavailable")


@app.post("/pptx/png")
async def pptx_png(job: SlideJob) -> Response:
    """The first slide of a .pptx as a PNG, via LibreOffice (PDF) and poppler.

    Nothing is fetched: the slide embeds its pictures, and the container has no route out."""
    try:
        blob = base64.b64decode(job.pptx, validate=True)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail="bad_pptx") from exc
    work = Path(tempfile.mkdtemp(prefix="slide-"))
    try:
        source = work / "figure.pptx"
        source.write_bytes(blob)
        async with _office:
            # Through .odp: an imported paragraph gets Asian–Latin autospacing (a gap at
            # every 한글–Latin boundary), and no .pptx property turns it off.
            await _convert(work, "odp", source, work / "figure.odp")
            _without_autospace(work / "figure.odp")
            await _convert(work, "pdf", work / "figure.odp", work / "figure.pdf")
        await _run(
            "pdftoppm", "-r", str(job.dpi), "-f", "1", "-l", "1", "-png", "-singlefile",
            str(work / "figure.pdf"), str(work / "figure"),
            timeout=30,
        )
        if not (work / "figure.png").exists():
            raise HTTPException(status_code=503, detail="render_unavailable")
        return Response(content=(work / "figure.png").read_bytes(), media_type="image/png")
    finally:
        shutil.rmtree(work, ignore_errors=True)
