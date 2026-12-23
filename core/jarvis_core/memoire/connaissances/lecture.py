"""Lire un document : son texte, page par page (porté d'Octop, `parse.py` et `ocr.py`, adapté).

    pages(chemin) -> [(page, texte)]     page = 1, 2… pour un PDF (ou un scan lu par OCR) ; 0 pour un document sans pages

Formats : PDF (pypdf), DOCX (python-docx, tableaux et blocs inclus), TXT / MD / RST, HTML ; images PNG / JPG / WEBP et
PDF sans texte (scans) par OCR : Mistral OCR si la clé MISTRAL_API_KEY est au trousseau, sinon tesseract s'il est
installé (avec pdftoppm pour un PDF), sinon `Refus` avec la raison. Rien d'autre n'est installé ni appelé.
Un texte se lit en UTF-8, sinon en Windows-1252 (jamais d'encodage chinois, contrairement à l'original).
"""

from __future__ import annotations

import io
import logging
import os
import shutil
import subprocess
import tempfile
from html.parser import HTMLParser
from pathlib import Path
from typing import Any

logger = logging.getLogger("jarvis.connaissances")

TEXTES = frozenset({".md", ".markdown", ".txt", ".rst"})
IMAGES = frozenset({".png", ".jpg", ".jpeg", ".webp"})
FORMATS = TEXTES | IMAGES | {".pdf", ".docx", ".html", ".htm"}
_PAR_PAGE_MIN = 20  # un PDF avec moins de caractères par page en moyenne est un scan
_DOCX_REPLI = "{http://schemas.openxmlformats.org/markup-compatibility/2006}Fallback"
_DOCX_HTML = {"application/xhtml+xml", "text/html"}
_DOCX_PRINCIPAL = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
_OCR_DELAI_S = 120


class Refus(ValueError):
    """Le document ne peut pas être lu ; le message dit pourquoi (affiché tel quel)."""


def pages(chemin: Path) -> list[tuple[int, str]]:
    suffixe = chemin.suffix.lower()
    if suffixe not in FORMATS:
        raise Refus(f"format non pris ({suffixe or 'sans extension'}) : {', '.join(sorted(FORMATS))}")
    if suffixe in IMAGES:
        return ocr(chemin)
    if suffixe in TEXTES:
        return [(0, lire_texte(chemin))]
    if suffixe in (".html", ".htm"):
        return [(0, texte_html(lire_texte(chemin)))]
    if suffixe == ".docx":
        return [(0, _docx(chemin))]
    return _pdf(chemin)


def lire_texte(chemin: Path) -> str:
    brut = chemin.read_bytes()
    try:
        texte = brut.decode("utf-8-sig")
    except UnicodeDecodeError:
        texte = brut.decode("cp1252", errors="replace")
    return texte.replace("\r\n", "\n").replace("\r", "\n")


def _pdf(chemin: Path) -> list[tuple[int, str]]:
    from pypdf import PdfReader

    try:
        lu = PdfReader(str(chemin))
        sortie = [(i + 1, p.extract_text() or "") for i, p in enumerate(lu.pages)]
    except Exception as exc:
        raise Refus(f"PDF illisible ({type(exc).__name__})") from exc
    total = sum(len(t.strip()) for _, t in sortie)
    if sortie and total >= _PAR_PAGE_MIN * len(sortie):
        return sortie
    logger.info("connaissances · %s : pas de texte (scan), lecture par OCR", chemin.name)
    return ocr(chemin)


# ── DOCX (repris d'Octop : paragraphes des tableaux, blocs, révisions ; altChunk développés) ─────────────────────────
def _docx(chemin: Path) -> str:
    from docx import Document

    d = Document(str(chemin))
    return _docx_corps(d.element.body, d.part)


def _docx_corps(corps: Any, part: Any) -> str:
    from docx.oxml.ns import qn

    alt = qn("w:altChunk")
    lignes: list[str] = []
    for el in corps.iter(qn("w:p"), alt):
        if next(el.iterancestors(_DOCX_REPLI), None) is not None:
            continue
        lignes.append(_docx_alt(el, part) if el.tag == alt else el.text)
    return "\n".join(lignes)


def _docx_alt(el: Any, part: Any) -> str:
    from docx.oxml.ns import qn

    morceau = part.related_parts.get(el.get(qn("r:id")) or "")
    if morceau is None:
        return ""
    type_, brut = str(morceau.content_type), bytes(morceau.blob)
    if type_ in _DOCX_HTML:
        return texte_html(brut.decode("utf-8-sig", errors="replace"))
    if type_ == "text/plain":
        return brut.decode("utf-8-sig", errors="replace")
    if type_ == _DOCX_PRINCIPAL:
        from docx import Document

        imbrique = Document(io.BytesIO(brut))
        return _docx_corps(imbrique.element.body, imbrique.part)
    return ""


