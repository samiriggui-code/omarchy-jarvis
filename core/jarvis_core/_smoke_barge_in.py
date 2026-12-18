"""Smoke test — barge-in à la voix pendant que JARVIS parle (JARVIS_BARGE_VAD).

Ni micro, ni Silero, ni haut-parleurs ici : un faux VAD et des blocs numpy
synthétiques suffisent à tester la décision (boucle/coupure.py) et ce que
l'agent en fait après la transcription (desktop/agent.py).

    python -m jarvis_core._smoke_barge_in
"""
from __future__ import annotations

import asyncio
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

os.environ.setdefault("JARVIS_VOIX_LOG", "0")   # pas d'écriture dans le journal de la voix réel

import numpy as np  # noqa: E402

from jarvis_core.desktop import agent as agent_mod  # noqa: E402
from jarvis_core.boucle import ecoute  # noqa: E402
from jarvis_core.boucle.coupure import (BargeDetector, barge_enabled, looks_like_echo, suite_de_coupure,  # noqa: E402
                                       texte_entendu)

BLOCK = np.zeros(1280, dtype=np.int16)


class FakeVad:
    def __init__(self) -> None:
        self.p = 0.0
        self.resets = 0

    def __call__(self, x: np.ndarray) -> float:
        return self.p

    def reset(self) -> None:
        self.resets += 1


def feed(det: BargeDetector, vad: FakeVad, n: int, *, prob: float, rms: float) -> int:
    vad.p = prob
    return sum(det.feed(BLOCK, rms) for _ in range(n))


def detector_cases() -> None:
    vad = FakeVad()
    det = BargeDetector(vad, prob=0.6, sustain_ms=400, echo_ratio=2.0, min_rms=350)

    # D/E. Sa propre voix dans le micro : Silero dit « parole », mais le niveau
    #      reste celui de l'écho. Deux minutes sans une seule interruption.
    assert feed(det, vad, 1500, prob=0.95, rms=600) == 0, "sa propre voix l'a coupé"
    assert 550 < det.echo < 650, det.echo

    # Une pointe brève (toux, porte) au-dessus de l'écho : pas assez longue.
    assert feed(det, vad, 3, prob=0.9, rms=2500) == 0
    feed(det, vad, 2, prob=0.95, rms=600)

    # B. Toi, plus fort que l'écho et soutenu 400 ms (5 blocs de 80 ms) : oui, une fois.
    assert feed(det, vad, 5, prob=0.9, rms=2000) == 1
    # L'écho n'a pas appris ta voix.
    assert det.echo < 700, det.echo

    # Bruit fort mais pas de la parole (Silero bas) : rien.
    assert feed(det, vad, 30, prob=0.1, rms=3000) == 0

    # Il se tait : remise à zéro, Silero compris.
    det.reset()
    assert det.echo == 0.0 and vad.resets == 1
    det.reset()
    assert vad.resets == 1, "reset répété à chaque bloc de silence"

    # Juste après la reprise de parole, pas de référence d'écho : on n'interrompt pas.
    assert feed(det, vad, 1, prob=0.95, rms=5000) == 0


def hold_cases() -> None:
    # Écho à peine au-dessus du seuil, plus personne après la pause : on reprend sans transcription.
    assert suite_de_coupure(0, rms=700, echo=400) is False
    assert suite_de_coupure(1, rms=900, echo=400) is False
    # Quelqu'un continue de parler une fois les enceintes muettes.
    assert suite_de_coupure(2, rms=700, echo=400) is True
    # « stop » déjà fini : nettement plus fort que l'écho, on garde la coupure pour transcrire.
    assert suite_de_coupure(0, rms=1500, echo=400) is True


def echo_cases() -> None:
    said = "Voici un brief sur vos systèmes et l'état de vos outils, tout est en ordre."
    assert looks_like_echo("brief sur vos systèmes et l'état", said)
    assert not looks_like_echo("parle-moi plutôt de la météo", said)
    assert not looks_like_echo("attends", said), "un seul mot n'est jamais jugé écho"
    for phrase in ("attends", "Attends, Jarvis", "jarvis attends", "une seconde", "chut", "pause"):
        assert agent_mod._HOLD_RX.fullmatch(agent_mod._fold(phrase)), phrase
    assert not agent_mod._HOLD_RX.fullmatch(agent_mod._fold("attends, parle-moi de la météo"))


class FakeOrch:
    voice = None
    clients: set = set()

    def __init__(self, recent: str = "") -> None:
        self.recent = recent

    def is_echo_of_recent_speech(self, text: str) -> bool:
        return bool(self.recent) and looks_like_echo(text, self.recent)


