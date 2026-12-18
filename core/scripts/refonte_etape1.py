"""Refonte, étape 1 (5/11) : finir la migration des modules.

Déplace dans `modules/<destination>/<module>/` les derniers outils de `brain/` et les fichiers métier restés à la
racine du paquet, réécrit tous les imports (relatifs compris) vers le vrai chemin, puis supprime les fichiers de renvoi
devenus sans importeur. Aucune ligne de logique n'est modifiée : seulement des chemins.

    .venv/bin/python scripts/refonte_etape1.py            # à blanc : liste ce qui changerait
    .venv/bin/python scripts/refonte_etape1.py --faire    # pour de vrai (git mv + réécritures)
"""
from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path

CORE = Path(__file__).resolve().parents[1]
PAQUET = CORE / "jarvis_core"
FAIRE = "--faire" in sys.argv

# ── 1. Ce qui bouge : ancien module → nouveau module (chemins pointés, sans « jarvis_core. ») ──
DEPLACEMENTS: dict[str, str] = {
    # les 11 derniers outils de brain/, chacun dans le module qui déclare la majorité de ses outils
    "brain.house_tools": "modules.maison.home_assistant.house_tools",
    "brain.mail_tools": "modules.communication.messages.mail_tools",
    "brain.notes_tools": "modules.memoire.memoire.notes_tools",
    "brain.apps_tools": "modules.bureau.systeme.apps_tools",
    "brain.computer_tools": "modules.bureau.omarchy.computer_tools",
    "brain.desktop_plus_tools": "modules.bureau.mains.desktop_plus_tools",
    "brain.dev_tools": "modules.dev.projets.dev_tools",
    "brain.dev_protocol_tools": "modules.dev.projets.dev_protocol_tools",
    "brain.projets_tools": "modules.dev.projets.projets_tools",
    "brain.studio_tools": "modules.dev.sessions.studio_tools",
    # la logique métier restée dans brain/
    "brain.c3d_apercu": "modules.dev.conception_3d.c3d_apercu",
    "brain.c3d_mesure": "modules.dev.conception_3d.c3d_mesure",
    "brain.c3d_modeles": "modules.dev.conception_3d.c3d_modeles",
    "brain.tv_verif": "modules.maison.cinema.tv_verif",
    "brain.revisions": "modules.famille.ecole.revisions",
    # la logique métier restée à la racine
    "personas": "modules.famille.personas.personas",
    "personas_fiches": "modules.famille.personas.personas_fiches",
    "carnets": "modules.famille.personas.carnets",
    "rituels": "modules.famille.personas.rituels",
    "humour": "modules.corps.soi.humour",
    "telephone": "modules.satellites.android.telephone",
    "telephone_maison": "modules.satellites.android.telephone_maison",
    "gestures": "modules.corps.vision.gestures",
    "perception_dispatch": "modules.corps.vision.perception_dispatch",
    "vision_objects": "modules.corps.vision.vision_objects",
    "camera_access": "modules.corps.vision.camera_access",
    "oww_leger": "modules.corps.son.oww_leger",
    "cursor_agents": "modules.dev.sessions.cursor_agents",
}

# les tests qui suivent leur code
TESTS: dict[str, str] = {
    "_smoke_camera_access": "modules.corps.vision",
    "_smoke_gestes_pause": "modules.corps.vision",
    "_smoke_conception3d": "modules.dev.conception_3d",
    "_smoke_cursor_agents": "modules.dev.sessions",
    "_smoke_studio_guard": "modules.dev.sessions",
    "_smoke_telephone": "modules.satellites.android",
    "_smoke_tv_verif": "modules.maison.cinema",
    "_smoke_personas_fiches": "modules.famille.personas",
    "_smoke_personas_programmes": "modules.famille.personas",
    "_smoke_seance": "modules.famille.personas",
    "_smoke_projets": "modules.dev.projets",
    "_smoke_computer_guard": "modules.bureau.omarchy",
}

RENVOI = re.compile(r"^from jarvis_core\.(\S+) import (\w+) as _module$", re.M)


def _chemin(mod: str) -> Path:
    return PAQUET / (mod.replace(".", "/") + ".py")


def renvois() -> dict[str, str]:
    """Les fichiers de renvoi existants : ancien module → vrai module."""
    out = {}
    for p in list(PAQUET.glob("*.py")) + list((PAQUET / "brain").glob("*.py")):
        txt = p.read_text(encoding="utf-8")
        if "désigne le MÊME module" not in txt:
            continue
        m = RENVOI.search(txt)
        if not m:
            continue
        ancien = p.relative_to(PAQUET).with_suffix("").as_posix().replace("/", ".")
        out[ancien] = f"{m.group(1)}.{m.group(2)}"
    return out


def _paquet_de(fichier: Path) -> str:
    """Le paquet (pointé, sans « jarvis_core ») dans lequel vit un fichier."""
    rel = fichier.relative_to(PAQUET).parent.as_posix()
    return "" if rel == "." else rel.replace("/", ".")


def _resoudre(paquet: str, points: str, reste: str) -> str:
    """`from ..x import` depuis `paquet` → chemin absolu (sans « jarvis_core. »)."""
    parts = paquet.split(".") if paquet else []
    for _ in range(len(points) - 1):
        parts = parts[:-1]
    base = ".".join(parts)
    if reste:
        return f"{base}.{reste}" if base else reste
    return base


_FROM = re.compile(r"^(\s*)from (\.{1,3})?([\w.]*) import (.+?)(\s*#.*)?$")
_LISTE = re.compile(r"^[\w, ]+$")


