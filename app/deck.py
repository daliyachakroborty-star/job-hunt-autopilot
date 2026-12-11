"""5-slide 16:9 "90-Day SMART Plan" pitch deck PDF, written for one company and role.

Slides: 1 hook, 2 company context + bottleneck, 3 thesis + proof + skill bridge, 4 the 30/60/90 plan + KPIs,
5 remote edge + call to action. Text comes from the AI package (deck_* fields); nothing is invented here.
"""
import re
from pathlib import Path

from .gemini import S_STR
from .resume import _PDF, ACCENT, _setup_font

DECK_FIELDS = {k: S_STR for k in (
    "deck_hook", "deck_context", "deck_problem", "deck_thesis", "deck_proof", "deck_skill_bridge",
    "deck_smart_30", "deck_smart_60", "deck_smart_90", "deck_smart_kpi", "deck_remote_edge", "deck_contact_cta")}

W, H = 338.67, 190.5  # 13.33 x 7.5 in
M = 18
SOFT = (238, 242, 248)
GREY = (90, 90, 90)


def _lines(text: str) -> list[str]:
    out = []
    for ln in re.split(r"\n|(?:^|\s)•\s", str(text or "")):
        ln = re.sub(r"^[\s•\-*•]+", "", ln).strip()
        if ln:
            out.append(ln)
    return out


class _Deck:
    def __init__(self, candidate: str, company: str):
        self.pdf = _PDF(orientation="L", unit="mm", format=(H, W))
        self.pdf.set_auto_page_break(False)
        self.pdf.set_margins(M, M, M)
        self.f = _setup_font(self.pdf)
        self.footer = f"{candidate}  ·  90-Day SMART Plan for {company}"
        self.n = 0

    def t(self, s) -> str:
        return self.pdf.t(s)

    def slide(self, kicker: str, title: str):
        p = self.pdf
        p.add_page()
        self.n += 1
        p.set_fill_color(*ACCENT)
        p.rect(0, 0, W, 4, "F")
        p.set_xy(M, 12)
        p.set_font(self.f, "B", 11)
        p.set_text_color(*ACCENT)
        p.cell(0, 6, self.t(kicker.upper()), new_x="LMARGIN", new_y="NEXT")
        p.set_font(self.f, "B", 24)
        p.set_text_color(20, 20, 20)
        p.multi_cell(W - 2 * M, 11, self.t(title), new_x="LMARGIN", new_y="NEXT")
        p.set_font(self.f, "", 9)
        p.set_text_color(*GREY)
        p.set_xy(M, H - 11)
        p.cell(W - 2 * M - 20, 5, self.t(self.footer))
        p.cell(20, 5, f"{self.n} / 5", align="R")
        p.set_text_color(20, 20, 20)

    def text(self, x, y, w, s, size=14, bold=False, color=(20, 20, 20), lh=None):
        p = self.pdf
        p.set_xy(x, y)
        p.set_font(self.f, "B" if bold else "", size)
        p.set_text_color(*color)
        p.multi_cell(w, lh or size * 0.5, self.t(s), align="L", new_x="LMARGIN", new_y="NEXT")
        return p.get_y()

    def bullets(self, x, y, w, text, size=13):
        p = self.pdf
        for ln in _lines(text)[:5]:
            p.set_xy(x, y)
            p.set_font(self.f, "B", size)
            p.set_text_color(*ACCENT)
            p.cell(6, size * 0.5, self.t("•"))
            y = self.text(x + 6, y, w - 6, ln, size) + 2.5
        return y

    def box(self, x, y, w, h, heading, body, size=12):
        p = self.pdf
        p.set_fill_color(*SOFT)
        p.rect(x, y, w, h, "F")
        p.set_fill_color(*ACCENT)
        p.rect(x, y, 2, h, "F")
        yy = self.text(x + 7, y + 6, w - 12, heading, 13, bold=True, color=ACCENT) + 2
        self.bullets(x + 7, yy, w - 12, body, size)


def render(path: Path, pkg: dict, candidate: str, company: str, role: str, meta: str, contact: str) -> Path:
    d = _Deck(candidate, company)
    cw = W - 2 * M

    d.slide(f"For {meta}", f"{role}  @  {company}")
    d.text(M, 52, cw * 0.82, pkg.get("deck_hook"), 22, lh=11)
    d.text(M, H - 42, cw, f"A 90-Day SMART Plan prepared by {candidate}", 13, color=GREY)

    half = (cw - 10) / 2
    d.slide("Context", f"Where {company} is today")
    d.box(M, 46, half, 96, f"About {company}", pkg.get("deck_context"))
    d.box(M + half + 10, 46, half, 96, "The bottleneck this role fixes", pkg.get("deck_problem"))

    d.slide("Thesis & proof", "Why I can solve this from Day 1")
    y = d.text(M, 44, cw, pkg.get("deck_thesis"), 15, lh=7.5) + 6
    d.box(M, y, half, min(96, H - y - 18), "Proof from my work", pkg.get("deck_proof"))
    d.box(M + half + 10, y, half, min(96, H - y - 18), "How my skills map to your priorities", pkg.get("deck_skill_bridge"))

    third = (cw - 16) / 3
    d.slide("The plan", "My first 90 days (SMART)")
    for i, (label, key) in enumerate((("Days 1–30", "deck_smart_30"), ("Days 31–60", "deck_smart_60"),
                                      ("Days 61–90", "deck_smart_90"))):
        d.box(M + i * (third + 8), 44, third, 78, label, pkg.get(key))
    d.text(M, 132, 30, "KPIs", 13, bold=True, color=ACCENT)
    d.text(M + 16, 132, cw - 16, pkg.get("deck_smart_kpi"), 13)

    d.slide("Working together", "Remote-ready, and easy to start with")
    d.box(M, 44, half, 78, "How I work remotely", pkg.get("deck_remote_edge"))
    d.text(M + half + 10, 50, half, pkg.get("deck_contact_cta"), 18, bold=True, lh=9)
    d.text(M + half + 10, 100, half, contact, 12, color=GREY, lh=6)

    path.parent.mkdir(parents=True, exist_ok=True)
    d.pdf.output(str(path))
    return path
