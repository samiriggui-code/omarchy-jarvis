"""Le bureau à la voix : courriers et documents (Word / PDF), tableaux (Excel).

Jarvis rédige, ici on met en page proprement :
  - document : lettre (expéditeur, destinataire, lieu et date, objet, corps,
    formule, signature) ou document libre (titre + paragraphes) → .docx, et .pdf
    via LibreOffice ; rangé dans ~/Documents/Jarvis ;
  - spreadsheet : tableau Excel (en-têtes stylés, colonnes ajustées, total) →
    ~/Documents/Jarvis/Tableaux ; on peut y ajouter des lignes et le relire ;
  - diaporama (2/11, repris de Cindy `cindy-docs/make_pptx.ts`) : présentation PowerPoint (.pptx) — titre, puis des
    diapos avec titre, points et image facultative du disque → ~/Documents/Jarvis ; ouverte par `appli` (Impress).
L'interface montre un aperçu ; LibreOffice l'ouvre si on le demande.
"""
from __future__ import annotations

import asyncio
import json
import re
from datetime import datetime
from pathlib import Path
from typing import Any

from claude_agent_sdk import tool

from jarvis_core.socle.util._proc import _run, _spawn, _text

DOCS = Path.home() / "Documents" / "Jarvis"
SHEETS = DOCS / "Tableaux"


def _slug(s: str) -> str:
    s = re.sub(r"[^\w\s-]", "", s, flags=re.UNICODE).strip()
    return re.sub(r"\s+", "-", s)[:60] or datetime.now().strftime("document-%Y%m%d-%H%M")


async def _to_pdf(path: Path) -> Path | None:
    code, _ = await _run("soffice", "--headless", "--convert-to", "pdf", "--outdir", str(path.parent), str(path), timeout=90)
    pdf = path.with_suffix(".pdf")
    return pdf if code == 0 and pdf.exists() else None


def _build_docx(a: dict[str, Any], path: Path) -> None:
    from docx import Document
    from docx.enum.text import WD_ALIGN_PARAGRAPH
    from docx.shared import Cm, Pt

    d = Document()
    for s in d.sections:
        s.left_margin = s.right_margin = Cm(2.5)
        s.top_margin = s.bottom_margin = Cm(2.2)
    st = d.styles["Normal"]
    st.font.name, st.font.size = "Liberation Sans", Pt(11)

    def para(text: str, align=None, bold=False, space=6):
        p = d.add_paragraph()
        r = p.add_run(text)
        r.bold = bold
        if align is not None:
            p.alignment = align
        p.paragraph_format.space_after = Pt(space)
        return p

    if a.get("kind") == "lettre":
        for line in a.get("sender") or []:
            para(line, space=0)
        d.add_paragraph()
        for line in a.get("recipient") or []:
            para(line, align=WD_ALIGN_PARAGRAPH.RIGHT, space=0)
        d.add_paragraph()
        para(a.get("place_date") or datetime.now().strftime("Le %d/%m/%Y"), align=WD_ALIGN_PARAGRAPH.RIGHT)
        if a.get("subject"):
            para(f"Objet : {a['subject']}", bold=True, space=12)
    elif a.get("title"):
        h = d.add_heading(a["title"], level=1)
        h.alignment = WD_ALIGN_PARAGRAPH.CENTER
    for block in re.split(r"\n\s*\n", str(a.get("body") or "").strip()):
        if block.strip():
            p = para(block.strip(), space=10)
            p.alignment = WD_ALIGN_PARAGRAPH.JUSTIFY
    if a.get("closing"):
        para(a["closing"], space=18)
    if a.get("signature"):
        para(a["signature"], align=WD_ALIGN_PARAGRAPH.RIGHT)
    d.save(str(path))


