"""La forme de la bouche, lue dans le son lui-même (22/12) : pas de texte, pas de modèle, donc juste dans toutes les langues et avec toutes les voix.

Quatre nombres de 0 à 1, pour un trentième de seconde de voix :
  ouvert   la mâchoire descend (« a », « è »)          rond   les lèvres s'avancent (« o », « ou », « u »)
  large    les lèvres s'étirent (« i », « é »)          dents  l'air siffle entre les dents (« s », « ch », « f »)
Les voyelles se distinguent par la place de leurs deux premières résonances ; les sifflantes, par ce qui est au-dessus de 4 kHz.
"""
from __future__ import annotations

import numpy as np

_FENETRE = 1024


def forme(x: np.ndarray, taux: int, fort: float) -> tuple[float, float, float, float]:
    """`x` : l'instant à lire (échantillons −1..1) ; `fort` : le niveau d'une voix forte, pour se régler sur chacune."""
    if len(x) < 64:
        return 0.0, 0.0, 0.0, 0.0
    niveau = float(np.sqrt(np.mean(x * x)))
    if niveau < 0.06 * fort or niveau < 1e-4:
        return 0.0, 0.0, 0.0, 0.0
    y = x[-_FENETRE:] if len(x) > _FENETRE else x
    s = np.abs(np.fft.rfft(y * np.hanning(len(y)), 2048)) ** 2
    f = np.fft.rfftfreq(2048, 1 / taux)

    def e(a: float, b: float) -> float:
        return float(s[(f >= a) & (f < b)].sum()) + 1e-12

    grave, milieu, haut, souffle = e(180, 480), e(480, 1150), e(1500, 3400), e(4200, min(9000, taux / 2))
    voix = grave + milieu + haut
    dents = min(1.0, max(0.0, (souffle / (voix + souffle) - 0.12) * 2.6))
    ouv, clair = milieu / (grave + milieu), haut / (milieu * 0.35 + haut + grave * 0.12)
    force = min(1.0, (niveau / fort) ** 0.7)
    ouvert = force * (0.32 + 0.95 * ouv) * (1 - 0.72 * dents)
    large = force * min(1.0, max(0.0, clair - 0.22) * 1.7) * (1 - 0.5 * ouv)
    rond = force * min(1.0, max(0.0, 0.42 - clair) * 2.6) * (1 - dents)
    return tuple(round(min(1.0, max(0.0, v)), 3) for v in (ouvert, rond, large, dents))   # type: ignore[return-value]


def suivre(pcm: np.ndarray, taux: int, fps: int = 30) -> list[tuple[float, float, float, float]]:
    """Toute une phrase, image par image."""
    x = pcm.astype(np.float32) / (32768 if pcm.dtype.kind == "i" else 1)
    pas = taux // fps
    rms = [float(np.sqrt(np.mean(x[i:i + pas] ** 2))) for i in range(0, max(1, len(x) - pas), pas)]
    fort = float(np.percentile([r for r in rms if r > 1e-3] or [0.1], 92))
    return [forme(x[max(0, i - pas // 2):i + pas], taux, fort) for i in range(0, len(x), pas)]


__all__ = ["forme", "suivre"]
