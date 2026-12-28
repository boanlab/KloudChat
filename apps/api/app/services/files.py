"""Upload storage (per-user dirs) and stdlib/pure-Python text extraction."""

from __future__ import annotations

import asyncio
import csv
import io
import logging
import os
import re
import shutil
import unicodedata
import zipfile
import zlib
from pathlib import Path
from typing import Any
from urllib.parse import quote

from app.core.config import settings
from app.services import pictures, transcribe

log = logging.getLogger(__name__)

#: chars per token estimate (warnings only)
_CHARS_PER_TOKEN = 3.0


def storage_root() -> Path:
    """The storage directory, made when it can be: a read or delete where it cannot be made
    (a process without rights to its parent) still resolves, and finds nothing."""
    root = Path(settings.file_storage_dir)
    try:
        root.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        log.debug("storage root not created: %s", type(exc).__name__)
    return root


def remove_user_files(user_id: str) -> int:
    """Delete one account's directory; returns bytes freed."""
    root = storage_root()
    # user_id from URL: only direct children of the root
    directory = os.path.normpath(os.path.join(root, user_id))
    if os.path.dirname(directory) != os.path.normpath(root) or not os.path.isdir(directory):
        return 0
    freed = sum(p.stat().st_size for p in Path(directory).rglob("*") if p.is_file())
    shutil.rmtree(directory, ignore_errors=True)
    return freed


_NAME_BYTES = 200


def safe_name(name: str) -> str:
    """Readable original name, useless as a path."""
    cleaned = unicodedata.normalize("NFC", name).replace("\x00", "")
    cleaned = re.sub(r"[/\\]", "_", cleaned).strip() or "file"
    # a file name holds 255 bytes, the id prefix and Korean's three bytes a letter included
    stem, dot, suffix = cleaned.rpartition(".")
    if not stem or len(suffix) > 12:
        stem, dot, suffix = cleaned, "", ""
    tail = dot + suffix
    room = _NAME_BYTES - len(tail.encode())
    return stem.encode()[:room].decode("utf-8", "ignore") + tail


def blob_path(key: str) -> Path:
    """The file for a storage key; refuses a key that resolves outside the storage root."""
    root = os.path.realpath(storage_root())
    path = os.path.realpath(os.path.join(root, key))
    if not path.startswith(root + os.sep):
        raise ValueError("storage key outside the storage root")
    return Path(path)


def write_blob(user_id: str, file_id: str, name: str, data: bytes) -> str:
    """Write the blob; returns <user_id>/<file_id>_<name>."""
    key = f"{user_id}/{file_id}_{safe_name(name)}"
    path = blob_path(key)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    return key


def read_blob(key: str) -> bytes:
    return blob_path(key).read_bytes()


def blob_size(key: str) -> int:
    """Size on disk."""
    return blob_path(key).stat().st_size


def copy_blob(user_id: str, file_id: str, name: str, source_key: str) -> str:
    """Copy a blob to a new key without loading it."""
    key = f"{user_id}/{file_id}_{safe_name(name)}"
    destination = blob_path(key)
    destination.parent.mkdir(parents=True, exist_ok=True)
    try:
        shutil.copyfile(blob_path(source_key), destination)
    except BaseException:
        destination.unlink(missing_ok=True)
        raise
    return key


def delete_blob(key: str) -> None:
    try:
        blob_path(key).unlink(missing_ok=True)
    except (OSError, ValueError) as exc:
        log.warning("could not remove blob %s: %s", key.replace("\n", " ").replace("\r", " "), exc)
    # a video's keyframes (`video_jobs`) go with it
    try:
        frames = blob_path(frames_dir(key))
        if frames.is_dir():
            shutil.rmtree(frames, ignore_errors=True)
    except (OSError, ValueError):
        pass


def frames_dir(key: str) -> str:
    """Storage key of the directory holding a video's keyframes (`<n>.jpg`, `<n>s.jpg`)."""
    return f"{key}.frames"


