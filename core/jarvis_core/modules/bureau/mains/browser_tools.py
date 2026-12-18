"""Le navigateur de Jarvis : démarches et formulaires en ligne, à la voix.

Un Chromium à lui (visible à l'écran, profil gardé dans ~/.local/share/jarvis/browser :
on s'y connecte une fois à ses sites). Jarvis lit la page sous forme de texte et
d'éléments numérotés, remplit, clique, et regarde (capture) si besoin.
Garde-fous (dans le code) :
  - jamais de mot de passe ni de carte bancaire : le propriétaire les tape ;
  - envoyer / valider / payer un formulaire : accord dit par la personne (`owner_gate`), vérifié par le Core ;
  - un enfant qui parle : pas de navigateur.
"""
from __future__ import annotations

import base64
import json
import re
from pathlib import Path
from typing import Any

from claude_agent_sdk import tool

from jarvis_core.socle.securite import owner_gate
from jarvis_core.socle.util._proc import _child, _text

PROFILE = Path.home() / ".local/share/jarvis/browser"
_state: dict[str, Any] = {"pw": None, "ctx": None, "page": None}

_SNAPSHOT_JS = r"""
() => {
  const vis = (e) => { const r = e.getBoundingClientRect(); const s = getComputedStyle(e);
    return r.width > 2 && r.height > 2 && s.visibility !== 'hidden' && s.display !== 'none'; };
  const label = (e) => (e.getAttribute('aria-label') || e.labels?.[0]?.innerText || e.placeholder || e.innerText
    || e.value || e.name || e.title || e.alt || '').trim().replace(/\s+/g, ' ').slice(0, 80);
  const out = []; let i = 0;
  for (const e of document.querySelectorAll('a[href], button, input, select, textarea, [role=button], [role=link], [role=checkbox], [role=tab]')) {
    if (!vis(e)) continue;
    e.setAttribute('data-jarvis', String(++i));
    out.push({ ref: i, tag: e.tagName.toLowerCase(), type: e.type || e.getAttribute('role') || '',
               label: label(e), value: (e.tagName === 'INPUT' && e.type !== 'password') ? (e.value || '').slice(0, 40) : '' });
    if (i >= 120) break;
  }
  const text = document.body ? document.body.innerText.replace(/\n{3,}/g, '\n\n').slice(0, 5000) : '';
  return { title: document.title, url: location.href, text, elements: out };
}
"""


async def _page():
    if _state["page"] is not None and not _state["page"].is_closed():
        return _state["page"]
    from playwright.async_api import async_playwright

    if _state["pw"] is None:
        _state["pw"] = await async_playwright().start()
    if _state["ctx"] is None:
        PROFILE.mkdir(parents=True, exist_ok=True)
        # no_viewport : la page suit la taille de la fenêtre (en Python, viewport=None
        # garde le 1280×720 par défaut de Playwright, d'où une zone grise autour).
        # chromium_sandbox : sinon Playwright ajoute --no-sandbox (et son bandeau d'alerte).
        _state["ctx"] = await _state["pw"].chromium.launch_persistent_context(
            str(PROFILE), executable_path="/usr/bin/chromium", headless=False, locale="fr-FR",
            no_viewport=True, chromium_sandbox=True,
            # Le propriétaire se connecte dans un Chromium normal (cookies chiffrés avec le trousseau du système). Le coffre
            # « basic » que Playwright impose d'office ne sait pas les lire, et les EFFACE (vérifié le 13/12).
            ignore_default_args=["--password-store=basic"],
            args=["--start-maximized", "--password-store=gnome-libsecret"])
    pages = _state["ctx"].pages
    _state["page"] = pages[0] if pages else await _state["ctx"].new_page()
    return _state["page"]


async def _snapshot(page) -> dict[str, Any]:
    await page.wait_for_load_state("domcontentloaded")
    return await page.evaluate(_SNAPSHOT_JS)


_SECRET_FIELD = re.compile(r"pass|mot de passe|mdp|cvv|cvc|cryptogramme|card|carte|iban|pin\b", re.I)
_SUBMIT = re.compile(r"envoy|valid|confirm|soumet|submit|pay|achet|commander|order|signer|inscri|terminer|finaliser|"
                     r"publi|post|partag|share", re.I)
# Fichiers qu'on peut joindre (vidéos à publier, documents de Jarvis) : jamais ailleurs.
_UPLOAD_DIRS = [Path.home() / d for d in ("Vidéos", "Videos", "Images", "Pictures", "Documents/Jarvis", "Music/Jarvis")]


