#!/usr/bin/env python3
"""Lot 2 de bout en bout : une appli posée dans un panneau qui se ferme d'elle-même, dans la vraie page (Chromium sans
écran, faux Core).
  core/.venv/bin/python omarchy/interface/tests/e2e_cycle.py [dossier de compilation]
Vérifie : l'évènement `jarvis-fenetre-native` (envoyé par overlay.py sur « closewindow » de Hyprland) ferme le panneau
de CETTE appli seulement ; une adresse inconnue ou un message mal formé ne ferme rien ; la page envoie « trou:…:off ».
"""
import asyncio
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import e2e_vues as e  # noqa: E402

A, B = "0xabcdef12", "0x12345678"
PANNEAUX = "return [...document.querySelectorAll('[data-panel]')].map(p=>p.dataset.panel).sort()"


async def scenario(page, envoyer) -> None:
    async def media(kind, **d):
        await envoyer({"t": "media", "kind": kind, **d})

    async def natif(detail) -> None:
        await page.js(f"window.dispatchEvent(new CustomEvent('jarvis-fenetre-native',{{detail:{json.dumps(detail)}}}))")
        await asyncio.sleep(0.8)

    await media("appli", id="calc", nom="Calculatrice", adresse=A)
    await media("appli", id="notes", nom="Notes", adresse=B)
    await asyncio.sleep(2.5)
    avant = await page.js(PANNEAUX)
    e.check("deux applis posées dans l'interface", {"md-appli-calc", "md-appli-notes"} <= set(avant), avant)

    await natif({"adresse": "0xdeadbeef", "evt": "fermee"})
    await natif({"adresse": A, "evt": "autre"})
    await natif(None)
    e.check("adresse inconnue, évènement inconnu, message vide : rien ne se ferme", await page.js(PANNEAUX) == avant)

    await natif({"adresse": A, "evt": "fermee"})
    apres = await page.js(PANNEAUX)
    e.check("l'appli fermée d'elle-même : son panneau se ferme", "md-appli-calc" not in apres, apres)
    e.check("…et seulement le sien", "md-appli-notes" in apres, apres)
    await asyncio.sleep(0.6)
    t = await page.js("return window.__recus.filter(m=>m.startsWith('trou:'))")
    e.check("la page libère la place (trou:…:off)", f"trou:{A}:off" in t, t[-3:])


if __name__ == "__main__":
    sys.exit(asyncio.run(e.main(scenario)))
