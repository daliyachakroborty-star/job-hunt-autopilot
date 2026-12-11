"""SMTP sending and IMAP reply/bounce detection (works with Gmail App Passwords and most providers)."""
import email
import imaplib
import re
import smtplib
from datetime import datetime
from email.message import EmailMessage
from email.utils import formataddr, formatdate, make_msgid
from pathlib import Path

from .util import StepError

AUTO_RE = re.compile(r"automatic reply|auto-?reply|autoreply|out of (the )?office", re.I)
BOUNCE_FROM = re.compile(r"mailer-daemon|postmaster|mail delivery", re.I)
BOUNCE_TEXT = re.compile(r"address not found|undeliverable|delivery status notification|failure notice|returned mail", re.I)


def check_config(S: dict) -> None:
    if not (S.get("your_email") and S.get("smtp_password")):
        raise StepError("Add your email and app password (Settings > Email account).")


def build(S: dict, to: str, subject: str, body: str, attachment: Path | None = None, attachment_name: str | None = None,
          in_reply_to: str | None = None, references: str | None = None,
          extra: list[tuple[Path, str]] | None = None, html: str | None = None) -> EmailMessage:
    msg = EmailMessage()
    sender = S["your_email"]
    msg["From"] = formataddr((S.get("your_name") or "", sender))
    msg["To"] = to
    msg["Subject"] = subject
    msg["Date"] = formatdate(localtime=False)
    msg["Message-ID"] = make_msgid(domain=sender.split("@")[-1])
    if in_reply_to:
        msg["In-Reply-To"] = in_reply_to
        msg["References"] = references or in_reply_to
    msg.set_content(body)
    if html:
        msg.add_alternative(html, subtype="html")
    if attachment and attachment.exists():
        msg.add_attachment(attachment.read_bytes(), maintype="application", subtype="pdf", filename=attachment_name or attachment.name)
    for path, name in extra or []:
        if path.exists():
            msg.add_attachment(path.read_bytes(), maintype="application", subtype="pdf", filename=name)
    return msg


def send(S: dict, msg: EmailMessage) -> None:
    check_config(S)
    host, port = S.get("smtp_host") or "smtp.gmail.com", int(float(S.get("smtp_port") or 465))
    user = S["your_email"]
    if port == 465:
        with smtplib.SMTP_SSL(host, port, timeout=60) as s:
            s.login(user, S["smtp_password"])
            s.send_message(msg)
    else:
        with smtplib.SMTP(host, port, timeout=60) as s:
            s.starttls()
            s.login(user, S["smtp_password"])
            s.send_message(msg)


def imap_open(S: dict) -> imaplib.IMAP4_SSL:
    check_config(S)
    m = imaplib.IMAP4_SSL(S.get("imap_host") or "imap.gmail.com", int(float(S.get("imap_port") or 993)), timeout=60)
    m.login(S["your_email"], S["smtp_password"])
    m.select("INBOX", readonly=True)
    return m


def _snippet(msg: email.message.Message) -> str:
    part = None
    if msg.is_multipart():
        for p in msg.walk():
            if p.get_content_type() == "text/plain":
                part = p
                break
    else:
        part = msg
    if part is None:
        return ""
    try:
        text = part.get_payload(decode=True).decode(part.get_content_charset() or "utf-8", "replace")
    except Exception:
        text = str(part.get_payload())
    lines = []
    for line in text.splitlines():
        if line.startswith(">") or re.match(r"^On .+wrote:$", line.strip()):
            break
        if line.strip():
            lines.append(line.strip())
    return " ".join(lines)[:400]


def _fetch(m, ids: list[bytes]) -> list[email.message.Message]:
    out = []
    for i in ids[-5:]:
        typ, data = m.fetch(i, "(BODY.PEEK[])")
        for part in data or []:
            if isinstance(part, tuple):
                out.append(email.message_from_bytes(part[1]))
    return out


def classify_messages(msgs: list[email.message.Message], contact: str) -> dict | None:
    """Pure logic (unit-tested): reply > bounce > auto-reply."""
    result = None
    for msg in msgs:
        frm, subj = str(msg.get("From", "")), str(msg.get("Subject", ""))
        snip = _snippet(msg)
        if BOUNCE_FROM.search(frm) or BOUNCE_TEXT.search(f"{subj} {snip}"):
            if contact.lower() in msg.as_string().lower() or contact.lower() in snip.lower():
                result = result or {"kind": "bounce", "snippet": snip, "from": frm}
            continue
        if contact.lower() not in frm.lower():
            continue
        if AUTO_RE.search(subj) or str(msg.get("Auto-Submitted", "no")).lower() not in ("no", ""):
            if not result:
                result = {"kind": "auto", "snippet": snip, "from": frm}
            continue
        return {"kind": "reply", "snippet": snip, "from": frm}
    return result


def check_thread(m, contact: str, since: datetime) -> dict | None:
    d = since.strftime("%d-%b-%Y")
    _, a = m.search(None, "FROM", f'"{contact}"', "SINCE", d)
    _, b = m.search(None, "FROM", '"mailer-daemon"', "SINCE", d, "BODY", f'"{contact}"')
    _, c = m.search(None, "FROM", '"postmaster"', "SINCE", d, "BODY", f'"{contact}"')
    ids = list(dict.fromkeys(
        (a[0].split() if a and a[0] else [])
        + (b[0].split() if b and b[0] else [])
        + (c[0].split() if c and c[0] else [])
    ))
    return classify_messages(_fetch(m, ids), contact) if ids else None
