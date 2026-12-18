"""Génération d'artefacts : ``new`` (nouvelle demande) et ``edit`` (version suivante).

Claude reçoit un prompt système qui impose le format (fichier unique, variables
CSS, mode sombre, responsive, SDK window.jarvis, try/catch autour de
localStorage) et rend :

    <artifact_meta>{"title": …, "description": …, "capabilities": [...]}</artifact_meta>
    <artifact_html><!doctype html>…</artifact_html>

Les capacités retenues = celles que le code utilise vraiment (détectées dans
le HTML) + celles déclarées par le modèle, filtrées sur le catalogue.
"""
from __future__ import annotations

import json
import re
from typing import Any, Awaitable, Callable

from . import store
from .capabilities import DATA_SOURCES, KNOWN
from .shell import CDNS

Complete = Callable[..., Awaitable[str]]


class GenerationError(Exception):
    pass


SYSTEM = f"""Tu écris des « artefacts » pour Jarvis, l'assistant de la maison : une page web autonome, \
ouverte dans une fenêtre dédiée sur un PC Linux (Chromium).

FORMAT DE SORTIE, strictement, sans rien avant ni après :
<artifact_meta>{{"title": "titre court", "description": "une phrase", "capabilities": ["…"]}}</artifact_meta>
<artifact_html>
<!doctype html>
…le fichier complet…
</artifact_html>

RÈGLES DU FICHIER
- Un seul fichier : HTML, CSS et JS inline. Bibliothèques uniquement depuis {", ".join(CDNS)}, \
avec une version exacte dans l'URL (ex. https://cdn.jsdelivr.net/npm/chart.js@4.4.1/dist/chart.umd.min.js). \
Polices : Google Fonts autorisé, sinon polices système.
- Couleurs et espacements en variables CSS sur :root ; mode sombre via @media (prefers-color-scheme: dark), \
fond explicite sur body.
- Responsive : utilisable de 360 px à un grand écran, pas de défilement horizontal.
- La page tourne dans un bac à sable SANS RÉSEAU : fetch, XMLHttpRequest, WebSocket, EventSource, \
formulaires envoyés, images externes (hors CDN) sont bloqués. N'en utilise pas.
- localStorage / sessionStorage peuvent lever une exception : toujours dans try/catch, et la page doit \
fonctionner sans. Pour garder des données, utilise jarvis.db.
- Langue de l'interface : français, sauf demande contraire. Accessible (labels, contrastes, focus visible).
- Données venues de jarvis.data, jarvis.ask ou jarvis.db : affiche-les avec textContent (ou en échappant), jamais telles quelles dans innerHTML. Pas de navigation : ni lien vers l'extérieur, ni location.href, ni window.open (la page perdrait ses capacités).
- Gère les états vides, le chargement et les erreurs des appels jarvis.* (try/catch, message lisible).

SDK window.jarvis (déjà présent dans la page, toutes les méthodes renvoient des Promises) :
- jarvis.db.get(collection, id) → {{id, data, created_at, updated_at}} | null
  jarvis.db.set(collection, id, data) · jarvis.db.update(collection, id, patchPartiel) · jarvis.db.delete(collection, id)
  jarvis.db.list(collection, {{limit, after}}) → {{items, next}}
  jarvis.db.query(collection, {{where: {{champ: valeur | {{"$gt"|"$gte"|"$lt"|"$lte"|"$ne"|"$in"|"$like": v}}}}, order_by: "champ"|"-champ", limit}}) → [docs]
  (collection et id : [A-Za-z0-9_-], 64 caractères max ; id de document jusqu'à 128 avec . et :)
  → capacité "db"
- jarvis.ask(prompt) → texte (un appel à Claude, côté Jarvis ; quelques secondes ; 30 par heure) → capacité "ask"
- jarvis.data(source, {{"q": …}}) → données en lecture seule :
  "ichivol" {{"q":"portfolios"}} (portefeuilles de trading VIRTUELS : compte, positions ouvertes, trades clôturés, courbe) → "data:ichivol"
  "github" {{"q":"repos"}} ou {{"q":"pulls"|"runs"|"commits","repo":"nom"}} → "data:github"
  "304notmodified" {{"q":"/chemin/public"}} → "data:304notmodified"
- jarvis.assets.upload(File) → {{id, name, mime, size, url}} · jarvis.assets.list() · jarvis.assets.url(id) → capacité "assets"
- jarvis.viewer() → {{id, name, role}} (la personne devant l'écran) → capacité "viewer"

"capabilities" : uniquement ce que la page utilise, parmi {sorted(KNOWN)}. Moins il y en a, mieux c'est.
Ne mets jamais de secret, de clé ou de mot de passe dans la page."""


