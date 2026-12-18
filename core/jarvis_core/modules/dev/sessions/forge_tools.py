"""Outil `forge` : Claude agrandit ses outils (§5.4, niveau 2) — proposer un module, voir où en sont les modules, les
faire signer par le propriétaire (voix + visage), les monter d'un niveau, les retirer. Le mécanisme est `forge.py`.

`etat` montre aussi les découvertes récentes (nouveau logiciel, nouvel appareil) et ce que Jarvis en suggère
(`decouverte.py`) : c'est de là que naissent la plupart des modules à forger.
"""
from __future__ import annotations

import json
from typing import Any

from claude_agent_sdk import tool

from jarvis_core.socle.util._proc import _child, _text
from jarvis_core.brain import forge as F


def _montrer(nom: str, res: dict[str, Any]) -> None:
    """Le rapport du bac à sable à l'écran (fenêtre terminal de l'interface) ; sans interface : sans effet."""
    from jarvis_core.socle.util import ui_hook

    if ui_hook.emit is None:
        return
    lignes = [f"$ forge · {nom}", "bac à sable · conteneur jetable · tests sans réseau"]
    for c in (res.get("rapport") or {}).get("composants", []):
        lignes.append(f"{'✓' if c.get('tests') == 'ok' else '✗'} installation {c.get('installation')} · tests "
                      f"{c.get('tests')} · {c.get('duree_s')} s · {' '.join(c.get('resume') or [])[:120]}")
    lignes += [f"✗ {e}" for e in res.get("erreurs", [])]
    lignes.append((res.get("rapport") or {}).get("verdict") or res.get("statut", ""))
    ui_hook.show("terminal", id=f"forge-{nom}", title=f"Forge · {nom}", lines=lignes, done=True, ok=bool(res.get("ok")))


@tool(
    "forge",
    "La forge : écrire un NOUVEAU module d'outils pour Jarvis (cahier des charges §5.4). action=proposer : `nom` + "
    "`fichiers` {manifeste (objet : destination, module, titre, mission, outils [{nom, risque}], risque, dependances), "
    "outils (code Python, fonctions @tool du claude_agent_sdk), tests (pytest, def test_…, appellent outil.handler(args)), "
    "skill (mode d'emploi)} ; un module neuf est en LECTURE SEULE ; ses tests passent dans le bac à sable Docker sans "
    "réseau ; résume le rapport en 2 phrases. action=etat (`nom` facultatif) : modules forgés et découvertes récentes "
    "(nouveau logiciel, nouvel appareil) avec la suggestion de Jarvis. action=signer : le propriétaire signe un module au "
    "rapport vert, face à la caméra puis de vive voix (rappelle avec les mêmes paramètres après son accord). "
    "action=monter (`niveau`=action) : même signature. action=retirer : le module n'est plus chargé. Ne propose un "
    "module qu'après en avoir parlé avec le propriétaire ; n'écris jamais de code qui agit dans un module en lecture. "
    "action=evolution (`branche`) : le propriétaire demande que le Core passe sur une branche git (voix + visage) ; "
    "la bascule elle-même se fait par le superviseur, dans un terminal, avec son mot de passe.",
    {"type": "object", "properties": {
        "action": {"type": "string", "enum": ["proposer", "etat", "signer", "monter", "retirer", "evolution"]},
        "branche": {"type": "string", "description": "pour evolution : la branche git du Core à mettre en service"},
        "nom": {"type": "string", "description": "identifiant du module (minuscules, chiffres, _)"},
        "fichiers": {"type": "object", "description": "pour proposer : manifeste, outils, tests, skill"},
        "niveau": {"type": "string", "enum": ["action"]},
        "pourquoi": {"type": "string", "description": "pour retirer : la raison, notée dans la mémoire"},
    }, "required": ["action"], "additionalProperties": False},
)
async def forge(a: dict[str, Any]) -> dict[str, Any]:
    action = str(a.get("action") or "etat")
    nom = str(a.get("nom") or "").strip().lower()
    if action != "etat" and _child():
        return _text("c'est un enfant qui parle : la forge attendra papa ou maman.", error=True)
    if action == "etat":
        res: dict[str, Any] = F.etat(nom)
        try:
            from jarvis_core.brain import decouverte

            res["decouvertes"] = [{"evenement": e, "suggestion": decouverte.suggerer(e)["texte"]}
                                  for e in decouverte.recents(5)]
        except Exception as exc:  # noqa: BLE001
            res["decouvertes"] = f"indisponibles ({exc})"
        return _text(json.dumps(res, ensure_ascii=False)[:5000])
    if action == "evolution":
        res = F.demander_evolution(str(a.get("branche") or "").strip())
        return _text(res["message"], error=not res.get("ok") and not res.get("attente"))
    if not nom:
        return _text("il faut le nom du module (`nom`)", error=True)
    if action == "proposer":
        res = await F.proposer(nom, a.get("fichiers") or {})
        _montrer(nom, res)
        return _text(json.dumps(res, ensure_ascii=False)[:5000], error=not res.get("ok") and res.get("statut") == "refuse")
    if action == "signer":
        res = F.signer(nom)
    elif action == "monter":
        res = F.monter(nom, str(a.get("niveau") or "action"))
    elif action == "retirer":
        res = F.retirer(nom, str(a.get("pourquoi") or ""))
    else:
        return _text(f"action inconnue : {action}", error=True)
    if res.get("attente"):                     # le garde-fou critique attend le visage puis l'accord : consigne au modèle
        return _text(res["message"])
    return _text(res["message"], error=not res.get("ok"))


FORGE_TOOLS = [forge]

__all__ = ["FORGE_TOOLS"]