@tool(
    "document",
    "Rédige et met en page un document Word (et PDF) : courrier, lettre administrative, attestation, réclamation, "
    "note, compte rendu. `kind` = lettre (avec sender = lignes de l'expéditeur, recipient = lignes du destinataire, "
    "place_date, subject = objet, closing = formule de politesse, signature) ou document (title). `body` = le texte, "
    "paragraphes séparés par une ligne vide — c'est TOI qui le rédiges, au bon ton. `pdf` true pour le PDF aussi, "
    "`open` true pour l'ouvrir dans LibreOffice. Si l'adresse de l'expéditeur manque, demande-la (ou le champ "
    "adresse du foyer). Annonce ce que tu prépares pendant que tu le fais.",
    {"type": "object", "properties": {
        "kind": {"type": "string", "enum": ["lettre", "document"]}, "title": {"type": "string"},
        "sender": {"type": "array", "items": {"type": "string"}}, "recipient": {"type": "array", "items": {"type": "string"}},
        "place_date": {"type": "string"}, "subject": {"type": "string"}, "body": {"type": "string"},
        "closing": {"type": "string"}, "signature": {"type": "string"}, "pdf": {"type": "boolean"}, "open": {"type": "boolean"}},
     "required": ["kind", "body"], "additionalProperties": False},
)
async def document(a: dict[str, Any]) -> dict[str, Any]:
    from jarvis_core.socle.util import ui_hook

    DOCS.mkdir(parents=True, exist_ok=True)
    name = _slug(a.get("subject") or a.get("title") or "courrier")
    path = DOCS / f"{datetime.now():%Y-%m-%d}-{name}.docx"
    await asyncio.to_thread(_build_docx, a, path)
    pdf = await _to_pdf(path) if a.get("pdf") else None
    ui_hook.show("document", title=a.get("subject") or a.get("title") or "Document", doc_kind=a.get("kind"),
                 sender=a.get("sender") or [], recipient=a.get("recipient") or [], place_date=a.get("place_date") or "",
                 body=str(a.get("body") or ""), closing=a.get("closing") or "", signature=a.get("signature") or "",
                 path=str(path).replace(str(Path.home()), "~"), pdf=bool(pdf))
    if a.get("open"):
        _spawn("libreoffice", "--writer", str(path))
    return _text(json.dumps({"word": str(path), "pdf": str(pdf) if pdf else None}, ensure_ascii=False))


def _write_sheet(path: Path, sheet: str, columns: list[str], rows: list[list[Any]], total: bool, append: bool) -> dict[str, Any]:
    from openpyxl import Workbook, load_workbook
    from openpyxl.styles import Alignment, Font, PatternFill
    from openpyxl.utils import get_column_letter

    if append and path.exists():
        wb = load_workbook(path)
        ws = wb[sheet] if sheet in wb.sheetnames else wb.active
        if ws.max_row > 1 and str(ws.cell(ws.max_row, 1).value or "").upper() == "TOTAL":
            ws.delete_rows(ws.max_row)
            total = True
        columns = [c.value for c in ws[1]]
    else:
        wb = Workbook()
        ws = wb.active
        ws.title = sheet[:31] or "Feuille1"
        ws.append(columns)
        for c in ws[1]:
            c.font = Font(bold=True, color="FFFFFF")
            c.fill = PatternFill("solid", fgColor="3861F2")
            c.alignment = Alignment(horizontal="center")
        ws.freeze_panes = "A2"
    for r in rows:
        ws.append([_num(v) for v in r])
    if total and ws.max_row > 1:
        n = ws.max_row
        tot = ["TOTAL"]
        for ci in range(2, len(columns) + 1):
            vals = [ws.cell(i, ci).value for i in range(2, n + 1)]
            tot.append(f"=SUM({get_column_letter(ci)}2:{get_column_letter(ci)}{n})" if any(isinstance(v, (int, float)) for v in vals) else "")
        ws.append(tot)
        for c in ws[ws.max_row]:
            c.font = Font(bold=True)
    for ci in range(1, len(columns) + 1):
        width = max(len(str(ws.cell(i, ci).value or "")) for i in range(1, ws.max_row + 1))
        ws.column_dimensions[get_column_letter(ci)].width = min(max(10, width + 2), 50)
    wb.save(path)
    return _read_sheet(path)


def _num(v: Any) -> Any:
    if isinstance(v, str):
        t = v.replace("€", "").replace(" ", "").replace(" ", "").replace(",", ".")
        try:
            return float(t) if "." in t else int(t)
        except ValueError:
            return v
    return v


def _read_sheet(path: Path) -> dict[str, Any]:
    from openpyxl import load_workbook

    wb = load_workbook(path, data_only=False)
    ws = wb.active
    rows = [[c.value for c in r] for r in ws.iter_rows()]
    return {"fichier": str(path), "feuille": ws.title, "colonnes": rows[0] if rows else [], "lignes": rows[1:200]}


