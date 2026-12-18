"""Hyprland par ses sockets : un seul chemin pour lui parler, et son état suivi en direct.

Hyprland écoute sur deux sockets Unix, dans
``$XDG_RUNTIME_DIR/hypr/$HYPRLAND_INSTANCE_SIGNATURE/`` :

  - ``.socket.sock``  : une requête par connexion (``j/clients``, ``/dispatch …``) ;
    Hyprland répond puis ferme ;
  - ``.socket2.sock`` : le flux d'évènements, une ligne ``type>>données`` par
    évènement (``openwindow>>…``, ``workspacev2>>…``) tant que la connexion vit.

On envoie exactement les octets qu'envoie ``hyprctl`` (vérifié contre un faux
socket le 13/10) : ``hyprctl clients -j`` → ``j/clients`` ;
``hyprctl dispatch X`` → ``/dispatch X`` (X tel quel : la syntaxe Lua d'Omarchy,
``hl.dsp.window.float({ … })``, passe sans retouche). Côté réponse, on rend ce
que ``hyprctl`` aurait rendu : sortie = réponse + ``\\n``, code 7 si la réponse
commence par ``error:``, 0 sinon.

Socket absent ou en erreur (Hyprland absent, autre session) : repli automatique
sur ``hyprctl``, même résultat, un processus de plus. Délai dépassé : pas de
repli (``hyprctl`` attendrait le même compositeur bloqué).

Les décisions de sécurité (taper au clavier dans la fenêtre active ?) se prennent
TOUJOURS sur une requête fraîche, jamais sur l'état tenu par ``Evenements``.
"""
from __future__ import annotations

import asyncio
import json as _json
import logging
import os
import socket
import subprocess
from pathlib import Path
from typing import Any, Callable

logger = logging.getLogger("jarvis.hypr")

TIMEOUT = 20.0          # comme `_proc._run` : borne haute, Hyprland répond en quelques millisecondes


# ── où sont les sockets ──────────────────────────────────────────────────────────────────────────────────────

def dossier() -> Path | None:
    """Dossier des sockets de l'instance courante (celle de l'environnement, comme `hyprctl`)."""
    sig = os.environ.get("HYPRLAND_INSTANCE_SIGNATURE")
    if not sig:
        return None
    base = os.environ.get("XDG_RUNTIME_DIR") or f"/run/user/{os.getuid()}"
    return Path(base) / "hypr" / sig


def _socket(nom: str) -> str | None:
    d = dossier()
    return str(d / nom) if d is not None else None


# ── forme des requêtes ───────────────────────────────────────────────────────────────────────────────────────

def _fil(texte: str) -> str:
    """Ce qui part sur le socket : `j/clients` tel quel, `dispatch X` → `/dispatch X` (comme hyprctl).

    Sans le « / », Hyprland prendrait pour des drapeaux tout ce qui précède le premier « / » de l'argument."""
    texte = texte.strip()
    tete = texte.split(" ", 1)[0]
    return texte if "/" in tete else "/" + texte


def _argv(texte: str) -> list[str]:
    """La même requête pour `hyprctl` : `j/clients` → hyprctl clients -j ; `/dispatch X` → hyprctl dispatch X."""
    drapeaux, _, reste = _fil(texte).partition("/")
    tete, _, arg = reste.partition(" ")
    argv = ["hyprctl", tete] + ([arg] if arg else [])
    return argv + [f"-{c}" for c in drapeaux]


def _code(reponse: str) -> int:
    """Le code de sortie de hyprctl pour cette réponse (7 = « error: … » renvoyé par Hyprland)."""
    return 7 if reponse.startswith("error:") else 0


# ── requêtes asynchrones ─────────────────────────────────────────────────────────────────────────────────────

class _Repli(Exception):
    """Le socket n'a pas répondu : on passe par hyprctl."""


async def _par_socket(texte: str, timeout: float) -> str:
    chemin = _socket(".socket.sock")
    if chemin is None:
        raise _Repli("pas d'instance Hyprland dans l'environnement")
    try:
        reader, writer = await asyncio.wait_for(asyncio.open_unix_connection(chemin, limit=1 << 22), timeout)
    except TimeoutError:              # TimeoutError hérite d'OSError : un délai n'est pas un socket absent
        raise
    except OSError as exc:
        raise _Repli(str(exc)) from exc
    try:
        writer.write(_fil(texte).encode())
        await writer.drain()
        data = await asyncio.wait_for(reader.read(), timeout)
    except TimeoutError:
        raise
    except OSError as exc:
        raise _Repli(str(exc)) from exc
    finally:
        writer.close()
    return data.decode(errors="replace")


async def _par_hyprctl(texte: str, timeout: float) -> tuple[int, str]:
    proc = await asyncio.create_subprocess_exec(
        *_argv(texte), stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT,
        stdin=asyncio.subprocess.DEVNULL)
    try:
        out, _ = await asyncio.wait_for(proc.communicate(), timeout)
    except asyncio.TimeoutError:
        proc.kill()
        raise
    return proc.returncode or 0, out.decode(errors="replace")


