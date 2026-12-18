"""Démonstration JARVIS sur la vraie interface, enregistrée (image + son).

Chaque phrase est envoyée au Core par le socket de l'orbe ; on attend la VRAIE
réponse (texte « jarvis », pas les phrases d'attente), puis la fin de la voix
suivie de 3 s de silence. À la fin : enregistrement arrêté, interface coupée,
retour sur VS Code, veille réautorisée.

  python3 omarchy/demo/showcase.py            # toute la démo
  python3 omarchy/demo/showcase.py 16         # reprendre à l'étape 16
"""
import json
import socket
import subprocess
import sys
import time

SOCK = "/run/user/1000/jarvis/orb.sock"
REC = ["omarchy-capture-screenrecording", "--fullscreen", "--with-desktop-audio"]

STEPS = [
    "Bonjour Jarvis. Présente-toi en détail à nos invités : qui tu es, sur quoi tu tournes, ce que tu sais faire, et montre ton diagramme.",
    "Quelle heure est-il ?",
    "Quel temps fera-t-il demain à Paris ?",
    "Montre-moi mes films",
    "Montre-moi mes séries",
    "Qu'est-ce que j'ai comme Stargate dans Plex ?",
    "Lance Stargate SG-1 ici, sur l'écran de l'interface",
    "Mets-moi la vidéo d'Inoxtag sur l'Everest dans l'interface",
    "Montre-moi la carte des vols",
    "Comment va la maison ?",
    "Qui est connecté sur mon réseau ?",
    "Comment va le serveur Plex ?",
    "Fais-moi le point sur mes autres projets",
    "Où en est IchiVol ? Montre-moi son architecture.",
    "Déploie la dernière version d'IchiVol sur le VPS, je confirme.",
    "Note que les filles veulent regarder les étoiles ce soir",
    "Passe-moi l'historien",
    "Raconte-moi l'Égypte des pharaons",
    "Passe-moi l'astronaute",
    "Raconte la constellation d'Orion à une petite fille de 8 ans",
    "Passe-moi le chef",
    "Une idée de dessert rapide pour ce soir ?",
    "Reviens Jarvis",
    "C'est la fin du brief. Qu'est-ce que je t'ai demandé, et par quoi je commence ma journée ?",
]


def sh(*cmd: str) -> str:
    return subprocess.run(cmd, capture_output=True, text=True).stdout


def record(on: bool) -> None:
    subprocess.run(REC if on else REC + ["--stop-recording"], check=False)


def teardown() -> None:
    """Fin de démo : interface coupée, retour sur VS Code, veille réautorisée."""
    subprocess.run(["systemctl", "--user", "stop", "jarvis-interface"], check=False)
    subprocess.run(["omarchy-toggle-idle", "allow-idle"], capture_output=True, check=False)
    for c in json.loads(sh("hyprctl", "clients", "-j") or "[]"):
        if "vscode" in c.get("class", "").lower() or c.get("class", "").lower() in ("code", "code-oss"):
            sh("hyprctl", "dispatch", f'hl.dsp.focus({{ window = "address:{c["address"]}" }})')
            break


def run(phrase: str, timeout: float = 180) -> float:
    s = socket.socket(socket.AF_UNIX)
    s.connect(SOCK)
    s.settimeout(0.5)
    time.sleep(0.3)
    s.sendall(("say " + phrase + "\n").encode())
    t0, buf = time.time(), b""
    replied = speaking = False
    replied_at = quiet_since = None
    while time.time() - t0 < timeout:
        try:
            buf += s.recv(65536)
        except socket.timeout:
            pass
        while b"\n" in buf:
            line, buf = buf.split(b"\n", 1)
            try:
                m = json.loads(line)
            except ValueError:
                continue
            if m.get("t") == "text" and m.get("role") == "jarvis" and not replied:
                replied, replied_at = True, time.time()
            elif m.get("t") == "state" and replied:
                # Le silence ne compte qu'en veille / attente de suite :
                # pendant « thinking » (voix en préparation), on attend.
                if m["state"] == "speaking":
                    speaking, quiet_since = True, None
                elif m["state"] in ("followup", "idle"):
                    quiet_since = quiet_since or time.time()
                else:
                    quiet_since = None
        now = time.time()
        if replied and speaking and quiet_since and now - quiet_since > 3.0:
            break
        if replied and not speaking and now - replied_at > 25:  # réponse sans voix
            break
    s.close()
    return time.time() - t0


def main() -> None:
    start = int(sys.argv[1]) if len(sys.argv) > 1 else 1
    subprocess.run(["omarchy-toggle-idle", "stay-awake"], capture_output=True, check=False)
    subprocess.run(["pkill", "-f", "omarchy-screensaver"], check=False)
    subprocess.run(["systemctl", "--user", "start", "jarvis-interface"], check=False)
    time.sleep(4)
    record(True)
    time.sleep(2)
    try:
        for i, p in enumerate(STEPS, 1):
            if i < start:
                continue
            dt = run(p)
            print(f"{i:2d}/{len(STEPS)} {dt:5.1f}s  {p}", flush=True)
            time.sleep(3)
    finally:
        time.sleep(2)
        record(False)
        teardown()
    print("FIN", flush=True)


if __name__ == "__main__":
    main()
