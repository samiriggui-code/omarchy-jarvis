"""Banc de mesure de la voix (étape 5, palier 0) : enregistrer, sans que Jarvis ne parle.

Enregistre, en même temps, deux versions de chaque prise :
- « aec » : la source avec annulation d'écho (``jarvis_aec_source``), ce qu'entend Jarvis ;
- « brut » : le micro de la webcam sans traitement.
On pourra ainsi mesurer si la réduction de bruit de l'anti-écho fait baisser les scores
du mot de réveil (soupçon du diagnostic du 16 nov.).

Fichiers : ``~/.local/share/jarvis/banc-voix/`` (hors dépôt, le même que boucle/banc_reveil), WAV 16 kHz mono 16 bits.

Utilisation (à lancer par samir, dans un terminal, Jarvis arrêté) :
    jarvis banc verifier
    jarvis banc reveil --phrase "jarvis" --condition calme --nombre 20
    jarvis banc bruit --minutes 60 --condition tele
    jarvis banc bilan

Repris tel quel de gsms-octop (plugin voix-pc/banc.py), seuls le dossier et les libellés changent.
"""

from __future__ import annotations

import argparse
import array
import json
import math
import os
import shutil
import signal
import subprocess
import sys
import time
import wave
from datetime import datetime
from pathlib import Path

BANC = Path.home() / ".local/share/jarvis/banc-voix"
SOURCES = {
    "aec": "jarvis_aec_source",
    "brut": "alsa_input.usb-LGE_AN-VC500_Camera-02.analog-stereo",
}
TAUX = 16000
DUREE_PRISE_S = 3.0
NIVEAU_MIN = 300  # RMS sous lequel une prise est jugée vide (le seuil de parole de l'ancien Jarvis était 250)


# ── Audio ─────────────────────────────────────────────────────────────────


def niveau(chemin: Path) -> tuple[float, int]:
    """(RMS, crête) d'un WAV 16 bits mono."""
    with wave.open(str(chemin), "rb") as w:
        donnees = array.array("h", w.readframes(w.getnframes()))
    if not donnees:
        return 0.0, 0
    rms = math.sqrt(sum(x * x for x in donnees) / len(donnees))
    return rms, max(abs(x) for x in donnees)


def _demarrer(cible: str, chemin: Path) -> subprocess.Popen:
    chemin.parent.mkdir(parents=True, exist_ok=True)
    return subprocess.Popen(
        ["pw-record", "--target", cible, "--rate", str(TAUX), "--channels", "1", "--format", "s16", str(chemin)],
        stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE,
    )


def enregistrer(chemins: dict[str, Path], duree_s: float) -> None:
    """Enregistre toutes les sources en parallèle pendant `duree_s` secondes."""
    procs = {nom: _demarrer(SOURCES[nom], chemin) for nom, chemin in chemins.items()}
    try:
        time.sleep(duree_s)
    finally:
        for p in procs.values():
            p.send_signal(signal.SIGINT)  # pw-record ferme proprement l'en-tête WAV
        for nom, p in procs.items():
            try:
                p.wait(timeout=5)
            except subprocess.TimeoutExpired:
                p.kill()
            # pw-record rend 1 quand on l'arrête, même quand tout va bien : on juge sur le fichier.
            err = (p.stderr.read() if p.stderr else b"").decode(errors="replace").strip()
            chemin = chemins[nom]
            if err or not chemin.is_file() or chemin.stat().st_size <= 44:
                print(f"  ⚠ enregistrement « {nom} » : code {p.returncode} {err[:200] or 'fichier vide'}")


def bip(frequence: int = 880, duree_s: float = 0.15) -> None:
    """Petit bip de départ (joué hors anti-écho, il ne sera pas dans la prise : il précède l'enregistrement)."""
    n = int(TAUX * duree_s)
    pcm = array.array("h", (int(6000 * math.sin(2 * math.pi * frequence * i / TAUX)) for i in range(n)))
    chemin = BANC / ".bip.wav"
    chemin.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(chemin), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(TAUX)
        w.writeframes(pcm.tobytes())
    subprocess.run(["pw-play", str(chemin)], check=False, stderr=subprocess.DEVNULL)


def _journal(entree: dict) -> None:
    BANC.mkdir(parents=True, exist_ok=True)
    with (BANC / "journal.jsonl").open("a", encoding="utf-8") as f:
        f.write(json.dumps({"quand": datetime.now().isoformat(timespec="seconds"), **entree}, ensure_ascii=False) + "\n")


def _dossier(*parties: str) -> Path:
    return BANC.joinpath(*(p.strip().lower().replace(" ", "-") for p in parties))


# ── Commandes ─────────────────────────────────────────────────────────────


def verifier(_: argparse.Namespace) -> int:
    ok = True
    for outil in ("pw-record", "pw-play", "pactl"):
        if not shutil.which(outil):
            print(f"✗ {outil} introuvable")
            ok = False
    sources = subprocess.run(["pactl", "list", "short", "sources"], capture_output=True, text=True).stdout
    for nom, cible in SOURCES.items():
        present = cible in sources
        ok &= present
        print(f"{'✓' if present else '✗'} source « {nom} » : {cible}")
    actif = subprocess.run(["systemctl", "--user", "is-active", "jarvis-core"], capture_output=True, text=True).stdout.strip()
    if actif == "active":
        print("✗ Jarvis écoute encore : arrêtez-le pendant la séance")
        print("    systemctl --user stop jarvis-core      (et après : systemctl --user start jarvis-core)")
        ok = False
    else:
        print("✓ Jarvis est arrêté")
    if not ok:
        return 1
    print("\nEssai de 3 secondes : parlez normalement…")
    chemins = {nom: BANC / ".essai" / f"{nom}.wav" for nom in SOURCES}
    enregistrer(chemins, 3.0)
    for nom, chemin in chemins.items():
        rms, crete = niveau(chemin)
        print(f"  {nom:5} niveau {rms:6.0f}  crête {crete:6d}  {'✓' if rms >= NIVEAU_MIN else '⚠ très faible'}")
    return 0


