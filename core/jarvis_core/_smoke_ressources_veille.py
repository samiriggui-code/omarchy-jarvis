"""Test de la veille des ressources (`brain/ressources_veille.py`) : la vraie règle, les vrais accords, les vrais évènements.

    cd core && .venv/bin/python -m jarvis_core.tests ressources_veille

Docker et systemctl sont de petits scripts locaux qui notent leurs appels ; l'horloge est simulée ; rien n'est arrêté.
"""
from __future__ import annotations

import asyncio
import json
import os
import stat
import sys
import tempfile
from pathlib import Path

TMP = Path(tempfile.mkdtemp(prefix="jarvis-veille-"))
BIN, PROJETS, APPELS = TMP / "bin", TMP / "Projets", TMP / "appels.txt"
BIN.mkdir()
(PROJETS / "boutique").mkdir(parents=True)
os.environ.update(HOME=str(TMP), JARVIS_PROJECTS_ROOT=str(PROJETS), PATH=f"{BIN}:{os.environ['PATH']}", JARVIS_EVENEMENTS_REPOS="0",
                  JARVIS_VEILLE_RESSOURCES_CPU="100000", JARVIS_CONFIG=str(TMP / "jarvis.toml"), JARVIS_SECRETS_FICHIER="1")
PS = {"Names": "boutique-db-1", "Labels": f"com.docker.compose.project=boutique,com.docker.compose.project.working_dir={PROJETS}/boutique"}
HA = {"Names": "maison", "Labels": "com.docker.compose.project=homeassistant,com.docker.compose.project.working_dir=/opt/ha"}
(TMP / "ps.json").write_text(json.dumps(PS) + "\n" + json.dumps(HA) + "\n")


def script(nom: str, corps: str) -> None:
    f = BIN / nom
    f.write_text("#!/bin/sh\n" + corps)
    f.chmod(f.stat().st_mode | stat.S_IEXEC)


script("docker", f'''case "$1" in
 ps) cat {TMP}/ps.json ;;
 stats) echo '{{"Name":"boutique-db-1","MemUsage":"100MiB / 1GiB","CPUPerc":"1%"}}' ;;
 *) echo "$@" >> {APPELS} ;;
esac
''')
script("systemctl", "exit 0\n")
FAILS: list[str] = []


def check(label: str, ok: bool, detail: str = "") -> None:
    print(f"  {'OK ' if ok else 'ÉCHEC'} {label}" + (f" ({detail})" if detail and not ok else ""))
    if not ok:
        FAILS.append(label)


def arrets() -> str:
    return APPELS.read_text() if APPELS.exists() else ""


