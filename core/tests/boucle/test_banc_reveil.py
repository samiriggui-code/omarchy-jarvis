"""Le banc du mot de réveil (boucle/banc_reveil.py), sur un petit banc fabriqué et un modèle simulé.

Le vrai modèle (openWakeWord) n'est pas chargé : le scoreur simulé rend un score fort là où la prise contient un
« mot » (un son fort), faible ailleurs. On vérifie la lecture du banc, les détections, les faux réveils par heure,
la prise coupée sautée et le seuil proposé.
"""

from __future__ import annotations

import sys
import wave
from pathlib import Path

import numpy as np

CORE = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(CORE))

from jarvis_core.boucle import banc_reveil as B  # noqa: E402


def _wav(chemin: Path, audio: np.ndarray) -> None:
    chemin.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(chemin), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(B.TAUX)
        w.writeframes(audio.astype(np.int16).tobytes())


def _prise(fort: int, secondes: float = 3.0, mots: tuple[float, ...] = (1.0,)) -> np.ndarray:
    audio = np.zeros(int(secondes * B.TAUX), dtype=np.int16)
    for t in mots:
        i = int(t * B.TAUX)
        audio[i : i + B.TRAME * 3] = fort
    return audio


def scoreur(audio: np.ndarray) -> np.ndarray:
    """Score = niveau de la trame / 10 000 (un « mot » à 6 000 → 0,6)."""
    trames = range(0, len(audio) - B.TRAME + 1, B.TRAME)
    return np.array([np.abs(audio[i : i + B.TRAME].astype(np.int32)).max() / 10000 for i in trames], dtype=np.float32)


def test_le_banc_rend_detections_faux_reveils_et_seuil(tmp_path: Path) -> None:
    banc = tmp_path / "banc"
    for n, fort in enumerate((9500, 8500, 7500, 6500, 5500, 4500, 3500, 2500, 9000, 8000), 1):
        _wav(banc / "reveil" / "hey-jarvis" / "calme" / "aec" / f"{n:03d}.wav", _prise(fort))
    _wav(banc / "reveil" / "jarvis" / "calme" / "brut" / "001.wav", _prise(2000))
    (banc / "reveil" / "jarvis" / "calme" / "brut" / "002.wav").write_bytes(b"RIFF")  # prise coupée
    # 36 s de « bruit » avec trois pics à 0,45 dont deux à moins de 2 s : deux faux réveils au seuil 0,4
    _wav(banc / "bruit" / "tele" / "aec" / "001.wav", _prise(4500, 36.0, (5.0, 6.0, 20.0)))

    r = B.evaluer(banc, scoreur)
    hey = r["reveil"]["hey-jarvis/calme/aec"]
    assert hey["prises"] == 10 and hey["detectes"]["0.3"] == 0.9 and hey["detectes"]["0.9"] == 0.2
    assert r["reveil"]["jarvis/calme/brut"]["prises"] == 1
    assert r["illisibles"] == ["reveil/jarvis/calme/brut/002.wav"]
    faux = r["bruit"]["tele/aec"]
    assert faux["heures"] == 0.01 and faux["faux_reveils_par_heure"]["0.4"] == 200.0
    assert faux["faux_reveils_par_heure"]["0.5"] == 0.0
    # 90 % des « hey jarvis » détectés au plus haut : 0,3 ; faux réveils à ce seuil donnés pour la source aec
    assert r["seuil_propose"] == {
        "seuil": 0.3,
        "detection_visee": B.DETECTION_VISEE,
        "faux_reveils_par_heure": {"tele/aec": 200.0},
    }


def test_sans_seuil_suffisant_le_banc_le_dit(tmp_path: Path) -> None:
    banc = tmp_path / "banc"
    for n, fort in enumerate((9500, 900, 800, 700), 1):
        _wav(banc / "reveil" / "hey-jarvis" / "calme" / "aec" / f"{n:03d}.wav", _prise(fort))
    r = B.evaluer(banc, scoreur)
    assert r["seuil_propose"]["seuil"] is None and r["bruit"] == {}


def test_la_commande_refuse_un_banc_vide(tmp_path: Path) -> None:
    assert B.main(["--banc", str(tmp_path)]) == 2
