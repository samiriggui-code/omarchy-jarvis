"""Smoke test — qui parle ? (voice/speaker_id.py) : enrôlement, profils, identification, repli sûr, branchements.

Ni micro ni modèle obligatoires : des « voix » synthétiques (série d'harmoniques, chacune son timbre) et un faux moteur
d'empreinte (spectre moyen) suffisent à tester toute la logique. Si un modèle ONNX est posé
(JARVIS_SPEAKER_MODEL, défaut ~/.local/share/jarvis/models/speaker.onnx), un dernier cas vérifie que le vrai modèle
distingue la voix de Jarvis (cache TTS) d'une voix synthétique.

    python -m jarvis_core._smoke_speaker_id
"""
from __future__ import annotations

import os
os.environ["JARVIS_SPEAKER_IGNORE_UNKNOWN"] = "1"      # ces tests vérifient le mode strict

import asyncio
import io
import logging
import os
import stat
import sys
import tempfile
import wave
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

os.environ.setdefault("JARVIS_VOIX_LOG", "0")   # pas d'écriture dans le journal de la voix réel

import numpy as np  # noqa: E402

from jarvis_core.voice import speaker_id as S  # noqa: E402

RATE = S.RATE


def check(label: str, ok: bool, detail: str = "") -> None:
    print(f"  {'OK ' if ok else 'ÉCHEC'} {label}" + (f" — {detail}" if detail and not ok else ""))
    if not ok:
        raise SystemExit(1)


# ── voix synthétiques et faux moteur ─────────────────────────────────────────────────────────────────────────────

VOICES = {
    "samir": (118.0, [1.0, 0.8, 0.5, 0.6, 0.2, 0.3, 0.1]),
    "nadia": (205.0, [1.0, 0.3, 0.7, 0.2, 0.4, 0.1, 0.1]),
    "lea": (290.0, [1.0, 0.6, 0.2, 0.3, 0.1, 0.05, 0.02]),
    "jarvis": (150.0, [0.4, 1.0, 0.9, 0.2, 0.7, 0.1, 0.5]),
    "chatgpt": (175.0, [0.7, 0.2, 1.0, 0.8, 0.1, 0.6, 0.3]),
    "visiteur": (95.0, [0.2, 0.5, 0.3, 1.0, 0.9, 0.4, 0.6]),
}


def voice(who: str, seconds: float, seed: int, pause: float = 0.0) -> np.ndarray:
    """Une « voix » : harmoniques de f0 (légèrement vibrées), bruit de fond, et du silence avant/après si `pause`."""
    f0, amps = VOICES[who]
    rng = np.random.default_rng(seed)
    t = np.arange(int(seconds * RATE)) / RATE
    f = f0 * (1 + 0.02 * rng.uniform(-1, 1)) * (1 + 0.01 * np.sin(2 * np.pi * 5 * t))
    phase = 2 * np.pi * np.cumsum(f) / RATE
    x = sum(a * np.sin((k + 1) * phase + rng.uniform(0, 6.28)) for k, a in enumerate(amps))
    x = 0.25 * x / np.max(np.abs(x)) + rng.normal(0, 0.002, len(t))
    if pause:
        z = np.zeros(int(pause * RATE))
        x = np.concatenate([z, x, z])
    return x.astype(np.float32)


class FakeEmbedder:
    """Empreinte de hauteur : f0 par autocorrélation, posée en bosse gaussienne sur 64 cases (80–400 Hz, échelle log).
    Même voix → même bosse ; voix de hauteurs différentes → vecteurs presque orthogonaux."""

    name = "faux"
    GRID = np.linspace(np.log(80.0), np.log(400.0), 64)

    def __init__(self) -> None:
        self.calls = 0

    def __call__(self, x: np.ndarray) -> np.ndarray:
        self.calls += 1
        x = np.asarray(x, dtype=np.float64)[: RATE]
        ac = np.fft.irfft(np.abs(np.fft.rfft(x, 2 * len(x))) ** 2)[: len(x)]
        lo, hi = RATE // 400, RATE // 80
        f0 = RATE / (lo + int(np.argmax(ac[lo:hi])))
        return np.exp(-((self.GRID - np.log(f0)) ** 2) / (2 * 0.03 ** 2)).astype(np.float32)


class Broken(FakeEmbedder):
    def __call__(self, x: np.ndarray) -> np.ndarray:
        raise RuntimeError("onnx en panne")


def to_int16(x: np.ndarray) -> np.ndarray:
    return (np.clip(x, -1, 1) * 32767).astype(np.int16)


