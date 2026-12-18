"""Smoke — la découverte (`brain/decouverte.py`, hooks `omarchy/hooks/`, cahier des charges §5.2).

Le hook pacman n'est PAS installé : on vérifie son format et on lance son script à blanc (`--sans-pacman`, liste des
paquets explicites donnée, dépôt temporaire) ; le hook Omarchy tourne avec un faux `pacman` dans le PATH. Le veilleur
réseau tourne sur une fausse sortie du scan. Puis `suggerer` : module déjà là, module forgé, ou module à forger.

    cd core && python -m jarvis_core._smoke_decouverte
"""
from __future__ import annotations

import asyncio
import configparser
import json
import logging
import os
import subprocess
import sys
import tempfile
from pathlib import Path

FAILS: list[str] = []
TMP = Path(tempfile.mkdtemp(prefix="jarvis-decouverte-"))
REPO = Path(__file__).resolve().parents[2]
SCRIPT = REPO / "omarchy/bin/jarvis-decouverte-paquet"
HOOK = REPO / "omarchy/hooks/jarvis-decouverte.hook"
HOOK_OMARCHY = REPO / "omarchy/hooks/post-update.d/jarvis-decouverte"


def check(label: str, ok: bool, detail: str = "") -> None:
    print(("  OK  " if ok else "  ÉCHEC ") + label + (f" ({str(detail)[:300]})" if detail and not ok else ""))
    if not ok:
        FAILS.append(label)


def lignes(f: Path) -> list[dict]:
    return [json.loads(l) for l in f.read_text(encoding="utf-8").splitlines()] if f.is_file() else []


def test_hooks() -> None:
    print("1. Le hook pacman (format) et son script, à blanc")
    cp = configparser.ConfigParser(allow_no_value=True, strict=False)
    cp.optionxform = str
    cp.read_string(HOOK.read_text(encoding="utf-8"))
    check("[Trigger] Install, Package, toutes cibles", cp["Trigger"].get("Operation") == "Install"
          and cp["Trigger"].get("Type") == "Package" and cp["Trigger"].get("Target") == "*")
    check("[Action] PostTransaction, Exec absolu, NeedsTargets", cp["Action"].get("When") == "PostTransaction"
          and cp["Action"].get("Exec", "").startswith("/usr/local/bin/") and "NeedsTargets" in cp["Action"])

    spool = TMP / "systeme" / "evenements.jsonl"
    liste = TMP / "explicites.txt"
    liste.write_text("freecad\nbambu-studio\n")
    r = subprocess.run([sys.executable, str(SCRIPT), "--sans-pacman", "--liste", str(liste), "--spool", str(spool)],
                       input="freecad\nlibfoo\nbambu-studio\n", capture_output=True, text=True)
    ev = lignes(spool)
    check("seuls les paquets installés explicitement (pas libfoo, une dépendance)",
          r.returncode == 0 and [e["nom"] for e in ev] == ["freecad", "bambu-studio"], r.stderr or ev)
    check("évènements « logiciel », source pacman, horodatés", all(e["type"] == "logiciel" and e["source"] == "pacman"
                                                                   and e["quand"] for e in ev))
    check("dépôt lisible par tous (0644)", oct(spool.stat().st_mode)[-3:] == "644")
    lot = TMP / "lot.jsonl"
    r = subprocess.run([sys.executable, str(SCRIPT), "--sans-pacman", "--tous", "--spool", str(lot)],
                       input=" ".join(f"paquet{i}" for i in range(45)), capture_output=True, text=True)
    ev = lignes(lot)
    check("grosse installation : 40 évènements puis un lot", len(ev) == 41 and ev[-1]["type"] == "lot", len(ev))

    print("2. Le hook Omarchy post-update (utilisateur), avec un faux pacman")
    bin_ = TMP / "bin"
    bin_.mkdir()
    paquets = TMP / "faux-pacman.txt"
    paquets.write_text("base\nfirefox\n")
    (bin_ / "pacman").write_text(f'#!/bin/sh\n[ "$1" = "-Qqe" ] && cat "{paquets}"\nexit 0\n')
    (bin_ / "pacman").chmod(0o755)
    env = {**os.environ, "PATH": f"{bin_}:{REPO / 'omarchy/bin'}:{os.environ['PATH']}",
           "JARVIS_DECOUVERTE_DIR": str(TMP / "utilisateur")}
    subprocess.run(["bash", str(HOOK_OMARCHY)], env=env, check=True)
    user = TMP / "utilisateur" / "evenements.jsonl"
    check("premier passage : la liste est enregistrée, aucun évènement", not user.exists()
          and (TMP / "utilisateur/paquets-connus.txt").is_file())
    paquets.write_text("base\nfirefox\nprusa-slicer\n")
    subprocess.run(["bash", str(HOOK_OMARCHY)], env=env, check=True)
    ev = lignes(user)
    check("passage suivant : le nouveau logiciel seul", [e["nom"] for e in ev] == ["prusa-slicer"]
          and ev[0]["source"] == "omarchy post-update", ev)


