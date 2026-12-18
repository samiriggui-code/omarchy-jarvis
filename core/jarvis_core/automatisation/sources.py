"""L'interface unique de tout ce qui est planifié dans Jarvis (étape 8B), sans réécrire les planificateurs existants.

Quatre planificateurs coexistent ; chacun garde son mécanisme, ils sont VUS ici dans le même modèle (`Automatisation`) :

  source            armée par                                       vue ici comme                     changée par
  automatisations   le planificateur du Core (APScheduler, planificateur.py, coupé par défaut)   elle-même        outil automatisations
  routines          un minuteur systemd utilisateur par routine (brain/routines.py) : survit à   cron: (OnCalendar     outil routines ; ici
                    un Core arrêté (notification), au redémarrage du PC                          traduit) + phrase     pause et suppression
  rappels           systemd-run --on-calendar (remind, reminder_tools.py)                        date: + voix          lecture seule
  minuteurs         systemd-run --on-active (minuteur, minuteur_tools.py)                        date: + voix          lecture seule

Ce qui n'est PAS un planificateur et reste dans le veilleur (desktop/proactive.py, boucle de 30 s) : brief du matin et
du soir (proposé au passage devant le PC), rapport du soir, analyse du lundi, rituels des personas. Leur moment dépend
de la présence du propriétaire, pas seulement de l'heure : les passer en `cron:` changerait leur comportement.

Cinquième vue, sans planificateur : les rituels « (à venir) » des fiches de personas, PROPOSÉS (`depuis_personas`) :
désactivés, rien d'installé ni d'armé, absents de l'outil `automatisations` (le modèle ne les voit pas) ; seule la page
Paramètres les montre (`toutes(propositions=True)`).
"""

from __future__ import annotations

import datetime as dt
import hashlib
import json
import logging
import re
from collections.abc import Awaitable, Callable
from typing import Any

from jarvis_core.automatisation import declencheurs as D
from jarvis_core.automatisation import modele as Mo

logger = logging.getLogger("jarvis.automatisation")


async def _run(*argv: str) -> tuple[int, str]:
    from jarvis_core.socle.util._proc import _run as run

    return await run(*argv)


# Lanceur remplaçable par les tests : (argv) → (code, sortie). Jamais de vrai systemctl dans un test.
lancer_cmd: Callable[..., Awaitable[tuple[int, str]]] = _run


def _iso(t: float) -> str:
    return dt.datetime.fromtimestamp(t).replace(microsecond=0).isoformat()


# ── Chaque source ────────────────────────────────────────────────────────────────────────────────────────────────────
def depuis_routines() -> list[Mo.Automatisation]:
    from jarvis_core.brain import routines as R

    sortie = []
    for r in R.charger().values():
        cron = D.depuis_oncalendar(r.oncalendar)
        sortie.append(
            Mo.Automatisation(
                id=r.id,
                declencheur=cron,
                action=Mo.Action(Mo.PHRASE, texte=r.texte),
                destination=Mo.VOIX,
                nom=r.nom or r.libelle(),
                actif=r.etat == R.ACTIVE,
                cree=r.cree,
                derniere=r.derniere,
                derniere_issue=r.derniere_issue,
                source=Mo.ROUTINES,
                note=f"{r.horaire} · systemd {r.oncalendar}",
            )
        )
    return sortie


def _minuteurs_systemd(sortie: str) -> list[dict[str, Any]]:
    try:
        lignes = json.loads(sortie or "[]")
    except ValueError:
        return []
    return [x for x in lignes if isinstance(x, dict) and str(x.get("unit", "")).startswith(("jarvis-rappel-",))]


def _descriptions(sortie: str) -> dict[str, str]:
    """`systemctl show -p Id -p Description a.service b.service` → {unité: description}."""
    out: dict[str, str] = {}
    for bloc in re.split(r"\n\s*\n", sortie or ""):
        champs = dict(ligne.split("=", 1) for ligne in bloc.splitlines() if "=" in ligne)
        if champs.get("Id"):
            out[champs["Id"].removesuffix(".service")] = champs.get("Description", "")
    return out


