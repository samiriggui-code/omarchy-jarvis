"""Barge-in à la voix : te laisser couper Jarvis sans dire « Hey Jarvis ».

Pendant qu'il parle, le micro réentend sa voix. Une phrase n'ouvre une
capture que si trois choses tiennent ensemble pendant `sustain_ms` :
  - Silero VAD (celui fourni par openWakeWord, déjà installé) dit « parole » ;
  - le niveau micro dépasse nettement l'écho mesuré pendant qu'il parle ;
  - et dépasse le plancher absolu JARVIS_SPEECH_MIN_RMS.

Cette classe ne fait aucune E/S : `agent.py` lui passe les blocs du micro et
décide quoi faire d'un « oui ». C'est ce qui la rend testable sans micro
(`_smoke_barge_in.py`).

Activation : ``JARVIS_BARGE_VAD=1`` (défaut 0 = comportement d'avant). Réglages :
  JARVIS_BARGE_VAD_PROB     probabilité Silero minimale (défaut 0.6)
  JARVIS_BARGE_SUSTAIN_MS   parole soutenue avant de couper (défaut 400)
  JARVIS_BARGE_ECHO_RATIO   niveau micro / écho de sa propre voix (défaut 1.5, comme Cindy ; 2.0 avant le 2/11)
  JARVIS_BARGE_GRACE_MS     pas de coupure pendant les N premières ms de sa phrase (défaut 800) : on y mesure l'écho
  JARVIS_BARGE_RESUME_GRACE_MS  ni pendant les N ms qui suivent une reprise de la lecture (défaut 800)
  JARVIS_BARGE_FLOOR        seuil = max(plancher, FLOOR × p90 des niveaux récents hors candidats) (défaut 1.4 ; 0 = off)
  JARVIS_BARGE_CORR         corrélation micro / sortie au-dessus de laquelle c'est de l'écho (défaut 0.70 ; 0 = off)
Ces trois derniers n'agissent que si le barge-in à la voix est activé (JARVIS_BARGE_VAD=1) ; leur valeur 0 rend le
comportement d'avant. Idée de grâce / plancher / corrélation d'enveloppe : voir PersonalJarvis (Apache-2.0) ; code réécrit ici.

Ce qu'on fait d'un candidat (agent.py ; 17/10 d'après la doc Grok Voice `server_vad`, 2/11 d'après Cindy) :
  - la lecture est mise en PAUSE (pas tuée), et `VerifCoupure` écoute 0,5 s les enceintes muettes en ignorant les
    120 premières ms (la queue du tampon PipeWire) ;
  - plus de voix (Silero) : la phrase reprend sans transcription, et 800 ms de grâce suivent la reprise ;
  - une voix, ou un mot bref nettement plus fort que l'écho (≥ 4 × l'écho et ≥ 1 000) : coupure DÉFINITIVE, avec
    ~1,6 s de pré-tampon pour la transcription. Une fois sa voix en pause, ce qu'on entend n'est plus son écho : la
    règle vaut avec ou sans annulation d'écho (avant le 2/11 : seulement avec) ;
  - pendant un brief (conversation de pièce attendue), la coupure reste provisoire : la transcription décide encore
    (`coupure_nette`, `looks_like_echo`), et la phrase peut reprendre.
Pourquoi la pause reste un SIGSTOP sur `pw-play` (Cindy met en pause dans son lecteur) : pw-play joue un fichier entier
et n'a pas de commande de pause ; geler le processus arrête l'écriture dans PipeWire tout de suite (il ne reste que le
tampon, ~100 ms, d'où les 120 ms ignorées), et SIGCONT reprend exactement au même échantillon. La voix en flux
(pw-cat, boucle/synthese_flux.py) a déjà sa pause dans le lecteur (`LecteurFlux.pause`).
  Dans tous les cas le cerveau apprend ce qui a RÉELLEMENT été entendu avant la coupure (`texte_entendu`, l'équivalent du
  `conversation.item.truncate` de Grok) : il ne répète pas la fin d'une phrase que personne n'a entendue.
"""
from __future__ import annotations

import logging
import os
import re
from collections import deque
from typing import Any, Callable, Sequence

