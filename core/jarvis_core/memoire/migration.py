"""La fusion physique FUTURE des mémoires en un seul fichier SQLite (étape 8b) : écrite et testée sur des données
fictives, jamais lancée par le chantier. samir la lance lui-même, quand il le décide.

    cd core && .venv/bin/python -m jarvis_core.memoire.migration              # relevé seul : combien, d'où (rien écrit)
    cd core && .venv/bin/python -m jarvis_core.memoire.migration --appliquer  # écrit la cible (refuse si elle existe)

Ce qu'elle reprend (les sources ne sont qu'ouvertes en lecture, jamais modifiées ni déplacées) :
  decisions   journal/decisions/*.md                → portée foyer, ou projet:<nom>
  proches     ~/.config/jarvis/people.json          → personne:<clé> (souvenirs datés, importance gardée)
  carnets     ~/.config/jarvis/carnets/*/*.json     → personne:<proche> + expert:<persona> (historique)
  foyer_v2    core/data/users/*/memories.json       → foyer (sans les souvenirs oubliés, pierre tombale)
  fil         ~/.local/share/jarvis/fil/*.jsonl     → conversation:<session> (un tour = un souvenir)

Ce qu'elle ne reprend pas : l'index plein texte (il se reconstruit depuis les fichiers), les notes Obsidian (ce sont
vos documents, pas la mémoire de Jarvis), le programme et les préférences des carnets (un état, pas un souvenir).

La cible : `souvenirs(id, niveau, cle, expert, genre, texte, date, origine, ref, meta)` et son index FTS5
`souvenirs_fts`. L'identifiant est une empreinte de (origine, ref, texte) : relancer sur une cible neuve donne le même
résultat. Après la migration, les adaptateurs pourront lire la cible ; le basculement est une autre décision.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sqlite3
import sys
from collections import Counter
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Any

SCHEMA = """
CREATE TABLE souvenirs (
    id TEXT PRIMARY KEY, niveau TEXT NOT NULL, cle TEXT NOT NULL DEFAULT '', expert TEXT NOT NULL DEFAULT '',
    genre TEXT NOT NULL DEFAULT '', texte TEXT NOT NULL, date TEXT NOT NULL DEFAULT '', origine TEXT NOT NULL,
    ref TEXT NOT NULL DEFAULT '', meta TEXT NOT NULL DEFAULT '{}');
CREATE INDEX souvenirs_portee ON souvenirs (niveau, cle, expert);
CREATE VIRTUAL TABLE souvenirs_fts USING fts5(texte, content='souvenirs', tokenize = "unicode61 remove_diacritics 2");
"""
CIBLE_DEFAUT = Path.home() / ".local/share/jarvis/memoire/memoire.sqlite3"


@dataclass(frozen=True)
class Sources:
    decisions: Path
    people: Path
    carnets: Path
    utilisateurs: Path
    fil: Path

    @classmethod
    def par_defaut(cls) -> Sources:
        """Les chemins que le Core utilise aujourd'hui (lus dans les modules, jamais recopiés)."""
        from jarvis_core.auth.db import default_data_dir
        from jarvis_core.brain import fil, memory_feed
        from jarvis_core.modules.famille.personas import carnets, personas

        return cls(
            memory_feed.JOURNAL / "decisions", personas._PEOPLE, carnets.DOSSIER, default_data_dir() / "users", fil.ROOT
        )


@dataclass(frozen=True)
class Ligne:
    niveau: str
    cle: str
    expert: str
    genre: str
    texte: str
    date: str
    origine: str
    ref: str
    meta: str = "{}"

    @property
    def id(self) -> str:
        return hashlib.sha1(f"{self.origine}\0{self.ref}\0{self.texte}".encode()).hexdigest()[:20]


