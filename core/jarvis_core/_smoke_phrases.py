"""Test de la parole anticipée : Jarvis parle dès la première phrase de sa réponse (boucle/parole_anticipee.py, 4/11).

    cd core && .venv/bin/python -m jarvis_core._smoke_phrases

Par les vrais points d'entrée : `Decoupeur`, `ParoleAnticipee`, la fonction du cerveau qui reçoit le texte au fil de
l'eau (`agent_sdk._flux_texte`, nourrie d'évènements du SDK simulés) et le choix du bureau
(`DesktopAgent._parole_anticipee`). Ni micro, ni réseau, ni synthèse : `dire` note ce qui serait dit.
"""
from __future__ import annotations

import asyncio
import sys
import time
from types import SimpleNamespace

FAILS: list[str] = []


def check(label: str, ok: bool, detail: str = "") -> None:
    print(f"  {'OK ' if ok else 'ÉCHEC'} {label}" + (f" ({detail})" if detail and not ok else ""))
    if not ok:
        FAILS.append(label)


def ev(**e: object) -> SimpleNamespace:
    return SimpleNamespace(event=e, parent_tool_use_id=None)


async def principal() -> None:
    from jarvis_core.socle.moteur import agent_sdk
    from jarvis_core.boucle import parole_anticipee as phrases
    from jarvis_core.boucle.parole_anticipee import MAX_PHRASE, Decoupeur, ParoleAnticipee

    t0 = time.monotonic()
    print("1. Le découpage")
    d = Decoupeur()
    out = d.ajouter("Bonjour monsieur. Il fait") + d.ajouter(" beau aujourd'hui ! Dem")
    check("une phrase sort dès qu'elle est finie, pas avant", out == ["Bonjour monsieur.", "Il fait beau aujourd'hui !"], str(out))
    check("le morceau inachevé attend la fin du bloc", d.fin() == ["Dem"])
    d = Decoupeur()
    out = d.ajouter("Voici le code :\n```python\nprint('x')\n```\nC'est **simple**. Sources :\n- [lien](https://exemple.org)")
    check("ni code, ni markdown, ni bloc « Sources » à l'oral", out + d.fin() == ["Voici le code :", "C'est simple."], str(out))
    d = Decoupeur()
    long = "mot, " * 200
    morceaux = d.ajouter(long) + d.fin()
    check("une phrase sans fin est coupée sous la limite", len(morceaux) > 1 and all(len(m) <= MAX_PHRASE for m in morceaux))

    print("2. La parole anticipée, nourrie par le cerveau")
    dits: list[str] = []

    async def dire(p: str) -> None:
        dits.append(p)
        await asyncio.sleep(0)
    pa = ParoleAnticipee(dire)
    phrases.courante = pa
    n = agent_sdk._flux_texte(ev(type="message_start"), 0)
    for morceau in ("Je regarde la météo.",):            # un « je regarde » avant un outil
        n = agent_sdk._flux_texte(ev(type="content_block_delta", index=0, delta={"type": "text_delta", "text": morceau}), n)
    n = agent_sdk._flux_texte(ev(type="content_block_stop", index=0), n)
    n = agent_sdk._flux_texte(ev(type="content_block_stop", index=1), n)        # le bloc de l'outil : ignoré
    await asyncio.sleep(0.01)
    check("rien n'est dit tant qu'aucune phrase ne la suit (réserve)", dits == [], str(dits))
    n = agent_sdk._flux_texte(ev(type="message_start"), n)
    final = "Il fera 12 degrés à Paris. Le ciel restera couvert. Prenez un parapluie."
    for morceau in ("Il fera 12 degrés à Paris. Le ciel", " restera couvert. Prenez un", " parapluie."):
        n = agent_sdk._flux_texte(ev(type="content_block_delta", index=0, delta={"type": "text_delta", "text": morceau}), n)
        await asyncio.sleep(0.01)
    check("la réponse se dit PENDANT qu'elle s'écrit", dits[:2] == ["Je regarde la météo.", "Il fera 12 degrés à Paris."], str(dits))
    agent_sdk._flux_texte(ev(type="content_block_stop", index=0), n)
    reste = await pa.terminer(final)
    check("la dernière phrase reste pour le chemin habituel (fin de voix, suite)", reste == "Prenez un parapluie.", repr(reste))
    check("rien n'est dit deux fois", dits == ["Je regarde la météo.", "Il fera 12 degrés à Paris.", "Le ciel restera couvert."], str(dits))
    sous = SimpleNamespace(event={"type": "content_block_delta", "index": 0, "delta": {"type": "text_delta", "text": "x. y. z."}},
                           parent_tool_use_id="outil-1")
    avant = list(pa.dites)
    agent_sdk._flux_texte(sous, n)
    check("un sous-agent ne parle pas", pa.dites == avant)

    pa = ParoleAnticipee(dire)
    pa.texte((1, 0), "Une. Deux. Trois.")
    await asyncio.sleep(0.01)
    check("un texte final différent de ce qui a été dit est dit entier", await pa.terminer("Autre chose.") == "Autre chose.")
    dits.clear()
    pa = ParoleAnticipee(dire)
    pa.texte((1, 0), "Une. Deux. ")
    await asyncio.sleep(0.01)
    pa.arreter()
    pa.texte((1, 0), "Trois. Quatre. ")
    check("coupé : plus rien ne se dit, ni la fin", dits == ["Une."] and await pa.terminer("Une. Deux. Trois. Quatre.") == "", str(dits))
    phrases.courante = None
    check("sans parole anticipée, le cerveau ne fait rien d'autre", agent_sdk._flux_texte(
        ev(type="content_block_delta", index=0, delta={"type": "text_delta", "text": "x."}), 3) == 3)

    print("3. Seulement pour la voix du PC")
    from jarvis_core.desktop.agent import DesktopAgent

    def agent(**k: object) -> SimpleNamespace:
        base = {"_telephone": None, "_origine": "", "orch": SimpleNamespace(_salon_turn=False), "_speech_gen": 0,
                "_thinking": lambda: True}
        return SimpleNamespace(**(base | k))
    pa = DesktopAgent._parole_anticipee(agent(), False)
    check("au PC, en français, sans persona : elle s'active", isinstance(pa, ParoleAnticipee))
    check("tour tapé en silence : non", DesktopAgent._parole_anticipee(agent(), True) is None)
    check("tablette : non", DesktopAgent._parole_anticipee(agent(_origine="tablette"), False) is None)
    check("téléphone : non", DesktopAgent._parole_anticipee(agent(_telephone=object()), False) is None)
    check("Pi du salon : non", DesktopAgent._parole_anticipee(agent(orch=SimpleNamespace(_salon_turn=True)), False) is None)
    from jarvis_core.modules.famille.personas import personas

    vrai = personas.active_persona
    personas.active_persona = lambda: ("gaston", {})          # type: ignore[assignment]
    try:
        check("un personnage parle de sa voix : non", DesktopAgent._parole_anticipee(agent(), False) is None)
    finally:
        personas.active_persona = vrai                        # type: ignore[assignment]
    check("rapide", time.monotonic() - t0 < 5)


def main() -> int:
    asyncio.run(principal())
    print("\nTout est bon." if not FAILS else f"\nÉCHECS : {', '.join(FAILS)}")
    return 1 if FAILS else 0


if __name__ == "__main__":
    sys.exit(main())