import numpy as np
from jarvis_core.socle.util.env import lire_float as _env_float

logger = logging.getLogger("jarvis.desktop.barge")

RATE = 16000

# Outils dont l'action ne doit pas être abandonnée au milieu : on coupe la
# voix, mais on laisse le cerveau finir avant de traiter la nouvelle demande.
PROTECTED_TOOLS = frozenset({
    "house_command", "house_service", "gmail", "social", "deploy", "browser", "computer",
    "omarchy_run", "studio", "tv_app", "plex_play", "face_enroll", "voice_enroll",
})


def barge_enabled() -> bool:
    return os.environ.get("JARVIS_BARGE_VAD", "0").strip() == "1"


def _silero() -> Callable[[np.ndarray], float]:
    """Silero VAD d'openWakeWord. Lève si le modèle n'est pas là."""
    from jarvis_core.modules.corps.son.oww_leger import preparer as _oww_leger

    _oww_leger()                       # sans scikit-learn : 0,9 s de moins au démarrage
    from openwakeword.vad import VAD  # type: ignore

    vad = VAD()

    def prob(x: np.ndarray) -> float:
        # 1280 échantillons = 2 trames de 640 (40 ms), moyenne des deux.
        return float(vad.predict(x, frame_size=640))

    prob.reset = vad.reset_states  # type: ignore[attr-defined]
    return prob


ENV_RATE = 30.0          # images par seconde de l'enveloppe de sa voix (agent._envelope)
MAX_LAG_S = 1.75         # retard maximal haut-parleur → micro exploré par la corrélation
CORR_WINDOW = 25         # ~2 s de blocs micro de 80 ms
CORR_MIN_POINTS = 8


def envelope_correlation(mic: Sequence[float], env: Sequence[float] | None, pos_s: float, block_s: float) -> float | None:
    """Meilleure corrélation de Pearson entre les niveaux du micro (un point par bloc, le dernier = maintenant) et
    l'enveloppe de sa voix décalée de 0 à MAX_LAG_S. None = indéterminé (pas d'enveloppe, plate, trop court) :
    l'appelant doit alors ÉCHOUER OUVERT (laisser passer la coupure)."""
    n = min(len(mic), CORR_WINDOW)
    if env is None or len(env) < 4 or n < CORR_MIN_POINTS:
        return None
    m = np.asarray(list(mic)[-n:], dtype=np.float64)
    if float(m.std()) < 1e-6:
        return None
    e = np.asarray(env, dtype=np.float64)
    if float(e.std()) < 1e-6:
        return None
    best: float | None = None
    for lag in np.arange(0.0, MAX_LAG_S + 1e-9, 0.05):
        t = pos_s - lag - (n - 1 - np.arange(n)) * block_s            # instant de sortie correspondant à chaque bloc
        if t[0] < 0.0:
            continue                                                  # pas assez de sortie derrière nous
        idx = np.clip(t * ENV_RATE, 0, len(e) - 1)
        out = np.interp(idx, np.arange(len(e)), e)
        if float(out.std()) < 1e-6:
            continue
        r = float(np.corrcoef(m, out)[0, 1])
        if best is None or r > best:
            best = r
    return best


