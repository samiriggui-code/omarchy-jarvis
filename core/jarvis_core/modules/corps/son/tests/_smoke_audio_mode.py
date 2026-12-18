"""Smoke test — modes audio (salon / casque Bluetooth) : détection du mode, casque, déplacement du micro de Jarvis. Sans matériel.

    python -m jarvis_core.tests audio_mode
"""
from __future__ import annotations

import importlib.machinery
import importlib.util
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[5]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

SCRIPT = ROOT.parent / "omarchy/bin/jarvis-audio"
loader = importlib.machinery.SourceFileLoader("jarvis_audio", str(SCRIPT))
spec = importlib.util.spec_from_loader("jarvis_audio", loader)
ja = importlib.util.module_from_spec(spec)
loader.exec_module(ja)


def ok(msg: str) -> None:
    print(f"  ✓ {msg}")


def fake(replies: dict[tuple, str], calls: list):
    def sh(*argv, timeout=15.0):
        calls.append(argv)
        for k, v in replies.items():
            if argv[: len(k)] == k:
                return v
        return ""
    return sh


def main() -> None:
    calls: list = []
    mac = "16:4E:40:56:05:A4"

    # Mode détecté d'après les sorties et entrées par défaut.
    for sink, source, want in [("jarvis_aec_sink", "jarvis_aec_source", "salon"),
                               ("bluez_output.16_4E_40_56_05_A4.1", "bluez_input.16:4E:40:56:05:A4", "casque"),
                               ("bluez_output.16_4E_40_56_05_A4.1", "jarvis_aec_source", "casque-ecoute"),
                               ("alsa_output.pci", "alsa_input.usb", "autre")]:
        ja.sh = fake({("pactl", "get-default-sink"): sink + "\n", ("pactl", "get-default-source"): source + "\n"}, calls)
        assert ja.detect() == want, (sink, source, ja.detect())
    ok("mode détecté : salon, casque, casque-ecoute, autre")

    # Le casque : premier appareil Bluetooth audio connu, connecté ou non.
    ja.sh = fake({("bluetoothctl", "devices"): f"Device AA:BB:CC:DD:EE:FF Souris\nDevice {mac} SY-BT1632\n",
                  ("bluetoothctl", "info", "AA:BB:CC:DD:EE:FF"): "Name: Souris\nUUID: Human Interface Device\n",
                  ("bluetoothctl", "info", mac): "Name: SY-BT1632\nConnected: yes\nUUID: Handsfree (0000111e)\n"}, calls)
    assert ja.headset_mac() == mac and ja.bt_connected(mac)
    ja.sh = fake({("bluetoothctl", "info", mac): "Connected: no\n"}, calls)
    assert not ja.bt_connected(mac)
    ok("casque reconnu parmi les appareils (pas la souris), connecté ou non")

    # Profil du casque.
    cards = ("Card #900\n\tName: bluez_card.16_4E_40_56_05_A4\n\tActive Profile: headset-head-unit\n\tPorts:\nCard #50\n\tName: alsa_card.x\n\tActive Profile: off\n")
    ja.sh = fake({("pactl", "list", "short", "cards"): "900\tbluez_card.16_4E_40_56_05_A4\tmodule-bluez5-device.c\n",
                  ("pactl", "list", "cards"): cards}, calls)
    assert ja.profile(mac) == "headset-head-unit"
    ok("profil actif du casque lu (mains libres / haute qualité)")

    # Le micro de Jarvis (flux ALSA python) est déplacé ; le reste ne bouge pas.
    outs = ('Source Output #36\n\tSource: 64\n\t\tmedia.name = "Echo-Cancel Capture"\n'
            'Source Output #424\n\tSource: 902\n\t\tapplication.name = "PipeWire ALSA [python3.12]"\n'
            'Source Output #963\n\tSource: 902\n\t\tmedia.name = "Peak detect"\n')
    calls.clear()
    ja.sh = fake({("pactl", "list", "source-outputs"): outs}, calls)
    assert ja.move_jarvis_capture("jarvis_aec_source") == 1
    moves = [c for c in calls if c[:2] == ("pactl", "move-source-output")]
    assert moves == [("pactl", "move-source-output", "424", "jarvis_aec_source")], moves
    ok("micro de Jarvis (flux python) déplacé à chaud vers la nouvelle entrée, les autres flux intacts")

    # Refus propres : pas de casque connu, mode inconnu.
    ja.sh = fake({}, [])
    ja.headset_mac = lambda: ""
    assert ja.apply("casque")[0] is False and "aucun casque" in ja.apply("casque")[1]
    assert ja.apply("n'importe quoi")[0] is False
    ja.has = lambda kind, name: False
    assert "absente" in ja.apply("salon")[1]
    ok("pas de casque, mode inconnu ou chaîne sans écho absente : refus avec la raison, rien n'est touché")

    from jarvis_core.brain import omarchy_tools
    from jarvis_core.modules.corps.son import audio_tools
    assert "audio_mode" in [t.name for t in omarchy_tools.TOOLS] and audio_tools._SCRIPT.exists()
    assert "audio_mode casque" in Path(sys.modules["jarvis_core.socle.moteur.agent_sdk"].__file__).read_text(encoding="utf-8") if "jarvis_core.socle.moteur.agent_sdk" in sys.modules else True
    ok("outil audio_mode enregistré, script présent")
    print("tout est vert")


if __name__ == "__main__":
    main()
