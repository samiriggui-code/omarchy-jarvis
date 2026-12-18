"""DesktopCore (13/10) : le Jarvis de bureau sans l'ancien Orchestrator, et JARVIS_LEGACY_CORE=1 pour le remettre.

Sans réseau ni micro : le cerveau, la transcription, le fastpath et l'ingest du Pi sont simulés.

    cd core && .venv/bin/python -m jarvis_core._smoke_desktop_core
"""
from __future__ import annotations

import asyncio
import json
import os
import sys
import tempfile

# Le registre des satellites que le DesktopCore garde sur disque : jamais celui de la maison pendant un test.
os.environ["JARVIS_SATELLITES_FICHIER"] = os.path.join(tempfile.mkdtemp(), "satellites.json")

FAILS: list[str] = []


def check(label: str, ok: bool, detail: str = "") -> None:
    print(("  OK  " if ok else "  ÉCHEC ") + label + (f" ({detail})" if detail and not ok else ""))
    if not ok:
        FAILS.append(label)


class Sink:
    """Le « sink » du DesktopAgent : il reçoit ce qu'un client HUD recevait."""

    def __init__(self) -> None:
        self.msgs: list[dict] = []

    async def send(self, text: str) -> None:
        self.msgs.append(json.loads(text))


def _env(**kv: str) -> None:
    for k, v in kv.items():
        if v is None:
            os.environ.pop(k, None)
        else:
            os.environ[k] = v