class BargeDetector:
    """Décide, bloc par bloc, si quelqu'un parle par-dessus Jarvis."""

    def __init__(
        self,
        vad: Callable[[np.ndarray], float],
        *,
        prob: float = 0.6,
        sustain_ms: float = 400.0,
        echo_ratio: float = 2.0,
        min_rms: float = 350.0,
        block_samples: int = 1280,
        grace_ms: float = 0.0,
        floor: float = 0.0,
        corr: float = 0.0,
        resume_grace_ms: float = 800.0,
    ) -> None:
        self._vad = vad
        self.prob = prob
        self.echo_ratio = echo_ratio
        self.min_rms = min_rms
        self._need = max(1, round(sustain_ms / (block_samples / RATE * 1000)))
        self.sustain_ms = sustain_ms
        self.last_prob = 0.0     # dernière probabilité Silero (journal de la voix)
        self.last_corr = 0.0     # dernière corrélation qui a fait écarter un candidat
        self.echo = 0.0      # niveau de sa propre voix dans le micro (moyenne glissante)
        self._run = 0
        self._idle = True
        self.grace_ms, self.floor, self.corr = grace_ms, floor, corr
        self._block_s = block_samples / RATE
        self._blocks = 0                       # blocs depuis le début de sa phrase
        self._hist: deque[float] = deque(maxlen=40)    # niveaux micro récents, hors séries soutenues (~3 s)
        self._mic: deque[float] = deque(maxlen=CORR_WINDOW)    # niveaux micro récents, tous blocs
        self._env: Sequence[float] | None = None
        self._pos = 0.0
        self._plan: tuple[Sequence[tuple[float, float]], Sequence[tuple[float, float]]] | None = None
        self.rejected_by_corr = 0
        self.resume_grace_ms = resume_grace_ms
        self._resume_blocks = 0                 # blocs de grâce restants après une reprise de la lecture
        self.last_peak = 0.0                    # niveau le plus fort de la série qui a fait le dernier candidat
        self._peak = 0.0

    @classmethod
    def from_env(cls) -> "BargeDetector":
        return cls(
            _silero(),
            prob=_env_float("JARVIS_BARGE_VAD_PROB", 0.6),
            sustain_ms=_env_float("JARVIS_BARGE_SUSTAIN_MS", 400.0),
            echo_ratio=_env_float("JARVIS_BARGE_ECHO_RATIO", 2.0),
            min_rms=_env_float("JARVIS_SPEECH_MIN_RMS", 350.0),
            grace_ms=_env_float("JARVIS_BARGE_GRACE_MS", 800.0),
            floor=_env_float("JARVIS_BARGE_FLOOR", 1.4),
            corr=_env_float("JARVIS_BARGE_CORR", 0.70),
            resume_grace_ms=_env_float("JARVIS_BARGE_RESUME_GRACE_MS", 800.0),
        )

    def set_output(self, env: Sequence[float] | None, pos_s: float, plan: Any = None) -> None:
        """Enveloppe de la phrase en cours de lecture, position de lecture (pause comprise) et, si connu, son plan
        (`plan_parole` : fenêtres de grâce au début de chaque phrase, garde du nom)."""
        self._env, self._pos = env, pos_s
        if plan is not None:
            self._plan = plan

    def resumed(self) -> None:
        """La lecture reprend après un candidat écarté : on laisse passer son attaque (800 ms)."""
        self._run = 0
        self._peak = 0.0
        self._resume_blocks = int(round(self.resume_grace_ms / (self._block_s * 1000.0)))

    def voix(self, x: np.ndarray) -> bool:
        """Silero seul, pour la vérification après la pause (`VerifCoupure`)."""
        try:
            return float(self._vad(x)) >= self.prob
        except Exception:  # noqa: BLE001
            return False

    def _in_plan(self) -> bool:
        if self._plan is None:
            return False
        pos = self._pos
        return any(a <= pos < b for fen in self._plan for a, b in fen)

    def _floor_level(self) -> float:
        if self.floor <= 0 or len(self._hist) < 12:
            return 0.0
        older = list(self._hist)[:-2]                  # hors les 2 derniers blocs
        return self.floor * float(np.percentile(older, 90))

    def reset(self) -> None:
        """Jarvis s'est tu : on repart de zéro à sa prochaine phrase."""
        if self._idle:
            return
        self._idle = True
        self._run = 0
        self.echo = 0.0
        self._blocks = 0
        self._hist.clear()
        self._mic.clear()
        self._env, self._pos = None, 0.0
        self._plan = None
        self._resume_blocks = 0
        self._peak = 0.0
        reset = getattr(self._vad, "reset", None)
        if reset is not None:
            reset()

    def feed(self, x: np.ndarray, rms: float) -> bool:
        """Un bloc pendant que Jarvis parle. Vrai (une fois) = interruption probable."""
        self._idle = False
        self._blocks += 1
        self._mic.append(rms)
        p = self._vad(x)
        self.last_prob = p
        # Pas de coupure pendant la grâce : début de sa phrase (et de chaque phrase du plan), 800 ms après une
        # reprise, ou garde du nom (il dit « Jarvis »).
        guarded = (self._blocks * self._block_s * 1000.0 < self.grace_ms or self._resume_blocks > 0
                   or self._in_plan())
        if self._resume_blocks > 0:
            self._resume_blocks -= 1
        loud = rms >= max(self.min_rms, self.echo * self.echo_ratio, self._floor_level())
        would = p >= self.prob and loud and self.echo > 0.0
        if would and not guarded:
            self._run += 1
            self._peak = max(self._peak, rms)
        else:
            self._run = 0
            self._peak = 0.0
            # L'écho n'apprend que sur ce qui n'est pas une candidature, et pas d'une voix tenue pendant une grâce
            # (2/11, trouvé par les tests de Cindy : elle relevait le seuil et bloquait toute coupure ensuite).
            if not would:
                self.echo = rms if self.echo == 0.0 else 0.95 * self.echo + 0.05 * rms
        if self._run <= 1 and not (would and guarded):
            # Les pointes isolées de son écho comptent pour le plancher ; une série soutenue (ta voix) non.
            self._hist.append(rms)
        if self._run >= self._need and self.corr > 0:
            r = envelope_correlation(self._mic, self._env, self._pos, self._block_s)
            if r is not None and r >= self.corr:
                self.last_corr = r
                self.rejected_by_corr += 1
                logger.info("barge · écho écarté (corrélation %.2f ≥ %.2f)", r, self.corr)
                self._run = 0
                self._peak = 0.0
                return False
        if self._run >= self._need:
            logger.info("barge · candidat prob=%.2f rms=%.0f écho=%.0f", p, rms, self.echo)
            self.last_peak = self._peak
            self._run = 0
            self._peak = 0.0
            return True
        return False


