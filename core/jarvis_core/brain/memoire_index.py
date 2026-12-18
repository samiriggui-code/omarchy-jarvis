"""L'index de la mémoire de Jarvis : recherche plein texte SQLite FTS5, sans modèle ni calcul de vecteurs (6/11).

Remplace MemPalace, dont le calcul local des vecteurs tenait le processeur à 170 % et le PC à plus de 90 °C. Même idée
que le socle de recherche de Cindy (`localDb/chatHistorySearch.ts`, sans sa partie vecteurs : elle passe par une API en
ligne) : BM25 sur des mots sans accents. Les FICHIERS restent la vérité ; cet index se reconstruit en les relisant.

  indexer(dossier, aile)   un fichier changé est remplacé, un fichier disparu retiré ; les autres ne sont pas relus
  ajouter(...)             une entrée sans fichier (journal de session, fait qui remplace le précédent)
  chercher(texte, ...)     tous les mots d'abord, puis n'importe lequel, racines comprises (« décisions » ↔ « décidé »)
  migrer_palais(chemin)    reprend de MemPalace ce qui n'existe plus dans un fichier ; ne touche pas à son dossier

Limite assumée : pas de recherche par le sens. Un souvenir écrit avec d'autres mots n'est trouvé que si l'appelant
essaie ces mots-là.

Ce fichier n'utilise que la bibliothèque standard : `python -I memoire_index.py mcp` est le serveur MCP du cerveau, qui
sert `palace_query` (même nom qu'avant, les consignes ne changent pas). Le serveur ne fait que lire.
"""
from __future__ import annotations

import json
import os
import re
import sqlite3
import sys
import time
import unicodedata
from pathlib import Path
from typing import Any, Iterator

TAILLE = 1200                   # caractères par morceau
FICHIER_MAX = 2_000_000         # un fichier plus gros n'est pas de la mémoire (export, journal brut)
EXTENSIONS = {".md", ".txt", ".rst"}
RESULTATS_MAX = 25
_MOTS_VIDES = frozenset(
    "a au aux avec ce ces cet cette dans de des du elle en est et eux il ils je la le les leur lui ma mais me mes moi mon "
    "ne nos notre nous on ou par pas pour qu que qui sa se ses son sur ta te tes toi ton tu un une vos votre vous y "
    "quoi quel quelle quels quelles comment pourquoi quand the of and to in is".split())
_SCHEMA = """
CREATE VIRTUAL TABLE IF NOT EXISTS morceaux USING fts5(
    texte, aile UNINDEXED, piece UNINDEXED, source UNINDEXED, quand UNINDEXED,
    tokenize = "unicode61 remove_diacritics 2", prefix = '2 3 4');
CREATE TABLE IF NOT EXISTS fichiers (chemin TEXT PRIMARY KEY, mtime REAL NOT NULL, aile TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS etat (cle TEXT PRIMARY KEY, valeur TEXT);
"""


def chemin_index() -> Path:
    brut = os.environ.get("JARVIS_MEMOIRE_INDEX", "").strip()
    return Path(brut) if brut else Path.home() / ".local/share/jarvis/memoire/index.sqlite3"


def _ouvrir(*, ecrire: bool = True) -> sqlite3.Connection:
    p = chemin_index()
    if ecrire:
        p.parent.mkdir(parents=True, exist_ok=True, mode=0o700)   # il contient aussi l'aile de la famille
    elif not p.exists():
        raise FileNotFoundError(p)
    c = sqlite3.connect(p if ecrire else f"file:{p}?mode=ro", timeout=15, uri=not ecrire)
    if ecrire:
        c.execute("PRAGMA journal_mode=WAL")
        c.executescript(_SCHEMA)
        p.chmod(0o600)
    return c


