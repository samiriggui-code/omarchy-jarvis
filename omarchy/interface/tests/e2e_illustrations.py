#!/usr/bin/env python3
"""Les illustrations Archify dans la vue graphe, de bout en bout (harnais de e2e_vues.py : faux Core, page réelle).

  core/.venv/bin/python omarchy/interface/tests/e2e_illustrations.py [dossier out]

Le cadre affiche la page par le relais du Core en service (127.0.0.1:8767, `/diagram/<nom>`) : il faut que
`~/.local/share/jarvis/diagrams/illustration-jarvis.html` existe (python -m jarvis_core.modules.corps.interface.illustrations jarvis).
Sans elle, seule la partie « page » est vérifiée.
"""
from __future__ import annotations

import asyncio
import sys
import time
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import e2e_vues as H  # noqa: E402

check = H.check
PAGE = Path.home() / ".local/share/jarvis/diagrams/illustration-jarvis.html"
SUJETS = [{"sujet": "jarvis", "quoi": "la structure de Jarvis", "nom": "illustration-jarvis", "fait": time.time() - 120},
          {"sujet": "code", "quoi": "l'atlas du code", "nom": "illustration-code", "fait": 0}]
_MODE = lambda sujet, mode, libelle, fait, defaut=False: {  # noqa: E731 — la forme de dessin.liste()
    "mode": mode, "libelle": libelle, "nom": f"illustration-{sujet}" if defaut else f"illustration-{sujet}-{mode}", "fait": fait}
SUJETS_MODES = [
    {"sujet": "jarvis", "quoi": "la structure de Jarvis", "nom": "illustration-jarvis", "fait": time.time() - 120,
     "modes": [_MODE("jarvis", "tree", "arbre", time.time() - 120, True)]},
    {"sujet": "automatisations", "quoi": "ce qui tourne seul", "nom": "illustration-automatisations", "fait": time.time() - 60,
     "modes": [_MODE("automatisations", "tree", "arbre", time.time() - 60, True),
               _MODE("automatisations", "timeline", "chronologie", time.time() - 30),
               _MODE("automatisations", "sequence", "séquence", 0)]}]


