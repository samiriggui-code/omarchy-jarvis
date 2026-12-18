"""Ce qui tourne pour rien quand on ne travaille pas (6/11) : Jarvis prévient, et n'arrête qu'après un oui.

Le veilleur (`desktop/proactive.py`) appelle `verifier` toutes les 30 s ; le relevé lui-même n'a lieu que toutes les
5 minutes. On ne travaille pas si le PC est inactif depuis l'attente réglée, ou si aucun projet n'est ouvert.

  Ce qui peut s'arrêter : les piles Docker et les serveurs de dev dont le projet n'est pas ouvert, selon la règle de
  `ressources.py` (Home Assistant, ce qui est hors de ~/Projects et ce qui est protégé n'y sont jamais).
  Ce qui est seulement signalé : un processus qui prend beaucoup de processeur depuis l'attente réglée. Jarvis ne sait
  pas à quoi il sert, il n'en arrête aucun.

La question part en évènement : dite à voix haute, ou gardée pour le retour, et envoyée sur le téléphone avec Oui / Non.
La réponse passe par la file d'accords (`owner_gate`, `accords`), lue ici à chaque appel. Rien n'est arrêté sans ce oui ;
après un non, la même liste n'est pas redemandée avant 24 h ; sans réponse, avant le délai de rappel. Arrêter ne supprime
rien (`docker compose stop`) : l'outil `atelier` relance.
"""
from __future__ import annotations

import asyncio
import logging
import os
import time
from pathlib import Path
from typing import Any

from . import accords, evenements, ressources
from jarvis_core.socle.securite import owner_gate

logger = logging.getLogger("jarvis.ressources_veille")

KIND = "veille_ressources"
INTERVALLE_S = 300.0
QUESTION_TTL_S = 2 * 3600.0
REFUS_S = 24 * 3600.0
SOURCE = "ressources"
_TICK = os.sysconf("SC_CLK_TCK")


def _reglage(var: str, defaut: float) -> float:
    try:
        return float(os.environ.get(var, "").strip() or defaut)
    except ValueError:
        return defaut


def actif() -> bool:
    return os.environ.get("JARVIS_VEILLE_RESSOURCES", "1").strip().lower() not in ("0", "non", "false", "off")


def lire_cpu() -> dict[int, tuple[str, int]]:
    """{pid: (nom, temps de processeur consommé en tics)} depuis /proc."""
    out: dict[int, tuple[str, int]] = {}
    for d in Path("/proc").glob("[0-9]*"):
        try:
            brut = (d / "stat").read_text()
            nom = brut[brut.index("(") + 1:brut.rindex(")")]
            champs = brut[brut.rindex(")") + 2:].split()
            out[int(d.name)] = (nom, int(champs[11]) + int(champs[12]))
        except (OSError, ValueError, IndexError):
            continue
    return out


def gourmands(avant: dict[int, tuple[str, int]], apres: dict[int, tuple[str, int]], duree_s: float, seuil: float) -> dict[str, int]:
    """{nom: % d'un cœur} entre deux relevés, par nom de programme, au-dessus du seuil. Un processus né entre les deux
    relevés compte pour tout son temps ; un PID réutilisé par un autre programme repart de zéro."""
    if duree_s <= 0:
        return {}
    par_nom: dict[str, float] = {}
    for pid, (nom, tics) in apres.items():
        a = avant.get(pid)
        depart = a[1] if a and a[0] == nom else 0
        par_nom[nom] = par_nom.get(nom, 0.0) + max(0, tics - depart) / _TICK / duree_s * 100
    return {n: round(p) for n, p in par_nom.items() if p >= seuil}


def suivre(depuis: dict[str, float], presents: set[str], maintenant: float) -> dict[str, float]:
    """Garde l'heure de première apparition de ce qui est encore là ; ce qui a disparu repart de zéro."""
    return {k: depuis.get(k, maintenant) for k in presents}


def _clair(g: dict[str, int]) -> str:
    return ", ".join(f"{n} ({p} %)" for n, p in sorted(g.items(), key=lambda x: -x[1]))


def message(p: ressources.Proposition | None, g: dict[str, int], minutes: int, *, question: bool) -> str:
    bouts = []
    if p is not None and not p.vide:
        bouts.append(f"Rien n'est en cours et ça tourne pour rien depuis {minutes} minutes : {p.en_clair()}.")
    if g:
        bouts.append(f"Ces programmes prennent du processeur : {_clair(g)}. Je ne les arrête pas de moi-même.")
    if p is not None and not p.vide:
        bouts.append("Je les arrête ? Rien n'est supprimé, ils se relancent tels quels." if question
                     else "Dis-moi si tu veux que je les arrête.")
    return " ".join(bouts)