_WORD = re.compile(r"\w+")


# Jamais de l'écho : ce sont des ordres de samir, même si Jarvis vient de dire le même mot.
_NEVER_ECHO = re.compile(r"\b(stop|pause|attends?|attendez|tais[- ]toi|silence|chut|arr[eê]te)\b", re.I)


def coupure_nette(rms: float, echo: float, *, net: float = 4.0, plancher: float = 1000.0) -> bool:
    """Voix nettement au-dessus de l'écho : la phrase en cours ne reprend pas.

    Doc Voice (`server_vad`) : l'interruption est décidée par la détection de parole, pas par le mot reconnu.
    Une transcription vide ou à côté (« Bonjour Charlie » pour « arrête ») ne relance pas l'audio.
    Sous le plancher, une conversation de pièce pendant le brief peut encore laisser la phrase reprendre.
    """
    if rms < plancher:
        return False
    if echo <= 0:
        return True
    return rms >= echo * net


def suite_de_coupure(parole_blocs: int, rms: float, echo: float, *, net: float = 3.0, besoin: int = 2) -> bool:
    """Après la pause des enceintes : True = on garde la coupure, False = l'écho s'est tu, on reprend tout de suite.

    Deux blocs de parole (160 ms) une fois Jarvis silencieux suffisent. Une voix nettement plus forte que l'écho
    (× `net`) est gardée même si elle s'est déjà tue : « stop » est dans le pré-enregistrement, pas après la pause.
    """
    if parole_blocs >= besoin:
        return True
    if echo <= 0:
        return rms > 0
    return rms >= echo * net


def texte_entendu(texte: str, entendu_s: float, duree_s: float | None, *, cadence: float = 14.0) -> str:
    """La partie de `texte` réellement entendue avant la coupure, coupée sur un mot.

    `duree_s` : durée totale de la phrase si elle est connue (enveloppe), sinon ~14 caractères par seconde de
    français parlé. Rend tout le texte si la coupure tombe à la fin, "" si rien n'a été entendu.
    """
    t = (texte or "").strip()
    if not t or entendu_s <= 0:
        return ""
    if duree_s and duree_s > 0:
        n = int(len(t) * min(1.0, entendu_s / duree_s))
    else:
        n = int(entendu_s * cadence)
    if n >= len(t):
        return t
    coupe = t[:n]
    if " " in coupe:
        coupe = coupe[:coupe.rfind(" ")]
    return coupe.strip(" ,;:")


