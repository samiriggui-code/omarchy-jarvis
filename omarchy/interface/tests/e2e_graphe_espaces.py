#!/usr/bin/env python3
"""Les espaces de travail dans la vue graphe, de bout en bout (harnais de e2e_vues.py : faux Core, page réelle). La surcouche
est simulée par son évènement « jarvis-espaces » ; ses messages « espace:… » sont relus comme elle les recevrait.

  core/.venv/bin/python omarchy/interface/tests/e2e_graphe_espaces.py [dossier out]     (après npm run build ; sans réseau)
"""
from __future__ import annotations

import asyncio
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import e2e_vues as H  # noqa: E402
from e2e_graphe import CADRES, COUPES, LIENS, MAILS, OUVERT  # noqa: E402

check = H.check


def appli(nom: str, bureau: int, ouverte: bool = True) -> dict:
    return {"nom": nom, "bureau": bureau, "ouverte": ouverte}


WEB = {"id": "dev-web-0a1b2c3d", "nom": "Dév web", "applis": [appli("VS Code", 1), appli("Terminal", 1), appli("Terminal", 2), appli("Navigateur", 2, False)]}
COMPTA = {"id": "compta-11223344", "nom": "Compta", "applis": [appli("Tableur", 3), appli("Mail", 3)]}
NOMBRE = "return document.querySelectorAll('[data-carte^=\"{}:\"]').length==={};"


