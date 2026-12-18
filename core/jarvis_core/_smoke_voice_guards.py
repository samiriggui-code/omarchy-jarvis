"""Smoke test — garde-fous de la voix (étape 1 : bugs du brief), sans micro, sans réseau.

  M1 : un réveil à vide pendant le brief ne le laisse plus muet (l'étape coupée est rejouée) ;
  M3 : sourd au mot de réveil juste après une phrase où il a dit son propre nom ;
  M4 : pendant le brief, « Jarvis, c'est quoi ça ? » est une demande, « tu as vu mes clés ? » non.

Le fichier d'état du brief est détourné vers un dossier temporaire : l'état réel n'est jamais touché.

    python -m jarvis_core._smoke_voice_guards
"""
from __future__ import annotations

import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from jarvis_core.modules.corps.soi import presentation  # noqa: E402
from jarvis_core.boucle.gardes import NameDeaf, addressed_to_brief, says_name  # noqa: E402


def ok(msg: str) -> None:
    print(f"  ✓ {msg}")


def main() -> None:
    presentation.TOUR_STATE = Path(tempfile.mkdtemp()) / "brief-visite.json"      # jamais l'état réel

    # ── M3 : surdité après son propre nom ─────────────────────────────────────
    assert says_name("Moi, c'est Jarvis.") and says_name("Hi, I'm Friday") and not says_name("Il fait beau.")
    d = NameDeaf(1.5)
    assert not d.deaf(10.0)
    d.spoke(said_name=False, now=10.0)
    assert not d.deaf(10.1), "phrase sans son nom : jamais sourd"
    d.spoke(said_name=True, now=20.0)
    assert d.deaf(20.5) and d.deaf(21.4), "sourd juste après avoir dit son nom"
    assert not d.deaf(21.6), "il réécoute ensuite"
    assert not NameDeaf(0).deaf(0.0) and not (lambda x: (x.spoke(True, 5.0), x.deaf(5.1))[1])(NameDeaf(0)), "0 = désactivé"
    ok("M3 : sourd 1,5 s après avoir dit son nom, jamais sinon, 0 = désactivé")

    # ── M4 : phrases adressées pendant la fenêtre de suite du brief ─────────────
    for t in ("jarvis, c'est quoi ca", "demande a jarvis", "djarvis stop", "dis friday", "le brief", "ce projet"):
        assert addressed_to_brief(t), t
    for t in ("tu as vu mes cles", "passe moi le sel", "il est tard"):
        assert not addressed_to_brief(t), t
    ok("M4 : « Jarvis, … » est une demande, une conversation dans la pièce non")

    # ── M1 : le brief ne reste plus muet ──────────────────────────────────────
    presentation.tour_start()
    nxt = presentation.tour_next()
    assert nxt, "une étape est lancée"
    started = presentation._tour["next"]
    assert not presentation._tour["step_done"], "étape en cours, pas finie"
    assert presentation.tour_running()
    # le réveil a coupé l'étape ; capture vide → _tour_rescue = pause + reprise
    presentation.tour_pause()
    presentation.tour_resume()
    assert presentation.tour_running(), "le brief est de nouveau en marche"
    assert presentation._tour["next"] == started - 1, "l'étape coupée est REJOUÉE"
    # étape finie normalement : une reprise ne rejoue rien
    presentation.tour_next()
    presentation.step_finished()
    before = presentation._tour["next"]
    presentation.tour_pause()
    presentation.tour_resume()
    assert presentation._tour["next"] == before, "étape finie : on enchaîne, sans rejouer"
    ok("M1 : étape coupée → rejouée ; étape finie → on enchaîne")

    print("tout est vert")


if __name__ == "__main__":
    main()
