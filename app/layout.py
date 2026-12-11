"""Email layout: turns the drafted text into a properly formatted letter.

- Greeting on its own line, short paragraphs separated by blank lines (even if the AI returned one block).
- A sign-off ("Best regards,") before the signature unless the signature already has one.
- Sent as plain text plus a matching HTML version: real paragraphs, bullet lists and clickable links.
"""
import html
import re

GREETING = re.compile(r"^\s*((?:hi|hello|dear|hey)\b[^,\n]{0,60},)\s*", re.I)
# A new paragraph starts at these openings (the Zapier email structure).
BREAK_BEFORE = re.compile(
    r"^(from the outside|my background|as (the )?(founder|an?|hr|head)\b|at [A-Z]|in my first|in the first|"
    r"i would (welcome|love|be glad)|i'd (welcome|love)|could we|would you|may i|my resume|i have attached|"
    r"thank you|i am following up|following up)", re.I)
SIGNOFF = re.compile(r"^(best|warm|kind)?\s*(regards|wishes)|^sincerely|^thanks|^thank you|^cheers|^yours", re.I)
BULLET = re.compile(r"^\s*(?:[-*•▪●]|\d+[.)])\s+")
URL = re.compile(r"(https?://[^\s<>]+|(?:www\.)?(?:linkedin\.com|github\.com|[\w-]+\.github\.io)/[^\s<>]*|[\w.+-]+@[\w-]+\.[\w.]+)")


def _sentences(text: str) -> list[str]:
    return [s for s in re.split(r"(?<=[.!?])\s+(?=[A-Z\"'(])", text.strip()) if s]


def _split_block(block: str) -> list[str]:
    """Split one long paragraph into readable paragraphs at the usual turning points."""
    paras: list[list[str]] = [[]]
    for s in _sentences(block):
        cur = paras[-1]
        short_alone = len(cur) == 1 and len(cur[0].split()) < 12
        if cur and BREAK_BEFORE.match(s) and not short_alone:
            paras.append([s])
        else:
            cur.append(s)
    return [" ".join(p) for p in paras if p]


def tidy(body: str) -> str:
    """Normalise the body text: greeting line, blank-line paragraphs, no trailing spaces."""
    text = (body or "").replace("\r\n", "\n").strip()
    if not text:
        return ""
    greeting = ""
    m = GREETING.match(text)
    if m:
        greeting, text = m.group(1).strip(), text[m.end():].strip()
    blocks = [b.strip() for b in re.split(r"\n\s*\n", text) if b.strip()]
    out: list[str] = []
    for b in blocks:
        lines = [ln.rstrip() for ln in b.split("\n")]
        if any(BULLET.match(ln) for ln in lines) or len(lines) > 1:
            out.append("\n".join(ln.strip() if not BULLET.match(ln) else ln.strip() for ln in lines))
        elif len(b.split()) > 70:
            out.extend(_split_block(b))
        else:
            out.append(b)
    return "\n\n".join(([greeting] if greeting else []) + out)


def _has_signoff(body: str, sig: str) -> bool:
    last = [ln.strip() for ln in body.strip().split("\n") if ln.strip()][-1:] or [""]
    first_sig = (sig.strip().split("\n") or [""])[0]
    return bool(SIGNOFF.match(first_sig) or (SIGNOFF.match(last[0]) and len(last[0].split()) <= 4))


def compose(body: str, sig: str, signoff: str = "Best regards,") -> str:
    """Full plain-text email: tidy body + sign-off + signature."""
    text = tidy(body)
    sig = (sig or "").strip()
    if sig and not _has_signoff(text, sig):
        sig = f"{signoff}\n{sig}"
    return text + (f"\n\n{sig}" if sig else "")


def _link(m: re.Match) -> str:
    raw = m.group(0).rstrip(".,;)")
    tail = m.group(0)[len(raw):]
    href = f"mailto:{raw}" if "@" in raw and "/" not in raw else (raw if raw.startswith("http") else f"https://{raw}")
    return f'<a href="{html.escape(href, quote=True)}" style="color:#1f3a5f">{html.escape(raw)}</a>{html.escape(tail)}'


def _inline(text: str) -> str:
    parts, pos = [], 0
    for m in URL.finditer(text):
        parts.append(html.escape(text[pos:m.start()]))
        parts.append(_link(m))
        pos = m.end()
    parts.append(html.escape(text[pos:]))
    return "".join(parts)


def to_html(text: str) -> str:
    """HTML twin of the plain-text email (same words, nicer layout)."""
    blocks = [b for b in re.split(r"\n\s*\n", text.strip()) if b.strip()]
    out = []
    for b in blocks:
        lines = [ln.strip() for ln in b.split("\n") if ln.strip()]
        bullets = [ln for ln in lines if BULLET.match(ln)]
        if bullets:
            intro = [ln for ln in lines if not BULLET.match(ln)]
            if intro:
                out.append(f'<p style="margin:0 0 6px">{"<br>".join(_inline(x) for x in intro)}</p>')
            items = "".join(f'<li style="margin:0 0 6px">{_inline(BULLET.sub("", x))}</li>' for x in bullets)
            out.append(f'<ul style="margin:0 0 14px;padding-left:22px">{items}</ul>')
        else:
            out.append(f'<p style="margin:0 0 14px">{"<br>".join(_inline(x) for x in lines)}</p>')
    return ('<div style="font-family:Arial,Helvetica,sans-serif;font-size:14px;line-height:1.55;color:#222;max-width:640px">'
            + "".join(out) + "</div>")
