"""La scène du HUD vue du Core : ce qui permet de la RETROUVER après une reconnexion et de la piloter.

Les fenêtres vivent dans le HUD (tuiles, réserve, groupes, flottant : `omarchy/interface/components/hud/scene.ts`) ; l'état
RÉEL revient au Core par `ui_hook.maj_etat` (message « etat: »). Le Core, lui, garde ici le CONTENU des fenêtres qu'il a
envoyées (le message « media » d'origine), sous une clé stable `scene_cle` : le même contenu remet à jour sa fenêtre au lieu
d'en ouvrir une autre, et une interface qui se reconnecte (page rechargée, tablette) retrouve ses fenêtres (`rejouer`).

Le Core ne dessine rien et n'invente aucun identifiant de fenêtre : ceux du HUD (`md-youtube`, `dp-0-chart-…`) restent
ceux que `ui_hook.etat_interface` rapporte. Ne dépend de rien au-dessus du socle.
"""
from __future__ import annotations

import hashlib
import json
import time
from typing import Any

from jarvis_core.socle.util.env import lire_bool, lire_entier

# Les messages « media » qui ouvrent une fenêtre durable du HUD (Scenes.tsx, buildScene). Jamais rejoués : la caméra et les
# visages (des personnes), le mot de passe, les terminaux et chantiers qui se mettent à jour en direct, les applis du bureau.
KINDS_REJOUABLES = frozenset({
    "self", "documentary", "weather", "library", "project", "home", "diagram", "diagram_stack", "social", "vps", "mail",
    "mail_read", "agenda", "document", "sheet", "capabilities", "lesson", "quiz", "market", "project_recap", "recette",
    "monde", "sentinelle", "youtube", "flights", "plex", "display", "artefact",
})
MAX_ENTREES = 16
MAX_OCTETS = 300_000

ETATS = ("active", "attente", "finie", "repliee")
ZONES = ("gauche", "droite", "haut", "bas")

_entrees: dict[str, dict[str, Any]] = {}      # scene_cle → {"kind", "data", "date", "vu"}
persona: dict[str, str] = {}                  # le persona en scène (message « ambiance ») : l'origine des fenêtres qui arrivent


def reglages() -> dict[str, Any]:
    """Les réglages de la scène, tels que le HUD les lit (section [interface] du schéma)."""
    import os

    return {
        "actif": lire_bool("JARVIS_SCENE", True),
        "couleurs": "hyprland" if os.environ.get("JARVIS_SCENE_COULEURS", "hud").strip().lower() == "hyprland" else "hud",
        "ecart": "aucun" if os.environ.get("JARVIS_SCENE_ECART", "lisible").strip().lower() == "aucun" else "lisible",
        "max": max(2, min(12, lire_entier("JARVIS_SCENE_MAX", 6))),
        "repli_s": max(0, min(600, lire_entier("JARVIS_SCENE_REPLI_S", 30))),
        "orbe": "ancienne" if os.environ.get("JARVIS_ORBE", "nouvelle").strip().lower() == "ancienne" else "nouvelle",
    }


def actif() -> bool:
    return lire_bool("JARVIS_SCENE", True)


def cle_de(kind: str, data: dict[str, Any]) -> str:
    """La clé stable d'un contenu : le même contenu donne la même clé, donc la même fenêtre."""
    if data.get("scene_cle"):
        return str(data["scene_cle"])[:120]
    for champ in ("id", "name", "nom", "cle"):
        v = data.get(champ)
        if isinstance(v, (str, int)) and str(v):
            return f"{kind}:{str(v)[:60]}"
    if kind == "display":
        sig = json.dumps([(p.get("type"), p.get("title"), p.get("src") or p.get("name") or "")
                          for p in data.get("panels") or [] if isinstance(p, dict)], ensure_ascii=False)
        return "display:" + hashlib.sha1(sig.encode()).hexdigest()[:10]
    return kind


def origine() -> dict[str, str]:
    """Qui a demandé ce qui arrive : le persona en scène, sinon Jarvis (l'expert au travail est connu du HUD)."""
    if persona.get("nom"):
        return {"genre": "persona", "nom": persona["nom"], "cle": persona.get("cle", ""), "couleur": persona.get("couleur", "")}
    return {"genre": "jarvis", "nom": "Jarvis", "cle": "", "couleur": ""}


def annoter(kind: str, data: dict[str, Any]) -> dict[str, Any]:
    """Appelé par `ui_hook.show` : suit le persona, pose la clé et l'origine d'une fenêtre, retient son contenu."""
    if kind == "ambiance" and "persona" in data:
        if data.get("persona"):
            persona.update(nom=str(data["persona"]), cle=str(data.get("persona_cle") or ""), couleur=str(data.get("color") or ""))
        else:
            persona.clear()
        return data
    if kind not in KINDS_REJOUABLES or data.get("rejeu") or not actif():
        return data
    out = {**data, "scene_cle": cle_de(kind, data)}
    out.setdefault("origine", origine())
    out.setdefault("date", time.time())
    try:
        if len(json.dumps(out, default=str)) <= MAX_OCTETS:
            _entrees.pop(out["scene_cle"], None)
            _entrees[out["scene_cle"]] = {"kind": kind, "data": out, "date": out["date"], "vu": False}
            for k in list(_entrees)[:-MAX_ENTREES]:
                _entrees.pop(k, None)
    except (TypeError, ValueError):
        pass
    return out


def rejouer() -> list[dict[str, Any]]:
    """Les messages « media » à renvoyer à une interface qui se (re)connecte, les plus anciens d'abord."""
    return [{"t": "media", "kind": e["kind"], **e["data"], "rejeu": True} for e in _entrees.values()]


def maj_etat(etat: dict[str, Any]) -> None:
    """État RÉEL reçu de la page : une fenêtre vue puis disparue (fermée par la personne) n'est plus rejouée.
    Les 3 premières secondes d'une page fraîche ne comptent pas : elle n'a pas encore reçu le rejeu."""
    if float(etat.get("page_s") or 0) < 3:
        return
    presentes = {str(f.get("cle")) for f in (etat.get("fenetres") or []) + (etat.get("reserve") or []) if f.get("cle")}
    for cle_msg, e in list(_entrees.items()):
        if any(p == cle_msg or p.startswith(cle_msg + "#") for p in presentes):
            e["vu"] = True
        elif e["vu"]:
            _entrees.pop(cle_msg, None)


def oublier() -> None:
    """Tests : repartir d'une scène vide."""
    _entrees.clear()
    persona.clear()


def decrire(etat: dict[str, Any]) -> dict[str, Any]:
    """La scène telle que le Core la voit, pour l'outil `scene lister` : fenêtres à l'écran, réserve, flottantes."""
    fen = etat.get("fenetres") or []
    return {
        "fenetres": [f for f in fen if f.get("etat") != "repliee"],
        "reserve": etat.get("reserve") or [],
        "flottantes": [f.get("id") for f in fen if f.get("flottant")],
        "groupes": etat.get("groupes") or {},
        "mode": "tuiles" if etat.get("scene") else "colonnes (ancien affichage)",
        "vu_il_y_a_s": round(time.time() - float(etat.get("recu") or 0)) if etat.get("recu") else None,
    }