def wav_of(x: np.ndarray, rate: int = RATE) -> bytes:
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(to_int16(x).tobytes())
    return buf.getvalue()


# ── cas ──────────────────────────────────────────────────────────────────────────────────────────────────────────

def feature_cases() -> None:
    print("caractéristiques")
    fb = S.fbank(voice("samir", 1.0, 1))
    check("fbank : 98 trames × 80 bandes pour 1 s", fb.shape == (98, 80), str(fb.shape))
    check("fbank : valeurs finies, même sur du silence", np.isfinite(fb).all() and np.isfinite(S.fbank(np.zeros(RATE))).all())
    check("fbank : trop court → vide", S.fbank(np.zeros(100)).shape == (0, 80))
    v = S.voiced(voice("samir", 2.0, 1, pause=1.5))
    check("voiced : le silence autour de la voix est retiré", 1.9 * RATE <= len(v) <= 2.1 * RATE, f"{len(v) / RATE:.2f} s")
    check("voiced : silence pur → rien", len(S.voiced(np.zeros(RATE, dtype=np.float32))) == 0)
    x24 = voice("samir", 1.0, 1)
    n = len(S.resample(x24, 24000))
    check("rééchantillonnage 24 → 16 kHz", abs(n - RATE * RATE / 24000) <= 1, str(n))
    pcm = S.wav_bytes_to_pcm(wav_of(voice("samir", 1.0, 1)))
    check("WAV de la capture → float 16 kHz", pcm.dtype == np.float32 and len(pcm) == RATE)


def store_cases(tmp: Path) -> None:
    print("profils")
    store = S.ProfileStore(tmp / "p")
    emb = FakeEmbedder()
    try:
        S.enroll("Samir", [voice("samir", 3.0, 1)], emb, store, owner=True)
        check("enrôlement refusé sous 6 s de voix", False)
    except S.EnrollError:
        check("enrôlement refusé sous 6 s de voix", True)
    check("rien d'écrit après un refus", not (tmp / "p" / "samir.json").exists())
    p = S.enroll("Samir", [voice("samir", 10.0, 1), voice("samir", 5.0, 2)], emb, store, owner=True)
    path = tmp / "p" / "samir.json"
    check("profil créé (5 segments de 3 s)", path.is_file() and p.samples == 5, f"{p.samples}")
    check("fichier lisible par samir seul (0600), dossier 0700",
          stat.S_IMODE(path.stat().st_mode) == 0o600 and stat.S_IMODE((tmp / "p").stat().st_mode) == 0o700)
    import json

    raw = json.loads(path.read_text())
    check("aucun audio stocké : seulement nom, rôle et empreinte",
          set(raw) == {"id", "name", "kind", "role", "owner", "samples", "backend", "created", "embedding", "face"}
          and len(raw["embedding"]) == 64)
    check("aucun fichier audio dans le dossier", not any(f.suffix in (".wav", ".npy", ".raw") for f in (tmp / "p").iterdir()))
    p2 = S.enroll("Samir", [voice("samir", 6.0, 3)], emb, store, owner=True)
    check("réenrôlement : le profil se complète", p2.samples == 7, f"{p2.samples}")
    back = store.get("samir")
    check("relecture identique", back is not None and back.owner and np.allclose(back.embedding, p2.embedding, atol=1e-5))
    (tmp / "p" / "casse.json").write_text("{pas du json")
    check("profil illisible ignoré sans planter", len(store.load()) == 1)
    (tmp / "p" / "casse.json").unlink()
    check("suppression", store.remove("Samir") and store.get("samir") is None and not store.remove("Samir"))


def build(tmp: Path, *, extra: bool = True) -> tuple[S.ProfileStore, FakeEmbedder]:
    store, emb = S.ProfileStore(tmp / "foyer"), FakeEmbedder()
    S.enroll("Samir", [voice("samir", 12.0, 10)], emb, store, owner=True)
    S.enroll("Nadia", [voice("nadia", 12.0, 11)], emb, store)
    if extra:
        S.enroll("Léa", [voice("lea", 9.0, 12)], emb, store, role="enfant")
        S.enroll("Jarvis", [voice("jarvis", 12.0, 13)], emb, store, kind="jarvis")
        S.enroll("ChatGPT", [voice("chatgpt", 12.0, 14)], emb, store, kind="ia")
    return store, emb


