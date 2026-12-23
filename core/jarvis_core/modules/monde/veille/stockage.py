"""Les signaux et les menaces de la veille, dans `~/.local/share/jarvis/memoire/veille.sqlite3`.

Un signal est une observation. Une menace regroupe des signaux et dit quoi faire. Marquer « traitée » ou « écartée »
reste : une relève suivante ne revient pas dessus.
"""

from __future__ import annotations

import sqlite3
import time
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

BASE = Path.home() / ".local/share/jarvis/memoire/veille.sqlite3"
_SCHEMA = """
CREATE TABLE IF NOT EXISTS signal (empreinte TEXT PRIMARY KEY, source TEXT NOT NULL, type TEXT NOT NULL,
  cible TEXT NOT NULL, quand TEXT NOT NULL, brut TEXT NOT NULL, recu REAL NOT NULL, ecarte INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS menace (id TEXT PRIMARY KEY, titre TEXT NOT NULL, resume TEXT NOT NULL, etat TEXT NOT NULL,
  confiance INTEGER NOT NULL, cible TEXT NOT NULL, cree REAL NOT NULL, maj REAL NOT NULL);
CREATE TABLE IF NOT EXISTS menace_signal (menace TEXT NOT NULL, signal TEXT NOT NULL, PRIMARY KEY (menace, signal));
CREATE TABLE IF NOT EXISTS journal (id INTEGER PRIMARY KEY, qui TEXT NOT NULL, quoi TEXT NOT NULL, quand TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS repere (cle TEXT PRIMARY KEY, valeur TEXT NOT NULL);
"""
_FIGEES = {"traitee", "ecartee"}


def _propre(v: Any, n: int) -> str:
    from jarvis_core.socle.securite.memory_guard import sanitize

    return " ".join(sanitize(str(v or ""), "veille").split())[:n]


@contextmanager
def _base() -> Iterator[sqlite3.Connection]:
    BASE.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    c = sqlite3.connect(BASE, timeout=10)
    try:
        BASE.chmod(0o600)
        c.row_factory = sqlite3.Row
        c.executescript(_SCHEMA)
        with c:
            yield c
    finally:
        c.close()


def repere(cle: str, valeur: str | None = None) -> str:
    with _base() as c:
        if valeur is None:
            r = c.execute("SELECT valeur FROM repere WHERE cle=?", (cle,)).fetchone()
            return r["valeur"] if r else ""
        c.execute("INSERT INTO repere (cle, valeur) VALUES (?,?) ON CONFLICT(cle) DO UPDATE SET valeur=excluded.valeur", (cle, valeur))
    return valeur


def noter(qui: str, quoi: str) -> None:
    with _base() as c:
        c.execute("INSERT INTO journal (qui, quoi, quand) VALUES (?,?,?)",
                  (_propre(qui, 40), _propre(quoi, 400), time.strftime("%d/%m %H:%M")))
        c.execute("DELETE FROM journal WHERE id NOT IN (SELECT id FROM journal ORDER BY id DESC LIMIT 12)")


def integrer(signaux: list[dict[str, Any]], menaces: list[dict[str, Any]]) -> None:
    """Range les signaux et les menaces. Une menace déjà traitée ou écartée n'est pas rouverte."""
    t = time.time()
    montrees = {e for m in menaces if m.get("etat") not in _FIGEES for e in m.get("empreintes") or []}
    with _base() as c:
        for s in signaux:
            emp = str(s.get("empreinte") or "")
            if not emp:
                continue
            c.execute(
                "INSERT INTO signal (empreinte, source, type, cible, quand, brut, recu, ecarte) VALUES (?,?,?,?,?,?,?,?) "
                "ON CONFLICT(empreinte) DO NOTHING",
                (emp, _propre(s.get("source"), 60), _propre(s.get("type"), 40), _propre(s.get("cible"), 120),
                 _propre(s.get("quand"), 40), _propre(s.get("brut_resume"), 240), t, int(emp not in montrees)))
        for m in menaces:
            avant = c.execute("SELECT etat FROM menace WHERE id=?", (m["id"],)).fetchone()
            if avant and avant["etat"] in _FIGEES:
                continue
            c.execute(
                "INSERT INTO menace (id, titre, resume, etat, confiance, cible, cree, maj) VALUES (?,?,?,?,?,?,?,?) "
                "ON CONFLICT(id) DO UPDATE SET titre=excluded.titre, resume=excluded.resume, etat=excluded.etat, "
                "confiance=excluded.confiance, cible=excluded.cible, maj=excluded.maj",
                (m["id"], _propre(m.get("titre"), 120) or "Menace", _propre(m.get("resume"), 400),
                 m.get("etat") if m.get("etat") in {"analyse", "confirmee", "traitee", "ecartee"} else "analyse",
                 int(m.get("confiance") or 0), _propre(m.get("cible"), 120), t, t))
            for emp in m.get("empreintes") or []:
                c.execute("INSERT OR IGNORE INTO menace_signal (menace, signal) VALUES (?,?)", (m["id"], emp))


def traiter(ident: str) -> bool:
    with _base() as c:
        n = c.execute("UPDATE menace SET etat='traitee', maj=? WHERE id=? AND etat!='traitee'", (time.time(), ident)).rowcount
    if n:
        noter("Jarvis", "menace marquée traitée")
    return bool(n)


def _aujourdhui() -> float:
    local = time.localtime()
    return time.mktime((local.tm_year, local.tm_mon, local.tm_mday, 0, 0, 0, 0, 0, -1))


def etat() -> dict[str, Any]:
    """La forme que la page attend : compteurs, menaces, journal."""
    with _base() as c:
        menaces = [_menace(c, r) for r in c.execute("SELECT * FROM menace ORDER BY maj DESC LIMIT 40")]
        journal = [{"qui": r["qui"], "quoi": r["quoi"], "quand": r["quand"]}
                   for r in c.execute("SELECT qui, quoi, quand FROM journal ORDER BY id DESC LIMIT 6")]
        jour = _aujourdhui()
        lus = c.execute("SELECT count(*) FROM signal WHERE recu>=?", (jour,)).fetchone()[0]
        ecartes = c.execute("SELECT count(*) FROM signal WHERE recu>=? AND ecarte=1", (jour,)).fetchone()[0]
    relies = sum(len(m["signaux"]) for m in menaces if m["etat"] != "ecartee")
    ouvertes = sum(1 for m in menaces if m["etat"] in ("analyse", "confirmee"))
    return {"compteurs": {"lus": lus, "ecartes": ecartes, "relies": relies, "ouvertes": ouvertes},
            "menaces": menaces, "journal": journal}


def _menace(c: sqlite3.Connection, r: sqlite3.Row) -> dict[str, Any]:
    sigs = [{"id": s["empreinte"], "source": s["source"], "type": s["type"], "cible": s["cible"], "quand": s["quand"],
             "empreinte": s["empreinte"], "brut_resume": s["brut"]}
            for s in c.execute("SELECT s.* FROM signal s JOIN menace_signal ms ON ms.signal=s.empreinte WHERE ms.menace=?", (r["id"],))]
    return {"id": r["id"], "titre": r["titre"], "resume": r["resume"], "etat": r["etat"], "confiance": r["confiance"],
            "cible": r["cible"], "signaux": sigs}
