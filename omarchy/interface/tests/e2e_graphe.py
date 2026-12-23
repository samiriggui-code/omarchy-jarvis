#!/usr/bin/env python3
"""La vue graphe, de bout en bout, dans un Chromium sans écran (harnais de e2e_vues.py : faux Core, page réelle).

  core/.venv/bin/python omarchy/interface/tests/e2e_graphe.py [dossier out]     (après npm run build ; sans réseau)
"""
from __future__ import annotations

import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import e2e_vues as H  # noqa: E402

check = H.check


def carte(ident: str, titre: str, sous: str = "", resume: str = "", quand: str = "", x=None, y=None) -> dict:
    return {"id": ident, "type": ident.split(":")[0], "titre": titre, "sous_titre": sous, "resume": resume, "quand": quand, "x": x, "y": y}


MAILS = [carte("email:1", "Devis pour les caméras du portail", "Dupont Sécurité", "Le devis est prêt ; réponse attendue avant vendredi.", "12/12 09:10"),
         carte("email:2", "Votre facture de décembre", "Fournisseur d'énergie", "Prélèvement le 20.", "12/12 08:02"),
         carte("email:3", "Réunion de projet déplacée", "Claire Martin", "Jeudi 14 h au lieu de mercredi.", "11/12 18:40"),
         carte("email:4", "Livraison prévue demain", "Transporteur", "", "11/12 12:15"),
         carte("email:5", "Re : devis, une question", "Dupont Sécurité", "Combien de caméras au total ?", "10/12 17:30"),
         carte("contact:dupont", "Dupont Sécurité"), carte("tache:devis", "Répondre au devis", "avant vendredi"),
         carte("tache:agenda", "Décaler la réunion", "jeudi 14 h")]
LIENS = [{"de": "contact:dupont", "vers": "email:1", "relation": "a écrit"}, {"de": "contact:dupont", "vers": "email:5", "relation": "a écrit"},
         {"de": "email:1", "vers": "tache:devis", "relation": "demande"}, {"de": "email:5", "vers": "tache:devis", "relation": "précise"},
         {"de": "email:3", "vers": "tache:agenda", "relation": "demande"}]
CADRES = ("return [...document.querySelectorAll('[data-carte]')].map(e=>{const r=e.getBoundingClientRect();"
          "return {id:e.dataset.carte,x:r.left,y:r.top,w:r.width,h:r.height}});")
# Le texte tient dans chaque carte (le bouton « replier » dépasse exprès), et chaque lien s'attache au bord des cartes.
COUPES = ("return [...document.querySelectorAll('[data-carte]')].filter(e=>{const b=e.getBoundingClientRect().bottom;"
          "return [...e.querySelectorAll('.gr-titre,.gr-sous,.gr-extrait,.gr-pied')].some(t=>t.getBoundingClientRect().bottom>b-4);}).map(e=>e.dataset.carte);")
DETACHES = ("const b=[...document.querySelectorAll('[data-carte]')].map(e=>e.getBoundingClientRect());const z=b[0].width/document.querySelector('[data-carte]').offsetWidth;"
            "return [...document.querySelectorAll('.gr-lien circle')].filter(c=>{const r=c.getBoundingClientRect(),x=r.left+r.width/2;"
            "return !b.some(q=>Math.min(Math.abs(q.left-x),Math.abs(q.right-x))<=5*z);}).length;")
OUVERT = "return !!document.querySelector('[data-vue-graphe]');"


