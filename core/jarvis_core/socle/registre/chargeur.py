"""Le registre charge les modules (chantier « Jarvis structuré », étape 6A).

Chaque module (`modules/<destination>/<module>/`) donne ses outils par une fonction `setup(ctx)` dans son
`__init__.py` : `ctx.outil(*outils)` enregistre des outils décorés `@tool`. Un fichier d'outils partagé entre plusieurs
modules peut être donné tel quel : `ctx` ne garde que les outils que le manifeste (`module.toml`) range dans CE module,
dans l'ordre du manifeste ; les autres restent à leur module.

Le registre (`modules.py`) découvre les manifestes ; ce fichier importe chaque module ACTIF, appelle son `setup` et
assemble le catalogue des outils, dans l'ordre du registre (destinations, puis modules, puis outils du manifeste).
Un module coupé dans les Paramètres n'est ni importé ni enregistré ; s'il est rallumé, il est chargé au tour suivant.
Le refus à l'appel (`omarchy_tools.garde_module`) reste en filet de sécurité. Un module dont le chargement échoue
manque au catalogue sans faire tomber le cerveau ; `modules.verifier()` le dit (`erreurs()`).

Recharger sans redémarrer (repris d'Octop, `unload_plugin`) : `recharger(id)` purge `sys.modules` sous le préfixe du
paquet du module, refait l'import et `setup(ctx)`, et monte la `revision()` ; le cerveau la voit dans
`omarchy_tools.signature_modules()` et reconstruit ses serveurs au tour suivant (même session). `jarvis module
recharger <id>` tourne dans un AUTRE processus : il dépose une demande (`demander`) que le Core applique au tour suivant
(`appliquer_demandes`). Refusé pour un module du socle (essentiel, ou qui porte un outil du socle toujours chargé). Seul
le paquet du module est relu : un fichier d'outils partagé rangé ailleurs (brain/…) ne l'est pas.
"""

from __future__ import annotations

import dataclasses
import importlib
import logging
import sys
import threading
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from jarvis_core.socle.registre import modules as R

logger = logging.getLogger("jarvis.registre.chargeur")

PAQUET = "jarvis_core.modules"


@dataclass
class Contexte:
    """Ce que `setup(ctx)` reçoit : le module (son manifeste) et l'enregistrement de ses outils."""

    module: R.Module
    _outils: dict[str, Any] = field(default_factory=dict)
    ailleurs: list[str] = field(default_factory=list)  # outils donnés mais rangés dans un autre module
    mal_declares: list[str] = field(default_factory=list)  # sans décorateur @tool

    def outil(self, *outils: Any) -> None:
        """Enregistre un ou plusieurs outils (`@tool`). Ceux d'un autre module (fichier partagé) sont laissés."""
        noms = {o.nom for o in self.module.outils}
        for t in outils:
            nom = getattr(t, "name", None)
            if nom is None:
                self.mal_declares.append(getattr(t, "__name__", repr(t)))
            elif nom in noms:
                self._outils[nom] = t
            else:
                self.ailleurs.append(nom)

    def outils(self) -> list[Any]:
        """Les outils enregistrés, dans l'ordre du manifeste."""
        return [_remplir(self._outils[o.nom]) for o in self.module.outils if o.nom in self._outils]


def _remplir(t: Any) -> Any:
    """%OWNER% oublié dans une description (sans fill()) : rempli ici, sinon le modèle lisait « %OWNER% » tel quel."""
    if "%OWNER%" not in (t.description or ""):
        return t
    from jarvis_core.socle.config.foyer import fill

    return dataclasses.replace(t, description=fill(t.description))


_VERROU = threading.RLock()  # deux fils qui chargent le même module en même temps : l'un attend l'autre
_CHARGES: dict[str, list[Any]] = {}
_CONTEXTES: dict[str, Contexte] = {}
_ERREURS: dict[str, str] = {}


def charger(module_id: str) -> list[Any]:
    """Les outils du module, après l'import de son paquet et l'appel de son `setup` (une seule fois)."""
    with _VERROU:
        if module_id in _CHARGES:
            return _CHARGES[module_id]
        m = R.module(module_id)
        outils: list[Any] = []
        if m is None:
            _ERREURS[module_id] = "module inconnu du registre"
        else:
            ctx = Contexte(m)
            try:
                paquet = importlib.import_module(f"{PAQUET}.{m.destination}.{m.module}")
                setup = getattr(paquet, "setup", None)
                if setup is None:
                    if m.outils:
                        _ERREURS[module_id] = "pas de fonction setup(ctx) dans son __init__.py"
                else:
                    setup(ctx)
                    outils = ctx.outils()
            except Exception as exc:  # un module défaillant n'empêche pas le cerveau de démarrer
                logger.exception("module %s non chargé", module_id)
                _ERREURS[module_id] = f"chargement raté : {exc}"
                outils = []
            if ctx.mal_declares:
                logger.error("outils mal déclarés, écartés : %s", ", ".join(ctx.mal_declares))
            _CONTEXTES[module_id] = ctx
        _CHARGES[module_id] = outils
        return outils