# ── HTML (repris d'Octop) ────────────────────────────────────────────────────────────────────────────────────────────
class _Html(HTMLParser):
    SAUTER = frozenset({"script", "style", "noscript", "template"})
    BLOCS = frozenset(
        [
            "p",
            "div",
            "br",
            "li",
            "tr",
            "h1",
            "h2",
            "h3",
            "h4",
            "h5",
            "h6",
            "article",
            "section",
            "header",
            "footer",
            "blockquote",
            "pre",
            "table",
            "ul",
            "ol",
        ]
    )

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.morceaux: list[str] = []
        self.saute = 0

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in self.SAUTER:
            self.saute += 1
        elif not self.saute and tag in self.BLOCS:
            self.morceaux.append("\n")

    def handle_endtag(self, tag: str) -> None:
        if tag in self.SAUTER:
            self.saute = max(0, self.saute - 1)
        elif not self.saute and tag in self.BLOCS:
            self.morceaux.append("\n")

    def handle_data(self, data: str) -> None:
        if not self.saute and data:
            self.morceaux.append(data)


def texte_html(brut: str) -> str:
    p = _Html()
    p.feed(brut)
    p.close()
    lignes = (" ".join(ligne.split()) for ligne in "".join(p.morceaux).splitlines())
    return "\n".join(ligne for ligne in lignes if ligne)


# ── OCR : Mistral (clé au trousseau), sinon tesseract installé, sinon refusé ─────────────────────────────────────────
def cle_mistral() -> str:
    from jarvis_core.socle.config import secrets

    try:
        return secrets.secret("MISTRAL_API_KEY") or ""
    except Exception as exc:  # noqa: BLE001 — trousseau verrouillé : comme sans clé
        logger.debug("connaissances · trousseau illisible (%s)", type(exc).__name__)
        return ""


def base_mistral() -> str:
    from jarvis_core.connexions.mistral import client

    return (
        os.environ.get("JARVIS_MISTRAL_API", "").strip() or client.BASE
    )  # variable technique : faux serveur des tests


def ocr(chemin: Path) -> list[tuple[int, str]]:
    if cle := cle_mistral():
        from jarvis_core.connexions.mistral import client

        try:
            return [(i + 1, t) for i, t in enumerate(client.ocr(cle, chemin, base=base_mistral()))]
        except client.MistralIndisponible as exc:
            if not shutil.which("tesseract"):
                raise Refus(f"OCR impossible : {exc}") from exc
            logger.warning("connaissances · Mistral OCR : %s ; tesseract local à la place", exc)
    if shutil.which("tesseract"):
        return _tesseract(chemin)
    raise Refus("scan ou photo : il faut la clé Mistral (Paramètres › Clés) ou tesseract installé pour le lire")


def _langues() -> str:
    try:
        r = subprocess.run(["tesseract", "--list-langs"], capture_output=True, text=True, timeout=10, check=False)
        dispo = set(r.stdout.split())
    except (OSError, subprocess.SubprocessError):
        dispo = set()
    return "+".join(x for x in ("fra", "eng") if x in dispo) or "eng"


def ocr_local(chemin: Path, premiere: int, derniere: int) -> list[tuple[int, str]]:
    """Les pages `premiere` à `derniere` d'un PDF scanné, lues par tesseract sur cette machine seulement : jamais
    Mistral (payant, et le document ne quitte pas la maison). `Refus` si tesseract ou pdftoppm manque."""
    if not shutil.which("tesseract"):
        raise Refus("tesseract n'est pas installé : pas d'OCR local")
    return _tesseract(chemin, premiere, derniere)


def _tesseract(chemin: Path, premiere: int | None = None, derniere: int | None = None) -> list[tuple[int, str]]:
    langues = _langues()

    def lire(image: Path) -> str:
        r = subprocess.run(
            ["tesseract", str(image), "-", "-l", langues],
            capture_output=True,
            text=True,
            timeout=_OCR_DELAI_S,
            check=False,
        )
        if r.returncode != 0:
            raise Refus(f"tesseract a échoué : {r.stderr.strip()[:120]}")
        return r.stdout

    if chemin.suffix.lower() != ".pdf":
        return [(1, lire(chemin))]
    if not shutil.which("pdftoppm"):
        raise Refus("PDF scanné : pdftoppm (poppler) manque pour le lire avec tesseract")
    with tempfile.TemporaryDirectory(prefix="jarvis-ocr-") as d:
        r = subprocess.run(
            ["pdftoppm", "-r", "200", "-png",
             *(["-f", str(premiere)] if premiere else []), *(["-l", str(derniere)] if derniere else []),
             str(chemin), f"{d}/p"],
            capture_output=True,
            timeout=_OCR_DELAI_S * 4,
            check=False,
        )
        if r.returncode != 0:
            raise Refus("PDF scanné illisible par pdftoppm")
        images = sorted(Path(d).glob("p-*.png"), key=lambda p: int(p.stem.rsplit("-", 1)[1]))
        return [(int(img.stem.rsplit("-", 1)[1]), lire(img)) for img in images]     # le numéro vient de pdftoppm
