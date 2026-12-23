"""La sauvegarde de la mémoire : copiée pendant que le PC tourne, relue avant d'être comptée, restaurable.

    cd core && .venv/bin/python -m jarvis_core.memoire.sauvegarde                       # copier maintenant
    cd core && .venv/bin/python -m jarvis_core.memoire.sauvegarde --verifier            # relire la dernière copie
    cd core && .venv/bin/python -m jarvis_core.memoire.sauvegarde --restaurer <dossier> # l'extraire dans un dossier neuf

Jamais à l'extinction : Omarchy ferme la session en 5 s (`user@.service`), la copie y était toujours coupée en route (23
archives tronquées du 6/11 au 14/12). Le Core (`gardien`) la lance une fois par jour, dans un processus à part, en
priorité basse : la voix n'attend pas.

Une copie se fait dans « .<date>.partiel », est relue en entier (empreinte de chaque fichier), puis prend son nom. Une copie
interrompue n'a donc jamais l'air finie, et le ménage ne compte et n'efface que les copies finies.
Restaurer n'écrit jamais par-dessus Jarvis : l'arborescence est rendue à part (`maison/`, `core/`), à remettre à la main.
Ne sont pas copiés : `journal/projets-docs` (copies des dépôts, refaites seules), les clés, les notes
Obsidian, les profils de visage et de voix.
"""

from __future__ import annotations

import argparse
import asyncio
import fcntl
import hashlib
import json
import logging
import os
import shutil
import sqlite3
import subprocess
import sys
import tarfile
import time
from collections.abc import Iterator
from pathlib import Path

logger = logging.getLogger("jarvis.memoire")

MAISON = Path.home()
CORE = Path(__file__).resolve().parents[2]
SAUVEGARDES = MAISON / ".local/share/jarvis/sauvegardes"
ARCHIVE, MANIFESTE, AUTARK = "memoire.tar.gz", "manifeste.json", "autark.dump"
GARDER = 5
CHAQUE_H = 20.0  # un PC allumé à la même heure chaque jour a sa copie chaque jour
TROP_VIEUX_H = 48.0
DELAI_S = 1800
DE_LA_MAISON = (
    ".local/share/jarvis/memoire",
    ".local/share/jarvis/connaissances",
    ".local/share/jarvis/journal",
    ".local/share/jarvis/fil",
    ".local/share/jarvis/conversations",
    ".local/share/jarvis/automatisations",
    ".config/jarvis/people.json",
    ".config/jarvis/personas.json",
    ".config/jarvis/foyer.json",
    ".config/jarvis/carnets",
)
DU_CORE = ("data/jarvis.db", "data/users/*/memories.json")
SAUTES = (".local/share/jarvis/journal/projets-docs",)
BASES = (".sqlite3", ".db")
ANNEXES = ("-wal", "-shm", "-journal")  # les fichiers de travail de SQLite : compris dans la copie de la base


class SauvegardeErreur(RuntimeError):
    """Une copie impossible, abîmée ou absente."""


# ── copier ───────────────────────────────────────────────────────────────────────────────────────────────────────────
def _fichiers() -> Iterator[tuple[Path, str]]:
    """(fichier, son nom dans l'archive). Une source absente n'existe pas encore : elle est passée."""
    for prefixe, base, chemins in (("maison", MAISON, DE_LA_MAISON), ("core", CORE, DU_CORE)):
        for p in (x for rel in chemins for x in sorted(base.glob(rel))):
            for f in sorted(p.rglob("*")) if p.is_dir() else [p]:
                court = f.relative_to(base)
                if f.is_symlink() or not f.is_file() or f.name.endswith(ANNEXES):
                    continue
                if not any(court.is_relative_to(s) for s in SAUTES):
                    yield f, f"{prefixe}/{court}"


def _copier_base(src: Path, dst: Path) -> None:
    """Une base SQLite en service, copiée d'un seul état cohérent, puis contrôlée."""
    try:
        a = sqlite3.connect(f"{src.as_uri()}?mode=ro", uri=True, timeout=30)
        b = sqlite3.connect(dst)
        try:
            a.backup(b)
            verdict = b.execute("PRAGMA quick_check").fetchone()[0]
        finally:
            a.close()
            b.close()
    except sqlite3.Error as exc:
        raise SauvegardeErreur(f"base illisible : {src.name} ({exc})") from exc
    if verdict != "ok":
        raise SauvegardeErreur(f"base abîmée : {src.name} ({verdict})")


