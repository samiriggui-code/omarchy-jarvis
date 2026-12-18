"""Une automatisation : un déclencheur, une action, une destination (étape 8B). Et leur fichier, lisible.

    {"id": "a261117-1a2b", "nom": "météo du matin", "declencheur": "cron:0 7 * * 1-5",
     "action": {"type": "phrase", "texte": "dis-moi le temps qu'il fera", "expert": ""},
     "destination": "voix", "actif": true, ...}

  - action « phrase » : une phrase confiée à Jarvis (une MISSION en lecture seule, `brain/missions.py`, comme une
    routine), à un expert de `agents/experts` (`expert` : son identifiant ; sa consigne précède la phrase), ou à Jarvis
    en incarnant un persona (`persona` : sa clé dans `core/data/personas` ; sa consigne précède la phrase). Un persona
    n'est PAS un expert : on ne met pas les deux ;
  - action « outil » : un outil du registre avec ses arguments, appelé directement, APRÈS la garde (origine PLANIFIE) ;
  - destination du résultat : voix, notification (téléphone par ntfy, sinon bureau), écran (HUD), ou aucune
    (l'historique seulement).

Stockage : `~/.local/share/jarvis/automatisations/automatisations.json` (JARVIS_AUTOMATISATIONS_DIR pour les tests),
hors du dépôt, et l'historique des exécutions `historique.jsonl` à côté. Même forme que les routines (`routines.json`).
"""

from __future__ import annotations

import json
import logging
import os
import secrets
import threading
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

from jarvis_core.automatisation import declencheurs as D

logger = logging.getLogger("jarvis.automatisation")

PHRASE, OUTIL = "phrase", "outil"
TYPES_ACTION = (PHRASE, OUTIL)
VOIX, NOTIFICATION, ECRAN, AUCUNE = "voix", "notification", "ecran", "aucune"
DESTINATIONS = (VOIX, NOTIFICATION, ECRAN, AUCUNE)
# Les sources que l'interface unique (`sources.py`) rassemble ; seule la première est rangée dans ce fichier.
AUTOMATISATIONS, ROUTINES, RAPPELS, MINUTEURS = "automatisations", "routines", "rappels", "minuteurs"
PERSONA = "persona"  # les rituels « à venir » des fiches de personas, PROPOSÉS (jamais rangés ici, jamais armés)
PHRASE_MAX, NOM_MAX = 2000, 80  # repris des limites d'Octop (task_type.py)
LANCEE, TERMINEE, ECHOUEE, REFUSEE, REPORTEE, IGNOREE, MANQUEE = (
    "lancée",
    "terminée",
    "échouée",
    "refusée",
    "reportée",
    "ignorée",
    "manquée",
)


class AutomatisationInvalide(ValueError):
    """Une automatisation mal décrite ; le message dit quoi corriger."""


@dataclass
class Action:
    type: str  # phrase | outil
    texte: str = ""  # la phrase (type phrase)
    expert: str = ""  # l'expert à qui la confier (agents/experts) ; vide = Jarvis
    persona: str = ""  # le persona que Jarvis incarne pour la faire (core/data/personas) ; vide = Jarvis lui-même
    outil: str = ""  # le nom court de l'outil du registre (type outil)
    arguments: dict[str, Any] = field(default_factory=dict)

    @classmethod
    def depuis(cls, d: Any) -> Action:
        d = d if isinstance(d, dict) else {}
        args = d.get("arguments")
        return cls(
            type=str(d.get("type") or ""),
            texte=" ".join(str(d.get("texte") or "").split()),
            expert=str(d.get("expert") or "").strip(),
            persona=str(d.get("persona") or "").strip(),
            outil=str(d.get("outil") or "").strip(),
            arguments=dict(args) if isinstance(args, dict) else {},
        )

    def resume(self) -> str:
        if self.type == OUTIL:
            return f"outil {self.outil}" + (
                f" {json.dumps(self.arguments, ensure_ascii=False)}" if self.arguments else ""
            )
        quoi = self.texte[:80] + ("…" if len(self.texte) > 80 else "")
        return (
            f"« {quoi} »"
            + (f" (expert {self.expert})" if self.expert else "")
            + (f" (en persona {self.persona})" if self.persona else "")
        )


@dataclass
class Automatisation:
    id: str
    declencheur: str
    action: Action
    destination: str = VOIX
    nom: str = ""
    actif: bool = True
    cree: float = field(default_factory=time.time)
    derniere: float = 0.0
    derniere_issue: str = ""
    # Ni l'un ni l'autre n'est écrit dans le fichier : posés par l'interface unique (sources.py).
    source: str = AUTOMATISATIONS
    note: str = ""

    def libelle(self) -> str:
        return self.nom or self.action.resume()

    @property
    def modifiable(self) -> bool:
        return self.source == AUTOMATISATIONS

    def en_dict(self) -> dict[str, Any]:
        d = asdict(self)
        d.pop("source", None)
        d.pop("note", None)
        return d

    @classmethod
    def depuis(cls, d: dict[str, Any]) -> Automatisation:
        return cls(
            id=str(d["id"]),
            declencheur=str(d.get("declencheur") or ""),
            action=Action.depuis(d.get("action")),
            destination=str(d.get("destination") or VOIX),
            nom=str(d.get("nom") or ""),
            actif=bool(d.get("actif", True)),
            cree=float(d.get("cree") or time.time()),
            derniere=float(d.get("derniere") or 0.0),
            derniere_issue=str(d.get("derniere_issue") or ""),
        )


