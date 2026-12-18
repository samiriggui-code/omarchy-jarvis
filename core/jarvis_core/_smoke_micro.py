"""Smoke test — santé du micro (boucle/micro.py) et journal de la voix (boucle/journal_voix.py).

Ni micro ni PipeWire : des blocs numpy, un faux flux et un faux `pactl`.

    python -m jarvis_core._smoke_micro
"""
from __future__ import annotations

import os
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

_TMP = tempfile.mkdtemp(prefix="jarvis-voix-")
os.environ["JARVIS_VOIX_LOG"] = "1"
os.environ["JARVIS_VOIX_LOG_PATH"] = str(Path(_TMP) / "voix.jsonl")

import numpy as np  # noqa: E402

from jarvis_core.desktop import agent as agent_mod  # noqa: E402
from jarvis_core.boucle import journal_voix as voixlog  # noqa: E402
from jarvis_core.boucle.micro import MicHealth  # noqa: E402

FAILS: list[str] = []
SILENT = np.zeros(1280, dtype=np.int16)
NOISE = np.random.default_rng(0).normal(0, 40, 1280).astype(np.int16)    # le souffle d'une pièce calme


def check(name: str, ok: bool, detail: str = "") -> None:
    print(f"  {'✓' if ok else '✗'} {name}{' · ' + detail if detail and not ok else ''}")
    if not ok:
        FAILS.append(name)


class Clock:
    def __init__(self) -> None:
        self.t = 1000.0

    def __call__(self) -> float:
        return self.t


def health_cases() -> None:
    print("santé du micro")
    clk = Clock()
    h = MicHealth(dead_s=4.0, stall_s=5.0, clock=clk)
    verdicts = [h.feed(NOISE) for _ in range(200)]
    check("une pièce calme n'est pas un micro mort", not any(verdicts))
    verdicts = [h.feed(SILENT) for _ in range(49)]
    check("3,9 s de zéros : pas encore", not any(verdicts))
    check("4 s de zéros : silence", h.feed(SILENT) == "silence")
    h.reopened()
    n = next(i for i in range(1, 2000) if h.feed(SILENT) == "silence")
    check("après une vraie panne : la réouverture a encore 4 s", n == 50, f"{n} blocs")
    h.reopened()
    n = next(i for i in range(1, 2000) if h.feed(SILENT) == "silence")
    check("toujours muet dès la réouverture : délai doublé (8 s)", n == 100, f"{n} blocs")
    h.reopened()
    n = next(i for i in range(1, 2000) if h.feed(SILENT) == "silence")
    check("puis 16 s", n == 200, f"{n} blocs")
    for _ in range(10):
        h.reopened()
    check("plafond à 60 s", h.dead_s == 60.0, str(h.dead_s))
    h.feed(NOISE)
    check("le micro revit : délai remis à 4 s", h.dead_s == 4.0, str(h.dead_s))
    h.feed(NOISE, overflowed=True)
    h.feed(NOISE, overflowed=True)
    check("pas de résumé avant une minute", h.overflow_summary() is None)
    clk.t += 61
    check("résumé : 2 débordements", h.overflow_summary() == 2)
    clk.t += 61
    check("minute sans débordement : rien", h.overflow_summary() is None)
    h.feed(NOISE)
    check("lecture récente : pas bloqué", not h.stalled(clk.t + 4.9))
    check("6 s sans lecture : bloqué", h.stalled(clk.t + 6.0))


class FakeStream:
    def __init__(self, blocks: list[np.ndarray], overflow_at: int = -1) -> None:
        self.blocks, self.i, self.overflow_at = blocks, 0, overflow_at

    def read(self, n: int):
        x = self.blocks[self.i] if self.i < len(self.blocks) else SILENT
        self.i += 1
        return x.reshape(-1, 1), self.i == self.overflow_at