def _parse(text: str) -> tuple[dict[str, Any], str]:
    m = re.search(r"<artifact_meta>\s*(\{.*?\})\s*</artifact_meta>", text, re.S)
    try:
        meta = json.loads(m.group(1)) if m else {}
    except ValueError:
        meta = {}
    h = re.search(r"<artifact_html>\s*(.*?)\s*</artifact_html>", text, re.S)
    page = h.group(1) if h else ""
    if not page:                              # repli : un bloc ```html … ```
        f = re.search(r"```html\s*(.*?)```", text, re.S)
        page = f.group(1).strip() if f else ""
    if "<html" not in page.lower() and "<!doctype" not in page.lower():
        raise GenerationError("le modèle n'a pas rendu de page HTML")
    return meta if isinstance(meta, dict) else {}, page


_SCRIPT_SRC = re.compile(r"<script[^>]*\bsrc\s*=\s*['\"]([^'\"]+)['\"]", re.I)
_DATA_LIT = re.compile(r"jarvis\.data\s*\(\s*(['\"`])([\w-]+)\1")


def detect_capabilities(page: str) -> set[str]:
    caps: set[str] = set()
    if re.search(r"jarvis\.db\b", page):
        caps.add("db")
    if re.search(r"jarvis\.ask\s*\(", page):
        caps.add("ask")
    if re.search(r"jarvis\.assets\b", page):
        caps.add("assets")
    if re.search(r"jarvis\.viewer\s*\(", page):
        caps.add("viewer")
    caps |= {f"data:{s}" for _, s in _DATA_LIT.findall(page) if s in DATA_SOURCES}
    return caps


def resolve_capabilities(declared: Any, page: str) -> list[str]:
    decl = {c for c in (declared if isinstance(declared, list) else []) if isinstance(c, str) and c in KNOWN}
    return sorted(decl | detect_capabilities(page))


def lint(page: str) -> list[str]:
    """Avertissements : ce que le CSP bloquera de toute façon, dit à l'avance."""
    warnings = []
    for src in _SCRIPT_SRC.findall(page):
        if not src.startswith(tuple(c + "/" for c in CDNS)):
            warnings.append(f"script hors CDN autorisé, il sera bloqué : {src[:120]}")
    if re.search(r"\bfetch\s*\(|XMLHttpRequest|new\s+WebSocket|EventSource", page):
        warnings.append("appel réseau dans la page : bloqué (connect-src 'none')")
    if re.search(r"localStorage|sessionStorage", page) and "catch" not in page:
        warnings.append("localStorage sans try/catch : la page plantera dans le bac à sable")
    return warnings


async def _default_complete(prompt: str, *, system: str) -> str:
    from .llm import complete, generation_model

    return await complete(prompt, system=system, model=generation_model(), timeout=600)


async def new(request: str, *, complete: Complete | None = None) -> dict[str, Any]:
    complete = complete or _default_complete
    text = await complete(f"Demande :\n{request.strip()}", system=SYSTEM)
    meta, page = _parse(text)
    caps = resolve_capabilities(meta.get("capabilities"), page)
    saved = store.create(title=str(meta.get("title") or request[:60]), description=str(meta.get("description") or ""),
                         capabilities=caps, html=page, prompt=request)
    return {"id": saved["id"], "version": saved["current"], "title": saved["title"], "capabilities": caps,
            "warnings": lint(page)}


async def edit(artifact_id: str, request: str, *, complete: Complete | None = None) -> dict[str, Any]:
    complete = complete or _default_complete
    current = store.load(artifact_id)
    if current is None:
        raise store.StoreError("artefact introuvable")
    page_now = store.html(artifact_id)
    prompt = (
        f"Voici l'artefact actuel (version {current['current']}).\n"
        f"Titre : {current.get('title')}\nDescription : {current.get('description')}\n"
        f"Capacités déclarées : {json.dumps(current.get('capabilities') or [])}\n\n"
        f"<current_html>\n{page_now}\n</current_html>\n\n"
        f"Modification demandée :\n{request.strip()}\n\n"
        "Rends le fichier COMPLET modifié, au même format (artifact_meta + artifact_html). "
        "Garde ce qui marche, les noms de collections jarvis.db existants (les données des utilisateurs y sont) "
        "et le style, sauf si la demande dit le contraire."
    )
    text = await complete(prompt, system=SYSTEM)
    meta, page = _parse(text)
    caps = resolve_capabilities(meta.get("capabilities"), page)
    saved = store.publish(artifact_id, page, capabilities=caps, prompt=request,
                          title=str(meta["title"]) if meta.get("title") else None,
                          description=str(meta["description"]) if meta.get("description") else None)
    return {"id": artifact_id, "version": saved["current"], "title": saved["title"], "capabilities": caps,
            "warnings": lint(page)}
