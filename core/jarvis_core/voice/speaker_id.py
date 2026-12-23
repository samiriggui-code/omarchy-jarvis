"""Qui parle ? Identification du locuteur par empreinte vocale, entièrement locale.

Chaque énoncé capté par la chaîne d'écoute (desktop/agent.py) est comparé, AVANT la transcription, aux profils
enrôlés. Rien ne sort de la machine : l'empreinte (un vecteur de quelques centaines de nombres) est calculée ici, et
une voix ignorée n'est même pas envoyée au STT.

  connu       un adulte ou un enfant enrôlé → Jarvis l'écoute ; seuls les adultes débloquent une action sensible
  ambigu      deux membres du foyer trop proches → écouté, aucune action sensible
  jarvis      sa propre voix (écho des enceintes) → ignoré
  ia          une autre IA enrôlée (ChatGPT sur un téléphone…) → ignoré, sauf pendant un dialogue IA voulu
  inconnu     personne d'enrôlé (télé, visiteur, IA non enrôlée) → écouté sans droit sensible (ignoré si JARVIS_SPEAKER_IGNORE_UNKNOWN=1)
  trop_court  pas assez de voix pour juger (« oui ») → écouté, aucune action sensible
  erreur      le modèle a planté → écouté, aucune action sensible
  inactif     fonction coupée ou aucun profil humain → comportement d'avant, inchangé

Stockage : un JSON par profil dans JARVIS_SPEAKER_DIR (défaut ~/.local/share/jarvis/speakers, droits 0600) avec le
nom, le rôle et l'empreinte moyenne. Jamais d'audio : les clips d'enrôlement restent en mémoire puis sont oubliés.
Les journaux ne contiennent que le nom, le statut et le score (jamais de transcription ni d'empreinte).

Moteurs (JARVIS_SPEAKER_BACKEND, défaut « auto » = le premier disponible dans cet ordre) :
  onnx          modèle ONNX local (JARVIS_SPEAKER_MODEL, défaut ~/.local/share/jarvis/models/speaker.onnx), par
                onnxruntime déjà installé : ECAPA-TDNN, CAM++ ou ResNet de WeSpeaker / 3D-Speaker (exports sherpa-onnx,
                entrée fbank 80). Aucune dépendance lourde.
  speechbrain   ECAPA-TDNN de SpeechBrain (speechbrain/spkrec-ecapa-voxceleb), si speechbrain et torch sont installés
  resemblyzer   si resemblyzer est installé

Activation : ``JARVIS_SPEAKER_ID=1`` (défaut 0). Réglages :
  JARVIS_SPEAKER_THRESHOLD  similarité cosinus minimale pour reconnaître un profil (défaut 0.5)
  JARVIS_SPEAKER_MARGIN     écart minimal entre deux membres du foyer, sinon « ambigu » (défaut 0.05)
  JARVIS_SPEAKER_MIN_S      secondes de voix minimales pour juger (défaut 0.6)

Enrôlement (au micro, ~20 s de parole naturelle ; ou à partir de fichiers .wav) :
    python -m jarvis_core.voice.speaker_id enroll samir --owner
    python -m jarvis_core.voice.speaker_id enroll lea --role enfant
    python -m jarvis_core.voice.speaker_id enroll chatgpt --kind ia --seconds 30
    python -m jarvis_core.voice.speaker_id enroll-jarvis        # sa propre voix, depuis le cache TTS
    python -m jarvis_core.voice.speaker_id test                 # 5 s au micro : qui parle, avec les scores
    python -m jarvis_core.voice.speaker_id list | remove <nom>
"""
from __future__ import annotations

import json
import logging
import os
import re
import time
import wave
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Iterable

import numpy as np
from jarvis_core.socle.util.texte import ascii_puis_minuscules
from jarvis_core.socle.util.env import lire_float as _env_float

logger = logging.getLogger("jarvis.voice.speaker_id")

