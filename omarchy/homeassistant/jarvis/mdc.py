#!/usr/bin/env python3
"""Écran Samsung du salon (série DME, affichage pro) piloté en MDC — protocole Samsung des écrans professionnels, TCP 1515.

L'intégration « Samsung TV » de Home Assistant ne le voit pas : ce n'est pas une télé grand public (pas de port 8001/8002).
Usage :  mdc.py power [on|off] | volume [0-100] | muet [on|off] | source [hdmi1|hdmi2|hdmi3|hdmi4|dp|pc]
Sans valeur : lit l'état (ON/OFF, nombre, nom de source). Hôte : $MDC_HOST ou le fichier mdc_host à côté du script.
"""
import fcntl
import os
import socket
import sys
import time
from pathlib import Path

HOST = os.environ.get("MDC_HOST") or Path(__file__).with_name("mdc_host").read_text().strip()
SOURCES = {"pc": 0x14, "dvi": 0x18, "hdmi1": 0x21, "hdmi1_pc": 0x22, "hdmi2": 0x23, "hdmi2_pc": 0x24, "dp": 0x25,
           "hdmi3": 0x31, "hdmi3_pc": 0x32, "hdmi4": 0x33, "hdmi4_pc": 0x34, "tv": 0x40, "magicinfo": 0x60, "url": 0x63}
NOMS = {v: k for k, v in SOURCES.items()}


def mdc(cmd: int, data: bytes = b"") -> bytes:
    """Une question à la fois : l'écran ne tient qu'une connexion, et des requêtes simultanées (plusieurs capteurs au
    démarrage de Home Assistant) mélangeaient les réponses (« volume 35 » = le code de la source HDMI 2)."""
    body = bytes([cmd, 0, len(data)]) + data
    with open("/tmp/jarvis-mdc.lock", "w") as verrou:
        fcntl.flock(verrou, fcntl.LOCK_EX)
        with socket.create_connection((HOST, 1515), timeout=4) as s:
            s.sendall(b"\xAA" + body + bytes([sum(body) & 0xFF]))
            r = s.recv(64)
        time.sleep(0.15)   # l'écran referme sa session avant la question suivante
    # Réponse : AA FF id longueur « A » commande valeur… — « A » = accepté, et la commande doit être celle demandée.
    if len(r) < 7 or r[0] != 0xAA or r[4] != 0x41 or r[5] != cmd:
        raise ValueError(f"réponse inattendue ({r.hex(' ')})")
    return r[6:-1]


def main() -> None:
    quoi, val = sys.argv[1], (sys.argv[2].lower() if len(sys.argv) > 2 else None)
    if quoi == "power":
        r = mdc(0x11, b"" if val is None else bytes([1 if val in ("on", "1") else 0]))
        print("ON" if r[0] else "OFF")
    elif quoi == "volume":
        r = mdc(0x12, b"" if val is None else bytes([max(0, min(100, int(float(val))))]))
        print(r[0])
    elif quoi == "muet":
        r = mdc(0x13, b"" if val is None else bytes([1 if val in ("on", "1") else 0]))
        print("ON" if r[0] else "OFF")
    elif quoi == "source":
        r = mdc(0x14, b"" if val is None else bytes([SOURCES[val]]))
        print(NOMS.get(r[0], hex(r[0])))
    else:
        raise SystemExit(__doc__)


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError) as e:
        # Lecture : rien n'est affiché (Home Assistant garde « inconnu ») plutôt qu'une fausse valeur. Commande : échec visible.
        print(f"MDC : {e}", file=sys.stderr)
        sys.exit(1)
