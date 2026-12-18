"""Doublons fusionnés (13/10, CDC §5.5) : chaque action des anciens outils reste faisable par le nouveau.

camera_show → camera_live ; system_status → system_monitor (ecran false) ; omarchy → omarchy_run ; audio, volume,
media → sound. Sans matériel : les commandes (wpctl, playerctl, omarchy) sont relevées, jamais lancées ; la caméra est
remplacée par un faux. Le garde-fou critique d'omarchy (reboot, shutdown, logout : voix ET visage) est éprouvé ici.

    cd core && .venv/bin/python -m jarvis_core._smoke_doublons
"""
from __future__ import annotations

import asyncio
import logging
import os
import sys
import tempfile
import types
from pathlib import Path

FAILS: list[str] = []
TMP = Path(tempfile.mkdtemp(prefix="jarvis-doublons-"))
ANCIENS = ("camera_show", "system_status", "omarchy", "audio", "volume", "media")
NOUVEAUX = ("camera_live", "system_monitor", "omarchy_run", "sound", "audio_mode")


def check(label: str, ok: bool, detail: str = "") -> None:
    print(("  OK  " if ok else "  ÉCHEC ") + label + (f" ({detail[:200]})" if detail and not ok else ""))
    if not ok:
        FAILS.append(label)


def _txt(res: dict) -> str:
    return "".join(c.get("text", "") for c in res.get("content", []))


class _Faux:
    """Remplace `_run` : relève chaque commande et rend une sortie plausible."""

    def __init__(self) -> None:
        self.lances: list[tuple[str, ...]] = []

    async def __call__(self, *argv: str, **_kw) -> tuple[int, str]:
        self.lances.append(tuple(argv))
        if argv[:2] == ("wpctl", "status"):
            return 0, "Audio\n ├─ Sinks:\n │  *   52. Enceintes [vol: 0.40]\n │      61. Casque [vol: 0.30]\n ├─ Sources:\n"
        if argv[:2] == ("wpctl", "get-volume"):
            return 0, "Volume: 0.40"
        return 0, "ok"


def test_registre() -> None:
    from jarvis_core.socle.registre import modules as M
    from jarvis_core.brain import omarchy_tools as O

    print("1. Les anciens noms ont quitté TOOLS")
    noms = [t.name for t in O.TOOLS]
    for n in ANCIENS:
        check(f"{n} n'est plus un outil", n not in noms)
        check(f"{n} n'est plus dans le registre", M.fiche(n) is None)
    for n in NOUVEAUX:
        check(f"{n} est là", n in noms)
    check("le socle ne cite que des outils existants", O.SOCLE <= set(noms), str(O.SOCLE - set(noms)))
    check("sound est dans le socle (volume et lecteur compris)", "sound" in O.SOCLE)
    check("les six doublons retirés (camera_show, system_status, omarchy, audio, volume, media)",
          not {"camera_show", "system_status", "omarchy", "audio", "volume", "media"} & set(noms), str(len(noms)))
    check("registre cohérent", not M.verifier(), "; ".join(M.verifier()[:3]))
    import inspect

    from jarvis_core.brain import missions
    from jarvis_core.modules.corps.soi import self_tools

    listes = [v for v in vars(missions).values() if isinstance(v, (frozenset, tuple)) and all(isinstance(x, str) for x in v)]
    check("les listes des missions ne citent plus les anciens noms", not any(n in l for l in listes for n in ANCIENS))
    groupes = inspect.getsource(self_tools).split("groups = {", 1)[1].split("}", 1)[0]
    check("les capacités (self_overview) ne citent plus les anciens noms", all(f'"{n}"' not in groupes for n in ANCIENS))


def test_son() -> None:
    from jarvis_core.modules.corps.son import sound_tools as S

    print("2. sound reprend audio, volume et media")
    enum = S.sound.input_schema["properties"]["action"]["enum"]
    for act in ("sources", "silence", "soundtrack",                                  # ancien sound
                "play-pause", "play", "pause", "next", "previous", "status",          # ancien media
                "outputs", "switch_output", "volume"):                               # ancien audio, ancien volume
        check(f"action {act}", act in enum)
    props = S.sound.input_schema["properties"]
    check("volume : level 0-100, delta ±100, mute", props["level"]["minimum"] == 0 and props["level"]["maximum"] == 100
          and props["delta"]["minimum"] == -100 and props["delta"]["maximum"] == 100 and props["mute"]["type"] == "boolean")

    faux = _Faux()
    S._run = faux
    S.shutil.which = lambda _n: "/usr/bin/playerctl"
    sink = "@DEFAULT_AUDIO_SINK@"

    def lance(args: dict) -> tuple[str, list[tuple[str, ...]]]:
        faux.lances.clear()
        return _txt(asyncio.run(S.sound.handler(args))), list(faux.lances)

    t, l = lance({"action": "volume", "level": 40})
    check("volume level 40 → wpctl set-volume 40 %", ("wpctl", "set-volume", sink, "40%") in l and "0.40" in t, str(l))
    _, l = lance({"action": "volume", "delta": -10})
    check("volume delta -10 → wpctl set-volume -l 1.0 10%-", ("wpctl", "set-volume", "-l", "1.0", sink, "10%-") in l, str(l))
    _, l = lance({"action": "volume", "mute": True})
    check("volume mute → wpctl set-mute 1", ("wpctl", "set-mute", sink, "1") in l, str(l))
    _, l = lance({"action": "volume", "mute": False, "level": 20})
    check("mute et level dans le même appel", ("wpctl", "set-mute", sink, "0") in l and ("wpctl", "set-volume", sink, "20%") in l, str(l))
    for act in ("play-pause", "play", "pause", "next", "previous"):
        _, l = lance({"action": act})
        check(f"{act} → playerctl {act}", l == [("playerctl", act)], str(l))
    _, l = lance({"action": "status"})
    check("status → playerctl metadata", l and l[0][:2] == ("playerctl", "metadata"), str(l))
    S.shutil.which = lambda _n: None
    t, _ = lance({"action": "next"})
    check("sans playerctl : erreur claire", "playerctl" in t)
    t, l = lance({"action": "outputs"})
    check("outputs → wpctl status, les sorties listées", "Enceintes" in t and "Casque" in t, t)
    _, l = lance({"action": "switch_output"})
    check("switch_output → omarchy audio output switch", l == [("omarchy", "audio", "output", "switch")], str(l))
    t, _ = lance({"action": "sources"})
    check("sources répond encore", "rien ne joue" in t or "en ce moment" in t, t)


