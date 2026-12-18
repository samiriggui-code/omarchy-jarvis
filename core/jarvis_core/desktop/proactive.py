"""Jarvis prend l'initiative : il prévient sans qu'on lui demande.

Veilleur en tâche de fond (toutes les 30 s) :
  - nouvel appareil sur le réseau local (plugin My Network, mode passif) ;
  - serveur Plex qui ne répond plus / qui revient ;
  - retour devant le PC après une absence : accueil avec l'heure et ce qui
    s'est passé entre-temps ;
  - le lundi après 9 h, l'analyse hebdomadaire de 304NotModified (CDC §4.5),
    si la dernière a plus de 6 jours (JARVIS_IMPROVE_HEBDO=0 la coupe).

Ne parle jamais par-dessus une conversation : l'annonce attend que Jarvis
soit libre. En « ne pas déranger » (mode film), elle part en notification.

Depuis le 13/10 (§5.2), le réseau et Plex PUBLIENT un évènement (`brain/evenements.py`)
et le veilleur en est l'abonné : il dit l'évènement (ou le garde pour le retour du
propriétaire), et l'envoie sur son téléphone par ntfy s'il est absent et que c'est
une alerte (priorité 4 ou 5). Tout module, même hors du Core, publie de la même façon.

Depuis le 14/10 : la santé du ProDesk (`brain/sante.py` : température, disque, mémoire, services, chaque minute) et
le rapport du soir (`brain/rapport.py`, JARVIS_RAPPORT_SOIR, 20:00 par défaut : rédigé et gardé, lu par l'outil
`journee`), le temps d'écran des iPads des enfants (`brain/tablettes.py`, toutes les 5 min, alerte au-delà de 5 h).
Le brief personnel (`brain/brief_tools.py`) est PROPOSÉ au premier passage devant le PC le matin (5 h – 11 h 30) et au
retour du soir (après 17 h, absence de JARVIS_AWAY_MIN au moins), une fois par jour chacun ; JARVIS_BRIEF_AUTO=lancer le
fait d'office, =0 ne propose rien. Le soir, la proposition remplace l'accueil « bon retour ». Une alerte (priorité 4-5) part sur le
téléphone même si quelqu'un est devant le PC (JARVIS_NTFY_ALERTES=absent : seulement en son absence, comme avant) ;
le retour à la normale d'une alerte envoyée y part aussi. Une alerte qui pose une question (service arrêté : « je le
relance ? ») porte les boutons Oui / Non / Répondre.

Depuis le 14/10 (§5.7) : les rituels des personas (`rituels.py`, écrits dans leur fiche) sont proposés à leur heure :
« C'est l'heure de l'histoire de Léa : j'appelle Marie ? ». Personne devant Jarvis : sur le téléphone si le rituel le
prévoit (le menu de Gaston), sinon on attend son retour dans la fenêtre du rituel. JARVIS_RITUELS=0 les coupe.

Depuis le 6/11 : ce qui tourne pour rien quand on ne travaille pas (`brain/ressources_veille.py`) : prévenu, arrêté sur un oui.

Variables : JARVIS_PROACTIVE=0 coupe tout ; JARVIS_AWAY_MIN (défaut 20).
"""
from __future__ import annotations

import asyncio
import json
import logging
import os
import time
from datetime import datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any
from urllib import request

if TYPE_CHECKING:
    from .agent import DesktopAgent

logger = logging.getLogger("jarvis.proactive")

_STATE = Path.home() / ".local/state/jarvis"
_KNOWN = _STATE / "known_devices.json"
_AMELIORATIONS = _STATE / "ameliorations.json"      # état de la boucle d'amélioration (brain/ameliorations.py)
_NETSCAN = Path.home() / ".config/omarchy/plugins/nosignal.network-scan/scan.sh"
_QS = ("qs", "-p", "/usr/share/omarchy/shell", "ipc", "call")
_TICK_S = 30