def reveil(args: argparse.Namespace) -> int:
    dossier = _dossier("reveil", args.phrase, args.condition)
    deja = len(list((dossier / "aec").glob("*.wav"))) if (dossier / "aec").is_dir() else 0
    print(f"Mot de réveil « {args.phrase} », condition « {args.condition} » : {args.nombre} prises ({deja} déjà faites).")
    print("À chaque prise : Entrée, attendez le bip, dites la phrase normalement, comme à Jarvis.")
    print("Variez un peu : distance, ton, vitesse. « q » puis Entrée pour arrêter.\n")
    faites = 0
    while faites < args.nombre:
        n = deja + faites + 1
        if input(f"[{faites + 1}/{args.nombre}] Entrée pour enregistrer… ").strip().lower() == "q":
            break
        bip()
        chemins = {nom: dossier / nom / f"{n:03d}.wav" for nom in SOURCES}
        enregistrer(chemins, DUREE_PRISE_S)
        rms, _ = niveau(chemins["aec"])
        rms_brut, _ = niveau(chemins["brut"])
        if rms < NIVEAU_MIN and rms_brut < NIVEAU_MIN:
            print(f"  ⚠ rien entendu (niveau {rms:.0f}) : prise refaite")
            for c in chemins.values():
                c.unlink(missing_ok=True)
            continue
        print(f"  ✓ niveau aec {rms:.0f}, brut {rms_brut:.0f}")
        _journal({"type": "reveil", "phrase": args.phrase, "condition": args.condition, "prise": n,
                  "rms_aec": round(rms), "rms_brut": round(rms_brut)})
        faites += 1
    print(f"\n{faites} prises enregistrées dans {dossier}")
    return 0


def bruit(args: argparse.Namespace) -> int:
    debut = datetime.now().strftime("%Y%m%d-%H%M")
    dossier = _dossier("bruit", args.condition)
    print(f"Bruit du salon, condition « {args.condition} », {args.minutes} min. Vivez normalement :")
    print("télé, conversations, musique… mais sans dire « Jarvis ». Ctrl+C pour arrêter plus tôt.")
    chemins = {nom: dossier / nom / f"{debut}.wav" for nom in SOURCES}
    try:
        enregistrer(chemins, args.minutes * 60)
    except KeyboardInterrupt:
        print("\nArrêté.")
    rms, _ = niveau(chemins["aec"])
    with wave.open(str(chemins["aec"]), "rb") as w:
        duree = w.getnframes() / w.getframerate()
    print(f"✓ {duree / 60:.1f} min enregistrées (niveau moyen {rms:.0f}) dans {dossier}")
    _journal({"type": "bruit", "condition": args.condition, "minutes": round(duree / 60, 1), "rms_aec": round(rms)})
    return 0


def bilan(_: argparse.Namespace) -> int:
    if not BANC.is_dir():
        print("Rien d'enregistré pour l'instant.")
        return 0
    for type_ in ("reveil", "bruit"):
        racine = BANC / type_
        if not racine.is_dir():
            continue
        for dossier in sorted(p for p in racine.rglob("aec") if p.is_dir()):
            fichiers = list(dossier.glob("*.wav"))
            duree = 0.0
            abimes = 0
            for f in fichiers:
                try:
                    with wave.open(str(f), "rb") as w:
                        duree += w.getnframes() / w.getframerate()
                except (wave.Error, EOFError):
                    abimes += 1  # prise coupée (séance interrompue) : comptée à part, le banc la saute aussi
            etiquette = str(dossier.parent.relative_to(BANC))
            note = f"  ({abimes} abîmée{'s' if abimes > 1 else ''})" if abimes else ""
            print(f"{etiquette:40} {len(fichiers):4d} fichiers  {duree / 60:6.1f} min{note}")
    return 0


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description="Banc de mesure de la voix de Jarvis (palier 0).")
    sp = p.add_subparsers(dest="commande", required=True)
    sp.add_parser("verifier", help="vérifie les sources, que Jarvis est arrêté, et fait un essai de 3 s")
    r = sp.add_parser("reveil", help="enregistre des prises du mot de réveil")
    r.add_argument("--phrase", required=True, help="ex. « hey jarvis » ou « jarvis »")
    r.add_argument("--condition", default="calme", help="ex. calme, tele, loin, cuisine")
    r.add_argument("--nombre", type=int, default=25)
    b = sp.add_parser("bruit", help="enregistre le bruit du salon (fausses alertes)")
    b.add_argument("--minutes", type=float, default=60)
    b.add_argument("--condition", default="salon")
    sp.add_parser("bilan", help="ce qui a été enregistré")
    args = p.parse_args(argv)
    return {"verifier": verifier, "reveil": reveil, "bruit": bruit, "bilan": bilan}[args.commande](args)


if __name__ == "__main__":
    sys.exit(main())
