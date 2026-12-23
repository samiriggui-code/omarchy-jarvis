"""Le programme scolaire de l'année (CE2, CM2, 6e) pour l'enfant qui parle : action `programme` de l'outil revision.

COUPÉ PAR DÉFAUT : réglage `famille.programme_scolaire` (JARVIS_PROGRAMME_SCOLAIRE, faux). Coupé, l'outil revision est
offert tel quel (même description, même schéma) et rien de ce fichier n'est lu par le modèle. Allumé, `outils()` rend
revision avec une propriété `programme` (et `niveau`) et une phrase de plus dans sa description (TEXTE NEUF ci-dessous).

Données (hors du dépôt) : `~/jarvis-data/ecole/<niveau>/programme.json` (réglage famille.ecole_dossier), écrit par
`core/scripts/ecole_extraire.py` depuis les programmes officiels. Le niveau vient de la fiche du proche qui parle
(people.json, champ `classe`), ou du paramètre `niveau`. Les notions fragiles viennent de ses souvenirs (people
remember : « à revoir », « du mal »…) et des questions ratées aux quiz (revisions.py).
"""

from __future__ import annotations

import copy
import dataclasses
import json
import os
import re
from datetime import date
from pathlib import Path
from typing import Any

NIVEAUX = ("CE2", "CM2", "6e")
# Texte NEUF lu par le modèle (seulement quand famille.programme_scolaire est allumé), ajouté à la description de revision.
DESCRIPTION_PROGRAMME = (
    " Avec `programme` = vrai, rend plutôt le programme officiel de l'année de l'enfant qui parle (sa classe) ou de "
    "`niveau` (CE2, CM2, 6e) : les notions de la période en cours, les attendus de fin d'année et ses notions fragiles "
    "à revoir ; `subject` peut alors être vide. SUIVI d'un enfant (`prenom`, sinon celui qui parle) : `action` seance = "
    "ce qu'il faut travailler aujourd'hui, choisi pour SA classe, la période de l'année et ce qui a coincé, avec un bonus "
    "de la maison (langue, ciel, énigmes ; `theme` pour en choisir un) ; `action` noter = après la séance, `notion` (l'id, "
    "ou le thème du bonus) et `etat` ; `action` bilan = la semaine, pour les parents : « où en est X à l'école ? », « elle a "
    "bien travaillé ? », « qu'est-ce qui coince ? » → TOUJOURS bilan d'abord, le suivi n'est nulle part ailleurs. La répartition par période est une proposition, pas un texte officiel."
)
_FRAGILE = re.compile(
    r"à revoir|revoir|fragile|difficult|du mal|pose (un )?probl|coince|confond|pas encore (su|acquis)"
    r"|se trompe|erreur",
    re.I,
)
_PAR_MATIERE = 8  # notions par matière rendues au modèle (la réponse reste courte)


def dossier() -> Path:
    from jarvis_core.socle.config import config

    # Le réglage famille.ecole_dossier (posé dans JARVIS_ECOLE_DIR au démarrage), sinon ~/jarvis-data/ecole.
    brut = config.get("famille.ecole_dossier") or os.environ.get("JARVIS_ECOLE_DIR", "").strip()
    return Path(brut or Path.home() / "jarvis-data/ecole").expanduser()


def niveau_de(classe: Any) -> str | None:
    """« ce2 », « CM2 », « 6ème », « sixième »… → CE2, CM2, 6e ; None si ce n'est pas un niveau connu."""
    from jarvis_core.socle.util.texte import plier

    s = re.sub(r"[^a-z0-9]", "", plier(str(classe or "")))
    if s in ("ce2", "cm2"):
        return s.upper()
    if s in ("6e", "6eme", "6", "sixieme"):
        return "6e"
    return None


