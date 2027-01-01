"""Account mail (password reset, signup verification); no queue/retry, sent via worker thread."""

from __future__ import annotations

import asyncio
import logging
import smtplib
import ssl
from email.message import EmailMessage
from email.utils import formataddr, parseaddr

from app.services import settings_store

log = logging.getLogger(__name__)

_TIMEOUT = 15.0


class MailError(RuntimeError):
    """Delivery failure; detail is an admin-facing sentence, never the exception text."""

    def __init__(self, detail: str):
        super().__init__(detail)
        self.detail = detail


def _describe(exc: Exception) -> str:
    """Admin-readable SMTP failure message."""
    if isinstance(exc, smtplib.SMTPAuthenticationError):
        return "인증에 실패했습니다. 사용자 이름과 비밀번호를 확인하세요."
    if isinstance(exc, smtplib.SMTPRecipientsRefused):
        return "받는 주소가 거부되었습니다."
    if isinstance(exc, smtplib.SMTPSenderRefused):
        return "보내는 주소가 거부되었습니다. 메일 서버에서 허용하는 주소인지 확인하세요."
    if isinstance(exc, ssl.SSLError):
        return "TLS 협상에 실패했습니다. 보안 방식(STARTTLS/SSL)과 포트를 확인하세요."
    if isinstance(exc, TimeoutError | OSError):
        return "서버에 연결하지 못했습니다. 주소와 포트를 확인하세요."
    return "메일을 보내지 못했습니다. 설정을 확인하세요."


def _send_blocking(config: dict[str, str], message: EmailMessage) -> None:
    host = config["host"]
    security = config["security"] or "starttls"
    port = int(config["port"] or (465 if security == "ssl" else 587))

    if security == "ssl":
        server: smtplib.SMTP = smtplib.SMTP_SSL(
            host, port, timeout=_TIMEOUT, context=ssl.create_default_context()
        )
    else:
        server = smtplib.SMTP(host, port, timeout=_TIMEOUT)
    try:
        if security == "starttls":
            server.starttls(context=ssl.create_default_context())
        if config["username"]:
            server.login(config["username"], config["password"])
        server.send_message(message)
    finally:
        try:
            server.quit()
        except Exception:  # noqa: BLE001 — the mail is already sent or already lost
            server.close()


async def send(*, to: str, subject: str, body: str) -> None:
    """Send one plain-text message or raise MailError."""
    config = await settings_store.smtp_config()
    if not config["host"] or not config["sender"]:
        raise MailError("메일 서버가 설정되지 않았습니다.")

    name, address = parseaddr(config["sender"])
    if not address:
        raise MailError("보내는 주소가 올바르지 않습니다.")

    message = EmailMessage()
    message["From"] = formataddr((name or "KloudChat", address))
    message["To"] = to
    message["Subject"] = subject
    message.set_content(body)

    try:
        await asyncio.to_thread(_send_blocking, config, message)
    except Exception as exc:  # noqa: BLE001 — every failure is reported the same way
        log.warning("mail send failed to %s: %s", to.replace("\n", " ")[:200], exc)
        raise MailError(_describe(exc)) from exc


def reset_message(*, name: str, link: str, minutes: int) -> tuple[str, str]:
    """Password-reset subject and body."""
    subject = "KloudChat 비밀번호 재설정"
    body = (
        f"{name}님,\n\n"
        "KloudChat 비밀번호 재설정 요청을 받았습니다. 아래 링크에서 새 비밀번호를 설정하세요.\n\n"
        f"{link}\n\n"
        f"이 링크는 {minutes}분 뒤에 만료되며, 한 번만 사용할 수 있습니다.\n"
        "직접 요청하지 않았다면 이 메일을 무시하세요. 비밀번호는 변경되지 않습니다.\n"
    )
    return subject, body


def invite_message(*, name: str, link: str, days: int) -> tuple[str, str]:
    """Subject and body for an account an administrator made."""
    subject = "KloudChat 계정 안내"
    body = (
        f"{name}님,\n\n"
        "KloudChat 계정이 만들어졌습니다. 아래 링크에서 비밀번호를 설정하면 바로 사용할 수 "
        "있습니다.\n\n"
        f"{link}\n\n"
        f"이 링크는 {days}일 뒤에 만료되며, 한 번만 사용할 수 있습니다. 만료되면 로그인 화면의 "
        "「비밀번호를 잊으셨나요?」에서 새 링크를 받으세요.\n"
    )
    return subject, body


def verification_message(*, name: str, link: str, minutes: int) -> tuple[str, str]:
    """Signup-confirmation subject and body."""
    subject = "KloudChat 가입 확인"
    body = (
        f"{name}님,\n\n"
        "이 주소로 KloudChat 가입 요청을 받았습니다. 직접 요청했다면 아래 링크를 열어 "
        "가입을 확인하세요.\n\n"
        f"{link}\n\n"
        f"이 링크는 {minutes}분 뒤에 만료되며, 한 번만 사용할 수 있습니다.\n"
        "가입을 요청하지 않았다면 이 메일을 무시하세요. 확인하지 않으면 가입되지 않습니다.\n"
    )
    return subject, body


def approval_message(*, name: str, link: str) -> tuple[str, str]:
    """Signup-approved subject and body."""
    subject = "KloudChat 가입 승인"
    body = (
        f"{name}님,\n\n"
        "KloudChat 가입 요청이 승인되었습니다. 아래 주소에서 로그인해 바로 사용할 수 있습니다.\n\n"
        f"{link}\n"
    )
    return subject, body


def alert_message(*, lines: list[str], link: str) -> tuple[str, str]:
    """Subject and body for new security alerts."""
    subject = f"KloudChat 보안 알림 {len(lines)}건"
    body = (
        "KloudChat에서 확인이 필요한 일이 발생했습니다.\n\n"
        + "".join(f"- {line}\n" for line in lines)
        + f"\n아래 주소에서 내용을 확인하세요.\n\n{link}\n"
    )
    return subject, body


__all__ = ["MailError", "alert_message", "approval_message", "invite_message", "reset_message",
           "send", "verification_message"]
