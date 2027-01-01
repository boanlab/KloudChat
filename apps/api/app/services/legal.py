"""Terms, privacy policy and notices: starter text, versions, and who must agree."""

from __future__ import annotations

import re
from datetime import UTC, date, datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from sqlmodel import col, select
from sqlmodel.ext.asyncio.session import AsyncSession

from app.core.config import settings
from app.models.legal import DRAFT, LegalDocument
from app.models.user import utcnow
from app.services import google_signin, governance, settings_store

#: screen order
KINDS: tuple[str, ...] = ("privacy", "terms", "collection", "ai")
#: published, these are agreed to at sign-up and, when they change, at the next sign-in
AGREED: tuple[str, ...] = ("terms", "collection")

#: Korean and English names; the web's are in `lib/legal.ts`
LABEL: dict[str, tuple[str, str]] = {
    "privacy": ("개인정보 처리방침", "Privacy policy"),
    "terms": ("이용약관", "Terms of use"),
    "collection": ("개인정보 수집·이용 안내", "Personal data collection notice"),
    "ai": ("AI 이용 안내", "AI use guide"),
}

_DIR = Path(__file__).resolve().parents[1] / "legal"
#: what only the institution knows: 「【기관명】」
_BLANK = re.compile(r"【[^【】\n]{1,60}】")


def local_date(at: datetime) -> date:
    """The day of a stored (UTC) moment where the service is used."""
    return (at if at.tzinfo else at.replace(tzinfo=UTC)).astimezone(
        ZoneInfo(settings.timezone)).date()


def today() -> date:
    return local_date(datetime.now(UTC))


def blanks(text: str) -> list[str]:
    """Placeholders left to fill in, each once, in order."""
    return list(dict.fromkeys(_BLANK.findall(text)))


def _handling(policy, lang: str) -> str:
    """How the policy keeps personal data and internal material from outside models."""
    said: list[tuple[str, str]] = []
    if policy.internal_data_strict_local:
        said.append((
            "첨부 파일, 프로젝트 자료, 메모리 등 내부 자료가 포함된 요청은 외부 모델로 "
            "보내지 않고 기관이 운영하는 내부 모델로만 처리합니다.",
            "Requests that contain internal material, such as attachments, project files and "
            "memory, are handled only by models the institution runs and are not sent to external "
            "models.",
        ))
    if policy.pii_masking:
        said.append((
            "외부로 전송될 수 있는 요청에서 주민등록번호, 카드번호, 전화번호, 이메일 주소가 "
            "감지되면 가린 뒤 전송합니다.",
            "Resident registration numbers, card numbers, phone numbers and email addresses "
            "detected in a request that may leave the institution are masked before it is sent.",
        ))
    elif policy.external_data_guard:
        said.append((
            "외부로 전송될 수 있는 요청에서 개인정보가 감지되면 전송 전에 알리고, 가리기나 "
            "내부 모델 사용 등 처리 방법을 이용자가 선택하게 합니다.",
            "When personal data is detected in a chat request that may leave the institution, "
            "you are told before it is sent and choose how to handle it, for example by masking it "
            "or using an internal model.",
        ))
    said.append((
        "자동 감지는 완전하지 않으며, 이름과 주소는 감지하지 않습니다. 업무에 필요하지 않은 "
        "개인정보는 입력하지 마십시오.",
        "Automatic detection is not complete, and it does not detect names or postal addresses. "
        "Do not enter personal data you do not need for your work.",
    ))
    return "\n".join(f"- {ko if lang == 'ko' else en}" for ko, en in said)


def _kept(days: int, lang: str) -> str:
    if days > 0:
        return (f"작성 후 {days}일 또는 이용자가 삭제할 때까지 중 빠른 때" if lang == "ko"
                else f"{days} days after it is written, or until you delete it, whichever is first")
    return ("이용자가 삭제하거나 계정이 삭제될 때까지" if lang == "ko"
            else "Until you delete it or your account is deleted")


def _access_kept(years: int, lang: str) -> str:
    """Blank for the institution to fill in while no period is set."""
    if years > 0:
        return f"{years}년" if lang == "ko" else f"{years} year{'s' if years > 1 else ''}"
    return "【접속 기록 보유 기간】" if lang == "ko" else "【Access record retention period】"


