"""Poser Jarvis sur la session (chantier « Jarvis structuré », étape 11) : unités systemd, raccourcis Hyprland, commandes.

    omarchy/installer                       à blanc : ce qui serait posé, rien n'est écrit (par défaut)
    omarchy/installer --cible /tmp/essai    à blanc, comme si $HOME était /tmp/essai
    omarchy/installer --poser [--cible D]   pose vraiment (dans $HOME, ou dans D)

Ce qui est posé, tout depuis le dépôt (rien n'est recopié ici) :
  - chaque unité de omarchy/systemd (*.service, *.timer) dans ~/.config/systemd/user (copie, 0644) ;
  - chaque commande exécutable `jarvis*` de omarchy/bin en lien dans ~/.local/bin ;
  - les raccourcis de l'interface (F12, Super+Maj+J → jarvis-ui toggle) ajoutés à ~/.config/hypr/bindings.lua s'ils n'y
    sont pas, avec le même bloc et le même repère que jarvis-restore-omarchy (jamais d'écrasement ; un bindings.lua
    absent n'est pas créé : c'est Omarchy qui le fournit).

Rien n'est démarré ni activé : après `--poser` dans $HOME, seul `systemctl --user daemon-reload` est lancé, et la liste
des `systemctl --user enable` à faire est affichée (la voix Pipecat, en option, n'y est pas). Idempotent : un fichier
déjà identique est « en place ». install.sh et bootstrap.sh (installation complète d'une machine neuve : paquets,
Python, interface, Home Assistant…) restent les mêmes.
"""

from __future__ import annotations

import argparse
import filecmp
import os
import shutil
import subprocess
import sys
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

DEPOT = Path(__file__).resolve().parents[2]
UNITES = DEPOT / "omarchy" / "systemd"
COMMANDES = DEPOT / "omarchy" / "bin"
# Le bloc des raccourcis, tel que jarvis-restore-omarchy l'écrit (même repère, même présence testée).
REPERE = "jarvis-ui"
PRESENT = '"jarvis-ui toggle"'
RACCOURCIS = 'o.bind("F12", "Interface Jarvis", "jarvis-ui toggle")\no.bind("SUPER + SHIFT + J", "Interface Jarvis", "jarvis-ui toggle")'
# Les unités à activer au démarrage de la session, comme bootstrap.sh (la voix Pipecat est en option, JARVIS_VOIX).
A_ACTIVER = (
    "jarvis-core.service",
    "jarvis-interface.service",
    "jarvis-artifacts.service",
    "jarvis-mdns.service",
    "jarvis-whatsapp.service",
    "jarvis-clean-recording.service",
    "jarvis-temp-log.timer",
)


@dataclass(frozen=True)
class Action:
    genre: str  # « unité », « commande », « raccourci »
    source: Path | None
    cible: Path
    statut: str  # « à poser », « en place », « à remplacer », « absent » (fichier d'Omarchy manquant)


def _unites(cible: Path) -> list[Action]:
    dossier = cible / ".config/systemd/user"
    sortie = []
    for src in sorted(p for p in UNITES.iterdir() if p.suffix in (".service", ".timer")):
        dst = dossier / src.name
        statut = (
            "à poser" if not dst.exists() else "en place" if filecmp.cmp(src, dst, shallow=False) else "à remplacer"
        )
        sortie.append(Action("unité", src, dst, statut))
    return sortie


def _commandes(cible: Path) -> list[Action]:
    dossier = cible / ".local/bin"
    sortie = []
    for src in sorted(COMMANDES.iterdir()):
        if not (src.is_file() and src.name.startswith("jarvis") and os.access(src, os.X_OK)):
            continue
        dst = dossier / src.name
        if dst.is_symlink() and dst.resolve() == src.resolve():
            statut = "en place"
        else:
            statut = "à remplacer" if dst.exists() or dst.is_symlink() else "à poser"
        sortie.append(Action("commande", src, dst, statut))
    return sortie


def _vivant(texte: str) -> str:
    """Les lignes non commentées (un exemple commenté ne compte pas), comme jarvis-restore-omarchy."""
    return "\n".join(ligne for ligne in texte.splitlines() if not ligne.lstrip().startswith(("--", "#")))


def _raccourcis(cible: Path) -> list[Action]:
    fichier = cible / ".config/hypr/bindings.lua"
    if not fichier.is_file():
        return [Action("raccourci", None, fichier, "absent")]
    present = PRESENT in _vivant(fichier.read_text(encoding="utf-8"))
    return [Action("raccourci", None, fichier, "en place" if present else "à poser")]


def plan(cible: Path) -> list[Action]:
    return _unites(cible) + _commandes(cible) + _raccourcis(cible)


def _poser_une(a: Action) -> None:
    if a.genre == "unité" and a.source is not None:
        a.cible.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(a.source, a.cible)
        a.cible.chmod(0o644)
    elif a.genre == "commande" and a.source is not None:
        a.cible.parent.mkdir(parents=True, exist_ok=True)
        if a.cible.is_symlink() or a.cible.exists():
            a.cible.unlink()  # un ancien lien ou une ancienne copie de la même commande
        a.cible.symlink_to(a.source)
    elif a.genre == "raccourci":
        texte = a.cible.read_text(encoding="utf-8")
        bloc = (
            f"\n\n-- >>> {REPERE} (réglage Jarvis, remis par jarvis-restore-omarchy) >>>\n{RACCOURCIS}\n"
            f"-- <<< {REPERE} <<<\n"
        )
        a.cible.write_text(texte.rstrip("\n") + bloc, encoding="utf-8")


def poser(actions: Sequence[Action]) -> list[Action]:
    """Pose ce qui manque ou a changé ; rend les actions faites."""
    faites = [a for a in actions if a.statut in ("à poser", "à remplacer")]
    for a in faites:
        _poser_une(a)
    return faites


def _recharger_systemd() -> None:
    try:
        subprocess.run(["systemctl", "--user", "daemon-reload"], check=False, timeout=15)
    except (OSError, subprocess.SubprocessError) as exc:
        print(f"systemctl --user daemon-reload : {exc}", file=sys.stderr)


def main(argv: Sequence[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        prog="omarchy/installer", description="Pose les unités, raccourcis et commandes de Jarvis."
    )
    ap.add_argument("--poser", action="store_true", help="écrire vraiment (sinon : à blanc)")
    ap.add_argument("--a-blanc", action="store_true", help="ne rien écrire (par défaut)")
    ap.add_argument("--cible", type=Path, default=None, help="dossier qui tient lieu de $HOME (essai)")
    a = ap.parse_args(list(sys.argv[1:] if argv is None else argv))
    cible = (a.cible or Path.home()).expanduser().resolve()
    ecrire = a.poser and not a.a_blanc
    actions = plan(cible)
    print(f"Installation de Jarvis dans {cible}" + ("" if ecrire else " (à blanc : rien n'est écrit)"))
    for x in actions:
        print(f"  {x.statut:<12} {x.genre:<10} {x.cible}")
    if not ecrire:
        print("Pour poser : omarchy/installer --poser")
        return 0
    faites = poser(actions)
    print(f"{len(faites)} posé(s).")
    if cible == Path.home().resolve() and any(x.genre == "unité" for x in faites):
        _recharger_systemd()
    print("Rien n'est démarré. Pour activer : systemctl --user enable " + " ".join(A_ACTIVER))
    return 0


if __name__ == "__main__":
    sys.exit(main())
