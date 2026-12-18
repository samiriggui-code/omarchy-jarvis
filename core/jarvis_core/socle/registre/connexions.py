"""Le registre des connexions (étape 7 du chantier « Jarvis structuré ») : un client par système extérieur.

Chaque connexion a son dossier `core/jarvis_core/connexions/<id>/` : son client (aucun outil du cerveau, aucune règle
de métier), ses tests, et son manifeste `connexion.toml`, lu ici et dont rien n'est recopié :

    [connexion]
    id = "freebox"                       # = le nom du dossier
    nom = "Freebox"
    description = "L'API de la box : …"  # en français, une phrase
    modules = ["cinema"]                 # les modules du registre qui s'en servent
    [besoins]                            # mêmes clés que `module.toml` (socle/registre/modules_sante.py)
    secrets = []  reglages = []  commandes = []  lus = []
    [besoins.option]
    secrets = []  reglages = []  commandes = []
    [sante]
    sondes = ["http:maison.freebox_url/api_version"]   # la même liste fermée que les modules
    [decouverte]
    sources = []

Les besoins, sondes et découvertes sont interprétés par `modules_sante.py`, comme ceux des modules : un manifeste ne
lance jamais de commande libre. Un paquet de connexion peut offrir `details()` (sans rien sonder, jamais un secret) :
la page Paramètres le montre avec l'état (le client MCP y liste ses serveurs déclarés).

    cd core && .venv/bin/python -m jarvis_core.socle.registre.modules      # vérifie modules ET connexions
"""

from __future__ import annotations

import asyncio
import importlib
import logging
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from jarvis_core.socle.registre.modules import Besoins, _besoins

logger = logging.getLogger("jarvis.registre.connexions")

RACINE = Path(__file__).resolve().parents[2] / "connexions"
CLES: dict[str, set[str]] = {
    "connexion": {"id", "nom", "description", "modules"},
    "besoins": {"secrets", "reglages", "commandes", "option", "lus"},
    "option": {"secrets", "reglages", "commandes"},
    "sante": {"sondes"},
    "decouverte": {"sources"},
}
_DERNIERS: dict[str, dict[str, Any]] = {}


@dataclass(frozen=True)
class Connexion:
    id: str
    nom: str
    description: str
    modules: tuple[str, ...] = ()  # les modules du registre qui s'en servent
    besoins: Besoins = Besoins()
    sondes: tuple[str, ...] = ()
    decouverte: tuple[str, ...] = ()


def _textes(d: dict[str, Any], cle: str) -> tuple[str, ...]:
    return tuple(str(x) for x in d.get(cle, ()))


def charger(racine: Path = RACINE) -> tuple[tuple[Connexion, ...], list[str]]:
    """(connexions, erreurs) lues dans `racine/*/connexion.toml`. Un manifeste illisible ne fait pas tomber le Core."""
    import tomllib

    lues: list[Connexion] = []
    erreurs: list[str] = []
    for dossier in sorted(p for p in racine.iterdir() if p.is_dir() and not p.name.startswith(("_", "."))):
        chemin = dossier / "connexion.toml"
        if not chemin.is_file():
            erreurs.append(f"connexions/{dossier.name} : connexion.toml absent")
            continue
        try:
            t = tomllib.loads(chemin.read_text(encoding="utf-8"))
            c = t["connexion"]
            besoins = t.get("besoins") or {}
            inconnues = (
                [f"[{x}]" for x in t if x not in ("connexion", "besoins", "sante", "decouverte")]
                + [f"[connexion] {x}" for x in c if x not in CLES["connexion"]]
                + [
                    f"[{tab}] {x}"
                    for tab in ("besoins", "sante", "decouverte")
                    for x in (t.get(tab) or {})
                    if x not in CLES[tab]
                ]
                + [f"[besoins.option] {x}" for x in (besoins.get("option") or {}) if x not in CLES["option"]]
            )
            if inconnues:
                erreurs.append(f"connexions/{dossier.name}/connexion.toml : clés inconnues {', '.join(inconnues)}")
            if besoins.get("modules"):
                erreurs.append(f"connexions/{dossier.name}/connexion.toml : une connexion ne dépend d'aucun module")
            cx = Connexion(
                str(c["id"]),
                str(c["nom"]),
                str(c["description"]),
                _textes(c, "modules"),
                _besoins(besoins),
                _textes(t.get("sante") or {}, "sondes"),
                _textes(t.get("decouverte") or {}, "sources"),
            )
        except (OSError, tomllib.TOMLDecodeError, KeyError, TypeError, ValueError) as exc:
            erreurs.append(f"connexions/{dossier.name}/connexion.toml illisible : {exc}")
            continue
        if cx.id != dossier.name:
            erreurs.append(f"connexions/{dossier.name}/connexion.toml : déclare l'id « {cx.id} »")
            continue
        lues.append(cx)
    return tuple(lues), erreurs