class Rig(agent_mod.DesktopAgent):
    """L'agent, sans son, sans cerveau, sans pw-play : on note ce qu'il ferait."""

    def __init__(self, orch: FakeOrch) -> None:
        super().__init__(orch)
        self.log: list[str] = []

    async def stop_speaking(self) -> None:
        self.log.append("stop")

    def _resume_player(self, only=None) -> None:
        self.log.append("resume")

    async def _interrupt_brain(self) -> None:
        self.log.append("interrupt")

    def _start_turn(self, text: str, silent: bool = False, hint: str = "") -> None:
        self.log.append(f"turn:{text}" + (":brief" if hint else ""))

    def _open_followup(self) -> None:
        self.log.append("listen")

    async def _say_now(self, text: str) -> None:
        self.log.append("say")

    # La phase de l'écoute (boucle/ecoute.py) au moment où la transcription d'une coupure arrive.
    def provisoire(self) -> None:
        """Coupure tenue mais pas définitive (brief) : sa voix est en pause, la transcription tranche."""
        self._etat = ecoute.Etat(phase="interrupting", declencheur="barge", capture="transcription", provisoire=True)

    def definitive(self) -> None:
        """Coupure définitive (décision acoustique) : sa voix est déjà arrêtée, il écoute ce qui suit."""
        self._etat = ecoute.Etat(phase="listening", declencheur="barge", capture="transcription")

    def ouvrir(self, declencheur: str = "ptt") -> None:
        """Une capture ordinaire en transcription."""
        self._etat = ecoute.Etat(phase="listening", declencheur=declencheur, capture="transcription")


async def agent_cases() -> None:
    agent_mod._tour_on = lambda: False

    # E. La transcription n'est que sa phrase réentendue : la lecture reprend.
    rig = Rig(FakeOrch(recent="Je vous prépare le résumé de vos mails de la journée"))
    rig._speaking_text = "Je vous prépare le résumé de vos mails de la journée"
    gen = rig._speech_gen
    rig.provisoire()
    assert await rig._barge_confirm("le résumé de vos mails") is None
    assert rig.log == ["resume"] and rig._speech_gen == gen and rig._etat.phase == "speaking"

    # Transcription vide (bruit) : la lecture reprend aussi.
    rig.log.clear()
    rig.provisoire()
    assert await rig._barge_confirm("") is None and rig.log == ["resume"]

    # B. « Attends » seul : il se tait, t'écoute, et ne dérange pas le cerveau.
    rig.log.clear()
    rig.provisoire()
    assert await rig._barge_confirm("Attends.") is None
    assert rig.log == ["stop", "interrupt", "listen"], rig.log
    assert rig._speech_gen == gen + 1, "l'audio en file aurait encore pu jouer"

    # Vraie demande : coupure, cerveau interrompu, la phrase continue son chemin.
    rig.log.clear()
    rig.provisoire()
    assert await rig._barge_confirm("Quelle heure est-il ?") == "Quelle heure est-il ?"
    assert rig.log == ["stop", "interrupt"], rig.log

    # C. Pendant le brief : une conversation dans la pièce ne le coupe pas (il reprend)…
    agent_mod._tour_on = lambda: True
    rig.log.clear()
    rig.provisoire()
    assert await rig._barge_confirm("Tu as vu mes clés ?") is None
    assert rig.log == ["resume"], rig.log
    # … sauf si la voix est nettement au-dessus de l'écho : la phrase ne reprend pas
    # (doc Voice, server_vad), même quand la transcription a entendu autre chose que « arrête ».
    rig._barge_rms, rig._barge_echo = 13669.0, 162.0
    rig.log.clear()
    gen_avant = rig._speech_gen
    rig.provisoire()
    assert await rig._barge_confirm("Bonjour Charlie") is None
    assert rig.log == ["stop", "interrupt", "listen"], rig.log
    assert rig._speech_gen == gen_avant + 1
    rig._barge_rms, rig._barge_echo = 0.0, 0.0
    # … mais une demande qui lui est adressée part au cerveau avec la consigne de brief (mot de réveil retiré, 2/11).
    rig.log.clear()
    rig.provisoire()
    assert await rig._barge_confirm("Jarvis, parle-moi plutôt de la météo") is None
    assert rig.log == ["stop", "interrupt", "turn:Parle-moi plutôt de la météo:brief"], rig.log
    agent_mod._tour_on = lambda: False

    # G. Une action protégée tourne : la voix s'arrête, le cerveau n'est PAS interrompu,
    #    et ta demande passe après la fin de l'action.
    rig.log.clear()
    done = asyncio.Event()
    rig._turn = asyncio.ensure_future(done.wait())
    rig._on_tool("mcp__jarvis__house_command", {"action": "on"})
    assert "house_command" in rig._protected
    rig.provisoire()
    assert await rig._barge_confirm("Et éteins la télé aussi") is None
    await asyncio.sleep(0)
    assert "interrupt" not in rig.log and "turn:Et éteins la télé aussi" not in rig.log, rig.log
    done.set()
    await asyncio.sleep(0.05)
    assert rig.log[-1] == "turn:Et éteins la télé aussi", rig.log
    rig._on_tool_result("mcp__jarvis__house_command", "ok")
    assert not rig._protected