async def test_veilleur() -> None:
    from jarvis_core.desktop import proactive as P

    print("3. Le veilleur réseau : nouvel appareil → évènement de découverte")
    scan = TMP / "scan.sh"
    devs = [{"mac": "aa:bb:cc:00:00:01", "ip": "192.168.1.20", "vendor": "Hikvision", "name": "Hikvision DS-2CD"},
            {"mac": "aa:bb:cc:00:00:02", "ip": "192.168.1.21", "vendor": "(randomised)", "name": ""}]
    scan.write_text("#!/bin/sh\n" + "".join(f"echo '##DEV {json.dumps(d)}'\n" for d in devs))
    P._NETSCAN, P._STATE, P._KNOWN = scan, TMP / "state", TMP / "state/known_devices.json"
    dits: list[str] = []

    class Agent:
        async def announce(self, t: str) -> None:
            dits.append(t)

    v = P.Proactive(Agent())
    from jarvis_core.brain import evenements as E          # depuis le 13/10, le veilleur publie un évènement (§5.2)

    E.JOURNAL = TMP / "evenements.jsonl"
    E.abonner(v._sur_evenement)
    await v._check_network(seed=False)
    await asyncio.sleep(0.05)
    from jarvis_core.brain import decouverte as D

    ev = [e for e in D.recents(20) if e.get("source") == "veilleur réseau"]
    check("deux appareils notés, avec ip, mac et fabricant", len(ev) == 2 and ev[0].get("fabricant") == "Hikvision"
          and ev[0].get("ip") == "192.168.1.20", ev)
    check("l'annonce du veilleur est inchangée (par le bus d'évènements)", dits and dits[0].startswith("Un nouvel appareil vient de se connecter"))
    await v._check_network(seed=False)
    E.desabonner(v._sur_evenement)
    check("un appareil déjà connu n'est pas renoté", len([e for e in D.recents(50) if e.get("source") == "veilleur réseau"]) == 2)


def test_suggerer() -> None:
    from jarvis_core.brain import decouverte as D

    print("4. suggerer : déjà couvert, déjà en forge, ou à forger (du texte, pas de code)")
    s = D.suggerer({"type": "logiciel", "nom": "plex-media-server"})
    check("plex-media-server → Cinéma", s["couvert"] and s["module"] == "cinema", s)
    s = D.suggerer({"type": "appareil", "nom": "Philips Hue Bridge", "fabricant": "Signify"})
    check("pont Hue → Home Assistant", s["couvert"] and s["module"] == "home_assistant", s)
    s = D.suggerer({"type": "logiciel", "nom": "libxkbcommon"})
    check("bibliothèque : rien à proposer", not s["couvert"] and s["a_forger"] is None and "bibliothèque" in s["texte"], s)
    s = D.suggerer({"type": "appareil", "nom": "un téléphone ou une tablette (192.168.1.21)", "fabricant": "(randomised)"})
    check("téléphone : noté seulement", s["a_forger"] is None and "téléphone" in s["texte"], s)
    s = D.suggerer({"type": "logiciel", "nom": "bambu-studio", "description": "slicer for Bambu Lab printers"})
    check("bambu-studio → module à forger, destination atelier, en lecture", not s["couvert"]
          and s["a_forger"]["destination"] == "atelier" and s["a_forger"]["risque"] == "lecture"
          and s["a_forger"]["outils"][0]["nom"] == "bambu_studio_etat", s)
    check("…le texte propose sans rien écrire, et parle de la signature", "Je peux en forger un" in s["texte"]
          and "signature" in s["texte"] and not (TMP / "forge").exists())
    s = D.suggerer({"type": "appareil", "nom": "Hikvision DS-2CD", "fabricant": "Hikvision"})
    check("caméra Hikvision → destination sécurité", s["a_forger"] and s["a_forger"]["destination"] == "securite", s)
    s = D.suggerer({"type": "appareil", "nom": "Décodeur de la Livebox", "fabricant": "Sagemcom"})
    check("appareil inconnu → module à forger, destination maison", s["a_forger"] and s["a_forger"]["destination"] == "maison"
          and s["a_forger"]["nom"].startswith("decodeur"), s)
    # Un module en forge couvre déjà « klipper ».
    d = TMP / "forge" / "klipper_suivi"
    d.mkdir(parents=True)
    man = {"destination": "atelier", "module": "klipper_suivi", "titre": "Suivi Klipper",
           "outils": [{"nom": "klipper_etat", "risque": "lecture"}]}
    (d / "manifeste.json").write_text(json.dumps(man))
    (d / "etat.json").write_text(json.dumps({"statut": "teste", "manifeste": man}))
    s = D.suggerer({"type": "logiciel", "nom": "klipper"})
    check("klipper → déjà en forge (klipper_suivi)", s["couvert"] and s["module"] == "forge:klipper_suivi", s)
    s = D.suggerer({"type": "lot", "nom": "5 autres paquets", "description": "grosse installation, liste tronquée"})
    check("un lot : rien à proposer un par un", s["a_forger"] is None and not s["couvert"], s)


async def test_outil_etat() -> None:
    from jarvis_core.modules.dev.sessions import forge_tools

    print("5. L'outil forge (etat) montre les découvertes et les suggestions")
    res = await forge_tools.forge.handler({"action": "etat"})
    data = json.loads(res["content"][0]["text"])
    dec = data.get("decouvertes") or []
    check("découvertes récentes avec leur suggestion", isinstance(dec, list) and dec
          and all("suggestion" in x for x in dec), data)
    check("…dont le nouvel appareil Hikvision", any("Hikvision" in x["evenement"]["nom"] for x in dec), dec)


async def main() -> int:
    logging.disable(logging.CRITICAL)
    os.environ["JARVIS_DECOUVERTE_DIR"] = str(TMP / "utilisateur")
    os.environ["JARVIS_DECOUVERTE_SYSTEME"] = str(TMP / "systeme")
    os.environ["JARVIS_FORGE_DIR"] = str(TMP / "forge")
    test_hooks()
    await test_veilleur()
    test_suggerer()
    await test_outil_etat()
    print(f"\n{'ÉCHECS : ' + ', '.join(FAILS) if FAILS else 'Tout est bon.'}")
    return 1 if FAILS else 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