def read_block_cases() -> None:
    print("agent (_read_block) — défaut 5 : micro muet signalé une fois, pas de boucle de réouverture")
    from jarvis_core.boucle import ecoute

    class Pont:
        def __init__(self) -> None:
            self.out: list[dict] = []

        def emit(self, m: dict) -> None:
            self.out.append(m)

    def agent():
        a = agent_mod.DesktopAgent.__new__(agent_mod.DesktopAgent)
        a.loop, a.bridge = None, Pont()
        a._mic_health = MicHealth(dead_s=4.0)
        a._reouvrir = __import__("threading").Event()
        return a

    def silences() -> int:
        return sum(1 for r in voixlog.read() if r["ev"] == "mic_silence")

    a = agent()
    avant = silences()
    s = FakeStream([NOISE] * 10 + [SILENT] * 400)
    try:
        for _ in range(400):
            a._read_block(s)
        raised = False
    except agent_mod._MicSilent:
        raised = True
    check("webcam décrochée : aucune réouverture en boucle (rien n'est levé)", not raised)
    check("…signalée UNE fois en 30 s de zéros", silences() - avant == 1, f"{silences() - avant} lignes")
    check("…la suite d'écoute est bloquée jusqu'au prochain geste", a._etat.suite_bloquee and a._etat.message == "micro_muet")
    for _ in range(3):
        a._read_block(FakeStream([NOISE]))
    check("le signal revient : message levé, la suite attend toujours un geste",
          a._etat.message is None and a._etat.suite_bloquee)

    a = agent()
    a._etat = ecoute.Etat(phase="listening", declencheur="ptt", capture="en_cours")
    avant = silences()
    s = FakeStream([SILENT] * 100)
    for _ in range(100):
        a._read_block(s)
    check("pendant une capture : jamais signalé", silences() == avant and a._etat.message is None)

    # Un périphérique change alors que le micro était muet : le flux est rouvert UNE fois (modèles gardés), et l'état
    # « sans écho » est relu (défaut 20).
    a = agent()
    a._etat = ecoute.Etat(message="micro_muet", suite_bloquee=True)
    real_run = subprocess.run
    subprocess.run = lambda *_a, **_k: subprocess.CompletedProcess([], 0, stdout="jarvis_aec_source\n", stderr="")
    try:
        a._peripherique_change(("alsa_input.x", ("alsa_input.x",)), ("jarvis_aec_source", ("alsa_input.x",)))
        check("changement de périphérique, micro muet : flux rouvert une fois", a._reouvrir.is_set())
        check("changement de source à chaud : « sans écho » revérifié", a._aec is True and a._etat.message is None)
        a._reouvrir.clear()
        a._peripherique_change(("jarvis_aec_source", ("alsa_input.x",)), ("alsa_input.x", ("alsa_input.x",)))
        check("source normale ensuite : plus « sans écho », flux non rouvert (micro vivant)",
              a._aec is False and not a._reouvrir.is_set())
        os.environ["JARVIS_MIC_WATCHDOG"] = "0"
        a._peripherique_change(("alsa_input.x", ("alsa_input.x",)), ("alsa_input.x", ("alsa_input.x", "usb_cam")))
        check("JARVIS_MIC_WATCHDOG=0 : jamais de réouverture", not a._reouvrir.is_set())
    finally:
        subprocess.run = real_run
        os.environ.pop("JARVIS_MIC_WATCHDOG", None)


def have_mic_cases() -> None:
    print("_have_mic")
    real_run = subprocess.run

    def fake(listing: str):
        def run(*_a, **_k):
            return subprocess.CompletedProcess([], 0, stdout=listing, stderr="")
        return run

    aec_only = ("1\tjarvis_aec_source\tPipeWire\ts16le 1ch 48000Hz\tRUNNING\n"
                "2\talsa_output.pci-0000_00_1f.3.analog-stereo.monitor\tPipeWire\ts16le 2ch 48000Hz\tIDLE\n")
    cam = aec_only + "3\talsa_input.usb-LGE_AN-VC500_Camera-02.analog-stereo\tPipeWire\ts16le 2ch 48000Hz\tRUNNING\n"
    try:
        subprocess.run = fake(aec_only)
        check("seule la source « sans écho » : pas de micro", not agent_mod._have_mic())
        subprocess.run = fake(cam)
        check("webcam présente : micro", agent_mod._have_mic())
        os.environ["JARVIS_MIC_REQUIRED"] = "LGE_AN-VC500"
        check("JARVIS_MIC_REQUIRED trouvé", agent_mod._have_mic())
        subprocess.run = fake(aec_only + "4\talsa_input.pci-0000_00_1f.3.analog-stereo\tPipeWire\ts16le 2ch 48000Hz\tIDLE\n")
        check("JARVIS_MIC_REQUIRED absent (seule l'entrée de la carte mère)", not agent_mod._have_mic())
    finally:
        subprocess.run = real_run
        os.environ.pop("JARVIS_MIC_REQUIRED", None)