def _json(chemin: Path) -> Any:
    try:
        return json.loads(chemin.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def _decisions(d: Path) -> Iterator[Ligne]:
    for f in sorted(d.glob("*.md")) if d.is_dir() else []:
        try:
            lignes = f.read_text(encoding="utf-8", errors="ignore").strip().splitlines()
        except OSError:
            continue
        tete = lignes[0] if lignes else ""
        projet = tete.split("— projet", 1)[1].strip() if "— projet" in tete else ""
        corps = "\n".join(x for x in lignes[1:] if x.strip()).strip()
        if corps:
            date = f"{f.name[:10]}T{f.name[11:13]}:{f.name[13:15]}" if len(f.name) > 15 else ""
            genre = tete.removeprefix("# ").split(" du ", 1)[0].strip().lower()
            yield Ligne("projet" if projet else "foyer", projet, "", genre, corps, date, "decisions", f.name)


def _proches(f: Path) -> Iterator[Ligne]:
    gens = _json(f)
    for k, p in gens.items() if isinstance(gens, dict) else []:
        for m in p.get("memories", []) if isinstance(p, dict) else []:
            if isinstance(m, dict) and str(m.get("fact") or "").strip():
                meta = json.dumps({"importance": m.get("importance", 5)})
                yield Ligne("personne", k, "", "fait", str(m["fact"]).strip(), str(m.get("t", "")), "proches", k, meta)


def _carnets(d: Path) -> Iterator[Ligne]:
    for f in sorted(d.glob("*/*.json")) if d.is_dir() else []:
        c = _json(f)
        for h in c.get("historique", []) if isinstance(c, dict) else []:
            if isinstance(h, dict) and str(h.get("texte") or "").strip():
                yield Ligne(
                    "personne",
                    f.stem,
                    f.parent.name,
                    "seance",
                    str(h["texte"]).strip(),
                    str(h.get("t", "")),
                    "carnets",
                    f"{f.parent.name}/{f.name}",
                )


def _foyer_v2(d: Path) -> Iterator[Ligne]:
    for f in sorted(d.glob("*/memories.json")) if d.is_dir() else []:
        store = _json(f)
        items = store.get("items", []) if isinstance(store, dict) else store if isinstance(store, list) else []
        for r in items:
            if not isinstance(r, dict) or r.get("tombstone") or not str(r.get("content") or "").strip():
                continue
            if str((r.get("source") or {}).get("ref", "")) == "seed":  # les 3 souvenirs de départ, recréés par le code
                continue
            meta = json.dumps(
                {"user_id": f.parent.name, "id": r.get("id"), "titre": r.get("title")}, ensure_ascii=False
            )
            yield Ligne(
                "foyer",
                "",
                "",
                str(r.get("kind", "note")),
                str(r["content"]).strip(),
                str(r.get("created_at", "")),
                "foyer_v2",
                f"{f.parent.name}/{r.get('id', '')}",
                meta,
            )


def _fil(d: Path) -> Iterator[Ligne]:
    for f in sorted(d.glob("*.jsonl")) if d.is_dir() else []:
        for n, brut in enumerate(f.read_text(encoding="utf-8", errors="ignore").splitlines()):
            try:
                t = json.loads(brut)
            except ValueError:
                continue
            if isinstance(t, dict) and str(t.get("demande") or "").strip():
                texte = f"{t.get('qui', '')} : {t['demande']}\nJarvis : {t.get('reponse', '')}"
                yield Ligne(
                    "conversation",
                    str(t.get("session", "")),
                    "",
                    "tour",
                    texte,
                    str(t.get("heure", "")),
                    "fil",
                    f"{f.name}#{n}",
                )


def relever(s: Sources) -> list[Ligne]:
    """Tout ce qui serait repris, sans doublon (même origine, même référence, même texte)."""
    vues: dict[str, Ligne] = {}
    for gen in (
        _decisions(s.decisions),
        _proches(s.people),
        _carnets(s.carnets),
        _foyer_v2(s.utilisateurs),
        _fil(s.fil),
    ):
        for ligne in gen:
            vues.setdefault(ligne.id, ligne)
    return list(vues.values())


def bilan(lignes: list[Ligne]) -> dict[str, int]:
    """Le compte par origine : ce que le relevé affiche (jamais le contenu)."""
    return dict(sorted(Counter(x.origine for x in lignes).items()))


def ecrire(cible: Path, lignes: list[Ligne]) -> int:
    """Écrit une cible NEUVE (refuse d'écrire par-dessus une cible existante). → le nombre de souvenirs écrits."""
    if cible.exists():
        raise FileExistsError(f"la cible existe déjà : {cible} (rien n'est écrasé)")
    cible.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    tmp = cible.with_suffix(".en-cours")
    tmp.unlink(missing_ok=True)
    c = sqlite3.connect(tmp)
    try:
        c.executescript(SCHEMA)
        c.executemany(
            "INSERT INTO souvenirs (id, niveau, cle, expert, genre, texte, date, origine, ref, meta)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            [(x.id, x.niveau, x.cle, x.expert, x.genre, x.texte, x.date, x.origine, x.ref, x.meta) for x in lignes],
        )
        c.execute("INSERT INTO souvenirs_fts (souvenirs_fts) VALUES ('rebuild')")
        c.commit()
    finally:
        c.close()
    tmp.chmod(0o600)
    tmp.replace(cible)
    return len(lignes)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Fusion des mémoires de Jarvis en un seul fichier SQLite.")
    ap.add_argument("--cible", type=Path, default=CIBLE_DEFAUT)
    ap.add_argument("--appliquer", action="store_true", help="écrire la cible (sinon : relevé seul)")
    args = ap.parse_args(argv)
    lignes = relever(Sources.par_defaut())
    for origine, n in bilan(lignes).items():
        print(f"  {origine:<10} {n}")
    if not args.appliquer:
        print(f"relevé seul : {len(lignes)} souvenirs ; --appliquer écrirait {args.cible}")
        return 0
    try:
        print(f"écrit : {ecrire(args.cible, lignes)} souvenirs dans {args.cible}")
    except FileExistsError as exc:
        print(exc, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