RATE = 16000
JARVIS_ID = "jarvis"
_SEGMENT_S = 3.0                 # l'enrôlement découpe la voix en segments de 3 s, une empreinte chacun
_MIN_ENROLL_S = 6.0              # au moins 6 s de voix pour un profil
_ROOT = Path(__file__).resolve().parents[2]


def enabled() -> bool:
    return os.environ.get("JARVIS_SPEAKER_ID", "0").strip() == "1"


def threshold() -> float:
    return _env_float("JARVIS_SPEAKER_THRESHOLD", 0.5)


def profiles_dir() -> Path:
    raw = os.environ.get("JARVIS_SPEAKER_DIR")
    return Path(raw).expanduser() if raw else Path.home() / ".local/share/jarvis/speakers"


def model_path() -> Path:
    raw = os.environ.get("JARVIS_SPEAKER_MODEL")
    return Path(raw).expanduser() if raw else Path.home() / ".local/share/jarvis/models/speaker.onnx"


def slug(name: str) -> str:
    s = ascii_puis_minuscules(name)
    return re.sub(r"[^a-z0-9]+", "-", s).strip("-") or "profil"


def _unit(v: np.ndarray) -> np.ndarray:
    v = np.asarray(v, dtype=np.float32).reshape(-1)
    n = float(np.linalg.norm(v))
    return v / n if n > 0 else v


def to_float(pcm: np.ndarray) -> np.ndarray:
    """int16 ou float → float32 dans [-1, 1]."""
    x = np.asarray(pcm)
    if x.dtype == np.int16:
        return x.astype(np.float32) / 32768.0
    return x.astype(np.float32)


