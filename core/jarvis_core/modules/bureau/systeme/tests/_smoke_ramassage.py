"""Test du ramassage des agents abandonnés (modules/bureau/systeme/ramassage.py), sur de VRAIS processus.

    cd core && .venv/bin/python -m jarvis_core.tests ramassage

Un faux « claude » (un sleep sous ce nom) est lancé dans un périmètre d'application (systemd-run --scope), puis son
lanceur meurt : il est adopté par le gestionnaire de session — c'est un orphelin. Un autre « claude », lui, garde son
parent (ce test) : il ne doit jamais être touché. Rien d'autre sur la machine n'est visé.
"""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

FAILS: list[str] = []


def check(label: str, ok: bool, detail: str = "") -> None:
    print(f"  {'OK ' if ok else 'ÉCHEC'} {label}" + (f" ({detail})" if detail and not ok else ""))
    if not ok:
        FAILS.append(label)


def main() -> int:
    from jarvis_core.modules.bureau.systeme import ramassage as R

    t0 = time.monotonic()
    dossier = Path(tempfile.mkdtemp())
    faux = dossier / "claude"
    shutil.copy(shutil.which("sleep"), faux)                       # comm = « claude »
    if not shutil.which("systemd-run"):
        print("IGNORÉ : systemd-run absent")
        return 0
    # l'orphelin : lancé dans un périmètre par un shell qui meurt aussitôt
    subprocess.run(["systemd-run", "--user", "--scope", "--quiet", "--collect", "sh", "-c", f"{faux} 120 & exit 0"],
                   check=True, timeout=10)
    garde = subprocess.Popen([str(faux), "120"])                  # un « claude » qui a son parent : jamais touché
    try:
        time.sleep(0.5)
        trouves = R.orphelins(depuis_min=0)
        ids = [o["pid"] for o in trouves if Path(f"/proc/{o['pid']}/exe").resolve() == faux.resolve()]
        check("l'agent sans parent, dans un périmètre d'application, est repéré", len(ids) == 1, str(trouves))
        check("celui qui a son parent ne l'est pas", garde.pid not in [o["pid"] for o in trouves])
        check("un service (l'accès à distance, une mission) n'est jamais un orphelin",
              all(o["perimetre"].endswith(".scope") for o in trouves))
        check("le délai compte : repéré à l'instant, pas encore ramassable à 20 min", not [o for o in R.orphelins(depuis_min=20)
                                                                                         if o["pid"] in ids])
        faits = R.ramasser(depuis_min=0, attente_s=3, seulement=set(ids))      # jamais un vrai orphelin de la machine
        mien = [o for o in faits if o["pid"] in ids]
        check("ramassé proprement (SIGTERM)", mien and mien[0]["fin"] in ("arrêté", "forcé") and not Path(f"/proc/{ids[0]}").exists(),
              str(mien))
        check("le ramassage est gardé pour l'écran", any(o["pid"] in ids for o in R.derniers()))
        check("celui qui a son parent tourne toujours", garde.poll() is None)
    finally:
        garde.kill()
        garde.wait()
        subprocess.run(["pkill", "-f", str(faux)], timeout=5)
    check("rapide", time.monotonic() - t0 < 10)
    print("\nTout est bon." if not FAILS else f"\nÉCHECS : {', '.join(FAILS)}")
    return 1 if FAILS else 0


if __name__ == "__main__":
    sys.exit(main())
