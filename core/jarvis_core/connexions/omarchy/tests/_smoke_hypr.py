"""Smoke — `hypr` : Hyprland par ses sockets, repli sur `hyprctl`, flux d'évènements.

Hors ligne : de faux serveurs de sockets Unix (dossier temporaire, variables d'environnement pointées dessus)
jouent Hyprland ; un faux `hyprctl` (script dans un PATH temporaire) joue le repli.
Puis UN essai réel en LECTURE SEULE contre le vrai Hyprland s'il tourne (j/clients, j/activeworkspace,
quelques secondes d'écoute de `.socket2.sock`) : aucune commande dispatch ni keyword.

    python -m jarvis_core.tests hypr
"""
from __future__ import annotations

import asyncio
import json
import logging
import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

for _stream in (sys.stdout, sys.stderr):
    if hasattr(_stream, "reconfigure"):
        _stream.reconfigure(encoding="utf-8", errors="replace")

from jarvis_core.connexions.omarchy import hypr  # noqa: E402

FLOAT = 'hl.dsp.window.float({ action = "toggle" })'


async def _jusqua(cond, delai: float = 3.0) -> bool:
    fin = time.monotonic() + delai
    while time.monotonic() < fin:
        if cond():
            return True
        await asyncio.sleep(0.02)
    return cond()


# ── essai réel, lecture seule ────────────────────────────────────────────────────────────────────────────────

async def essai_reel() -> None:
    if not os.environ.get("HYPRLAND_INSTANCE_SIGNATURE") or not shutil.which("hyprctl"):
        print("  – essai réel ignoré : pas de Hyprland dans cet environnement")
        return
    d = hypr.dossier()
    assert d is not None and (d / ".socket.sock").exists(), f"socket réel introuvable : {d}"
    t0 = time.perf_counter()
    par_socket = await hypr.json("j/clients")
    dt = (time.perf_counter() - t0) * 1000
    par_hyprctl = json.loads(subprocess.run(["hyprctl", "clients", "-j"], capture_output=True, text=True, timeout=5).stdout)
    assert par_socket == par_hyprctl, "j/clients : le socket et hyprctl ne disent pas la même chose"
    brut = (await hypr.executer("j/activeworkspace"))[1]
    ref = subprocess.run(["hyprctl", "activeworkspace", "-j"], capture_output=True, text=True, timeout=5).stdout
    assert brut == ref, "j/activeworkspace : sortie brute différente de hyprctl"
    ws = await hypr.json("j/activeworkspace")
    assert isinstance(ws, dict) and "id" in ws
    print(f"  ✓ RÉEL : j/clients identique à `hyprctl clients -j` ({len(par_socket)} fenêtres, {dt:.2f} ms par le socket)")
    print(f"  ✓ RÉEL : j/activeworkspace octet pour octet comme hyprctl (bureau {ws['id']} « {ws.get('name')} »)")
    ev = hypr.Evenements()
    ev.demarrer()
    assert await _jusqua(lambda: ev.connecte and ev.bureau_id is not None, 3), "flux réel : pas branché"
    await asyncio.sleep(1.5)                                   # écoute seule : on ne touche à rien
    print(f"  ✓ RÉEL : .socket2.sock écouté (bureau {ev.bureau_id}, fenêtre active « {ev.fenetre.get('classe', '')} »)")
    await ev.arreter()


# ── faux Hyprland ────────────────────────────────────────────────────────────────────────────────────────────

