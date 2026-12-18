"""Cohérence voix ↔ verrous (11/10) : le verrou enfant suit la voix reconnue, un enfant ne se déclare pas adulte,
voix et visage s'enregistrent ensemble, une voix ne se refait que devant la caméra avec le bon visage, l'accord est demandé, Friday seulement sur un appel.

    cd core && .venv/bin/python -m jarvis_core._smoke_voix_coherence
"""
from __future__ import annotations

import asyncio
import json
import os
import tempfile

os.environ["JARVIS_SPEAKER_ID"] = "1"
os.environ["JARVIS_SPEAKER_DIR"] = tempfile.mkdtemp()          # jamais les vrais profils

import numpy as np  # noqa: E402

from jarvis_core.modules.famille.personas import personas  # noqa: E402
from jarvis_core.socle.util import _proc
from jarvis_core.socle.securite import owner_gate  # noqa: E402
from jarvis_core.modules.corps.vision import camera_tools  # noqa: E402
from jarvis_core.modules.famille.personas import persona_tools  # noqa: E402
from jarvis_core.desktop import fastpath  # noqa: E402
from jarvis_core.voice import speaker_id as S  # noqa: E402

FAILS: list[str] = []


def check(label: str, ok: bool, detail: str = "") -> None:
    print(("  OK  " if ok else "  ÉCHEC ") + label + (f" ({detail})" if detail and not ok else ""))
    if not ok:
        FAILS.append(label)


def text_of(res: dict) -> str:
    return res["content"][0]["text"]


def main() -> int:
    real_active = personas.active_speaker
    try:
        # 1) le verrou enfant suit la voix reconnue
        S.set_last(S.Verdict("connu", "Léa", 0.8, adult=False))
        personas.active_speaker = lambda: None                      # le modèle a déclaré « c'est papa »
        check("voix d'enfant reconnue → verrou, même si le locuteur déclaré est le propriétaire", _proc._child())
        S.set_last(S.Verdict("connu", "Samir", 0.8, owner=True, adult=True))
        personas.active_speaker = lambda: {"age": 8}                # locuteur collé d'avant
        check("voix du propriétaire reconnue → pas de verrou, même si un enfant était déclaré", not _proc._child())
        S.set_last(S.Verdict("inconnu"))
        check("voix incertaine → on retombe sur le locuteur déclaré (enfant)", _proc._child())
        personas.active_speaker = lambda: None

        # 2) un enfant ne se déclare pas adulte
        S.set_last(S.Verdict("connu", "Léa", 0.8, adult=False))
        res = asyncio.run(persona_tools.people.handler({"action": "speaking"}))
        check("enfant → « c'est de nouveau papa » refusé", res.get("is_error") is True, text_of(res))
        res = asyncio.run(persona_tools.people.handler({"action": "upsert", "name": "Léa", "age": 30}))
        check("enfant → changer un âge refusé", res.get("is_error") is True, text_of(res))

        # 3) une voix se refait seulement devant la caméra, avec le bon visage
        real_prof, real_seen = camera_tools._profiles, camera_tools._seen_face
        S.set_last(S.Verdict("connu", "Samir", 0.8, owner=True, adult=True))
        try:
            camera_tools._profiles = lambda: []
            res = asyncio.run(camera_tools.voice_enroll.handler({"name": "Paul"}))
            check("voix sans visage enregistré → face_enroll (visage + voix)", "face_enroll" in text_of(res), text_of(res))

            camera_tools._profiles = lambda: ["Samir", "Léa"]

            async def sees_ines() -> dict:
                return {"ev": {"type": "FACE_SUCCESS", "username": "Léa", "face_found": True}}

            camera_tools._seen_face = sees_ines
            res = asyncio.run(camera_tools.voice_enroll.handler({"name": "Samir"}))
            check("refaire la voix de Samir alors que la caméra voit Léa → refusé, rien n'est capté",
                  S.TAP is None and "Léa" in text_of(res) and "caméra" in text_of(res), text_of(res))
            async def voit_samir() -> dict:
                return {"ev": {"type": "FACE_SUCCESS", "username": "Samir", "face_found": True}}

            camera_tools._seen_face = voit_samir
            owner_gate.reset()
            res = asyncio.run(camera_tools.voice_enroll.handler({"name": "Samir"}))
            check("bon visage : l'accord du propriétaire est demandé avant de capter la voix",
                  S.TAP is None and "RIEN N'EST FAIT" in text_of(res), text_of(res))
            camera_tools._seen_face = sees_ines
            res = asyncio.run(camera_tools.face_enroll.handler({"name": "Samir"}))
            check("réenregistrer le visage de Samir alors que la caméra voit Léa → refusé",
                  "déjà un visage" in text_of(res), text_of(res))

            # 4) une nouvelle personne : l'accord du propriétaire d'abord, avant caméra et micro
            owner_gate.reset()
            res = asyncio.run(camera_tools.face_enroll.handler({"name": "Paul"}))
            low = text_of(res).lower()
            check("enregistrer quelqu'un de nouveau → accord demandé d'abord", ("oui" in low or "accord" in low) and S.TAP is None,
                  text_of(res))
        finally:
            camera_tools._profiles, camera_tools._seen_face = real_prof, real_seen
    finally:
        personas.active_speaker = real_active

    # 5) Friday : un appel, pas une mention
    def calls(t: str) -> bool:
        return bool(fastpath._FRIDAY.search(t) and (len(t.split()) <= 4 or fastpath._FRIDAY_CALL.search(t)))

    check("« hey friday » → Friday", calls("hey friday"))
    check("« appelle friday » → Friday", calls("appelle friday"))
    check("« frida », « fredy » → rien", not calls("frida") and not calls("fredy est la"))
    check("Friday seulement nommé dans une phrase → rien",
          not calls("eh jarvis on avait mis friday ton clone en anglais ou est ce qu il est"))

    print("tout est vert" if not FAILS else f"{len(FAILS)} échec(s) : {json.dumps(FAILS, ensure_ascii=False)}")
    return 1 if FAILS else 0


if __name__ == "__main__":
    raise SystemExit(main())