@tool(
    "browser",
    "Ton navigateur (visible à l'écran) pour les démarches et formulaires en ligne. `action` : open (`url`), read "
    "(texte de la page + éléments numérotés `ref`), fill (`ref` + `value` dans un champ), select (`ref` + `value`), "
    "click (`ref`), press (`key`, ex. Enter), upload (`ref` d'un champ fichier + `path` d'une vidéo / image de "
    "~/Vidéos, ~/Images ou ~/Documents/Jarvis), look (capture d'écran de la page), back, close. Méthode : open → read → "
    "fill/click → read pour vérifier ; commente ce que tu fais. GARDE-FOUS : tu ne remplis JAMAIS un mot de passe ni "
    "une carte bancaire (demande au propriétaire de les taper lui-même dans la fenêtre) ; un bouton qui envoie, "
    "valide, signe ou paie (ou Entrée) est refusé tant que le propriétaire n'a pas dit « oui » à voix haute : demande-lui, "
    "puis rappelle avec les mêmes paramètres (le Core vérifie lui-même sa parole).",
    {"type": "object", "properties": {
        "action": {"type": "string", "enum": ["open", "read", "fill", "select", "click", "press", "upload", "look", "back", "close"]},
        "url": {"type": "string"}, "ref": {"type": "integer"}, "value": {"type": "string"}, "key": {"type": "string"},
        "path": {"type": "string"}}, "required": ["action"], "additionalProperties": False},
)
async def browser(a: dict[str, Any]) -> dict[str, Any]:
    if _child():
        return _text("c'est un enfant qui parle : le navigateur attendra papa ou maman.", error=True)
    act = a["action"]
    try:
        if act == "close":
            if _state["ctx"] is not None:
                await _state["ctx"].close()
            _state.update(ctx=None, page=None)
            return _text("navigateur fermé")
        page = await _page()
        if act == "open":
            url = str(a.get("url") or "").strip()
            if not url:
                return _text("adresse manquante", error=True)
            if not re.match(r"^[a-z]+://", url):
                url = "https://" + url
            if not re.match(r"^https?://", url):
                return _text("seules les adresses web (http, https) s'ouvrent dans le navigateur", error=True)
            await page.goto(url, wait_until="domcontentloaded", timeout=30000)
            await page.bring_to_front()
        elif act == "back":
            await page.go_back()
        elif act in ("fill", "select", "click"):
            el = page.locator(f"[data-jarvis='{int(a.get('ref') or 0)}']")
            if await el.count() == 0:
                return _text("élément introuvable : relis la page (read) pour avoir des numéros à jour", error=True)
            meta = await el.evaluate("e => ({type: e.type || '', name: e.name || '', id: e.id || '', label: (e.getAttribute('aria-label') || e.labels?.[0]?.innerText || e.placeholder || e.innerText || e.value || '').slice(0,80), autocomplete: e.autocomplete || ''})")
            if act in ("fill", "select"):
                if meta["type"] == "password" or _SECRET_FIELD.search(" ".join(str(v) for v in meta.values())):
                    return _text("champ secret (mot de passe ou paiement) : je ne le remplis pas. Demande au propriétaire de "
                                 "le taper lui-même dans la fenêtre du navigateur, puis continue.", error=True)
                if act == "fill":
                    await el.fill(str(a.get("value", "")))
                else:
                    await el.select_option(label=str(a.get("value", "")))
            else:
                if meta["type"] == "submit" or _SUBMIT.search(meta["label"]):
                    if refus := owner_gate.require("browser", "click", page.url, meta["label"], meta["id"], meta["name"],
                                                   what=f"« {meta['label'] or 'ce bouton'} » (envoie ou valide quelque chose)"):
                        return _text(refus)
                await el.click(timeout=10000)
                await page.wait_for_timeout(800)
        elif act == "upload":
            f = Path(str(a.get("path") or "")).expanduser().resolve()
            if not f.is_file() or not any(str(f).startswith(str(d.resolve())) for d in _UPLOAD_DIRS if d.exists()):
                return _text("fichier introuvable ou hors des dossiers autorisés (~/Vidéos, ~/Images, ~/Documents/Jarvis)", error=True)
            el = page.locator(f"[data-jarvis='{int(a.get('ref') or 0)}']")
            if await el.count() == 0:
                el = page.locator("input[type=file]").first           # le champ fichier est souvent caché
            await el.set_input_files(str(f))
            await page.wait_for_timeout(1500)
        elif act == "press":
            key = str(a.get("key") or "Enter")
            if key.lower() in ("enter", "return"):
                if refus := owner_gate.require("browser", "press", page.url, key.lower(), what="Entrée (peut envoyer le formulaire)"):
                    return _text(refus)
            await page.keyboard.press(key)
            await page.wait_for_timeout(800)
        if act == "look":
            png = await page.screenshot(type="jpeg", quality=70)
            return {"content": [{"type": "image", "data": base64.b64encode(png).decode(), "mimeType": "image/jpeg"}]}
        snap = await _snapshot(page)
        return _text(json.dumps(snap, ensure_ascii=False)[:9000])
    except Exception as exc:  # noqa: BLE001
        return _text(f"navigateur : {str(exc)[:300]} — essaie une autre voie (read pour rafraîchir, ou look pour voir)", error=True)


BROWSER_TOOLS = [browser]

__all__ = ["BROWSER_TOOLS"]