async def _scenarios() -> None:
    from jarvis_core import desktop_core

    print("1. Quand le DesktopCore remplace l'Orchestrator")
    _env(JARVIS_DESKTOP="1", JARVIS_BRAIN="agent", JARVIS_AGENT_ONLY="1", JARVIS_LEGACY_CORE=None)
    check("poste bureau + cerveau agent seul → DesktopCore", desktop_core.possible())
    _env(JARVIS_LEGACY_CORE="1")
    check("JARVIS_LEGACY_CORE=1 → ancien Orchestrator", not desktop_core.possible())
    _env(JARVIS_LEGACY_CORE=None, JARVIS_AGENT_ONLY="0")
    check("intents de l'ancien HUD demandés (JARVIS_AGENT_ONLY=0) → ancien Orchestrator", not desktop_core.possible())
    _env(JARVIS_AGENT_ONLY="1", JARVIS_DESKTOP=None)
    check("pas de poste bureau → ancien Orchestrator", not desktop_core.possible())
    _env(JARVIS_DESKTOP="1")

    print("2. Ce que le DesktopAgent utilise")
    core = desktop_core.DesktopCore()
    core.voice = None                       # pas de voicebox : speak rend un tts_fallback, sans réseau
    core.tts_live = None
    for nom in ("speak", "handle_user_chat", "is_echo_of_recent_speech", "clients", "voice", "voice_cache"):
        check(f"core.{nom}", hasattr(core, nom))
    check("le chat passe par la Policy Engine", core.policy is not None)
    check("aucun module de l'Orchestrator chargé", "jarvis_core.orchestrator" not in sys.modules
          and "jarvis_core.orchestrator_lifecycle" not in sys.modules)

    print("3. Une phrase du bureau va au cerveau et revient au DesktopAgent")
    vu: dict = {}

    async def faux_cerveau(prompt, *, call_mode=None, personality=None):
        vu["prompt"] = prompt
        return {"speech": "Il fait beau, monsieur.", "component": "ResultPanel", "props": {}}

    core.providers.complete_structured = faux_cerveau
    sink = Sink()
    core.clients.add(sink)
    await core.handle_user_chat(sink, "quel temps fait-il ?")
    types = [m.get("type") or m.get("command") for m in sink.msgs]
    check("la phrase arrive au cerveau", "L'utilisateur dit : quel temps fait-il ?" in vu.get("prompt", ""), vu.get("prompt", "")[:80])
    check("orbe « thinking » puis « speaking »", "set_orb_state" in types
          and [m.get("state") for m in sink.msgs if m.get("command") == "set_orb_state"][:2] == ["thinking", "speaking"])
    check("chat_reply avec la réponse", any(m.get("type") == "chat_reply" and m.get("text") == "Il fait beau, monsieur." for m in sink.msgs))
    check("puis l'évènement de voix", any(m.get("type") in ("tts_audio", "tts_fallback", "tts_skipped") for m in sink.msgs), str(types))
    check("réponse sur ce PC (pas sur le Pi)", core._tts_output_device_id is None)

    print("4. La Policy Engine refuse toujours ce qu'elle refusait")
    sink.msgs.clear()
    vu.clear()
    await core.handle_user_chat(sink, "lance rm -rf / sur le serveur")
    check("refusée sans appel au cerveau", "prompt" not in vu, vu.get("prompt", "")[:60])

    print("5. La voix du Pi (satellite du salon)")
    import base64

    from jarvis_core.boucle import transcription as stt
    from jarvis_core.desktop import fastpath

    async def faux_stt(wav, language="fr"):
        return "Jarvis, quelle heure est-il ?"

    async def pas_de_fastpath(text):
        return None

    stt.transcribe = faux_stt
    fastpath.try_fast = pas_de_fastpath
    pendant: dict = {}

    async def cerveau_salon(prompt, *, call_mode=None, personality=None):
        pendant["sortie"] = core._tts_output_device_id
        return {"speech": "Il est dix-huit heures.", "component": "ResultPanel", "props": {}}

    core.providers.complete_structured = cerveau_salon
    r = await core.handle_salon_utterance({"audio_b64": base64.b64encode(b"RIFF").decode(), "device_id": "pi-salon", "woken": True})
    check("transcrit et traité", r.get("ok") and r.get("text") == "Jarvis, quelle heure est-il ?", str(r))
    check("pendant le tour, la voix sort sur le Pi", pendant.get("sortie") == "pi-salon", str(pendant))
    check("après le tour, la sortie revient sur ce PC", core._tts_output_device_id is None and not core._salon_turn)
    async def tele(wav, language="fr"):
        return "et maintenant la météo de demain"

    stt.transcribe = tele
    pendant.clear()
    r = await core.handle_salon_utterance({"audio_b64": base64.b64encode(b"RIFF").decode(), "woken": False})
    check("sans réveil ni « Jarvis » : ignoré (garde anti-télé)", r.get("ignored") is True and "sortie" not in pendant, str(r))

    print("6. L'ingest du Pi démarre avec le registre des appareils et la passerelle")
    from jarvis_core.modules.satellites.satellite_salon import salon_ingest

    lance: dict = {}

    def faux_start(loop, on_utterance, *, devices=None, gateway=None, telephone=None):
        lance.update(handler=on_utterance, devices=devices, gateway=gateway, telephone=telephone)

    salon_ingest.start_salon_ingest = faux_start
    core._start_salon_ingest()
    check("ingest lancé sur handle_salon_utterance", getattr(lance.get("handler"), "__func__", None) is desktop_core.DesktopCore.handle_salon_utterance)
    check("avec le registre des appareils", lance.get("devices") is core.devices)
    check("avec la passerelle des sessions Claude", callable(lance.get("gateway")))
    check("avec le téléphone (telephone.py)", callable(lance.get("telephone")))

    print("6 bis. Les bots Telegram et Discord démarrent avec le tour du téléphone")
    from jarvis_core import messageries

    vus: dict = {}
    vrai_demarrer = messageries.demarrer
    messageries.demarrer = lambda tour: vus.update(tour=tour)
    try:
        core._start_messageries()
    finally:
        messageries.demarrer = vrai_demarrer
    check("messageries.demarrer appelé avec un tour", callable(vus.get("tour")))
    rep = await vus["tour"]("bonjour") if callable(vus.get("tour")) else ""
    check("sans DesktopAgent : « pas encore prêt », sans lever", "pas encore prêt" in rep, rep)

    # 7. (retiré le 17/11) L'ancien Orchestrator est sorti du paquet : core/archives/ancien-monde.


def main() -> int:
    asyncio.run(_scenarios())
    print(f"\n{'ÉCHECS : ' + ', '.join(FAILS) if FAILS else 'Tout est bon.'}")
    return 1 if FAILS else 0


if __name__ == "__main__":
    raise SystemExit(main())
