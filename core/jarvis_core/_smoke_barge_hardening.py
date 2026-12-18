"""Smoke test — barge-in durci (étape 2 : grâce + plancher p90, corrélation d'enveloppe, écho de plusieurs phrases).

Sans micro ni Silero : faux VAD, blocs synthétiques, enveloppe de voix fabriquée.

    python -m jarvis_core._smoke_barge_hardening
"""
from __future__ import annotations

import asyncio
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import numpy as np  # noqa: E402

from jarvis_core import _smoke_barge_in as base  # noqa: E402
from jarvis_core.desktop import agent as agent_mod  # noqa: E402
from jarvis_core.boucle.coupure import BargeDetector, envelope_correlation, looks_like_echo  # noqa: E402

BLOCK_S = 0.08


def ok(msg: str) -> None:
    print(f"  ✓ {msg}")


def run(det: BargeDetector, vad: base.FakeVad, levels: list[float], *, prob: float = 0.95) -> list[bool]:
    vad.p = prob
    return [det.feed(base.BLOCK, r) for r in levels]


def voice_env(seconds: float = 6.0, seed: int = 1) -> np.ndarray:
    """Enveloppe de parole fabriquée : des syllabes (rafales) de durées variées, 30 images par seconde."""
    rng = np.random.default_rng(seed)
    n = int(seconds * 30)
    env = np.zeros(n)
    i = 0
    while i < n:
        d = min(int(rng.integers(3, 9)), n - i)
        env[i:i + d] = rng.uniform(0.3, 1.0) * np.hanning(d + 2)[1:-1]
        i += d + int(rng.integers(1, 6))
    return env


def delayed_mic(env: np.ndarray, pos: float, lag: float, n: int = 25) -> list[float]:
    t = pos - lag - (n - 1 - np.arange(n)) * BLOCK_S
    return list(400 + 2000 * np.interp(t * 30, np.arange(len(env)), env))


def grace_cases() -> None:
    vad = base.FakeVad()
    det = BargeDetector(vad, prob=0.6, sustain_ms=400, echo_ratio=2.0, min_rms=350, grace_ms=800)
    # Les 10 premiers blocs (800 ms) : même une voix forte ne coupe pas ; l'écho est mesuré.
    out = run(det, vad, [600] + [2500] * 9)
    assert not any(out), "coupure pendant la période de grâce"
    # Après la grâce, la même voix forte et soutenue coupe.
    out = run(det, vad, [600] * 3 + [2500] * 6)
    assert sum(out) == 1, out
    ok("V2 grâce : pas de coupure dans les 800 premières ms, coupure normale ensuite")


def floor_cases() -> None:
    # Écho en rafales : fond à 400, pointes à 1000 (1 bloc sur 4).
    pattern = ([400] * 3 + [1000]) * 6
    burst = [1300] * 6                     # rafale soutenue d'écho, au-dessus de 2 × la moyenne (~550)
    voice = [2800] * 6                     # vraie voix, bien plus forte

    vad = base.FakeVad()
    plain = BargeDetector(vad, prob=0.6, sustain_ms=400, echo_ratio=2.0, min_rms=350)
    run(plain, vad, pattern)
    assert any(run(plain, vad, burst)), "sans plancher, la rafale d'écho coupe (c'est le défaut corrigé)"

    vad2 = base.FakeVad()
    floored = BargeDetector(vad2, prob=0.6, sustain_ms=400, echo_ratio=2.0, min_rms=350, floor=1.4)
    run(floored, vad2, pattern)
    assert not any(run(floored, vad2, burst)), "avec plancher p90, la rafale d'écho ne coupe plus"
    assert any(run(floored, vad2, voice)), "une vraie voix passe toujours"
    ok("V2 plancher p90 : une rafale d'écho ne coupe plus, une vraie voix coupe")


