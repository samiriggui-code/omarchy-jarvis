"""Le planificateur des automatisations, dans le Core (étape 8B, décision E14 : APScheduler dans jarvis-core).

COUPÉ PAR DÉFAUT : réglage `veilleur.automatisations` (JARVIS_AUTOMATISATIONS, faux). Coupé, `demarrer()` ne fait rien
(APScheduler n'est même pas importé) et l'outil `automatisations` n'est pas offert au cerveau (module coupé).

Allumé : un `AsyncIOScheduler` dans la boucle du Core arme chaque automatisation ACTIVE du fichier (`modele.py`) :
  - `cron:` / `interval:` : récurrentes, rattrapage court (RATTRAPAGE_RECURRENTE_S), une seule exécution à la fois ;
  - `date:` : une seule fois, puis l'automatisation passe inactive ; manquée de plus d'un jour (Core arrêté) : notée
    « manquée » et désarmée ;
  - `evenement:` : le planificateur est abonné au bus `brain/evenements.py` (jamais aux évènements des automatisations).
Les routines, rappels et minuteurs gardent leurs minuteurs systemd (voir `sources.py`) : ils ne passent pas par ici.
"""

from __future__ import annotations

import asyncio
import datetime as dt
import logging
from collections.abc import Awaitable, Callable
from typing import Any

from jarvis_core.automatisation import declencheurs as D
from jarvis_core.automatisation import modele as Mo
from jarvis_core.socle.util.env import lire_bool

logger = logging.getLogger("jarvis.automatisation")

REGLAGE = "JARVIS_AUTOMATISATIONS"


def actif() -> bool:
    return lire_bool(REGLAGE, False)


class Planificateur:
    def __init__(
        self,
        executer: Callable[..., Awaitable[Any]] | None = None,
        fuseau: Any = None,
    ) -> None:
        from jarvis_core.automatisation import execution

        self._executer = executer or execution.executer
        self._fuseau = fuseau
        self._sched: Any = None
        self._taches: set[asyncio.Future[Any]] = set()

    @property
    def en_marche(self) -> bool:
        return self._sched is not None

    def demarrer(self) -> None:
        """Dans la boucle du Core (il faut une boucle asyncio en cours)."""
        from apscheduler.schedulers.asyncio import AsyncIOScheduler

        from jarvis_core.brain import evenements

        self._fuseau = self._fuseau or D.fuseau_local()
        self._sched = AsyncIOScheduler(timezone=self._fuseau)
        self._sched.start()
        self.recharger()
        evenements.abonner(self._sur_evenement)
        logger.info("automatisations : planificateur en marche (%d tâches)", len(self._sched.get_jobs()))

    def arreter(self) -> None:
        from jarvis_core.brain import evenements

        evenements.desabonner(self._sur_evenement)
        if self._sched is not None:
            self._sched.shutdown(wait=False)
            self._sched = None

    def recharger(self, maintenant: dt.datetime | None = None) -> list[str]:
        """Réarme tout d'après le fichier. → les identifiants armés (les évènements n'ont pas de tâche d'horloge)."""
        if self._sched is None:
            return []
        self._sched.remove_all_jobs()
        arme: list[str] = []
        now = maintenant or dt.datetime.now(self._fuseau)
        for a in Mo.charger().values():
            if not a.actif:
                continue
            try:
                d = D.analyser(a.declencheur)
            except D.DeclencheurInvalide as exc:
                logger.info("automatisation %s : déclencheur refusé (%s)", a.id, exc)
                continue
            if d.sorte == D.EVENEMENT:
                continue
            horloge = D.horloge(d, self._fuseau)
            if d.unique:
                quand = horloge.run_date
                if quand < now - dt.timedelta(seconds=D.RATTRAPAGE_UNIQUE_S):
                    self._desarmer(a.id, Mo.MANQUEE, f"prévue {quand:%d/%m %H:%M}, le Core ne tournait pas")
                    continue
            self._sched.add_job(
                self._lancer,
                trigger=horloge,
                args=[a.id],
                id=a.id,
                replace_existing=True,
                coalesce=True,
                max_instances=1,
                misfire_grace_time=D.RATTRAPAGE_UNIQUE_S if d.unique else D.RATTRAPAGE_RECURRENTE_S,
            )
            arme.append(a.id)
        return arme

    def prochaines(self) -> dict[str, dt.datetime | None]:
        if self._sched is None:
            return {}
        return {j.id: j.next_run_time for j in self._sched.get_jobs()}

    def _desarmer(self, aid: str, issue: str, detail: str) -> None:
        tout = Mo.charger()
        if aid in tout:
            tout[aid].actif = False
            Mo.sauver(tout)
        Mo.noter(aid, issue, detail)

    async def _lancer(self, aid: str) -> None:
        a = Mo.charger().get(aid)
        if a is None or not a.actif:
            return
        if D.analyser(a.declencheur).unique:
            self._desarmer(aid, "faite", "une seule fois")  # avant l'exécution : un redémarrage ne la refait pas
        try:
            await self._executer(a)
        except Exception:
            logger.exception("automatisation %s : échec", aid)

    def concernees(self, source: str, type_: str) -> list[Mo.Automatisation]:
        """Les automatisations actives qu'un évènement (source, type) déclenche."""
        if source == D.SOURCE_PROPRE:
            return []
        sortie = []
        for a in Mo.charger().values():
            if not a.actif or not a.declencheur.startswith(f"{D.EVENEMENT}:"):
                continue
            try:
                s, t = D.analyser(a.declencheur).evenement()
            except D.DeclencheurInvalide:
                continue
            if s == source and (not t or t == type_):
                sortie.append(a)
        return sortie

    async def _sur_evenement(self, ev: Any) -> None:
        for a in self.concernees(str(getattr(ev, "source", "")), str(getattr(ev, "type", ""))):
            t = asyncio.ensure_future(self._executer(a))
            self._taches.add(t)
            t.add_done_callback(self._taches.discard)


_PLANIFICATEUR: Planificateur | None = None


def demarrer() -> bool:
    """Au démarrage du Core (`desktop_core.start_background`). Coupé (défaut) : rien, et APScheduler n'est pas importé.
    Ne lève jamais : un planificateur en panne ne bloque pas le démarrage."""
    global _PLANIFICATEUR
    if not actif() or _PLANIFICATEUR is not None:
        return False
    try:
        p = Planificateur()
        p.demarrer()
    except Exception:
        logger.exception("automatisations : planificateur non démarré")
        return False
    _PLANIFICATEUR = p
    return True


def en_marche() -> bool:
    """Le planificateur tourne-t-il dans ce Core (réglage allumé au démarrage) ?"""
    return _PLANIFICATEUR is not None and _PLANIFICATEUR.en_marche


def recharger() -> list[str]:
    """Après une création, une modification ou une suppression (outil `automatisations`, page Paramètres). Arrêté :
    rien. Dans la boucle du Core (la page passe par `ui_hook.call_soon`)."""
    return _PLANIFICATEUR.recharger() if _PLANIFICATEUR is not None else []


def prochaines() -> dict[str, dt.datetime | None]:
    return _PLANIFICATEUR.prochaines() if _PLANIFICATEUR is not None else {}
