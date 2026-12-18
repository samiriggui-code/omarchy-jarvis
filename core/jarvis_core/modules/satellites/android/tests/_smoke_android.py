"""android (2/11) : la tablette murale par ADB, liste fermée d'actions.

Un `adb` FACTICE (JARVIS_ADB) : aucun vrai appareil n'est touché. Il note chaque appel et répond comme une SM-T550
(ou comme une télé Android, pour le refus). On vérifie que chaque commande envoyée est dans la liste fermée, que les
paramètres sont validés, que rien d'autre ne part (ni install, ni shell libre), qu'un enfant ne fait aucun geste, et
que le journal ne garde jamais le texte tapé.

    cd core && .venv/bin/python -m jarvis_core.tests android
"""
from __future__ import annotations

import asyncio
import json
import logging
import os
import re
import stat
import sys
import tempfile
from pathlib import Path

FAILS: list[str] = []

FAUX_ADB = r'''#!PYTHON
import json, os, sys
a = sys.argv[1:]
with open(os.environ["FAUX_ADB_JOURNAL"], "a") as f:
    f.write(json.dumps(a) + "\n")
tele = os.environ.get("FAUX_ADB_TELE") == "1"
if a[:1] == ["devices"]:
    print("List of devices attached")
    if os.environ.get("FAUX_ADB_VIDE") != "1":
        print("TAB0001 device usb:1-1 product:gtelwifixx model:SM_T550 device:gtelwifi transport_id:1")
        if os.environ.get("FAUX_ADB_DEUX") == "1":
            print("TAB0002 unauthorized usb:1-2 transport_id:2")
    sys.exit(0)
if a[:2] != ["-s", "TAB0001"]:
    print("error: device not found"); sys.exit(1)
a = a[2:]
if a[:3] == ["exec-out", "screencap", "-p"]:
    sys.stdout.buffer.write(b"\x89PNG\r\n\x1a\n" + b"\x00" * 64); sys.exit(0)
if a[:1] != ["shell"] or len(a) != 2:
    print("faux adb : appel inattendu"); sys.exit(3)
c = a[1]
r = {
    "getprop ro.product.model": "SM-T550", "getprop ro.product.manufacturer": "samsung",
    "getprop ro.build.version.release": "7.1.1", "getprop ro.build.version.sdk": "25",
    "getprop ro.build.characteristics": "tv" if tele else "tablet",
    "wm size": "Physical size: 768x1024",
    "pm list packages -3": "package:com.android.chrome\npackage:de.ozerov.fully",
    "pm path com.android.chrome": "package:/data/app/com.android.chrome-1/base.apk",
    "dumpsys battery": "Current Battery Service state:\n  AC powered: true\n  USB powered: false\n  level: 87\n  status: 2",
}
if c in r:
    print(r[c])
elif c.startswith("dumpsys power"):
    print("  mWakefulness=Awake\nDisplay Power: state=ON")
elif c.startswith("dumpsys window"):
    print("  mCurrentFocus=Window{1 u0 com.android.chrome/com.google.android.apps.chrome.Main}")
elif c.startswith("pm path "):
    pass
elif c.startswith(("input ", "monkey ")):
    print("Events injected: 1" if c.startswith("monkey") else "")
else:
    print("faux adb : commande inconnue"); sys.exit(4)
'''

# Ce que l'outil a le droit d'envoyer à l'appareil (adb shell <commande>), et rien d'autre.
PERMIS = [
    r"getprop ro\.(product\.model|product\.manufacturer|build\.version\.release|build\.version\.sdk|build\.characteristics)",
    r"dumpsys power \| grep -E 'mWakefulness=\|Display Power: state='",
    r"dumpsys window windows \| grep -E 'mCurrentFocus\|mFocusedApp'",
    r"dumpsys battery", r"wm size", r"pm list packages -3", r"pm path [A-Za-z][\w]*(\.[A-Za-z][\w]*)+",
    r"monkey -p [A-Za-z][\w]*(\.[A-Za-z][\w]*)+ -c android\.intent\.category\.LAUNCHER 1",
    r"input tap \d+ \d+", r"input swipe \d+ \d+ \d+ \d+ \d+", r"input keyevent KEYCODE_[A-Z_]+",
    r"input text '([^']|'\\'')*'",
]


