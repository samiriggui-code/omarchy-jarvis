"""Bibliothèque de composants de l'interface : Jarvis compose lui-même son écran.

Les outils dédiés gardent leurs scènes (météo, marchés, Plex…). Pour tout le reste — un résultat de
recherche, un comparatif, la sortie d'une commande, une vidéo ou un son du disque, une page web —
l'outil `display` assemble des fenêtres à partir de composants : texte, liste, tableau, chiffres clés,
graphique, code, terminal, image, vidéo, son, page web, sources, diagramme.

Fichiers locaux (vidéo, son, image) : seuls ceux que Jarvis désigne sont servis par le relais de
l'interface, sous un jeton aléatoire, et seulement depuis les dossiers personnels prévus.
"""
from __future__ import annotations

import mimetypes
import secrets
from pathlib import Path
from typing import Any

from claude_agent_sdk import tool

from jarvis_core.socle.util._proc import _text

_ROOTS = [Path.home() / d for d in ("Videos", "Music", "Pictures", "Downloads", "Projects", "Documents", ".cache/jarvis",
                                    ".local/share/jarvis")]
_MEDIA: dict[str, Path] = {}          # jeton → fichier (servi par le relais : /media/<jeton>)

TYPES = ["text", "list", "table", "stats", "chart", "code", "terminal", "image", "video", "audio", "web", "app", "links",
         "diagram", "tree", "files", "gauge", "progress", "timeline", "kv", "heatmap", "player", "actus"]
_SKIP = {".git", "node_modules", ".venv", "__pycache__", ".next", "dist", "build", ".cache", ".mypy_cache", ".pytest_cache"}


def _tree(root: Path, depth: int, budget: list[int]) -> dict[str, Any]:
    """Arborescence d'un dossier (profondeur et nombre d'entrées bornés ; dossiers lourds sautés)."""
    node: dict[str, Any] = {"name": root.name or str(root), "dir": True, "children": []}
    try:
        entries = sorted(root.iterdir(), key=lambda e: (not e.is_dir(), e.name.lower()))
    except OSError:
        return node
    for e in entries:
        if budget[0] <= 0:
            node["children"].append({"name": "…", "dir": False})
            break
        if e.name.startswith(".") and e.name not in (".github", ".env.example") or e.name in _SKIP:
            continue
        budget[0] -= 1
        if e.is_dir():
            node["children"].append(_tree(e, depth - 1, budget) if depth > 1 else {"name": e.name, "dir": True, "folded": True})
        else:
            node["children"].append({"name": e.name, "dir": False})
    return node


def _files(root: Path) -> list[dict[str, Any]]:
    import time

    out = []
    for e in sorted(root.iterdir(), key=lambda e: e.stat().st_mtime, reverse=True)[:60]:
        try:
            st = e.stat()
        except OSError:
            continue
        out.append({"name": e.name, "dir": e.is_dir(), "size": st.st_size if e.is_file() else None,
                    "date": time.strftime("%d/%m %H:%M", time.localtime(st.st_mtime))})
    return out


def media_path(token: str) -> Path | None:
    return _MEDIA.get(token)


def _local(src: str, roots: list[Path] | None = None) -> str | None:
    """Fichier du disque → adresse servie par le relais ; None si hors des dossiers permis ou introuvable."""
    p = Path(src).expanduser()
    try:
        p = p.resolve(strict=True)
    except OSError:
        return None
    if not p.is_file() or not any(p.is_relative_to(r) for r in (roots or _ROOTS)):
        return None
    token = secrets.token_urlsafe(12)
    _MEDIA[token] = p
    if len(_MEDIA) > 200:                      # on oublie les plus anciens
        for k in list(_MEDIA)[:50]:
            _MEDIA.pop(k, None)
    return f"http://127.0.0.1:8767/media/{token}{p.suffix.lower()}"


def _prepare(panel: dict[str, Any]) -> dict[str, Any] | str:
    t = str(panel.get("type") or "")
    if t not in TYPES:
        return f"type inconnu « {t} »"
    out = dict(panel)
    if t in ("image", "video", "audio"):
        src = str(panel.get("src") or "")
        if not src:
            return f"{t} sans src"
        if not src.startswith(("http://", "https://")):
            url = _local(src)
            if url is None:
                return f"fichier introuvable ou hors des dossiers permis : {src}"
            out["src"] = url
            out["mime"] = mimetypes.guess_type(src)[0] or ""
    if t in ("web", "app") and not str(panel.get("src") or "").startswith(("http://", "https://")):
        return f"{t} : src doit être une adresse http(s) (une appli web, un outil local comme http://localhost:3000)"
    if t in ("tree", "files"):
        root = Path(str(panel.get("path") or "~")).expanduser()
        try:
            root = root.resolve(strict=True)
        except OSError:
            return f"dossier introuvable : {panel.get('path')}"
        if not root.is_dir() or not (root == Path.home() or any(root.is_relative_to(r) for r in _ROOTS)):
            return f"dossier hors de ton espace : {root}"
        out["path"] = str(root).replace(str(Path.home()), "~", 1)
        if t == "tree":
            out["tree"] = _tree(root, max(1, min(int(panel.get("depth") or 3), 5)), [250])
        else:
            out["files"] = _files(root)
    return out


