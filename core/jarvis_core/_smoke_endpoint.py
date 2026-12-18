"""Smoke test — fin de parole (boucle/fin_de_parole.py) : Silero décide, le volume en secours.

Ni micro ni Silero obligatoires : un faux VAD et des blocs numpy synthétiques suffisent. Si le vrai Silero
d'openWakeWord est installé, un dernier cas vérifie qu'il ne prend pas un bruit blanc pour de la parole (seuil 0,8)
mais reconnaît une vraie voix (une réplique enregistrée de Jarvis, data/voice/cache).

    python -m jarvis_core._smoke_endpoint
"""
from __future__ import annotations

import os
import sys
import threading
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

os.environ.setdefault("JARVIS_VOIX_LOG", "0")   # pas d'écriture dans le journal de la voix réel

import numpy as np  # noqa: E402

from jarvis_core.desktop import agent as agent_mod  # noqa: E402
from jarvis_core.boucle import ecoute  # noqa: E402
from jarvis_core.boucle import fin_de_parole as endpoint  # noqa: E402
from jarvis_core.boucle.fin_de_parole import Endpointer  # noqa: E402

BLOCK = np.zeros(1280, dtype=np.int16)
B = 0.08
THRESH = 350.0


class FakeVad:
    """Probabilité de parole imposée par le test ; compte les remises à zéro."""

    def __init__(self, p: float = 0.0) -> None:
        self.p = p
        self.resets = 0

    def __call__(self, x: np.ndarray) -> float:
        return self.p

    def reset(self) -> None:
        self.resets += 1


class BrokenVad:
    def __init__(self) -> None:
        self.calls = 0

    def __call__(self, x: np.ndarray) -> float:
        self.calls += 1
        raise RuntimeError("onnx en panne")


def blocks_until_done(ep: Endpointer, vad: FakeVad | None, script: list[tuple[int, float, float]], cap: int = 400) -> int | None:
    """Joue (nombre de blocs, prob, rms)… puis du silence ; rend le numéro du bloc qui clôt la phrase, None si jamais."""
    n = 0
    for count, prob, rms in script + [(cap, 0.0, 50.0)]:
        for _ in range(count):
            if vad is not None:
                vad.p = prob
            n += 1
            if ep.feed(BLOCK, rms):
                return n
    return None


def check(label: str, ok: bool, detail: str = "") -> None:
    print(f"  {'OK ' if ok else 'ÉCHEC'} {label}" + (f" — {detail}" if detail and not ok else ""))
    if not ok:
        raise SystemExit(1)


def env_cases() -> None:
    print("réglages")
    saved = {k: os.environ.pop(k, None) for k in ("JARVIS_ENDPOINT_VAD", "JARVIS_END_SILENCE", "JARVIS_END_SILENCE_MAX",
                                                   "JARVIS_ENDPOINT_PROB", "JARVIS_ENDPOINT_PROB_WAKE")}
    try:
        check("Silero désactivé par défaut", endpoint.vad_enabled() is False and endpoint.load_vad() is None)
        check("silence court (voix qui baisse) : 1,0 s par défaut", endpoint.end_silence() == 1.0)
        check("silence long (voix coupée net) : 1,5 s par défaut", endpoint.end_silence_max() == 1.5)
        os.environ["JARVIS_END_SILENCE"] = "1.5"
        check("JARVIS_END_SILENCE=1.5 rend l'ancien réglage", endpoint.end_silence() == 1.5)
        os.environ["JARVIS_END_SILENCE"] = "n'importe quoi"
        check("valeur illisible → 1,0 s", endpoint.end_silence() == 1.0)
        check("après « Hey Jarvis » : Silero demandé à 0,2", endpoint.wake_prob() == 0.2)
        os.environ["JARVIS_ENDPOINT_PROB"] = "0.1"
        check("… et jamais plus que la probabilité normale", endpoint.wake_prob() == 0.1)
        os.environ["JARVIS_ENDPOINT_VAD"] = "1"
        check("JARVIS_ENDPOINT_VAD=1 l'active", endpoint.vad_enabled() is True)
    finally:
        for k, v in saved.items():
            os.environ.pop(k, None)
            if v is not None:
                os.environ[k] = v


