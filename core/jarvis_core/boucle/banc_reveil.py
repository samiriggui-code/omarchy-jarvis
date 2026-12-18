"""Banc du mot de réveil, hors ligne (porté de gsms-octop voix-pc/evaluer.py, palier 0 du diagnostic du 16/11).

Rejoue des prises enregistrées dans le modèle openWakeWord de la voix classique (« hey_jarvis », ONNX, le même que
desktop/agent.py) et rend, pour chaque seuil :
  - la part des mots de réveil détectés (score maximal de la prise ≥ seuil), par phrase, condition et source ;
  - les faux réveils par heure de bruit (détections à plus de 2 s d'écart), s'il y a des prises de bruit.

Le banc (lecture seule, jamais copié dans le dépôt) a la forme de voix-pc/banc.py :
    <banc>/reveil/<phrase>/<condition>/<source>/*.wav      ex. reveil/hey-jarvis/calme/aec/001.wav
    <banc>/bruit/<condition>/<source>/*.wav                ex. bruit/tele/brut/001.wav
WAV 16 kHz mono 16 bits ; source « aec » (jarvis_aec_source) ou « brut » (micro sans traitement).

    cd core && .venv/bin/python -m jarvis_core.boucle.banc_reveil \\
        [--modele hey_jarvis] [--sortie ../docs/mesures/reveil-….json]

Aucun micro, aucune enceinte, aucun réseau : des fichiers seulement.
"""

from __future__ import annotations

import argparse
import json
import sys
import wave
from collections.abc import Callable, Iterable
from pathlib import Path
from typing import Any

import numpy as np

SEUILS = (0.1, 0.15, 0.2, 0.3, 0.4, 0.5, 0.6, 0.7, 0.8, 0.9)
TAUX = 16000
TRAME = 1280  # 80 ms, comme openWakeWord (et BLOCK de desktop/agent.py)
REFRACTAIRE_S = 2.0  # deux détections à moins de 2 s comptent pour une
SOURCES = ("aec", "brut")
# Le seuil proposé : celui qui garde au moins cette part de détections, le plus haut possible (moins de faux réveils).
DETECTION_VISEE = 0.9

Scoreur = Callable[[np.ndarray], np.ndarray]


def banc_par_defaut() -> Path:
    """Le banc hors dépôt de la machine (--banc pour un autre ; rempli par `jarvis banc`)."""
    return Path.home() / ".local/share/jarvis/banc-voix"


def lire(chemin: Path) -> np.ndarray:
    with wave.open(str(chemin), "rb") as w:
        if w.getframerate() != TAUX or w.getnchannels() != 1 or w.getsampwidth() != 2:
            raise ValueError(f"{chemin} : il faut du WAV 16 kHz mono 16 bits")
        return np.frombuffer(w.readframes(w.getnframes()), dtype=np.int16)


def scoreur_openwakeword(modele: str = "hey_jarvis") -> Scoreur:
    """Le score du mot de réveil à chaque trame de 80 ms, par openWakeWord (modèle intégré ou chemin d'un .onnx)."""
    from jarvis_core.modules.corps.son import oww_leger  # openWakeWord sans scikit-learn, comme la voix classique

    oww_leger.preparer()
    from openwakeword.model import Model

    m = Model(wakeword_models=[modele], inference_framework="onnx")
    nom = next(iter(m.models))

    def scorer(audio: np.ndarray) -> np.ndarray:
        m.reset()
        sortie = [m.predict(audio[i : i + TRAME])[nom] for i in range(0, len(audio) - TRAME + 1, TRAME)]
        return np.array(sortie, dtype=np.float32)

    return scorer


def detections(scores: np.ndarray, seuil: float) -> int:
    n, derniere, pas = 0, -1e9, TRAME / TAUX
    for i, v in enumerate(scores):
        t = i * pas
        if v >= seuil and t - derniere >= REFRACTAIRE_S:
            n += 1
            derniere = t
    return n


def _groupes(racine: Path, profondeur: int) -> Iterable[tuple[str, list[Path]]]:
    """(clé « a/b/source », fichiers) pour chaque dossier de prises sous `racine`."""
    if not racine.is_dir():
        return
    motif = "/".join(["*"] * profondeur)
    for dossier in sorted(racine.glob(motif)):
        for source in SOURCES:
            fichiers = sorted((dossier / source).glob("*.wav"))
            if fichiers:
                yield f"{dossier.relative_to(racine).as_posix()}/{source}", fichiers