def lire(niveau: str, base: Path | None = None) -> dict[str, Any] | None:
    f = (base or dossier()) / niveau.lower() / "programme.json"
    try:
        return json.loads(f.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def periode_du_jour(prog: dict[str, Any], jour: date) -> dict[str, Any] | None:
    """La période qui contient `jour` ; en vacances, la suivante (avec `en_vacances`) ; hors de l'année, la plus proche."""
    periodes = sorted(prog.get("periodes") or [], key=lambda p: p["debut"])
    if not periodes:
        return None
    j = jour.isoformat()
    for p in periodes:
        if p["debut"] <= j <= p["fin"]:
            return dict(p)
        if j < p["debut"]:
            return {**p, "en_vacances": p is not periodes[0]}
    return dict(periodes[-1])


def _cle_enfant() -> str | None:
    from jarvis_core.modules.famille.personas import personas

    return personas._state.get("speaker") if personas.active_speaker() else None


def _fiche(cle: str | None) -> dict[str, Any]:
    from jarvis_core.modules.famille.personas import personas

    return (personas.people().get(cle) or {}) if cle else {}


def fragiles(cle: str | None, fiche: dict[str, Any] | None = None) -> dict[str, list[str]]:
    """Ce qui coince : les souvenirs qui le disent (people remember) et les questions ratées aux derniers quiz."""
    if not cle:
        return {"souvenirs": [], "questions_ratees": []}
    from jarvis_core.modules.famille.ecole import revisions

    fiche = _fiche(cle) if fiche is None else fiche
    mems = sorted(fiche.get("memories") or [], key=lambda m: m.get("t", ""), reverse=True)
    return {
        "souvenirs": [m["fact"] for m in mems if _FRAGILE.search(str(m.get("fact", "")))][:8],
        "questions_ratees": revisions.a_revoir(cle)[:8],
    }


def vue(
    niveau: str, jour: date, fragile: dict[str, list[str]] | None = None, base: Path | None = None
) -> dict[str, Any]:
    """Ce que l'outil rend : la période en cours, ses notions par matière, les attendus, les notions fragiles."""
    prog = lire(niveau, base)
    if prog is None:
        return {"erreur": f"pas de programme pour {niveau} (lancer core/scripts/ecole_extraire.py)"}
    libelles = {
        x["id"]: (m["nom"], x["libelle"], x.get("source", "officiel"))
        for m in prog.get("matieres", [])
        for d in m["domaines"]
        for x in d["notions"]
    }
    per = periode_du_jour(prog, jour) or {}
    notions: dict[str, list[str]] = {}
    for i in per.get("notions", []):
        if i in libelles:
            notions.setdefault(libelles[i][0], []).append(libelles[i][1])
    notions = {
        m: ns[:_PAR_MATIERE] + ([f"… et {len(ns) - _PAR_MATIERE} autres"] if len(ns) > _PAR_MATIERE else [])
        for m, ns in notions.items()
    }
    out: dict[str, Any] = {
        "niveau": niveau,
        "annee_scolaire": prog.get("annee_scolaire"),
        "zone": prog.get("zone"),
        "periode": {k: per[k] for k in ("numero", "debut", "fin", "en_vacances", "source_dates") if k in per},
        "notions_de_la_periode": notions,
        "repartition": "proposition (les notions sont officielles, leur placement par période ne l'est pas)",
        "attendus": [f"{a['matiere']} : {a['libelle']}" for a in prog.get("attendus", [])][:12],
        "a_revoir": fragile or {"souvenirs": [], "questions_ratees": []},
    }
    prep = prog.get("preparer_6e")
    if prep and prep["debut"] <= jour.isoformat() <= prep["fin"]:
        out["preparer_6e"] = {
            "source": "proposition",
            "notions": [libelles[i][1] for i in prep.get("notions", []) if i in libelles][:15],
        }
    return out


def repondre(a: dict[str, Any], jour: date | None = None) -> dict[str, Any]:
    """L'action `programme` : niveau donné, sinon celui de la fiche du proche qui parle."""
    cle = _cle_enfant()
    fiche = _fiche(cle)
    niveau = niveau_de(a.get("niveau")) or niveau_de(fiche.get("classe"))
    if niveau is None:
        return {
            "erreur": "niveau inconnu : préciser `niveau` (CE2, CM2 ou 6e), ou dire qui parle (sa classe est sur sa "
            "fiche)"
        }
    return vue(niveau, jour or date.today(), fragiles(cle, fiche))


def bases(fiche_persona: dict[str, Any], niveau: str) -> list[dict[str, Any]]:
    """Les bases de connaissances d'un persona pour ce niveau : le champ DONNÉES `bases` de sa fiche, où « {classe} »
    devient le niveau (« École {classe} » → « École CM2 ») ; la classe n'est jamais écrite dans le dépôt."""
    return [
        {"base": str(b.get("base", "")).replace("{classe}", niveau), "matieres": list(b.get("matieres") or [])}
        for b in fiche_persona.get("bases") or []
        if isinstance(b, dict) and b.get("base")
    ]


def _suivre(a: dict[str, Any], jour: date | None = None) -> dict[str, Any]:
    """Les actions du suivi (suivi.py). L'enfant : celui qu'on nomme, sinon celui qui parle."""
    from jarvis_core.modules.famille.ecole import suivi
    from jarvis_core.modules.famille.personas import personas

    qui, jour = suivi.trouver(str(a.get("prenom") or "")), jour or date.today()
    if qui is None:
        return {"erreur": "quel enfant ? donner `prenom` (il faut sa classe dans son profil)"}
    if a["action"] == "seance":
        return suivi.seance(*qui, jour, str(a.get("theme") or ""), (personas.active_persona() or ("",))[0])
    if a["action"] == "bilan":
        return suivi.bilan(*qui, jour)
    if a.get("etat") not in suivi.ETATS:
        return {"erreur": "`etat` : sue, en_cours ou fragile"}
    fait = suivi.noter(qui[0], str(a.get("notion") or ""), str(a["etat"]), jour, qui[1])
    return {"note": fait, "etat": a["etat"]} if fait else {"erreur": "notion inconnue : reprendre l'`id` donné par la séance, ou le thème du bonus"}


def _avec_programme(revision: Any) -> Any:
    """L'outil revision, avec l'action `programme` (description et schéma complétés) ; le reste est inchangé."""
    from jarvis_core.socle.util._proc import _text

    schema = copy.deepcopy(revision.input_schema)
    schema["properties"]["programme"] = {"type": "boolean"}
    schema["properties"]["niveau"] = {"type": "string", "enum": list(NIVEAUX)}
    schema["properties"]["action"] = {"type": "string", "enum": ["seance", "noter", "bilan"]}
    schema["properties"] |= {k: {"type": "string"} for k in ("prenom", "notion", "theme")}
    schema["properties"]["etat"] = {"type": "string", "enum": ["sue", "en_cours", "fragile"]}
    schema["required"] = []
    avant = revision.handler

    async def handler(a: dict[str, Any]) -> dict[str, Any]:
        if a.get("action"):
            r = _suivre(a)
            return _text(json.dumps(r, ensure_ascii=False), error="erreur" in r)
        if a.get("programme"):
            r = repondre(a)
            return _text(json.dumps(r, ensure_ascii=False), error="erreur" in r)
        return await avant({k: v for k, v in a.items() if k not in ("programme", "niveau")})

    return dataclasses.replace(
        revision, description=revision.description + DESCRIPTION_PROGRAMME, input_schema=schema, handler=handler
    )


def actif() -> bool:
    from jarvis_core.socle.config import config

    return bool(config.get("famille.programme_scolaire"))


def outils(tools: list[Any]) -> list[Any]:
    """Les outils du module École : tels quels si le réglage est coupé ; sinon revision gagne l'action `programme`."""
    if not actif():
        return list(tools)
    return [_avec_programme(t) if t.name == "revision" else t for t in tools]


__all__ = [
    "DESCRIPTION_PROGRAMME",
    "NIVEAUX",
    "actif",
    "bases",
    "dossier",
    "fragiles",
    "lire",
    "niveau_de",
    "outils",
    "periode_du_jour",
    "repondre",
    "vue",
]
