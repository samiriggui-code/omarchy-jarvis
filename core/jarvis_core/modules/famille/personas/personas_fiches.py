"""Fiches des personas (Mark 1, §5.7 du cahier des charges, 13/10) : un costume ET un métier.

Chaque persona qui a une fiche a son dossier dans le dépôt, `core/data/personas/<clé>/` :

  fiche.json   (ou fiche.yaml)
      costume  : {nom, voix (id ElevenLabs), decor, couleur}
      mission  : une phrase
      mode     : « court » (2 ou 3 phrases, la règle d'avant) | « seance » (il mène, une étape par tour)
                 | « recit » (récit long permis)
      outils   : les outils de son métier quand il est actif
      rituels  : quand il prend la parole de lui-même. Un texte = une intention, pas planifiée ; un objet = un
                 rituel planifié, proposé par le veilleur (voir `rituels.py`) :
                 {id, quand: {jours: "tous" | [lun…dim], heure: "HH:MM" | heure_profil: "coucher"},
                  pour: proprietaire | enfants | maison, propose: la phrase de Jarvis, ensuite: ce que fait le persona,
                  telephone: true pour l'envoyer sur le téléphone quand personne n'est devant Jarvis}
      mesure   : à quoi on voit qu'il est efficace
      declencheurs : des phrases qui l'appellent (« raconte une histoire ») ; elles vont dans l'outil persona
      relais   : [{vers, pour}] les personas à qui il peut proposer de passer la main
      programme : {matieres: [… | "toutes"], bonus: [thèmes de core/data/bonus | "tous"]} sa part du suivi des enfants (ecole/suivi.py)
      carnet   : « proche » (un carnet par proche, par défaut) ou « maison » (un seul pour le foyer, voir carnets.py)
  SKILL.md     sa compétence : méthode, règles, limites. La section « ## L'essentiel » est la version compacte
               ajoutée au contexte de chaque tour quand il est actif ; le reste est la méthode détaillée.

Aucune donnée personnelle ici : les profils des proches restent dans ~/.config/jarvis/ (hors du dépôt).

Fusion avec `personas.DEFAULT_PERSONAS` : la fiche remplace le costume (nom, voix, décor, couleur) et AJOUTE les
champs du métier (mission, mode, outils, rituels, mesure, competence). Le `style` (le ton, l'humour) reste celui de
personas.py. Un persona sans fiche reste exactement tel quel. Une fiche illisible ou invalide est ignorée (journal),
le persona garde alors son ancienne définition : mieux vaut un costume qu'un Core qui ne démarre pas.
"""
from __future__ import annotations

import json
import logging
import re
from pathlib import Path
from typing import Any

logger = logging.getLogger("jarvis.personas")

DOSSIER = Path(__file__).resolve().parents[4] / "data/personas"       # core/data/personas
MODES = ("court", "seance", "recit")
METIER = ("mission", "mode", "outils", "rituels", "mesure", "competence", "declencheurs", "relais", "carnet", "programme")
JOURS = ("lun", "mar", "mer", "jeu", "ven", "sam", "dim")
POUR = ("proprietaire", "enfants", "maison")
_COSTUME = {"nom": "name", "voix": "voice_id", "decor": "ambiance", "couleur": "color"}
_MAX_COMPETENCE = 1500          # caractères : la compétence part à chaque tour, elle doit rester compacte

_cache: dict[str, Any] = {"cle": None, "fiches": {}}


def _lire_fiche(f: Path) -> dict[str, Any]:
    texte = f.read_text(encoding="utf-8")
    if f.suffix == ".json":
        return json.loads(texte)
    import yaml  # seulement pour une fiche .yaml

    return yaml.safe_load(texte) or {}


def essentiel(skill: str) -> str:
    """La version compacte d'un SKILL.md : la section « ## L'essentiel » (sinon tout le texte, sans le titre), en une
    ligne, puces jointes, bornée à _MAX_COMPETENCE caractères."""
    m = re.search(r"^##\s*L['’]essentiel\s*$(.*?)(?=^##\s|\Z)", skill, re.M | re.S)
    corps = m.group(1) if m else re.sub(r"^#\s.*$", "", skill, count=1, flags=re.M)
    lignes = [re.sub(r"^\s*(?:[-*]|\d+\.)\s+", "", ln).strip() for ln in corps.splitlines()]
    out = " ".join(ln for ln in lignes if ln)
    out = re.sub(r"\*\*(.+?)\*\*", r"\1", out)       # pas de gras dans la consigne
    return out[:_MAX_COMPETENCE].rstrip()


def valider(cle: str, fiche: dict[str, Any]) -> str | None:
    """None si la fiche est bonne, sinon ce qui ne va pas."""
    if not isinstance(fiche, dict):
        return "la fiche n'est pas un objet"
    cos = fiche.get("costume")
    if not isinstance(cos, dict) or not str(cos.get("nom") or "").strip():
        return "costume.nom manquant"
    if not str(fiche.get("mission") or "").strip():
        return "mission manquante"
    if fiche.get("mode") not in MODES:
        return f"mode « {fiche.get('mode')} » inconnu (court, seance ou recit)"
    for champ in ("outils", "mesure", "declencheurs"):
        v = fiche.get(champ, [])
        if not isinstance(v, list) or not all(isinstance(x, str) for x in v):
            return f"{champ} doit être une liste de textes"
    rituels = fiche.get("rituels", [])
    if not isinstance(rituels, list):
        return "rituels doit être une liste"
    for r in rituels:
        if isinstance(r, dict):
            if err := valider_rituel(r):
                return f"rituel {r.get('id') or '?'} : {err}"
        elif not isinstance(r, str):
            return "un rituel est un texte ou un objet"
    relais = fiche.get("relais", [])
    if not isinstance(relais, list) or not all(isinstance(x, dict) and str(x.get("vers") or "").strip()
                                               and str(x.get("pour") or "").strip() for x in relais):
        return "relais doit être une liste de {vers, pour}"
    if fiche.get("carnet", "proche") not in ("proche", "maison"):
        return "carnet doit valoir proche ou maison"
    part = fiche.get("programme", {})          # sa part de l'équipe Éducation : les matières et les bonus dont il a la charge
    if not isinstance(part, dict) or any(k not in ("matieres", "bonus") or not isinstance(v, list) or not all(isinstance(x, str) for x in v) for k, v in part.items()):
        return "programme doit être {matieres: [...], bonus: [...]}"
    if fiche.get("cle") not in (None, cle):
        return f"cle « {fiche.get('cle')} » différente du dossier « {cle} »"
    return None