@tool(
    "spreadsheet",
    "Tableaux Excel : `action` create (nouveau tableau `name`, `columns`, `rows`, `total` true pour une ligne de "
    "total), add (ajouter des `rows` à un tableau existant `name` — ex. une dépense), read (relire `name` pour "
    "répondre à une question : « combien j'ai dépensé en courses ? »), list (tableaux existants), open (l'ouvrir "
    "dans LibreOffice). Rangés dans ~/Documents/Jarvis/Tableaux. Les montants peuvent être écrits « 12,50 € ».",
    {"type": "object", "properties": {
        "action": {"type": "string", "enum": ["create", "add", "read", "list", "open"]}, "name": {"type": "string"},
        "sheet": {"type": "string"}, "columns": {"type": "array", "items": {"type": "string"}},
        "rows": {"type": "array", "items": {"type": "array", "items": {}}}, "total": {"type": "boolean"}},
     "required": ["action"], "additionalProperties": False},
)
async def spreadsheet(a: dict[str, Any]) -> dict[str, Any]:
    from jarvis_core.socle.util import ui_hook

    SHEETS.mkdir(parents=True, exist_ok=True)
    act = a["action"]
    if act == "list":
        return _text(", ".join(p.stem for p in sorted(SHEETS.glob("*.xlsx"))) or "aucun tableau")
    name = _slug(str(a.get("name") or ""))
    path = SHEETS / f"{name}.xlsx"
    if act == "create":
        if not a.get("columns"):
            return _text("il faut les colonnes", error=True)
        data = await asyncio.to_thread(_write_sheet, path, str(a.get("sheet") or name), list(a["columns"]),
                                       list(a.get("rows") or []), bool(a.get("total")), False)
    elif act == "add":
        if not path.exists():
            return _text(f"pas de tableau « {name} » : crée-le d'abord", error=True)
        data = await asyncio.to_thread(_write_sheet, path, str(a.get("sheet") or ""), [], list(a.get("rows") or []), False, True)
    elif act in ("read", "open"):
        if not path.exists():
            return _text(f"pas de tableau « {name} » (tableaux : {', '.join(p.stem for p in SHEETS.glob('*.xlsx'))})", error=True)
        if act == "open":
            _spawn("libreoffice", "--calc", str(path))
        data = await asyncio.to_thread(_read_sheet, path)
    else:
        return _text("action inconnue", error=True)
    ui_hook.show("sheet", title=name, columns=data["colonnes"], rows=[[("" if v is None else v) for v in r] for r in data["lignes"][:40]],
                 path=str(path).replace(str(Path.home()), "~"))
    return _text(json.dumps(data, ensure_ascii=False, default=str)[:7000])


DIAPOS_MAX = 40
POINTS_MAX = 12
IMAGES_PERMISES = ("Pictures", "Downloads", "Documents", "Projects")
IMAGES_EXT = (".png", ".jpg", ".jpeg", ".gif", ".bmp")


def image_permise(chemin: str) -> tuple[Path | None, str]:
    """(image résolue, refus) : un fichier image sous ~/Pictures, ~/Downloads, ~/Documents ou ~/Projects, 20 Mo au plus."""
    try:
        p = Path(str(chemin or "").strip()).expanduser().resolve(strict=True)
    except (OSError, RuntimeError):
        return None, f"image introuvable : {chemin}"
    racines = [(Path.home() / r).resolve() for r in IMAGES_PERMISES]
    if not p.is_file() or not any(p.is_relative_to(r) for r in racines):
        return None, f"image hors des dossiers permis (~/{', ~/'.join(IMAGES_PERMISES)}) : {chemin}"
    if p.suffix.lower() not in IMAGES_EXT or any(part.startswith(".") for part in p.parts[len(Path.home().parts):]):
        return None, f"pas une image permise (png, jpg, gif, bmp ; pas dans un dossier caché) : {chemin}"
    if p.stat().st_size > 20 * 1024 * 1024:
        return None, f"image trop grosse (20 Mo au plus) : {chemin}"
    return p, ""


