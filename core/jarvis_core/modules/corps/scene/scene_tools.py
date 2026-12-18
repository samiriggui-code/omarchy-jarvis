"""L'outil `scene` : Jarvis pilote les fenêtres de son HUD rangées en tuiles (réserve, groupes, flottant).

Le HUD tient la scène (omarchy/interface/components/hud/scene.ts) et en rapporte l'état RÉEL au Core (socle/util/ui_hook,
`etat_interface`) ; ici, on lit cet état pour lister, on vérifie que l'identifiant existe, puis on envoie la commande
(`ui_hook.show("scene_cmd", op=…)`). Jamais une fenêtre du bureau : seulement celles de l'interface de Jarvis.
"""
from __future__ import annotations

import json
from typing import Any

from claude_agent_sdk import tool

from jarvis_core.socle.util import scene
from jarvis_core.socle.util._proc import _child, _text

ACTIONS = ["lister", "montrer", "replier", "fermer", "agrandir", "reduire", "placer", "grouper", "degrouper", "epingler",
           "flotter", "etat", "navigateur"]

DESCRIPTION = (
    "La scène de ton HUD : tes fenêtres sont rangées en tuiles (comme les fenêtres d'Hyprland, qui se partagent l'écran) "
    "et RESTENT d'une demande à l'autre. Une fenêtre a un état (active, en attente, finie, repliée dans la RÉSERVE, la "
    "bande d'onglets en bas) et une origine (toi, un persona, un expert). Une fenêtre finie (quiz terminé, vidéo finie, "
    "réponse lue) se replie toute seule dans la réserve ; une demande qui revient dessus la ramène. "
    "action lister : tout ce qui est à l'écran et dans la réserve (id, type, titre, état, origine, groupe, flottant, "
    "épinglé) — à faire avant d'agir, puis les `id` vus là. "
    "montrer {id} : montre ou REMONTRE une fenêtre (même repliée dans la réserve) ; replier {id} : dans la réserve, "
    "sans la perdre ; fermer {id} : pour de bon ; agrandir / reduire {id} : au centre, ou retour à sa place, sans couper "
    "une vidéo ; placer {id, zone : gauche|droite|haut|bas} : de quel côté de l'orbe, en haut ou en bas ; "
    "grouper {ids : [id, …], nom?} : plusieurs étapes d'une même leçon dans UNE tuile à onglets (cours → exercice → "
    "correction) ; degrouper {id} ; epingler {id, valeur true|false} : « garde ça affiché », la fenêtre ne se replie ni "
    "ne passe en réserve d'elle-même ; flotter {id, valeur} : une vidéo ou une image passe au-dessus des tuiles "
    "(déplaçable, redimensionnable) ; etat {id, valeur : active|attente|finie} : dire qu'une fenêtre est finie ou en "
    "attente d'une réponse. "
    "navigateur {url, demande_par_interlocuteur} : ouvre un navigateur sur un AUTRE bureau, SEULEMENT si la personne "
    "l'a demandé (« ouvre-le dans le navigateur ») ou accepte ta proposition : par défaut, tout s'affiche dans le HUD ; "
    "passe demande_par_interlocuteur à true seulement dans ce cas. "
    "Ne range, ne ferme ni ne déplace rien de ton propre chef. Après une réorganisation, dis en UNE phrase ce que tu as fait."
)


def _fenetres(etat: dict[str, Any]) -> dict[str, dict[str, Any]]:
    """Toutes les fenêtres connues du HUD (à l'écran et en réserve), par identifiant."""
    return {str(f.get("id")): f for f in (etat.get("fenetres") or []) + (etat.get("reserve") or []) if f.get("id")}


async def _navigateur(url: str) -> dict[str, Any]:
    """Un navigateur sur un bureau libre (workspaces.allocate), l'interface s'efface ; le retour : « affichage interface »."""
    from jarvis_core.brain.omarchy_tools import _spawn
    from jarvis_core.socle.util import ui_hook, workspaces

    if not url.startswith(("http://", "https://")):
        return _text("seules les adresses http(s) sont permises", error=True)
    bureau = (await workspaces.allocate(["navigateur"]))["bureaux"].get("navigateur")
    if not bureau:
        return _text("aucun bureau libre pour le navigateur", error=True)
    if ui_hook.emit:
        ui_hook.emit({"t": "ui_cmd", "cmd": "close"})
    await workspaces._hypr(f'hl.dsp.focus({{ workspace = "{bureau}" }})')
    _spawn("omarchy", "launch", "browser", url)
    return _text(f"navigateur ouvert sur le bureau {bureau} ({url}) ; l'interface revient avec « affichage interface »")


@tool(
    "scene",
    DESCRIPTION,
    {"type": "object", "properties": {
        "action": {"type": "string", "enum": ACTIONS},
        "id": {"type": "string"}, "ids": {"type": "array", "items": {"type": "string"}, "maxItems": 6},
        "nom": {"type": "string"}, "zone": {"type": "string", "enum": list(scene.ZONES)},
        "valeur": {"type": "string"}, "url": {"type": "string"}, "demande_par_interlocuteur": {"type": "boolean"}},
     "required": ["action"], "additionalProperties": False},
)
async def scene_tool(a: dict[str, Any]) -> dict[str, Any]:
    from jarvis_core.socle.util import ui_hook

    action = str(a["action"])
    etat = ui_hook.etat_interface or {}
    if action == "lister":
        return _text(json.dumps(scene.decrire(etat), ensure_ascii=False)[:7000])
    if _child():
        return _text("c'est un enfant qui parle : la scène reste comme elle est.", error=True)
    if action == "navigateur":
        if not a.get("demande_par_interlocuteur"):
            return _text("refusé : tout s'affiche dans le HUD ; un navigateur sur un autre bureau seulement si la personne "
                         "l'a demandé ou accepte ta proposition (demande_par_interlocuteur)", error=True)
        return await _navigateur(str(a.get("url") or ""))
    connues = _fenetres(etat)
    ids = [str(i) for i in (a.get("ids") or [])] if action == "grouper" else [str(a.get("id") or "")]
    if not ids or not all(ids):
        return _text("il manque l'id de la fenêtre (scene lister pour les voir)", error=True)
    inconnues = [i for i in ids if i not in connues]
    if inconnues:
        return _text(f"aucune fenêtre « {inconnues[0]} » dans la scène (scene lister pour les voir)", error=True)
    if action == "grouper" and len(ids) < 2:
        return _text("grouper demande au moins deux fenêtres (ids)", error=True)
    if action == "placer" and a.get("zone") not in scene.ZONES:
        return _text("placer demande une zone : gauche, droite, haut ou bas", error=True)
    if action == "etat" and a.get("valeur") not in ("active", "attente", "finie"):
        return _text("etat demande une valeur : active, attente ou finie", error=True)
    if action in ("epingler", "flotter") and str(a.get("valeur", "true")).lower() in ("false", "faux", "non", "0"):
        valeur: Any = False
    elif action in ("epingler", "flotter"):
        valeur = True
    else:
        valeur = a.get("valeur")
    ui_hook.show("scene_cmd", op=action, id=ids[0], ids=ids, zone=a.get("zone"), valeur=valeur, nom=str(a.get("nom") or ""))
    return _text(f"fait : {action} {', '.join(ids)}" + (f" {a['zone']}" if action == "placer" else ""))


SCENE_TOOLS = [scene_tool]

__all__ = ["SCENE_TOOLS", "DESCRIPTION"]