def catalogue(*, tous: bool = False) -> list[Any]:
    """Les outils des modules actifs (tous les modules avec `tous`), dans l'ordre du registre."""
    coupes = frozenset() if tous else R.coupes()
    return [t for m in R.modules() if m.module not in coupes for t in charger(m.module)]


def charges() -> frozenset[str]:
    """Les modules déjà chargés (importés, `setup` appelé)."""
    return frozenset(_CHARGES)


def erreurs() -> list[str]:
    """Ce qui cloche dans le chargement des modules déjà chargés. Liste vide = tout est bon."""
    errs = [f"{m} : {e}" for m, e in _ERREURS.items()]
    for mid, ctx in _CONTEXTES.items():
        errs += [f"{mid} : outil mal déclaré (sans @tool) « {n} »" for n in ctx.mal_declares]
        manquants = [o.nom for o in ctx.module.outils if o.nom not in ctx._outils]
        if manquants and mid not in _ERREURS:
            errs.append(f"{mid} : outils du manifeste que setup() n'enregistre pas : {', '.join(manquants)}")
    rangs = {o.nom for m in R.modules() for o in m.outils}
    hors = sorted({n for ctx in _CONTEXTES.values() for n in ctx.ailleurs} - rangs)
    errs += [f"{n} : outil du code rangé dans aucun module" for n in hors]
    return errs


# ── Recharger sans redémarrer ────────────────────────────────────────────────────────────────────────────────────────
_REVISION = {"n": 0}


def revision() -> int:
    """Monte à chaque rechargement réussi : le cerveau reconstruit ses serveurs quand elle change."""
    return _REVISION["n"]


def refus_rechargement(module_id: str) -> str:
    """« » si le module peut être rechargé, sinon pourquoi."""
    m = R.module(module_id)
    if m is None:
        return f"module inconnu « {module_id[:40]} »"
    if R.essentiel(module_id) or any(R.socle(o.nom) for o in m.outils):
        return f"« {module_id} » est un module du socle : il ne se recharge qu'au redémarrage de Jarvis"
    return ""


def recharger(module_id: str) -> str:
    """Purge le paquet du module, le réimporte, rappelle `setup(ctx)`. « » si tout va bien, sinon la raison."""
    if raison := refus_rechargement(module_id):
        return raison
    m = R.module(module_id)
    assert m is not None
    prefixe = f"{PAQUET}.{m.destination}.{m.module}"
    with _VERROU:
        for nom in [n for n in sys.modules if n == prefixe or n.startswith(prefixe + ".")]:
            del sys.modules[nom]
        importlib.invalidate_caches()
        for d in (_CHARGES, _CONTEXTES, _ERREURS):
            d.pop(module_id, None)
        charger(module_id)
        _REVISION["n"] += 1
        erreur = _ERREURS.get(module_id, "")
    logger.info("module %s rechargé%s", module_id, f" ({erreur})" if erreur else "")
    return erreur


def dossier_demandes() -> Path:
    return Path.home() / ".local/state/jarvis/recharger"


def demander(module_id: str, dossier: Path | None = None) -> str:
    """Pour la CLI : dépose la demande (le Core la prend au tour suivant). « » si déposée, sinon la raison."""
    if raison := refus_rechargement(module_id):
        return raison
    d = dossier or dossier_demandes()
    d.mkdir(parents=True, exist_ok=True)
    (d / module_id).write_text("", encoding="utf-8")
    return ""


def appliquer_demandes(dossier: Path | None = None) -> list[str]:
    """Dans le Core : recharge les modules demandés (chaque demande est consommée). Rend les modules rechargés."""
    d = dossier or dossier_demandes()
    faits: list[str] = []
    for f in sorted(d.iterdir()) if d.is_dir() else []:
        if not f.is_file():
            continue
        try:
            f.unlink()  # la demande est consommée, rechargement réussi ou non
        except OSError as exc:
            logger.warning("demande de rechargement %s illisible (%s)", f.name, type(exc).__name__)
            continue
        if raison := recharger(f.name):
            logger.warning("rechargement de %s : %s", f.name, raison)
        else:
            faits.append(f.name)
    return faits
