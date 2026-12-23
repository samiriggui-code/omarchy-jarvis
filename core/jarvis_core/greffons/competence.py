"""Une compétence greffée : installée épinglée, sans permissions automatiques, allumée seulement avec l'accord de samir.

- **Installer** : le dépôt est récupéré au commit de la fiche (vérifié), seuls les chemins de `garder` sont copiés
  (du texte : un fichier exécutable ou un lien symbolique fait refuser), la clé `allowed-tools` est retirée de
  l'en-tête du `SKILL.md` (décision du 21/12 : une compétence ne laisse jamais un outil tourner sans demander), et
  `greffon.json` garde les empreintes d'origine et installées. Rien n'est lié : la compétence est installée, coupée.
- **Allumer** : `owner_gate` (accord dit par samir), puis les empreintes sont revérifiées, puis le lien
  `~/.claude/skills/<nom>` est posé. Un `~/.claude/skills/<nom>` qui n'est pas notre lien n'est jamais touché.
- **Couper** retire notre lien ; **désinstaller** coupe puis supprime le dossier et la clé de `[greffons]`.
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import shutil
import stat
import subprocess
import tempfile
import time
from pathlib import Path
from typing import Any

from jarvis_core.socle.config import config

from .catalogue import Greffon, fiche

logger = logging.getLogger(__name__)

KIND = "greffon_allumer"
DELAI_GIT_S = 60
INFO = "greffon.json"


def __getattr__(nom: str) -> Path:
    """`DOSSIER` et `SKILLS` sont calculés à l'appel (HOME change dans les tests)."""
    if nom == "DOSSIER":
        return Path.home() / ".local/share/jarvis/greffons"
    if nom == "SKILLS":
        return Path.home() / ".claude/skills"
    raise AttributeError(nom)


def _dossier(nom: str) -> Path:
    return Path.home() / ".local/share/jarvis/greffons" / nom


def _lien(nom: str) -> Path:
    return Path.home() / ".claude/skills" / nom


# ── Le texte ────────────────────────────────────────────────────────────────────────────────────────────────────────


def retirer_allowed_tools(texte: str) -> tuple[str, str]:
    """(texte sans la clé `allowed-tools` de l'en-tête, lignes retirées ou « »). Seul l'en-tête (entre le premier
    `---` et le suivant) est touché ; la clé part avec ses lignes de suite indentées ; le reste reste à l'octet près."""
    lignes = texte.splitlines(keepends=True)
    if not lignes or lignes[0].rstrip("\r\n") != "---":
        return texte, ""
    sortie, retire = [lignes[0]], []
    dans_cle, fini = False, False
    for ligne in lignes[1:]:
        if fini:
            sortie.append(ligne)
            continue
        if ligne.rstrip("\r\n") == "---":
            fini, dans_cle = True, False
            sortie.append(ligne)
            continue
        if dans_cle and ligne[:1] in (" ", "\t"):
            retire.append(ligne)
            continue
        dans_cle = ligne.startswith("allowed-tools:")
        (retire if dans_cle else sortie).append(ligne)
    return "".join(sortie), "".join(retire)


def _empreintes(racine: Path) -> dict[str, str]:
    return {str(f.relative_to(racine)): hashlib.sha256(f.read_bytes()).hexdigest()
            for f in sorted(racine.rglob("*")) if f.is_file() and f.name != INFO}


