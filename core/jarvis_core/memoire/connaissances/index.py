"""L'index d'une base de connaissances (porté d'Octop, `index.py`) : UN fichier SQLite par base, sur ce PC.

    ~/.local/share/jarvis/connaissances/<base>.sqlite3     (JARVIS_CONNAISSANCES_DIR le remplace : tests)
      reglages    nom, description, lecteurs (rôles du foyer, en JSON)
      documents   un par fichier : titre, chemin, empreinte (sha256 : un même fichier n'entre qu'une fois), étiquettes,
                  état d'indexation (attente, cours, pret, refuse, echec) et sa raison, modèle des vecteurs, compteurs
      passages    le texte de chaque passage, sa page, son vecteur (float32, normalisé) et le modèle qui l'a calculé
      passages_mots   l'index plein texte FTS5 des passages (même découpage des mots que l'index de la mémoire,
                  `brain/memoire_index.py` : sans accents, préfixes 2 à 4)

Voisins par le sens : `vec_distance_cosine` de sqlite-vec quand le paquet est installé, sinon numpy (même résultat).
Les passages d'un document sont remplacés d'un coup quand il est réindexé ; le fichier d'origine n'est jamais touché.
"""

from __future__ import annotations

import json
import logging
import os
import re
import sqlite3
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from pathlib import Path
from typing import Any

import numpy as np

logger = logging.getLogger("jarvis.connaissances")

ATTENTE, COURS, PRET, REFUSE, ECHEC = "attente", "cours", "pret", "refuse", "echec"
ETATS = (ATTENTE, COURS, PRET, REFUSE, ECHEC)
NOM = re.compile(r"^[a-z][a-z0-9_-]{1,31}$")
_CHAMPS = (
    "titre",
    "chemin",
    "empreinte",
    "taille",
    "etiquettes",
    "etat",
    "erreur",
    "modele",
    "pages",
    "passages",
    "ajoute",
    "indexe",
)
_SCHEMA = """
CREATE TABLE IF NOT EXISTS reglages (cle TEXT PRIMARY KEY, valeur TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS documents (
    id TEXT PRIMARY KEY, titre TEXT NOT NULL, chemin TEXT NOT NULL, empreinte TEXT NOT NULL UNIQUE,
    taille INTEGER NOT NULL DEFAULT 0, etiquettes TEXT NOT NULL DEFAULT '[]', etat TEXT NOT NULL DEFAULT 'attente',
    erreur TEXT NOT NULL DEFAULT '', modele TEXT NOT NULL DEFAULT '', pages INTEGER NOT NULL DEFAULT 0,
    passages INTEGER NOT NULL DEFAULT 0, ajoute TEXT NOT NULL DEFAULT '', indexe TEXT NOT NULL DEFAULT '');
CREATE TABLE IF NOT EXISTS passages (
    id INTEGER PRIMARY KEY, doc_id TEXT NOT NULL, ordre INTEGER NOT NULL, page INTEGER NOT NULL DEFAULT 0,
    texte TEXT NOT NULL, modele TEXT NOT NULL DEFAULT '', vecteur BLOB);
CREATE INDEX IF NOT EXISTS passages_doc ON passages(doc_id);
CREATE INDEX IF NOT EXISTS passages_modele ON passages(modele);
CREATE VIRTUAL TABLE IF NOT EXISTS passages_mots USING fts5(
    texte, content='passages', content_rowid='id', tokenize = "unicode61 remove_diacritics 2", prefix = '2 3 4');
CREATE TRIGGER IF NOT EXISTS passages_ai AFTER INSERT ON passages BEGIN
    INSERT INTO passages_mots(rowid, texte) VALUES (new.id, new.texte); END;
CREATE TRIGGER IF NOT EXISTS passages_ad AFTER DELETE ON passages BEGIN
    INSERT INTO passages_mots(passages_mots, rowid, texte) VALUES ('delete', old.id, old.texte); END;
"""


def dossier() -> Path:
    brut = os.environ.get("JARVIS_CONNAISSANCES_DIR", "").strip()  # variable technique (tests)
    return Path(brut).expanduser() if brut else Path.home() / ".local/share/jarvis/connaissances"


def chemin(base: str) -> Path:
    if not NOM.match(base):
        raise ValueError(f"nom de base invalide « {base} » (minuscules, chiffres, - et _)")
    return dossier() / f"{base}.sqlite3"


