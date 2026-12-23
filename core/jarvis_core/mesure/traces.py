"""Les traces (brique B17 de docs/FEUILLE-DE-ROUTE-MOTEUR.md) : un tour = une ligne, avec tout ce qu'on en sait.

Trois journaux décrivent le même tour, chacun avec sa propre heure :

    fil          ~/.local/share/jarvis/fil/AAAA-MM-JJ.jsonl     la demande, la réponse, les outils (brain/fil.py)
    consommation ~/.local/state/jarvis/claude-usage.jsonl       le modèle, la durée, les jetons, le coût (agent_sdk.py)
    latence      ~/.local/state/jarvis/latence.jsonl            l'origine, les temps jusqu'à la voix (desktop/agent.py)

`relier()` les rassemble : par l'identifiant du tour quand les journaux le portent (`socle/util/tour.py`, réglage
`memoire.traces`), sinon par l'heure. Mesuré le 21 nov. 2026 sur 1 288 tours réels : la ligne de consommation et la
ligne du fil d'un même tour sont écrites à moins d'une seconde l'une de l'autre ; d'où la fenêtre de 2 secondes.
Chaque ligne de consommation ou de latence ne sert qu'une fois (la plus proche gagne).

`construire()` range le résultat dans une base SQLite avec une recherche plein texte. La base est un CACHE : elle se
reconstruit entièrement à partir des journaux, qui restent la seule source ; rien n'y est écrit pendant un tour.
Les conversations importées dans le fil (`origine = "import"`) ne sont pas des tours de Jarvis : elles sont écartées.
"""

from __future__ import annotations

import bisect
import json
import logging
import os
import sqlite3
from collections.abc import Iterable
from dataclasses import asdict, dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any

from jarvis_core.socle.util.env import dossier_etat

logger = logging.getLogger("jarvis.mesure")

FENETRE_S = 2.0  # écart d'heure accepté entre deux journaux pour le même tour (voir l'en-tête)
ORIGINE_IMPORT = "import"  # une conversation importée dans le fil, pas un tour de Jarvis


@dataclass(frozen=True)
class Sources:
    """Où lire les journaux. Les chemins par défaut sont ceux des modules qui les écrivent (vérifié par les tests)."""

    fil: Path = field(default_factory=lambda: Path.home() / ".local/share/jarvis/fil")
    consommation: Path = field(default_factory=lambda: dossier_etat() / "claude-usage.jsonl")
    latence: Path = field(default_factory=lambda: Path.home() / ".local/state/jarvis/latence.jsonl")


def base_par_defaut() -> Path:
    return dossier_etat() / "traces.db"


@dataclass
class Outil:
    nom: str
    entree: str = ""
    resultat: str = ""
    erreur: bool = False


@dataclass
class Tour:
    ts: float  # l'heure de fin du tour (celle du fil)
    id: str = ""  # l'identifiant du tour, quand le fil le porte
    session: str = ""
    qui: str = ""
    origine: str = ""  # voix, clavier, tablette… (de la latence) ou moteur:… (du fil)
    demande: str = ""
    reponse: str = ""
    outils: list[Outil] = field(default_factory=list)
    modele: str = ""
    duree_ms: int | None = None  # durée du travail du cerveau
    tours_sdk: int | None = None  # allers-retours du cerveau avec ses outils
    jetons_entree: int | None = None
    jetons_sortie: int | None = None
    cache_lu: int | None = None
    cache_cree: int | None = None
    cout: float | None = None  # coût de CE tour, en dollars
    transcription_s: float | None = None
    reflexion_s: float | None = None
    voix_s: float | None = None  # de la fin de la phrase au premier son de la réponse
    relie_par: str = ""  # « id », « heure », ou « » : rien n'a été relié à ce tour
    issue: str = ""  # posé par `qualite.noter`
    signaux: list[str] = field(default_factory=list)

    @property
    def jour(self) -> str:
        return datetime.fromtimestamp(self.ts).strftime("%Y-%m-%d")


# ── Lire ─────────────────────────────────────────────────────────────────────────────────────────────────────────────
def lire_lignes(chemin: Path) -> list[dict[str, Any]]:
    """Les lignes JSON d'un journal ; une ligne abîmée ou un fichier absent ne fait rien tomber."""
    lignes: list[dict[str, Any]] = []
    try:
        with chemin.open(encoding="utf-8", errors="replace") as f:
            for brut in f:
                try:
                    d = json.loads(brut)
                except ValueError:
                    continue
                if isinstance(d, dict):
                    lignes.append(d)
    except OSError:
        return []
    return lignes