async def executer(texte: str, *, timeout: float = TIMEOUT, limit: int | None = None) -> tuple[int, str]:
    """(code, sortie) exactement comme `_run("hyprctl", …)` : sortie avec son « \\n » final, 124/"timeout" si délai.

    `limit` garde les `limit` derniers caractères (comme `_run`) ; `None` = tout."""
    try:
        try:
            rep = await _par_socket(texte, timeout)
            code, out = _code(rep), rep + "\n"
        except _Repli as exc:
            logger.debug("socket Hyprland indisponible (%s) : hyprctl", exc)
            try:
                code, out = await _par_hyprctl(texte, timeout)
            except TimeoutError:
                raise
            except OSError as exc2:        # hyprctl introuvable : même effet qu'un compositeur muet
                return 127, str(exc2)
    except TimeoutError:
        return 124, "timeout"
    return code, out[-limit:] if limit else out


async def commande(texte: str, *, timeout: float = TIMEOUT) -> str:
    """La réponse texte de Hyprland (`dispatch …` → « ok » ou le message d'erreur). Chaîne vide si rien n'a répondu."""
    code, out = await executer(texte, timeout=timeout)
    if code in (124, 127):
        return ""
    return out[:-1] if out.endswith("\n") else out


async def dispatch(arg: str, *, timeout: float = TIMEOUT) -> tuple[int, str]:
    """Dispatcher Hyprland (config Lua : `hl.dsp.*`) : (code, sortie) comme `hyprctl dispatch arg`."""
    return await executer("dispatch " + arg, timeout=timeout)


def _lire(out: str, defaut: Any) -> Any:
    try:
        return _json.loads(out) if out.strip() else defaut
    except ValueError:
        return defaut


async def json(requete: str, *, defaut: Any = None, timeout: float = TIMEOUT) -> Any:
    """Une lecture JSON (`j/clients`, `j/activeworkspace`, `j/workspaces`…) ; `defaut` si vide ou illisible.

    `clients` tout court est compris comme `j/clients`."""
    if "/" not in requete.split(" ", 1)[0]:
        requete = "j/" + requete
    return _lire(await commande(requete, timeout=timeout), defaut)


# ── la même chose pour le code synchrone (threads, fonctions hors boucle) ────────────────────────────────────

def executer_sync(texte: str, *, timeout: float = TIMEOUT) -> tuple[int, str]:
    """(code, sortie) comme `subprocess.run(["hyprctl", …])` ; lève `subprocess.TimeoutExpired` en cas de délai."""
    chemin = _socket(".socket.sock")
    if chemin is not None:
        try:
            with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as s:
                s.settimeout(timeout)
                s.connect(chemin)
                s.sendall(_fil(texte).encode())
                morceaux = []
                while morceau := s.recv(1 << 16):
                    morceaux.append(morceau)
            rep = b"".join(morceaux).decode(errors="replace")
            return _code(rep), rep + "\n"
        except socket.timeout as exc:
            raise subprocess.TimeoutExpired(_argv(texte), timeout) from exc
        except OSError as exc:
            logger.debug("socket Hyprland indisponible (%s) : hyprctl", exc)
    r = subprocess.run(_argv(texte), capture_output=True, text=True, timeout=timeout)
    return r.returncode, r.stdout


def commande_sync(texte: str, *, timeout: float = TIMEOUT) -> str:
    """Version synchrone de `commande` ; chaîne vide si rien n'a répondu (délai, hyprctl absent)."""
    try:
        _, out = executer_sync(texte, timeout=timeout)
    except (OSError, subprocess.SubprocessError):
        return ""
    return out[:-1] if out.endswith("\n") else out


def json_sync(requete: str, *, defaut: Any = None, timeout: float = TIMEOUT) -> Any:
    if "/" not in requete.split(" ", 1)[0]:
        requete = "j/" + requete
    return _lire(commande_sync(requete, timeout=timeout), defaut)


# ── le flux d'évènements ─────────────────────────────────────────────────────────────────────────────────────

def analyser(ligne: str) -> tuple[str, str] | None:
    """`openwindow>>adr,2,kitty,titre` → ("openwindow", "adr,2,kitty,titre") ; `None` si ce n'est pas un évènement."""
    nom, sep, donnees = ligne.rstrip("\r\n").partition(">>")
    return (nom, donnees) if sep and nom else None


# Évènements qui changent la liste des fenêtres : elle sera relue à la prochaine demande.
INVALIDENT = frozenset({"openwindow", "closewindow", "movewindow", "movewindowv2"})