def _empreinte(p: Path) -> str:
    with p.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def _autark(dest: Path) -> str | None:
    """La base d'AUTARK, si elle tourne ; son absence n'empêche pas la copie de la mémoire."""
    if not shutil.which("pg_dump"):
        return None
    f = dest / AUTARK
    argv = ["pg_dump", "-h", "127.0.0.1", "-p", "55432", "-U", "autark", "-w", "-Fc", "-f", str(f), "autark_dev"]
    try:
        ok = subprocess.run(argv, capture_output=True, timeout=300).returncode == 0
    except (OSError, subprocess.SubprocessError):
        ok = False
    if ok:
        return _empreinte(f)
    f.unlink(missing_ok=True)
    return None


def _remplir(dest: Path) -> None:
    empreintes: dict[str, str] = {}
    copie = dest / "copie"
    with tarfile.open(dest / ARCHIVE, "w:gz", compresslevel=3) as t:
        for src, nom in _fichiers():
            # Par une copie : ni le journal qui s'allonge ni la base en service ne changent pendant l'archivage.
            try:
                if src.suffix in BASES:
                    _copier_base(src, copie)
                else:
                    shutil.copyfile(src, copie)
            except FileNotFoundError:  # effacé depuis le relevé (une purge) : il n'existe plus, rien à garder
                continue
            empreintes[nom] = _empreinte(copie)
            t.add(copie, arcname=nom)
            copie.unlink()
    if not empreintes:
        raise SauvegardeErreur("rien à copier")
    manifeste = {"fichiers": empreintes, "autark": _autark(dest)}
    (dest / MANIFESTE).write_text(json.dumps(manifeste, ensure_ascii=False, indent=1), encoding="utf-8")