async def _out(*argv: str, timeout: float = 30) -> str:
    proc = await asyncio.create_subprocess_exec(
        *argv, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL,
    )
    try:
        out, _ = await asyncio.wait_for(proc.communicate(), timeout)
    except asyncio.TimeoutError:
        proc.kill()
        return ""
    return out.decode(errors="replace")


def _decouverte(label: str, d: dict[str, Any]) -> None:
    """Le nouvel appareil devient aussi un évènement de découverte (§5.2) : Jarvis cherchera le module qui le couvre
    (`brain/decouverte.py`, visible par l'outil forge, action etat). Une erreur ici ne coupe pas le veilleur."""
    try:
        from ..brain import decouverte

        decouverte.noter(decouverte.APPAREIL, label, source="veilleur réseau", ip=d.get("ip"), mac=d.get("mac"),
                         fabricant=d.get("vendor"))
    except Exception as exc:  # noqa: BLE001
        logger.debug("découverte : %s", exc)


class Proactive:
    def __init__(self, agent: "DesktopAgent") -> None:
        self.agent = agent
        self.away_s = float(os.environ.get("JARVIS_AWAY_MIN", "20")) * 60
        self._idle_since: float | None = None
        self._plex_fails = 0
        self._plex_down = False
        self._away_events: list[str] = []
        self._known: dict[str, str] = {}
        self._echeances_jour = ""                 # le jour où les décisions à revoir ont déjà été signalées
        self._ameliorations_jour = ""             # le jour où l'analyse hebdomadaire de 304 a été tentée
        self._ameliorations_tache: asyncio.Future | None = None
        self._sante: Any = None                   # brain/sante.Sante, créé au premier contrôle
        self._sante_t = 0.0
        self._tablettes: Any = None               # brain/tablettes.Suivi
        self._tablettes_t = 0.0
        self._brief_propose: dict[str, str] = {}   # moment → jour où le brief a été proposé

    async def run(self) -> None:
        if os.environ.get("JARVIS_PROACTIVE", "1") == "0":
            return
        self._known = self._load_known()
        first = not self._known
        if first:
            await self._check_network(seed=True)
        from ..brain import evenements

        evenements.abonner(self._sur_evenement)
        logger.info("veilleur proactif actif")
        while True:
            for check in (self._check_presence, self._check_network, self._check_plex, self._check_echeances,
                          self._check_ameliorations, self._check_sante, self._check_rapport, self._check_tablettes,
                          self._check_rituels, self._check_ressources):
                try:
                    await check()
                except Exception as exc:  # noqa: BLE001 — un capteur muet ne coupe pas les autres
                    logger.debug("veilleur %s : %s", check.__name__, exc)
            await asyncio.sleep(_TICK_S)

    # ── annonces ────────────────────────────────────────────────────────
    async def _say(self, text: str, *, remember: bool = True) -> None:
        """Dit l'annonce quand Jarvis est libre ; absent → gardée pour son retour."""
        if remember and self._idle_since is not None:
            self._away_events.append(text)
            return
        await self.agent.announce(text)

    async def _sur_evenement(self, ev: Any) -> None:
        """Un module a signalé quelque chose : priorité 1 = noté seulement ; sinon dit (ou gardé si absent)."""
        if ev.priorite <= 1:
            return
        donnees = getattr(ev, "donnees", None) or {}
        toujours = os.environ.get("JARVIS_NTFY_ALERTES", "toujours").strip() != "absent"
        if (ev.priorite >= 4 or donnees.get("telephone")) and (toujours or self._idle_since is not None):
            from jarvis_core.modules.communication.messages import ntfy_tools

            if ntfy_tools.disponible():
                volet = ntfy_tools.VOLET_DE_SOURCE.get(ev.source, "")
                titre = ntfy_tools.VOLETS[volet][0] if volet else "Jarvis"
                await asyncio.to_thread(ntfy_tools.envoyer, f"{titre} · {ev.source}", ev.texte, priorite=ev.priorite,
                                        tags=(["warning"] if ev.priorite >= 4 else ["white_check_mark"]) + (
                                            ntfy_tools.VOLETS[volet][1] if volet else []),
                                        question=bool(donnees.get("question")), volet=volet,
                                        demande=str(donnees.get("demande") or ""))
        await self._say(ev.texte)

    # ── retour devant le PC ─────────────────────────────────────────────
    async def _check_presence(self) -> None:
        raw = await _out(*_QS, "idle", "status", timeout=5)
        try:
            idle = bool(json.loads(raw).get("idle"))
        except ValueError:
            return
        now = time.monotonic()
        if idle and self._idle_since is None:
            self._idle_since = now
        elif not idle and self._idle_since is not None:
            away = now - self._idle_since
            self._idle_since = None
            if away >= self.away_s:
                if datetime.now().hour >= 17 and self._proposer_brief("soir"):
                    pass                                # le brief du soir dira ce qui s'est passé
                else:
                    await self._welcome_back(away)
            self._away_events.clear()
        if not idle:
            h = datetime.now()
            if (5, 0) <= (h.hour, h.minute) < (11, 30):
                self._proposer_brief("matin")

    def _proposer_brief(self, moment: str) -> bool:
        """Propose (ou lance) le brief personnel du matin ou du soir, une fois par jour. → proposé ?"""
        from jarvis_core.socle.util import ui_hook

        jour = datetime.now().strftime("%Y-%m-%d")
        if self._brief_propose.get(moment) == jour or ui_hook.prompt is None:
            return False
        try:
            from jarvis_core.modules.corps.soi import brief_tools
            from jarvis_core.socle.securite.privacy import confidential

            mode = brief_tools.mode_auto()
            if mode in ("0", "non", "off") or brief_tools.deja_fait(moment) or confidential():
                return False
        except Exception as exc:  # noqa: BLE001
            logger.debug("brief %s : %s", moment, exc)
            return False
        self._brief_propose[moment] = jour
        heure = datetime.now().strftime("%H h %M")
        if mode == "lancer":
            consigne = (f"[Consigne interne, pas une phrase du propriétaire : il est {heure}, le propriétaire "
                        f"{'démarre sa journée' if moment == 'matin' else 'vient de rentrer'}. Salue-le en une phrase et "
                        f"appelle brief avec moment {moment} MAINTENANT.]")
        else:
            consigne = (f"[Consigne interne, pas une phrase du propriétaire : il est {heure}, quelqu'un "
                        f"{'démarre sa journée' if moment == 'matin' else 'vient de rentrer'} devant Jarvis. Salue en une "
                        f"phrase et propose le brief du {moment} (« … je vous fais le brief du {moment} ? »). S'il accepte, "
                        f"appelle brief avec moment {moment}. Si ce n'est pas le propriétaire, ou s'il refuse, n'insiste pas.]")
        logger.info("brief du %s %s", moment, "lancé" if mode == "lancer" else "proposé")
        ui_hook.prompt(consigne)
        return True

    async def _welcome_back(self, away_s: float) -> None:
        h = datetime.now().hour
        hello = "Bonjour" if 5 <= h < 18 else "Bonsoir"
        parts = [f"{hello} monsieur, bon retour.", f"Il est {h} heures {datetime.now().minute:02d}."]
        if self._away_events:
            parts.append("Pendant votre absence : " + " ".join(self._away_events[:3]))
        else:
            parts.append("Rien à signaler pendant votre absence.")
        logger.info("retour après %d min", away_s // 60)
        await self.agent.announce(" ".join(parts))

    # ── réseau ──────────────────────────────────────────────────────────
    def _load_known(self) -> dict[str, str]:
        try:
            return json.loads(_KNOWN.read_text())
        except Exception:  # noqa: BLE001
            return {}

    def _save_known(self) -> None:
        _STATE.mkdir(parents=True, exist_ok=True)
        _KNOWN.write_text(json.dumps(self._known, ensure_ascii=False, indent=1))

    async def _check_network(self, seed: bool = False) -> None:
        if not _NETSCAN.is_file():
            return
        out = await _out("sh", str(_NETSCAN), "deep" if seed else "fast", timeout=90)
        fresh: list[str] = []
        for line in out.splitlines():
            if not line.startswith("##DEV "):
                continue
            try:
                d = json.loads(line[6:])
            except ValueError:
                continue
            mac = str(d.get("mac") or "").lower()
            if not mac or mac.startswith("00:00:00") or mac in self._known:
                continue
            label = d.get("name") or d.get("vendor") or d.get("ip")
            if d.get("vendor") == "(randomised)" and not d.get("name"):
                label = f"un téléphone ou une tablette ({d.get('ip')})"
            self._known[mac] = str(label)
            fresh.append(str(label))
            if not seed:
                _decouverte(str(label), d)
        if fresh:
            self._save_known()
            if not seed:
                logger.info("nouveaux appareils : %s", fresh)
                from ..brain.evenements import publier

                publier("reseau", "nouvel_appareil",
                        "Un nouvel appareil vient de se connecter au réseau : " + ", ".join(fresh[:3]) + ".", priorite=3)

    # ── décisions à revoir (étude mémoire §5, contrôle 3) ───────────────
    async def _check_echeances(self) -> None:
        """Une fois par jour, après 8 h : les décisions arrivées à échéance (« à revoir dans un mois ») sont signalées."""
        now = datetime.now()
        jour = now.strftime("%Y-%m-%d")
        if now.hour < 8 or self._echeances_jour == jour:
            return
        self._echeances_jour = jour
        from ..brain import fil
        from ..brain.evenements import publier

        for date, texte in fil.echeances(now)[:3]:
            publier("memoire", "a_revoir", f"Une décision est à revoir depuis le {date} : {texte}", priorite=2,
                    cle=f"echeance|{jour}|{texte[:80]}")

    # ── boucle d'amélioration 304 (CDC §4.5), chaque lundi ──────────────
    async def _check_ameliorations(self, now: datetime | None = None) -> None:
        """Le lundi après 9 h, si la dernière analyse de 304 a plus de 6 jours : l'analyse part en tâche de fond (une
        tentative par jour au plus). Le rapport s'annonce par le bus d'évènements. JARVIS_IMPROVE_HEBDO=0 la coupe."""
        if os.environ.get("JARVIS_IMPROVE_HEBDO", "1") == "0":
            return
        now = now or datetime.now()
        jour = now.strftime("%Y-%m-%d")
        if now.weekday() != 0 or now.hour < 9 or self._ameliorations_jour == jour:
            return
        try:                                       # état lu directement : rien d'importé si l'analyse est récente
            derniere = float(json.loads(_AMELIORATIONS.read_text(encoding="utf-8"))["projets"]["304NotModified"]
                             ["derniere_analyse"])
        except Exception:  # noqa: BLE001
            derniere = 0.0
        if now.timestamp() - derniere < 6 * 86400:
            return
        self._ameliorations_jour = jour

        async def analyse() -> None:
            import importlib

            def charger() -> Any:                  # hors de la boucle : dev_tools et notes_tools chargent le SDK de Claude
                for m in ("jarvis_core.modules.dev.projets.dev_tools", "jarvis_core.modules.memoire.memoire.notes_tools"):
                    importlib.import_module(m)
                return importlib.import_module("jarvis_core.brain.ameliorations")

            try:
                mod = await asyncio.to_thread(charger)
                await mod.analyser(mod.PROJET_304)
            except Exception as exc:  # noqa: BLE001 — VPS injoignable, API non configurée : on réessaiera lundi prochain
                logger.info("analyse hebdomadaire de 304 non faite : %s", type(exc).__name__)

        self._ameliorations_tache = asyncio.ensure_future(analyse())

    # ── santé du ProDesk et rapport du soir ─────────────────────────────
    async def _check_sante(self) -> None:
        if time.monotonic() - self._sante_t < 60:
            return
        self._sante_t = time.monotonic()
        if self._sante is None:
            from ..brain import sante

            self._sante = sante.INSTANCE = sante.Sante()
        await asyncio.to_thread(self._sante.verifier)      # systemctl, /sys : hors de la boucle

    async def _check_ressources(self) -> None:
        """Ce qui tourne pour rien quand on ne travaille pas (`brain/ressources_veille.py`)."""
        from ..brain.ressources_veille import veille

        await veille.verifier(None if self._idle_since is None else time.monotonic() - self._idle_since)

    async def _check_rapport(self) -> None:
        from ..brain import rapport

        if not rapport.a_rediger():
            return
        rapport.marquer_redige()                            # une seule tentative par jour
        r, envoye = await asyncio.to_thread(rapport.rediger_et_garder, self._sante)
        logger.info("rapport du soir · rédigé et gardé (%d évènement(s))%s", len(r.get("evenements") or []),
                    " · envoyé au téléphone" if envoye else "")

    async def _check_tablettes(self) -> None:
        if time.monotonic() - self._tablettes_t < 300:
            return
        self._tablettes_t = time.monotonic()
        if self._tablettes is None:
            from ..brain.tablettes import Suivi

            self._tablettes = Suivi()
        await asyncio.to_thread(self._tablettes.verifier)

    # ── serveur Plex ────────────────────────────────────────────────────
    # ── rituels des personas (rituels.py, §5.7) ─────────────────────────
    async def _check_rituels(self, now: datetime | None = None) -> None:
        """Un rituel arrivé à son heure : PROPOSÉ par Jarvis si quelqu'un est là (un seul à la fois, jamais par-dessus
        un persona actif ni pendant le tournage) ; sur le téléphone si personne n'est là et que le rituel le prévoit."""
        from jarvis_core.modules.famille.personas import rituels

        dus = await asyncio.to_thread(rituels.dus, now)
        if not dus:
            return
        r = dus[0]
        jour = (now or datetime.now()).date()
        if self._idle_since is not None:                    # personne devant Jarvis
            if r.telephone:
                from jarvis_core.modules.communication.messages import ntfy_tools

                if ntfy_tools.disponible():
                    await asyncio.to_thread(ntfy_tools.envoyer, r.nom, rituels.texte(r), priorite=3, volet="famille")
                rituels.marquer(r.uid, jour)
            return                                          # sinon on attend qu'il revienne, dans la fenêtre du rituel
        from jarvis_core.modules.famille.personas import personas
        from jarvis_core.socle.util import ui_hook
        from jarvis_core.socle.securite.privacy import confidential

        if ui_hook.prompt is None or personas.active_persona() is not None or confidential():
            return                                          # réessayé au prochain tour
        rituels.marquer(r.uid, jour)
        logger.info("rituel %s proposé", r.uid)
        ui_hook.prompt(rituels.consigne(r))

    async def _check_plex(self) -> None:
        base = os.environ.get("JARVIS_PLEX_URL", "").rstrip("/")
        if not base:
            return                       # Plex non configuré : rien à surveiller (pas de fausse alerte)
        url = base + "/identity"

        def probe() -> bool:
            try:
                with request.urlopen(url, timeout=5) as r:
                    return r.status == 200
            except Exception:  # noqa: BLE001
                return False

        ok = await asyncio.to_thread(probe)
        self._plex_fails = 0 if ok else self._plex_fails + 1
        if not ok and self._plex_fails == 2 and not self._plex_down:
            self._plex_down = True
            from ..brain.evenements import publier

            publier("plex", "hors_ligne", "Le serveur Plex ne répond plus, monsieur.", priorite=4)
        elif ok and self._plex_down:
            self._plex_down = False
            from ..brain.evenements import publier

            publier("plex", "de_retour", "Le serveur Plex est de nouveau en ligne.", priorite=3)
