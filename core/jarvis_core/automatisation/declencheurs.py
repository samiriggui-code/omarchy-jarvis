"""Le déclencheur d'une automatisation : UNE chaîne, quatre sortes (étape 8B, idée reprise d'Octop `infra/cron/trigger.py`).

    cron:<min> <heure> <jour du mois> <mois> <jour de semaine>   « cron:0 7 * * 1-5 » (jours Unix : 0 et 7 = dimanche)
    interval:<durée>                                             « interval:90 » (secondes), « interval:15m », « interval:1h30m », « interval:2j »
    date:<iso>                                                   « date:2026-11-18T07:00 » (une seule fois ; heure locale sans fuseau)
    evenement:<source>[/<type>]                                  un évènement du bus `brain/evenements.py` (« evenement:plex/hors_ligne »)

Les trois premières sont traduites en déclencheurs d'APScheduler 3 (importé seulement quand on en a besoin) :
  - le fuseau est celui de la machine (`fuseau_local`), passé explicitement (le piège du fuseau d'Octop) ;
  - les jours de semaine Unix (0-7) sont traduits en noms : APScheduler compte 0 = lundi ;
  - jour du mois ET jour de semaine se combinent (« et », comme APScheduler et systemd), pas « ou » comme le cron Unix ;
  - `interval:0` (une boucle folle) et un intervalle de moins de 60 s sont refusés.
`evenement:` n'a pas d'horloge : c'est le planificateur qui s'abonne au bus. Une automatisation ne se déclenche jamais
sur un évènement publié par une automatisation (source « automatisation ») : pas de boucle.

`depuis_oncalendar` lit les horaires que `brain/routines.py` écrit pour systemd (`horaire()`), pour les montrer dans ce
même modèle ; l'expression systemd reste la seule qui arme la routine.
"""

from __future__ import annotations

import datetime as dt
import re
from dataclasses import dataclass
from typing import Any

CRON, INTERVALLE, DATE, EVENEMENT = "cron", "interval", "date", "evenement"
SORTES = (CRON, INTERVALLE, DATE, EVENEMENT)
INTERVALLE_MIN_S = 60
# Rattrapage après une coupure (repris d'Octop) : une récurrente rattrape une courte panne, la suivante couvre le reste ;
# une tâche unique n'a pas de « suivante » : un jour de marge avant de la dire manquée.
RATTRAPAGE_RECURRENTE_S = 60
RATTRAPAGE_UNIQUE_S = 24 * 3600
SOURCE_PROPRE = "automatisation"  # la source des évènements publiés par les automatisations elles-mêmes

_JOURS_UNIX = ("sun", "mon", "tue", "wed", "thu", "fri", "sat", "sun")
_JDS = re.compile(r"(?P<debut>\*|\d+)(?:-(?P<fin>\d+))?(?:/(?P<pas>\d+))?")
_DUREE = re.compile(r"(\d+)\s*(j|d|h|m|min|s)?")
_UNITES = {"j": 86400, "d": 86400, "h": 3600, "m": 60, "min": 60, "s": 1, None: 1}
_ID_EVENEMENT = re.compile(r"[a-z0-9_]{1,40}")


class DeclencheurInvalide(ValueError):
    """La chaîne ne décrit pas un déclencheur valable ; le message dit quoi corriger."""


@dataclass(frozen=True)
class Declencheur:
    sorte: str
    valeur: str

    @property
    def texte(self) -> str:
        return f"{self.sorte}:{self.valeur}"

    @property
    def unique(self) -> bool:
        return self.sorte == DATE

    def evenement(self) -> tuple[str, str]:
        """(source, type) d'un déclencheur `evenement:` ; type vide = tous les types de cette source."""
        source, _, type_ = self.valeur.partition("/")
        return source, type_


def fuseau_local() -> Any:
    """Le fuseau de la machine (tzlocal, dépendance d'APScheduler) ; repli : celui que donne Python."""
    try:
        from tzlocal import get_localzone

        return get_localzone()
    except Exception:  # noqa: BLE001 — sans tzlocal : le décalage local du moment
        return dt.datetime.now().astimezone().tzinfo


def duree_s(texte: str) -> int:
    """« 90 » → 90 ; « 15m » → 900 ; « 1h30m » → 5400 ; « 2j » → 172800. Lève DeclencheurInvalide."""
    t = re.sub(r"\s+", "", str(texte or "").lower())
    if not t or not re.fullmatch(r"(?:\d+(?:j|d|h|min|m|s)?)+", t):
        raise DeclencheurInvalide(f"durée illisible « {texte} » (exemples : 90, 15m, 1h30m, 2j)")
    total = sum(int(n) * _UNITES[u or None] for n, u in _DUREE.findall(t))
    return total