def sauver(stamp: str = "") -> Path:
    """Copie, relit, range, fait le ménage. → le dossier de la copie. En cas d'échec : lève, et rien de partiel ne reste."""
    stamp = stamp or time.strftime("%Y%m%d-%H%M%S")
    SAUVEGARDES.mkdir(parents=True, exist_ok=True, mode=0o700)
    with (SAUVEGARDES / ".verrou").open("w") as verrou:
        try:
            fcntl.flock(verrou, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as exc:
            raise SauvegardeErreur("une sauvegarde est déjà en cours") from exc
        for reste in SAUVEGARDES.glob(".*.partiel"):  # une copie coupée par une extinction
            shutil.rmtree(reste)
        partiel, final = SAUVEGARDES / f".{stamp}.partiel", SAUVEGARDES / stamp
        if final.exists():
            raise SauvegardeErreur(f"{final.name} existe déjà")
        partiel.mkdir(mode=0o700)
        try:
            _remplir(partiel)
            verifier(partiel)
            for f in partiel.iterdir():
                f.chmod(0o600)
                with f.open("rb") as h:
                    os.fsync(h.fileno())
            partiel.rename(final)
        finally:
            shutil.rmtree(partiel, ignore_errors=True)
        for vieux in terminees()[GARDER:]:
            shutil.rmtree(vieux)
    return final


# ── relire, restaurer ────────────────────────────────────────────────────────────────────────────────────────────────
def verifier(dossier: Path) -> int:
    """Relit toute la copie et compare chaque empreinte. → le nombre de fichiers ; lève si quelque chose manque."""
    try:
        m = json.loads((dossier / MANIFESTE).read_text(encoding="utf-8"))
        attendus: dict[str, str] = m["fichiers"]
        vus: dict[str, str] = {}
        with tarfile.open(dossier / ARCHIVE, "r|gz") as t:
            for membre in t:
                if (f := t.extractfile(membre)) is None:
                    raise SauvegardeErreur(f"{dossier.name} : entrée inattendue « {membre.name} »")
                h = hashlib.sha256()
                while bloc := f.read(1 << 20):
                    h.update(bloc)
                vus[membre.name] = h.hexdigest()
        autark_ok = not m.get("autark") or _empreinte(dossier / AUTARK) == m["autark"]
    except (OSError, EOFError, tarfile.TarError, ValueError, KeyError) as exc:
        raise SauvegardeErreur(f"{dossier.name} : copie illisible ({type(exc).__name__})") from exc
    if vus != attendus or not autark_ok:
        raise SauvegardeErreur(f"{dossier.name} : le contenu ne correspond pas au manifeste")
    return len(vus)


def restaurer(dossier: Path, cible: Path) -> int:
    """Extrait une copie vérifiée dans un dossier neuf ou vide. → le nombre de fichiers."""
    if cible.exists() and (not cible.is_dir() or any(cible.iterdir())):
        raise SauvegardeErreur(f"{cible} n'est pas vide : choisissez un dossier neuf")
    n = verifier(dossier)
    cible.mkdir(parents=True, exist_ok=True, mode=0o700)
    with tarfile.open(dossier / ARCHIVE, "r:gz") as t:
        t.extractall(cible, filter="data")
    return n


# ── où on en est ─────────────────────────────────────────────────────────────────────────────────────────────────────
def terminees() -> list[Path]:
    """Les copies finies, la plus récente d'abord (celles d'avant ce module, sans manifeste, n'en sont pas)."""
    if not SAUVEGARDES.is_dir():
        return []
    finies = (d for d in SAUVEGARDES.iterdir() if not d.name.startswith(".") and (d / MANIFESTE).is_file())
    return sorted(finies, key=lambda d: d.name, reverse=True)


def age_h(maintenant: float | None = None) -> float | None:
    finies = terminees()
    if not finies:
        return None
    return ((maintenant or time.time()) - (finies[0] / MANIFESTE).stat().st_mtime) / 3600


def a_faire(maintenant: float | None = None) -> bool:
    age = age_h(maintenant)
    return age is None or age >= CHAQUE_H


def dernier_etat(maintenant: float | None = None) -> tuple[bool, str]:
    """(assez récente ?, phrase courte), pour la liste affichée à l'arrêt."""
    age = age_h(maintenant)
    if age is None:
        return False, "aucune copie vérifiée"
    return age <= TROP_VIEUX_H, f"dernière copie vérifiée : il y a {max(0, round(age))} h"


# ── dans le Core ─────────────────────────────────────────────────────────────────────────────────────────────────────
async def lancer() -> bool:
    """La copie, dans un processus à part et en priorité basse."""
    argv = [sys.executable, "-m", "jarvis_core.memoire.sauvegarde"]
    if shutil.which("ionice"):
        argv = ["ionice", "-c", "3", *argv]
    if shutil.which("nice"):
        argv = ["nice", "-n", "19", *argv]
    p = await asyncio.create_subprocess_exec(
        *argv, cwd=CORE, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT
    )
    try:
        sortie, _ = await asyncio.wait_for(p.communicate(), DELAI_S)
    except TimeoutError:
        p.kill()
        await p.wait()
        logger.warning("sauvegarde de la mémoire : trop longue, arrêtée")
        return False
    texte = sortie.decode(errors="replace").strip()[-300:]
    if p.returncode:
        logger.warning("sauvegarde de la mémoire impossible : %s", texte)
        return False
    logger.info("%s", texte)
    return True


async def gardien() -> None:
    """Tâche permanente du Core : une copie quand la dernière a plus de CHAQUE_H heures ; un échec est retenté."""
    await asyncio.sleep(600)  # laisse le démarrage et la première indexation finir
    while True:
        try:
            if a_faire() and not await lancer() and not dernier_etat()[0]:
                from jarvis_core.brain import evenements

                texte = f"La sauvegarde de la mémoire échoue ({dernier_etat()[1]})."
                evenements.publier("memoire", "sauvegarde", texte, cle="memoire|sauvegarde")
        except Exception:  # la tâche continue : elle réessaiera
            logger.exception("sauvegarde de la mémoire")
        await asyncio.sleep(3600)


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description="Sauvegarde de la mémoire de Jarvis")
    p.add_argument("--verifier", action="store_true", help="relire la dernière copie")
    p.add_argument("--restaurer", metavar="DOSSIER", help="extraire la copie dans un dossier neuf")
    p.add_argument("--copie", default="", help="le nom de la copie (la dernière par défaut)")
    a = p.parse_args(argv)
    try:
        if a.verifier or a.restaurer:
            choix = [d for d in terminees() if not a.copie or d.name == a.copie]
            if not choix:
                raise SauvegardeErreur("aucune copie finie de ce nom" if a.copie else "aucune copie finie")
            if a.restaurer:
                n = restaurer(choix[0], Path(a.restaurer).expanduser())
                print(f"{choix[0].name} : {n} fichiers rendus dans {a.restaurer}")
            else:
                print(f"{choix[0].name} : copie vérifiée, {verifier(choix[0])} fichiers")
            return 0
        d = sauver()
        taille = sum(f.stat().st_size for f in d.iterdir()) / 2**20
        print(f"sauvegarde de la mémoire : {d.name}, copie vérifiée, {taille:.0f} Mo")
        return 0
    except (SauvegardeErreur, OSError) as exc:
        print(f"sauvegarde : {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