def _build_pptx(titre: str, sous_titre: str, diapos: list[dict[str, Any]], images: dict[int, Path], path: Path) -> int:
    from pptx import Presentation
    from pptx.util import Emu, Inches, Pt

    prs = Presentation()
    prs.slide_width, prs.slide_height = Inches(13.333), Inches(7.5)
    s = prs.slides.add_slide(prs.slide_layouts[0])
    for ph in s.placeholders:                           # le modèle par défaut est en 4:3 : on élargit au 16:9
        ph.left, ph.width = Inches(1), Inches(11.333)
    s.shapes.title.text = titre
    if len(s.placeholders) > 1:
        s.placeholders[1].text = sous_titre
    for i, d in enumerate(diapos):
        s = prs.slides.add_slide(prs.slide_layouts[1])
        s.shapes.title.left, s.shapes.title.width = Inches(0.6), Inches(12.1)
        s.shapes.title.text = str(d.get("title") or "")[:120]
        corps = s.placeholders[1]
        corps.left, corps.top, corps.height = Inches(0.6), Inches(1.6), Inches(5.4)
        corps.width = Inches(6.6) if i in images else Inches(12.1)
        tf = corps.text_frame
        points = [str(p)[:300] for p in (d.get("points") or [])[:POINTS_MAX]]
        for j, texte in enumerate(points or [""]):
            par = tf.paragraphs[0] if j == 0 else tf.add_paragraph()
            par.text = texte
            par.font.size = Pt(24 if len(points) <= 5 else 18)
        if i in images:
            from PIL import Image

            with Image.open(images[i]) as im:
                larg, haut = im.size
            boite_l, boite_h = Inches(5.4), Inches(5.4)
            echelle = min(boite_l / larg, boite_h / haut)
            l, h = Emu(int(larg * echelle)), Emu(int(haut * echelle))
            s.shapes.add_picture(str(images[i]), Inches(7.4) + (boite_l - l) // 2, Inches(1.6) + (boite_h - h) // 2, l, h)
        if d.get("notes"):
            s.notes_slide.notes_text_frame.text = str(d["notes"])[:2000]
    prs.save(str(path))
    return len(prs.slides)


@tool(
    "diaporama",
    "Crée une présentation PowerPoint (.pptx), rangée dans ~/Documents/Jarvis : `title` (la diapo de titre, `subtitle` "
    "facultatif), puis `slides` = les diapos, chacune {title, points (des phrases courtes, 12 au plus), image "
    "(facultative : chemin d'une image sous ~/Pictures, ~/Downloads, ~/Documents ou ~/Projects), notes (facultatives : "
    "notes de l'orateur)} ; 40 diapos au plus. C'est TOI qui rédiges le contenu. `open` true pour l'ouvrir ensuite dans "
    "LibreOffice Impress, posé dans l'interface (comme l'outil appli). Pour un courrier : document ; un tableau : "
    "spreadsheet ; relire une présentation existante : appli. Annonce ce que tu prépares pendant que tu le fais.",
    {"type": "object", "properties": {
        "title": {"type": "string"}, "subtitle": {"type": "string"},
        "slides": {"type": "array", "minItems": 1, "maxItems": DIAPOS_MAX, "items": {
            "type": "object", "properties": {
                "title": {"type": "string"}, "points": {"type": "array", "items": {"type": "string"}, "maxItems": POINTS_MAX},
                "image": {"type": "string"}, "notes": {"type": "string"}},
            "required": ["title"], "additionalProperties": False}},
        "open": {"type": "boolean"}},
     "required": ["title", "slides"], "additionalProperties": False},
)
async def diaporama(a: dict[str, Any]) -> dict[str, Any]:
    from jarvis_core.socle.util import ui_hook

    titre = str(a.get("title") or "").strip()[:120]
    diapos = [d for d in (a.get("slides") or []) if isinstance(d, dict)][:DIAPOS_MAX]
    if not titre or not diapos:
        return _text("il faut un titre et au moins une diapo", error=True)
    images: dict[int, Path] = {}
    for i, d in enumerate(diapos):
        if d.get("image"):
            p, refus = image_permise(str(d["image"]))
            if p is None:
                return _text(f"diapo {i + 1} : {refus}", error=True)
            images[i] = p
    DOCS.mkdir(parents=True, exist_ok=True)
    path = DOCS / f"{datetime.now():%Y-%m-%d}-{_slug(titre)}.pptx"
    try:
        n = await asyncio.to_thread(_build_pptx, titre, str(a.get("subtitle") or "")[:200], diapos, images, path)
    except Exception as exc:  # noqa: BLE001 — une image abîmée, un disque plein
        return _text(f"présentation impossible : {type(exc).__name__}", error=True)
    ui_hook.show("display", title=titre, subtitle=str(path).replace(str(Path.home()), "~"), mode="replace",
                 panels=[{"type": "list", "title": f"{n} diapositives",
                          "items": [titre, *(str(d.get("title") or "") for d in diapos)]}])
    msg = json.dumps({"pptx": str(path), "diapositives": n}, ensure_ascii=False)
    if a.get("open"):
        from jarvis_core.modules.bureau.omarchy.applis_tools import _ouvrir

        r = await _ouvrir("impress", str(path), True)
        msg += " · " + r["content"][0]["text"]
    return _text(msg)


OFFICE_TOOLS = [document, spreadsheet, diaporama]

__all__ = ["OFFICE_TOOLS"]