def test_fastpath() -> None:
    from jarvis_core.modules.bureau.omarchy import computer_tools as C
    from jarvis_core.modules.corps.son import sound_tools as S
    from jarvis_core.desktop import fastpath as F

    print("3. Les commandes instantanées passent par les outils fusionnés")
    appels: list[tuple[str, dict]] = []
    F.on_tool = lambda nom, args: appels.append((nom, dict(args)))
    faux = _Faux()
    S._run = C._run = faux
    S.shutil.which = lambda _n: "/usr/bin/playerctl"
    C._child = lambda: False
    C._CAT = []
    C._catalog = lambda: []
    for phrase, attendu in (("mets le volume à 30", ("sound", {"action": "volume", "level": 30})),
                            ("monte le son", ("sound", {"action": "volume", "delta": 10})),
                            ("mute", ("sound", {"action": "volume", "mute": True})),
                            ("chanson suivante", ("sound", {"action": "next"})),
                            ("verrouille l'écran", ("omarchy_run", {"command": "system lock"})),
                            ("fond d'écran suivant", ("omarchy_run", {"command": "theme bg next"}))):
        appels.clear()
        dit = asyncio.run(F.try_fast(phrase))
        check(f"« {phrase} » → {attendu[0]} {attendu[1]}", bool(dit) and attendu in appels, f"{dit} · {appels}")
    F.on_tool = None


def test_omarchy() -> None:
    from jarvis_core.socle.config import foyer
    from jarvis_core.socle.securite import critique
    from jarvis_core.modules.bureau.omarchy import computer_tools as C
    from jarvis_core.socle.securite import owner_gate as g

    print("4. omarchy_run reprend omarchy, garde-fou critique compris")
    foyer.owner = lambda: "Samir"
    critique.visage_enregistre = lambda: True
    for k in ("JARVIS_CRITIQUE_VISAGE", "JARVIS_CRITIQUE_VISAGE_S"):
        os.environ.pop(k, None)
    faux = _Faux()
    C._run = faux
    enfant = [False]
    C._child = lambda: enfant[0]

    def neuf() -> None:
        g.reset()
        critique.reset()
        faux.lances.clear()

    def lance(cmd: str) -> str:
        return _txt(asyncio.run(C.omarchy_run.handler({"command": cmd})))

    # Catalogue muet (omarchy commands ne répond pas) : l'ancienne liste fermée passe quand même.
    C._CAT, C._catalog = [], (lambda: [])
    for cmd, argv in (("theme set Tokyo Night", ("omarchy", "theme", "set", "Tokyo Night")),
                      ("theme list", ("omarchy", "theme", "list")),
                      ("theme bg next", ("omarchy", "theme", "bg", "next")),
                      ("toggle nightlight", ("omarchy", "toggle", "nightlight")),
                      ("reminder 5 sortir le linge", ("omarchy", "reminder", "5", "sortir", "le", "linge")),
                      ("capture screenshot", ("omarchy", "capture", "screenshot")),
                      ("version", ("omarchy", "version")),
                      ("menu clipboard", ("omarchy", "menu", "clipboard")),
                      ("menu emoji", ("omarchy", "menu", "emoji")),
                      ("system lock", ("omarchy", "system", "lock"))):
        neuf()
        t = lance(cmd)
        check(f"catalogue muet : « {cmd} » lancé", faux.lances[-1:] == [argv], f"{t} · {faux.lances}")
    neuf()
    check("catalogue muet : « pkg install x » refusé (hors liste)", "inconnue" in lance("pkg install x") and not faux.lances)

    # Catalogue présent : la route la plus longue gagne.
    C._CAT = [{"route": r, "group": r.split()[1], "requires_sudo": False} for r in (
        "omarchy theme set", "omarchy theme bg next", "omarchy system lock", "omarchy system reboot",
        "omarchy system shutdown", "omarchy system logout", "omarchy menu clipboard", "omarchy toggle nightlight")]
    neuf()
    lance("omarchy theme bg next")
    check("catalogue : « omarchy theme bg next » (préfixe omarchy accepté)", faux.lances == [("omarchy", "theme", "bg", "next")],
          str(faux.lances))

    # Verrouiller : ni accord ni visage, même un enfant (comme l'ancien outil).
    neuf()
    lance("system lock")
    check("system lock : sans accord ni visage", faux.lances == [("omarchy", "system", "lock")], str(faux.lances))
    enfant[0] = True
    neuf()
    lance("system lock")
    check("system lock : permis à un enfant", faux.lances == [("omarchy", "system", "lock")], str(faux.lances))
    neuf()
    t = lance("system reboot")
    check("system reboot : refusé à un enfant", "enfant" in t and not faux.lances, t)
    enfant[0] = False

    # Le garde-fou critique : redémarrer, éteindre, déconnecter = voix ET visage du propriétaire.
    for cmd in ("system reboot", "system shutdown", "system logout"):
        neuf()
        t = lance(cmd)
        check(f"{cmd} sans visage : refusé (« qui suis-je »)", "qui suis-je" in t and not faux.lances, t)
        g.heard("oui")
        t = lance(cmd)
        check(f"{cmd} : accord seul, sans visage : refusé", not faux.lances, t)
        neuf()
        critique.visage_vu("Samir")
        t = lance(cmd)
        check(f"{cmd} visage sans accord : RIEN N'EST FAIT", t.startswith("RIEN") and not faux.lances, t)
        g.heard("oui")
        lance(cmd)
        check(f"{cmd} visage + « oui » : lancé une fois", faux.lances == [("omarchy", *cmd.split())], str(faux.lances))
        faux.lances.clear()
        lance(cmd)
        check(f"{cmd} : jeton à usage unique", not faux.lances, str(faux.lances))


