"""Resume: read uploads (PDF/DOCX/TXT), structure them with Gemini, tailor per job, render a clean PDF."""
import copy
import json
from pathlib import Path

from fpdf import FPDF

from . import config, db, gemini, storage
from .gemini import S_STR, S_STRS, arr, obj

RESUME_SCHEMA = obj({
    "name": S_STR, "headline": S_STR, "email": S_STR, "phone": S_STR, "location": S_STR, "links": S_STRS,
    "summary": S_STR, "skills": S_STRS,
    "experience": arr(obj({"title": S_STR, "company": S_STR, "location": S_STR, "start": S_STR, "end": S_STR, "bullets": S_STRS})),
    "education": arr(obj({"degree": S_STR, "school": S_STR, "year": S_STR, "details": S_STR})),
    "certifications": S_STRS,
    "projects": arr(obj({"name": S_STR, "bullets": S_STRS})),
    "languages": S_STRS,
}, ["name", "summary", "skills", "experience", "education"])


# ---------------------------------------------------------------- reading
def extract_text(path: Path) -> str:
    suffix = path.suffix.lower()
    if suffix == ".pdf":
        from pypdf import PdfReader
        return "\n".join((p.extract_text() or "") for p in PdfReader(str(path)).pages).strip()
    if suffix == ".docx":
        import docx
        d = docx.Document(str(path))
        parts = [p.text for p in d.paragraphs]
        for t in d.tables:
            for row in t.rows:
                parts.append(" | ".join(c.text for c in row.cells))
        return "\n".join(p for p in parts if p.strip()).strip()
    return path.read_text(encoding="utf-8", errors="ignore").strip()


def structure(text: str) -> dict:
    prompt = f"""Convert this resume into structured JSON. Copy facts exactly; do not add, improve or invent anything.
Keep every role (most recent first) with all its bullet points. Dates as written (e.g. "Jan 2023", "Present").

RESUME:
<<<
{text[:30000]}
>>>"""
    data = gemini.generate_json(prompt, RESUME_SCHEMA, temperature=0.0)
    if not isinstance(data, dict) or not data.get("name"):
        raise gemini.GeminiError("Could not read the resume structure. Try a text-based PDF or DOCX.")
    return data


def get_profile() -> dict | None:
    row = db.one("SELECT * FROM profile WHERE id = 1")
    if not row:
        return None
    row["data"] = json.loads(row["resume_json"]) if row.get("resume_json") else {}
    return row


def save_profile(filename: str, text: str, data: dict) -> None:
    db.execute("""INSERT INTO profile (id, resume_filename, resume_text, resume_json, updated_at) VALUES (1, ?, ?, ?, ?)
                  ON CONFLICT(id) DO UPDATE SET resume_filename = excluded.resume_filename, resume_text = excluded.resume_text,
                  resume_json = excluded.resume_json, updated_at = excluded.updated_at""",
               (filename, text, json.dumps(data, ensure_ascii=False), db.now_iso()))


def as_text(data: dict) -> str:
    """Compact plain-text version of the structured resume, used in prompts."""
    L = [f"{data.get('name', '')} | {data.get('headline', '')} | {data.get('location', '')}", "", "SUMMARY: " + data.get("summary", ""),
         "SKILLS: " + ", ".join(data.get("skills") or []), "", "EXPERIENCE (most recent first):"]
    for i, e in enumerate(data.get("experience") or [], 1):
        L.append(f"[{i}] {e.get('title')} at {e.get('company')} ({e.get('start')} - {e.get('end')}) {e.get('location') or ''}")
        L += [f"   - {b}" for b in e.get("bullets") or []]
    if data.get("projects"):
        L.append("PROJECTS:")
        for p in data["projects"]:
            L.append(f" * {p.get('name')}: " + "; ".join(p.get("bullets") or []))
    L.append("EDUCATION: " + "; ".join(f"{e.get('degree')}, {e.get('school')} {e.get('year') or ''}" for e in data.get("education") or []))
    if data.get("certifications"):
        L.append("CERTIFICATIONS: " + "; ".join(data["certifications"]))
    if data.get("languages"):
        L.append("LANGUAGES: " + ", ".join(data["languages"]))
    return "\n".join(L)


# ---------------------------------------------------------------- tailoring
TAILOR_FIELDS = {
    "headline": S_STR, "summary": S_STR, "skills": S_STRS,
    "experience_bullets": arr(obj({"index": {"type": "INTEGER"}, "bullets": S_STRS})),
}


def apply_tailoring(base: dict, t: dict) -> dict:
    """Only wording changes: titles, companies, dates and education always come from the original."""
    out = copy.deepcopy(base)
    if t.get("headline"):
        out["headline"] = t["headline"]
    if t.get("summary"):
        out["summary"] = t["summary"]
    if t.get("skills"):
        out["skills"] = t["skills"]
    exps = out.get("experience") or []
    for item in t.get("experience_bullets") or []:
        try:
            i = int(item.get("index")) - 1
        except (TypeError, ValueError):
            continue
        if 0 <= i < len(exps) and item.get("bullets"):
            exps[i]["bullets"] = item["bullets"]
    return out