def _jours_unix(expr: str) -> str:
    """Jours de semaine Unix (0-7) → noms, sans ambiguïté pour APScheduler 3 (repris d'Octop)."""
    sortie: list[str] = []
    for item in expr.split(","):
        m = _JDS.fullmatch(item)
        if m is None:
            sortie.append(item)
            continue
        debut_t, fin_t, pas_t = m.group("debut"), m.group("fin"), m.group("pas")
        if debut_t == "*" and pas_t is None:
            sortie.append("*")
            continue
        debut = 0 if debut_t == "*" else int(debut_t)
        fin = int(fin_t) if fin_t is not None else (7 if pas_t is not None else debut)
        pas = int(pas_t) if pas_t is not None else 1
        if not (0 <= debut <= 7 and 0 <= fin <= 7):
            raise DeclencheurInvalide("jour de semaine entre 0 et 7 (0 et 7 = dimanche)")
        if debut > fin or pas <= 0:
            raise DeclencheurInvalide("plage de jours de semaine invalide")
        for j in range(debut, fin + 1, pas):
            if (nom := _JOURS_UNIX[j]) not in sortie:
                sortie.append(nom)
    return ",".join(sortie)


def analyser(chaine: str) -> Declencheur:
    """La chaîne → Declencheur, vérifié (l'horloge d'APScheduler est construite pour les trois sortes à heure)."""
    brut = str(chaine or "").strip()
    sorte, deux_points, valeur = brut.partition(":")
    sorte, valeur = sorte.strip().lower(), valeur.strip()
    if not deux_points or sorte not in SORTES:
        raise DeclencheurInvalide(f"déclencheur « {brut[:60]} » : il commence par {', '.join(s + ':' for s in SORTES)}")
    if not valeur:
        raise DeclencheurInvalide(f"déclencheur « {brut[:60]} » : rien après « {sorte}: »")
    if sorte == EVENEMENT:
        source, _, type_ = valeur.partition("/")
        if not _ID_EVENEMENT.fullmatch(source) or (type_ and not _ID_EVENEMENT.fullmatch(type_)):
            raise DeclencheurInvalide("evenement:<source>[/<type>], en minuscules (« evenement:plex/hors_ligne »)")
        if source == SOURCE_PROPRE:
            raise DeclencheurInvalide("une automatisation ne se déclenche pas sur les évènements des automatisations")
        return Declencheur(sorte, valeur)
    if sorte == INTERVALLE:
        n = duree_s(valeur)
        if n < INTERVALLE_MIN_S:
            raise DeclencheurInvalide(f"intervalle d'au moins {INTERVALLE_MIN_S} secondes")
        d = Declencheur(sorte, valeur)
    elif sorte == CRON:
        champs = valeur.split()
        if len(champs) != 5:
            raise DeclencheurInvalide("cron : cinq champs (minute heure jour-du-mois mois jour-de-semaine)")
        d = Declencheur(sorte, " ".join(champs))
    else:
        d = Declencheur(sorte, valeur)
    horloge(d)  # lève DeclencheurInvalide si APScheduler n'en veut pas
    return d


def horloge(d: Declencheur, fuseau: Any = None, debut: dt.datetime | None = None) -> Any:
    """Le déclencheur d'APScheduler (CronTrigger, IntervalTrigger, DateTrigger). `debut` : origine d'un intervalle
    (défaut : maintenant). Un `evenement:` n'a pas d'horloge : DeclencheurInvalide."""
    from apscheduler.triggers.cron import CronTrigger
    from apscheduler.triggers.date import DateTrigger
    from apscheduler.triggers.interval import IntervalTrigger

    tz = fuseau or fuseau_local()
    try:
        if d.sorte == INTERVALLE:
            n = duree_s(d.valeur)
            return IntervalTrigger(
                seconds=n, timezone=tz, start_date=(debut + dt.timedelta(seconds=n)) if debut else None
            )
        if d.sorte == CRON:
            champs = d.valeur.split()
            champs[4] = _jours_unix(champs[4])
            return CronTrigger.from_crontab(" ".join(champs), timezone=tz)
        if d.sorte == DATE:
            return DateTrigger(run_date=dt.datetime.fromisoformat(d.valeur), timezone=tz)
    except DeclencheurInvalide:
        raise
    except (ValueError, TypeError) as exc:
        raise DeclencheurInvalide(f"déclencheur « {d.texte[:60]} » illisible : {exc}") from exc
    raise DeclencheurInvalide(f"un déclencheur {d.sorte}: n'a pas d'horloge")