async def scenario(page, envoyer) -> None:
    async def etat(noeuds, liens, ouvrir=False, **d) -> None:
        await envoyer({"t": "media", "kind": "graphe_etat", "ouvrir": ouvrir, "noeuds": noeuds, "liens": liens, "total": len(noeuds), **d})

    async def recus(debut: str) -> list[str]:
        return await page.js(f"return window.__recus.filter(m=>m.startsWith({debut!r}));")

    async def souris(type_: str, x: float, y: float, **d) -> None:
        await page.cdp("Input.dispatchMouseEvent", type=type_, x=x, y=y, button="left", buttons=0 if type_ == "mouseReleased" else 1, clickCount=1, **d)

    print("— le bouton ouvre la vue, qui demande l'état au Core", flush=True)
    await page.js("[...document.querySelectorAll('button')].find(b=>b.textContent.includes('OBSERVATOIRE')).click();")
    check("la vue s'ouvre", await page.attendre(OUVERT, 10))
    check("…et demande l'état", await page.attendre("return window.__recus.includes('graphe:etat');"))
    await etat([], [])
    check("vide : elle dit quoi demander", await page.attendre("return document.body.innerText.includes('cinq derniers mails');"))
    await etat([], [], refus="le graphe est réservé au propriétaire")
    check("refus : elle dit pourquoi", await page.attendre("return document.body.innerText.includes('réservé au propriétaire');"))

    print("— Jarvis dessine", flush=True)
    await page.js("[...document.querySelectorAll('button')].find(b=>b.textContent.includes('◉ JARVIS')).click();")
    await etat(MAILS, LIENS, ouvrir=True)
    check("le graphe s'ouvre tout seul, avec toutes ses cartes", await page.attendre(f"return document.querySelectorAll('[data-carte]:not([data-carte^=\"veille:\"])').length==={len(MAILS)};", 12))
    await asyncio.sleep(3)
    await page.image("graphe")
    c = await page.js(CADRES)
    chevauche = [(a["id"], b["id"]) for i, a in enumerate(c) for b in c[i + 1:]
                 if a["x"] < b["x"] + b["w"] and b["x"] < a["x"] + a["w"] and a["y"] < b["y"] + b["h"] and b["y"] < a["y"] + a["h"]]
    check("aucune carte n'en recouvre une autre", not chevauche, chevauche)
    check("toutes à l'écran, sous l'en-tête", all(a["x"] >= 0 and a["x"] + a["w"] <= 1920 and a["y"] >= 120 for a in c), c)
    check("aucun texte coupé", not (d := await page.js(COUPES)), d)
    check("les liens s'attachent au bord des cartes", (d := await page.js(DETACHES)) == 0, d)
    check("les liens sont tracés", await page.js(f"return document.querySelectorAll('.react-flow__edge').length==={len(LIENS)};"))

    print("— les gestes", flush=True)
    m = next(a for a in c if a["id"] == "email:4")
    x, y = m["x"] + m["w"] / 2, m["y"] + m["h"] / 2
    await souris("mousePressed", x, y)
    await souris("mouseReleased", x, y)
    check("un clic montre le détail", await page.attendre("const d=document.querySelector('[data-detail]'); return !!d && d.innerText.includes('Livraison');"))
    await page.image("graphe-detail")
    await page.js("[...document.querySelectorAll('[data-detail] button')].find(b=>b.textContent.includes('OUVRIR')).click();")
    check("« ouvrir le mail » part au Core", await page.attendre("return window.__recus.includes('graphe:ouvrir email:4');"))
    vue = "return document.querySelector('.react-flow__viewport').style.transform;"
    await page.js("document.querySelector('[data-detail] [aria-label=Fermer]').click();")
    await asyncio.sleep(1)
    m = next(a for a in await page.js(CADRES) if a["id"] == "email:4")
    x, y = m["x"] + m["w"] / 2, m["y"] + m["h"] / 2
    await souris("mousePressed", x, y)
    for i in range(1, 9):
        await souris("mouseMoved", x + 5 * i, y + 6 * i)
        await asyncio.sleep(0.05)
    await souris("mouseReleased", x + 40, y + 48)
    await asyncio.sleep(0.6)
    p = await recus("graphe:placer email:4 ")
    check("une carte déplacée envoie sa place", p and len(p[-1].split()) == 4, p)
    px, py = (float(v) for v in p[-1].split()[2:]) if p else (0, 0)
    place = [dict(n, x=px, y=py) if n["id"] == "email:4" else n for n in MAILS] + [carte("doc:a", "Nouveau document")]
    await etat(place, LIENS)
    check("une carte ajoutée apparaît", await page.attendre("return !!document.querySelector('[data-carte=\"doc:a\"]');"))
    t = await page.js("return document.querySelector('.react-flow__node[data-id=\"email:4\"]').style.transform;")
    check("la carte déplacée garde sa place", f"{px:g}px" in t and f"{py:g}px" in t, f"{t} / {px} {py}")

    await asyncio.sleep(1)
    await page.cdp("Input.dispatchMouseEvent", type="mouseWheel", x=960, y=700, deltaX=0, deltaY=-240)
    await asyncio.sleep(0.6)
    zoom = await page.js(vue)
    await etat(place, LIENS)
    await etat([dict(n, resume="maj") for n in place], LIENS)
    await asyncio.sleep(1.5)
    check("le même graphe reçu de nouveau ne touche pas au zoom", await page.js(vue) == zoom, zoom)

    print("— groupes, voisines, filtre, retrait", flush=True)
    await page.js("document.querySelector('[data-detail] [aria-label=Fermer]')?.click();")
    grappe = [carte("contact:a", "Claire Martin"), carte("email:a1", "Un", "Claire Martin", "Un extrait du mail."), carte("email:a2", "Deux"),
              carte("email:a3", "Trois"), carte("tache:t", "Répondre"), carte("projet:p", "Essai"),
              dict(carte("evenement:mission-9", "Comparer", "mission terminée"), type="evenement")]
    lg = [{"de": "contact:a", "vers": f"email:a{i}", "relation": "a écrit"} for i in (1, 2, 3)] + [
        {"de": "email:a3", "vers": "tache:t", "relation": "demande"}, {"de": "evenement:mission-9", "vers": "projet:p", "relation": "projet"}]
    nombre = "return document.querySelectorAll('[data-carte]:not([data-carte^=\"veille:\"])').length==={};"
    clic = "document.querySelector('{}').click();"
    await etat(grappe, lg)
    check("le nouveau graphe", await page.attendre(nombre.format(7)))
    await asyncio.sleep(1.5)
    await page.image("graphe-composants")
    await page.js(clic.format('[data-plier="contact:a"]'))
    check("replié : les mails qui ne tiennent qu'à elle rentrent, pas celui qui mène à une tâche", await page.attendre(nombre.format(5)) and await page.js(
        "return !!document.querySelector('[data-carte=\"email:a3\"]') && document.querySelector('[data-plier=\"contact:a\"]').textContent==='+2';"))
    await asyncio.sleep(1)
    await page.image("graphe-replie")
    await page.js(clic.format('[data-plier="contact:a"]'))
    check("déplié", await page.attendre(nombre.format(7)))
    await page.js(clic.format('[data-filtre="email"]'))
    check("filtre : les mails disparaissent", await page.attendre(nombre.format(4)))
    await page.js(clic.format('[data-filtre="email"]'))
    await page.attendre(nombre.format(7))
    await asyncio.sleep(1)
    ensemble = await page.js(vue)
    await page.js(clic.format('.react-flow__node[data-id="email:a3"]'))
    check("une carte choisie estompe les autres, pas ses voisines", await page.attendre("return document.querySelectorAll('.gr-loin:not([data-id^=\"veille:\"])').length===4;"),
          await page.js("return [...document.querySelectorAll('.gr-loin:not([data-id^=\"veille:\"])')].map(e=>e.dataset.id);"))
    await asyncio.sleep(1)
    await page.image("graphe-voisines")
    proches = [a for a in await page.js(CADRES) if a["id"] in ("email:a3", "contact:a", "tache:t")]
    bord = await page.js("return document.querySelector('[data-detail]').getBoundingClientRect().left;")
    check("le nom d'un lien passe devant son trait", await page.js(
        "const z=e=>+getComputedStyle(e).zIndex||0;return Math.max(...[...document.querySelectorAll('.react-flow__edges svg')].map(z))<=0;"))
    check("la vue s'approche de la carte et de ses voisines, à côté du détail", await page.js(vue) != ensemble and all(
        a["x"] >= 0 and a["x"] + a["w"] <= bord for a in proches), proches)
    await page.js(clic.format('[data-voisine="contact:a"]'))
    check("on passe à une voisine depuis le détail", await page.attendre("return document.querySelector('[data-detail]').innerText.includes('SES MAILS');"))
    await page.js(clic.format("[data-recul]"))
    check("« zoom arrière » revient à la carte d'avant", await page.attendre("return document.querySelector('.gr-choisie')?.dataset.id==='email:a3';"))
    await page.js("window.dispatchEvent(new KeyboardEvent('keydown',{key:'Escape'}));")
    await asyncio.sleep(1)
    check("…puis à l'ensemble, tel qu'il était", await page.js(vue) == ensemble and not await page.js("return !!document.querySelector('[data-detail]');"), f"{ensemble} → {await page.js(vue)}")
    await page.js(clic.format('.react-flow__node[data-id="evenement:mission-9"]'))
    await page.attendre("return document.querySelector('[data-detail]').innerText.includes('COMPTE RENDU');")
    retirer = "[...document.querySelectorAll('[data-detail] button')].find(b=>/RETIRER|CONFIRMER/.test(b.textContent)).click();"
    await page.js(retirer)
    await asyncio.sleep(0.3)
    check("un premier clic ne retire rien", not await recus("graphe:retirer"))
    await page.js(retirer)
    check("le second retire", await page.attendre("return window.__recus.includes('graphe:retirer evenement:mission-9');"))

    print("— avec les fenêtres", flush=True)
    await envoyer({"t": "media", "kind": "mail_read", "de": "Transporteur", "objet": "Livraison", "date": "11/12", "texte": "Bonjour"})
    await asyncio.sleep(2)
    check("le mail ouvert ramène à Jarvis et se voit", not await page.js(OUVERT) and await page.js(
        "const p=document.querySelector('[data-panel^=\"mailr-\"]'); const r=p.getBoundingClientRect(); return p.contains(document.elementFromPoint(r.left+r.width/2,r.top+r.height/2));"))
    await etat(MAILS, LIENS, ouvrir=True)
    await page.attendre(OUVERT)
    check("la carte Veille est dans le graphe", await page.attendre("return !!document.querySelector('[data-carte=\"veille:vue\"]');"))
    await page.js(clic.format('.react-flow__node[data-id="veille:vue"]'))
    await page.attendre("return document.querySelector('[data-detail]')?.innerText.includes('OUVRIR LA VEILLE');")
    await page.js("[...document.querySelectorAll('[data-detail] button')].find(b=>b.textContent==='OUVRIR LA VEILLE').click();")
    check("…et son bouton ouvre la vue Veille", await page.attendre("return !!document.querySelector('[data-vue-veille]') && !document.querySelector('[data-vue-graphe]');"))
    await page.js("[...document.querySelectorAll('button')].find(b=>b.textContent.includes('OBSERVATOIRE')).click();")
    await page.attendre(OUVERT)
    await envoyer({"t": "media", "kind": "graphe_fermer"})
    check("« ferme le graphe »", await page.attendre("return !document.querySelector('[data-vue-graphe]');"))
    nb = 200
    gros = [carte(f"doc:{i}", f"Document {i}") for i in range(nb)]
    await etat(gros, [{"de": f"doc:{i // 4}", "vers": f"doc:{i}", "relation": ""} for i in range(1, nb)], ouvrir=True)
    check(f"{nb} cartes s'affichent", await page.attendre(f"return document.querySelectorAll('[data-carte]:not([data-carte^=\"veille:\"])').length==={nb};", 20))


if __name__ == "__main__":
    sys.exit(asyncio.run(H.main(scenario)))