async def scenario(page, envoyer) -> None:
    async def espaces(*liste, message="") -> None:
        await page.js(f"window.dispatchEvent(new CustomEvent('jarvis-espaces',{{detail:{json.dumps({'message': message, 'espaces': list(liste)})}}}));")

    async def graphe(noeuds, liens, **d) -> None:
        await envoyer({"t": "media", "kind": "graphe_etat", "ouvrir": True, "noeuds": noeuds, "liens": liens, "total": len(noeuds), **d})

    async def recus(debut: str) -> list[str]:
        return await page.js(f"return window.__recus.filter(m=>m.startsWith({debut!r}));")

    async def clic(sel: str) -> None:
        await page.js(f"document.querySelector({sel!r}).click();")

    async def sans_chevauchement() -> list:
        c = await page.js(CADRES)
        return [(a["id"], b["id"]) for i, a in enumerate(c) for b in c[i + 1:]
                if a["x"] < b["x"] + b["w"] and b["x"] < a["x"] + a["w"] and a["y"] < b["y"] + b["h"] and b["y"] < a["y"] + a["h"]]

    web, compta = f"espace:{WEB['id']}", f"espace:{COMPTA['id']}"
    print("— repliés, en attente", flush=True)
    await graphe(MAILS, LIENS)
    check("la vue s'ouvre", await page.attendre(OUVERT, 12))
    check("elle demande les espaces à la surcouche", await page.attendre("return window.__recus.includes('espace:liste');"))
    await espaces(WEB, COMPTA)
    check("une carte par espace, avec les mails", await page.attendre(NOMBRE.format("espace", 2)) and await page.js(NOMBRE.format("email", 5)))
    check("repliés : aucune appli", await page.js(NOMBRE.format("appli", 0)))
    check("la carte dit combien d'applis elle garde", await page.js(f"return document.querySelector('[data-plier=\"{web}\"]').textContent==='+4';"))
    check("…et lesquelles manquent", "1 fermée" in await page.js(f"return document.querySelector('[data-carte=\"{web}\"]').innerText;"))
    await asyncio.sleep(2)
    await page.image("espaces-replies")
    check("aucune carte n'en recouvre une autre", not (d := await sans_chevauchement()), d)
    check("aucun texte coupé", not (d := await page.js(COUPES)), d)

    print("— la bascule", flush=True)
    await clic(f'[data-plier="{web}"]')
    check("déplié : ses applis, reliées", await page.attendre(NOMBRE.format("appli", 4)) and await page.attendre(
        f"return document.querySelectorAll('.react-flow__edge').length==={len(LIENS) + 4};"))
    check("le lien dit le bureau", await page.attendre("return [...document.querySelectorAll('.gr-relation')].some(e=>e.textContent==='bureau 2');"))
    await asyncio.sleep(2)
    await page.image("espaces-deplie")
    hauts = {a["id"]: a["y"] for a in await page.js(CADRES) if a["id"].startswith("appli:")}
    check("les applis sont rangées par bureau, dans l'ordre enregistré", sorted(hauts, key=hauts.get) == [f"appli:{WEB['id']}:{i}" for i in range(4)], hauts)
    check("aucune carte n'en recouvre une autre, déplié", not (d := await sans_chevauchement()), d)
    await clic(f'[data-plier="{compta}"]')
    check("en déplier un autre replie le premier", await page.attendre(NOMBRE.format("appli", 2)) and await page.js(
        f"return document.querySelector('[data-plier=\"{web}\"]').textContent==='+4';"))
    await clic(f'[data-plier="{compta}"]')
    check("replié", await page.attendre(NOMBRE.format("appli", 0)))
    check("rien n'a bougé sur le bureau", not await recus("espace:rappeler"))

    print("— la carte choisie", flush=True)
    await clic(f'.react-flow__node[data-id="{web}"]')
    check("un clic la déplie et montre son détail", await page.attendre(
        NOMBRE.format("appli", 4)) and await page.attendre("return !!document.querySelector('[data-detail]')?.innerText.includes('Dév web');"))
    await asyncio.sleep(1.5)
    await page.image("espaces-detail")
    bord = await page.js("return document.querySelector('[data-detail]').getBoundingClientRect().left;")
    siennes = [a for a in await page.js(CADRES) if a["id"] == web or a["id"].startswith("appli:")]
    check("elle et ses applis tiennent à côté du détail", len(siennes) == 5 and all(a["x"] >= 0 and a["x"] + a["w"] <= bord for a in siennes), siennes)
    check("une appli ne se retire pas", await page.js("document.querySelector('[data-voisine^=\"appli:\"]').click(); return true;") and await page.attendre(
        "const d=document.querySelector('[data-detail]'); return d.innerText.includes('APPLI') && !/RETIRER|RAPPELER/.test(d.innerText);"))
    await clic("[data-recul]")
    await page.attendre("return document.querySelector('[data-detail]').innerText.includes('RETIRER');")
    retirer = "[...document.querySelectorAll('[data-detail] button')].find(b=>/RETIRER|CONFIRMER/.test(b.textContent)).click();"
    await page.js(retirer)
    await asyncio.sleep(0.3)
    check("un premier clic ne retire rien", not await recus("espace:supprimer"))
    await clic('[data-detail] [data-rappeler]')
    check("« rappeler » part à la surcouche", await recus("espace:rappeler") == [f"espace:rappeler:{WEB['id']}"])
    await page.js(retirer)
    await page.js("[...document.querySelectorAll('[data-detail] button')].find(b=>/CONFIRMER/.test(b.textContent))?.click();")
    check("confirmé : supprimé par la surcouche", await page.attendre(f"return window.__recus.includes('espace:supprimer:{WEB['id']}');"))
    await espaces(COMPTA, message="Espace supprimé")
    check("sa carte et ses applis s'en vont", await page.attendre(NOMBRE.format("espace", 1)) and await page.js(NOMBRE.format("appli", 0)))
    check("la page dit ce qui s'est passé", await page.js("return document.body.innerText.includes('Espace supprimé');"))

    print("— rappeler depuis la carte, enregistrer", flush=True)
    await clic(f'[data-carte="{compta}"] [data-rappeler]')
    check("le bouton de la carte rappelle sans la déplier", (await recus("espace:rappeler"))[-1] == f"espace:rappeler:{COMPTA['id']}" and await page.js(
        NOMBRE.format("appli", 0)))
    await clic("[data-enregistrer]")
    check("enregistrer demande un nom", await page.attendre("return document.activeElement?.matches('[data-nom-espace]');"))
    await page.cdp("Input.insertText", text="Dév web")
    await page.image("espaces-enregistrer")
    await page.js("document.querySelector('[data-nom-espace]').form.requestSubmit();")
    check("le nom part à la surcouche", await page.attendre("return window.__recus.includes('espace:enregistrer:Dév web');"))
    await espaces(WEB, COMPTA, message="Espace enregistré")
    check("la nouvelle carte arrive", await page.attendre(NOMBRE.format("espace", 2)))

    print("— hors du Core, et pour le propriétaire seulement", flush=True)
    check("aucun geste d'espace n'est parti au Core", not [m for m in await recus("graphe:") if "espace:" in m or "appli:" in m])
    await clic('[data-filtre="espace"]')
    check("filtrés comme les autres types", await page.attendre(NOMBRE.format("espace", 0)))
    await clic('[data-filtre="espace"]')
    await page.attendre(NOMBRE.format("espace", 2))
    await graphe([], [])
    check("graphe vide : les espaces restent", await page.attendre(NOMBRE.format("email", 0)) and await page.js(NOMBRE.format("espace", 2)) and not await page.js(
        "return document.body.innerText.includes('Le graphe est vide');"))
    await graphe([], [], refus="le graphe est réservé au propriétaire")
    check("refusé : aucun espace montré", await page.attendre(NOMBRE.format("espace", 0)) and await page.js(
        "return document.body.innerText.includes('réservé au propriétaire') && !document.querySelector('[data-enregistrer]');"))


if __name__ == "__main__":
    sys.exit(asyncio.run(H.main(scenario)))
