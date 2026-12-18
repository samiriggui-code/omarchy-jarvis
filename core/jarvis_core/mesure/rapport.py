"""Le rapport des mesures (brique B18 de docs/FEUILLE-DE-ROUTE-MOTEUR.md) : `jarvis mesures`.

Durée, coût et réussite, pour l'ensemble et par modèle, par origine et par outil, sur une période. Tout vient des
tours reliés (`traces.charger`) et notés (`qualite.noter`) : le rapport ne lit aucun journal lui-même et n'en écrit
aucun. Il ne montre jamais le texte d'une demande ; `--cherche` le fait, à la demande, sur le terminal de qui lance.

    jarvis mesures                    les 30 derniers jours
    jarvis mesures --jours 7 --json   une semaine, en JSON
    jarvis mesures --cherche "plex"   reconstruit la base de recherche, puis cherche ces mots dans les tours

C'est ce que `docs/mesures/latence-2026-10-13.md` avait fait à la main.
"""

from __future__ import annotations

import argparse
import json
import math
import time
from collections import Counter, defaultdict
from collections.abc import Callable, Sequence
from dataclasses import asdict, dataclass
from datetime import datetime
from typing import Any

from jarvis_core.mesure import qualite, traces
from jarvis_core.mesure.traces import Tour

JOURS_DEFAUT = 30
OUTILS_MONTRES = 15


def centile(valeurs: Sequence[float], q: float) -> float | None:
    """Le centile `q` (0 à 100) par interpolation ; None sans valeur."""
    if not valeurs:
        return None
    tri = sorted(valeurs)
    place = (len(tri) - 1) * q / 100
    bas, haut = math.floor(place), math.ceil(place)
    return tri[bas] + (tri[haut] - tri[bas]) * (place - bas)


@dataclass(frozen=True)
class Ligne:
    nom: str
    tours: int  # tours jugés (les tours internes n'entrent pas)
    rates: int
    douteux: int
    duree_p50_s: float | None  # le travail du cerveau
    duree_p90_s: float | None
    voix_p50_s: float | None  # de la fin de la phrase au premier son
    voix_p90_s: float | None
    cout_usd: float
    cout_moyen_usd: float | None
    appels: int | None = None  # pour un outil : ses appels, et ceux en erreur
    en_erreur: int | None = None


def _arrondi(v: float | None, n: int = 2) -> float | None:
    return None if v is None else round(v, n)


def ligne(nom: str, tours: list[Tour], appels: int | None = None, en_erreur: int | None = None) -> Ligne:
    durees = [t.duree_ms / 1000 for t in tours if t.duree_ms is not None]
    voix = [t.voix_s for t in tours if t.voix_s is not None]
    couts = [t.cout for t in tours if t.cout is not None]
    return Ligne(
        nom=nom,
        tours=len(tours),
        rates=sum(1 for t in tours if t.issue == qualite.RATE),
        douteux=sum(1 for t in tours if t.issue == qualite.DOUTEUX),
        duree_p50_s=_arrondi(centile(durees, 50)),
        duree_p90_s=_arrondi(centile(durees, 90)),
        voix_p50_s=_arrondi(centile(voix, 50)),
        voix_p90_s=_arrondi(centile(voix, 90)),
        cout_usd=round(sum(couts), 4),
        cout_moyen_usd=_arrondi(sum(couts) / len(couts), 4) if couts else None,
        appels=appels,
        en_erreur=en_erreur,
    )


def _par(tours: list[Tour], cle: Callable[[Tour], str]) -> list[Ligne]:
    groupes: dict[str, list[Tour]] = defaultdict(list)
    for t in tours:
        groupes[cle(t) or "inconnu"].append(t)
    return sorted((ligne(nom, g) for nom, g in groupes.items()), key=lambda x: -x.tours)


def nom_court(outil: str) -> str:
    """mcp__socle__screen_look → screen_look : un outil garde sa ligne quand son serveur change de nom."""
    return outil.rsplit("__", 1)[-1] if outil.startswith("mcp__") else outil


def _par_outil(tours: list[Tour]) -> list[Ligne]:
    """Un tour compte une fois pour chaque outil dont il s'est servi ; les appels et les erreurs sont comptés à part."""
    groupes: dict[str, list[Tour]] = defaultdict(list)
    appels: Counter[str] = Counter()
    erreurs: Counter[str] = Counter()
    for t in tours:
        for nom in {nom_court(o.nom) for o in t.outils}:
            groupes[nom].append(t)
        for o in t.outils:
            appels[nom_court(o.nom)] += 1
            erreurs[nom_court(o.nom)] += qualite.outil_en_erreur(o.resultat, o.erreur)
    return sorted((ligne(n, g, appels[n], erreurs[n]) for n, g in groupes.items()), key=lambda x: -(x.appels or 0))


def rapport(tours: list[Tour], jours: int = JOURS_DEFAUT, maintenant: float | None = None) -> dict[str, Any]:
    """Le rapport de la période (les `jours` derniers jours jusqu'à `maintenant`), prêt à être montré ou écrit en JSON."""
    fin = time.time() if maintenant is None else maintenant
    debut = fin - jours * 86400
    periode = [t for t in tours if debut <= t.ts <= fin]
    juges = [t for t in periode if t.issue != qualite.INTERNE]
    return {
        "periode": {"jours": jours, "du": _jour(debut), "au": _jour(fin)},
        "tours": len(periode),
        "internes": len(periode) - len(juges),
        "relies": dict(Counter(t.relie_par or "rien" for t in periode)),
        "signaux": dict(Counter(s for t in juges for s in t.signaux).most_common()),
        "ensemble": asdict(ligne("ensemble", juges)),
        "par_modele": [asdict(x) for x in _par(juges, lambda t: t.modele)],
        "par_origine": [asdict(x) for x in _par(juges, lambda t: t.origine.split(":", 1)[0])],
        "par_outil": [asdict(x) for x in _par_outil(juges)],
    }