def test_systeme() -> None:
    from jarvis_core.modules.bureau.systeme import apps_tools as A
    from jarvis_core.brain import voix
    from jarvis_core.socle.util import ui_hook

    print("5. system_monitor reprend system_status")
    props = A.system_monitor.input_schema["properties"]
    check("paramètre ecran", props.get("ecran", {}).get("type") == "boolean")
    repliques: list[str] = []
    voix.cue = lambda ev, **_kw: repliques.append(ev)
    montre: list = []
    ui_hook.show = lambda *a, **kw: montre.append((a, kw))
    t = _txt(asyncio.run(A.system_monitor.handler({"ecran": False})))
    check("ecran false : CPU, RAM, disque, uptime en une ligne", all(m in t for m in ("CPU", "RAM", "disque", "uptime")), t)
    check("ecran false : réplique « diagnostic » comme avant", repliques == ["diag_start"], str(repliques))
    check("ecran false : rien à l'écran", not montre, str(montre))


def test_camera() -> None:
    from jarvis_core.modules.corps.vision import camera_tools as K
    from jarvis_core.socle.util import ui_hook

    print("6. camera_live reprend camera_show")
    check("« montre-moi la caméra » dans la description", "Montre-moi la caméra" in K.camera_live.description)
    allume: list[bool] = []
    faux = types.ModuleType("jarvis_core.desktop.gestures_cam")
    faux.OBJ_MODEL = Path(__file__)                      # un fichier qui existe : le détecteur est « là »
    faux.live = lambda on: allume.append(on)
    faux.live_seen = []
    import jarvis_core.desktop as D

    vrai = sys.modules.get(faux.__name__)
    sys.modules[faux.__name__], ancien = faux, getattr(D, "gestures_cam", None)
    D.gestures_cam = faux
    montre: list = []
    ui_hook.show = lambda kind, **kw: montre.append(kind)
    try:
        t = _txt(asyncio.run(K.camera_live.handler({"on": True})))     # ce que faisait camera_show
    finally:
        if vrai is not None:
            sys.modules[faux.__name__] = vrai
        else:
            sys.modules.pop(faux.__name__, None)
        if ancien is not None:
            D.gestures_cam = ancien
    check("camera_live on : la caméra s'allume et s'affiche", allume == [True] and montre == ["camera_live"], f"{t} · {montre}")


def main() -> int:
    logging.disable(logging.CRITICAL)
    from jarvis_core.socle.securite import command_impact

    command_impact.LOG = TMP / "commandes.jsonl"          # jamais le vrai journal des commandes
    print("doublons fusionnés — chaque ancienne action reste faisable")
    for t in (test_registre, test_son, test_fastpath, test_omarchy, test_systeme, test_camera):
        try:
            t()
        except Exception as exc:  # noqa: BLE001
            import traceback

            traceback.print_exc()
            check(f"{t.__name__} s'exécute", False, repr(exc))
    print(f"\n{'ÉCHECS : ' + ', '.join(FAILS) if FAILS else 'Tout est bon.'}")
    return 1 if FAILS else 0


if __name__ == "__main__":
    raise SystemExit(main())