# ── écriture ─────────────────────────────────────────────────────────────────────────────────────────────────────────
def decouper(texte: str, taille: int = TAILLE) -> Iterator[str]:
    """Des morceaux coupés entre deux paragraphes quand c'est possible."""
    courant = ""
    for bloc in re.split(r"\n\s*\n", texte):
        bloc = bloc.strip()
        while len(bloc) > taille:
            if courant:
                yield courant
                courant = ""
            yield bloc[:taille]
            bloc = bloc[taille:]
        if len(courant) + len(bloc) + 2 > taille and courant:
            yield courant
            courant = ""
        if bloc:
            courant = f"{courant}\n\n{bloc}" if courant else bloc
    if courant:
        yield courant


def indexer(dossier: Path | str, aile: str) -> dict[str, int]:
    """Met l'aile à jour depuis `dossier`. → {"lus": n, "retires": n}."""
    racine = Path(dossier)
    vus: dict[str, float] = {}
    if racine.is_dir():
        for f in racine.rglob("*"):
            try:
                if f.suffix.lower() in EXTENSIONS and f.is_file() and f.stat().st_size <= FICHIER_MAX:
                    vus[str(f)] = f.stat().st_mtime
            except OSError:
                continue
    lus = retires = 0
    with _ouvrir() as c:
        connus = {ch: m for ch, m in c.execute("SELECT chemin, mtime FROM fichiers WHERE aile = ? AND (chemin = ? OR chemin LIKE ?)",
                                               (aile, str(racine), f"{racine}/%"))}
        for ch in connus.keys() - vus.keys():
            c.execute("DELETE FROM morceaux WHERE source = ?", (ch,))
            c.execute("DELETE FROM fichiers WHERE chemin = ?", (ch,))
            retires += 1
        for ch, mtime in vus.items():
            if connus.get(ch) == mtime:
                continue
            try:
                texte = Path(ch).read_text(encoding="utf-8", errors="ignore")
            except OSError:
                continue
            c.execute("DELETE FROM morceaux WHERE source = ?", (ch,))
            quand = time.strftime("%Y-%m-%d", time.localtime(mtime))
            c.executemany("INSERT INTO morceaux (texte, aile, piece, source, quand) VALUES (?, ?, ?, ?, ?)",
                          [(m, aile, Path(ch).parent.name, ch, quand) for m in decouper(texte)])
            c.execute("INSERT OR REPLACE INTO fichiers (chemin, mtime, aile) VALUES (?, ?, ?)", (ch, mtime, aile))
            lus += 1
    return {"lus": lus, "retires": retires}


def ajouter(aile: str, piece: str, texte: str, *, cle: str = "") -> None:
    """Une entrée sans fichier. Avec `cle`, elle remplace celle qui portait la même (un fait qui change)."""
    with _ouvrir() as c:
        if cle:
            c.execute("DELETE FROM morceaux WHERE source = ?", (cle,))
        c.execute("INSERT INTO morceaux (texte, aile, piece, source, quand) VALUES (?, ?, ?, ?, ?)",
                  (texte, aile, piece, cle, time.strftime("%Y-%m-%d")))


def migrer_palais(palais: Path | str) -> int:
    """Une seule fois : les tiroirs de MemPalace dont le fichier n'existe plus (les autres viennent de leur fichier).
    Son dossier n'est ouvert qu'en lecture. → le nombre de morceaux repris."""
    base = Path(palais) / "chroma.sqlite3"
    with _ouvrir() as c:
        if c.execute("SELECT 1 FROM etat WHERE cle = 'palais_migre'").fetchone() or not base.exists():
            return 0
    src = sqlite3.connect(f"file:{base}?mode=ro", uri=True, timeout=15)
    try:
        lignes = src.execute(
            "SELECT MAX(CASE m.key WHEN 'chroma:document' THEN m.string_value END),"
            " MAX(CASE m.key WHEN 'wing' THEN m.string_value END), MAX(CASE m.key WHEN 'room' THEN m.string_value END),"
            " MAX(CASE m.key WHEN 'source_file' THEN m.string_value END), MAX(CASE m.key WHEN 'filed_at' THEN m.string_value END)"
            " FROM embedding_metadata m JOIN embeddings e ON e.id = m.id JOIN segments s ON s.id = e.segment_id"
            " JOIN collections k ON k.id = s.collection WHERE k.name = 'mempalace_drawers' GROUP BY m.id").fetchall()
    finally:
        src.close()
    gardes = [(t, a or "", r or "", f"archive:{s or ''}", (q or "")[:10]) for t, a, r, s, q in lignes
              if t and not (s and Path(s).exists())]
    with _ouvrir() as c:
        c.executemany("INSERT INTO morceaux (texte, aile, piece, source, quand) VALUES (?, ?, ?, ?, ?)", gardes)
        c.execute("INSERT OR REPLACE INTO etat VALUES ('palais_migre', ?)", (str(len(gardes)),))
    return len(gardes)