def _jour(ts: float) -> str:
    return datetime.fromtimestamp(ts).strftime("%Y-%m-%d")


# ── Le rendu sur le terminal ─────────────────────────────────────────────────────────────────────────────────────────
def _pourcent(n: int, sur: int) -> str:
    return f"{100 * n / sur:.1f} %".replace(".", ",") if sur else "-"


def _secondes(v: float | None) -> str:
    return f"{v:.1f} s".replace(".", ",") if v is not None else "-"


def _tableau(titre: str, lignes: list[dict[str, Any]], outil: bool = False) -> list[str]:
    if not lignes:
        return []
    entete = (
        f"{'':<28} {'tours':>6} {'ratés':>8} {'douteux':>8} {'durée p50':>10} {'p90':>8} {'voix p50':>9} {'coût $':>9}"
    )
    if outil:
        entete += f" {'appels':>7} {'erreurs':>8}"
    sortie = ["", titre, entete]
    for x in lignes:
        rang = (
            f"{x['nom'][:28]:<28} {x['tours']:>6} {_pourcent(x['rates'], x['tours']):>8} "
            f"{_pourcent(x['douteux'], x['tours']):>8} {_secondes(x['duree_p50_s']):>10} {_secondes(x['duree_p90_s']):>8} "
            f"{_secondes(x['voix_p50_s']):>9} {f'{x["cout_usd"]:.2f}'.replace('.', ','):>9}"
        )
        if outil:
            rang += f" {x['appels']:>7} {x['en_erreur']:>8}"
        sortie.append(rang)
    return sortie


def texte(r: dict[str, Any]) -> str:
    """Le rapport en clair, pour le terminal."""
    p = r["periode"]
    sortie = [
        f"Mesures de Jarvis, du {p['du']} au {p['au']} ({p['jours']} jours)",
        f"{r['tours']} tours, dont {r['internes']} internes (étapes d'un brief, clics), qui ne sont pas jugés.",
    ]
    if not r["tours"]:
        return "\n".join([*sortie, "Aucun tour sur cette période."])
    relies = r["relies"]
    sortie.append(
        "Journaux reliés : "
        + ", ".join(f"{n} par {'identifiant' if k == 'id' else k}" for k, n in relies.items() if k != "rien")
        + (f", {relies['rien']} sans consommation ni latence" if relies.get("rien") else "")
        + "."
    )
    if r["signaux"]:
        sortie.append("Signes relevés : " + ", ".join(f"{k} {n}" for k, n in r["signaux"].items()) + ".")
    sortie += _tableau("Ensemble", [r["ensemble"]])
    sortie += _tableau("Par modèle", r["par_modele"])
    sortie += _tableau("Par origine", r["par_origine"])
    outils = r["par_outil"]
    sortie += _tableau(
        f"Par outil (les {min(OUTILS_MONTRES, len(outils))} plus appelés sur {len(outils)})",
        outils[:OUTILS_MONTRES],
        outil=True,
    )
    sortie += [
        "",
        "« raté » : contesté à la phrase suivante, en panne, ou sans réponse. « douteux » : redit, coupé, ou un outil en",
        "erreur. L'absence de signe n'est pas une preuve de réussite. Durée : le travail du cerveau. Voix : de la fin",
        "de la phrase au premier son. Coût : l'équivalent au tarif de l'API, pour les tours où le journal le donne.",
        "Origine « inconnu » : le tour n'est pas dans le journal de latence (interface, messagerie) et le fil ne dit",
        "pas d'où il vient tant que memoire.traces est coupé.",
    ]
    return "\n".join(sortie)


def _resultats(lignes: list[dict[str, Any]]) -> str:
    if not lignes:
        return "Aucun tour ne contient ces mots."
    sortie = []
    for x in lignes:
        quand = datetime.fromtimestamp(x["ts"]).strftime("%d/%m %H:%M")
        sortie.append(f"{quand}  {x['issue'] or '-':<11} {qualite.phrase_lisible(x['demande'])[:100]}")
    return "\n".join(sortie)


def main(argv: Sequence[str] | None = None) -> int:
    """`jarvis mesures` : le rapport, ou une recherche dans les tours."""
    a = argparse.ArgumentParser(prog="jarvis mesures", description="durée, coût et réussite des tours de Jarvis")
    a.add_argument("--jours", type=int, default=JOURS_DEFAUT, help=f"période, en jours (défaut : {JOURS_DEFAUT})")
    a.add_argument("--json", action="store_true", help="le rapport en JSON")
    a.add_argument(
        "--cherche", metavar="MOTS", help="reconstruit la base de recherche et cherche ces mots dans les tours"
    )
    args = a.parse_args(argv)
    if args.jours < 1:
        a.error("--jours : au moins 1")
    tours = qualite.noter_depuis_les_journaux(traces.charger())
    if args.cherche:
        base = traces.construire(tours)
        print(_resultats(traces.chercher(args.cherche, base)))
        return 0
    r = rapport(tours, args.jours)
    print(json.dumps(r, ensure_ascii=False, indent=1) if args.json else texte(r))
    return 0
