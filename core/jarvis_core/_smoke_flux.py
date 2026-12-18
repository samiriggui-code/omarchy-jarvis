"""Voix en flux continu (12/10) : lecteur qui joue pendant que le son arrive, niveau pour l'orbe, pause / reprise /
arrêt net (barge-in), WAV complet rendu à la fin. Sans réseau ni son : flux simulé, lecteur = « cat » vers /dev/null.

    cd core && .venv/bin/python -m jarvis_core._smoke_flux
"""
from __future__ import annotations

import asyncio
import io
import math
import struct
import wave

from jarvis_core.boucle import synthese_flux as F

FAILS: list[str] = []
MUET = ("sh", "-c", "cat > /dev/null")


def check(label: str, ok: bool, detail: str = "") -> None:
    print(("  OK  " if ok else "  ÉCHEC ") + label + (f" ({detail})" if detail and not ok else ""))
    if not ok:
        FAILS.append(label)


def sinus(n: int, amp: int = 12000) -> bytes:
    return b"".join(struct.pack("<h", int(amp * math.sin(i / 8))) for i in range(n))


async def flux_simule(n: int, delai: float = 0.01):
    for _ in range(n):
        await asyncio.sleep(delai)
        yield sinus(F.MORCEAU // 2)


def main() -> int:
    niveaux: list[float] = []
    lec = F.LecteurFlux(niveaux.append, commande=MUET)
    wav = asyncio.run(lec.jouer(flux_simule(10)))
    with wave.open(io.BytesIO(wav)) as w:
        duree = w.getnframes() / w.getframerate()
    check("tout le flux reçu est rendu en WAV (24 kHz mono)", abs(duree - 1.0) < 0.01, f"{duree} s")
    check("le premier son part dès le premier morceau", lec.premier_son_s is not None and lec.premier_son_s < 0.2, str(lec.premier_son_s))
    check("l'orbe reçoit un niveau (et 0 à la fin)", any(v > 0.1 for v in niveaux) and niveaux[-1] == 0.0)

    async def coupe():
        l2 = F.LecteurFlux(commande=MUET)
        tache = asyncio.ensure_future(l2.jouer(flux_simule(50, 0.02)))
        await asyncio.sleep(0.15)
        l2.pause()
        p = l2.en_pause
        l2.reprendre()
        await asyncio.sleep(0.1)
        l2.arreter()
        w = await asyncio.wait_for(tache, 3)
        return p, l2.en_pause, len(w)

    p, encore, taille = asyncio.run(coupe())
    check("barge-in : pause puis reprise", p is True and encore is False)
    check("arrêt net : le reste du flux est abandonné (pas d'attente de la fin)", taille < 50 * F.MORCEAU, str(taille))
    check("niveau d'un silence = 0, d'un son fort > 0,5", F.niveau(b"\x00\x00" * 100) == 0.0 and F.niveau(sinus(2000, 30000)) > 0.5)
    # Le gestionnaire de voix rend un événement « flux » (rien n'est généré d'avance), avec les MÊMES règles que l'appel
    # entier : « Friday » à l'anglaise, français imposé, modèle configuré.
    import os

    from jarvis_core.connexions.elevenlabs.client import ElevenLabsLive
    from jarvis_core.voice.manager import flux_actif

    os.environ.pop("JARVIS_TTS_FLUX", None)
    check("flux actif par défaut, JARVIS_TTS_FLUX=0 pour revenir à l'appel entier", flux_actif() is True)
    os.environ["JARVIS_TTS_FLUX"] = "0"
    check("…et désactivable", flux_actif() is False)
    os.environ.pop("JARVIS_TTS_FLUX", None)
    v = ElevenLabsLive()
    v.model_id = "eleven_v4_turbo"
    f = v.params_flux("Bonjour, je suis Friday.", "voix-test")
    check("paramètres du flux : texte adapté, voix, modèle v4 Turbo, français imposé",
          f["texte"].endswith("Fraïdé.") and f["voix"] == "voix-test" and f["modele"] == "eleven_v4_turbo" and f["langue"] == "fr", str(f))
    check("aucune clé dans l'événement envoyé au reste de Jarvis", not any("key" in k or "cle" == k for k in f))
    print("tout est vert" if not FAILS else f"{len(FAILS)} échec(s)")
    return 1 if FAILS else 0


if __name__ == "__main__":
    raise SystemExit(main())