# ── lecture ──────────────────────────────────────────────────────────────────────────────────────────────────────────
def _plier(t: str) -> str:
    return "".join(ch for ch in unicodedata.normalize("NFD", t.lower()) if not unicodedata.combining(ch))


def _mots(texte: str) -> list[str]:
    tous = re.findall(r"\w+", _plier(texte))
    utiles = [m for m in tous if len(m) > 1 and m not in _MOTS_VIDES]
    return (utiles or tous)[:16]


def _racine(mot: str) -> str:
    return mot[: max(4, len(mot) - 3)] if len(mot) > 5 else mot


def chercher(texte: str, *, aile: str = "", piece: str = "", limite: int = 8) -> list[dict[str, Any]]:
    """Les meilleurs morceaux : ceux qui ont tous les mots d'abord, puis ceux qui en ont une partie."""
    mots = _mots(texte)
    if not mots:
        return []
    limite = max(1, min(RESULTATS_MAX, int(limite)))
    filtre = "".join(f" AND {col} = ?" for col, v in (("aile", aile), ("piece", piece)) if v)
    valeurs = [v for v in (aile, piece) if v]
    requetes = [" AND ".join(f'"{m}"*' for m in mots), " OR ".join(f'"{_racine(m)}"*' for m in mots)]
    trouves: dict[int, dict[str, Any]] = {}
    with _ouvrir(ecrire=False) as c:
        for r in requetes:
            for rid, t, a, p, s, q in c.execute(
                    f"SELECT rowid, texte, aile, piece, source, quand FROM morceaux WHERE morceaux MATCH ?{filtre}"
                    " ORDER BY bm25(morceaux) LIMIT ?", (r, *valeurs, limite)):
                trouves.setdefault(rid, {"texte": t, "aile": a, "piece": p, "source": s, "date": q})
            if len(trouves) >= limite:
                break
    return list(trouves.values())[:limite]


def etat() -> dict[str, Any]:
    with _ouvrir(ecrire=False) as c:
        ailes = dict(c.execute("SELECT aile, count(*) FROM morceaux GROUP BY aile").fetchall())
    return {"moteur": "SQLite FTS5", "morceaux": sum(ailes.values()), "ailes": ailes}


def journal(n: int = 5) -> list[dict[str, Any]]:
    with _ouvrir(ecrire=False) as c:
        return [{"texte": t, "date": q} for t, q in c.execute(
            "SELECT texte, quand FROM morceaux WHERE piece = 'journal' ORDER BY rowid DESC LIMIT ?", (max(1, min(RESULTATS_MAX, n)),))]


_REQUETE = re.compile(r"""^(?:FIND|SEARCH)\s+(?:"(?P<g>[^"]*)"|'(?P<a>[^']*)'|(?P<n>.+?))(?:\s+IN\s+(?P<ou>\S+))?(?:\s+LIMIT\s+(?P<l>\d+))?\s*$""", re.I)


