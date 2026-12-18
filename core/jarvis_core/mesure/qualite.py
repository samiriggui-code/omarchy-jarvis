"""Ce qu'un tour laisse voir de sa réussite (brique B16 de docs/FEUILLE-DE-ROUTE-MOTEUR.md).

Personne ne note les réponses de Jarvis. Mais les journaux portent déjà des signes : la personne redit sa phrase,
commence la suivante par « non », coupe la parole ; un outil échoue ; Jarvis répond qu'il n'arrive pas à joindre son
moteur. `noter()` les relève sur des tours déjà reliés (`traces.relier`) et pose sur chacun :

    signaux   la liste des signes vus : conteste, redit, coupe, outil_en_erreur, panne, sans_reponse
    issue     « rate »        un signe franc : contesté, en panne, ou resté sans réponse
              « douteux »     seulement des signes faibles : redit, coupé, un outil en erreur
              « sans_signal » rien n'a été vu (ce n'est pas une preuve de réussite)
              « interne »     la demande n'était pas la phrase de quelqu'un (étape d'un brief, clic dans l'interface)

Tout se calcule APRÈS coup, à la lecture des journaux : rien n'est ajouté au chemin d'un tour. Les mots et les délais
sont des données (`qualite.toml`), calibrées sur le fil réel. C'est le signal qui manque à OpenJarvis : sa boucle
d'apprentissage attend une note que rien ne pose.
"""

from __future__ import annotations

import bisect
import difflib
import logging
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from jarvis_core.mesure.traces import Tour, lire_lignes
from jarvis_core.socle.util.texte import plier

logger = logging.getLogger("jarvis.mesure")

REGLES_FICHIER = Path(__file__).resolve().parent / "qualite.toml"

RATE, DOUTEUX, SANS_SIGNAL, INTERNE = "rate", "douteux", "sans_signal", "interne"
CONTESTE, REDIT, COUPE, OUTIL, PANNE, SANS_REPONSE = (
    "conteste",
    "redit",
    "coupe",
    "outil_en_erreur",
    "panne",
    "sans_reponse",
)
FRANCS = frozenset({CONTESTE, PANNE, SANS_REPONSE})  # un seul suffit pour dire « raté »
# La parole de Jarvis coupée : l'évènement `speak_end` du journal de la voix (boucle/journal_voix.py) avec `cut` vrai.
# `pipecat_interruption` n'est pas retenu : mesuré le 21 nov. 2026, il se déclenche 185 fois en un jour d'essais.
FIN_DE_PAROLE, COUPEE = "speak_end", "cut"

_CROCHET = re.compile(r"\s*\[[^\]]*\]\s*")  # le contexte que le Core met devant la phrase (« [Voix reconnue : …] »)


@dataclass(frozen=True)
class Regles:
    suite_s: float = 180.0
    coupure_s: float = 45.0
    repetition: float = 0.8
    repetition_min: int = 12
    interne: tuple[str, ...] = ("[consigne interne", "▸")
    conteste: tuple[str, ...] = ()
    conteste_hors_question: tuple[str, ...] = ()  # « non… » : seulement si Jarvis n'avait pas posé de question
    conteste_sauf: tuple[str, ...] = ()  # « non merci », « non c'est bon » : tout va bien
    panne: tuple[str, ...] = ()
    outil_debuts: tuple[str, ...] = ()
    outil_contient: tuple[str, ...] = ()
    outil_motifs: tuple[re.Pattern[str], ...] = ()


def charger_regles(chemin: Path = REGLES_FICHIER) -> Regles:
    """Les règles du fichier ; lève ValueError s'il est faux (liste qui n'en est pas une, motif cassé, délai négatif)."""
    import tomllib

    doc = tomllib.loads(chemin.read_text(encoding="utf-8"))

    def textes(section: str, cle: str = "debuts") -> tuple[str, ...]:
        v = doc.get(section, {}).get(cle, [])
        if not isinstance(v, list) or not all(isinstance(x, str) and x for x in v):
            raise ValueError(f"[{section}] {cle} : une liste de textes non vides")
        return tuple(plier(x) for x in v)

    f = doc.get("fenetres", {})
    nombres = {k: f.get(k, d) for k, d in (("suite_s", 180.0), ("coupure_s", 45.0), ("repetition", 0.8))}
    if any(isinstance(v, bool) or not isinstance(v, (int, float)) or v <= 0 for v in nombres.values()):
        raise ValueError("[fenetres] : des nombres positifs")
    mini = f.get("repetition_min", 12)
    if isinstance(mini, bool) or not isinstance(mini, int) or mini < 1:
        raise ValueError("[fenetres] repetition_min : un entier d'au moins 1")
    try:
        motifs = tuple(re.compile(m) for m in doc.get("outil_en_erreur", {}).get("motifs", []))
    except (re.error, TypeError) as exc:
        raise ValueError(f"[outil_en_erreur] motifs : {exc}") from exc
    return Regles(
        float(nombres["suite_s"]), float(nombres["coupure_s"]), float(nombres["repetition"]), mini,
        textes("interne"), textes("conteste"), textes("conteste", "debuts_hors_question"), textes("conteste", "sauf"),
        textes("panne"),
        textes("outil_en_erreur"), textes("outil_en_erreur", "contient"), motifs,
    )  # fmt: skip