class Veille:
    def __init__(self) -> None:
        self._lu = -1e12
        self._cpu: dict[int, tuple[str, int]] = {}
        self._cpu_t = 0.0
        self._piles: dict[str, float] = {}
        self._procs: dict[str, float] = {}
        self._dits: dict[str, float] = {}             # empreinte → dernière fois dite
        self._refus: dict[str, float] = {}            # empreinte → heure du non
        self._attente: tuple[str, ressources.Proposition] | None = None   # (empreinte d'accord, ce qu'on arrêtera)

    async def _lire_reponse(self, maintenant: float) -> None:
        if self._attente is None:
            return
        fp, prop = self._attente
        d = accords.pour(KIND, fp)
        if d is not None and d.etat == accords.REFUSEE:
            accords.consommer(d)
            self._refus[prop.empreinte()] = maintenant
            self._attente = None
            logger.info("veille : arrêt refusé (%s)", accords.phrase_decision(d))
        elif owner_gate.authorized(KIND, fp):
            self._attente = None
            res = await ressources.executer(prop)
            evenements.publier(SOURCE, "arretes", "C'est fait : " + " ; ".join(res["arretes"] or ["rien à arrêter"])
                               + (f". {res['rendu_mo']} Mo rendus." if res["rendu_mo"] else "."), 3,
                               cle=f"{SOURCE}:fait:{fp}", telephone=True)
        elif d is None or not d.ouverte():
            self._attente = None                      # expirée ou annulée : le rappel la reposera

    async def verifier(self, inactif_s: float | None, *, maintenant: float | None = None) -> None:
        """`inactif_s` : depuis quand le PC est inactif ; None s'il est utilisé."""
        now = time.monotonic() if maintenant is None else maintenant
        await self._lire_reponse(now)
        if not actif() or now - self._lu < INTERVALLE_S:
            return
        self._lu = now
        attente_s = _reglage("JARVIS_VEILLE_RESSOURCES_MIN", 20.0) * 60
        ouverts = await ressources._ouverts()         # noqa: SLF001
        prop = await ressources.proposer("")
        apres = await asyncio.to_thread(lire_cpu)
        g = gourmands(self._cpu, apres, now - self._cpu_t, _reglage("JARVIS_VEILLE_RESSOURCES_CPU", 50.0)) if self._cpu else {}
        self._cpu, self._cpu_t = apres, now
        self._piles = suivre(self._piles, {p.nom for p in prop.piles} | {f"unites:{s}" for s in prop.unites}, now)
        self._procs = suivre(self._procs, set(g), now)
        if ouverts and (inactif_s is None or inactif_s < attente_s):
            return                                    # on travaille : silence
        mures = {k for k, t in self._piles.items() if now - t >= attente_s}
        p = ressources.Proposition("", prop.mode, [x for x in prop.piles if x.nom in mures], prop.gardees,
                                   {s: u for s, u in prop.unites.items() if f"unites:{s}" in mures})
        lourds = {n: v for n, v in g.items() if now - self._procs[n] >= attente_s}
        if p.vide and not lourds:
            return
        cle = p.empreinte() if not p.vide else "procs:" + ",".join(sorted(lourds))
        rappel_s = _reglage("JARVIS_VEILLE_RESSOURCES_RAPPEL_H", 6.0) * 3600
        if now - self._refus.get(cle, -1e12) < REFUS_S or now - self._dits.get(cle, -1e12) < rappel_s:
            return
        if self._attente is not None and not p.vide and self._attente[1].empreinte() == cle:
            return
        question = not p.vide and p.mode == "demander"
        ident = ""
        if question:
            fp = owner_gate.fingerprint(cle)
            quoi = f"l'arrêt de {p.en_clair()}"
            d = accords.ouvrir(KIND, fp, quoi, source="veille", ttl=QUESTION_TTL_S)
            owner_gate.ask(KIND, fp, quoi)
            ident, self._attente = d.id, (fp, p)
        self._dits[cle] = now
        logger.info("veille : %s", cle[:60])
        evenements.publier(SOURCE, "inutile", message(p, lourds, round(attente_s / 60), question=question), 3,
                           cle=f"{SOURCE}:{cle}", telephone=True, question=question, demande=ident)


veille = Veille()

__all__ = ["KIND", "Veille", "actif", "gourmands", "lire_cpu", "message", "suivre", "veille"]
