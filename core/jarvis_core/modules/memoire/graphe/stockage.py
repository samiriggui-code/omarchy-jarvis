"""Le graphe de Jarvis : des cartes et leurs liens, dans un fichier SQLite à part (`~/.local/share/jarvis/memoire/`).

Une carte pointe vers sa source (`email:<uid>`…) et n'en garde qu'un résumé. Le même identifiant = la même carte, mise à
jour. La place d'une carte n'est gardée que si le propriétaire l'a déplacée à la main ; sinon l'interface la range seule.

Une carte `auto` a été posée par `sources.py` (un mail, un appel, une mission), sans demande. Elle s'efface au bout de
`OUBLI_J` jours ; dès que Jarvis la récrit ou que le propriétaire la déplace, elle devient une carte comme les autres.
"""

from __future__ import annotations

import re
import sqlite3
import time
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

BASE = Path.home() / ".local/share/jarvis/memoire/graphe.sqlite3"
TYPES = ("email", "tache", "appel", "doc", "contact", "projet", "evenement")
IDENT = re.compile(r"^(" + "|".join(TYPES) + r"):[^\s]{1,120}$")
CHAMPS = {"titre": 120, "sous_titre": 120, "resume": 400, "quand": 40}  # champ → longueur gardée
MAX_AFFICHES = 200
OUBLI_J = 30  # jours gardés par une carte automatique que personne n'a touchée
_SCHEMA = """
CREATE TABLE IF NOT EXISTS noeud (id TEXT PRIMARY KEY, type TEXT NOT NULL, titre TEXT NOT NULL, sous_titre TEXT NOT NULL,
  resume TEXT NOT NULL, quand TEXT NOT NULL, x REAL, y REAL, cree REAL NOT NULL, maj REAL NOT NULL,
  auto INTEGER NOT NULL DEFAULT 0);
CREATE TABLE IF NOT EXISTS lien (de TEXT NOT NULL REFERENCES noeud(id) ON DELETE CASCADE,
  vers TEXT NOT NULL REFERENCES noeud(id) ON DELETE CASCADE, relation TEXT NOT NULL, PRIMARY KEY (de, vers));
CREATE INDEX IF NOT EXISTS lien_vers ON lien(vers);
CREATE TABLE IF NOT EXISTS repere (cle TEXT PRIMARY KEY, valeur TEXT NOT NULL);
"""


class GrapheErreur(ValueError):
    """Une carte ou un lien refusé : le message est pour le cerveau."""


@contextmanager
def _base() -> Iterator[sqlite3.Connection]:
    BASE.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    c = sqlite3.connect(BASE, timeout=10)
    try:
        BASE.chmod(0o600)
        c.row_factory = sqlite3.Row
        c.execute("PRAGMA foreign_keys=ON")
        c.executescript(_SCHEMA)
        if "auto" not in {r["name"] for r in c.execute("PRAGMA table_info(noeud)")}:  # un fichier du 13/12 au matin
            c.execute("ALTER TABLE noeud ADD COLUMN auto INTEGER NOT NULL DEFAULT 0")
        with c:  # tout, ou rien
            yield c
    finally:
        c.close()


def _propre(v: Any, n: int) -> str:
    from jarvis_core.socle.securite.memory_guard import sanitize

    return " ".join(sanitize(str(v or ""), "graphe").split())[:n]