def regles_ou_defauts(chemin: Path = REGLES_FICHIER) -> Regles:
    """Les règles du fichier ; illisible ou faux : celles du code (aucun mot : seuls les signes sûrs sont relevés)."""
    try:
        return charger_regles(chemin)
    except (OSError, ValueError, TypeError) as exc:
        logger.warning("qualité · %s illisible (%s) : règles par défaut", chemin.name, exc)
        return Regles()


REGLES = regles_ou_defauts()


def phrase(demande: str) -> str:
    """La phrase dite ou tapée, sans le contexte entre crochets que le Core met devant, pliée (ni accents ni majuscules)."""
    texte = demande or ""
    while (m := _CROCHET.match(texte)) and m.end() < len(texte):
        texte = texte[m.end() :]
    return " ".join(plier(texte).split())


def phrase_lisible(demande: str) -> str:
    """La phrase telle qu'elle a été dite, sans le contexte entre crochets (pour la montrer, pas pour la comparer)."""
    texte = demande or ""
    while (m := _CROCHET.match(texte)) and m.end() < len(texte):
        texte = texte[m.end() :]
    return " ".join(texte.split())


def interne(t: Tour, r: Regles = REGLES) -> bool:
    """La demande n'est pas la phrase de quelqu'un : une consigne que le Core s'envoie, un clic dans l'interface."""
    brut = " ".join(plier(t.demande).split())
    return brut.startswith(r.interne)


def outil_en_erreur(resultat: str, erreur: bool = False, r: Regles = REGLES) -> bool:
    """Le journal le dit (`erreur`, quand `memoire.traces` est allumé), ou le résultat a la forme d'un échec."""
    if erreur:
        return True
    texte = " ".join(plier(resultat).split())
    return bool(
        texte
        and (
            texte.startswith(r.outil_debuts)
            or any(c in texte for c in r.outil_contient)
            or any(m.search(texte) for m in r.outil_motifs)
        )
    )


def _redit(a: str, b: str, r: Regles) -> bool:
    return len(a) >= r.repetition_min and difflib.SequenceMatcher(None, a, b).ratio() >= r.repetition


def signaux(t: Tour, suivant: Tour | None, coupures: list[float], r: Regles = REGLES) -> list[str]:
    """Les signes vus sur CE tour : dans le tour lui-même, dans la demande qui le suit, dans le journal de la voix."""
    vus: list[str] = []
    if not t.reponse.strip():
        vus.append(SANS_REPONSE)
    elif plier(t.reponse).lstrip().startswith(r.panne) and r.panne:
        vus.append(PANNE)
    if any(outil_en_erreur(o.resultat, o.erreur, r) for o in t.outils):
        vus.append(OUTIL)
    debut = t.ts - (t.duree_ms or 0) / 1000 - 1.0  # la parole peut commencer avant la fin du tour (voix en flux)
    fin = t.ts + r.coupure_s
    if (
        suivant is not None
        and suivant.session == t.session
        and suivant.ts - t.ts <= r.suite_s
        and not interne(suivant, r)
    ):
        apres = phrase(suivant.demande)
        question = t.reponse.rstrip().endswith("?")  # Jarvis demandait quelque chose : « non » est une réponse
        marques = r.conteste if question else (*r.conteste, *r.conteste_hors_question)
        en_mots = " ".join(re.findall(r"[\w']+", apres)) + " "  # sans ponctuation : « non c parfait, merci »
        tout_va_bien = bool(r.conteste_sauf) and en_mots.startswith(tuple(x + " " for x in r.conteste_sauf))
        if marques and not tout_va_bien and (apres + " ").startswith(marques):
            vus.append(CONTESTE)
        elif _redit(phrase(t.demande), apres, r):
            vus.append(REDIT)
    if suivant is not None:
        fin = min(fin, suivant.ts)
    i = bisect.bisect_left(coupures, debut)
    if i < len(coupures) and coupures[i] <= fin:
        vus.append(COUPE)
    return vus


def issue(vus: list[str]) -> str:
    if FRANCS & set(vus):
        return RATE
    return DOUTEUX if vus else SANS_SIGNAL


def heures_des_coupures(lignes: list[dict[str, Any]]) -> list[float]:
    """Les instants où quelqu'un a coupé la parole à Jarvis, d'après le journal de la voix (triés)."""
    return sorted(
        float(x["t"])
        for x in lignes
        if x.get("ev") == FIN_DE_PAROLE and x.get(COUPEE) is True and isinstance(x.get("t"), (int, float))
    )


def noter(tours: list[Tour], coupures: list[float] | None = None, r: Regles = REGLES) -> list[Tour]:
    """Pose `signaux` et `issue` sur chaque tour (la liste est rendue, et modifiée en place). Les tours sont dans
    l'ordre du temps ; `coupures` : `heures_des_coupures(...)`, ou rien si le journal de la voix n'est pas lu."""
    coupures = coupures or []
    for i, t in enumerate(tours):
        if interne(t, r):
            t.signaux, t.issue = [], INTERNE
            continue
        suivant = tours[i + 1] if i + 1 < len(tours) else None
        t.signaux = signaux(t, suivant, coupures, r)
        t.issue = issue(t.signaux)
    return tours


def journal_voix_par_defaut() -> Path:
    return Path.home() / ".local/state/jarvis/voix.jsonl"


def noter_depuis_les_journaux(tours: list[Tour], voix: Path | None = None) -> list[Tour]:
    """`noter` avec les coupures de parole lues dans le journal de la voix de la machine."""
    return noter(tours, heures_des_coupures(lire_lignes(voix or journal_voix_par_defaut())))
