"""Côté voix : le réveil par son nom (« Jarvis », « Friday », « Hey Jarvis », « Ok Jarvis »…), sans raccourci ni clic.

Vosk (petit modèle français) transcrit le micro sur ce PC tant que Jarvis dort : rien ne sort de la machine avant qu'il
ait entendu son nom. Choisi le 13/12 contre openWakeWord (« hey_jarvis », modèle anglais), qui ratait presque tous les
« Jarvis » dits à la française. Vocabulaire entier, et pas une grammaire réduite à « jarvis » : celle-ci prenait
« j'arrive » pour son nom.

JARVIS_WAKE=0 coupe le réveil ; JARVIS_VOSK_MODELE change le dossier du modèle.
"""

from __future__ import annotations

import json
import logging
import os
from pathlib import Path
from typing import Any

logger = logging.getLogger("jarvis.boucle.pipecat")
TAUX = 16000
BLOC = 1280 * 2  # 80 ms de PCM 16 bits
MODELE = Path.home() / ".local/share/jarvis/models/vosk-model-small-fr-0.22"
CONFIRMATIONS = 2  # blocs de suite où le nom est là : une hypothèse passagère ne réveille pas


class MotDeReveil:
    def __init__(self, reconnaisseur: Any) -> None:
        self.rec = reconnaisseur
        self._reste = b""
        self._vus = 0
        self.quasi = 0  # son nom entrevu puis perdu avant confirmation (compteur, relevé chaque minute)

    def entendre(self, pcm: bytes) -> bool:
        """Vrai dès que son nom est entendu dans le flux (PCM 16 bits mono, 16 kHz)."""
        self._reste += pcm
        while len(self._reste) >= BLOC:
            bloc, self._reste = self._reste[:BLOC], self._reste[BLOC:]
            fini = self.rec.AcceptWaveform(bloc)
            texte = json.loads(self.rec.Result() if fini else self.rec.PartialResult())
            mots = (texte.get("text") or texte.get("partial") or "").lower().split()
            present = any(m in mots for m in ("jarvis", "friday", "frayday", "fraiday"))
            if self._vus and not present:
                self.quasi += 1  # entrevu, pas confirmé : un « Jarvis » raté ou une fausse alerte écartée
            self._vus = self._vus + 1 if present else 0
            if present and (fini or self._vus >= CONFIRMATIONS):
                self.raz()
                return True
        return False

    def raz(self) -> None:
        self._reste, self._vus = b"", 0
        self.rec.Reset()


def charger() -> MotDeReveil | None:
    """Le détecteur, ou None s'il est coupé ou absent (le raccourci et l'orbe marchent toujours)."""
    if os.environ.get("JARVIS_WAKE", "1").strip() == "0":
        return None
    dossier = Path(os.environ.get("JARVIS_VOSK_MODELE") or MODELE)
    try:
        from vosk import KaldiRecognizer, Model, SetLogLevel

        SetLogLevel(-1)
        reveil = MotDeReveil(KaldiRecognizer(Model(str(dossier)), TAUX))
    except Exception as exc:  # noqa: BLE001 — modèle absent ou illisible : la voix doit démarrer quand même
        logger.warning("voix pipecat · réveil par son nom indisponible (%s)", exc)
        return None
    logger.info("voix pipecat · réveil par son nom actif")
    return reveil