# ---------------------------------------------------------------- PDF
FONT_CANDIDATES = [
    ("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"),
    ("C:/Windows/Fonts/arial.ttf", "C:/Windows/Fonts/arialbd.ttf"),
    ("/System/Library/Fonts/Supplemental/Arial.ttf", "/System/Library/Fonts/Supplemental/Arial Bold.ttf"),
    ("/Library/Fonts/Arial.ttf", "/Library/Fonts/Arial Bold.ttf"),
]
ACCENT = (31, 58, 95)


class _PDF(FPDF):
    unicode = False

    def t(self, s) -> str:
        s = str(s or "")
        if self.unicode:
            return s
        rep = {"•": "-", "–": "-", "—": "-", "’": "'", "‘": "'", "“": '"', "”": '"', "₹": "Rs ", "…": "...", "\u00a0": " "}
        for a, b in rep.items():
            s = s.replace(a, b)
        return s.encode("latin-1", "replace").decode("latin-1")


def _setup_font(pdf: _PDF) -> str:
    for reg, bold in FONT_CANDIDATES:
        if Path(reg).exists():
            pdf.add_font("Body", "", reg)
            pdf.add_font("Body", "B", bold if Path(bold).exists() else reg)
            pdf.unicode = True
            return "Body"
    return "Helvetica"


def render_pdf(data: dict, path: Path) -> Path:
    pdf = _PDF(format="A4")
    pdf.set_margins(16, 14, 16)
    pdf.set_auto_page_break(True, 14)
    pdf.add_page()
    f = _setup_font(pdf)
    w = pdf.epw

    pdf.set_font(f, "B", 20)
    pdf.cell(w, 9, pdf.t(data.get("name")), align="C", new_x="LMARGIN", new_y="NEXT")
    if data.get("headline"):
        pdf.set_font(f, "", 11)
        pdf.set_text_color(70, 70, 70)
        pdf.multi_cell(w, 5.5, pdf.t(data["headline"]), align="C", new_x="LMARGIN", new_y="NEXT")
    contact = "  |  ".join(x for x in [data.get("location"), data.get("phone"), data.get("email"), *(data.get("links") or [])] if x)
    if contact:
        pdf.set_font(f, "", 9)
        pdf.multi_cell(w, 4.8, pdf.t(contact), align="C", new_x="LMARGIN", new_y="NEXT")
    pdf.set_text_color(0, 0, 0)

    def section(title):
        pdf.ln(3)
        pdf.set_font(f, "B", 11)
        pdf.set_text_color(*ACCENT)
        pdf.cell(w, 6, pdf.t(title.upper()), new_x="LMARGIN", new_y="NEXT")
        pdf.set_draw_color(*ACCENT)
        pdf.line(pdf.l_margin, pdf.get_y(), pdf.l_margin + w, pdf.get_y())
        pdf.ln(1.5)
        pdf.set_text_color(0, 0, 0)

    def para(text, size=10):
        pdf.set_font(f, "", size)
        pdf.multi_cell(w, 5, pdf.t(text), new_x="LMARGIN", new_y="NEXT")

    def bullets(items):
        pdf.set_font(f, "", 10)
        for b in items or []:
            pdf.set_x(pdf.l_margin + 3)
            pdf.multi_cell(w - 3, 5, pdf.t("• " + str(b).lstrip("•-* ").strip()), new_x="LMARGIN", new_y="NEXT")

    if data.get("summary"):
        section("Summary")
        para(data["summary"])
    if data.get("skills"):
        section("Skills")
        para("  •  ".join(data["skills"]))
    if data.get("experience"):
        section("Experience")
        for e in data["experience"]:
            pdf.set_font(f, "B", 10.5)
            head = " - ".join(x for x in [e.get("title"), e.get("company")] if x)
            pdf.multi_cell(w, 5.5, pdf.t(head), new_x="LMARGIN", new_y="NEXT")
            meta = "  |  ".join(x for x in [" - ".join(x for x in [e.get("start"), e.get("end")] if x), e.get("location")] if x)
            if meta:
                pdf.set_font(f, "", 9)
                pdf.set_text_color(90, 90, 90)
                pdf.multi_cell(w, 4.6, pdf.t(meta), new_x="LMARGIN", new_y="NEXT")
                pdf.set_text_color(0, 0, 0)
            bullets(e.get("bullets"))
            pdf.ln(1.5)
    if data.get("projects"):
        section("Projects")
        for p in data["projects"]:
            pdf.set_font(f, "B", 10)
            pdf.multi_cell(w, 5, pdf.t(p.get("name")), new_x="LMARGIN", new_y="NEXT")
            bullets(p.get("bullets"))
    if data.get("education"):
        section("Education")
        for e in data["education"]:
            para(", ".join(x for x in [e.get("degree"), e.get("school"), e.get("year")] if x) + (f" - {e['details']}" if e.get("details") else ""))
    if data.get("certifications"):
        section("Certifications")
        bullets(data["certifications"])
    if data.get("languages"):
        section("Languages")
        para(", ".join(data["languages"]))
    path.parent.mkdir(parents=True, exist_ok=True)
    pdf.output(str(path))
    if path.parent == config.resume_dir() and path.name != "_base.pdf":
        storage.mark_file_dirty(f"resumes/{path.name}")
    return path