def _demo() -> list[dict[str, Any]]:
    """Vitrine de la bibliothèque : un exemple de chaque famille de composants."""
    return [
        {"type": "chart", "title": "Graphique", "subtitle": "courbes", "zone": "L", "kind": "area",
         "labels": ["lun", "mar", "mer", "jeu", "ven", "sam", "dim"],
         "series": [{"name": "Processeur", "values": [22, 35, 28, 51, 44, 30, 26]}, {"name": "Mémoire", "values": [40, 42, 45, 47, 46, 44, 41]}]},
        {"type": "chart", "title": "Répartition", "subtitle": "anneau", "zone": "R", "kind": "donut",
         "labels": ["Vidéos", "Projets", "Musique", "Autres"], "series": [{"name": "Go", "values": [38, 22, 9, 14]}]},
        {"type": "gauge", "title": "Jauge", "zone": "B", "value": 67, "max": 100, "unit": "%", "label": "disque"},
        {"type": "progress", "title": "Progression", "zone": "B", "items": [
            {"label": "Mission Dev", "value": 80}, {"label": "Brief", "value": 100}, {"label": "Reconnaissance vocale", "value": 15}]},
        {"type": "timeline", "title": "Frise", "zone": "L", "items": [
            {"date": "matin", "title": "Brief filmé"}, {"date": "après-midi", "title": "Mission Dev · mission-maison"},
            {"date": "soir", "title": "Composants de l'interface"}]},
        {"type": "list", "title": "Tout ce que je sais afficher", "zone": "R", "items": [
            "texte · liste · tableau · fiche", "graphiques : courbes, aires, barres, empilé, camembert, anneau, nuage",
            "jauge · progression · chiffres clés · carte de chaleur · frise", "terminal · code · arborescence · fichiers",
            "image · vidéo · son · lecteur avec liste", "page web · appli · sources · diagramme"]},
    ]


@tool(
    "display",
    "Ton écran à composer : affiche dans l'interface ce qu'aucun outil dédié ne montre — résultat de recherche, "
    "comparatif, sortie de commande, explication, vidéo / son / image du disque ou du web, page web. "
    "panels = 1 à 6 fenêtres, chacune {type, title, subtitle?, zone? (L à gauche de l orbe, R à droite, B en dessous — jamais au-dessus ; sinon "
    "réparties seules), color? (#hex)} + ses données selon le type :\n"
    "text {text (paragraphes, **gras**, listes « - »)} · list {items: [str | {label, done?}]} · "
    "table {columns: [str], rows: [[...]]} · stats {items: [{label, value, unit?, delta?}]} · "
    "chart {kind: line|area|bar|stacked|pie|donut|scatter, labels: [str], series: [{name, values: [nombres]}]} "
    "(pie/donut : une série, une part par label ; scatter : values = [[x, y], …]) · "
    "gauge {value, max?, unit?, label?} (jauge) · progress {items: [{label, value, max?}]} (barres de progression) · "
    "timeline {items: [{date, title, text?}]} (frise) · kv {items: [{key, value}]} (fiche) · "
    "heatmap {rows: [str], columns: [str], values: [[nombres]]} (carte de chaleur) · code {code, lang?} · "
    "terminal {lines: [str]} · image {src} · video {src} · audio {src} (src = chemin du disque dans "
    "~/Videos, ~/Music, ~/Pictures, ~/Downloads, ~/Projects, ~/Documents, ou adresse http(s) ; YouTube accepté) · "
    "web {src: url} · app {src: url d'une appli web ou d'un outil local, ex. le front d'un projet} · "
    "tree {path, depth? (1-5, défaut 3)} (arborescence d'un dossier / d'un projet) · "
    "files {path} (contenu d'un dossier : noms, tailles, dates) · links {items: [{title, url, snippet?}]} (tes sources) · diagram {name} (diagramme Archify). "
    "mode = replace (nouvelle scène, défaut) ou add (ajoute à la scène en cours). title = titre de la scène. "
    "Commente ensuite en une ou deux phrases ; ne lis pas le contenu des fenêtres. "
    "demo à true (sans panels) = montrer ta bibliothèque de composants (« affiche tes composants », « montre ce que "
    "tu sais afficher »).",
    {"type": "object", "properties": {
        "title": {"type": "string"}, "subtitle": {"type": "string"},
        "mode": {"type": "string", "enum": ["replace", "add"]}, "demo": {"type": "boolean"},
        "panels": {"type": "array", "minItems": 1, "maxItems": 6, "items": {"type": "object"}}},
     "additionalProperties": False},
)
async def display(a: dict[str, Any]) -> dict[str, Any]:
    from jarvis_core.socle.util import ui_hook

    if a.get("demo") and not a.get("panels"):
        a = {**a, "title": a.get("title") or "Ma bibliothèque de composants", "panels": _demo()}
    panels, errors = [], []
    for i, p in enumerate(a.get("panels") or []):
        r = _prepare(p if isinstance(p, dict) else {})
        if isinstance(r, str):
            errors.append(f"fenêtre {i + 1} : {r}")
        else:
            panels.append(r)
    if not panels:
        return _text("rien à afficher : " + " ; ".join(errors), error=True)
    if ui_hook.emit is not None:
        ui_hook.emit({"t": "ui_cmd", "cmd": "open"})
    ui_hook.show("display", title=str(a.get("title") or ""), subtitle=str(a.get("subtitle") or ""),
                 mode=str(a.get("mode") or "replace"), panels=panels)
    msg = f"{len(panels)} fenêtre(s) affichée(s)"
    return _text(msg + (" ; ignorées : " + " ; ".join(errors) if errors else ""))


DISPLAY_TOOLS = [display]

__all__ = ["DISPLAY_TOOLS", "media_path"]