def valider_rituel(r: dict[str, Any]) -> str | None:
    """None si le rituel planifié est bon, sinon ce qui ne va pas."""
    if not re.fullmatch(r"[a-z0-9-]{2,30}", str(r.get("id") or "")):
        return "id manquant (minuscules, chiffres, tirets)"
    if not str(r.get("propose") or "").strip():
        return "propose manquant"
    if r.get("pour", "proprietaire") not in POUR:
        return f"pour doit valoir {', '.join(POUR)}"
    q = r.get("quand")
    if not isinstance(q, dict):
        return "quand manquant"
    jours = q.get("jours", "tous")
    if jours != "tous" and (not isinstance(jours, list) or not jours or any(j not in JOURS for j in jours)):
        return "jours : « tous » ou une liste parmi lun… dim"
    if q.get("periode") not in (None, "ecole", "vacances"):
        return "periode doit valoir ecole ou vacances"
    if not isinstance(q.get("par_enfant", False), bool):
        return "par_enfant doit valoir true ou false"
    heure, profil = q.get("heure"), q.get("heure_profil")
    if heure is None and not profil:
        return "quand.heure (HH:MM) ou quand.heure_profil manquant"
    if heure is not None and not re.fullmatch(r"([01]\d|2[0-3]):[0-5]\d", str(heure)):
        return f"heure « {heure} » invalide (HH:MM)"
    if profil and not re.fullmatch(r"[a-z0-9_-]{2,30}", str(profil)):
        return "heure_profil invalide"
    return None


def _signature(dossier: Path) -> tuple:
    try:
        return tuple(sorted((str(f), f.stat().st_mtime_ns) for f in dossier.glob("*/*") if f.is_file()))
    except OSError:
        return ()


def charger(dossier: Path | None = None) -> dict[str, dict[str, Any]]:
    """{clé: champs à fusionner} pour chaque dossier valide. Relu seulement si un fichier a changé."""
    dossier = dossier or DOSSIER
    sig = (str(dossier), _signature(dossier))
    if _cache["cle"] == sig:
        return _cache["fiches"]
    fiches: dict[str, dict[str, Any]] = {}
    for d in sorted(p for p in dossier.glob("*") if p.is_dir()) if dossier.is_dir() else []:
        cle = d.name
        f = next((d / n for n in ("fiche.json", "fiche.yaml", "fiche.yml") if (d / n).is_file()), None)
        if f is None:
            continue
        try:
            fiche = _lire_fiche(f)
        except Exception as exc:  # noqa: BLE001
            logger.warning("persona %s : fiche illisible (%s), ignorée", cle, exc)
            continue
        if err := valider(cle, fiche):
            logger.warning("persona %s : fiche invalide (%s), ignorée", cle, err)
            continue
        skill = d / "SKILL.md"
        champs: dict[str, Any] = {_COSTUME[k]: str(v) for k, v in fiche["costume"].items() if k in _COSTUME and v}
        champs.update(mission=str(fiche["mission"]).strip(), mode=fiche["mode"], outils=list(fiche.get("outils", [])),
                      rituels=list(fiche.get("rituels", [])), mesure=list(fiche.get("mesure", [])),
                      declencheurs=list(fiche.get("declencheurs", [])), relais=list(fiche.get("relais", [])),
                      carnet=fiche.get("carnet", "proche"),
                      competence=essentiel(skill.read_text(encoding="utf-8")) if skill.is_file() else "")
        if fiche.get("programme"):
            champs["programme"] = dict(fiche["programme"])
        fiches[cle] = champs
    _cache.update(cle=sig, fiches=fiches)
    return fiches


def fusionner(base: dict[str, dict[str, Any]], fiches: dict[str, dict[str, Any]] | None = None) -> dict[str, dict[str, Any]]:
    """Les personas de `base` complétés par leur fiche (copie : `base` n'est pas modifié). Un persona sans fiche est
    rendu tel quel (même objet). Une fiche sans persona dans `base` en crée un (style = sa mission)."""
    fiches = charger() if fiches is None else fiches
    out = dict(base)
    for cle, champs in fiches.items():
        p = dict(base.get(cle) or {"style": champs["mission"], "voice_id": None})
        p.update(champs)
        out[cle] = p
    return out


def metier(cle: str, fiches: dict[str, dict[str, Any]] | None = None) -> dict[str, Any]:
    """Les seuls champs du métier d'un persona (vide s'il n'a pas de fiche)."""
    f = (charger() if fiches is None else fiches).get(cle) or {}
    return {k: f[k] for k in METIER if k in f}


__all__ = ["DOSSIER", "JOURS", "METIER", "MODES", "POUR", "charger", "essentiel", "fusionner", "metier", "valider",
           "valider_rituel"]