def silence_cases() -> None:
    print("silence")
    # Rien dit : jamais de « fin de phrase » (c'est le délai no_speech de l'agent qui abandonne).
    vad = FakeVad()
    check("aucune parole : pas de fin de phrase", blocks_until_done(Endpointer(vad, THRESH, silence_s=1.5), vad, []) is None)
    # Une phrase d'1 s puis le silence : fin au premier bloc qui DÉPASSE 1,5 s (19 × 80 ms = 1,52 s).
    for v in (FakeVad(), None):
        ep = Endpointer(v, THRESH, silence_s=1.5)
        n = blocks_until_done(ep, v, [(12, 0.95, 2000.0)])
        check(f"fin après 1,5 s de silence ({'Silero' if v else 'volume'})", n == 12 + 19, f"bloc {n}")
    # Une pause d'1,2 s au milieu de la phrase ne la coupe plus (elle la coupait à 1,0 s).
    vad = FakeVad()
    n = blocks_until_done(Endpointer(vad, THRESH, silence_s=1.5), vad, [(10, 0.95, 2000.0), (15, 0.02, 60.0), (10, 0.95, 2000.0)])
    check("pause de 1,2 s : la phrase continue", n == 35 + 19, f"bloc {n}")
    n = blocks_until_done(Endpointer(vad, THRESH, silence_s=1.0, silence_max_s=1.0), vad,
                          [(10, 0.95, 2000.0), (15, 0.02, 60.0), (10, 0.95, 2000.0)])
    check("… alors qu'un silence fixe de 1,0 s la coupait", n == 10 + 13, f"bloc {n}")
    # Silero est remis à zéro à chaque capture.
    vad = FakeVad()
    Endpointer(vad, THRESH)
    Endpointer(vad, THRESH)
    check("état de Silero remis à zéro à chaque capture", vad.resets == 2, str(vad.resets))

    print("fin de tour (doc Grok Voice : fin de phrase ≠ pause)")
    # La voix BAISSE sur les derniers blocs (fin de phrase, intonation descendante) : le silence court (1,0 s) suffit.
    vad = FakeVad()
    ep = Endpointer(vad, THRESH, silence_s=1.0, silence_max_s=1.5)
    n = blocks_until_done(ep, vad, [(12, 0.95, 2000.0), (3, 0.95, 600.0)])
    check("voix qui baisse à la fin : fin de tour après 1,0 s", n == 15 + 13 and ep.fin_douce, f"bloc {n}")
    # La voix s'arrête en plein niveau (pause au milieu d'une phrase) : on attend le silence long (1,5 s).
    vad = FakeVad()
    ep = Endpointer(vad, THRESH, silence_s=1.0, silence_max_s=1.5)
    n = blocks_until_done(ep, vad, [(12, 0.95, 2000.0)])
    check("voix coupée net : fin de tour après 1,5 s", n == 12 + 19 and not ep.fin_douce, f"bloc {n}")
    # … et une pause d'1,2 s en plein niveau ne coupe donc toujours pas la phrase.
    vad = FakeVad()
    n = blocks_until_done(Endpointer(vad, THRESH, silence_s=1.0, silence_max_s=1.5), vad,
                          [(10, 0.95, 2000.0), (15, 0.02, 60.0), (10, 0.95, 2000.0), (3, 0.95, 500.0)])
    check("pause de 1,2 s en plein niveau : la phrase continue, puis fin douce à 1,0 s", n == 38 + 13, f"bloc {n}")
    # Trois blocs de parole ne suffisent pas à juger (pas de phrase derrière) : silence long.
    vad = FakeVad()
    n = blocks_until_done(Endpointer(vad, THRESH, silence_s=1.0, silence_max_s=1.5), vad, [(3, 0.95, 500.0)])
    check("« oui » tout seul : silence long", n == 3 + 19, f"bloc {n}")