def reecrire(fichier: Path, moves: dict[str, str], absolutiser: bool) -> str:
    """Les imports de `fichier` réécrits : relatifs résolus si `absolutiser`, et chaque module déplacé visé par son nouveau
    chemin. Les chaînes `jarvis_core.<ancien>` sont remplacées aussi (remplacements de tests, import_module)."""
    paquet = _paquet_de(fichier)
    lignes = fichier.read_text(encoding="utf-8").split("\n")
    out = []
    for l in lignes:
        m = _FROM.match(l)
        if m and (m.group(2) or m.group(3).startswith("jarvis_core")):
            indent, points, mod, noms, comm = m.groups()
            comm = comm or ""
            if points:
                abs_mod = _resoudre(paquet, points, mod)
            else:
                abs_mod = mod[len("jarvis_core"):].lstrip(".")
            # cas A : `from <mod> import X` où <mod> lui-même a bougé
            if abs_mod in moves:
                out.append(f"{indent}from jarvis_core.{moves[abs_mod]} import {noms}{comm}")
                continue
            # cas B : `from <paquet> import a, b` où a ou b ont bougé (listes sans parenthèses seulement)
            if _LISTE.match(noms):
                gardes, bouges = [], []
                for n in [x.strip() for x in noms.split(",") if x.strip()]:
                    base = n.split(" as ")[0].strip()
                    cible = f"{abs_mod}.{base}" if abs_mod else base
                    (bouges if cible in moves else gardes).append((n, cible))
                if bouges:
                    if gardes:
                        pref = f"jarvis_core.{abs_mod}" if abs_mod else "jarvis_core"
                        if not absolutiser and points:
                            pref = points + mod
                        out.append(f"{indent}from {pref} import {', '.join(n for n, _ in gardes)}{comm}")
                    for n, cible in bouges:
                        nouveau = moves[cible]
                        pkg, _, nom = nouveau.rpartition(".")
                        alias = n.split(" as ")[1].strip() if " as " in n else None
                        out.append(f"{indent}from jarvis_core.{pkg} import {nom}" + (f" as {alias}" if alias else "") + comm)
                    continue
            # cas C : un import relatif dans un fichier qui bouge → absolu, même cible
            if absolutiser and points:
                pref = f"jarvis_core.{abs_mod}" if abs_mod else "jarvis_core"
                out.append(f"{indent}from {pref} import {noms}{comm}")
                continue
        out.append(l)
    txt = "\n".join(out)
    # chaînes et `import jarvis_core.x.y` : du plus long au plus court pour ne pas tronquer telephone_maison en telephone
    for ancien in sorted(moves, key=len, reverse=True):
        txt = re.sub(rf"\bjarvis_core\.{re.escape(ancien)}\b", f"jarvis_core.{moves[ancien]}", txt)
    return txt


def main() -> int:
    moves = dict(DEPLACEMENTS)
    anciens_renvois = renvois()
    for ancien, vrai in anciens_renvois.items():
        if ancien in moves:
            print(f"!! {ancien} est déjà un renvoi vers {vrai}")
            return 1
        moves[ancien] = vrai
    manquants = [a for a in DEPLACEMENTS if not _chemin(a).exists()]
    if manquants:
        print("!! introuvables :", manquants)
        return 1
    a_bouger = {_chemin(a): _chemin(n) for a, n in DEPLACEMENTS.items()}
    for t, dest in TESTS.items():
        a_bouger[PAQUET / f"{t}.py"] = PAQUET / dest.replace(".", "/") / "tests" / f"{t}.py"
    fichiers_renvois = {_chemin(a) for a in anciens_renvois}

    modifies = 0
    for p in sorted(PAQUET.rglob("*.py")):
        if "__pycache__" in p.parts or p in fichiers_renvois:
            continue
        nouveau = reecrire(p, moves, absolutiser=p in a_bouger)
        if nouveau != p.read_text(encoding="utf-8"):
            modifies += 1
            if FAIRE:
                p.write_text(nouveau, encoding="utf-8")
            else:
                print(f"  réécrit : {p.relative_to(CORE)}")
    print(f"{modifies} fichiers réécrits")

    for src, dst in a_bouger.items():
        print(f"  déplace : {src.relative_to(PAQUET)} → {dst.relative_to(PAQUET)}")
        if FAIRE:
            dst.parent.mkdir(parents=True, exist_ok=True)
            subprocess.run(["git", "mv", str(src), str(dst)], check=True, cwd=CORE)
    if FAIRE:
        for d in {dst.parent for dst in a_bouger.values()}:
            for init in (d / "__init__.py", (d.parent / "__init__.py") if d.name == "tests" else None):
                if init is not None and not init.exists():
                    init.write_text("", encoding="utf-8")
                    subprocess.run(["git", "add", str(init)], check=True, cwd=CORE)
                    print(f"  créé : {init.relative_to(PAQUET)}")

    # les renvois : supprimés s'ils n'ont plus un seul importeur (code ou chaîne)
    for ancien, p in sorted((a, _chemin(a)) for a in anciens_renvois):
        motif = re.compile(rf"\bjarvis_core\.{re.escape(ancien)}\b|from \.{{1,2}}{re.escape(ancien.rsplit('.', 1)[-1])}\b")
        restes = [
            q for q in PAQUET.rglob("*.py")
            if "__pycache__" not in q.parts and q != p and q not in fichiers_renvois and motif.search(q.read_text(encoding="utf-8"))
        ]
        if restes:
            print(f"  garde le renvoi {ancien} : encore cité par {[str(q.relative_to(PAQUET)) for q in restes]}")
        else:
            print(f"  supprime le renvoi {ancien}")
            if FAIRE:
                subprocess.run(["git", "rm", "-q", str(p)], check=True, cwd=CORE)
    return 0


if __name__ == "__main__":
    sys.exit(main())