#: inline-renderable types; never SVG/HTML (script on the API origin)
INLINE_TYPES = frozenset(
    {"image/png", "image/jpeg", "image/gif", "image/webp", "image/bmp", "application/pdf"}
)

#: types a browser would execute or style
_ACTIVE_TYPES = frozenset(
    {"text/html", "application/xhtml+xml", "image/svg+xml", "text/xml", "application/xml"}
)

#: zip/OLE containers: told apart by name only
_ZIP_SUFFIXES = {
    ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    ".pptx": "application/vnd.openxmlformats-officedocument.presentationml.presentation",
    ".xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    ".hwpx": "application/hwp+zip",
    ".potx": "application/vnd.openxmlformats-officedocument.presentationml.template",
    ".dotx": "application/vnd.openxmlformats-officedocument.wordprocessingml.template",
}
_OLE_SUFFIXES = {
    ".hwp": "application/x-hwp",
    # an HWP 5 file named 「.hwpx」 (법령정보센터's downloads)
    ".hwpx": "application/x-hwp",
    ".doc": "application/msword",
    ".xls": "application/vnd.ms-excel",
    ".ppt": "application/vnd.ms-powerpoint",
}

#: leading bytes that settle the type
_SIGNATURES: tuple[tuple[bytes, str], ...] = (
    (b"\x89PNG\r\n\x1a\n", "image/png"),
    (b"\xff\xd8\xff", "image/jpeg"),
    (b"GIF87a", "image/gif"),
    (b"GIF89a", "image/gif"),
    (b"BM", "image/bmp"),
    (b"II*\x00", "image/tiff"),
    (b"MM\x00*", "image/tiff"),
    (b"%PDF-", "application/pdf"),
    (b"ID3", "audio/mpeg"),
    (b"OggS", "audio/ogg"),
    (b"fLaC", "audio/flac"),
    (b"#!AMR", "audio/amr"),
    (b"\x1aE\xdf\xa3", "video/webm"),
)

_MARKUP_HEAD = re.compile(rb"<!doctype\s+html|<html[\s>]|<head[\s>]|<body[\s>]|<script[\s>]", re.I)


