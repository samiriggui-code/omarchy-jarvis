"""La rubrique « Personas » de la page Paramètres, servie par `reglages_http.py` (127.0.0.1:8772, mêmes contrôles).

Un PERSONA est la voix et l'ambiance de Jarvis (« passe-moi le prof » : Jarvis devient Ingrid, avec sa voix, son style et
sa méthode, jusqu'à « reviens Jarvis »). Ce n'est PAS un expert (`agents/experts`, missions déléguées) : deux mondes.

  GET  /personas          une carte par persona : costume, voix lisible, mission, mode, outils (et leur état dans le
                          registre), déclencheurs, relais, mesures, rituels ; comment il entre en scène
  GET  /personas/<clé>    sa fiche, avec son SKILL.md (lecture seule)
  POST /personas/<clé>    {"actif": true|false} → `[personas]` de jarvis.toml (même mécanisme que `[experts]`, derrière
                          le jeton de session ; refusé quand l'appel est relayé depuis un appareil)

Sources : `core/data/personas/<clé>/fiche.json` + `SKILL.md` (jamais modifiés ici), le registre `~/.config/jarvis/personas.json`
(personas créés par Jarvis, sans fiche), le registre des outils (`socle/registre/modules.py`).
Jamais l'identifiant brut d'une voix : son nom lisible, sinon « voix ElevenLabs personnalisée ».
"""

from __future__ import annotations

import re
from typing import Any

_PERSONA = re.compile(r"^/personas/([a-z0-9][a-z0-9-]{0,39})$")
_AVATAR = re.compile(r"^/personas/([a-z0-9][a-z0-9-]{0,39})/avatar\.png$")
VOIX_PERSO = "voix ElevenLabs personnalisée"
MODES = {
    "court": "court : deux ou trois phrases, puis la parole revient",
    "seance": "séance : il mène, une étape par tour",
    "recit": "récit : récit long permis",
}


def chemin_persona(chemin: str) -> str | None:
    """La clé d'un chemin /personas/<clé>, sinon None."""
    m = _PERSONA.match(chemin)
    return m.group(1) if m else None


def _outil(nom: str) -> dict[str, Any]:
    """L'état d'un outil du métier dans le registre : existe-t-il, et son module est-il actif ?"""
    from jarvis_core.socle.registre import modules as M

    m = M.module_de(nom)
    if m is None:
        return {"nom": nom, "existe": False, "actif": False, "module": ""}
    return {"nom": nom, "existe": True, "actif": bool(M.actif(m.module)), "module": m.module}


def _rituel(r: Any, propose: bool) -> dict[str, Any]:
    """Un rituel de la fiche : un texte (une intention) ou un objet (rituel planifié par le veilleur)."""
    if isinstance(r, dict):
        return {"texte": str(r.get("propose") or ""), "a_venir": False, "planifie": True, "propose": False}
    texte = str(r)
    a_venir = "(à venir" in texte
    return {"texte": texte, "a_venir": a_venir, "planifie": False, "propose": a_venir and propose}


def _voix(voice_id: Any) -> dict[str, Any]:
    from jarvis_core.modules.famille.personas import personas as P

    nom = P.VOIX_CONNUES.get(str(voice_id or ""))
    return {"nom": nom or VOIX_PERSO, "connue": nom is not None}


def _fiche(cle: str, p: dict[str, Any], *, noms: dict[str, str], actif: bool) -> dict[str, Any]:
    fiche = bool(p.get("mission"))
    return {
        "cle": cle,
        "nom": str(p.get("name") or cle),
        "couleur": str(p.get("color") or ""),
        "decor": str(p.get("ambiance") or ""),
        "voix": _voix(p.get("voice_id")),
        "fiche": fiche,
        "mission": str(p.get("mission") or ""),
        "mode": p.get("mode") or "",
        "mode_libelle": MODES.get(str(p.get("mode")), ""),
        "outils": [_outil(o) for o in p.get("outils", [])],
        "declencheurs": list(p.get("declencheurs", [])),
        "relais": [
            {
                "vers": r["vers"],
                "vers_nom": noms.get(r["vers"], r["vers"]),
                "pour": r["pour"],
                "existe": r["vers"] in noms,
            }
            for r in p.get("relais", [])
        ],
        "mesure": list(p.get("mesure", [])),
        "rituels": [_rituel(r, actif) for r in p.get("rituels", [])],
        "carnet": p.get("carnet") or "",
        "avatar": _avatar_chemin(cle) is not None,
        "actif": actif,
    }