async def depuis_rappels() -> list[Mo.Automatisation]:
    """Les rappels de `remind` encore à venir (minuteurs systemd transitoires « jarvis-rappel-* »), en lecture."""
    from jarvis_core.modules.communication.agenda.reminder_tools import SCRIPT

    code, out = await lancer_cmd("systemctl", "--user", "list-timers", "--all", "--output=json", "jarvis-rappel-*")
    if code != 0:
        return []
    minuteurs = _minuteurs_systemd(out)
    if not minuteurs:
        return []
    unites = [str(x["unit"]).removesuffix(".timer") for x in minuteurs]
    code, out = await lancer_cmd(
        "systemctl", "--user", "show", "-p", "Id", "-p", "Description", *(f"{u}.service" for u in unites)
    )
    desc = _descriptions(out) if code == 0 else {}
    sortie = []
    for x, u in zip(minuteurs, unites, strict=True):
        suivant = x.get("next") or 0
        if not suivant:
            continue
        quand = float(suivant) / 1e6
        texte = desc.get(u, "").removeprefix(str(SCRIPT)).strip()
        sortie.append(
            Mo.Automatisation(
                id=u,
                declencheur=f"{D.DATE}:{_iso(quand)}",
                action=Mo.Action(Mo.PHRASE, texte=texte[:200]),
                destination=Mo.VOIX,
                nom=texte[:60],
                source=Mo.RAPPELS,
                note="rappel (remind) : notification et voix à l'heure dite",
            )
        )
    return sortie


def depuis_minuteurs() -> list[Mo.Automatisation]:
    """Les minuteurs de cuisine en cours (`minuteur`), tels que le Core les connaît."""
    try:
        from jarvis_core.modules.famille.personas import minuteur_tools
    except Exception:  # noqa: BLE001 — module absent : aucun minuteur
        return []
    return [
        Mo.Automatisation(
            id=str(m["unite"]),
            declencheur=f"{D.DATE}:{_iso(float(m['fin']))}",
            action=Mo.Action(Mo.PHRASE, texte=str(m.get("libelle") or "")),
            destination=Mo.VOIX,
            nom=f"minuteur {m.get('libelle') or ''}".strip(),
            source=Mo.MINUTEURS,
            note="minuteur (minuteur) : notification et voix à la fin",
        )
        for m in minuteur_tools.actifs()
    ]


# ── Les rituels proposés par les fiches de personas ──────────────────────────────────────────────────────────────────
_A_VENIR = re.compile(r"\s*\(à venir[^)]*\)")


def depuis_personas() -> list[Mo.Automatisation]:
    """Les rituels marqués « (à venir) » des fiches (core/data/personas/<clé>/fiche.json), en automatisations d'exemple :
    une phrase confiée à Jarvis en incarnant le persona, à voix haute, DÉSACTIVÉES. Rien n'est écrit ni armé ; le texte
    des fiches ne change pas. Un persona coupé n'en propose plus."""
    from jarvis_core.modules.famille.personas import personas as P
    from jarvis_core.modules.famille.personas import personas_fiches as F

    incarnables = P.personas()
    sortie = []
    for cle, fiche in F.charger().items():
        if cle not in incarnables:
            continue
        nom_persona = str(incarnables[cle].get("name") or cle)
        for brut in fiche.get("rituels", []):
            if not isinstance(brut, str) or "(à venir" not in brut:
                continue
            texte = _A_VENIR.sub("", brut).strip().rstrip(".").strip()
            occasion = texte.split(" : ", 1)[0]
            sortie.append(
                Mo.Automatisation(
                    id=f"persona-{cle}-{hashlib.sha1(brut.encode()).hexdigest()[:6]}",
                    declencheur="",
                    action=Mo.Action(Mo.PHRASE, texte=texte[: Mo.PHRASE_MAX], persona=cle),
                    destination=Mo.VOIX,
                    nom=f"{nom_persona.split(',')[0]} · {occasion}"[: Mo.NOM_MAX],
                    actif=False,
                    cree=0.0,
                    source=Mo.PERSONA,
                    note=occasion,
                )
            )
    return sortie


