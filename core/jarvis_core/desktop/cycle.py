"""Arrêt, redémarrage et démarrage de Jarvis : il SAUVEGARDE, le DIT, le MONTRE, puis REPREND où il en était.

Avant l'arrêt (jarvis-avant-arret, ExecStop de jarvis-core.service, envoie « arret <genre> » au Core) :
  « Je sauvegarde le travail en cours. » → instantanés git du travail non commité des agents et des tâches de Claude Code
  (refs/jarvis/sauvegardes/…, rien n'est touché dans les dossiers), états des projets sur disque ; pour l'ordinateur
  (redémarrage ou extinction) : l'âge de la dernière copie vérifiée de la mémoire (memoire/sauvegarde.py la fait chaque
  jour ; pas ici, la session est fermée en 5 s) → « Sauvegarde terminée. Redémarrage en cours. » — chaque étape cochée.
Au démarrage : écran de démarrage (noyau, micro, voix, caméra et gestes, mémoire, reprise des projets) coché au fil de l'eau,
  « Redémarrage effectué » / « Tous les systèmes sont opérationnels », « Je reprends où on en était : … », puis l'écran
  s'efface et laisse le bureau Omarchy.

L'interface reçoit {"t": "systeme", "mode", "titre", "etapes": [{"nom", "etat", "detail"}], "fin"} (useJarvisLive → SystemeScreen)
et overlay.py s'affiche dès qu'un tel message arrive.
"""
from __future__ import annotations

import asyncio
import json
import logging
import subprocess
import time
from pathlib import Path
from typing import Any

logger = logging.getLogger("jarvis.desktop.cycle")

STATE = Path.home() / ".local/state/jarvis"
PRET = STATE / "arret-pret"                       # écrit quand la sauvegarde est finie : jarvis-avant-arret peut rendre la main
MARQUE = STATE / "redemarrage.json"
PALAIS = Path.home() / ".local/share/jarvis/memoire"  # l'index de la mémoire (brain/memoire_index.py)

TITRES = {"redemarrage": "Redémarrage de Jarvis", "arret": "Arrêt de Jarvis", "redemarrage-pc": "Redémarrage de l'ordinateur",
          "extinction": "Extinction de l'ordinateur", "demarrage": "Démarrage de Jarvis", "retour": "Jarvis redémarre"}
FIN_ARRET = {"redemarrage": "Redémarrage en cours.", "arret": "Arrêt en cours.", "redemarrage-pc": "Redémarrage de l'ordinateur en cours.",
             "extinction": "Extinction en cours."}


class Checklist:
    """Liste d'étapes cochée au fur et à mesure, envoyée entière à chaque changement (l'interface peut arriver en retard)."""

    def __init__(self, bridge: Any, mode: str, noms: list[str]) -> None:
        self.bridge, self.mode = bridge, mode
        self.etapes = [{"nom": n, "etat": "attente", "detail": ""} for n in noms]

    def _envoyer(self, fin: bool = False) -> None:
        try:
            self.bridge.emit({"t": "systeme", "mode": self.mode, "titre": TITRES.get(self.mode, "Jarvis"),
                              "etapes": self.etapes, "fin": fin})
        except Exception:  # noqa: BLE001 — l'écran est un plus, jamais un blocage
            pass

    def debut(self, i: int) -> None:
        self.etapes[i]["etat"] = "en_cours"
        self._envoyer()

    def fait(self, i: int, ok: bool = True, detail: str = "") -> None:
        self.etapes[i].update(etat="ok" if ok else "echec", detail=detail[:90])
        self._envoyer()

    def fin(self) -> None:
        self._envoyer(fin=True)


# ── Sauvegardes ───────────────────────────────────────────────────────────────────────────────────────────────────

def _git(cwd: Path, *args: str) -> tuple[int, str]:
    try:
        p = subprocess.run(["git", "-C", str(cwd), *args], capture_output=True, text=True, timeout=30)
        return p.returncode, p.stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return 1, ""


def instantane(dossier: Path, etiquette: str, stamp: str) -> str | None:
    """Instantané du travail non commité, SANS toucher au dossier (git stash create + ref). → nom de la ref, ou None."""
    if not (dossier / ".git").exists():
        return None
    _, sha = _git(dossier, "stash", "create", f"Sauvegarde Jarvis {stamp} · {etiquette}")
    if not sha:
        return None                                   # rien de non commité : rien à sauver
    ref = f"refs/jarvis/sauvegardes/{stamp}-{etiquette}"
    code, _ = _git(dossier, "update-ref", ref, sha)
    return ref if code == 0 else None