def voixlog_cases() -> None:
    print("journal de la voix")
    voixlog.log("barge_candidate", gen=3, prob=0.83456, rms=912.0)
    voixlog.log("speak_end", gen=3, heard_s=4.21, cut=True)
    rows = voixlog.read()
    check("deux événements relus", [r["ev"] for r in rows][-2:] == ["barge_candidate", "speak_end"])
    check("flottants arrondis", rows[-2]["prob"] == 0.835, str(rows[-2]))
    os.environ["JARVIS_VOIX_LOG"] = "0"
    voixlog.log("wake_score", score=0.7)
    os.environ["JARVIS_VOIX_LOG"] = "1"
    check("JARVIS_VOIX_LOG=0 : rien n'est écrit", len(voixlog.read()) == len(rows))
    p = voixlog.path()
    p.write_text("pas du json\n" + p.read_text(encoding="utf-8"), encoding="utf-8")
    check("ligne abîmée sautée", len(voixlog.read()) == len(rows))
    saved = voixlog.MAX_BYTES
    voixlog.MAX_BYTES = 10
    voixlog.log("mic_open")
    voixlog.MAX_BYTES = saved
    check("rotation à la taille maximale", p.with_name(p.name + ".1").exists() and len(voixlog.read()) == len(rows) + 1)
    os.environ["JARVIS_VOIX_LOG_PATH"] = "/proc/interdit/voix.jsonl"
    try:
        voixlog.log("mic_open")
        ok = True
    except Exception:  # noqa: BLE001
        ok = False
    os.environ["JARVIS_VOIX_LOG_PATH"] = str(p)
    check("chemin impossible : ne lève jamais", ok)


def bilan_case() -> None:
    print("bilan")
    import importlib.machinery
    import importlib.util

    script = ROOT.parent / "omarchy" / "bin" / "jarvis-voix-bilan"
    loader = importlib.machinery.SourceFileLoader("jarvis_voix_bilan", str(script))
    spec = importlib.util.spec_from_loader("jarvis_voix_bilan", loader)
    mod = importlib.util.module_from_spec(spec)
    loader.exec_module(mod)
    t = 2000.0
    rows = [
        {"t": t, "ev": "speak_start", "gen": 1}, {"t": t + 0.1, "ev": "barge_candidate", "gen": 1, "sustain_ms": 400},
        {"t": t + 1.4, "ev": "stt", "ms": 900, "barge": True, "words": 3}, {"t": t + 1.5, "ev": "barge_confirmed", "gen": 1},
        {"t": t + 1.5, "ev": "speak_end", "gen": 1, "heard_s": 5.0, "cut": True},
        {"t": t + 10, "ev": "barge_candidate", "gen": 2, "sustain_ms": 400},
        {"t": t + 11, "ev": "barge_rejected", "gen": 2, "reason": "écho"},
        {"t": t + 12, "ev": "wake_score", "verdict": "il parle", "score": 0.6},
        {"t": t + 13, "ev": "mic_overflow", "count": 4}, {"t": t + 14, "ev": "mic_silence", "seconds": 4.0},
    ]
    b = mod.bilan(rows)
    check("candidats / confirmés / rejetés", (b["barge_candidats"], b["barge_confirmes"]) == (2, 1)
          and b["barge_rejets"] == {"écho": 1}, str(b))
    check("réveils refusés pendant qu'il parle", b["reveils_refuses"] == {"il parle": 1}, str(b))
    check("micro : débordements et silences", (b["micro_debordements"], b["micro_silences"]) == (4, 1), str(b))
    check("décision du barge-in (candidat → confirmé)", b["barge_decision_ms_p50"] == 1400, str(b))
    print(mod.texte(b))


def main() -> None:
    health_cases()
    read_block_cases()
    have_mic_cases()
    voixlog_cases()
    bilan_case()
    if FAILS:
        print(f"ÉCHEC · {len(FAILS)} : {', '.join(FAILS)}")
        sys.exit(1)
    print("micro et journal : tout passe")


if __name__ == "__main__":
    main()