def tv_cases() -> None:
    print("bruit continu (télé)")
    # La télé tourne fort (rms 900 > seuil 350) mais ce n'est pas samir : Silero la donne à 0,1.
    tv = [(12, 0.95, 2500.0), (300, 0.1, 900.0)]
    n = blocks_until_done(Endpointer(None, THRESH, silence_s=1.5), None, tv, cap=0)
    check("volume seul : la télé empêche la fin de phrase (jusqu'au plafond de 15 s)", n is None, f"bloc {n}")
    vad = FakeVad()
    n = blocks_until_done(Endpointer(vad, THRESH, silence_s=1.5), vad, tv, cap=0)
    check("Silero : fin de phrase 1,5 s après sa voix, malgré la télé", n == 12 + 19, f"bloc {n}")
    # Une voix lointaine (Silero y croit, mais à peine audible) ne prolonge pas l'écoute : plancher de volume.
    vad = FakeVad()
    n = blocks_until_done(Endpointer(vad, THRESH, silence_s=1.5, floor=0.4), vad, [(12, 0.95, 2500.0), (300, 0.9, 100.0)], cap=0)
    check("voix lointaine sous le plancher : ignorée", n == 12 + 19, f"bloc {n}")
    # Une voix basse mais proche (sous le seuil RMS, au-dessus du plancher) compte, elle, comme parole.
    vad = FakeVad()
    ep = Endpointer(vad, THRESH, silence_s=1.5, floor=0.4)
    vad.p = 0.9
    ep.feed(BLOCK, 200.0)
    check("voix basse (rms 200 < seuil 350) reconnue par Silero", ep.spoke and ep.silent == 0.0)
    # Après « Hey Jarvis » : Silero est moins exigeant (0,2), mais c'est toujours lui qui dit « parole ».
    # Le cas du journal (16/10 22:32) : Silero 0,31, volume 294 → avant, « rien entendu ».
    vad = FakeVad()
    ep = Endpointer(vad, THRESH, silence_s=1.5, prob=endpoint.wake_prob())
    vad.p = 0.31
    ep.feed(BLOCK, 294.0)
    check("après le réveil, Silero 0,31 et volume 294 : la demande compte", ep.spoke)
    ep2 = Endpointer(FakeVad(), THRESH, silence_s=1.5, prob=endpoint.wake_prob())
    ep2.feed(BLOCK, 100.0)
    check("après le réveil, sous le plancher de volume : ignoré", not ep2.spoke)
    vad = FakeVad(0.05)
    ep3 = Endpointer(vad, THRESH, silence_s=1.5, prob=endpoint.wake_prob())
    ep3.feed(BLOCK, 2000.0)
    check("après le réveil, un bruit fort que Silero ne prend pas pour de la parole : ignoré", not ep3.spoke)


def fallback_cases() -> None:
    print("secours : seuil de volume")
    # Pas de Silero : exactement l'ancienne règle (rms > seuil).
    ep = Endpointer(None, THRESH)
    check("sans Silero : sous le seuil = silence", ep.is_speech(BLOCK, 349.0) is False)
    check("sans Silero : au-dessus = parole", ep.is_speech(BLOCK, 351.0) is True)
    check("sans Silero : using_vad faux", ep.using_vad is False)
    # Silero qui casse en pleine capture : on passe au volume, une seule tentative, la capture continue.
    broken = BrokenVad()
    ep = Endpointer(broken, THRESH, silence_s=1.5)
    check("Silero en erreur → décision au volume", ep.feed(BLOCK, 2000.0) is False and ep.spoke)
    n = blocks_until_done(ep, None, [(5, 0.0, 2000.0)])
    check("… et la phrase se termine quand même", n == 5 + 19, f"bloc {n}")
    check("… sans réessayer Silero à chaque bloc", broken.calls == 1 and ep.using_vad is False, str(broken.calls))
    # Silero demandé mais introuvable : load_vad rend None au lieu de lever.
    saved = os.environ.get("JARVIS_ENDPOINT_VAD")
    os.environ["JARVIS_ENDPOINT_VAD"] = "1"
    import jarvis_core.boucle.coupure as barge_mod
    real = barge_mod._silero
    barge_mod._silero = lambda: (_ for _ in ()).throw(FileNotFoundError("silero_vad.onnx"))
    try:
        check("Silero absent : load_vad rend None (volume)", endpoint.load_vad() is None)
    finally:
        barge_mod._silero = real
        if saved is None:
            os.environ.pop("JARVIS_ENDPOINT_VAD", None)
        else:
            os.environ["JARVIS_ENDPOINT_VAD"] = saved


# ── l'agent : _record lit le micro jusqu'à la fin de parole ────────────────────────────────────────────────────
class FakeStream:
    """Un micro scripté : (nombre de blocs, rms) ; ensuite, du silence."""

    def __init__(self, script: list[tuple[int, float]]) -> None:
        self.levels = [rms for count, rms in script for _ in range(count)]
        self.reads = 0

    def read(self, n: int):
        rms = self.levels[self.reads] if self.reads < len(self.levels) else 0.0
        self.reads += 1
        x = np.full((n, 1), int(rms), dtype=np.int16)              # bloc constant : son rms vaut `rms`
        return x, False