class FauxHyprland:
    """`.socket.sock` (une requête, une réponse, fermeture) et `.socket2.sock` (lignes poussées à la demande)."""

    def __init__(self, dossier: Path) -> None:
        self.dossier = dossier
        self.recus: list[str] = []
        self.clients = [{"address": "0xa", "class": "kitty", "title": "un", "mapped": True,
                         "workspace": {"id": 1, "name": "1"}}]
        self.flux: list[asyncio.StreamWriter] = []
        self.muet = False
        self._serveurs: list[asyncio.base_events.Server] = []

    def reponse(self, req: str) -> str:
        if req == "j/clients":
            return json.dumps(self.clients)
        if req == "j/activeworkspace":
            return json.dumps({"id": 2, "name": "2"})
        if req == "j/activewindow":
            return json.dumps({"class": "kitty", "title": "un", "address": "0xa"})
        if req == "/dispatch bad":
            return "error: nope"
        if req.startswith("/dispatch "):
            return "ok"
        return "unknown request"

    async def _cmd(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        req = (await reader.read(65536)).decode()
        self.recus.append(req)
        if self.muet:
            await asyncio.sleep(5)
        try:
            writer.write(self.reponse(req).encode())
            await writer.drain()
        except OSError:                  # le client est parti (délai dépassé)
            pass
        writer.close()

    async def _ev(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        self.flux.append(writer)
        try:
            await reader.read()          # jusqu'à la fermeture
        except OSError:
            pass

    async def ouvrir(self, cmd: bool = True, ev: bool = True) -> None:
        self.dossier.mkdir(parents=True, exist_ok=True)
        if cmd:
            self._serveurs.append(await asyncio.start_unix_server(self._cmd, str(self.dossier / ".socket.sock")))
        if ev:
            self._serveurs.append(await asyncio.start_unix_server(self._ev, str(self.dossier / ".socket2.sock")))

    async def pousser(self, *lignes: str) -> None:
        for w in list(self.flux):
            w.write("".join(l + "\n" for l in lignes).encode())
            await w.drain()

    def couper_flux(self) -> None:
        for w in self.flux:
            w.close()
        self.flux.clear()

    async def fermer(self) -> None:
        self.couper_flux()
        for s in self._serveurs:
            s.close()
            await s.wait_closed()
        self._serveurs.clear()
        for nom in (".socket.sock", ".socket2.sock"):
            (self.dossier / nom).unlink(missing_ok=True)


FAUX_HYPRCTL = """#!/bin/sh
# faux hyprctl : note ses arguments et répond comme Hyprland
printf '%s\\n' "$*" >> "$JH_LOG"
case "$1" in
  clients) echo '[{"address": "0xf", "class": "repli"}]' ;;
  dispatch) [ "$2" = bad ] && { echo "error: nope"; exit 7; }; echo ok ;;
  *) echo "unknown request" ;;
esac
"""


async def hors_ligne() -> None:
    racine = Path(tempfile.mkdtemp(prefix="jh", dir="/tmp" if Path("/tmp").is_dir() else None))  # chemin court (108 car. max)
    ancien = {k: os.environ.get(k) for k in ("XDG_RUNTIME_DIR", "HYPRLAND_INSTANCE_SIGNATURE", "PATH", "JH_LOG")}
    try:
        binaire = racine / "bin"
        binaire.mkdir()
        (binaire / "hyprctl").write_text(FAUX_HYPRCTL)
        (binaire / "hyprctl").chmod(0o755)
        log = racine / "hyprctl.log"
        os.environ.update({"XDG_RUNTIME_DIR": str(racine), "HYPRLAND_INSTANCE_SIGNATURE": "TEST",
                           "PATH": f"{binaire}:{os.environ.get('PATH', '')}", "JH_LOG": str(log)})
        faux = FauxHyprland(racine / "hypr" / "TEST")
        await faux.ouvrir()

        def repli_appele() -> list[str]:
            return log.read_text().splitlines() if log.exists() else []

        # — commandes et JSON par le socket —
        assert hypr.dossier() == racine / "hypr" / "TEST"
        assert await hypr.json("j/clients") == faux.clients
        assert await hypr.json("clients") == faux.clients, "« clients » tout court = j/clients"
        assert await hypr.commande("j/clients") == json.dumps(faux.clients), "commande : la réponse brute, sans ajout"
        assert await hypr.executer("j/activeworkspace") == (0, '{"id": 2, "name": "2"}\n'), "sortie comme hyprctl (+ \\n)"
        assert await hypr.dispatch(FLOAT) == (0, "ok\n")
        assert faux.recus[-1] == "/dispatch " + FLOAT, f"octets envoyés comme hyprctl : {faux.recus[-1]!r}"
        assert await hypr.commande("dispatch " + FLOAT) == "ok"
        assert await hypr.dispatch("bad") == (7, "error: nope\n"), "« error: » → code 7, comme hyprctl"
        assert await hypr.executer("j/clients", limit=5) == (0, json.dumps(faux.clients)[-4:] + "\n")
        assert await hypr.json("j/inconnu", defaut=[]) == [], "réponse illisible → défaut"
        assert not repli_appele(), "socket présent : hyprctl jamais lancé"
        # synchrone (dans un fil : le faux serveur vit sur cette boucle)
        assert await asyncio.to_thread(hypr.json_sync, "j/clients") == faux.clients
        assert await asyncio.to_thread(hypr.executer_sync, "dispatch " + FLOAT) == (0, "ok\n")
        assert faux.recus[-1] == "/dispatch " + FLOAT
        assert await asyncio.to_thread(hypr.commande_sync, "dispatch bad") == "error: nope"
        assert not repli_appele()
        print("  ✓ socket : commande, JSON, dispatch Lua envoyé tel quel (« /dispatch hl.dsp… »), codes 0/7 comme hyprctl")

        # — délai : pas de repli (hyprctl attendrait le même compositeur bloqué) —
        faux.muet = True
        assert await hypr.executer("j/clients", timeout=0.3) == (124, "timeout")
        assert await hypr.commande("j/clients", timeout=0.3) == ""
        faux.muet = False
        assert not repli_appele()
        print("  ✓ délai dépassé : (124, « timeout »), hyprctl n'est pas relancé")

        # — repli hyprctl : socket absent —
        await faux.fermer()
        assert await hypr.json("j/clients") == [{"address": "0xf", "class": "repli"}]
        assert await hypr.dispatch(FLOAT) == (0, "ok\n")
        assert await hypr.dispatch("bad") == (7, "error: nope\n")
        assert await asyncio.to_thread(hypr.json_sync, "clients") == [{"address": "0xf", "class": "repli"}]
        assert repli_appele() == ["clients -j", f"dispatch {FLOAT}", "dispatch bad", "clients -j"], repli_appele()
        # socket présent mais personne n'écoute (Hyprland mort) : même repli
        import socket as _s
        mort = _s.socket(_s.AF_UNIX)
        mort.bind(str(faux.dossier / ".socket.sock"))
        mort.close()
        assert await hypr.json("j/clients") == [{"address": "0xf", "class": "repli"}]
        (faux.dossier / ".socket.sock").unlink()
        # pas d'instance du tout dans l'environnement
        del os.environ["HYPRLAND_INSTANCE_SIGNATURE"]
        assert hypr.dossier() is None
        assert await hypr.commande("dispatch " + FLOAT) == "ok"
        os.environ["HYPRLAND_INSTANCE_SIGNATURE"] = "TEST"
        # ni socket ni hyprctl : rien ne lève
        os.environ["PATH"] = str(racine / "vide")
        assert (await hypr.executer("j/clients"))[0] == 127 and await hypr.json("j/clients", defaut=[]) == []
        assert hypr.commande_sync("j/clients") == "" and hypr.json_sync("j/clients") is None
        os.environ["PATH"] = f"{binaire}:{ancien['PATH'] or ''}"
        print("  ✓ repli hyprctl : socket absent, socket mort, pas d'instance (mêmes arguments que hyprctl) ; ni l'un ni l'autre → vide")

        # — analyse des évènements —
        assert hypr.analyser("openwindow>>80a1,2,kitty,a>>b\n") == ("openwindow", "80a1,2,kitty,a>>b")
        assert hypr.analyser("workspacev2>>3,3") == ("workspacev2", "3,3")
        assert hypr.analyser("n'importe quoi") is None and hypr.analyser(">>x") is None
        ev = hypr.Evenements()
        vus: list[tuple[str, str]] = []
        ev.abonner(lambda n, d: vus.append((n, d)))
        ev.abonner(lambda n, d: 1 / 0)                        # un abonné fautif ne casse rien
        logging.getLogger("jarvis.hypr").disabled = True      # (sa trace attendue n'encombre pas la sortie)
        ev.appliquer("workspacev2", "5,cinq")
        ev.appliquer("activewindow", "firefox,Titre, avec, virgules")
        ev.appliquer("activewindowv2", "55aa")
        assert (ev.bureau, ev.bureau_id) == ("cinq", 5)
        assert ev.fenetre == {"classe": "firefox", "titre": "Titre, avec, virgules", "adresse": "0x55aa"}
        ev.appliquer("focusedmonv2", "DP-1,7")
        ev.appliquer("focusedmon", "DP-1,sept")
        assert (ev.bureau, ev.bureau_id) == ("sept", 7)
        logging.getLogger("jarvis.hypr").disabled = False
        assert [n for n, _ in vus] == ["workspacev2", "activewindow", "activewindowv2", "focusedmonv2", "focusedmon"]
        print("  ✓ évènements : lignes « type>>données » analysées, état (bureau, fenêtre active) tenu, abonnés servis")

        # — flux réel sur faux socket2 : amorçage, liste des fenêtres invalidée, reconnexion —
        faux = FauxHyprland(racine / "hypr" / "TEST")
        await faux.ouvrir()
        ev = hypr.Evenements()
        ev.demarrer()
        assert await _jusqua(lambda: ev.connecte and faux.flux and ev.bureau_id == 2), "flux : pas branché ni amorcé"
        assert ev.fenetre.get("classe") == "kitty", "amorçage : fenêtre active lue à la connexion"
        n0 = faux.recus.count("j/clients")
        assert await ev.fenetres() == faux.clients
        assert await ev.fenetres() == faux.clients
        assert faux.recus.count("j/clients") == n0 + 1, "liste gardée tant que rien ne bouge"
        await faux.pousser("workspacev2>>4,4", "activewindow>>code,projet - Visual Studio Code", "windowtitlev2>>a,deux")
        assert await _jusqua(lambda: ev.bureau_id == 4 and ev.fenetre.get("classe") == "code")
        assert (await ev.fenetres())[0]["title"] == "deux" and faux.recus.count("j/clients") == n0 + 1, "titre suivi sans relire"
        for evt in ("openwindow>>b,4,foot,nouveau", "closewindow>>b", "movewindowv2>>a,3,3"):
            faux.clients = faux.clients + [{"address": "0x" + evt[-2:]}]
            n = faux.recus.count("j/clients")
            await faux.pousser(evt)
            assert await _jusqua(lambda: ev._fenetres is None), f"{evt} : la liste doit être invalidée"
            assert await ev.fenetres() == faux.clients and faux.recus.count("j/clients") == n + 1
        print("  ✓ flux : amorcé à la connexion, liste des fenêtres relue seulement après open/close/movewindow")

        faux.couper_flux()                                    # Hyprland coupe le flux
        assert await _jusqua(lambda: ev.reconnexions == 1 and ev.connecte and faux.flux, 4), "pas de reconnexion"
        await faux.pousser("workspacev2>>9,9")
        assert await _jusqua(lambda: ev.bureau_id == 9), "évènements après reconnexion"
        await faux.fermer()                                   # Hyprland disparaît…
        assert await _jusqua(lambda: not ev.connecte, 2)
        await faux.ouvrir()                                   # … et revient
        assert await _jusqua(lambda: ev.connecte and faux.flux, 6), "pas de reconnexion après retour du socket"
        await faux.pousser("workspace>>dix")
        assert await _jusqua(lambda: ev.bureau == "dix")
        await ev.arreter()
        assert not ev.connecte
        await faux.fermer()
        print("  ✓ reconnexion : flux coupé puis socket disparu et revenu, l'état repart")
    finally:
        for k, v in ancien.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        shutil.rmtree(racine, ignore_errors=True)


async def main_async() -> None:
    await essai_reel()
    await hors_ligne()


def main() -> None:
    print("hypr — sockets Hyprland, repli hyprctl, flux d'évènements")
    asyncio.run(main_async())
    print("OK")


if __name__ == "__main__":
    main()