def looks_like_echo(heard: str, spoken: str | Sequence[str], *, ratio: float = 0.7, min_words: int = 3) -> bool:
    """La transcription n'est-elle que la phrase de Jarvis réentendue ? `spoken` : la phrase en cours, ou plusieurs
    des dernières phrases dites (le micro réentend aussi la queue de la précédente)."""
    if _NEVER_ECHO.search(heard or ""):
        return False
    if not isinstance(spoken, str):
        spoken = " ".join(spoken)
    words = {w for w in _WORD.findall(heard.lower()) if len(w) > 2}
    if not words or not spoken:
        return False
    said = set(_WORD.findall(spoken.lower()))
    if len(words) < min_words:
        # Fragment court (« Je vérifie », « Analysons ») : un bout de SA phrase capté par le micro. Écho seulement si
        # tous les mots sont dans ce qu'il dit ET qu'un mot est assez long pour n'être pas un « oui » / « non » de samir.
        return words <= said and any(len(w) >= 5 for w in words)
    return len(words & said) / len(words) >= ratio


class VerifCoupure:
    """Après la pause de sa voix (Cindy : BargeVerifier) : ~0,5 s d'écoute, les 120 premières ms ignorées (la sortie
    audio se vide). Assez de voix (160 ms) → coupure gardée. Sinon, une voix nettement plus forte que l'écho reste une
    coupure (un « stop » bref est déjà dans le pré-tampon, pas après la pause) ; autrement la phrase reprend."""

    def __init__(self, rms: float, echo: float, *, block_s: float = 0.08, ignore_s: float = 0.12,
                 total_s: float = 0.5, voix_s: float = 0.16, net: float = 4.0, plancher: float = 1000.0) -> None:
        import math

        self.rms, self.echo, self.net, self.plancher = rms, echo, net, plancher
        self._ignore = math.ceil(ignore_s / block_s - 1e-9)
        self._total = max(self._ignore + 1, int(round(total_s / block_s)))
        self._besoin = max(1, math.ceil(voix_s / block_s - 1e-9))
        self.blocs = 0
        self.voix = 0

    def feed(self, voiced: bool) -> str | None:
        """'garder' | 'reprendre' dès que c'est décidé, sinon None."""
        self.blocs += 1
        if self.blocs > self._ignore and voiced:
            self.voix += 1
        if self.voix >= self._besoin:
            return "garder"
        if self.blocs < self._total:
            return None
        return "garder" if (self.rms >= self.plancher and self.rms >= self.echo * self.net) else "reprendre"


GRACE_PHRASE_S = 0.8       # pas de coupure dans les 800 premières ms de chaque phrase
GARDE_NOM_PLAN_S = 1.5     # ni dans la phrase où il dit « Jarvis », ni 1,5 s après
_PHRASE = re.compile(r"[^.!?…]+[.!?…]*\s*")
_NOM_PLAN = re.compile(r"\bjarvis\b|\bfriday\b", re.I)


def plan_parole(texte: str, duree_s: float | None,
                *, cadence: float = 14.0) -> tuple[list[tuple[float, float]], list[tuple[float, float]]]:
    """Situer la lecture dans son texte (Cindy : speechPlan.ts) : fenêtres de grâce au début de chaque phrase et garde
    du nom, en secondes de lecture. Le texte est réparti proportionnellement à la durée (sinon ~14 caractères par
    seconde) : approximatif, sans dépendance."""
    t = texte or ""
    total = len(t)
    duree = duree_s if duree_s and duree_s > 0 else (total / cadence if total else 0.0)
    if not total or duree <= 0:
        return [(0.0, GRACE_PHRASE_S)], []
    grace: list[tuple[float, float]] = []
    garde: list[tuple[float, float]] = []
    for m in _PHRASE.finditer(t):
        if not m.group(0).strip():
            continue
        debut, fin = m.start() / total * duree, m.end() / total * duree
        grace.append((debut, debut + GRACE_PHRASE_S))
        n = _NOM_PLAN.search(m.group(0))
        if n:
            garde.append(((m.start() + n.start()) / total * duree, fin + GARDE_NOM_PLAN_S))
    return grace or [(0.0, GRACE_PHRASE_S)], garde