def sniff(name: str, data: bytes) -> str | None:
    """MIME from magic bytes, or None; client Content-Type never trusted."""
    head = data[:2048]
    for magic, mime in _SIGNATURES:
        if head.startswith(magic):
            return mime
    if head[:4] == b"RIFF" and len(head) >= 12:
        return {b"WEBP": "image/webp", b"WAVE": "audio/wav", b"AVI ": "video/x-msvideo"}.get(
            head[8:12]
        )
    if head[4:8] == b"ftyp":
        brand = head[8:12]
        if brand.startswith(b"M4A"):
            return "audio/mp4"
        return "video/quicktime" if brand.startswith(b"qt") else "video/mp4"
    if head[:2] in (b"\xff\xfb", b"\xff\xf3", b"\xff\xf2"):
        return "audio/mpeg"
    if head[:2] in (b"\xff\xf1", b"\xff\xf9"):
        return "audio/aac"
    suffix = Path(name).suffix.lower()
    if head.startswith(b"PK\x03\x04"):
        return _ZIP_SUFFIXES.get(suffix, "application/zip")
    if head.startswith(b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"):
        return _OLE_SUFFIXES.get(suffix, "application/x-ole-storage")
    text = head.lstrip(b"\xef\xbb\xbf\xff\xfe \t\r\n").lower()
    if text.startswith(b"<svg") or (text.startswith(b"<?xml") and b"<svg" in text):
        return "image/svg+xml"
    if _MARKUP_HEAD.search(text):
        return "text/html"
    return None


def detected_mime(name: str, declared: str | None, data: bytes) -> str:
    """Recorded type: sniffed, else declared if harmless; unconfirmed images → octet-stream."""
    declared = (declared or "").split(";")[0].strip().lower()
    found = sniff(name, data)
    if found:
        # m4a/webm audio shares a video container
        if found.startswith("video/") and declared.startswith("audio/"):
            return "audio/" + found.split("/", 1)[1]
        return found
    if declared.startswith("image/") or declared in _ACTIVE_TYPES:
        return "application/octet-stream"
    return declared or "application/octet-stream"


def served_as(name: str, mime: str, data: bytes) -> tuple[str, bool]:
    """(media type, inline): inline only for sniffed data types; executables opaque."""
    found = sniff(name, data)
    if found and (found in INLINE_TYPES or found.startswith(("audio/", "video/"))):
        return found, True
    mime = (mime or "").split(";")[0].strip().lower()
    if not mime or mime.startswith("image/") or mime in _ACTIVE_TYPES:
        return "application/octet-stream", False
    return mime, False


def download_headers(media: str, inline: bool, filename: str) -> dict[str, str]:
    """Stored-file headers: disposition, nosniff, no script/origin."""
    # RFC 5987 filename encoding
    headers = {
        "Content-Disposition": (
            f"{'inline' if inline else 'attachment'}; filename*=UTF-8''{quote(filename)}"
        ),
        "X-Content-Type-Options": "nosniff",
        "Cache-Control": "private, no-store",
    }
    # sandbox CSP denies script/forms/origin; PDF exempt (plugin blocked in sandbox)
    if media != "application/pdf":
        headers["Content-Security-Policy"] = "sandbox"
    return headers


def estimate_tokens(text: str) -> int:
    return int(len(text) / _CHARS_PER_TOKEN)


def _from_pdf(data: bytes) -> str:
    from app.services import pdf_text

    try:
        texts = pdf_text.page_texts(data)
    except Exception as exc:  # noqa: BLE001 — the readers raise a dozen different types
        log.info("pdf unreadable: %s", exc)
        raise RuntimeError("파일이 손상되었거나 PDF 형식이 아닙니다.") from None
    # page markers survive chunking for citations
    pages = [f"[페이지 {i + 1}]\n{body}" for i, body in enumerate(texts) if body.strip()]
    text = "\n\n".join(pages)
    if not text.strip():
        raise RuntimeError("텍스트를 찾지 못했습니다. 스캔한 문서라면 텍스트 인식(OCR)이 "
                           "필요합니다.")
    return text


#: Office/HWPX unpack limits (zip bomb)
_MAX_UNPACKED = 64 * 1024 * 1024
_MAX_ENTRIES = 4_000
_MAX_MEMBER = 32 * 1024 * 1024
#: members larger than this must not inflate more than _MAX_RATIO times
_RATIO_FLOOR = 1024 * 1024
_MAX_RATIO = 200
#: methods whose decompressor honours an output bound (bzip2/lzma inflate a chunk unbounded)
_SAFE_METHODS = frozenset({zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED})


class CappedZipFile(zipfile.ZipFile):
    """Read-only archive whose declared sizes were checked; `read` stays capped as well.

    zipfile stops inflating a member at its declared `file_size`, so the declared checks
    in `open_capped_zip` bound real memory; `read` also counts what was actually unpacked.
    """

    _unpacked = 0

    def read(self, name, pwd=None) -> bytes:  # noqa: D102 — zipfile.ZipFile.read, capped
        with self.open(name, "r", pwd) as handle:
            raw = handle.read(_MAX_MEMBER + 1)
        if len(raw) > _MAX_MEMBER:
            raise RuntimeError("문서 안에 지나치게 큰 항목이 있어 열 수 없습니다.")
        self._unpacked += len(raw)
        if self._unpacked > _MAX_UNPACKED:
            raise RuntimeError("문서의 압축을 풀면 너무 커서 열 수 없습니다.")
        return raw


def open_capped_zip(data: bytes) -> CappedZipFile:
    """Archive after declared-size, member-count, ratio and method checks (zip bomb).

    Raises `zipfile.BadZipFile` for a non-archive, `RuntimeError` for a refused one.
    """
    archive = CappedZipFile(io.BytesIO(data))
    try:
        infos = archive.infolist()
        if len(infos) > _MAX_ENTRIES or sum(info.file_size for info in infos) > _MAX_UNPACKED:
            raise RuntimeError("문서의 압축을 풀면 너무 커서 열 수 없습니다.")
        for info in infos:
            if info.file_size > _MAX_MEMBER:
                raise RuntimeError("문서 안에 지나치게 큰 항목이 있어 열 수 없습니다.")
            if info.compress_type not in _SAFE_METHODS:
                raise RuntimeError("지원하지 않는 방식으로 압축된 문서입니다.")
            if info.file_size > _RATIO_FLOOR and (
                info.file_size > _MAX_RATIO * max(info.compress_size, 1)
            ):
                raise RuntimeError("문서가 비정상적으로 압축되어 있어 열 수 없습니다.")
    except BaseException:
        archive.close()
        raise
    return archive


#: short alias used by the extractors and editors
_open_zip = open_capped_zip


def _member(archive: zipfile.ZipFile, name: str) -> str:
    """One member's text, capped at _MAX_MEMBER."""
    with archive.open(name) as handle:
        raw = handle.read(_MAX_MEMBER + 1)
    if len(raw) > _MAX_MEMBER:
        raise RuntimeError("문서 안에 지나치게 큰 항목이 있어 열 수 없습니다.")
    return raw.decode("utf-8", errors="replace")


def _local(tag: str) -> str:
    """Tag without namespace."""
    return tag.rsplit("}", 1)[-1]


def _xml_root(archive: zipfile.ZipFile, name: str):
    """Parsed member, or None if not well-formed."""
    import xml.etree.ElementTree as ET

    try:
        return ET.fromstring(_member(archive, name))
    except ET.ParseError:
        return None


def _part_targets(archive: zipfile.ZipFile, owner: str) -> dict[str, str]:
    """Relationship id → archive path for one part."""
    folder, _, base = owner.rpartition("/")
    rels = f"{folder}/_rels/{base}.rels"
    if rels not in archive.namelist():
        return {}
    root = _xml_root(archive, rels)
    if root is None:
        return {}
    out: dict[str, str] = {}
    for rel in root:
        rid, target = rel.get("Id"), rel.get("Target") or ""
        if not rid or rel.get("TargetMode") == "External":
            continue
        if target.startswith("/"):
            path = target.lstrip("/")
        else:
            parts = folder.split("/") if folder else []
            for piece in target.split("/"):
                if piece == "..":
                    if parts:
                        parts.pop()
                elif piece and piece != ".":
                    parts.append(piece)
            path = "/".join(parts)
        out[rid] = path
    return out


def _numbered(names: list[str], pattern: str) -> list[str]:
    """Members matching pattern, numeric order."""
    found = [(int(m.group(1)), n) for n in names if (m := re.fullmatch(pattern, n))]
    return [n for _, n in sorted(found)]


def _ordered_parts(archive: zipfile.ZipFile, owner: str, list_tag: str, pattern: str):
    """(name, path) of parts owner lists, falling back to numeric order."""
    names = archive.namelist()
    root = _xml_root(archive, owner) if owner in names else None
    targets = _part_targets(archive, owner)
    out: list[tuple[str, str]] = []
    if root is not None:
        for el in root.iter():
            if _local(el.tag) != list_tag:
                continue
            rid = next((v for k, v in el.attrib.items() if _local(k) == "id" and "}" in k), None)
            path = targets.get(rid or "")
            if path and path in names:
                out.append((el.get("name") or "", path))
    return out or [("", n) for n in _numbered(names, pattern)]


def _run_text(el) -> str:
    """Text of a WordprocessingML/DrawingML subtree."""
    parts: list[str] = []
    for node in el.iter():
        tag = _local(node.tag)
        if tag == "t" and node.text:
            parts.append(node.text)
        elif tag == "tab":
            parts.append("\t")
        elif tag in {"br", "cr"}:
            parts.append("\n")
    return "".join(parts)


def _from_docx(data: bytes) -> str:
    """Paragraphs from word/document.xml; table rows tab-separated."""
    with _open_zip(data) as archive:
        try:
            root = _xml_root(archive, "word/document.xml")
        except KeyError:
            raise RuntimeError(
                "Word 문서(.docx)를 읽지 못했습니다. 파일이 손상되었을 수 있습니다.") from None
    if root is None:
        raise RuntimeError(
            "Word 문서(.docx)를 읽지 못했습니다. 파일이 손상되었을 수 있습니다.")
    lines: list[str] = []

    def walk(el) -> None:
        for child in el:
            tag = _local(child.tag)
            if tag == "p":
                lines.append(_run_text(child))
            elif tag == "tbl":
                for row in (r for r in child.iter() if _local(r.tag) == "tr"):
                    cells = [c for c in row if _local(c.tag) == "tc"]
                    lines.append(
                        "\t".join(
                            " ".join(_run_text(p) for p in c.iter() if _local(p.tag) == "p").strip()
                            for c in cells
                        )
                    )
            else:
                walk(child)

    walk(root)
    text = "\n".join(lines)
    return re.sub(r"\n{3,}", "\n\n", text).strip()


def _from_pptx(data: bytes) -> str:
    """Slide text in order."""
    with _open_zip(data) as archive:
        slides = _ordered_parts(
            archive, "ppt/presentation.xml", "sldId", r"ppt/slides/slide(\d+)\.xml"
        )
        out = []
        for i, (_, name) in enumerate(slides, 1):
            root = _xml_root(archive, name)
            if root is None:
                continue
            paragraphs = [_run_text(p) for p in root.iter() if _local(p.tag) == "p"]
            body = "\n".join(p for p in paragraphs if p.strip()).strip()
            if body:
                out.append(f"[슬라이드 {i}]\n{body}")
    return "\n\n".join(out).strip()


def _column_index(ref: str) -> int | None:
    """0-based column of a cell ref like C7, or None."""
    m = re.match(r"([A-Z]{1,3})\d", ref or "")
    if not m:
        return None
    n = 0
    for ch in m.group(1):
        n = n * 26 + (ord(ch) - 64)
    return n - 1


def _string_item(si) -> str:
    """Shared/inline string text, phonetic guides omitted."""
    parts: list[str] = []

    def walk(el) -> None:
        for child in el:
            tag = _local(child.tag)
            if tag == "rPh":
                continue
            if tag == "t":
                parts.append(child.text or "")
            else:
                walk(child)

    walk(si)
    return "".join(parts)


def _from_xlsx(data: bytes) -> str:
    """Sheet values by sheet, workbook order; formulas unevaluated, empty cells keep columns."""
    with _open_zip(data) as archive:
        shared: list[str] = []
        if "xl/sharedStrings.xml" in archive.namelist():
            root = _xml_root(archive, "xl/sharedStrings.xml")
            if root is not None:
                shared = [_string_item(si) for si in root if _local(si.tag) == "si"]

        sheets = _ordered_parts(
            archive, "xl/workbook.xml", "sheet", r"xl/worksheets/sheet(\d+)\.xml"
        )
        out = []
        for index, (title, name) in enumerate(sheets, 1):
            root = _xml_root(archive, name)
            if root is None:
                continue
            rows = []
            for row in (r for r in root.iter() if _local(r.tag) == "row"):
                cells: list[str] = []
                for cell in (c for c in row if _local(c.tag) == "c"):
                    col = _column_index(cell.get("r", ""))
                    if col is not None and col > len(cells):
                        cells.extend([""] * (col - len(cells)))
                    kind = cell.get("t", "")
                    value = next((v for v in cell if _local(v.tag) == "v"), None)
                    if kind == "inlineStr":
                        inline = next((v for v in cell if _local(v.tag) == "is"), None)
                        cells.append(_string_item(inline) if inline is not None else "")
                    elif value is None:
                        cells.append("")
                    elif kind == "s":  # shared-strings index
                        try:
                            cells.append(shared[int(value.text or "")])
                        except (ValueError, IndexError):
                            cells.append("")
                    elif kind == "b":
                        cells.append("TRUE" if (value.text or "") == "1" else "FALSE")
                    else:
                        cells.append(value.text or "")
                if any(c.strip() for c in cells):
                    rows.append("\t".join(cells).rstrip("\t"))
            if rows:
                label = f"[시트 {index}: {title}]" if title else f"[시트 {index}]"
                out.append(label + "\n" + "\n".join(rows))
    return "\n\n".join(out).strip()


def _from_hwpx(data: bytes) -> str:
    """OWPML <hp:t> runs per <hp:p> in section*.xml."""
    import xml.etree.ElementTree as ET

    try:
        archive = _open_zip(data)
    except zipfile.BadZipFile as exc:
        raise RuntimeError(
            "한글 문서(.hwpx)를 열지 못했습니다. 파일이 손상되었을 수 있습니다."
        ) from exc

    sections = sorted(
        n for n in archive.namelist() if n.startswith("Contents/section") and n.endswith(".xml")
    )
    if not sections:
        raise RuntimeError("한글 문서(.hwpx)에서 본문을 찾지 못했습니다.")

    paragraphs: list[str] = []
    for name in sections:
        try:
            root = ET.fromstring(archive.read(name))
        except ET.ParseError:
            continue

        # local-name match (namespaces vary); each run read once from its nearest paragraph
        def local(tag: str) -> str:
            return tag.rsplit("}", 1)[-1]

        def runs_of(para) -> list[str]:
            found: list[str] = []
            stack = list(para)
            while stack:
                node = stack.pop(0)
                name = local(node.tag)
                if name == "p":
                    continue
                if name == "t" and node.text:
                    found.append(node.text)
                stack[:0] = list(node)
            return found

        for para in root.iter():
            if local(para.tag) != "p":
                continue
            runs = runs_of(para)
            if runs:
                paragraphs.append("".join(runs))
    return "\n".join(paragraphs)


#: HWP 5.x record header: tag 10, level 10, size 12 bits; 0xFFF → 32-bit size follows
_HWPTAG_PARA_TEXT = 67

#: inline control chars; extended controls take 16 bytes
_HWP_EXTENDED_CONTROLS = frozenset({1, 2, 3, 11, 12, 14, 15, 16, 17, 18, 21, 22, 23})
_HWP_INLINE_CONTROLS = frozenset({4, 5, 6, 7, 8, 19, 20})


def _hwp_records(stream: bytes):
    """Yield (tag, payload) in order."""
    offset, size = 0, len(stream)
    while offset + 4 <= size:
        header = int.from_bytes(stream[offset : offset + 4], "little")
        offset += 4
        tag = header & 0x3FF
        length = (header >> 20) & 0xFFF
        if length == 0xFFF:
            if offset + 4 > size:
                return
            length = int.from_bytes(stream[offset : offset + 4], "little")
            offset += 4
        if offset + length > size:
            return
        yield tag, stream[offset : offset + length]
        offset += length


def _hwp_paragraph(body: bytes) -> str:
    """Decode HWPTAG_PARA_TEXT (UTF-16LE with controls)."""
    out: list[str] = []
    index, count = 0, len(body) // 2
    while index < count:
        code = int.from_bytes(body[index * 2 : index * 2 + 2], "little")
        if code in _HWP_EXTENDED_CONTROLS:
            index += 8
            continue
        if code in _HWP_INLINE_CONTROLS:
            index += 1
            continue
        if code in (10, 13):
            out.append("\n")
        elif code >= 32:
            out.append(chr(code))
        index += 1
    return "".join(out)


def _from_hwp(data: bytes) -> str:
    """HWP 5.x body text from BodyText streams."""
    import olefile

    try:
        ole = olefile.OleFileIO(io.BytesIO(data))
    except Exception as exc:  # noqa: BLE001 — corrupt and encrypted files alike
        log.info("hwp open failed: %s", exc)
        raise RuntimeError(
            "한글 문서(.hwp)를 읽지 못했습니다. 손상되었거나 암호가 걸려 있을 수 있습니다. "
            "PDF로 변환해 올리세요."
        ) from exc

    try:
        if not ole.exists("FileHeader"):
            raise RuntimeError("한글 문서(.hwp) 형식이 아닙니다. 5.0 이상인지 확인하세요.")
        header = ole.openstream("FileHeader").read()
        # 32-byte signature, 4 version, flags: bit0 compressed, bit1 encrypted
        flags = int.from_bytes(header[36:40], "little") if len(header) >= 40 else 0
        if flags & 0x02:
            raise RuntimeError("암호가 걸린 한글 문서(.hwp)는 읽을 수 없습니다.")
        compressed = bool(flags & 0x01)

        sections = sorted(
            ("/".join(entry) for entry in ole.listdir() if entry[0] == "BodyText"),
            key=lambda name: int(re.sub(r"\D", "", name.rsplit("/", 1)[-1]) or 0),
        )
        if not sections:
            raise RuntimeError("한글 문서(.hwp)에서 본문을 찾지 못했습니다.")

        paragraphs: list[str] = []
        for name in sections:
            raw = ole.openstream(name).read()
            if compressed:
                try:
                    raw = zlib.decompress(raw, -15)
                except zlib.error:
                    continue
            for tag, body in _hwp_records(raw):
                if tag != _HWPTAG_PARA_TEXT:
                    continue
                text = _hwp_paragraph(body).strip()
                if text:
                    paragraphs.append(text)
    finally:
        ole.close()

    if not paragraphs:
        raise RuntimeError("한글 문서(.hwp)에서 읽을 수 있는 본문이 없습니다.")
    return "\n".join(paragraphs)


def _from_csv(data: bytes) -> str:
    text = data.decode("utf-8-sig", errors="replace")
    try:
        dialect = csv.Sniffer().sniff(text[:4000])
    except csv.Error:
        dialect = csv.excel
    rows = list(csv.reader(io.StringIO(text), dialect))
    return "\n".join("\t".join(r) for r in rows)


def _from_text(data: bytes) -> str:
    for encoding in ("utf-8", "cp949", "euc-kr", "latin-1"):
        try:
            return data.decode(encoding)
        except UnicodeDecodeError:
            continue
    return data.decode("utf-8", errors="replace")


_TEXT_SUFFIXES = {
    ".txt",
    ".md",
    ".markdown",
    ".json",
    ".yaml",
    ".yml",
    ".toml",
    ".ini",
    ".log",
    ".py",
    ".js",
    ".ts",
    ".tsx",
    ".jsx",
    ".java",
    ".c",
    ".h",
    ".cpp",
    ".go",
    ".rs",
    ".rb",
    ".sh",
    ".sql",
    ".html",
    ".css",
    ".xml",
    ".tex",
    ".r",
}


def is_speech(mime: str) -> bool:
    """Whether MIME is audio or video."""
    return mime.startswith(("audio/", "video/"))


async def text_of(name: str, mime: str, data: bytes) -> str:
    """File as text, transcribing audio/video if configured."""
    if not is_speech(mime):
        # CPU-bound parse in a worker thread
        return await asyncio.to_thread(extract_text, name, mime, data)
    if not await transcribe.available():
        return await asyncio.to_thread(extract_text, name, mime, data)
    if len(data) > transcribe.MAX_BYTES:
        limit = transcribe.MAX_BYTES // (1024 * 1024)
        raise RuntimeError(f"녹음이 너무 깁니다. {limit}MB 이하로 나눠 올리세요.")
    return storable(await transcribe.transcribe(data, name))


def storable(text: str) -> str:
    """Text Postgres can store: surrogate pairs joined, lone surrogates and NULs dropped.

    HWP/PDF parsers can return UTF-16 surrogates or NULs, which asyncpg rejects for the whole
    row."""
    if not text:
        return text
    try:
        text.encode("utf-8")
    except UnicodeEncodeError:
        # pairs → their character; what stays unpaired is dropped
        text = text.encode("utf-16", "surrogatepass").decode("utf-16", "ignore")
        text = "".join(ch for ch in text if not 0xD800 <= ord(ch) <= 0xDFFF)
    return text.replace("\x00", "")


#: what XML 1.0 cannot carry
_UNPRINTABLE = re.compile(r"[\x00-\x08\x0e-\x1f\ufffe\uffff]")


def printable(text: str) -> str:
    """Text every document format can hold: vertical tabs and form feeds are line breaks."""
    return _UNPRINTABLE.sub("", storable(text).replace("\x0b", "\n").replace("\x0c", "\n"))


def printable_tree(value: Any) -> Any:
    """`printable` over every string of a JSON value."""
    if isinstance(value, str):
        return printable(value)
    if isinstance(value, list):
        return [printable_tree(v) for v in value]
    if isinstance(value, dict):
        return {k: printable_tree(v) for k, v in value.items()}
    return value


def storable_tree(value: Any) -> Any:
    """`storable` over every string of a JSON value."""
    if isinstance(value, str):
        return storable(value)
    if isinstance(value, list):
        return [storable_tree(v) for v in value]
    if isinstance(value, dict):
        return {k: storable_tree(v) for k, v in value.items()}
    return value


def extract_text(name: str, mime: str, data: bytes) -> str:
    """Best-effort model text; raises with a Korean reason."""
    return storable(_extract_text(name, mime, data))


def _extract_text(name: str, mime: str, data: bytes) -> str:
    suffix = Path(name).suffix.lower()

    if suffix == ".pdf" or mime == "application/pdf":
        return _from_pdf(data)
    if suffix in (".docx", ".dotx"):
        return _from_docx(data)
    if suffix in (".pptx", ".potx"):
        return _from_pptx(data)
    if suffix == ".xlsx":
        return _from_xlsx(data)
    if suffix in {".csv", ".tsv"}:
        return _from_csv(data)
    if suffix in _TEXT_SUFFIXES or mime.startswith("text/"):
        return _from_text(data)
    # the bytes decide between the two 한글 formats: 법령정보센터 serves HWP 5 files as 「….hwpx」
    if suffix in (".hwpx", ".hwp") and data[:8] == b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1":
        return _from_hwp(data)
    if suffix in (".hwpx", ".hwp") and data[:4] == b"PK\x03\x04":
        return _from_hwpx(data)
    if suffix == ".hwpx":
        return _from_hwpx(data)
    if suffix == ".hwp":
        return _from_hwp(data)
    if suffix in {".doc", ".ppt", ".xls"}:
        raise RuntimeError("이전 Office 형식입니다. docx, pptx, xlsx 또는 PDF로 변환해 올리세요.")
    if mime.startswith("image/"):
        # pictures have no text; reads_pictures decides per turn
        if pictures.can_be_seen(mime, len(data)):
            return ""
        raise RuntimeError(
            "이 이미지는 읽을 수 없습니다. 4MB 이하의 PNG·JPEG·GIF·WebP 파일로 올리세요."
        )
    if is_speech(mime):
        # only when transcription is unavailable
        raise RuntimeError(
            "음성 전사 기능이 꺼져 있어 이 파일을 읽지 못했습니다. "
            "관리자에게 문의하거나 텍스트 파일로 올리세요."
        )

    # unknown extension: try text, reject if mostly unprintable
    text = _from_text(data)
    printable = sum(1 for ch in text[:2000] if ch.isprintable() or ch.isspace())
    if printable < len(text[:2000]) * 0.8:
        raise RuntimeError("읽을 수 없는 형식입니다. 텍스트나 PDF 파일로 올리세요.")
    return text