class _Bridge:
    def level(self, *_a) -> None: ...
    def state(self, *_a) -> None: ...


def fake_agent(vad):
    a = agent_mod.DesktopAgent.__new__(agent_mod.DesktopAgent)
    a._cancel_listen = threading.Event()
    a._emit = lambda *a_, **k: None
    a.bridge = _Bridge()
    a._speech_gen = 0
    # Une écoute directe (clic) dont la capture commence : ces essais mesurent la fin de phrase, pas la coupure.
    a._etat = ecoute.Etat(phase="listening", declencheur="ptt", capture="attente")
    a._dictate_next = False
    a.loop = None
    a._ep_vad = vad
    return a


def reveil_seul_cases() -> None:
    """« Hey Jarvis » puis plus rien : le pré-tampon seul est transcrit (pour y retrouver son nom), vite."""
    import asyncio
    import time

    class Lent(FakeStream):
        pause = 0.002

        def read(self, n: int):
            time.sleep(self.pause)                       # sinon le faux micro lit des millions de blocs par seconde
            return super().read(n)

    boucle = asyncio.new_event_loop()
    threading.Thread(target=boucle.run_forever, daemon=True).start()
    os.environ["JARVIS_REVEIL_ATTENTE_S"] = "1"
    os.environ["HOME"] = __import__("tempfile").mkdtemp(prefix="jarvis-reveil-")       # les sons gardés ne vont pas chez l'utilisateur
    try:
        def agent(declencheur: str):
            a = fake_agent(None)
            a.loop = boucle
            a._etat = ecoute.Etat(phase="listening", declencheur=declencheur, capture="attente", verif_reveil=True)
            a.recus, a.fins = [], []
            vrai = a._ecoute

            def note(ev):
                if isinstance(ev, ecoute.CaptureFin):
                    a.fins.append(ev.parle)
                return vrai(ev)

            async def transcrire(wav, dictation=False, barge=False, **k):
                a.recus.append(len(wav))
            a._ecoute, a._transcribe_and_chat = note, transcrire
            return a

        pre = [np.full(1280, 900, dtype=np.int16) for _ in range(25)]
        a = agent("reveil")
        t0 = time.monotonic()
        agent_mod.DesktopAgent._record(a, Lent([]), 300.0, list(pre), False)
        duree = time.monotonic() - t0
        time.sleep(0.2)
        check("réveil puis silence : la vérification part après l'attente courte", 0.9 < duree < 2.0, f"{duree:.1f} s")
        check("… le pré-tampon et la suite sont transcrits (plus de 2 s)", len(a.recus) == 1 and a.recus[0] > 44 + 25 * 1280 * 2, str(a.recus))
        check("… et la capture est rendue comme parlée", a.fins == [True], str(a.fins))
        b = agent("reveil")
        parle = Lent([(20, 2000.0)])
        parle.pause = 0.03                          # les 0,2 s qui suivent le réveil ne comptent pas : la voix dure plus
        agent_mod.DesktopAgent._record(b, parle, 300.0, list(pre), False)
        time.sleep(0.2)
        check("réveil puis une demande : tout part, comme avant", len(b.recus) == 1 and b.recus[0] > 44 + 25 * 1280 * 2, str(b.recus))
        check("le nom dans le pré-tampon : « Oui ? » et l'écoute reste ouverte",
              ecoute._entendu(ecoute.Etat(phase="listening", declencheur="reveil", capture="transcription", verif_reveil=True),
                              ecoute.Entendu("Hé Jarvis !", 0.0))[0].declencheur == "reveil_seul")
        sans = ecoute._entendu(ecoute.Etat(phase="listening", declencheur="reveil", capture="transcription", verif_reveil=True),
                               ecoute.Entendu("Regarde ça", 0.0))
        check("pas de nom : faux réveil, sans bruit", sans[0].phase == "idle" and not any(x.nom == "accuser_reveil" for x in sans[1]))
    finally:
        os.environ.pop("JARVIS_REVEIL_ATTENTE_S", None)
        boucle.call_soon_threadsafe(boucle.stop)