PHRASE = "Je vous prépare le résumé de vos mails de la journée, il y en a douze."


def entendu_cases() -> None:
    # Ce que le cerveau apprend d'une coupure (doc Voice : conversation.item.truncate).
    assert texte_entendu(PHRASE, 0.0, 5.0) == ""
    assert texte_entendu(PHRASE, 9.0, 5.0) == PHRASE, "coupé après la fin : tout a été entendu"
    e = texte_entendu(PHRASE, 2.5, 5.0)
    assert PHRASE.startswith(e) and 0 < len(e) < len(PHRASE) and not e.endswith(" "), e
    assert texte_entendu(PHRASE, 1.0, None) == "Je vous", texte_entendu(PHRASE, 1.0, None)   # ~14 caractères par seconde


async def coupure_finale_cases() -> None:
    agent_mod._tour_on = lambda: False
    rig = Rig(FakeOrch(recent=PHRASE))
    rig._speaking_text = PHRASE

    # 2/11 (Cindy) : une fois sa voix en pause, la vérification n'entend plus son écho — la détection de parole coupe
    # pour de bon avec ou sans annulation d'écho ; pendant un brief, la coupure reste provisoire.
    assert rig._coupure_acoustique() is True
    agent_mod._tour_on = lambda: True
    assert rig._coupure_acoustique() is False, "pendant un brief, une conversation de pièce ne coupe pas pour de bon"
    agent_mod._tour_on = lambda: False

    # Déjà coupé pour de bon (voix et cerveau arrêtés à la décision acoustique) : une transcription vide, ou sa propre
    # phrase réentendue, ne relance RIEN : il écoute.
    for texte in ("", "le résumé de vos mails"):
        rig.definitive()
        rig.log.clear()
        gen = rig._speech_gen
        assert await rig._barge_confirm(texte) is None
        assert rig.log == ["listen"], (texte, rig.log)
        assert rig._speech_gen == gen, "la génération a déjà été incrémentée à la coupure"
    # Une vraie demande part au cerveau ; « attends » le fait taire et écouter.
    rig.definitive()
    rig.log.clear()
    assert await rig._barge_confirm("Quelle heure est-il ?") == "Quelle heure est-il ?"
    assert rig.log == [], rig.log
    rig.definitive()
    rig.log.clear()
    assert await rig._barge_confirm("Attends.") is None and rig.log == ["listen"], rig.log

    # La consigne pour le cerveau : ce qui a été entendu, une seule fois, et rien si tout a été entendu.
    rig._play_env, rig._play_pos, rig._player_paused = [0.5] * 150, 2.5, True      # phrase de 5 s, coupée à 2,5 s
    rig._noter_coupure()
    hint = rig._consigne_coupure()
    assert "Entendu seulement" in hint and "ne le répète pas" in hint, hint
    assert rig._consigne_coupure() == "", "la consigne ne sert qu'une fois"
    rig._play_pos = 0.0
    rig._noter_coupure()
    assert "rien de ta réponse" in rig._consigne_coupure()
    rig._play_pos = 6.0
    rig._noter_coupure()
    assert rig._consigne_coupure() == "", "coupé après la fin : rien à dire"
    rig._player_paused, rig._play_pos = False, 2.5
    rig._noter_coupure()
    assert rig._consigne_coupure() == "", "il ne parlait pas : rien à dire"


async def stale_audio_case() -> None:
    # Audio en file derrière le verrou au moment de l'interruption : il ne joue pas.
    rig = Rig(FakeOrch())
    ev = {"audio_b64": "UklGRiQAAABXQVZFZm10IBAAAAABAAEAgD4AAAB9AAACABAAZGF0YQAAAAA="}
    async with rig._play_lock:
        task = asyncio.ensure_future(rig._play(ev))
        await asyncio.sleep(0)
        rig._speech_gen += 1
    await asyncio.wait_for(task, 1.0)
    assert rig._player is None, "pw-play lancé pour un audio périmé"


def main() -> None:
    os.environ.pop("JARVIS_BARGE_VAD", None)
    assert not barge_enabled(), "le barge-in à la voix doit être désactivé par défaut"
    assert Rig(FakeOrch()).barge_on is False

    detector_cases()
    hold_cases()
    echo_cases()
    entendu_cases()
    asyncio.run(agent_cases())
    asyncio.run(coupure_finale_cases())
    asyncio.run(stale_audio_case())

    print("OK - barge-in smoke passed")
    print("  écho seul -> rien | toi > écho 400 ms -> coupe | « attends » -> se tait et écoute")
    print("  brief -> demande + consigne | outil protégé -> attend la fin | audio périmé -> muet")
    print("  annulation d'écho -> coupure définitive à la voix, la transcription ne relance rien | le cerveau sait ce qui a été entendu")


if __name__ == "__main__":
    main()