def corr_cases() -> None:
    env = voice_env()
    pos = 5.0
    # Mesure directe.
    echo_mic = delayed_mic(env, pos, lag=0.3)
    other = list(400 + 2000 * np.interp((pos - (24 - np.arange(25)) * BLOCK_S) * 30, np.arange(len(env)), voice_env(seed=7)))
    r_echo = envelope_correlation(echo_mic, env, pos, BLOCK_S)
    r_other = envelope_correlation(other, env, pos, BLOCK_S)
    assert r_echo is not None and r_echo > 0.9, r_echo
    assert r_other is not None and r_other < 0.7, r_other
    # Échoue ouvert : pas d'enveloppe, enveloppe plate, trop peu de points, micro plat.
    assert envelope_correlation(echo_mic, None, pos, BLOCK_S) is None
    assert envelope_correlation(echo_mic, [0.5] * 180, pos, BLOCK_S) is None
    assert envelope_correlation(echo_mic[-5:], env, pos, BLOCK_S) is None
    assert envelope_correlation([500.0] * 25, env, pos, BLOCK_S) is None

    def verdict(mic: list[float], env_arg, corr: float = 0.70) -> tuple[bool, int]:
        vad = base.FakeVad()
        det = BargeDetector(vad, prob=0.6, sustain_ms=400, echo_ratio=1.0, min_rms=350, corr=corr)
        det.echo = 100.0
        det.set_output(env_arg, pos)
        det._mic.extend(mic[:-5])            # ~1,6 s de micro déjà entendu avant que 5 blocs forts ne s'enchaînent
        return any(run(det, vad, mic[-5:])), det.rejected_by_corr

    cut, rejected = verdict(echo_mic, env)
    assert not cut and rejected > 0, "sa voix décalée de 300 ms ne doit pas couper"
    cut, _ = verdict(other, env)
    assert cut, "une voix indépendante coupe"
    cut, _ = verdict(echo_mic, None)
    assert cut, "sans enveloppe : on laisse passer (échoue ouvert)"
    cut, _ = verdict(echo_mic, env, corr=0.0)
    assert cut, "JARVIS_BARGE_CORR=0 : comportement d'avant"
    ok("V1 corrélation : écho décalé écarté, voix indépendante acceptée, échoue ouvert, 0 = désactivé")


def text_cases() -> None:
    prev = "Votre agenda est chargé demain avec trois rendez-vous."
    cur = "Je vous prépare maintenant le résumé de vos mails."
    pool = [prev, cur]
    assert looks_like_echo("agenda est chargé demain", pool), "la queue de la phrase précédente est de l'écho"
    assert not looks_like_echo("agenda est chargé demain", cur), "(seule la phrase en cours : ancien comportement)"
    assert looks_like_echo("jarvis", ["Moi, c'est Jarvis, ravi de vous voir."])
    for w in ("stop", "Stop !", "pause", "attends", "tais-toi", "chut", "arrête"):
        assert not looks_like_echo(w, ["Je dis stop, pause, attends, tais-toi, chut, arrête et silence."]), w
    assert not looks_like_echo("quelle heure est-il", pool)
    ok("V3 texte : plusieurs phrases, « Jarvis » seul = écho, « stop/pause/attends » jamais")


async def agent_cases() -> None:
    agent_mod._tour_on = lambda: False
    rig = base.Rig(base.FakeOrch())
    now = time.monotonic()
    rig._recent_said.append((now - 5, "Votre agenda est chargé demain avec trois rendez-vous."))
    rig._recent_said.append((now - 40, "Une très vieille phrase sur la pluie qui tombe sur la ville."))
    rig._speaking_text = "Je vous prépare maintenant le résumé de vos mails."
    rig.provisoire()
    assert await rig._barge_confirm("agenda est chargé demain") is None
    assert rig.log == ["resume"], rig.log
    rig.log.clear()
    # Une phrase vieille de plus de 30 s n'est plus de l'écho.
    rig.provisoire()
    assert await rig._barge_confirm("pluie qui tombe sur la ville") == "pluie qui tombe sur la ville"
    assert rig.log == ["stop", "interrupt"], rig.log
    ok("V3 agent : la queue de sa phrase précédente (< 30 s) est écartée, une vieille phrase non")


def main() -> None:
    grace_cases()
    floor_cases()
    corr_cases()
    text_cases()
    asyncio.run(agent_cases())
    print("tout est vert")


if __name__ == "__main__":
    main()