def agent_cases() -> None:
    print("agent (_record)")
    saved = {k: os.environ.pop(k, None) for k in ("JARVIS_END_SILENCE", "JARVIS_END_SILENCE_MAX")}
    try:
        # Volume seul : 1 s de voix puis silence → 12 + 19 blocs lus.
        s = FakeStream([(12, 2000.0)])
        agent_mod.DesktopAgent._record(fake_agent(None), s, 300.0, None, False)
        check("volume seul : capture close 1,5 s après la voix", s.reads == 31, f"{s.reads} blocs")
        # Télé à 900 (> seuil 750) : volume seul → l'écoute dure tant que la télé joue (le faux micro lit sans
        # attendre, donc le plafond de 15 s en temps réel n'est pas atteint) ; Silero → 31 blocs.
        s = FakeStream([(12, 2000.0), (400, 900.0)])
        agent_mod.DesktopAgent._record(fake_agent(None), s, 300.0, None, False)
        check("volume seul + télé : l'écoute continue tant que la télé joue", s.reads == 12 + 400 + 19, f"{s.reads} blocs")

        class LevelVad:                          # « parole » seulement quand c'est fort (sa voix), pas la télé
            def __call__(self, x):
                return 0.95 if float(np.abs(x).mean()) > 1500 else 0.05

        s = FakeStream([(12, 2000.0), (400, 900.0)])
        agent_mod.DesktopAgent._record(fake_agent(LevelVad()), s, 300.0, None, False)
        check("Silero + télé : capture close 1,5 s après sa voix", s.reads == 31, f"{s.reads} blocs")
        # Une voix qui baisse à la fin (vraie fin de phrase) : capture close 1,0 s après.
        s = FakeStream([(12, 2000.0), (3, 900.0)])          # 900 : au-dessus du seuil (750), sous la moitié de 2000
        agent_mod.DesktopAgent._record(fake_agent(None), s, 300.0, None, False)
        check("voix qui baisse à la fin : capture close 1,0 s après", s.reads == 15 + 13, f"{s.reads} blocs")
        reveil_seul_cases()
    finally:
        for k, v in saved.items():
            if v is not None:
                os.environ[k] = v


def real_silero_case() -> None:
    print("vrai Silero (si installé)")
    try:
        from jarvis_core.boucle.coupure import _silero

        vad = _silero()
    except Exception as exc:  # noqa: BLE001
        print(f"  — ignoré : {exc}")
        return
    seuil = Endpointer(None, THRESH).prob                # le seuil par défaut (0,8)
    rng = np.random.default_rng(0)
    probs = [vad((rng.normal(0, 900, 1280)).astype(np.int16)) for _ in range(25)]
    check(f"bruit blanc fort : pas de la parole (seuil {seuil})", max(probs) < seuil, f"max {max(probs):.2f}")
    probs = [vad(BLOCK) for _ in range(10)]
    check("silence numérique : pas de la parole", max(probs) < seuil, f"max {max(probs):.2f}")
    voix = _real_voice()
    if voix is None:
        print("  — voix réelle ignorée : aucun .wav dans data/voice/cache")
        return
    vad.reset()
    probs = [vad(voix[i:i + 1280]) for i in range(0, len(voix) - 1279, 1280)]
    parole = sum(p >= seuil for p in probs)
    check(f"voix réelle : reconnue au seuil {seuil}", parole >= 3, f"{parole}/{len(probs)} blocs, max {max(probs):.2f}")


def _real_voice() -> np.ndarray | None:
    """Une réplique enregistrée de Jarvis (cache TTS), en mono 16 kHz int16, 4 s au plus ; None si rien."""
    import wave

    wavs = sorted((ROOT / "data" / "voice" / "cache").glob("**/*.wav"))
    for path in wavs:
        try:
            with wave.open(str(path)) as w:
                if w.getsampwidth() != 2:
                    continue
                rate, ch = w.getframerate(), w.getnchannels()
                x = np.frombuffer(w.readframes(rate * 4), dtype=np.int16).reshape(-1, ch).mean(axis=1)
        except (wave.Error, OSError, ValueError):
            continue
        if rate != 16000:
            x = np.interp(np.arange(0, len(x), rate / 16000), np.arange(len(x)), x)
        if len(x) >= 1280 * 10:
            return x.astype(np.int16)
    return None


if __name__ == "__main__":
    env_cases()
    silence_cases()
    tv_cases()
    fallback_cases()
    agent_cases()
    real_silero_case()
    print("fin de parole : tout passe")