def dossiers_au_travail() -> list[tuple[Path, str]]:
    """(dossier, étiquette) où des agents travaillent : worktrees des projets de l'orchestrateur, tâches de Claude Code."""
    from jarvis_core.modules.dev.sessions import orchestrateur_tools as O
    from jarvis_core.modules.dev.sessions import studio_tools as S
    from jarvis_core.socle.moteur import orchestrateur_regles as R

    out: list[tuple[Path, str]] = []
    for name, eq in list(O._equipes.items()):
        if eq.jobs or eq.actif:
            out += [(R.worktree(eq.folder, role), f"{name}-{role}") for role in R.ROLES if R.worktree(eq.folder, role).is_dir()]
    for name in list(S._jobs) + list(S._en_cours()):
        d = S.PROJECTS / name
        if d.is_dir() and all(d != p for p, _ in out):
            out.append((d, name))
    return out


def sauver_projets(stamp: str) -> tuple[int, int]:
    """États des projets sur disque + instantanés git. → (dossiers vus, instantanés pris)."""
    from jarvis_core.modules.dev.sessions import orchestrateur_tools as O

    for eq in list(O._equipes.values()):
        try:
            eq.sauver()
        except OSError:
            pass
    vus = dossiers_au_travail()
    pris = sum(1 for d, e in vus if instantane(d, e.replace("/", "-"), stamp))
    return len(vus), pris


# ── Avant l'arrêt ─────────────────────────────────────────────────────────────────────────────────────────────────

async def avant_arret(agent: Any, genre: str) -> None:
    """Sauvegarde, annonce et liste à l'écran, puis marque PRET (le script d'arrêt rend alors la main à systemd)."""
    genre = genre if genre in FIN_ARRET else "redemarrage"
    pc = genre in ("redemarrage-pc", "extinction")
    stamp = time.strftime("%Y%m%d-%H%M%S")
    noms = ["Sauvegarde des projets en cours"] + (["Copie de la mémoire"] if pc else []) + [FIN_ARRET[genre].rstrip(".")]
    ck = Checklist(agent.bridge, genre, noms)
    try:
        agent.bridge.emit({"t": "ui_cmd", "cmd": "open"})
        ck._envoyer()
        await _dire(agent, "Je sauvegarde le travail en cours.")
        ck.debut(0)
        vus, pris = await asyncio.to_thread(sauver_projets, stamp)
        ck.fait(0, detail=f"{pris} instantané(s) sur {vus} dossier(s) au travail" if vus else "aucun travail en cours")
        i = 1
        if pc:
            ck.debut(1)
            from jarvis_core.memoire import sauvegarde

            ok, detail = await asyncio.to_thread(sauvegarde.dernier_etat)
            ck.fait(1, ok=ok, detail=detail)
            i = 2
        ck.debut(i)
        await _dire(agent, "Sauvegarde terminée. " + FIN_ARRET[genre])
        ck.fait(i)
        ck.fin()
        logger.info("avant l'arrêt (%s) : %d dossier(s), %d instantané(s)", genre, vus, pris)
    except Exception:  # noqa: BLE001 — l'arrêt ne doit jamais rester bloqué
        logger.exception("sauvegarde avant l'arrêt")
    finally:
        try:
            STATE.mkdir(parents=True, exist_ok=True)
            MARQUE.write_text(json.dumps({"t": time.time(), "prevu": True, "genre": genre, "annonce": True}), encoding="utf-8")
            PRET.write_text(stamp, encoding="utf-8")
        except OSError:
            pass


async def _dire(agent: Any, texte: str) -> None:
    try:
        await asyncio.wait_for(agent._say_now(texte), 15)
        if (parole := getattr(agent, "_derniere_parole", None)) is not None:   # dite jusqu'au bout avant la suite
            await asyncio.wait_for(parole, 15)
    except Exception:  # noqa: BLE001 — pas de voix (réseau coupé) : l'écran suffit
        pass


_NE_A = time.monotonic()


def redemarrer(delai_s: float = 2.5) -> str:
    """« Redémarre-toi » : le Core demande à systemd de le relancer. La sauvegarde et l'annonce sont celles de l'arrêt (ExecStop) ;
    le délai laisse partir la réponse. Rend la phrase à dire. Jamais pour un enfant, ni deux fois de suite."""
    from jarvis_core.agents import roles
    from jarvis_core.socle.langue.lang import english

    if roles.role_courant() == roles.ENFANT:
        return "That one is for the grown-ups of the house." if english() else "Ça, c'est réservé aux adultes de la maison."
    if time.monotonic() - _NE_A < 60:
        return "I have only just restarted." if english() else "Je viens juste de redémarrer."
    asyncio.get_running_loop().call_later(delai_s, _relancer)
    return "Restarting, back in a moment." if english() else "Je redémarre, je reviens tout de suite."


