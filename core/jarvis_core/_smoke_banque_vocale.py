"""Banque vocale : les règles des répliques (§2.4 de la passation du 2/11, reprises de Cindy jarvisCuePlayer.ts).

Par les vrais points d'entrée : `brain.voix.cue` (interrupteurs de famille), `brain.voix.Regles` (une à la fois,
`pause_ms`, retard, coupure par la voix principale) et `voice.cache.VoiceCache.play(eviter=…)` sur une petite banque
écrite dans un dossier temporaire (pas deux fois la même de suite). Horloge simulée : rien n'attend vraiment.

Usage (depuis core/, venv) :
  python -m jarvis_core._smoke_banque_vocale
"""
from __future__ import annotations

import json
import os
import sys
import tempfile
import wave
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


def check(label: str, cond: bool, detail: str = "") -> None:
    status = "OK" if cond else "FAIL"
    suffix = f" — {detail}" if detail else ""
    print(f"  [{status}] {label}{suffix}")
    if not cond:
        raise SystemExit(1)


class _Horloge:
    def __init__(self) -> None:
        self.t = 1000.0

    def __call__(self) -> float:
        return self.t


def _banque(dossier: Path) -> None:
    (dossier / "attente").mkdir(parents=True)
    entrees = []
    for i, texte in enumerate(("Je regarde.", "Un instant.", "Je m'en occupe.")):
        f = f"attente/{i}.wav"
        with wave.open(str(dossier / f), "wb") as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(24000)
            w.writeframes(b"\0\0" * 240)
        entrees.append({"domain": "attente", "event": "att_neutre", "text": texte, "file": f,
                        "pause_ms": 400 if i == 0 else None})
    (dossier / "manifest.json").write_text(json.dumps({"entries": entrees}), encoding="utf-8")


def main() -> None:
    from jarvis_core.brain import voix
    from jarvis_core.socle.util import ui_hook
    from jarvis_core.voice.cache import VoiceCache

    print("\n-- familles --")
    check("boot_* → démarrage", voix.famille("boot_voice") == "demarrage")
    check("att_* → attente", voix.famille("att_recherche") == "attente")
    check("le reste → système", voix.famille("mic_on") == "systeme")
    recues: list[str] = []
    ancien_hook, ancien_off = ui_hook.cue, os.environ.pop("JARVIS_REPLIQUES_OFF", None)
    ui_hook.cue = lambda event, bindings=None: recues.append(event)
    try:
        voix.cue("att_neutre")
        voix.cue("boot_voice")
        check("tout passe par défaut", recues == ["att_neutre", "boot_voice"], str(recues))
        os.environ["JARVIS_REPLIQUES_OFF"] = "attente, système"
        recues.clear()
        voix.cue("att_neutre")
        voix.cue("mic_on")
        voix.cue("boot_voice")
        check("attente et système coupées, démarrage garde la parole", recues == ["boot_voice"], str(recues))
        check("refus « famille coupée »", voix.Regles().refus("att_neutre", 0.0, voix_occupee=False) == "famille coupée")
    finally:
        ui_hook.cue = ancien_hook
        os.environ.pop("JARVIS_REPLIQUES_OFF", None)
        if ancien_off is not None:
            os.environ["JARVIS_REPLIQUES_OFF"] = ancien_off

    print("\n-- jamais par-dessus la voix principale --")
    h = _Horloge()
    r = voix.Regles(horloge=h)
    check("sautée si la voix joue", r.refus("att_neutre", r.demande(), voix_occupee=True) is not None)
    check("coupée quand la voix principale commence", r.a_couper("elevenlabs_live") and r.a_couper(None))
    check("une réplique ne coupe pas une réplique", not r.a_couper("cache"))
    check("coupure dans les 120 ms", voix.COUPURE_S <= 0.12)

    print("\n-- une à la fois, avec son pause_ms --")
    r.commence({"text": "Je regarde.", "pause_ms": 400})
    check("une seule à la fois", r.refus("att_neutre", r.demande(), voix_occupee=False) == "une autre réplique joue")
    r.finie()
    check("pause_ms respecté avant la suivante", abs(r.attente_avant() - 0.4) < 1e-9, str(r.attente_avant()))
    h.t += 0.4
    check("puis plus d'attente", r.attente_avant() == 0.0)
    r.commence({"text": "Un instant.", "pause_ms": None})
    r.finie()
    check("sans pause_ms : écart minimal", abs(r.attente_avant() - voix.ECART_MIN_S) < 1e-9)

    print("\n-- trop en retard : plus dite --")
    demande = r.demande()
    h.t += voix.RETARD_MAX_S + 0.1
    check("refusée après le délai", r.refus("att_neutre", demande, voix_occupee=False) == "trop en retard")
    check("une réplique finale n'expire pas", r.refus("att_neutre", demande, voix_occupee=False, final=True) is None)

    print("\n-- pas deux fois la même de suite (VoiceCache.play) --")
    with tempfile.TemporaryDirectory() as d:
        os.environ["JARVIS_VOICE_CACHE"] = "essai"
        import jarvis_core.voice.cache as C

        ancienne_racine = C.CACHE_ROOT
        C.CACHE_ROOT = Path(d)
        try:
            _banque(Path(d) / "essai")
            cache = VoiceCache()
            r2 = voix.Regles(horloge=_Horloge())
            dites = []
            for _ in range(30):
                ev = cache.play("att_neutre", user_role="admin", eviter=r2.a_eviter())
                r2.commence(ev)
                r2.finie()
                dites.append(ev["text"])
            check("banque chargée", cache.available and len(cache.entries) == 3)
            check("jamais deux fois de suite", all(a != b for a, b in zip(dites, dites[1:])), str(dites[:8]))
            check("les trois variantes servent", len(set(dites)) == 3)
            check("pause_ms transmis par la banque", any(cache.play("att_neutre")["pause_ms"] == 400 for _ in range(40)))
        finally:
            C.CACHE_ROOT = ancienne_racine
            os.environ.pop("JARVIS_VOICE_CACHE", None)
    print("\n_smoke_banque_vocale : OK")


if __name__ == "__main__":
    main()