def _lisibles(fichiers: list[Path], illisibles: list[str], banc: Path) -> Iterable[np.ndarray]:
    """L'audio de chaque prise ; une prise coupée (enregistrement interrompu) ou au mauvais format est notée, sautée."""
    for f in fichiers:
        try:
            yield lire(f)
        except (OSError, ValueError, EOFError, wave.Error):
            illisibles.append(f.relative_to(banc).as_posix())


def evaluer(banc: Path, scorer: Scoreur, seuils: tuple[float, ...] = SEUILS) -> dict[str, Any]:
    illisibles: list[str] = []
    resultat: dict[str, Any] = {"seuils": list(seuils), "reveil": {}, "bruit": {}, "illisibles": illisibles}
    for cle, fichiers in _groupes(banc / "reveil", 2):
        maxi = np.array([scorer(audio).max(initial=0.0) for audio in _lisibles(fichiers, illisibles, banc)])
        if not len(maxi):
            continue
        resultat["reveil"][cle] = {
            "prises": len(maxi),
            "score_median": round(float(np.median(maxi)), 3),
            "score_max": round(float(maxi.max()), 3),
            "detectes": {str(s): round(float((maxi >= s).mean()), 3) for s in seuils},
        }
    for cle, fichiers in _groupes(banc / "bruit", 1):
        heures, compte = 0.0, dict.fromkeys(seuils, 0)
        for audio in _lisibles(fichiers, illisibles, banc):
            heures += len(audio) / TAUX / 3600
            sc = scorer(audio)
            for s in seuils:
                compte[s] += detections(sc, s)
        resultat["bruit"][cle] = {
            "heures": round(heures, 3),
            "faux_reveils_par_heure": {str(s): round(compte[s] / heures, 2) if heures else None for s in seuils},
        }
    resultat["seuil_propose"] = proposer(resultat)
    return resultat


def proposer(resultat: dict[str, Any], visee: float = DETECTION_VISEE) -> dict[str, Any]:
    """Le seuil le plus haut qui détecte encore `visee` des prises « hey-jarvis » de la source « aec » (ce qu'entend
    Jarvis) ; None si aucun n'y arrive. Les faux réveils par heure à ce seuil, s'il y a du bruit enregistré."""
    lignes = [v for k, v in resultat["reveil"].items() if k.startswith("hey-jarvis/") and k.endswith("/aec")]
    if not lignes:
        return {"seuil": None, "raison": "aucune prise « hey-jarvis » sur la source aec"}
    prises = sum(v["prises"] for v in lignes)
    bons = [
        s
        for s in resultat["seuils"]
        if sum(v["detectes"][str(s)] * v["prises"] for v in lignes) / prises >= visee - 1e-9
    ]
    if not bons:
        return {"seuil": None, "raison": f"aucun seuil ne détecte {visee:.0%} des prises"}
    seuil = max(bons)
    faux = {k: v["faux_reveils_par_heure"][str(seuil)] for k, v in resultat["bruit"].items() if k.endswith("/aec")}
    return {"seuil": seuil, "detection_visee": visee, "faux_reveils_par_heure": faux or None}


def main(argv: list[str]) -> int:
    p = argparse.ArgumentParser(prog="banc_reveil", description=__doc__.split("\n", 1)[0])
    p.add_argument("--banc", type=Path, default=banc_par_defaut(), help="dossier du banc (lecture seule)")
    p.add_argument("--modele", default="hey_jarvis", help="modèle openWakeWord intégré ou chemin d'un .onnx")
    p.add_argument("--sortie", type=Path, default=None, help="écrire aussi le résultat (JSON) dans ce fichier")
    a = p.parse_args(argv)
    if not (a.banc / "reveil").is_dir() and not (a.banc / "bruit").is_dir():
        print(f"Banc introuvable ou vide : {a.banc} (reveil/ ou bruit/ attendus)", file=sys.stderr)
        return 2
    resultat = {"modele": a.modele, "banc": str(a.banc), **evaluer(a.banc, scoreur_openwakeword(a.modele))}
    texte = json.dumps(resultat, ensure_ascii=False, indent=1)
    print(texte)
    if a.sortie is not None:
        a.sortie.parent.mkdir(parents=True, exist_ok=True)
        a.sortie.write_text(texte + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