# ── La validation ────────────────────────────────────────────────────────────────────────────────────────────────────
def _expert_connu(eid: str) -> bool:
    from jarvis_core.agents import chargeur

    return eid in chargeur.charger().experts


def _verifier_persona(act: Action) -> None:
    from jarvis_core.modules.famille.personas import personas as P

    if act.expert:
        raise AutomatisationInvalide("un persona n'est pas un expert : l'un ou l'autre, pas les deux")
    if act.persona not in P.personas(tous=True):
        raise AutomatisationInvalide(f"persona inconnu « {act.persona} » (core/data/personas)")
    if act.persona not in P.personas():
        raise AutomatisationInvalide(f"persona « {act.persona} » coupé (page Paramètres, rubrique Personas)")


def valider(a: Automatisation) -> None:
    """Lève AutomatisationInvalide (avec la raison) ; rien n'est appelé, rien n'est armé."""
    try:
        d = D.analyser(a.declencheur)
    except D.DeclencheurInvalide as exc:
        raise AutomatisationInvalide(str(exc)) from None
    a.declencheur = d.texte
    if len(a.nom) > NOM_MAX:
        raise AutomatisationInvalide(f"nom de {NOM_MAX} caractères au plus")
    if a.destination not in DESTINATIONS:
        raise AutomatisationInvalide(f"destination : {', '.join(DESTINATIONS)}")
    act = a.action
    if act.type == PHRASE:
        if not act.texte:
            raise AutomatisationInvalide("il faut la phrase à confier (texte)")
        if len(act.texte) > PHRASE_MAX:
            raise AutomatisationInvalide(f"phrase de {PHRASE_MAX} caractères au plus")
        if act.expert and not _expert_connu(act.expert):
            raise AutomatisationInvalide(f"expert inconnu « {act.expert} » (agents/experts)")
        if act.persona:
            _verifier_persona(act)
    elif act.type == OUTIL:
        from jarvis_core.socle.registre import modules as M

        if M.fiche(act.outil) is None:
            raise AutomatisationInvalide(f"outil inconnu du registre « {act.outil} »")
    else:
        raise AutomatisationInvalide(f"type d'action : {', '.join(TYPES_ACTION)}")


# ── Le fichier ───────────────────────────────────────────────────────────────────────────────────────────────────────
def dossier() -> Path:
    return Path(os.environ.get("JARVIS_AUTOMATISATIONS_DIR") or Path.home() / ".local/share/jarvis/automatisations")


def _fichier() -> Path:
    return dossier() / "automatisations.json"


def charger() -> dict[str, Automatisation]:
    """Les automatisations rangées (une entrée illisible est écartée, jamais le fichier entier)."""
    try:
        brut = json.loads(_fichier().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    sortie: dict[str, Automatisation] = {}
    for d in brut if isinstance(brut, list) else []:
        try:
            a = Automatisation.depuis(d)
        except (KeyError, TypeError, ValueError):
            continue
        sortie[a.id] = a
    return sortie


# Le fichier est écrit par la boucle du Core (planificateur, outil) ET par le fil de la page Paramètres (8772) : une
# lecture-modification-écriture se fait sous ce verrou (réentrant : `noter` et `sauver` le reprennent).
VERROU = threading.RLock()


def sauver(tout: dict[str, Automatisation]) -> None:
    with VERROU:
        d = dossier()
        d.mkdir(parents=True, exist_ok=True)
        tmp = d / ".automatisations.tmp"
        lignes = [a.en_dict() for a in sorted(tout.values(), key=lambda a: a.cree)]
        tmp.write_text(json.dumps(lignes, ensure_ascii=False, indent=1), encoding="utf-8")
        tmp.replace(_fichier())


def nouvel_id() -> str:
    return f"a{time.strftime('%y%m%d')}-{secrets.token_hex(2)}"


def noter(aid: str, issue: str, detail: str = "", **plus: Any) -> None:
    """Une ligne de l'historique des exécutions, et la dernière issue sur l'automatisation."""
    ligne = {"id": aid, "quand": time.time(), "issue": issue, "detail": str(detail or "")[:400], **plus}
    try:
        dossier().mkdir(parents=True, exist_ok=True)
        with (dossier() / "historique.jsonl").open("a", encoding="utf-8") as f:
            f.write(json.dumps(ligne, ensure_ascii=False) + "\n")
    except OSError as exc:
        logger.info("automatisation %s : historique non écrit (%s)", aid, exc)
    with VERROU:
        tout = charger()
        if aid in tout:
            tout[aid].derniere_issue = issue
            if issue in (LANCEE, REFUSEE, REPORTEE, MANQUEE):
                tout[aid].derniere = ligne["quand"]
            sauver(tout)
    logger.info("automatisation %s · %s%s", aid, issue, f" · {detail[:80]}" if detail else "")


def historique(aid: str = "", n: int = 20) -> list[dict[str, Any]]:
    try:
        lignes = (dossier() / "historique.jsonl").read_text(encoding="utf-8").splitlines()
    except OSError:
        return []
    sortie = []
    for brut in lignes:
        try:
            d = json.loads(brut)
        except ValueError:
            continue
        if not aid or d.get("id") == aid:
            sortie.append(d)
    return sortie[-n:][::-1]