# ── L'interface unique ───────────────────────────────────────────────────────────────────────────────────────────────
async def toutes(*, propositions: bool = False) -> list[Mo.Automatisation]:
    """Tout ce qui est planifié : automatisations, routines, rappels, minuteurs. Une source en panne est sautée.
    `propositions=True` ajoute les rituels proposés des personas (la page Paramètres seulement, jamais l'outil)."""
    sortie: list[Mo.Automatisation] = list(Mo.charger().values())
    vues = [("routines", depuis_routines), ("minuteurs", depuis_minuteurs)]
    if propositions:
        vues.append(("rituels des personas", depuis_personas))
    for nom, f in vues:
        try:
            sortie += f()
        except Exception as exc:  # noqa: BLE001
            logger.info("automatisations : %s illisibles (%s)", nom, exc)
    try:
        sortie += await depuis_rappels()
    except Exception as exc:  # noqa: BLE001
        logger.info("automatisations : rappels illisibles (%s)", exc)
    return sortie


def prochaine(a: Mo.Automatisation, depuis: dt.datetime | None = None) -> dt.datetime | None:
    if not a.actif or not a.declencheur:
        return None
    try:
        p = D.prochaines(a.declencheur, 1, depuis)
    except D.DeclencheurInvalide:
        return None
    return p[0] if p else None


async def trouver(ref: str) -> Mo.Automatisation | None:
    """Par identifiant (toutes sources), ou par un bout du nom ou de la phrase."""
    ref = (ref or "").strip()
    if not ref:
        return None
    tout = await toutes()
    if hit := next((a for a in tout if a.id == ref), None):
        return hit
    from jarvis_core.socle.util.texte import plier_ascii

    p = plier_ascii(ref)
    hits = [a for a in tout if p and (p in plier_ascii(a.nom) or p in plier_ascii(a.action.texte))]
    return hits[-1] if hits else None


async def basculer(a: Mo.Automatisation, actif: bool) -> tuple[bool, str]:
    """Met en pause ou reprend : une automatisation (son fichier, puis le planificateur), ou une routine (son minuteur
    systemd, exactement comme l'outil `routines`). Les rappels et minuteurs ne se mettent pas en pause."""
    if a.source == Mo.PERSONA:
        return False, "une proposition de persona n'est pas installée : rien à mettre en pause"
    if a.source == Mo.AUTOMATISATIONS:
        tout = Mo.charger()
        if a.id not in tout:
            return False, "automatisation introuvable"
        tout[a.id].actif = actif
        Mo.sauver(tout)
        Mo.noter(a.id, "reprise" if actif else "mise en pause")
        from jarvis_core.automatisation import planificateur

        planificateur.recharger()
        return True, ""
    if a.source == Mo.ROUTINES:
        from jarvis_core.brain import routines as R

        rs = R.charger()
        r = rs.get(a.id)
        if r is None:
            return False, "routine introuvable"
        ok, detail = await R.activer(r, actif)
        if not ok:
            return False, f"minuteur pas changé : {detail}"
        rs[r.id].etat = R.ACTIVE if actif else R.EN_PAUSE
        R.sauver(rs)
        R.noter(r.id, "reprise" if actif else "mise en pause")
        return True, ""
    return (
        False,
        f"un {a.source[:-1]} ne se met pas en pause (outil {'remind' if a.source == Mo.RAPPELS else 'minuteur'})",
    )


async def supprimer(a: Mo.Automatisation) -> tuple[bool, str]:
    """Supprime une automatisation, ou une routine (comme l'outil `routines` : son minuteur systemd, son historique
    reste). L'accord du propriétaire est demandé AVANT, par l'outil."""
    if a.source == Mo.PERSONA:
        return False, "une proposition de persona n'est pas installée : rien à supprimer"
    if a.source == Mo.AUTOMATISATIONS:
        tout = Mo.charger()
        if tout.pop(a.id, None) is None:
            return False, "automatisation introuvable"
        Mo.sauver(tout)
        Mo.noter(a.id, "supprimée")
        from jarvis_core.automatisation import planificateur

        planificateur.recharger()
        return True, ""
    if a.source == Mo.ROUTINES:
        from jarvis_core.brain import routines as R

        rs = R.charger()
        r = rs.get(a.id)
        if r is None:
            return False, "routine introuvable"
        await R.desinstaller(r)
        rs.pop(r.id, None)
        R.sauver(rs)
        R.noter(r.id, "supprimée")
        return True, ""
    return (
        False,
        f"un {a.source[:-1]} ne se supprime pas ici (outil {'remind' if a.source == Mo.RAPPELS else 'minuteur'})",
    )