CONNEXIONS, ERREURS_MANIFESTES = charger()


# ── Lecture ──────────────────────────────────────────────────────────────────────────────────────────────────────────
def connexions() -> tuple[Connexion, ...]:
    return CONNEXIONS


def connexion(id_: str) -> Connexion | None:
    return next((c for c in CONNEXIONS if c.id == id_), None)


def verifier() -> list[str]:
    """Les incohérences des manifestes : secrets, réglages, sondes, découvertes et modules cités existent."""
    from jarvis_core.socle.config import config, secrets
    from jarvis_core.socle.registre import modules as M
    from jarvis_core.socle.registre import modules_sante

    errs = list(ERREURS_MANIFESTES)
    ids = {m.module for m in M.modules()}
    for c in CONNEXIONS:
        b = c.besoins
        if not c.nom.strip() or not c.description.strip():
            errs.append(f"connexion {c.id} : nom ou description vide")
        errs += [
            f"connexion {c.id} : secret inconnu « {x} »" for x in b.secrets + b.option_secrets if x not in secrets.NOMS
        ]
        errs += [
            f"connexion {c.id} : réglage inconnu « {x} »"
            for x in b.reglages + b.option_reglages + b.lus
            if config.reglage(x) is None
        ]
        errs += [f"connexion {c.id} : module inconnu « {x} »" for x in c.modules if x not in ids]
        errs += [f"connexion {c.id} : {e}" for x in c.sondes if (e := modules_sante.valider_sonde(x))]
        errs += [f"connexion {c.id} : {e}" for x in c.decouverte if (e := modules_sante.valider_decouverte(x))]
    return errs


# ── État et santé (comme les modules : rien n'est sondé sans qu'on le demande) ───────────────────────────────────────
def _details(id_: str) -> dict[str, Any]:
    try:
        paquet = importlib.import_module(f"jarvis_core.connexions.{id_}")
        f = getattr(paquet, "details", None)
        return dict(f()) if callable(f) else {}
    except Exception as exc:  # noqa: BLE001 — un détail illisible ne cache pas la connexion
        logger.debug("connexion %s : détails illisibles (%s)", id_, type(exc).__name__)
        return {}


def etat(id_: str) -> dict[str, Any]:
    """Sans rien sonder : les besoins (lus sur place) et le dernier test s'il y en a un."""
    from jarvis_core.socle.registre import modules_sante as S

    c = connexion(id_)
    if c is None:
        raise KeyError(id_)
    bes = S.besoins(c)
    dernier = _DERNIERS.get(id_)
    if dernier and not bes["manquants"]:
        return {**dernier, "besoins": bes}
    return {
        "connexion": id_,
        "etat": S._etat(False, bes, None, bool(c.sondes)),
        "besoins": bes,
        "sondes": [],
        "quand": None,
    }


async def tester(id_: str) -> dict[str, Any]:
    """Les besoins puis les sondes de la connexion (en parallèle, chacune bornée). Le résultat est gardé."""
    from jarvis_core.socle.registre import modules_sante as S

    c = connexion(id_)
    if c is None:
        raise KeyError(id_)
    bes = S.besoins(c)
    sondes: list[dict[str, Any]] = []
    if not bes["manquants"] and c.sondes:
        brut = await asyncio.gather(
            *(asyncio.wait_for(asyncio.to_thread(S._sonder, s), S.DELAI_S + 4) for s in c.sondes),
            return_exceptions=True,
        )
        sondes = [
            s if isinstance(s, dict) else {"sonde": c.sondes[i], "ok": False, "detail": "délai dépassé", "ms": None}
            for i, s in enumerate(brut)
        ]
    res = {
        "connexion": id_,
        "etat": S._etat(False, bes, sondes, bool(c.sondes)),
        "besoins": bes,
        "sondes": sondes,
        "quand": time.time(),
    }
    _DERNIERS[id_] = res
    return res


def etat_connexions() -> list[dict[str, Any]]:
    """Pour l'API et la page Paramètres : chaque connexion, ses besoins, les modules qui s'en servent, son état."""
    from jarvis_core.socle.registre import modules as M

    sortie = []
    for c in CONNEXIONS:
        b = c.besoins
        sortie.append(
            {
                "connexion": c.id,
                "nom": c.nom,
                "description": c.description,
                "modules": [{"module": x, "nom": m.nom if (m := M.module(x)) else x} for x in c.modules],
                "secrets": list(dict.fromkeys(b.secrets + b.option_secrets)),
                "reglages": list(dict.fromkeys(b.reglages + b.option_reglages + b.lus)),
                "sante": etat(c.id),
                "sondes": len(c.sondes),
                "details": _details(c.id),
            }
        )
    return sortie
