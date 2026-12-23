"""Côté jarvis-core : la prise de la voix Pipecat (protocole.py) et le tour du cerveau en texte.

Chaque phrase reçue entre par la chaîne des canaux avec l'origine VOIX (`canaux.entrer(adaptateurs.voix(texte))`),
comme une phrase entendue par la boucle classique : même garde, même `critique` (voix ET visage pour une action
critique), même accord parlé (`project_policy.heard`, refusé à une voix qui n'est pas celle d'un adulte reconnu).
La réponse repart phrase par phrase (parole anticipée) ; c'est le service de la voix qui la dit.

Un seul tour à la fois : une nouvelle phrase annule la réponse en cours (la voix l'a déjà coupée).
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import os
import time
from collections.abc import Awaitable, Callable, Coroutine
from pathlib import Path
from typing import Any

from . import protocole

logger = logging.getLogger("jarvis.boucle.pipecat")

Dire = Callable[[str], Awaitable[None]]
# Le cerveau : (texte, dire) → dit sa réponse phrase par phrase avec `dire`. Une exception = « erreur ».
Cerveau = Callable[[str, Dire], Coroutine[Any, Any, None]]
# L'entrée du tour : (texte, verdict du locuteur ou None) → False si la phrase est écartée (écho, autre IA…).
Entree = Callable[[str, "dict[str, Any] | None"], bool]
Interrompre = Callable[[], Awaitable[None]]
# L'indication « qui parle » pour le cerveau : verdict de voice/speaker_id.py → texte placé devant la phrase ("" : rien).
Declarer = Callable[[Any], str]
DEPART_MAX_S = 20.0  # une phrase confiée à la voix : premier son attendu au plus tard
PATIENCE_S = (6.0, 25.0)  # dialogue avec une autre IA : au-delà sans un mot, il dit qu'il cherche
OCCUPEE = ("listening", "thinking", "speaking")  # états de la voix où une annonce attendrait


def entrer_voix(texte: str, locuteur: dict[str, Any] | None) -> bool:
    """L'entrée d'un tour de la voix Pipecat dans jarvis-core : le verdict du locuteur posé pour les gardes, l'accord
    parlé, puis la chaîne des canaux (origine VOIX). Mêmes appels que la boucle classique (desktop/agent.py)."""
    from jarvis_core import canaux
    from jarvis_core.socle.securite import project_policy
    from jarvis_core.voice import speaker_id

    verdict = speaker_id.Verdict(**locuteur) if locuteur else speaker_id.INACTIVE
    if locuteur and not verdict.addressed:
        logger.info("voix pipecat · phrase écartée (%s)", verdict.log())
        return False
    speaker_id.set_last(verdict)
    project_policy.heard(texte, trusted=verdict.sensitive_ok)
    canaux.entrer(canaux.adaptateurs.voix(texte))
    return True


def entrer_ia(texte: str) -> None:
    """L'entrée d'une phrase dite par une AUTRE IA (dialogue en cours) : origine VOIX, mais jamais un accord du propriétaire
    (project_policy.heard n'est pas appelé), comme DesktopAgent._dialogue_turn."""
    from jarvis_core import canaux
    from jarvis_core.voice import speaker_id

    speaker_id.set_last(speaker_id.Verdict("ia"))
    canaux.entrer(canaux.adaptateurs.voix(texte))


def timbre_actuel() -> dict[str, str]:
    """Avec quelle voix dire la prochaine phrase : celle du persona incarné, sinon la voix anglaise en mode anglais,
    sinon la voix habituelle de Jarvis (""). Mêmes sources que la voix classique (orchestrator_speech.speak)."""
    try:
        from jarvis_core.connexions.elevenlabs.client import _voice_en
        from jarvis_core.modules.famille.personas import personas as P
        from jarvis_core.socle.langue.lang import english

        anglais = english()
        persona = P.active_persona()
        voix = str(persona[1].get("voice_id") or "") if persona else ""
        return {
            "qui": persona[0] if persona else "jarvis",
            "voix": voix or (_voice_en() if anglais else ""),
            "langue": "en" if anglais else "fr",
        }
    except Exception:  # un persona illisible ne rend pas Jarvis muet
        logger.warning("voix pipecat · voix du persona illisible : voix habituelle", exc_info=True)
        return {"qui": "jarvis", "voix": "", "langue": "fr"}


class _Capture:
    """Se fait passer pour une connexion de l'interface : garde le texte de la réponse, ne joue rien.

    `texte_seul` est lu par le message de chat (surfaces/ws/handlers/chat.py) : la réponse de CETTE connexion revient
    en texte. C'est un état de la connexion, pas de l'orchestrateur : un tour du téléphone (orch._texte_seul) et un tour
    de la voix Pipecat ne se marchent plus dessus."""

    remote_address = ("voix-pipecat", 0)
    texte_seul = True

    def __init__(self) -> None:
        self.texte = ""

    async def send(self, brut: str) -> None:
        paquet = protocole.decoder(brut)
        if paquet and paquet.get("type") in ("chat_reply", "tts_skipped", "tts_fallback", "tts_audio"):
            self.texte = str(paquet.get("text") or self.texte)


_REPLIQUES = {"mission_dev_music_stop": "Je coupe la musique.", "mission_dev_music_resume": "Je relance la musique."}


def cerveau_du_bureau(orch: Any, declarer: Declarer | None = None) -> Cerveau:
    """Le tour du cerveau du bureau (DesktopCore.handle_user_chat), en texte seulement : le Core ne parle pas, la
    réponse part phrase par phrase par `dire`. Les ordres simples passent par les commandes instantanées, comme au
    bureau ; une réplique préenregistrée est dite en clair (même texte que pour le Pi et le téléphone).

    `declarer` : l'indication « qui parle » de la voix classique (DesktopAgent._declare_speaker), appliquée au verdict
    que `entrer_voix` vient de poser (speaker_id.last()) ; placée devant la phrase comme dans DesktopAgent._chat."""

    async def tour(texte: str, dire: Dire) -> None:
        from jarvis_core.boucle import parole_anticipee as phrases
        from jarvis_core.brain import ai_dialogue
        from jarvis_core.desktop.fastpath import try_fast
        from jarvis_core.voice import speaker_id

        indication = declarer(speaker_id.last()) if declarer is not None else ""
        if not ai_dialogue.active() and (adversaire := ai_dialogue.defi(texte)):
            await try_fast(texte)  # « Friday, clash Nora » : Friday en anglais, puis ouverture (Nora d'abord)
            ai_dialogue.start(adversaire)
            logger.info("dialogue IA · face-à-face avec %s", adversaire)
            texte = ai_dialogue.ouverture()
        said = await try_fast(texte)
        if said:
            await dire(_REPLIQUES.get(said[1:], "C'est fait.") if said.startswith("§") else said)
            return
        capture, parole = _Capture(), phrases.ParoleAnticipee(dire)
        phrases.poser(parole)
        try:
            # la réponse revient en texte (capture.texte_seul) : le Core ne synthétise rien
            await orch.handle_user_chat(capture, f"{indication} {texte}" if indication else texte)
        except asyncio.CancelledError:
            parole.arreter()
            raise
        finally:
            phrases.retirer(parole)
        reste = await parole.terminer(capture.texte)
        if reste.strip():
            await dire(reste)

    return tour


def _fin(ident: Any) -> dict[str, Any]:
    """Le paquet « fin » ; pendant un dialogue avec une autre IA, il porte les durées d'écoute de ce dialogue."""
    return _avec_dialogue({"type": "fin", "id": ident})


def _avec_dialogue(paquet: dict[str, Any]) -> dict[str, Any]:
    from jarvis_core.brain import ai_dialogue

    if ai_dialogue.active():
        paquet["dialogue"] = {
            "silence": ai_dialogue.silence_s(),
            "suite": ai_dialogue.followup_s(),
            "repos": ai_dialogue.idle_s(),
        }
    return paquet


async def interrompre_cerveau() -> None:
    """La réponse en cours est abandonnée dans le moteur (comme un clic sur l'orbe)."""
    from jarvis_core.brain import agent_brain_enabled

    if agent_brain_enabled():
        from jarvis_core.socle.moteur.moteur import choisir_moteur

        await choisir_moteur().interrompre()


class PriseVoix:
    """Le serveur de la prise : un client à la fois (le service de la voix), un tour à la fois."""

    def __init__(
        self,
        cerveau: Cerveau,
        *,
        entrer: Entree = entrer_voix,
        interrompre: Interrompre | None = interrompre_cerveau,
        ecran: Any = None,
        chemin: Path | None = None,
    ) -> None:
        self._cerveau = cerveau
        self._entrer = entrer
        self._interrompre = interrompre
        self.ecran = ecran  # l'orbe et l'interface (surfaces/bridge.OrbBridge) : state, level, emit
        self.chemin = chemin or protocole.chemin_prise()
        self._serveur: asyncio.AbstractServer | None = None
        self._ecrivain: asyncio.StreamWriter | None = None
        self._tour: asyncio.Task[None] | None = None
        self.tours = 0
        # Appelé quand une réponse dite À LA VOIX est finie, son compris (True : dite en entier). Le Core y enchaîne la présentation,
        # la recette ou la séance guidée ; sans lui elles s'arrêtaient après le premier chapitre (22/12).
        self.apres_voix: Callable[[bool], None] | None = None
        self.fins_de_voix = self.coupures = 0  # combien de fois elle a fini de parler, dont coupée
        self.etat_voix = "idle"  # le dernier état signalé par la voix (paquet « etat »)

    @property
    def connectee(self) -> bool:
        return self._ecrivain is not None

    @property
    def occupee(self) -> bool:
        """Un tour du cerveau en cours, ou la voix écoute, réfléchit, parle : vu par DesktopAgent._busy() (annonces,
        consignes internes, téléphone), comme un tour de la voix classique."""
        return (self._tour is not None and not self._tour.done()) or (self.connectee and self.etat_voix in OCCUPEE)

    async def demarrer(self) -> None:
        self.chemin.parent.mkdir(parents=True, exist_ok=True)
        self.chemin.unlink(missing_ok=True)
        self._serveur = await asyncio.start_unix_server(self._client, path=str(self.chemin), limit=protocole.LIGNE_MAX)
        os.chmod(self.chemin, 0o600)
        logger.info("voix pipecat · prise %s", self.chemin)

    async def arreter(self) -> None:
        await self._annuler_tour()
        if self._ecrivain is not None:
            self._ecrivain.close()
        if self._serveur is not None:
            self._serveur.close()
            await self._serveur.wait_closed()  # attend que chaque connexion soit refermée
        self.chemin.unlink(missing_ok=True)

    async def envoyer(self, paquet: dict[str, Any]) -> bool:
        """Un paquet vers la voix ; False si elle n'est pas connectée."""
        if self._ecrivain is None:
            return False
        try:
            self._ecrivain.write(protocole.encoder(paquet))
            await self._ecrivain.drain()
            return True
        except (ConnectionError, RuntimeError):
            logger.info("voix pipecat · envoi impossible, la voix est partie")
            self._ecrivain = None
            return False

    async def annoncer(self, texte: str) -> bool:
        from jarvis_core.brain.ai_dialogue_prive import filtrer

        texte = filtrer(texte)
        return bool(texte.strip()) and await self.envoyer(
            {"type": "annonce", "texte": texte.strip(), "timbre": timbre_actuel()}
        )

    async def dire_jusqu_au_bout(self, texte: str) -> bool:
        """Dit `texte` par la voix, et attend la fin du son. False : pas dit, ou coupé en route (on lui a parlé, « stop »)."""
        vu = self.fins_de_voix, self.coupures
        if not await self.annoncer(texte):
            return False
        fin = time.monotonic() + DEPART_MAX_S
        while self.etat_voix != "speaking" and self.fins_de_voix == vu[0]:      # la voix se connecte, ou finit la phrase d'avant
            if time.monotonic() > fin or not self.connectee:
                return False
            await asyncio.sleep(0.05)
        fin = time.monotonic() + 10.0 + len(texte) / 8
        while self.etat_voix == "speaking" and self.connectee and time.monotonic() < fin:
            await asyncio.sleep(0.05)
        return self.coupures == vu[1]

    async def se_taire(self) -> None:
        """Coupe ce que la voix est en train de dire (geste, « stop », nouvelle demande tapée)."""
        await self.envoyer({"type": "stop"})

    async def ecouter_la_suite(self) -> bool:
        """Le Core vient de répondre lui-même (demande tapée au clavier) et l'orbe se dit à l'écoute : la porte du micro
        s'ouvre vraiment. Sans ça, un clash lancé au clavier n'entendait jamais l'autre IA (14/12)."""
        return await self.envoyer(_avec_dialogue({"type": "ecouter", "par": "suite"}))

    async def commande_orbe(self, commande: str) -> bool:
        """Clic sur l'orbe ou commande du raccourci. True : la commande est entièrement prise par la voix Pipecat."""
        verbe = commande.partition(" ")[0]
        if verbe == "listen":
            await self.envoyer({"type": "ecouter"})
            return True
        if verbe == "orb" and self.etat_voix == "thinking" and self._tour is not None and not self._tour.done():
            logger.info("orbe cliquée pendant qu'il réfléchit : la réponse continue")
            return True  # 13/12 : un clic impatient annulait la réponse ; « stop » à la voix l'arrête toujours
        if verbe in ("orb", "stop"):
            await self.envoyer({"type": "stop"})
            await self._annuler_tour()
        return False  # le reste (et la suite de « stop ») : le chemin habituel du bureau

    # ── le client ──
    async def _client(self, lecteur: asyncio.StreamReader, ecrivain: asyncio.StreamWriter) -> None:
        if self._ecrivain is not None:  # une seule voix : la nouvelle remplace l'ancienne (redémarrage du service)
            self._ecrivain.close()
        self._ecrivain = ecrivain
        logger.info("voix pipecat · connectée")
        try:
            while ligne := await lecteur.readline():
                paquet = protocole.decoder(ligne)
                if paquet is not None:
                    await self._recevoir(paquet)
        except (ConnectionError, ValueError) as exc:
            logger.info("voix pipecat · lecture interrompue (%s)", type(exc).__name__)
        finally:
            ecrivain.close()
            if self._ecrivain is ecrivain:
                self._ecrivain = None
                self.etat_voix = "idle"
                await self._annuler_tour()
                logger.info("voix pipecat · déconnectée")

    async def _recevoir(self, paquet: dict[str, Any]) -> None:
        genre = paquet["type"]
        if genre == "phrase":
            await self._phrase(paquet)
        elif genre == "annuler":
            await self._annuler_tour()
        elif genre == "etat" and paquet.get("etat") in protocole.ETATS:
            if self.etat_voix == "speaking" and paquet["etat"] != "speaking":
                self.fins_de_voix += 1
                self.coupures += bool(paquet.get("coupe"))
            self.etat_voix = paquet["etat"]
            if self.ecran is not None:
                self.ecran.state(paquet["etat"])
        elif genre == "bouche" and self.ecran is not None:
            with contextlib.suppress(TypeError, ValueError):
                self.ecran.bouche([float(v) for v in paquet.get("f") or []])
        elif genre == "niveau" and self.ecran is not None:
            with contextlib.suppress(TypeError, ValueError):
                self.ecran.level(max(0.0, min(1.0, float(paquet.get("v") or 0.0))))

    async def _phrase(self, paquet: dict[str, Any]) -> None:
        texte = str(paquet.get("texte") or "").strip()
        ident = paquet.get("id")
        if not texte:
            return
        await self._annuler_tour()
        from jarvis_core.brain import ai_dialogue

        locuteur = protocole.locuteur_du_paquet(paquet.get("locuteur"))
        demande, autre_ia = texte, ""
        if ai_dialogue.active():
            if ai_dialogue.is_stop(texte):
                ai_dialogue.stop("demande")
                logger.info("dialogue IA · terminé à la demande")
                await self.envoyer({"type": "mot", "texte": "Dialogue terminé.", "id": ident, "timbre": timbre_actuel()})
                await self.envoyer(_fin(ident))
                return
            if not paquet.get("tapee") and not (locuteur and locuteur["status"] == "connu"):
                if not ai_dialogue.worth_answering(texte):
                    await self.envoyer({"type": "refus", "id": ident})
                    return
                ai_dialogue.touch()
                demande, autre_ia = ai_dialogue.frame(texte), ai_dialogue.partner()
        if autre_ia:
            entrer_ia(texte)
        elif not self._entrer(texte, locuteur):
            await self.envoyer({"type": "refus", "id": ident})
            return
        self.tours += 1
        if self.ecran is not None:
            self.ecran.cible = ""  # une phrase dite au PC : ses réponses s'affichent au PC
            self.ecran.emit({"t": "text", "role": "user", "text": texte} | ({"who": autre_ia} if autre_ia else {}))
            self.ecran.state("thinking")
        self._tour = asyncio.ensure_future(self._mener(demande, ident))

    async def _mener(self, texte: str, ident: Any) -> None:
        dit: list[str] = []
        rang, coupures = self.tours, self.coupures

        from jarvis_core.brain.ai_dialogue_prive import filtrer

        async def dire(phrase: str) -> None:
            phrase = filtrer(phrase)  # devant une autre IA : rien de privé, ni à la voix ni à l'écran
            if dit and phrase.strip() == dit[-1]:
                return  # la même phrase neutre n'est pas répétée
            if phrase.strip():
                dit.append(phrase.strip())
                await self.envoyer({"type": "mot", "texte": phrase.strip(), "id": ident, "timbre": timbre_actuel()})

        patience = asyncio.ensure_future(self._meubler(dit))
        try:
            await self._cerveau(texte, dire)
            await self.envoyer(_fin(ident))
            if self.apres_voix is not None:
                self._suivi = asyncio.ensure_future(self._attendre_la_voix(rang, coupures))
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.exception("voix pipecat · tour du cerveau")
            await self.envoyer({"type": "erreur", "id": ident})
        finally:
            patience.cancel()
            if self.ecran is not None and dit:
                self.ecran.emit({"t": "text", "role": "jarvis", "text": " ".join(dit)})

    async def _attendre_la_voix(self, rang: int, coupures: int) -> None:
        calme = 0
        while calme < 8:                              # 0,8 s sans parler ni réfléchir : la réponse est finie, pas entre deux phrases
            await asyncio.sleep(0.1)
            if self.tours != rang or not self.connectee:
                return                                # on lui a reparlé : c'est la réponse suivante qui compte
            calme = 0 if self.etat_voix in ("thinking", "speaking") else calme + 1
        if self.apres_voix is not None:
            self.apres_voix(self.coupures == coupures)

    async def _meubler(self, dit: list[str]) -> None:
        """Face à une autre IA, un outil lent laissait un blanc de 40 s : une courte phrase prévient qu'il cherche."""
        from jarvis_core.brain import ai_dialogue
        from jarvis_core.socle.langue.lang import english

        phrases = ("Give me a second, I'm checking.", "Still on it, almost there.")
        if not english():
            phrases = ("Une seconde, je vérifie.", "J'y suis presque.")
        debut = 0.0
        for delai, phrase in zip(PATIENCE_S, phrases, strict=True):
            await asyncio.sleep(delai - debut)
            debut = delai
            if dit or not ai_dialogue.active():
                return
            await self.annoncer(phrase)

    async def _annuler_tour(self) -> None:
        tour, self._tour = self._tour, None
        if tour is None or tour.done():
            return
        tour.cancel()
        with contextlib.suppress(asyncio.CancelledError, Exception):
            await tour
        if self._interrompre is not None:
            try:
                await self._interrompre()
            except Exception:
                logger.warning("voix pipecat · interruption du moteur impossible", exc_info=True)
        logger.info("voix pipecat · réponse en cours annulée")