def lire_fil(dossier: Path) -> list[dict[str, Any]]:
    lignes: list[dict[str, Any]] = []
    for f in sorted(dossier.glob("*.jsonl")) if dossier.is_dir() else []:
        lignes += lire_lignes(f)
    return lignes


def _nombre(v: Any) -> float | None:
    return float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) else None


def _entier(v: Any) -> int | None:
    n = _nombre(v)
    return None if n is None else int(n)


# ── Relier ───────────────────────────────────────────────────────────────────────────────────────────────────────────
class _Journal:
    """Les lignes d'un journal, triées par heure, chacune servie une seule fois."""

    def __init__(self, lignes: Iterable[dict[str, Any]]) -> None:
        datees = [(t, x) for x in lignes if (t := _nombre(x.get("t"))) is not None]
        datees.sort(key=lambda c: c[0])
        self._heures = [t for t, _ in datees]
        self._lignes = [x for _, x in datees]
        self._prises: set[int] = set()

    def _proches(self, ts: float) -> list[int]:
        """Les lignes libres à moins de FENETRE_S de `ts`, de la plus proche à la plus lointaine."""
        debut = bisect.bisect_left(self._heures, ts - FENETRE_S)
        fin = bisect.bisect_right(self._heures, ts + FENETRE_S)
        libres = [i for i in range(debut, fin) if i not in self._prises]
        return sorted(libres, key=lambda i: abs(self._heures[i] - ts))

    def prendre(self, ts: float, identifiant: str) -> tuple[dict[str, Any] | None, str]:
        """(la ligne de ce tour, comment elle a été reliée). L'identifiant d'abord : parmi les lignes qui le portent,
        la plus proche en heure (un tour interne du cerveau peut porter l'identifiant du tour précédent)."""
        if identifiant:
            memes = [i for i, x in enumerate(self._lignes) if x.get("tour") == identifiant and i not in self._prises]
            if memes:
                i = min(memes, key=lambda j: abs(self._heures[j] - ts))
                self._prises.add(i)
                return self._lignes[i], "id"
        for i in self._proches(ts):
            if not self._lignes[i].get("tour") or not identifiant:  # une ligne marquée d'un AUTRE tour n'est pas à lui
                self._prises.add(i)
                return self._lignes[i], "heure"
        return None, ""


def _outils(brut: Any) -> list[Outil]:
    return [
        Outil(str(o.get("nom") or ""), str(o.get("entree") or ""), str(o.get("resultat") or ""), bool(o.get("erreur")))
        for o in (brut if isinstance(brut, list) else [])
        if isinstance(o, dict)
    ]


def relier(fil: list[dict[str, Any]], consommation: list[dict[str, Any]], latence: list[dict[str, Any]]) -> list[Tour]:
    """Un `Tour` par tour réel du fil, dans l'ordre du temps, avec ce que les deux autres journaux en disent."""
    conso, lat = _Journal(consommation), _Journal(latence)
    tours: list[Tour] = []
    reels = [x for x in fil if x.get("origine") != ORIGINE_IMPORT and _nombre(x.get("ts")) is not None]
    for x in sorted(reels, key=lambda x: float(x["ts"])):
        t = Tour(
            ts=float(x["ts"]),
            id=str(x.get("tour") or ""),
            session=str(x.get("session") or ""),
            qui=str(x.get("qui") or ""),
            origine=str(x.get("origine") or x.get("provenance") or ""),
            demande=str(x.get("demande") or ""),
            reponse=str(x.get("reponse") or ""),
            outils=_outils(x.get("outils")),
        )
        c, par_c = conso.prendre(t.ts, t.id)
        if c is not None:
            t.modele = str(c.get("modele") or "")
            t.duree_ms, t.tours_sdk = _entier(c.get("duree_ms")), _entier(c.get("tours"))
            t.jetons_entree, t.jetons_sortie = _entier(c.get("entree")), _entier(c.get("sortie"))
            t.cache_lu, t.cache_cree = _entier(c.get("cache_lu")), _entier(c.get("cache_cree"))
            t.cout = _nombre(c.get("cout_tour"))
        la, par_l = lat.prendre(t.ts, t.id)
        if la is not None:
            # La latence nomme l'origine plus finement (voix, clavier, tablette) que la provenance de la garde.
            if not x.get("origine"):
                t.origine = str(la.get("origine") or "") or t.origine
            t.transcription_s, t.reflexion_s = _nombre(la.get("transcription")), _nombre(la.get("reflexion"))
            t.voix_s = _nombre(la.get("voix"))
        t.relie_par = "id" if "id" in (par_c, par_l) else (par_c or par_l)
        tours.append(t)
    return tours