async def scenario(page, envoyer) -> None:
    print("— la vue graphe montre le bouton et demande les sujets", flush=True)
    await page.js("[...document.querySelectorAll('button')].find(b=>b.textContent.includes('OBSERVATOIRE')).click();")
    await envoyer({"t": "media", "kind": "graphe_etat", "ouvrir": True, "noeuds": [], "liens": [], "total": 0})
    check("le bouton ILLUSTRER est là", await page.attendre("return !!document.querySelector('[data-illustrer]');", 10))
    check("…et la liste des sujets est demandée", await page.attendre("return window.__recus.includes('graphe:illustrations');"))
    await envoyer({"t": "media", "kind": "graphe_illustrations", "sujets": SUJETS})
    await page.js("document.querySelector('[data-illustrer]').click();")
    check("le menu montre les sujets", await page.attendre("return document.querySelectorAll('[data-sujet]').length===2;"))
    check("un sujet jamais dessiné n'a pas de VOIR", await page.js(
        "return ![...document.querySelector('[data-sujet=\"code\"]').querySelectorAll('button')].some(b=>b.textContent==='VOIR');"))

    print("— dessiner envoie l'ordre au Core, la réponse ouvre l'illustration", flush=True)
    await page.js("[...document.querySelector('[data-sujet=\"code\"]').querySelectorAll('button')].pop().click();")
    check("« graphe:illustrer code » part au Core", await page.attendre("return window.__recus.includes('graphe:illustrer code');"))
    check("le sujet dit « je dessine… »", await page.attendre("return document.querySelector('[data-sujet=\"code\"]').innerText.includes('je dessine');"))
    await envoyer({"t": "media", "kind": "graphe_illustration", "nom": "", "titre": "", "erreur": "Archify n'est pas installé"})
    check("une erreur se lit dans le menu", await page.attendre("return document.querySelector('[data-illustrations]').innerText.includes('pas installé');"))

    await envoyer({"t": "media", "kind": "graphe_illustration", "nom": "illustration-jarvis", "titre": "Jarvis"})
    check("l'illustration s'ouvre en plein écran", await page.attendre("return !!document.querySelector('[data-illustration=\"illustration-jarvis\"]');"))
    check("le cadre pointe le relais, en bac à sable", await page.js(
        "const f=document.querySelector('[data-illustration] iframe');"
        "return f.src.endsWith('/diagram/illustration-jarvis') && f.getAttribute('sandbox')==='allow-scripts allow-downloads';"))
    if PAGE.is_file():
        await asyncio.sleep(4)
        await page.image("illustration-jarvis")
        src = await page.js("return document.querySelector('[data-illustration] iframe').src;")
        lu = await asyncio.to_thread(lambda: urllib.request.urlopen(urllib.request.Request(src, headers={"Sec-Fetch-Site": "same-site"}), timeout=10).read(4000))
        check("le relais sert la page Archify", b"<svg" in lu or b"archify" in lu.lower(), lu[:80])
    await page.js("[...document.querySelectorAll('[data-illustration] button')].find(b=>b.textContent.includes('REDESSINER')).click();")
    check("REDESSINER redemande le sujet", await page.attendre("return window.__recus.filter(m=>m==='graphe:illustrer jarvis').length===1;"))
    await page.js("[...document.querySelectorAll('[data-illustration] button')].find(b=>b.textContent.includes('GRAPHE')).click();")
    check("✕ GRAPHE referme l'illustration", await page.attendre("return !document.querySelector('[data-illustration]');"))

    print("— demandée à la voix, l'illustration ouvre la vue graphe depuis Jarvis", flush=True)
    await page.js("[...document.querySelectorAll('button')].find(b=>b.textContent.includes('JARVIS')).click();")
    check("retour à Jarvis", await page.attendre("return !document.querySelector('[data-vue-graphe]');"))
    await envoyer({"t": "media", "kind": "graphe_illustration", "nom": "illustration-jarvis", "titre": "Jarvis"})
    check("la vue graphe s'ouvre sur l'illustration", await page.attendre("return !!document.querySelector('[data-illustration=\"illustration-jarvis\"]');", 10))
    await page.cdp("Input.dispatchKeyEvent", type="keyDown", key="Escape", code="Escape", windowsVirtualKeyCode=27)
    check("Échap la referme", await page.attendre("return !document.querySelector('[data-illustration]');"))

    print("— sujet × mode : le menu ne propose que les modes que le fournisseur sait remplir", flush=True)
    await envoyer({"t": "media", "kind": "graphe_illustrations", "sujets": SUJETS_MODES})
    if not await page.js("return !!document.querySelector('[data-illustrations]');"):
        await page.js("document.querySelector('[data-illustrer]').click();")
    check("le menu montre les sujets avec leurs modes", await page.attendre("return document.querySelectorAll('[data-sujet]').length===2;"))
    check("un sujet à un seul mode n'affiche pas de choix", await page.js(
        "return !document.querySelector('[data-sujet=\"jarvis\"] [data-modes]');"))
    check("un sujet à plusieurs modes affiche exactement les siens", await page.js(
        "return [...document.querySelectorAll('[data-sujet=\"automatisations\"] [data-mode]')].map(b=>b.dataset.mode).join()==='tree,timeline,sequence';"))
    check("le premier mode est choisi d'abord", await page.js(
        "return document.querySelector('[data-sujet=\"automatisations\"] [data-mode=\"tree\"]').getAttribute('aria-pressed')==='true';"))
    await page.js("document.querySelector('[data-sujet=\"automatisations\"] [data-mode=\"sequence\"]').click();")
    check("choisir un mode jamais dessiné : DESSINER, sans VOIR", await page.attendre(
        "const b=[...document.querySelector('[data-sujet=\"automatisations\"]').querySelectorAll(':scope > button')].map(b=>b.textContent);"
        "return b.join()==='DESSINER';"))
    await page.js("[...document.querySelector('[data-sujet=\"automatisations\"]').querySelectorAll(':scope > button')].pop().click();")
    check("« graphe:illustrer automatisations sequence » part au Core", await page.attendre(
        "return window.__recus.includes('graphe:illustrer automatisations sequence');"))
    await envoyer({"t": "media", "kind": "graphe_illustration", "nom": "illustration-automatisations-sequence", "titre": "Mission"})
    check("la page du mode s'ouvre", await page.attendre(
        "return !!document.querySelector('[data-illustration=\"illustration-automatisations-sequence\"]');"))
    await page.js("[...document.querySelectorAll('[data-illustration] button')].find(b=>b.textContent.includes('REDESSINER')).click();")
    check("REDESSINER redemande le même mode", await page.attendre(
        "return window.__recus.filter(m=>m==='graphe:illustrer automatisations sequence').length===2;"))
    # la réponse du Core au redessin (elle libère les boutons), puis retour au graphe
    await envoyer({"t": "media", "kind": "graphe_illustration", "nom": "illustration-automatisations-sequence", "titre": "Mission"})
    await page.js("[...document.querySelectorAll('[data-illustration] button')].find(b=>b.textContent.includes('GRAPHE')).click();")
    await page.js("document.querySelector('[data-illustrer]').click();")
    await page.attendre("return !!document.querySelector('[data-sujet=\"automatisations\"]');")
    await page.js("document.querySelector('[data-sujet=\"automatisations\"] [data-mode=\"timeline\"]').click();")
    await page.js("[...document.querySelector('[data-sujet=\"automatisations\"]').querySelectorAll(':scope > button')].find(b=>b.textContent==='VOIR').click();")
    check("VOIR ouvre la page du mode choisi", await page.attendre(
        "return !!document.querySelector('[data-illustration=\"illustration-automatisations-timeline\"]');"))
    await page.js("[...document.querySelectorAll('[data-illustration] button')].find(b=>b.textContent.includes('GRAPHE')).click();")
    await page.js("document.querySelector('[data-illustrer]').click();")
    await page.attendre("return !!document.querySelector('[data-sujet=\"automatisations\"]');")
    await page.js("document.querySelector('[data-sujet=\"automatisations\"] [data-mode=\"tree\"]').click();")
    await page.js("[...document.querySelector('[data-sujet=\"automatisations\"]').querySelectorAll(':scope > button')].pop().click();")
    check("le mode par défaut part sans mode (l'ordre d'avant)", await page.attendre(
        "return window.__recus.includes('graphe:illustrer automatisations');"))
    await page.image("illustrations-modes")


if __name__ == "__main__":
    sys.exit(asyncio.run(H.main(scenario)))