async def principal() -> None:
    from jarvis_core.socle.config import config
    from jarvis_core.brain import accords, evenements, ressources as R
    from jarvis_core.socle.securite import owner_gate
    from jarvis_core.brain import ressources_veille as V

    vus: list = []
    evenements.abonner(vus.append, asyncio.get_running_loop())
    ouverts: set[str] = set()

    async def lire_ouverts() -> set[str]:
        return ouverts
    R._ouverts = lire_ouverts
    ids = {r.cle for r in config.reglages("veilleur")}
    check("les réglages existent", {"ressources", "ressources_attente_min", "ressources_rappel_h", "ressources_cpu"} <= ids)

    async def pas(v: V.Veille, t: float, inactif: float | None = None) -> list:
        vus.clear()
        await v.verifier(inactif, maintenant=t)
        await asyncio.sleep(0.01)
        return list(vus)

    v = V.Veille()
    check("premier relevé : on ne dit rien", not await pas(v, 0.0))
    check("avant l'attente : rien", not await pas(v, 600.0))
    ev = await pas(v, 1200.0)
    check("après l'attente, sans projet ouvert : prévenu", len(ev) == 1 and "boutique" in ev[0].texte and "maison" not in ev[0].texte, str(ev))
    check("sur le téléphone, avec sa question liée à la demande", ev[0].donnees["telephone"] and ev[0].donnees["question"] and
          accords.trouver(ev[0].donnees["demande"]).ouverte())
    check("rien n'est arrêté sans réponse", not arrets())
    check("on ne repose pas la question à chaque relevé", not await pas(v, 1500.0))
    ok, _ = accords.trancher(ev[0].donnees["demande"], True, "ntfy")
    check("le oui de la notification est accepté", ok)
    ev2 = await pas(v, 1530.0)
    check("le oui arrête la pile, seulement elle", arrets().strip() == "compose -p boutique stop", arrets())
    check("et Jarvis le dit", ev2 and "fait" in ev2[0].texte and "boutique" in ev2[0].texte, str(ev2))

    APPELS.unlink()
    v = V.Veille()
    await pas(v, 0.0)
    ev = await pas(v, 1200.0)
    accords.trancher(ev[0].donnees["demande"], False, "ntfy")
    await pas(v, 1230.0)
    check("le non n'arrête rien", not arrets())
    check("la même liste n'est pas redemandée après un non", not await pas(v, 1200.0 + 6 * 3600 + 600))
    check("elle l'est après 24 h", len(await pas(v, 1200.0 + 25 * 3600)) == 1)
    owner_gate.reset()

    v = V.Veille()
    ouverts.add("autreprojet")
    await pas(v, 0.0)
    check("un projet ouvert et le PC utilisé : silence", not await pas(v, 1200.0))
    check("un projet ouvert mais le PC inactif assez longtemps : prévenu", len(await pas(v, 1500.0, inactif=1300.0)) == 1)
    owner_gate.reset()
    v = V.Veille()
    ouverts.clear()
    ouverts.add("boutique")
    await pas(v, 0.0)
    check("le projet de la pile est ouvert : gardée, même PC inactif", not await pas(v, 1200.0, inactif=5000.0))
    ouverts.clear()

    v = V.Veille()
    await pas(v, 0.0)
    ev = await pas(v, 1200.0)
    owner_gate.reset()                               # la demande disparaît sans réponse
    await pas(v, 1230.0)
    check("sans réponse : pas de rappel avant le délai", not await pas(v, 1200.0 + 3 * 3600))
    check("rappel après le délai", len(await pas(v, 1200.0 + 7 * 3600)) == 1)
    owner_gate.reset()

    os.environ["JARVIS_ATELIER_LIBERER"] = "signaler"
    v = V.Veille()
    await pas(v, 0.0)
    ev = await pas(v, 1200.0)
    check("mode signaler : prévenu sans question", len(ev) == 1 and not ev[0].donnees["question"] and "Dis-moi" in ev[0].texte)
    os.environ.pop("JARVIS_ATELIER_LIBERER")
    os.environ["JARVIS_VEILLE_RESSOURCES"] = "0"
    v = V.Veille()
    await pas(v, 0.0)
    check("coupée dans les réglages : silence", not await pas(v, 1200.0))
    os.environ.pop("JARVIS_VEILLE_RESSOURCES")

    avant = {1: ("mineur", 0), 2: ("discret", 0), 3: ("ancien", 900)}
    apres = {1: ("mineur", int(1.6 * 300 * V._TICK)), 2: ("discret", 10), 3: ("autre", int(0.1 * 300 * V._TICK))}
    check("processeur : au-dessus du seuil seulement, PID réutilisé compris", V.gourmands(avant, apres, 300, 50) == {"mineur": 160})
    check("relecture réelle de /proc", any(n for n, _ in V.lire_cpu().values()))
    texte = V.message(None, {"mineur": 160}, 20, question=False)
    check("un programme est signalé, jamais proposé à l'arrêt", "mineur (160 %)" in texte and "Je les arrête ?" not in texte)


if __name__ == "__main__":
    asyncio.run(principal())
    print("échecs :", FAILS) if FAILS else print("OK")
    sys.exit(1 if FAILS else 0)