def _info(nom: str) -> dict[str, Any] | None:
    try:
        return json.loads((_dossier(nom) / INFO).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


# ── Installer ───────────────────────────────────────────────────────────────────────────────────────────────────────


def _git(cwd: Path, *args: str) -> str:
    env = {**os.environ, "GIT_TERMINAL_PROMPT": "0"}
    r = subprocess.run(["git", "-C", str(cwd), *args], capture_output=True, text=True, timeout=DELAI_GIT_S, env=env)
    if r.returncode != 0:
        message = (r.stderr or r.stdout).strip()
        raise RuntimeError(message.splitlines()[-1] if message else f"git {args[0]} a échoué")
    return r.stdout.strip()


def _recuperer(g: Greffon, ou: Path) -> None:
    """Le dépôt au commit de la fiche, et aucun autre (vérifié)."""
    _git(ou, "init", "-q")
    try:
        _git(ou, "fetch", "-q", "--depth", "1", g.depot, g.commit)
    except RuntimeError as exc:
        logger.info("greffon %s : fetch du seul commit refusé (%s), dépôt entier", g.nom, exc)
        _git(ou, "fetch", "-q", g.depot)
    _git(ou, "checkout", "-q", "--detach", g.commit)
    if _git(ou, "rev-parse", "HEAD") != g.commit:
        raise RuntimeError("le dépôt n'a pas rendu le commit épinglé")


def _copier(source: Path, cible: Path, garder: tuple[str, ...]) -> None:
    """Seulement les chemins de `garder` ; un exécutable ou un lien symbolique fait tout refuser."""
    for chemin in garder:
        orig = source / chemin.rstrip("/")
        if not orig.exists() and not orig.is_symlink():
            if chemin == "SKILL.md":
                raise RuntimeError("le dépôt n'a pas de SKILL.md")
            logger.info("greffon : « %s » absent du dépôt, laissé", chemin)
            continue
        fichiers = [orig] if not orig.is_dir() or orig.is_symlink() else sorted(orig.rglob("*"))
        for f in fichiers:
            mode = f.lstat().st_mode
            if stat.S_ISLNK(mode):
                raise RuntimeError(f"lien symbolique refusé : {f.relative_to(source)}")
            if stat.S_ISDIR(mode):
                continue
            if mode & 0o111:
                raise RuntimeError(f"fichier exécutable refusé : {f.relative_to(source)}")
            dest = cible / f.relative_to(source)
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(f, dest)


def installer(g: Greffon) -> tuple[bool, str]:
    """(fait, phrase). Récupère, copie, retire `allowed-tools`, écrit `greffon.json` puis `greffons.<nom> = false`."""
    if config.greffons_ecrits().get(g.nom) is True:
        return False, f"« {g.titre} » est allumée : coupe-la avant de la réinstaller."
    with tempfile.TemporaryDirectory(prefix="jarvis-greffon-") as tmp:
        depot, prepa = Path(tmp) / "depot", Path(tmp) / "prepa"
        depot.mkdir()
        prepa.mkdir()
        try:
            _recuperer(g, depot)
            _copier(depot, prepa, g.garder)
        except (RuntimeError, OSError, subprocess.SubprocessError) as exc:
            logger.warning("greffon %s : installation refusée (%s)", g.nom, exc)
            return False, f"installation refusée : {exc}"
        origine = _empreintes(prepa)
        skill = prepa / "SKILL.md"
        texte, retire = retirer_allowed_tools(skill.read_text(encoding="utf-8"))
        skill.write_text(texte, encoding="utf-8")
        info = {"nom": g.nom, "depot": g.depot, "commit": g.commit, "installe_le": time.strftime("%Y-%m-%dT%H:%M:%S"),
                "empreintes_origine": origine, "empreintes_installees": _empreintes(prepa), "retire": retire}
        (prepa / INFO).write_text(json.dumps(info, ensure_ascii=False, indent=1), encoding="utf-8")
        dossier = _dossier(g.nom)
        dossier.parent.mkdir(parents=True, exist_ok=True)
        if dossier.exists():
            shutil.rmtree(dossier)
        shutil.move(str(prepa), dossier)
    config.ecrire_greffon(g.nom, False, source="greffons")
    suite = " ; permissions automatiques retirées" if retire else ""
    return True, f"« {g.titre} » installée au commit {g.commit[:7]}, coupée{suite}."


def apercu(nom: str) -> dict[str, Any] | None:
    """Ce que Paramètres montre avant d'allumer : le texte installé, la ligne retirée, les fichiers gardés."""
    info = _info(nom)
    if info is None:
        return None
    try:
        texte = (_dossier(nom) / "SKILL.md").read_text(encoding="utf-8")
    except OSError:
        texte = ""
    return {"texte": texte, "retire": info.get("retire", ""), "fichiers": sorted(info.get("empreintes_installees", {})),
            "commit": info.get("commit", ""), "modifie": bool(info.get("retire"))}


# ── Allumer, couper, désinstaller ──────────────────────────────────────────────────────────────────────────────────


def _notre_lien(nom: str) -> bool:
    lien = _lien(nom)
    return lien.is_symlink() and lien.resolve() == _dossier(nom).resolve()


def _refus_avant(nom: str, info: dict[str, Any]) -> str:
    if _empreintes(_dossier(nom)) != info.get("empreintes_installees"):
        return "les fichiers installés ont changé depuis l'installation : réinstalle la compétence."
    lien = _lien(nom)
    if (lien.exists() or lien.is_symlink()) and not _notre_lien(nom):
        return f"{lien} existe déjà et ne vient pas des greffons : je n'y touche pas."
    return ""


def allumer(nom: str) -> tuple[bool, str]:
    """(fait, phrase). Sans accord : (False, « ACCORD:<question> ») ; l'accord est dit par samir, puis on rappelle."""
    from jarvis_core.socle.securite import owner_gate

    info = _info(nom)
    if info is None:
        return False, "cette compétence n'est pas installée."
    if refus := _refus_avant(nom, info):
        return False, refus
    g = fiche(nom)
    titre = g.titre if g else nom
    empreinte = info["empreintes_installees"].get("SKILL.md", "")
    if owner_gate.require(KIND, nom, empreinte, what=f"l'allumage de la compétence « {titre} »"):
        return False, f"ACCORD:Dis « oui » à Jarvis pour allumer « {titre} »."
    if refus := _refus_avant(nom, info):
        return False, refus
    lien = _lien(nom)
    if not _notre_lien(nom):
        lien.parent.mkdir(parents=True, exist_ok=True)
        lien.symlink_to(_dossier(nom), target_is_directory=True)
    config.ecrire_greffon(nom, True, source="greffons")
    return True, f"« {titre} » allumée."


def couper(nom: str) -> tuple[bool, str]:
    if _notre_lien(nom):
        _lien(nom).unlink()
    if nom in config.greffons_ecrits():
        config.ecrire_greffon(nom, False, source="greffons")
    return True, "compétence coupée."


def desinstaller(nom: str) -> tuple[bool, str]:
    couper(nom)
    dossier = _dossier(nom)
    if dossier.is_dir() and not dossier.is_symlink():
        shutil.rmtree(dossier)
    config.ecrire_greffon(nom, None, source="greffons")
    return True, "compétence désinstallée."


def sante(nom: str) -> dict[str, Any]:
    """{ok, detail} : fichiers intacts, et lien en place si le greffon est allumé."""
    info = _info(nom)
    if info is None:
        return {"ok": False, "detail": "pas installée"}
    if _empreintes(_dossier(nom)) != info.get("empreintes_installees"):
        return {"ok": False, "detail": "fichiers modifiés depuis l'installation"}
    if config.greffons_ecrits().get(nom) is True and not _notre_lien(nom):
        return {"ok": False, "detail": "allumée mais le lien ~/.claude/skills manque"}
    return {"ok": True, "detail": f"commit {str(info.get('commit', ''))[:7]}"}


__all__ = ["KIND", "allumer", "apercu", "couper", "desinstaller", "installer", "retirer_allowed_tools", "sante"]