def identify_cases(tmp: Path) -> None:
    print("identification")
    store, emb = build(tmp)
    ident = S.SpeakerIdentifier(emb, store.load(), thresh=0.5, margin=0.05, min_s=0.6)
    check("active dès qu'un humain est enrôlé", ident.active)

    v = ident.identify(to_int16(voice("samir", 2.5, 99, pause=1.5)))
    check("samir reconnu (capture int16 avec silences)", v.status == "connu" and v.name == "Samir", v.log())
    check("samir : propriétaire, adulte, écouté, action sensible permise", v.owner and v.adult and v.addressed and v.sensitive_ok)

    v = ident.identify(voice("nadia", 2.0, 98))
    check("autre adulte enrôlé reconnu, action sensible permise", v.status == "connu" and v.name == "Nadia"
          and not v.owner and v.sensitive_ok, v.log())

    v = ident.identify(voice("lea", 2.0, 97))
    check("enfant reconnu : écoutée, aucune action sensible", v.status == "connu" and v.name == "Léa"
          and v.addressed and not v.sensitive_ok, v.log())

    v = ident.identify(voice("visiteur", 2.0, 96))
    check("voix inconnue : ignorée, aucune action sensible", v.status == "inconnu" and not v.addressed
          and not v.sensitive_ok, f"{v.log()} {v.scores}")

    v = ident.identify(voice("jarvis", 2.0, 95))
    check("sa propre voix (écho) : ignorée", v.status == "jarvis" and not v.addressed, v.log())

    v = ident.identify(voice("chatgpt", 2.0, 94))
    check("une autre IA enrôlée : ignorée", v.status == "ia" and not v.addressed and not v.sensitive_ok, v.log())

    v = ident.identify(voice("samir", 0.3, 93, pause=1.0))
    check("« oui » trop court : écouté mais aucune action sensible", v.status == "trop_court" and v.addressed
          and not v.sensitive_ok, v.log())

    strict = S.SpeakerIdentifier(emb, store.load(), thresh=0.9999, margin=0.05, min_s=0.6)
    v = strict.identify(voice("samir", 2.0, 92))
    check("seuil réglable : à 0,9999 samir devient inconnu", v.status == "inconnu", v.log())
    os.environ["JARVIS_SPEAKER_THRESHOLD"] = "0.42"
    try:
        check("JARVIS_SPEAKER_THRESHOLD lu", S.SpeakerIdentifier(emb, store.load()).thresh == 0.42)
    finally:
        os.environ.pop("JARVIS_SPEAKER_THRESHOLD")
    check("seuil par défaut 0,5", S.threshold() == 0.5)

    wide = S.SpeakerIdentifier(emb, store.load(), thresh=-1.0, margin=2.0, min_s=0.6)   # tout le monde « proche »
    v = wide.identify(voice("samir", 2.0, 91))
    check("deux membres trop proches → ambigu : écouté, aucune action sensible",
          v.status == "ambigu" and v.addressed and not v.sensitive_ok, v.log())

    broken = S.SpeakerIdentifier(Broken(), store.load(), thresh=0.5)
    broken.profiles = ident.profiles
    broken._mat = ident._mat
    v = broken.identify(voice("samir", 2.0, 90))
    check("moteur en panne → erreur : écouté, aucune action sensible", v.status == "erreur" and v.addressed
          and not v.sensitive_ok, v.log())

    class Other(FakeEmbedder):
        name = "autre-moteur"

    other = S.SpeakerIdentifier(Other(), store.load())
    check("profils d'un autre moteur ignorés → inactif", not other.active and other.identify(voice("samir", 2.0, 1)).status == "inactif")

    s2, e2 = S.ProfileStore(tmp / "seul-jarvis"), FakeEmbedder()
    S.enroll("Jarvis", [voice("jarvis", 9.0, 1)], e2, s2, kind="jarvis")
    only = S.SpeakerIdentifier(e2, s2.load())
    v = only.identify(voice("visiteur", 2.0, 1))
    check("aucun humain enrôlé → inactif (comportement d'avant)", not only.active and v.status == "inactif"
          and v.addressed and v.sensitive_ok)

    records: list[str] = []

    class Grab(logging.Handler):
        def emit(self, rec: logging.LogRecord) -> None:
            records.append(rec.getMessage())

    h = Grab()
    S.logger.addHandler(h)
    S.logger.setLevel(logging.INFO)
    try:
        S.enroll("Nadia", [voice("nadia", 7.0, 5)], emb, store)
        ident.identify(voice("visiteur", 2.0, 5))
    finally:
        S.logger.removeHandler(h)
    joined = " ".join(records)
    check("journaux sans empreinte (aucun vecteur de nombres)", "[" not in joined and joined.count(".") < 20, joined[:120])