def check(label: str, ok: bool, detail: str = "") -> None:
    print(("  OK  " if ok else "  ÉCHEC ") + label + (f" ({detail})" if detail and not ok else ""))
    if not ok:
        FAILS.append(label)


def main() -> int:
    logging.disable(logging.NOTSET)
    tmp = Path(tempfile.mkdtemp(prefix="smoke-android-"))
    adb = tmp / "adb"
    adb.write_text(FAUX_ADB.replace("PYTHON", sys.executable), encoding="utf-8")
    adb.chmod(adb.stat().st_mode | stat.S_IXUSR)
    journal = tmp / "appels.jsonl"
    os.environ.update({"JARVIS_ADB": str(adb), "FAUX_ADB_JOURNAL": str(journal), "HOME": str(tmp)})
    for k in ("FAUX_ADB_TELE", "FAUX_ADB_VIDE", "FAUX_ADB_DEUX"):
        os.environ.pop(k, None)

    from jarvis_core.modules.satellites.android import android_tools as A
    from jarvis_core.socle.util import ui_hook

    vus: list[dict] = []
    ui_hook.emit = lambda m: vus.append(m)
    A._child = lambda: False
    journaux: list[str] = []

    class Capte(logging.Handler):
        def emit(self, r: logging.LogRecord) -> None:
            journaux.append(r.getMessage())

    logging.getLogger("jarvis.brain.android").addHandler(Capte())
    logging.getLogger("jarvis.brain.android").setLevel(logging.INFO)

    def appel(**a):
        r = asyncio.run(A.android.handler(a))
        return r, " ".join(c.get("text", "") for c in r["content"] if c.get("type") == "text")

    print("1. Lecture")
    r, t = appel(action="appareils")
    check("appareils : la SM-T550 listée", not r.get("is_error") and "TAB0001 : device (SM T550)" in t, t)
    r, t = appel(action="etat")
    e = json.loads(t) if not r.get("is_error") else {}
    check("etat : modèle, version, écran, premier plan, batterie",
          e.get("modele") == "samsung SM-T550" and e.get("android") == "7.1.1" and e.get("ecran_allume") is True
          and e.get("premier_plan") == "com.android.chrome" and e.get("batterie") == {"niveau": 87, "en_charge": True}
          and e.get("ecran") == "768×1024" and e.get("television") is False, t[:300])
    r, t = appel(action="applis")
    check("applis : paquets installés", "com.android.chrome" in t and "de.ozerov.fully" in t, t)
    r, t = appel(action="capture")
    img = [c for c in r["content"] if c.get("type") == "image"]
    check("capture : image rendue au cerveau", not r.get("is_error") and len(img) == 1, t)
    panneau = (vus[-1].get("panels") or [{}])[0] if vus else {}
    check("capture : montrée dans l'interface (image en data:, sans fichier)",
          vus and vus[-1].get("kind") == "display" and str(panneau.get("src", "")).startswith("data:image/"), str(vus[-1:])[:200])
    check("capture : rien d'écrit sur le disque", sorted(p.name for p in tmp.iterdir()) == ["adb", "appels.jsonl"],
          str(sorted(p.name for p in tmp.iterdir())))

    print("2. Gestes")
    for a, attendu in ((dict(action="lancer", paquet="com.android.chrome"), "monkey -p com.android.chrome"),
                       (dict(action="toucher", x=100, y=200), "input tap 100 200"),
                       (dict(action="glisser", x=700, y=500, x2=50, y2=500, duree_ms=400), "input swipe 700 500 50 500 400"),
                       (dict(action="touche", touche="retour"), "input keyevent KEYCODE_BACK"),
                       (dict(action="taper", texte="l'ecole; reboot"), "input text 'l'\\''ecole;%sreboot'")):
        avant = journal.read_text().count("\n")
        r, t = appel(**a)
        derniers = [json.loads(l) for l in journal.read_text().splitlines()[avant:]]
        check(f"{a['action']} : « {attendu} »", not r.get("is_error") and any(d[-1].startswith(attendu) for d in derniers),
              f"{t} / {derniers[-1:]}")

    print("3. Refus")
    for a, attendu, label in (
            (dict(action="lancer", paquet="com.inconnu.app"), "pas installé", "appli absente : pas d'installation"),
            (dict(action="lancer", paquet="com.android.chrome; rm -rf /"), "invalide", "paquet piégé"),
            (dict(action="toucher", x=5000, y=10), "dans l'écran", "toucher hors de l'écran"),
            (dict(action="taper", texte="élève"), "ASCII", "accents refusés (input text d'Android 7)"),
            (dict(action="taper", texte="a\nb"), "ASCII", "retour à la ligne refusé"),
            (dict(action="touche", touche="power"), "inconnue", "touche hors liste"),
            (dict(action="installer", paquet="x.y"), "action inconnue", "installer : hors liste"),
            (dict(action="shell", texte="reboot"), "action inconnue", "shell libre : hors liste"),
            (dict(action="etat", appareil="TAB0001; reboot"), "invalide", "numéro d'appareil piégé"),
            (dict(action="etat", appareil="TAB9999"), "absent", "appareil inconnu")):
        avant = journal.read_text().count("\n")
        r, t = appel(**a)
        derniers = [json.loads(l) for l in journal.read_text().splitlines()[avant:]]
        gestes = [d for d in derniers if d[-1].startswith(("input", "monkey"))]
        check(f"refusé : {label}", r.get("is_error") and attendu in t and not gestes, f"{t} / {gestes}")
    os.environ["FAUX_ADB_DEUX"] = "1"
    r, t = appel(action="etat", appareil="TAB0002")
    check("appareil non autorisé : dit tel quel", r.get("is_error") and "unauthorized" in t, t)
    r, t = appel(action="toucher", x=1, y=1)
    check("un seul appareil prêt : choisi seul", not r.get("is_error"), t)
    os.environ.pop("FAUX_ADB_DEUX")
    os.environ["FAUX_ADB_TELE"] = "1"
    avant = journal.read_text().count("\n")
    r, t = appel(action="touche", touche="accueil")
    derniers = [json.loads(l) for l in journal.read_text().splitlines()[avant:]]
    check("télé Android : aucun geste (tv_app, plex_play, freebox)", r.get("is_error") and "tv_app" in t
          and not any(d[-1].startswith("input") for d in derniers), t)
    r, t = appel(action="etat")
    check("télé Android : l'état se lit", not r.get("is_error") and '"television": true' in t, t[:120])
    os.environ.pop("FAUX_ADB_TELE")
    os.environ["FAUX_ADB_VIDE"] = "1"
    r, t = appel(action="toucher", x=1, y=1)
    check("aucun appareil : dit tel quel", r.get("is_error") and "aucun appareil" in t, t)
    os.environ.pop("FAUX_ADB_VIDE")
    A._child = lambda: True
    avant = journal.read_text().count("\n")
    r, t = appel(action="toucher", x=10, y=10)
    check("un enfant ne fait aucun geste", r.get("is_error") and "enfant" in t
          and journal.read_text().count("\n") == avant, t)
    r, t = appel(action="etat")
    check("un enfant peut voir l'état", not r.get("is_error"), t[:100])
    A._child = lambda: False

    print("4. Rien hors de la liste fermée")
    appels = [json.loads(l) for l in journal.read_text().splitlines()]
    hors = []
    for d in appels:
        if d[:1] == ["devices"]:
            ok = d == ["devices", "-l"]
        elif d[:2] == ["-s", "TAB0001"] or d[:2] == ["-s", "TAB0002"]:
            reste = d[2:]
            ok = reste == ["exec-out", "screencap", "-p"] or (
                len(reste) == 2 and reste[0] == "shell" and any(re.fullmatch(p, reste[1]) for p in PERMIS))
        else:
            ok = False
        if not ok:
            hors.append(d)
    check(f"{len(appels)} appels à adb, tous dans la liste fermée", not hors, str(hors[:3]))
    check("jamais install, uninstall, reboot, rm, pm clear, settings", not any(
        re.search(r"\b(install|uninstall|reboot|rm|clear|settings|su)\b", " ".join(d).replace("'l'\\''ecole;%sreboot'", ""))
        for d in appels), str([d for d in appels if "reboot" in " ".join(d)][:2]))
    check("journal : l'action seulement, jamais le texte tapé", journaux and not any("ecole" in j for j in journaux),
          str(journaux[:4]))

    print(f"\n{'ÉCHECS : ' + ', '.join(FAILS) if FAILS else 'Tout est bon.'}")
    return 1 if FAILS else 0


if __name__ == "__main__":
    raise SystemExit(main())