def _avatar_chemin(cle: str) -> Any:
    """core/data/personas/<clé>/avatar.png s'il existe (la clé vient du registre des personas : aucun chemin libre)."""
    from jarvis_core.modules.famille.personas import personas_fiches as F

    p = F.DOSSIER / cle / "avatar.png"
    return p if p.is_file() else None


def avatar_de(chemin: str) -> bytes | None | bool:
    """Les octets de l'avatar d'un persona connu, None s'il n'y en a pas, False si le chemin n'est pas un avatar."""
    from jarvis_core.modules.famille.personas import personas as P

    m = _AVATAR.match(chemin)
    if not m:
        return False
    cle = m.group(1)
    if cle not in P.personas(tous=True):
        return None
    p = _avatar_chemin(cle)
    return p.read_bytes() if p is not None else None


def personas() -> dict[str, Any]:
    from jarvis_core.modules.famille.personas import personas as P
    from jarvis_core.socle.config import config

    tous = P.personas(tous=True)
    noms = {k: str(v.get("name") or k) for k, v in tous.items()}
    en_scene = P.active_persona()
    return {
        "entree": {
            "phrase": "Passe-moi {nom}",
            "retour": "Reviens Jarvis",
            "note": "Jarvis devient le persona (sa voix, son style, sa méthode) jusqu'à « Reviens Jarvis ». "
            "Un persona n'est pas un expert : il change la voix de Jarvis, il ne reçoit pas de mission.",
        },
        "en_scene": en_scene[0] if en_scene else "",
        # Les personas à fiche d'abord (dans l'ordre de leur définition), puis ceux que Jarvis a créés.
        "personas": sorted(
            (_fiche(k, p, noms=noms, actif=config.persona_actif(k)) for k, p in tous.items()),
            key=lambda f: not f["fiche"],
        ),
    }


def persona(cle: str) -> dict[str, Any] | None:
    """La fiche d'un persona connu, avec son SKILL.md. Le dossier est cherché parmi les personas connus : aucun chemin libre."""
    from jarvis_core.modules.famille.personas import personas as P
    from jarvis_core.modules.famille.personas import personas_fiches as F
    from jarvis_core.socle.config import config

    tous = P.personas(tous=True)
    if cle not in tous:
        return None
    noms = {k: str(v.get("name") or k) for k, v in tous.items()}
    f = _fiche(cle, tous[cle], noms=noms, actif=config.persona_actif(cle))
    skill = F.DOSSIER / cle / "SKILL.md"
    f["skill"] = skill.read_text(encoding="utf-8") if cle in F.charger() and skill.is_file() else ""
    f["style"] = str(tous[cle].get("style") or "") if not f["fiche"] else ""
    return f


def basculer_persona(cle: str, actif: Any) -> tuple[int, dict[str, Any]]:
    from jarvis_core.modules.famille.personas import personas as P
    from jarvis_core.socle.config import config

    tous = P.personas(tous=True)
    if cle not in tous:
        return 404, {"erreur": "persona inconnu"}
    if not isinstance(actif, bool):
        return 400, {"erreur": "actif attendu (true ou false)"}
    change = config.ecrire_persona(cle, actif, source="interface")
    etat = "rallumé" if actif else "coupé"
    nom = str(tous[cle].get("name") or cle)
    phrase = f"persona {nom} {etat}" if change else f"persona {nom} déjà {etat}"
    suite = "" if actif else " : il n'est plus incarnable et ses déclencheurs sont ignorés"
    return 200, {"message": phrase + suite, "actif": actif}


def lire(chemin: str) -> tuple[int, dict[str, Any]]:
    """(code, corps) de GET /personas et GET /personas/<clé> (appelé par `reglages_lecture.lire`)."""
    if chemin == "/personas":
        return 200, personas()
    f = persona(chemin_persona(chemin) or "")
    return (200, f) if f else (404, {"erreur": "persona inconnu"})