def existantes() -> list[str]:
    d = dossier()
    return sorted(p.stem for p in d.glob("*.sqlite3") if NOM.match(p.stem)) if d.is_dir() else []


def _vec(c: sqlite3.Connection) -> bool:
    """Charge sqlite-vec s'il est installé ; sinon numpy fera le calcul."""
    try:
        import sqlite_vec

        c.enable_load_extension(True)
        sqlite_vec.load(c)
        c.enable_load_extension(False)
        return True
    except Exception as exc:  # noqa: BLE001 — paquet absent ou extensions interdites : numpy
        logger.debug("connaissances · sqlite-vec absent (%s) : numpy", type(exc).__name__)
        return False


class Index:
    def __init__(self, base: str) -> None:
        self.base = base
        self.chemin = chemin(base)
        self.avec_vec = False

    @contextmanager
    def ouvrir(self) -> Iterator[sqlite3.Connection]:
        neuf = not self.chemin.exists()
        self.chemin.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        c = sqlite3.connect(self.chemin, timeout=30)
        try:
            c.execute("PRAGMA journal_mode=WAL")
            c.executescript(_SCHEMA)
            if neuf:
                self.chemin.chmod(0o600)  # une base peut contenir des papiers de la famille
            self.avec_vec = _vec(c)
            with c:
                yield c
        finally:
            c.close()

    # ── réglages de la base ──
    def reglages(self) -> dict[str, Any]:
        with self.ouvrir() as c:
            return {k: json.loads(v) for k, v in c.execute("SELECT cle, valeur FROM reglages")}

    def regler(self, **valeurs: Any) -> None:
        with self.ouvrir() as c:
            c.executemany(
                "INSERT OR REPLACE INTO reglages VALUES (?, ?)",
                [(k, json.dumps(v, ensure_ascii=False)) for k, v in valeurs.items()],
            )

    # ── documents ──
    @staticmethod
    def _doc(ligne: sqlite3.Row | tuple[Any, ...]) -> dict[str, Any]:
        d = dict(zip(("id", *_CHAMPS), ligne, strict=True))
        d["etiquettes"] = json.loads(d["etiquettes"] or "[]")
        return d

    def documents(self) -> list[dict[str, Any]]:
        with self.ouvrir() as c:
            lignes = c.execute(f"SELECT id, {', '.join(_CHAMPS)} FROM documents ORDER BY ajoute, titre").fetchall()
        return [self._doc(x) for x in lignes]

    def document(self, ident: str, *, par: str = "id") -> dict[str, Any] | None:
        if par not in ("id", "empreinte"):
            raise ValueError(par)
        with self.ouvrir() as c:
            x = c.execute(f"SELECT id, {', '.join(_CHAMPS)} FROM documents WHERE {par} = ?", (ident,)).fetchone()
        return self._doc(x) if x else None

    def ranger(self, doc: dict[str, Any]) -> None:
        """Ajoute ou remplace la fiche d'un document (pas ses passages)."""
        valeurs = {k: doc.get(k) for k in _CHAMPS if k in doc}
        valeurs["etiquettes"] = json.dumps(list(doc.get("etiquettes") or []), ensure_ascii=False)
        cles = ["id", *valeurs]
        with self.ouvrir() as c:
            c.execute(
                f"INSERT OR REPLACE INTO documents ({', '.join(cles)}) VALUES ({', '.join('?' * len(cles))})",
                (doc["id"], *valeurs.values()),
            )

    def maj(self, ident: str, **champs: Any) -> None:
        if inconnus := set(champs) - set(_CHAMPS):
            raise ValueError(f"champs inconnus : {inconnus}")
        if "etiquettes" in champs:
            champs["etiquettes"] = json.dumps(list(champs["etiquettes"]), ensure_ascii=False)
        with self.ouvrir() as c:
            c.execute(
                f"UPDATE documents SET {', '.join(f'{k} = ?' for k in champs)} WHERE id = ?", (*champs.values(), ident)
            )

    # ── passages ──
    def remplacer(
        self, doc_id: str, morceaux: Sequence[tuple[int, str]], modele: str, vecteurs: np.ndarray | None
    ) -> None:
        """Remplace d'un coup tous les passages du document (page, texte), avec leurs vecteurs s'il y en a."""
        if vecteurs is not None and len(vecteurs) != len(morceaux):
            raise ValueError("autant de vecteurs que de passages")
        lignes = [
            (
                doc_id,
                i,
                page,
                texte,
                modele if vecteurs is not None else "",
                vecteurs[i].astype(np.float32).tobytes() if vecteurs is not None else None,
            )
            for i, (page, texte) in enumerate(morceaux)
        ]
        with self.ouvrir() as c:
            c.execute("DELETE FROM passages WHERE doc_id = ?", (doc_id,))
            c.executemany(
                "INSERT INTO passages (doc_id, ordre, page, texte, modele, vecteur) VALUES (?, ?, ?, ?, ?, ?)", lignes
            )

    def modeles(self) -> list[str]:
        with self.ouvrir() as c:
            return [m for (m,) in c.execute("SELECT DISTINCT modele FROM passages WHERE modele != ''")]

    def voisins(self, modele: str, question: np.ndarray, k: int) -> list[tuple[int, float]]:
        """(passage, similarité cosinus) des k plus proches parmi les passages de CE modèle."""
        q = question.astype(np.float32)
        with self.ouvrir() as c:
            if self.avec_vec:
                return [
                    (int(i), float(s))
                    for i, s in c.execute(
                        "SELECT id, 1 - vec_distance_cosine(vecteur, ?) AS s FROM passages "
                        "WHERE modele = ? AND length(vecteur) = ? ORDER BY s DESC LIMIT ?",
                        (q.tobytes(), modele, q.nbytes, k),
                    )
                ]
            lignes = c.execute(
                "SELECT id, vecteur FROM passages WHERE modele = ? AND length(vecteur) = ?", (modele, q.nbytes)
            ).fetchall()
        if not lignes:
            return []
        m = np.frombuffer(b"".join(v for _, v in lignes), dtype=np.float32).reshape(len(lignes), -1)
        scores = m @ q
        meilleurs = np.argsort(-scores)[:k]
        return [(int(lignes[i][0]), float(scores[i])) for i in meilleurs]

    def par_mots(self, requetes: Sequence[str], k: int) -> list[int]:
        """Les passages des requêtes FTS5, dans l'ordre (bm25), sans doublon."""
        vus: dict[int, None] = {}
        with self.ouvrir() as c:
            for r in requetes:
                try:
                    for (i,) in c.execute(
                        "SELECT rowid FROM passages_mots WHERE passages_mots MATCH ? "
                        "ORDER BY bm25(passages_mots) LIMIT ?",
                        (r, k),
                    ):
                        vus.setdefault(int(i), None)
                except sqlite3.OperationalError as exc:  # requête FTS mal formée : on passe à la suivante
                    logger.debug("connaissances · FTS : %s", exc)
                if len(vus) >= k:
                    break
        return list(vus)[:k]

    def passages(self, ids: Sequence[int]) -> dict[int, dict[str, Any]]:
        if not ids:
            return {}
        with self.ouvrir() as c:
            lignes = c.execute(
                f"SELECT p.id, p.doc_id, p.ordre, p.page, p.texte, d.titre, d.chemin, d.etiquettes FROM passages p "
                f"JOIN documents d ON d.id = p.doc_id WHERE p.id IN ({', '.join('?' * len(ids))}) AND d.etat = ?",
                (*ids, PRET),
            ).fetchall()
        cles = ("id", "doc_id", "ordre", "page", "texte", "titre", "chemin", "etiquettes")
        return {int(x[0]): {**dict(zip(cles, x, strict=True)), "etiquettes": json.loads(x[7] or "[]")} for x in lignes}

    def compter(self) -> dict[str, Any]:
        with self.ouvrir() as c:
            docs = dict(c.execute("SELECT etat, count(*) FROM documents GROUP BY etat").fetchall())
            n = c.execute("SELECT count(*), coalesce(sum(vecteur IS NOT NULL), 0) FROM passages").fetchone()
        taille = sum(p.stat().st_size for p in self.chemin.parent.glob(f"{self.chemin.name}*") if p.is_file())
        return {
            "documents": sum(docs.values()),
            "etats": docs,
            "passages": int(n[0]),
            "avec_vecteurs": int(n[1]),
            "taille": taille,
        }