def repondre(args: dict[str, Any]) -> dict[str, Any]:
    """`palace_query` : du texte libre, l'ancienne forme « FIND "mots" IN aile/pièce LIMIT n », ou STATUS, WINGS, DIARY."""
    q = str(args.get("query") or args.get("pql") or "").strip()
    cible = str(args.get("target") or "").lower()
    mot = q.split(None, 1)[0].upper() if q else ""
    if cible in ("status", "taxonomy", "wings", "rooms") or mot in ("STATUS", "TAXONOMY", "WINGS", "ROOMS"):
        return etat()
    if cible == "diary_read" or mot == "DIARY":
        m = re.search(r"LAST\s+(\d+)", q, re.I)
        return {"journal": journal(int(m.group(1)) if m else 5)}
    if mot in ("KG", "TRAVERSE", "TUNNEL", "TUNNELS", "HALLWAY", "HALLWAYS", "GRAPH", "DRAWER", "DRAWERS"):
        return {"erreur": "cette mémoire ne connaît que la recherche par mots : passe des mots-clés dans query"}
    aile, piece, limite = str(args.get("wing") or ""), str(args.get("room") or ""), args.get("limit") or 8
    m = _REQUETE.match(q)
    if m:
        q = m.group("g") or m.group("a") or m.group("n") or ""
        ou = (m.group("ou") or "").split("/", 1)
        aile = aile or ou[0]
        piece = piece or (ou[1] if len(ou) > 1 else "")
        limite = m.group("l") or limite
    if not q:
        return {"erreur": "query vide : donne des mots-clés"}
    try:
        return {"requete": q, "resultats": chercher(q, aile=aile, piece=piece, limite=int(limite))}
    except (ValueError, TypeError):
        return {"erreur": "limit doit être un nombre"}


# ── serveur MCP (stdio, un message JSON par ligne) ───────────────────────────────────────────────────────────────────
OUTIL = {
    "name": "palace_query",
    "description": ("La mémoire partagée de Jarvis : décisions, projets, conversations, notes, Plex, famille. Recherche "
                    "par MOTS (pas par le sens) : donne les mots-clés que le souvenir contient, et réessaie avec d'autres "
                    "si rien ne sort. `wing` limite à une aile (conversations, decisions, projets, projets-docs, notes, "
                    "plex, famille). query STATUS : le compte par aile ; DIARY LAST 5 : les derniers journaux de session."),
    "inputSchema": {"type": "object", "properties": {
        "query": {"type": "string", "maxLength": 250}, "target": {"type": "string"}, "wing": {"type": "string"},
        "room": {"type": "string"}, "limit": {"type": "integer"}}},
}


def _traiter(msg: dict[str, Any]) -> dict[str, Any] | None:
    methode, ident = msg.get("method"), msg.get("id")
    if ident is None:
        return None                          # une notification n'attend pas de réponse
    if methode == "initialize":
        version = (msg.get("params") or {}).get("protocolVersion") or "2025-06-18"
        res: dict[str, Any] = {"protocolVersion": version, "capabilities": {"tools": {}},
                               "serverInfo": {"name": "mempalace", "version": "fts5-1"}}
    elif methode == "ping":
        res = {}
    elif methode == "tools/list":
        res = {"tools": [OUTIL]}
    elif methode == "tools/call":
        p = msg.get("params") or {}
        if p.get("name") != OUTIL["name"]:
            return {"jsonrpc": "2.0", "id": ident, "error": {"code": -32602, "message": "outil inconnu"}}
        try:
            sortie, erreur = repondre(p.get("arguments") or {}), False
        except (sqlite3.Error, OSError) as exc:
            sortie, erreur = {"erreur": f"mémoire indisponible ({type(exc).__name__})"}, True
        res = {"content": [{"type": "text", "text": json.dumps(sortie, ensure_ascii=False)}], "isError": erreur}
    else:
        return {"jsonrpc": "2.0", "id": ident, "error": {"code": -32601, "message": "méthode inconnue"}}
    return {"jsonrpc": "2.0", "id": ident, "result": res}


def serveur_mcp() -> None:
    for ligne in sys.stdin:
        try:
            msg = json.loads(ligne)
        except ValueError:
            continue
        rep = _traiter(msg) if isinstance(msg, dict) else None
        if rep is not None:
            sys.stdout.write(json.dumps(rep, ensure_ascii=False) + "\n")
            sys.stdout.flush()


if __name__ == "__main__":
    if sys.argv[1:] == ["mcp"]:
        serveur_mcp()