#: received from Google by those who sign in with it
_GOOGLE_ROW = {
    ("privacy", "ko"): "| Google 로그인(선택) | Google 계정의 이름, 이메일 주소, 계정 식별자 | "
                       "본인 확인 | 계정이 삭제될 때까지 |",
    ("privacy", "en"): "| Google sign-in (optional) | Name, email address and account ID from "
                       "your Google account | Identification | Until the account is deleted |",
    ("collection", "ko"): "| Google로 로그인할 때 Google 계정의 이름, 이메일 주소, 계정 식별자 | "
                          "본인 확인 | 계정이 삭제될 때까지 |",
    ("collection", "en"): "| Name, email address and account ID from your Google account, if you "
                          "sign in with it | Identification | Until the account is deleted |",
}


async def starter(kind: str, lang: str) -> str:
    """Shipped text with this service's name and current policy written in."""
    policy = await governance.current(force=True)
    text = (_DIR / f"{kind}.{lang}.md").read_text(encoding="utf-8")
    # a table row of its own, or no line at all
    google = _GOOGLE_ROW[kind, lang] if (kind, lang) in _GOOGLE_ROW \
        and (await google_signin.config()).enabled else ""
    text = text.replace("{{google}}\n", google and google + "\n")
    for key, value in {
        "service": (await settings_store.brand())["name"],
        "chat_retention": _kept(policy.retention_days, lang),
        "access_retention": _access_kept(policy.audit_retention_years, lang),
        "handling": _handling(policy, lang),
        "session_days": str(settings.refresh_token_ttl_days),
    }.items():
        text = text.replace("{{" + key + "}}", value)
    return text.strip() + "\n"


async def versions(db: AsyncSession, kind: str | None = None) -> list[LegalDocument]:
    """Published versions, withdrawn ones included, newest first."""
    query = select(LegalDocument).where(col(LegalDocument.version) > DRAFT)
    if kind:
        query = query.where(col(LegalDocument.kind) == kind)
    return list((await db.exec(query.order_by(col(LegalDocument.version).desc()))).all())


def standing(rows: list[LegalDocument], on: date) -> LegalDocument | None:
    """The version in force on `on`, else the first to come."""
    live = [row for row in rows if row.withdrawn_at is None]
    due = [row for row in live if row.effective_on is None or row.effective_on <= on]
    if due:
        return max(due, key=lambda row: row.version)
    return min(live, key=lambda row: row.version, default=None)


async def shown(db: AsyncSession) -> dict[str, LegalDocument]:
    """Each published document's standing version, in screen order."""
    rows = await versions(db)
    found = {kind: standing([r for r in rows if r.kind == kind], today()) for kind in KINDS}
    return {kind: row for kind, row in found.items() if row is not None}


async def summary(db: AsyncSession) -> list[dict]:
    """For the sign-in, sign-up and settings screens."""
    return [
        {"kind": kind, "version": row.version, "agree": kind in AGREED}
        for kind, row in (await shown(db)).items()
    ]


async def agreements(db: AsyncSession, agreed: dict[str, int]) -> dict | None:
    """What the new account agreed to, to store; None when a required document is missing or the
    version read is no longer the one shown."""
    required = {kind: row for kind, row in (await shown(db)).items() if kind in AGREED}
    if any(agreed.get(kind) != row.version for kind, row in required.items()):
        return None
    at = utcnow().isoformat()
    return {kind: {"version": row.version, "at": at} for kind, row in required.items()}


async def due(db: AsyncSession, given: dict | None, *, joined: datetime) -> list[dict]:
    """Documents an account still has to agree to; `revised`: it agreed to an earlier version."""
    on = today()
    rows = await versions(db)
    out = []
    for kind in AGREED:
        live = [row for row in rows if row.kind == kind and row.withdrawn_at is None]
        now = standing(live, on)
        # nobody already in is asked before a document takes effect
        if now is None or (now.effective_on and now.effective_on > on):
            continue
        asked = [row.version for row in live if row.ask_again and row.version <= now.version]
        agreed = ((given or {}).get(kind) or {}).get("version", DRAFT)
        # made without the sign-up form (Google, an administrator) after it was published
        newcomer = agreed == DRAFT and _aware(joined) >= _aware(min(
            row.saved_at for row in live))
        if newcomer or agreed < max(asked, default=DRAFT):
            out.append({"kind": kind, "version": now.version, "revised": agreed > DRAFT})
    return out


def _aware(at: datetime) -> datetime:
    return at if at.tzinfo else at.replace(tzinfo=UTC)


__all__ = [
    "AGREED", "KINDS", "LABEL", "agreements", "blanks", "due", "shown", "standing", "starter",
    "summary", "today", "versions",
]