def env_cases(tmp: Path) -> None:
    print("activation")
    saved = {k: os.environ.pop(k, None) for k in ("JARVIS_SPEAKER_ID", "JARVIS_SPEAKER_DIR", "JARVIS_SPEAKER_MODEL",
                                                  "JARVIS_SPEAKER_BACKEND")}
    try:
        check("désactivée par défaut", not S.enabled() and S.load_identifier() is None)
        os.environ.update({"JARVIS_SPEAKER_ID": "1", "JARVIS_SPEAKER_DIR": str(tmp / "vide"),
                           "JARVIS_SPEAKER_MODEL": str(tmp / "absent.onnx"), "JARVIS_SPEAKER_BACKEND": "onnx"})
        check("activée sans modèle → inactive, sans planter", S.load_embedder() is None and S.load_identifier() is None)
        store, emb = build(tmp / "auto", extra=False)
        os.environ["JARVIS_SPEAKER_DIR"] = str(store.root)
        real_load, real_clips = S.load_embedder, S.jarvis_cache_clips
        S.load_embedder = lambda backend=None: emb
        S.jarvis_cache_clips = lambda limit=40: [voice("jarvis", 10.0, 3)]
        try:
            ident = S.load_identifier()
        finally:
            S.load_embedder, S.jarvis_cache_clips = real_load, real_clips
        check("chargement : la voix de Jarvis est enrôlée d'office depuis son cache",
              ident is not None and any(p.kind == "jarvis" for p in ident.profiles))
        check("…puis reconnue comme écho", ident is not None and ident.identify(voice("jarvis", 2.0, 8)).status == "jarvis")
    finally:
        for k, v in saved.items():
            os.environ.pop(k, None)
            if v is not None:
                os.environ[k] = v


def onnx_cases() -> None:
    print("moteur ONNX (fausse session)")

    class In:
        name = "feats"

    class Meta:
        custom_metadata_map = {"normalize_samples": "0", "feature_normalize_type": "global-mean"}

    class Sess:
        def __init__(self) -> None:
            self.seen = None

        def get_inputs(self):
            return [In()]

        def get_modelmeta(self):
            return Meta()

        def run(self, _out, feeds):
            self.seen = feeds["feats"]
            return [np.ones((1, 192), dtype=np.float32)]

    sess = Sess()
    e = S.OnnxEmbedder(session=sess)
    out = e(voice("samir", 2.0, 1))
    check("entrée [1, T, 80] en float32", sess.seen is not None and sess.seen.shape == (1, 198, 80)
          and sess.seen.dtype == np.float32, str(None if sess.seen is None else sess.seen.shape))
    check("moyenne retirée (CMN)", abs(float(sess.seen.mean())) < 1e-3)
    check("empreinte à plat (192)", out.shape == (192,) and e.name == "onnx")


def gate_cases() -> None:
    print("actions sensibles (owner_gate)")
    from jarvis_core.socle.securite import owner_gate as G

    G.reset()
    G.ask("mail", "fp")
    G.heard("oui", trusted=False)
    check("« oui » d'une voix non reconnue : aucun accord", not G.authorized("mail", "fp"))
    G.heard("oui")
    check("« oui » d'un adulte reconnu (ou empreinte coupée) : accord", G.authorized("mail", "fp"))
    G.ask("mail", "fp2")
    G.heard("oui")
    G.heard("bonjour", trusted=False)
    check("une voix inconnue parle après l'accord : l'accord tombe", not G.authorized("mail", "fp2"))
    G.reset()


class _Bridge:
    def __init__(self) -> None:
        self.states: list[str] = []

    def state(self, s: str) -> None:
        self.states.append(s)