def ecrire(noeuds: list[dict[str, Any]], liens: list[dict[str, Any]], *, auto: bool = False) -> tuple[int, int]:
    """Ajoute ou met à jour. Un champ absent garde sa valeur. → (cartes, liens) écrits ; GrapheErreur : rien n'est écrit.
    `auto` : ne récrit jamais une carte ou un lien que Jarvis ou le propriétaire a fait."""
    t = time.time()
    with _base() as c:
        for n in noeuds:
            ident = str(n.get("id") or "")
            if not (m := IDENT.match(ident)):
                raise GrapheErreur(
                    f"identifiant « {ident[:60]} » : il faut type:clé sans espace, type parmi {', '.join(TYPES)}"
                )
            avant = c.execute("SELECT * FROM noeud WHERE id=?", (ident,)).fetchone()
            if auto and avant and not avant["auto"]:
                continue
            v = {k: _propre(n[k], lim) if k in n else (avant[k] if avant else "") for k, lim in CHAMPS.items()}
            if not v["titre"]:
                raise GrapheErreur(f"la carte « {ident} » n'a pas de titre")
            c.execute(
                "INSERT INTO noeud (id, type, titre, sous_titre, resume, quand, cree, maj, auto) VALUES (?,?,?,?,?,?,?,?,?) "
                "ON CONFLICT(id) DO UPDATE SET titre=excluded.titre, sous_titre=excluded.sous_titre, "
                "resume=excluded.resume, quand=excluded.quand, maj=excluded.maj, auto=excluded.auto",
                (ident, m.group(1), v["titre"], v["sous_titre"], v["resume"], v["quand"], t, t, int(auto)),
            )
        for li in liens:
            de, vers = str(li.get("de") or ""), str(li.get("vers") or "")
            if de == vers:
                raise GrapheErreur(f"un lien ne relie pas « {de[:60]} » à elle-même")
            for bout in (de, vers):
                if not c.execute("SELECT 1 FROM noeud WHERE id=?", (bout,)).fetchone():
                    raise GrapheErreur(f"lien vers une carte inconnue : « {bout[:60]} »")
            c.execute(
                "INSERT INTO lien (de, vers, relation) VALUES (?,?,?) "
                "ON CONFLICT(de, vers) DO " + ("NOTHING" if auto else "UPDATE SET relation=excluded.relation"),
                (de, vers, _propre(li.get("relation"), 40)),
            )
    return len(noeuds), len(liens)


def lire(limite: int = MAX_AFFICHES) -> dict[str, Any]:
    """Les cartes demandées, puis les automatiques, les plus récentes d'abord, et les liens entre elles."""
    with _base() as c:
        noeuds = [dict(r) for r in c.execute("SELECT * FROM noeud ORDER BY auto, maj DESC, rowid LIMIT ?", (limite,))]
        vus = {n["id"] for n in noeuds}
        liens = [dict(r) for r in c.execute("SELECT * FROM lien ORDER BY rowid") if r["de"] in vus and r["vers"] in vus]
        total = c.execute("SELECT count(*) FROM noeud").fetchone()[0]
    return {"noeuds": noeuds, "liens": liens, "total": total}


def carte(ident: str) -> dict[str, Any] | None:
    with _base() as c:
        r = c.execute("SELECT * FROM noeud WHERE id=?", (ident,)).fetchone()
    return dict(r) if r else None


def retirer(ids: list[str]) -> int:
    with _base() as c:
        return sum(c.execute("DELETE FROM noeud WHERE id=?", (str(i),)).rowcount for i in ids)


def placer(ident: str, x: float, y: float) -> None:
    """La place donnée à la main (souris)."""
    with _base() as c:
        c.execute("UPDATE noeud SET x=?, y=?, auto=0 WHERE id=?", (x, y, ident))


def ranger() -> None:
    """Oublie les places données à la main : l'interface range tout."""
    with _base() as c:
        c.execute("UPDATE noeud SET x=NULL, y=NULL")


def oublier() -> int:
    """Les cartes automatiques que personne n'a touchées depuis `OUBLI_J` jours s'effacent, liens compris."""
    with _base() as c:
        return c.execute("DELETE FROM noeud WHERE auto=1 AND maj<?", (time.time() - OUBLI_J * 86400,)).rowcount


def repere(cle: str, valeur: str | None = None) -> str:
    """Où une source en est (le dernier mail vu). Sans `valeur` : lit ; avec : écrit."""
    with _base() as c:
        if valeur is not None:
            c.execute("INSERT INTO repere VALUES (?,?) ON CONFLICT(cle) DO UPDATE SET valeur=excluded.valeur", (cle, valeur))
            return valeur
        r = c.execute("SELECT valeur FROM repere WHERE cle=?", (cle,)).fetchone()
    return r["valeur"] if r else ""