def _relancer() -> None:
    logger.info("redémarrage demandé à la voix ou au clavier")
    subprocess.Popen(["systemctl", "--user", "--no-block", "restart", "jarvis-core.service"],
                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


# ── Au démarrage ──────────────────────────────────────────────────────────────────────────────────────────────────

async def demarrage(agent: Any) -> None:
    """Écran de démarrage coché au fil de l'eau, annonce, reprise des projets ; puis la constellation, qui reste (samir, 22/12)."""
    try:
        info = json.loads(MARQUE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        info = {}
    MARQUE.unlink(missing_ok=True)
    recent = time.time() - float(info.get("t") or 0) < 900
    genre = str(info.get("genre") or "")
    redemarrage_core = recent and genre in ("redemarrage", "arret", "") and bool(info)
    erreur = recent and info and not info.get("prevu", True)
    ck = Checklist(agent.bridge, "retour" if redemarrage_core else "demarrage",
                   ["Noyau de Jarvis", "Micro", "Voix", "Caméra et gestes", "Mémoire", "Reprise des projets"])
    agent.bridge.emit({"t": "ui_cmd", "cmd": "open"})
    ck._envoyer()
    ck.fait(0)
    ck.debut(1)
    for _ in range(40):                                        # le micro s'ouvre en quelques secondes
        if getattr(agent, "_mic_open", False):
            break
        await asyncio.sleep(0.5)
    ck.fait(1, ok=getattr(agent, "_mic_open", False), detail="" if getattr(agent, "_mic_open", False) else "micro indisponible")
    ck.debut(2)
    cache = getattr(agent.orch, "voice_cache", None)
    ck.fait(2, ok=cache is not None, detail="pack vocal chargé" if cache is not None else "voix de secours")
    ck.debut(3)
    from . import gestures_cam

    for _ in range(20):
        if time.monotonic() - gestures_cam.last_read[0] < 10:
            break
        await asyncio.sleep(0.5)
    cam = time.monotonic() - gestures_cam.last_read[0] < 10
    ck.fait(3, ok=cam, detail="" if cam else "caméra muette")
    ck.debut(4)
    ck.fait(4, detail="palais de mémoire" if PALAIS.is_dir() else "")
    # L'annonce : redémarrage du Core (prévu ou après une erreur) ou démarrage de l'ordinateur
    if erreur:
        await _cue(agent, "recovery_restart_ok")
    elif redemarrage_core:
        await _cue(agent, "device_restarted")
    await _cue(agent, "boot_complete")
    ck.debut(5)
    repris = await agent._reprendre_travaux()
    ck.fait(5, detail=", ".join(repris) if repris else "rien en cours")
    if repris:
        await _dire(agent, "Reprise des travaux d'avant le redémarrage : " + ", ".join(repris) + ".")
    ck.fin()
    await asyncio.sleep(3)
    await _ouvrir_constellation(agent)
    logger.info("démarrage terminé (%s) · repris : %s", ck.mode, ", ".join(repris) or "rien")


async def _ouvrir_constellation(agent: Any) -> bool:
    """Le démarrage fini, la constellation s'ouvre d'elle-même. Il vient de parler et garde l'oreille ouverte quelques secondes :
    on attend qu'il soit libre (30 s au plus) ; si quelqu'un lui demande quelque chose entre-temps, l'écran est à sa demande."""
    from jarvis_core.socle.util import ui_hook

    for _ in range(60):
        if agent._thinking() or getattr(agent._voix_pipecat, "etat_voix", "") == "thinking":
            logger.info("constellation du démarrage : une demande est en cours, l'écran lui revient")
            return False
        if not agent._busy():
            ui_hook.show("constellation", montrer=True)
            return True
        await asyncio.sleep(0.5)
    logger.info("constellation du démarrage : toujours occupé après 30 s, laissée fermée")
    return False


async def _cue(agent: Any, event: str) -> None:
    for _ in range(40):                                        # au plus ~20 s : jamais par-dessus quelqu'un
        if await agent.say_cached(event):
            return
        await asyncio.sleep(0.5)