def agent_cases(tmp: Path) -> None:
    print("chaîne d'écoute (agent)")
    from jarvis_core.desktop import agent as agent_mod
    from jarvis_core.boucle import transcription as stt
    from jarvis_core.modules.famille.personas import personas

    store, emb = build(tmp / "agent")
    ident = S.SpeakerIdentifier(emb, store.load(), thresh=0.5)
    sent: list[bytes] = []

    async def fake_transcribe(wav: bytes, lang: str = "fr") -> str:
        sent.append(wav)
        return ""

    def fake_agent(barge: bool = False):
        a = agent_mod.DesktopAgent.__new__(agent_mod.DesktopAgent)
        a.bridge = _Bridge()
        a._spk_ident = ident
        a._dictate_next = False
        if barge:      # une coupure de parole provisoire, en transcription (boucle/ecoute.py)
            a._etat = agent_mod.ecoute.Etat(phase="interrupting", declencheur="barge", capture="transcription",
                                            provisoire=True)
        a.resumed = 0
        a.rescued = 0
        a._resume_player = lambda only=None: setattr(a, "resumed", a.resumed + 1)
        a._tour_rescue = lambda: setattr(a, "rescued", a.rescued + 1)
        return a

    real, saved = stt.transcribe, os.environ.get("JARVIS_SPEAKER_ID")
    stt.transcribe = fake_transcribe
    os.environ["JARVIS_SPEAKER_ID"] = "1"
    try:
        a = fake_agent()
        asyncio.run(a._transcribe_and_chat(wav_of(voice("visiteur", 2.0, 1, pause=0.5))))
        check("voix inconnue : rien n'est envoyé au STT", not sent and a.bridge.states[-1] == "idle", str(a.bridge.states))
        a = fake_agent()
        asyncio.run(a._transcribe_and_chat(wav_of(voice("jarvis", 2.0, 1))))
        check("son propre écho : rien n'est envoyé au STT", not sent)
        a = fake_agent(barge=True)
        asyncio.run(a._transcribe_and_chat(wav_of(voice("chatgpt", 2.0, 1)), barge=True))
        check("barge-in par une autre IA : rejeté, sa phrase reprend", not sent and a.resumed == 1 and not a._barge_pending)
        a = fake_agent()
        asyncio.run(a._transcribe_and_chat(wav_of(voice("samir", 2.0, 1))))
        check("samir : transcrit normalement", len(sent) == 1)
        os.environ["JARVIS_SPEAKER_ID"] = "0"
        a = fake_agent()
        asyncio.run(a._transcribe_and_chat(wav_of(voice("visiteur", 2.0, 1))))
        check("fonction coupée : tout est transcrit comme avant", len(sent) == 2)
    finally:
        stt.transcribe = real
        os.environ.pop("JARVIS_SPEAKER_ID", None)
        if saved is not None:
            os.environ["JARVIS_SPEAKER_ID"] = saved

    calls: list[object] = []
    real_set, real_find = personas.set_speaker, personas.find_person
    personas.set_speaker = lambda name, **_: calls.append(name)
    personas.find_person = lambda name: "nadia" if name == "Nadia" else None
    try:
        a = fake_agent()
        hint = a._declare_speaker(S.Verdict("connu", "Samir", 0.9, owner=True, adult=True))
        check("samir reconnu → interlocuteur = le propriétaire", calls == [None] and hint == "")
        hint = a._declare_speaker(S.Verdict("connu", "Nadia", 0.8, adult=True))
        check("Nadia reconnue → interlocutrice déclarée au cerveau", calls[-1] == "Nadia" and "Nadia" in hint)
        n = len(calls)
        hint = a._declare_speaker(S.Verdict("trop_court"))
        check("voix incertaine → consigne « aucune action sensible »", "aucune action sensible" in hint)
        check("voix incertaine → Nadia, reconnue avant, ne reste pas collée", calls[n:] == [None])
        hint = a._declare_speaker(S.Verdict("trop_court"))
        check("voix incertaine encore → rien à défaire", calls[n:] == [None])
        check("fonction coupée → rien", a._declare_speaker(S.INACTIVE) == "")
    finally:
        personas.set_speaker, personas.find_person = real_set, real_find


def real_model_case() -> None:
    print("vrai modèle ONNX (si posé)")
    if not S.model_path().is_file():
        print(f"  — ignoré : pas de modèle dans {S.model_path()}")
        return
    emb = S.OnnxEmbedder(S.model_path())
    clips = S.jarvis_cache_clips(limit=20)
    if len(clips) < 4:
        print("  — ignoré : pas assez de répliques dans data/voice/cache")
        return
    with tempfile.TemporaryDirectory() as d:
        store = S.ProfileStore(d)
        S.enroll("Jarvis", clips[:-3], emb, store, kind="jarvis")
        S.enroll("Synthé", [voice("visiteur", 10.0, 1)], emb, store)
        ident = S.SpeakerIdentifier(emb, store.load())
        sims = [ident.identify(c).scores.get("jarvis", 0.0) for c in clips[-3:]]
        check("répliques de Jarvis jamais vues : reconnues à leur voix", all(s >= ident.thresh for s in sims),
              f"scores {sims}")


def main() -> None:
    with tempfile.TemporaryDirectory() as d:
        tmp = Path(d)
        feature_cases()
        store_cases(tmp)
        identify_cases(tmp)
        env_cases(tmp)
        onnx_cases()
        gate_cases()
        agent_cases(tmp)
        real_model_case()
    print("tout est vert")


if __name__ == "__main__":
    main()