class Evenements:
    """Lit `.socket2.sock`, se reconnecte, et tient un petit état à jour.

    État : `bureau` (nom du bureau actif), `bureau_id`, `fenetre` ({"classe", "titre", "adresse"}),
    et la liste des fenêtres (`await fenetres()`), relue après openwindow/closewindow/movewindow.
    Abonnés : `abonner(cb)` reçoit (nom, données) pour chaque évènement."""

    def __init__(self) -> None:
        self.bureau: str | None = None
        self.bureau_id: int | None = None
        self.fenetre: dict[str, str] = {}
        self.connecte = False
        self.reconnexions = 0
        self._fenetres: list[dict[str, Any]] | None = None
        self._abonnes: list[Callable[[str, str], None]] = []
        self._tache: asyncio.Task | None = None

    # — cycle de vie —
    def demarrer(self) -> asyncio.Task:
        if self._tache is None or self._tache.done():
            self._tache = asyncio.get_running_loop().create_task(self._boucle(), name="hypr-evenements")
        return self._tache

    async def arreter(self) -> None:
        if self._tache is not None:
            self._tache.cancel()
            try:
                await self._tache
            except (asyncio.CancelledError, Exception):  # noqa: BLE001
                pass
            self._tache = None
        self.connecte = False

    def abonner(self, cb: Callable[[str, str], None]) -> Callable[[], None]:
        """`cb(nom, données)` à chaque évènement ; rend de quoi se désabonner."""
        self._abonnes.append(cb)
        return lambda: self._abonnes.remove(cb) if cb in self._abonnes else None

    # — état —
    async def fenetres(self) -> list[dict[str, Any]]:
        """Les fenêtres (`j/clients`) ; relues seulement si une fenêtre est apparue, partie ou a bougé."""
        if self._fenetres is None or not self.connecte:
            liste = await json("j/clients", defaut=[])
            self._fenetres = liste if isinstance(liste, list) else []
        return self._fenetres

    def appliquer(self, nom: str, donnees: str) -> None:
        """Met l'état à jour pour un évènement (appelé par la boucle ; public pour les tests)."""
        if nom in INVALIDENT:
            self._fenetres = None
        elif nom == "workspacev2":                          # ID,NOM
            wid, _, wnom = donnees.partition(",")
            self.bureau, self.bureau_id = wnom, _entier(wid)
        elif nom == "workspace":                            # NOM
            self.bureau = donnees
        elif nom == "focusedmonv2":                         # ÉCRAN,ID_BUREAU
            self.bureau_id = _entier(donnees.rpartition(",")[2])
        elif nom == "focusedmon":                           # ÉCRAN,NOM_BUREAU
            self.bureau = donnees.partition(",")[2]
        elif nom == "activewindow":                         # CLASSE,TITRE (le titre peut contenir des virgules)
            classe, _, titre = donnees.partition(",")
            self.fenetre = {**self.fenetre, "classe": classe, "titre": titre}
        elif nom == "activewindowv2":                       # ADRESSE (sans 0x)
            self.fenetre = {**self.fenetre, "adresse": ("0x" + donnees) if donnees else ""}
        elif nom == "windowtitlev2" and self._fenetres is not None:   # ADRESSE,TITRE
            adr, _, titre = donnees.partition(",")
            for c in self._fenetres:
                if c.get("address") == "0x" + adr:
                    c["title"] = titre
        for cb in list(self._abonnes):
            try:
                cb(nom, donnees)
            except Exception:  # noqa: BLE001 — un abonné fautif ne coupe pas le flux
                logger.exception("abonné Hyprland en erreur (%s)", nom)

    async def _amorcer(self) -> None:
        """À chaque (re)connexion : l'état de départ par deux lectures, la liste des fenêtres à relire."""
        self._fenetres = None
        ws = await json("j/activeworkspace", defaut={}, timeout=3)
        if isinstance(ws, dict) and ws:
            self.bureau, self.bureau_id = ws.get("name"), ws.get("id")
        win = await json("j/activewindow", defaut={}, timeout=3)
        if isinstance(win, dict):
            self.fenetre = {"classe": str(win.get("class") or ""), "titre": str(win.get("title") or ""),
                            "adresse": str(win.get("address") or "")} if win else {}

    async def _boucle(self) -> None:
        attente = 0.5
        while True:
            chemin = _socket(".socket2.sock")
            try:
                if chemin is None:
                    raise OSError("pas d'instance Hyprland dans l'environnement")
                reader, writer = await asyncio.open_unix_connection(chemin, limit=1 << 20)
            except OSError as exc:
                logger.debug("flux Hyprland indisponible (%s) : nouvel essai dans %.1f s", exc, attente)
                await asyncio.sleep(attente)
                attente = min(attente * 2, 30.0)
                continue
            attente = 0.5
            self.connecte = True
            logger.info("flux d'évènements Hyprland branché")
            try:
                await self._amorcer()
                while ligne := await reader.readline():
                    ev = analyser(ligne.decode(errors="replace"))
                    if ev:
                        self.appliquer(*ev)
            except (OSError, ValueError, asyncio.LimitOverrunError) as exc:
                logger.debug("flux Hyprland interrompu (%s)", exc)
            finally:
                self.connecte = False
                self._fenetres = None
                writer.close()
            self.reconnexions += 1
            logger.info("flux d'évènements Hyprland coupé : reconnexion")
            await asyncio.sleep(attente)


def _entier(s: str) -> int | None:
    try:
        return int(s)
    except ValueError:
        return None


evenements = Evenements()


__all__ = [
    "TIMEOUT", "dossier", "executer", "commande", "dispatch", "json", "executer_sync", "commande_sync", "json_sync",
    "analyser", "INVALIDENT", "Evenements", "evenements",
]