def prochaines(chaine: str, n: int = 3, depuis: dt.datetime | None = None, fuseau: Any = None) -> list[dt.datetime]:
    """Les `n` prochaines échéances strictement après `depuis` (défaut : maintenant), comme « Next elapse » de systemd.
    Vide pour un évènement ou une date passée."""
    d = analyser(chaine)
    if d.sorte == EVENEMENT:
        return []
    tz = fuseau or fuseau_local()
    maintenant = depuis or dt.datetime.now(tz)
    if maintenant.tzinfo is None:
        maintenant = maintenant.replace(tzinfo=tz)
    h = horloge(d, tz, debut=maintenant if d.sorte == INTERVALLE else None)
    origine = maintenant
    maintenant += dt.timedelta(microseconds=1)  # strictement après : l'échéance de cet instant même est passée
    sortie: list[dt.datetime] = []
    prec: dt.datetime | None = None
    while len(sortie) < n:
        suivante = h.get_next_fire_time(prec, maintenant)
        if suivante is None or (prec is not None and suivante <= prec):
            break
        if suivante > origine:
            sortie.append(suivante)
        prec = maintenant = suivante
        if d.unique:
            break
    return sortie


def decrire(chaine: str) -> str:
    """Le déclencheur dit en français, pour un compte rendu ou une consigne (« tous les jours à 7 h »…)."""
    try:
        d = analyser(chaine)
    except DeclencheurInvalide:
        return str(chaine or "")
    if d.sorte == INTERVALLE:
        n = duree_s(d.valeur)
        h, reste = divmod(n, 3600)
        m = reste // 60
        return "toutes les " + (" ".join(([f"{h} h"] if h else []) + ([f"{m} min"] if m else [])) or f"{n} s")
    if d.sorte == DATE:
        t = dt.datetime.fromisoformat(d.valeur)
        return f"le {t.day}/{t.month} à {t.hour} h" + (f" {t.minute:02d}" if t.minute else "")
    if d.sorte == EVENEMENT:
        source, type_ = d.evenement()
        return f"à chaque évènement « {source}{'/' + type_ if type_ else ''} »"
    return f"selon l'horaire cron « {d.valeur} »"


# ── Les horaires des routines (systemd OnCalendar, écrits par brain/routines.horaire) ──────────────────────────────
_SYSTEMD_JOURS = {"Mon": "mon", "Tue": "tue", "Wed": "wed", "Thu": "thu", "Fri": "fri", "Sat": "sat", "Sun": "sun"}


def _jours_systemd(expr: str) -> str | None:
    morceaux = []
    for item in expr.split(","):
        debut, sep, fin = item.partition("..")
        if debut not in _SYSTEMD_JOURS or (sep and fin not in _SYSTEMD_JOURS):
            return None
        morceaux.append(_SYSTEMD_JOURS[debut] + (f"-{_SYSTEMD_JOURS[fin]}" if sep else ""))
    return ",".join(morceaux)


def depuis_oncalendar(expr: str) -> str:
    """« Mon..Fri *-*-* 07:30:00 » → « cron:30 7 * * mon-fri ». Les formes que `routines.horaire()` écrit ; une autre
    forme (écrite à la main) → « » : la routine reste armée par systemd, on ne la traduit pas au hasard."""
    champs = str(expr or "").split()
    jours = "*"
    if len(champs) == 3:
        jours = _jours_systemd(champs[0]) or ""
        if not jours:
            return ""
        champs = champs[1:]
    if len(champs) != 2:
        return ""
    date, heure = champs
    md = re.fullmatch(r"\*-\*-(\*|\d{2}(?:\.\.\d{2})?)", date)
    mh = re.fullmatch(r"(\*|\d{2}|00/\d{1,2}):(\d{2}):00", heure)
    if not md or not mh:
        return ""
    jdm = md.group(1)
    if jdm != "*":
        a, _, b = jdm.partition("..")
        jdm = f"{int(a)}-{int(b)}" if b else str(int(a))
    h = mh.group(1)
    h = "*" if h == "*" else f"*/{int(h[3:])}" if h.startswith("00/") else str(int(h))
    return f"{CRON}:{int(mh.group(2))} {h} {jdm} * {jours}"


__all__ = [
    "CRON",
    "DATE",
    "EVENEMENT",
    "INTERVALLE",
    "RATTRAPAGE_RECURRENTE_S",
    "RATTRAPAGE_UNIQUE_S",
    "SORTES",
    "Declencheur",
    "DeclencheurInvalide",
    "analyser",
    "decrire",
    "depuis_oncalendar",
    "duree_s",
    "fuseau_local",
    "horloge",
    "prochaines",
]