def resample(x: np.ndarray, src: int, dst: int = RATE) -> np.ndarray:
    if src == dst:
        return x
    try:
        from math import gcd

        from scipy.signal import resample_poly

        g = gcd(src, dst)
        return resample_poly(x, dst // g, src // g).astype(np.float32)
    except ImportError:
        n = int(round(len(x) * dst / src))
        return np.interp(np.linspace(0, len(x) - 1, n), np.arange(len(x)), x).astype(np.float32)


def read_wav(path: str | Path | Any) -> np.ndarray:
    """Fichier .wav 16 bits (chemin ou objet fichier) → float32 mono 16 kHz."""
    with wave.open(str(path) if isinstance(path, (str, Path)) else path) as w:
        if w.getsampwidth() != 2:
            raise ValueError(f"{path} : seul le PCM 16 bits est lu")
        ch, sr = w.getnchannels(), w.getframerate()
        x = np.frombuffer(w.readframes(w.getnframes()), dtype=np.int16)
    x = to_float(x.reshape(-1, ch).mean(axis=1).astype(np.int16) if ch > 1 else x)
    return resample(x, sr)


def wav_bytes_to_pcm(wav: bytes) -> np.ndarray:
    import io

    return read_wav(io.BytesIO(wav))


def voiced(x: np.ndarray, frame_s: float = 0.03) -> np.ndarray:
    """Garde les trames de 30 ms où quelqu'un parle (énergie), pour ne pas noyer l'empreinte dans le silence."""
    n = int(RATE * frame_s)
    if len(x) < n:
        return x[:0]
    frames = x[: len(x) // n * n].reshape(-1, n)
    rms = np.sqrt(np.mean(frames.astype(np.float64) ** 2, axis=1))
    loud = float(np.percentile(rms, 95))
    keep = rms >= max(0.003, 0.1 * loud)           # ~ -50 dBFS, ou 20 dB sous les passages forts
    return frames[keep].reshape(-1)


# ── caractéristiques : fbank 80 façon Kaldi, en numpy (entrée des modèles WeSpeaker / 3D-Speaker) ──────────────

def _mel(f: np.ndarray | float) -> np.ndarray:
    return 1127.0 * np.log1p(np.asarray(f, dtype=np.float64) / 700.0)


def _mel_banks(n_mels: int, nfft: int, rate: int, low: float = 20.0, high: float = 0.0) -> np.ndarray:
    high = high if high > 0 else rate / 2 + high
    bins = nfft // 2
    fft_mel = _mel(np.arange(bins) * rate / nfft)
    lo, hi = _mel(low), _mel(high)
    step = (hi - lo) / (n_mels + 1)
    banks = np.zeros((n_mels, bins), dtype=np.float64)
    for m in range(n_mels):
        left, center, right = lo + m * step, lo + (m + 1) * step, lo + (m + 2) * step
        up = (fft_mel - left) / (center - left)
        down = (right - fft_mel) / (right - center)
        banks[m] = np.clip(np.minimum(up, down), 0.0, None)
    return banks


_BANKS: dict[tuple[int, int, int], np.ndarray] = {}


def fbank(x: np.ndarray, *, n_mels: int = 80, scale_int16: bool = True, rate: int = RATE) -> np.ndarray:
    """Log-mel (T, n_mels) : trames de 25 ms toutes les 10 ms, fenêtre de Povey, préaccentuation 0,97, sans dither."""
    sig = np.asarray(x, dtype=np.float64) * (32768.0 if scale_int16 else 1.0)
    flen, shift, nfft = int(rate * 0.025), int(rate * 0.010), 512
    if len(sig) < flen:
        return np.zeros((0, n_mels), dtype=np.float32)
    frames = np.lib.stride_tricks.sliding_window_view(sig, flen)[::shift].copy()
    frames -= frames.mean(axis=1, keepdims=True)
    frames[:, 1:] -= 0.97 * frames[:, :-1].copy()
    frames[:, 0] *= 1 - 0.97
    win = (0.5 - 0.5 * np.cos(2 * np.pi * np.arange(flen) / (flen - 1))) ** 0.85
    power = np.abs(np.fft.rfft(frames * win, n=nfft)) ** 2
    key = (n_mels, nfft, rate)
    if key not in _BANKS:
        _BANKS[key] = _mel_banks(n_mels, nfft, rate)
    mel = power[:, : nfft // 2] @ _BANKS[key].T
    return np.log(np.maximum(mel, np.finfo(np.float32).eps)).astype(np.float32)


# ── moteurs d'empreinte ───────────────────────────────────────────────────────────────────────────────────────────

Embedder = Callable[[np.ndarray], np.ndarray]


class OnnxEmbedder:
    """Modèle ONNX local (WeSpeaker / 3D-Speaker, export sherpa-onnx) : fbank 80 → empreinte."""

    def __init__(self, path: str | Path | None = None, *, session: Any = None) -> None:
        if session is None:
            import onnxruntime as ort

            path = Path(path or model_path())
            opts = ort.SessionOptions()
            opts.intra_op_num_threads = 2               # ne pas affamer le reste du Core
            session = ort.InferenceSession(str(path), opts, providers=["CPUExecutionProvider"])
        # Le nom du moteur est rangé dans chaque profil : changer de modèle impose de réenrôler.
        self.name = f"onnx:{Path(path).stem}" if path else "onnx"
        self.sess = session
        try:
            meta = dict(session.get_modelmeta().custom_metadata_map or {})
        except Exception:  # noqa: BLE001
            meta = {}
        # Convention sherpa-onnx : normalize_samples=0 → échantillons à l'échelle int16 ; CMN sauf avis contraire.
        self.scale = str(meta.get("normalize_samples", "0")) == "0"
        self.cmn = str(meta.get("feature_normalize_type", "global-mean")) != "none"
        self.input = session.get_inputs()[0].name

    def __call__(self, x: np.ndarray) -> np.ndarray:
        feats = fbank(x, scale_int16=self.scale)
        if self.cmn and len(feats):
            feats = feats - feats.mean(axis=0, keepdims=True)
        out = self.sess.run(None, {self.input: feats[None].astype(np.float32)})[0]
        return np.asarray(out, dtype=np.float32).reshape(-1)


class SpeechBrainEmbedder:
    name = "speechbrain:ecapa"

    def __init__(self) -> None:
        import torch  # noqa: F401
        from speechbrain.inference.speaker import EncoderClassifier  # type: ignore

        save = Path.home() / ".local/share/jarvis/models/spkrec-ecapa-voxceleb"
        self.clf = EncoderClassifier.from_hparams(source="speechbrain/spkrec-ecapa-voxceleb", savedir=str(save),
                                                  run_opts={"device": "cpu"})

    def __call__(self, x: np.ndarray) -> np.ndarray:
        import torch

        with torch.no_grad():
            emb = self.clf.encode_batch(torch.from_numpy(np.ascontiguousarray(x, dtype=np.float32))[None])
        return emb.squeeze().cpu().numpy().astype(np.float32)


class ResemblyzerEmbedder:
    name = "resemblyzer"

    def __init__(self) -> None:
        from resemblyzer import VoiceEncoder  # type: ignore

        self.enc = VoiceEncoder("cpu", verbose=False)

    def __call__(self, x: np.ndarray) -> np.ndarray:
        return np.asarray(self.enc.embed_utterance(x.astype(np.float32)), dtype=np.float32)


def load_embedder(backend: str | None = None) -> Any | None:
    """Le moteur demandé (ou le premier disponible) ; None si aucun : la fonction reste inactive."""
    want = (backend or os.environ.get("JARVIS_SPEAKER_BACKEND") or "auto").strip().lower()
    order = ["onnx", "speechbrain", "resemblyzer"] if want == "auto" else [want]
    for name in order:
        try:
            if name == "onnx":
                if not model_path().is_file():
                    raise FileNotFoundError(f"pas de modèle {model_path()}")
                return OnnxEmbedder(model_path())
            if name == "speechbrain":
                return SpeechBrainEmbedder()
            if name == "resemblyzer":
                return ResemblyzerEmbedder()
        except Exception as exc:  # noqa: BLE001
            logger.info("empreinte vocale : moteur %s indisponible (%s)", name, exc)
    return None


# ── profils ───────────────────────────────────────────────────────────────────────────────────────────────────────

@dataclass
class Profile:
    id: str
    name: str
    embedding: np.ndarray
    kind: str = "humain"             # humain | ia | jarvis
    role: str = "adulte"             # adulte | enfant (humains seulement)
    owner: bool = False
    samples: int = 1
    backend: str = ""
    created: str = field(default_factory=lambda: time.strftime("%Y-%m-%d %H:%M"))
    face: str = ""                   # identifiant du visage enregistré avec cette voix (même personne, prouvée par la caméra)

    def to_json(self) -> dict[str, Any]:
        return {"id": self.id, "name": self.name, "kind": self.kind, "role": self.role, "owner": self.owner,
                "samples": self.samples, "backend": self.backend, "created": self.created, "face": self.face,
                "embedding": [round(float(v), 6) for v in self.embedding]}

    @classmethod
    def from_json(cls, d: dict[str, Any]) -> "Profile":
        return cls(id=str(d["id"]), name=str(d.get("name") or d["id"]), embedding=_unit(np.asarray(d["embedding"])),
                   kind=str(d.get("kind") or "humain"), role=str(d.get("role") or "adulte"),
                   owner=bool(d.get("owner")), samples=int(d.get("samples") or 1),
                   backend=str(d.get("backend") or ""), created=str(d.get("created") or ""), face=str(d.get("face") or ""))


class ProfileStore:
    """Un fichier JSON par profil, lisible par samir seul. Aucun audio."""

    def __init__(self, root: str | Path | None = None) -> None:
        self.root = Path(root) if root else profiles_dir()

    def _path(self, pid: str) -> Path:
        return self.root / f"{slug(pid)}.json"

    def load(self) -> list[Profile]:
        out: list[Profile] = []
        if not self.root.is_dir():
            return out
        for p in sorted(self.root.glob("*.json")):
            try:
                out.append(Profile.from_json(json.loads(p.read_text(encoding="utf-8"))))
            except (OSError, ValueError, KeyError) as exc:
                logger.warning("profil vocal illisible : %s (%s)", p.name, type(exc).__name__)
        return out

    def get(self, pid: str) -> Profile | None:
        return next((p for p in self.load() if p.id == slug(pid)), None)

    def save(self, prof: Profile) -> Path:
        self.root.mkdir(parents=True, exist_ok=True)
        os.chmod(self.root, 0o700)
        path = self._path(prof.id)
        tmp = path.with_suffix(".tmp")
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(prof.to_json(), f, ensure_ascii=False)
        os.replace(tmp, path)
        return path

    def remove(self, pid: str) -> bool:
        path = self._path(pid)
        if path.exists():
            path.unlink()
            return True
        return False


# ── enrôlement ────────────────────────────────────────────────────────────────────────────────────────────────────

class EnrollError(ValueError):
    pass


def segment_embeddings(embedder: Embedder, clips: Iterable[np.ndarray]) -> list[np.ndarray]:
    """Empreintes de segments de 3 s de voix (le dernier bout gardé s'il fait au moins 1,5 s)."""
    seg, out = int(_SEGMENT_S * RATE), []
    for clip in clips:
        v = voiced(to_float(clip))
        for i in range(0, len(v), seg):
            part = v[i:i + seg]
            if len(part) >= seg // 2:
                out.append(_unit(embedder(part)))
    return out


def enroll(name: str, clips: Iterable[np.ndarray], embedder: Any, store: ProfileStore, *, kind: str = "humain",
           role: str = "adulte", owner: bool = False, min_voice_s: float = _MIN_ENROLL_S, face: str = "") -> Profile:
    """Crée ou complète un profil à partir de clips en mémoire (rien n'est écrit sauf l'empreinte moyenne)."""
    clips = list(clips)
    voice_s = sum(len(voiced(to_float(c))) for c in clips) / RATE
    if voice_s < min_voice_s:
        raise EnrollError(f"pas assez de voix : {voice_s:.1f} s sur {min_voice_s:.0f} s demandées")
    embs = segment_embeddings(embedder, clips)
    del clips                                       # l'audio d'enrôlement n'est gardé nulle part
    if not embs:
        raise EnrollError("aucun segment de voix exploitable")
    mean = _unit(np.mean(embs, axis=0))
    backend = getattr(embedder, "name", type(embedder).__name__)
    pid = JARVIS_ID if kind == "jarvis" else slug(name)
    old = store.get(pid)
    n = len(embs)
    if old is not None and old.backend == backend and old.embedding.shape == mean.shape:
        mean = _unit(old.embedding * old.samples + mean * n)        # réenrôlement : on complète, on ne remplace pas
        n += old.samples
    prof = Profile(id=pid, name=name, embedding=mean, kind=kind, role=role if kind == "humain" else "",
                   owner=owner and kind == "humain", samples=n, backend=backend,
                   face=face or (old.face if old is not None else ""))
    store.save(prof)
    cohesion = min(float(e @ prof.embedding) for e in embs)
    logger.info("empreinte vocale enrôlée · %s (%s, %d segments, cohésion min %.2f)", prof.id, kind, len(embs), cohesion)
    return prof


def jarvis_cache_clips(limit: int = 40) -> list[np.ndarray]:
    """Répliques enregistrées de Jarvis (cache TTS, voix de synthèse) pour reconnaître son propre écho."""
    out = []
    for path in sorted((_ROOT / "data" / "voice" / "cache").glob("**/*.wav"))[:limit]:
        try:
            out.append(read_wav(path))
        except (OSError, ValueError, wave.Error):
            continue
    return out


# ── identification ────────────────────────────────────────────────────────────────────────────────────────────────

_LISTEN = {"connu", "ambigu", "trop_court", "erreur", "inactif"}


@dataclass
class Verdict:
    status: str
    name: str = ""
    score: float = 0.0
    owner: bool = False
    adult: bool = False
    scores: dict[str, float] = field(default_factory=dict)

    @property
    def addressed(self) -> bool:
        """Jarvis traite-t-il cet énoncé ? Jamais sa propre voix ni une autre IA enrôlée. Une voix INCONNUE est écoutée
        (sans pouvoir rien autoriser de sensible) : un profil encore jeune rate souvent son propriétaire de loin, et
        l'ignorer rendait Jarvis sourd sans un mot. JARVIS_SPEAKER_IGNORE_UNKNOWN=1 : l'ignorer (télé, visiteurs)."""
        if self.status == "inconnu":
            return os.environ.get("JARVIS_SPEAKER_IGNORE_UNKNOWN", "0") != "1"
        return self.status in _LISTEN

    @property
    def sensitive_ok(self) -> bool:
        """Cet énoncé peut-il valoir accord pour une action sensible ? Un adulte reconnu seulement (ou fonction coupée)."""
        return self.status == "inactif" or (self.status == "connu" and self.adult)

    def log(self) -> str:
        who = f" {self.name}" if self.name else ""
        return f"{self.status}{who} ({self.score:.2f})"


INACTIVE = Verdict("inactif")

# Verdict de la DERNIÈRE phrase entendue au bureau (posé par desktop/agent.py à chaque tour). Les gardes (_child,
# persona « speaking ») le consultent : une voix reconnue décide, un réglage du modèle ne peut pas la contredire.
_LAST: dict[str, Any] = {"v": INACTIVE, "t": 0.0, "identite": INACTIVE}
LAST_TTL_S = 600.0
SUITE_S = 120.0          # un « oui » trop court pour être jugé, dit dans ce délai, est de la personne d'avant


def set_last(v: "Verdict") -> None:
    suite = v.status == "trop_court" and time.time() - _LAST["t"] <= SUITE_S
    _LAST["identite"] = _LAST["identite"] if suite else v
    _LAST["v"], _LAST["t"] = v, time.time()


def last() -> "Verdict":
    """Verdict de la dernière phrase (INACTIVE s'il date de plus de 10 min ou si la fonction est coupée)."""
    if not enabled() or time.time() - _LAST["t"] > LAST_TTL_S:
        return INACTIVE
    return _LAST["v"]


def identite() -> "Verdict":
    """Comme `last()`, mais un mot trop court pour être jugé (« oui ») garde l'identité de la phrase d'avant. Pour savoir
    ce qu'on peut DIRE à quelqu'un ; jamais pour autoriser une action (`Verdict.sensitive_ok` juge la phrase elle-même)."""
    v = last()
    return _LAST["identite"] if v.status == "trop_court" else v


class SpeakerIdentifier:
    def __init__(self, embedder: Any, profiles: list[Profile], *, thresh: float | None = None,
                 margin: float | None = None, min_s: float | None = None) -> None:
        self.embedder = embedder
        backend = getattr(embedder, "name", type(embedder).__name__)
        self.profiles = [p for p in profiles if p.backend == backend]
        skipped = len(profiles) - len(self.profiles)
        if skipped:
            logger.warning("empreinte vocale : %d profil(s) d'un autre moteur ignoré(s), à réenrôler", skipped)
        self.thresh = threshold() if thresh is None else thresh
        self.margin = _env_float("JARVIS_SPEAKER_MARGIN", 0.05) if margin is None else margin
        self.min_s = _env_float("JARVIS_SPEAKER_MIN_S", 0.6) if min_s is None else min_s
        self._mat = np.stack([p.embedding for p in self.profiles]) if self.profiles else np.zeros((0, 0))

    @property
    def active(self) -> bool:
        return any(p.kind == "humain" for p in self.profiles)

    def identify(self, pcm: np.ndarray) -> Verdict:
        if not self.active:
            return INACTIVE
        v = voiced(to_float(pcm))
        if len(v) < self.min_s * RATE:
            return Verdict("trop_court")
        try:
            emb = _unit(self.embedder(v))
            sims = self._mat @ emb
        except Exception as exc:  # noqa: BLE001
            logger.warning("empreinte vocale : moteur en erreur (%s)", type(exc).__name__)
            return Verdict("erreur")
        scores = {p.id: round(float(s), 3) for p, s in zip(self.profiles, sims)}
        humans = sorted(((float(s), p) for p, s in zip(self.profiles, sims) if p.kind == "humain"),
                        key=lambda t: t[0], reverse=True)
        others = sorted(((float(s), p) for p, s in zip(self.profiles, sims) if p.kind != "humain"),
                        key=lambda t: t[0], reverse=True)
        best_h = humans[0] if humans else (-1.0, None)
        if others and others[0][0] >= self.thresh and others[0][0] >= best_h[0]:
            s, p = others[0]
            return Verdict(p.kind, p.name, s, scores=scores)          # « jarvis » (écho) ou « ia »
        s, p = best_h
        if p is None or s < self.thresh:
            return Verdict("inconnu", score=max(s, 0.0), scores=scores)
        if len(humans) > 1 and humans[1][0] >= self.thresh and s - humans[1][0] < self.margin:
            return Verdict("ambigu", f"{p.name}/{humans[1][1].name}", s, scores=scores)
        return Verdict("connu", p.name, s, owner=p.owner, adult=p.role == "adulte", scores=scores)


# Enrôlement depuis le Core : la boucle du micro (desktop/agent.py) verse ici ses blocs tant que TAP n'est pas None,
# et n'écoute rien d'autre pendant ce temps. Un seul flux micro, aucun fichier audio.
TAP: list[np.ndarray] | None = None


async def capture_from_core(seconds: float) -> np.ndarray:
    """Les `seconds` prochaines secondes du micro du Core (vide si la boucle du micro ne tourne pas)."""
    import asyncio

    global TAP
    TAP = []
    try:
        await asyncio.sleep(seconds)
        blocks = TAP
    finally:
        TAP = None
    return np.concatenate(blocks) if blocks else np.zeros(0, dtype=np.int16)


def reload_identifier() -> None:
    """À appeler après un enrôlement : le Core recharge les profils au prochain énoncé."""
    for cb in _RELOAD:
        cb()


_RELOAD: list[Any] = []


def load_identifier(*, auto_jarvis: bool = True) -> SpeakerIdentifier | None:
    """Prêt à l'emploi si JARVIS_SPEAKER_ID=1, qu'un moteur existe et qu'au moins un humain est enrôlé ; sinon None."""
    if not enabled():
        return None
    embedder = load_embedder()
    if embedder is None:
        logger.warning("empreinte vocale demandée mais aucun moteur (modèle ONNX absent : %s) : inactive", model_path())
        return None
    store = ProfileStore()
    profiles = store.load()
    backend = getattr(embedder, "name", "")
    if auto_jarvis and not any(p.kind == "jarvis" and p.backend == backend for p in profiles):
        clips = jarvis_cache_clips()
        if clips:
            try:
                enroll("Jarvis", clips, embedder, store, kind="jarvis")
                profiles = store.load()
            except EnrollError as exc:
                logger.info("empreinte de Jarvis non créée : %s", exc)
    ident = SpeakerIdentifier(embedder, profiles)
    if not ident.active:
        logger.warning("empreinte vocale : aucun membre du foyer enrôlé, fonction inactive")
        return None
    names = ", ".join(p.id for p in ident.profiles)
    logger.info("empreinte vocale active · %s · seuil %.2f · profils : %s", backend, ident.thresh, names)
    return ident


# ── ligne de commande ─────────────────────────────────────────────────────────────────────────────────────────────

def _record(seconds: float) -> np.ndarray:
    import sounddevice as sd  # type: ignore

    dev = os.environ.get("JARVIS_MIC_DEVICE") or None
    x = sd.rec(int(seconds * RATE), samplerate=RATE, channels=1, dtype="int16",
               device=int(dev) if dev and dev.isdigit() else dev)
    sd.wait()
    return x[:, 0].copy()


def main(argv: list[str] | None = None) -> int:
    import argparse

    ap = argparse.ArgumentParser(prog="speaker_id", description="Empreintes vocales du foyer (locales).")
    sub = ap.add_subparsers(dest="cmd", required=True)
    e = sub.add_parser("enroll", help="enrôler une voix (micro, ou --wav)")
    e.add_argument("name")
    e.add_argument("--kind", choices=["humain", "ia"], default="humain")
    e.add_argument("--role", choices=["adulte", "enfant"], default="adulte")
    e.add_argument("--owner", action="store_true", help="le propriétaire (samir)")
    e.add_argument("--seconds", type=float, default=20.0)
    e.add_argument("--wav", nargs="*", default=[])
    sub.add_parser("enroll-jarvis", help="sa propre voix, depuis le cache TTS")
    t = sub.add_parser("test", help="qui parle ? (micro, ou --wav)")
    t.add_argument("--seconds", type=float, default=5.0)
    t.add_argument("--wav", default="")
    sub.add_parser("list")
    r = sub.add_parser("remove")
    r.add_argument("name")
    a = ap.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    store = ProfileStore()

    if a.cmd == "list":
        for p in store.load():
            extra = " · propriétaire" if p.owner else ""
            print(f"{p.id:14} {p.kind:7} {p.role:7} {p.samples:3} segments  {p.backend}{extra}")
        return 0
    if a.cmd == "remove":
        print("supprimé" if store.remove(a.name) else "aucun profil de ce nom")
        return 0
    embedder = load_embedder()
    if embedder is None:
        print(f"Aucun moteur d'empreinte : poser un modèle ONNX dans {model_path()} (voir HANDOFF.md).")
        return 2
    if a.cmd == "enroll-jarvis":
        prof = enroll("Jarvis", jarvis_cache_clips(), embedder, store, kind="jarvis")
        print(f"Voix de Jarvis enrôlée ({prof.samples} segments).")
        return 0
    if a.cmd == "enroll":
        if a.wav:
            clips = [read_wav(p) for p in a.wav]
        else:
            print(f"Parlez naturellement pendant {a.seconds:.0f} s (lisez un texte, racontez votre journée)…")
            clips = [_record(a.seconds)]
        try:
            prof = enroll(a.name, clips, embedder, store, kind=a.kind, role=a.role, owner=a.owner)
        except EnrollError as exc:
            print(f"Enrôlement refusé : {exc}")
            return 1
        del clips
        print(f"Profil « {prof.id} » enregistré ({prof.samples} segments). Aucun audio conservé.")
        return 0
    if a.cmd == "test":
        ident = SpeakerIdentifier(embedder, store.load())
        if not ident.active:
            print("Aucun membre du foyer enrôlé.")
            return 1
        if a.wav:
            x = read_wav(a.wav)
        else:
            print(f"Parlez {a.seconds:.0f} s…")
            x = _record(a.seconds)
        v = ident.identify(x)
        print(f"→ {v.log()}  à l'écoute : {v.addressed}  action sensible : {v.sensitive_ok}")
        for pid, s in sorted(v.scores.items(), key=lambda t: -t[1]):
            print(f"   {pid:14} {s:+.3f}")
        return 0
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
