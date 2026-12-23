#!/usr/bin/env python3
"""Les fenêtres à leur place et la présentation guidée, de bout en bout, dans un Chromium sans écran.

  core/.venv/bin/python omarchy/interface/tests/e2e_rangement.py [dossier out]     (après npm run build)

Vérifie à chaque étape : deux fenêtres par colonne au plus, aucune sur une autre ; le repli dans la barre du bas (une
icône par scène, une seule ligne) ; un chapitre de la présentation vide l'écran et ne laisse aucune icône.
"""

import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "core"))
import e2e_vues as e
from jarvis_core.socle.util import ui_hook
from jarvis_core.modules.corps.soi import self_tools as T

VIS = "return [...document.querySelectorAll('[data-panel]')].filter(p=>!p.dataset.cachee).map(p=>{const r=p.getBoundingClientRect();return [p.dataset.panel,Math.round(r.left),Math.round(r.top),Math.round(r.right),Math.round(r.bottom)]})"


async def sc(page, envoyer):
    file = []
    ui_hook.emit = lambda m: file.append(m)

    async def vide():
        while file:
            await envoyer(file.pop(0))

    async def media(kind, **d):
        await envoyer({"t": "media", "kind": kind, **d})

    async def controle(nom, attente=2.2, attendu=""):
        """Attend au moins `attente` s, puis que l'écran ne bouge plus pendant 1 s et montre `attendu` (au plus 20 s de plus).
        Un délai fixe seul échouait sur une machine chargée (19/12) ; un vrai chevauchement, lui, reste et échoue."""
        await asyncio.sleep(attente)
        v = await page.js(VIS)
        for _ in range(20):
            await asyncio.sleep(1)
            avant, v = v, await page.js(VIS)
            if v == avant and (not attendu or any(attendu in x[0] for x in v)):
                break
        await page.image(nom)
        dims = await page.js("return [innerWidth,innerHeight]")
        ch = [(a[0], b[0]) for i, a in enumerate(v) for b in v[i + 1 :] if a[1] < b[3] and b[1] < a[3] and a[2] < b[4] and b[2] < a[4]]
        e.check(f"{nom} : aucune fenêtre sur une autre", not ch, ch)
        e.check(
            f"{nom} : 2 par colonne au plus, dans l'écran",
            len(v) <= 4 and all(x[1] >= 0 and x[2] >= 100 and x[3] <= dims[0] and x[4] <= dims[1] - 55 for x in v),
            v,
        )
        return v

    await page.js(
        "window.dispatchEvent(new CustomEvent('jarvis-bureaux',{detail:{actif:2,bureaux:[{n:1,applis:['google-chrome','google-chrome','foot']},{n:2,applis:['code']},{n:3,applis:[]},{n:4,applis:['obsidian']},{n:5,applis:[]}]}}))"
    )
    for i in range(9):
        await media(
            "display",
            mode="replace",
            title=f"Scène {i}",
            panels=[{"type": "text", "title": f"Fenêtre {i}{z}", "text": "contenu de la fenêtre " * 12, "zone": z} for z in "LRB"],
        )
        await asyncio.sleep(0.3)
    await media(
        "notes",
        active=True,
        items=["Santé du VPS"],
        file="Jarvis/Brief",
        stack=[{"title": f"Note {i}", "kind": "projet", "file": f"x{i}", "items": ["a faire", "Suivre le déploiement"]} for i in range(4)],
    )
    await envoyer({"t": "said", "role": "user", "who": "Vous", "text": "Jarvis, montre-moi la météo et mes projets s'il te plaît"})
    await controle("1-pile")
    n = await page.js("return document.querySelectorAll('[data-icone]').length")
    e.check("5 icônes au plus dans la barre", n == 5, n)
    b = await page.js("const r=document.querySelector('[data-barre]').getBoundingClientRect();return [r.height,r.left,r.right]")
    e.check("la barre tient sur une ligne", b[0] < 40, b)
    await page.js("[...document.querySelectorAll('[data-barre] button')].find(b=>b.title.startsWith('Les notes')).click()")
    await page.js("[...document.querySelectorAll('[data-barre] button')].find(b=>b.textContent.startsWith('+')).click()")
    await asyncio.sleep(0.6)
    await page.image("1b-notes")
    await page.js("[...document.querySelectorAll('[data-barre] button')].find(b=>b.title.startsWith('Les notes')).click()")
    await page.js("[...document.querySelectorAll('[data-barre] button')].find(b=>b.textContent.includes('Tout replier')).click()")
    await asyncio.sleep(0.5)
    e.check("tout replier vide l'écran", not await page.js(VIS))
    await page.js("document.querySelector('[data-icone] button').click()")
    v = await controle("2-rouverte")
    e.check("une icône ramène sa scène", len(v) >= 2, v)
    await media("ui_layout", op="ranger", id="tout")
    await asyncio.sleep(0.4)
    e.check("« replie tout » à la voix", not await page.js(VIS))

    # présentation
    async def chap(n, t):
        ui_hook.show("visite", op="etape", etape=n, total=23, titre=t)
        await vide()

    await chap(1, "Qui je suis")
    data = {
        "jarvis": T._savoir("jarvis"),
        "machine": {},
        "voix": {"cerveau": "Claude"},
        "autour": {"home_assistant": True, "plex": True, "appareils_reseau": 24, "avions": 6},
        "outils": {"total": 132},
        "services": [{"nom": "jarvis-core", "actif": True}, {"nom": "quickshell", "actif": True}],
        "teste_a": "19:40",
        "etat": [
            {"nom": x, "ok": x != "Plex"}
            for x in [
                "Home Assistant",
                "Satellite du salon",
                "Plex",
                "Serveur ProLiant",
                "Réseau",
                "Ciel · Flightline",
                "Voix ElevenLabs",
                "GitHub",
                "Caméra (yeux de Jarvis)",
                "Gestes de la main",
                "Mails et agenda",
                "Santé VPS (Hostinger)",
                "VPS production",
                "Notes Obsidian",
            ]
        ],
    }
    ui_hook.show("self", **data)
    await vide()
    v = await controle("3-qui", 6)
    e.check("3 fenêtres fixes", len(v) == 3, v)
    v0 = v
    v = await controle("3b-qui", 4)
    e.check("rien ne bouge ensuite", v == v0, (v0, v))
    for n, (t, nom) in enumerate([("Sur quoi je suis bâti", "socle"), ("Ce que je sais faire", "capacites"), ("Ce qui change chez moi", "suite")], 2):
        await chap(n, t)
        T.tableau(nom)
        await vide()
        await controle(f"4-{nom}", 3.5)
    await chap(5, "Le cinéma")
    await media("library", section="Films", items=[{"key": str(i), "title": f"Film numéro {i}", "year": 2000 + i} for i in range(30)])
    await controle("5-cinema")
    await chap(6, "Les projets")
    await media(
        "project",
        vue="tous",
        projets=[
            {
                "nom": f"projet-{i}",
                "description": "Une application de démonstration avec une description",
                "langage": "Go",
                "dernier_push": f"2026-12-{i + 1:02d}",
                "dernier_commit": {"message": "x"},
            }
            for i in range(14)
        ],
    )
    await controle("6-projets")
    await media(
        "display",
        mode="replace",
        title="Ressources",
        panels=[
            {"type": "chart", "kind": "bar", "title": "Mémoire", "zone": "L", "labels": ["a", "b"], "series": [{"name": "Mo", "values": [3, 4]}]},
            {"type": "gauge", "title": "Disque", "zone": "B", "value": 40, "max": 100},
            {"type": "table", "title": "Ce qui tourne", "zone": "R", "columns": ["a", "b"], "rows": [["x", "y"]] * 12},
            {"type": "chart", "kind": "donut", "title": "Docker", "zone": "R", "labels": ["a", "b"], "series": [{"name": "Go", "values": [3, 4]}]},
        ],
    )
    await controle("7-ressources")
    await chap(7, "Mon équipe")
    for i in range(1, 12):
        await media(
            "display",
            mode="replace",
            title="Mes personnages",
            panels=[{"type": "text", "title": f"Persona {j}", "text": "le sport et le bien-être", "zone": "LR"[j % 2]} for j in range(i)],
        )
        await asyncio.sleep(0.2)
    v = await controle("8-personas", 4, "Persona 10")
    e.check("les derniers personnages sont à l'écran", any("Persona 10" in x[0] for x in v), v)
    g = await page.js("return document.querySelectorAll('[data-icone]').length")
    e.check("la présentation ne laisse aucune icône de plus", g <= 5, g)
    t = await page.js("return document.body.innerText.includes('7 / 23')")
    e.check("le bon numéro de chapitre", t)
    # on lui demande autre chose pendant la pause, puis la visite reprend
    ui_hook.show("visite", op="suite")
    await vide()
    await media("display", mode="replace", title="Demande", panels=[{"type": "text", "title": "Demandée en pause", "text": "x", "zone": "L"}])
    await controle("8b-pause", 4, "Demandée en pause")
    await chap(8, "Suite")
    await asyncio.sleep(0.6)
    e.check(
        "reprise : écran vide, la fenêtre demandée est repliée",
        not await page.js(VIS) and await page.js("return !!document.querySelector('[data-icone^=\"dp-0-text-Demandée\"]')"),
    )
    ui_hook.show("visite", op="fin")
    await vide()
    await asyncio.sleep(0.6)
    e.check("fin : écran vide", not await page.js(VIS))
    await page.image("9-fin")


sys.exit(asyncio.run(e.main(sc)))