def charger(sources: Sources | None = None) -> list[Tour]:
    """Les tours reliés, lus dans les journaux de la machine (ou ceux de `sources`)."""
    s = sources or Sources()
    return relier(lire_fil(s.fil), lire_lignes(s.consommation), lire_lignes(s.latence))


# ── Ranger ───────────────────────────────────────────────────────────────────────────────────────────────────────────
_SCHEMA = """
CREATE TABLE tours (
    rang INTEGER PRIMARY KEY, id TEXT, ts REAL NOT NULL, jour TEXT NOT NULL, session TEXT, qui TEXT, origine TEXT,
    demande TEXT, reponse TEXT, modele TEXT, duree_ms INTEGER, tours_sdk INTEGER, jetons_entree INTEGER,
    jetons_sortie INTEGER, cache_lu INTEGER, cache_cree INTEGER, cout REAL, transcription_s REAL, reflexion_s REAL,
    voix_s REAL, nb_outils INTEGER NOT NULL, relie_par TEXT, issue TEXT, signaux TEXT);
CREATE TABLE outils (
    tour INTEGER NOT NULL REFERENCES tours(rang), place INTEGER NOT NULL, nom TEXT NOT NULL, entree TEXT,
    resultat TEXT, erreur INTEGER NOT NULL);
CREATE INDEX tours_jour ON tours(jour);
CREATE INDEX outils_nom ON outils(nom);
CREATE VIRTUAL TABLE recherche USING fts5(demande, reponse, content='tours', content_rowid='rang',
    tokenize='unicode61 remove_diacritics 2');
"""


def construire(tours: list[Tour], base: Path | None = None) -> Path:
    """Écrit la base (remplacée d'un coup : jamais une base à moitié écrite). Lisible par son propriétaire seulement."""
    base = base or base_par_defaut()
    base.parent.mkdir(parents=True, exist_ok=True)
    neuve = base.with_name(base.name + ".neuve")
    neuve.unlink(missing_ok=True)
    os.close(os.open(neuve, os.O_CREAT | os.O_WRONLY, 0o600))
    db = sqlite3.connect(neuve)
    try:
        db.executescript(_SCHEMA)
        for rang, t in enumerate(tours, 1):
            d = asdict(t)
            db.execute(
                "INSERT INTO tours VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (rang, t.id, t.ts, t.jour, t.session, t.qui, t.origine, t.demande, t.reponse, t.modele, t.duree_ms,
                 t.tours_sdk, t.jetons_entree, t.jetons_sortie, t.cache_lu, t.cache_cree, t.cout, t.transcription_s,
                 t.reflexion_s, t.voix_s, len(t.outils), t.relie_par, t.issue, json.dumps(d["signaux"], ensure_ascii=False)),
            )  # fmt: skip
            db.executemany(
                "INSERT INTO outils VALUES (?,?,?,?,?,?)",
                [(rang, i, o.nom, o.entree, o.resultat, int(o.erreur)) for i, o in enumerate(t.outils, 1)],
            )
        db.execute("INSERT INTO recherche(rowid, demande, reponse) SELECT rang, demande, reponse FROM tours")
        db.commit()
    finally:
        db.close()
    os.replace(neuve, base)
    return base


def chercher(texte: str, base: Path | None = None, limite: int = 20) -> list[dict[str, Any]]:
    """Les tours dont la demande ou la réponse contient ces mots (accents et casse indifférents), du plus récent au
    plus ancien. Chaque mot est cherché tel quel : aucune syntaxe de recherche n'est interprétée."""
    mots = [m.replace('"', "") for m in texte.split() if m.replace('"', "").strip()]
    if not mots:
        return []
    db = sqlite3.connect(f"file:{base or base_par_defaut()}?mode=ro", uri=True)
    db.row_factory = sqlite3.Row
    try:
        lignes = db.execute(
            "SELECT t.* FROM recherche JOIN tours t ON t.rang = recherche.rowid WHERE recherche MATCH ? "
            "ORDER BY t.ts DESC LIMIT ?",
            (" ".join(f'"{m}"' for m in mots), int(limite)),
        ).fetchall()
    finally:
        db.close()
    return [dict(x) for x in lignes]
