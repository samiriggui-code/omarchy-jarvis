"""Smoke — le superviseur (`omarchy/bin/jarvis-superviseur`, cahier des charges §5.4 niveau 3), À BLANC.

Un dépôt git jetable (branche en service, une évolution, une évolution qui touche aux garde-fous) ; `systemctl`,
`docker`, `sudo` et `journalctl` sont remplacés dans le PATH par des pièges qui notent tout appel : le test prouve
qu'aucun n'est lancé, que le dossier n'a pas changé de branche, et que chaque étape (vérification, bac à sable,
signature avec la clé, bascule, surveillance de « Jarvis bureau prêt », retour arrière) se déroule et se trace.
La demande vocale est écrite par le vrai `forge.demander_evolution` (visage et « oui » simulés).

    cd core && python -m jarvis_core._smoke_superviseur
"""
from __future__ import annotations

import json
import logging
import os
import subprocess
import sys
import tempfile
from pathlib import Path

FAILS: list[str] = []
TMP = Path(tempfile.mkdtemp(prefix="jarvis-superviseur-"))
SCRIPT = Path(__file__).resolve().parents[2] / "omarchy/bin/jarvis-superviseur"
PIEGE = TMP / "appels-systeme.log"
DEPOT = TMP / "depot"
ETAT = TMP / "etat"
MEMOIRE = TMP / "decisions"
CLE = TMP / "cle-test"


def check(label: str, ok: bool, detail: str = "") -> None:
    print(("  OK  " if ok else "  ÉCHEC ") + label + (f" ({str(detail)[-400:]})" if detail and not ok else ""))
    if not ok:
        FAILS.append(label)


def git(*args: str) -> str:
    return subprocess.run(["git", "-C", str(DEPOT), *args], capture_output=True, text=True, check=True).stdout.strip()


def preparer() -> None:
    bin_ = TMP / "bin"
    bin_.mkdir()
    for cmd in ("systemctl", "docker", "sudo", "journalctl"):
        f = bin_ / cmd
        f.write_text(f'#!/bin/sh\necho "{cmd} $*" >> "{PIEGE}"\nexit 0\n')
        f.chmod(0o755)
    DEPOT.mkdir()
    git("init", "-q", "-b", "en-service")
    git("config", "user.email", "test@example.invalid")
    git("config", "user.name", "Test")
    (DEPOT / "core/jarvis_core/socle/securite").mkdir(parents=True)
    (DEPOT / "core/jarvis_core/socle/securite/critique.py").write_text("# garde-fou\n")
    (DEPOT / "core/jarvis_core/voix.py").write_text("VERSION = 1\n")
    git("add", "-A")
    git("commit", "-q", "-m", "en service")
    git("switch", "-q", "-c", "evolution")
    (DEPOT / "core/jarvis_core/voix.py").write_text("VERSION = 2\n")
    git("commit", "-qam", "évolution de la voix")
    git("switch", "-q", "en-service")
    git("switch", "-q", "-c", "touche-garde")
    (DEPOT / "core/jarvis_core/socle/securite/critique.py").write_text("# garde-fou affaibli\n")
    git("commit", "-qam", "affaiblit critique")
    git("switch", "-q", "en-service")
    CLE.write_text("cle-de-test-du-superviseur\n")
    (TMP / "journal-pret.txt").write_text("démarrage…\nJarvis bureau prêt · réveil=on\n")
    (TMP / "journal-muet.txt").write_text("démarrage…\nTraceback (most recent call last):\n")


def sup(*args: str, entree: str = "") -> tuple[int, str]:
    env = {**os.environ, "PATH": f"{TMP / 'bin'}:{os.environ['PATH']}", "JARVIS_SUPERVISEUR_ETAT": str(ETAT),
           "JARVIS_SUPERVISEUR_MEMOIRE": str(MEMOIRE), "JARVIS_SUPERVISEUR_CLE": str(CLE), "JARVIS_DEPOT": str(DEPOT)}
    r = subprocess.run([sys.executable, str(SCRIPT), *args, "--depot", str(DEPOT)], capture_output=True, text=True,
                       input=entree, env=env, timeout=60)
    return r.returncode, r.stdout + r.stderr


def memoire() -> list[str]:
    return [f.read_text(encoding="utf-8") for f in sorted(MEMOIRE.glob("*.md"))] if MEMOIRE.is_dir() else []


def demande_vocale(branche: str) -> dict:
    """La demande du propriétaire devant Jarvis, par le vrai garde-fou (visage et « oui » simulés)."""
    from jarvis_core.socle.config import foyer
    from jarvis_core.brain import forge as F
    from jarvis_core.socle.securite import critique
    from jarvis_core.socle.securite import owner_gate

    foyer.owner = lambda: "Samir"
    critique.visage_enregistre = lambda: True
    owner_gate.reset()
    critique.reset()
    r = F.demander_evolution(branche)
    critique.visage_vu("Samir")
    r = F.demander_evolution(branche)
    owner_gate.heard("oui")
    return F.demander_evolution(branche) if r.get("attente") else r


def main() -> int:
    logging.disable(logging.CRITICAL)
    for k in ("JARVIS_CRITIQUE_VISAGE", "JARVIS_CRITIQUE_VISAGE_S"):
        os.environ.pop(k, None)
    os.environ.update(JARVIS_SUPERVISEUR_ETAT=str(ETAT), JARVIS_DEPOT=str(DEPOT))
    from jarvis_core.brain import memory_feed

    memory_feed.JOURNAL = TMP / "journal-core"
    preparer()
    tete = git("rev-parse", "HEAD")

    print("1. Vérifier")
    code, out = sup("verifier", "evolution", "--a-blanc")
    check("verifier : la branche, son commit et ce qu'elle change", code == 0 and "évolution de la voix" in out
          and "voix.py" in out, out)
    (DEPOT / "core/jarvis_core/voix.py").write_text("VERSION = 99\n")
    code, out = sup("verifier", "evolution", "--a-blanc")
    check("dépôt sale : refus", code == 1 and "pas propre" in out, out)
    git("checkout", "--", ".")
    code, out = sup("verifier", "touche-garde", "--a-blanc")
    check("branche qui touche aux garde-fous : refus", code == 1 and "garde-fous" in out and "critique.py" in out, out)
    code, out = sup("verifier", "--inexistante", "--a-blanc")
    check("nom de branche douteux : refus", code != 0, out)
    code, out = sup("verifier", "fantome", "--a-blanc")
    check("branche inconnue : refus", code == 1 and "REFUS" in out, out)

    print("2. Bac à sable (à blanc : commandes affichées, pas lancées)")
    code, out = sup("bac", "evolution", "--a-blanc", "--bac-simule", "rouge")
    check("bac rouge : code 1", code == 1 and "ROUGE" in out, out)
    code, out = sup("signer", "evolution", "--a-blanc", "--sans-demande-vocale", "--code-simule", "123456", entree="123456\n")
    check("pas de signature sur un rapport rouge", code == 1 and "rouge" in out, out)
    code, out = sup("bac", "evolution", "--a-blanc")
    check("bac vert", code == 0 and "VERT" in out, out)
    check("…docker run plafonné, tests sans réseau, rien de lancé", "--network none" in out and "--cpus 2" in out
          and "(non lancée)" in out and "_smoke_critique" in out, out)

    print("3. Signer (à blanc : code lu sur l'entrée, clé de test)")
    code, out = sup("signer", "evolution", "--a-blanc", "--code-simule", "424242", entree="424242\n")
    check("sans demande vocale : refus", code == 1 and "demande vocale" in out, out)
    r = demande_vocale("evolution")
    check("demande vocale par le vrai garde-fou (visage + « oui »)", r.get("ok"), r)
    d = json.loads((ETAT / "demandes/evolution.json").read_text())
    check("…la demande porte le commit de la branche", d["commit"] == git("rev-parse", "evolution"))
    code, out = sup("signer", "evolution", "--a-blanc", "--code-simule", "424242", entree="999999\n")
    check("code faux : rien n'est signé", code == 1 and "code faux" in out and not (ETAT / "jetons").exists(), out)
    code, out = sup("signer", "evolution", "--a-blanc", "--code-simule", "424242", entree="424242\n")
    jetons = list((ETAT / "jetons").glob("*.json")) if (ETAT / "jetons").is_dir() else []
    check("code juste : jeton écrit", code == 0 and len(jetons) == 1, out)
    j = json.loads(jetons[0].read_text()) if jetons else {}
    check("le jeton est un HMAC, marqué à blanc, avec la demande vocale", len(j.get("hmac", "")) == 64 and j.get("a_blanc")
          and j.get("demande_vocale"))

    print("4. Appliquer : bascule, redémarrage, surveillance de « Jarvis bureau prêt » (30 s)")
    code, out = sup("appliquer", "evolution", "--a-blanc", "--journal-simule", str(TMP / "journal-pret.txt"))
    check("Core prêt : code 0", code == 0 and "le Core est prêt sur evolution" in out, out)
    check("…git switch et systemctl restart affichés, non lancés",
          "switch evolution   (non lancée)" in out and "systemctl --user restart jarvis-core   (non lancée)" in out, out)
    check("…le dossier n'a PAS changé de branche", git("rev-parse", "HEAD") == tete
          and git("symbolic-ref", "--short", "HEAD") == "en-service")
    code, out = sup("appliquer", "evolution", "--a-blanc",
                    "--journal-simule", f"{TMP / 'journal-muet.txt'},{TMP / 'journal-pret.txt'}")
    check("pas de « prêt » : retour arrière (code 2)", code == 2 and "retour à en-service" in out, out)
    check("…retour à la branche précédente et nouveau redémarrage",
          "switch en-service   (non lancée)" in out and out.count("systemctl --user restart") == 2, out)
    check("…le retour arrière est tracé dans la mémoire", any("RETOUR ARRIÈRE" in t and "Core prêt" in t for t in memoire()))

    print("5. Le jeton ne se fabrique pas")
    jf = jetons[0]
    faux = {**j, "hmac": "0" * 64}
    jf.write_text(json.dumps(faux))
    code, out = sup("appliquer", "evolution", "--a-blanc", "--journal-simule", str(TMP / "journal-pret.txt"))
    check("HMAC faux : refus", code == 1 and "signature invalide" in out, out)
    jf.write_text(json.dumps(j))
    code, out = sup("appliquer", "evolution", "--journal-simule", str(TMP / "journal-pret.txt"))
    check("options de simulation hors --a-blanc : refusées", code == 2 and "à blanc" in out, out)
    code, out = sup("appliquer", "evolution")
    check("un vrai passage refuse le jeton d'un essai à blanc (avant toute commande)",
          code == 1 and "essai à blanc" in out, out)
    git("switch", "-q", "evolution")
    (DEPOT / "core/jarvis_core/voix.py").write_text("VERSION = 3\n")
    git("commit", "-qam", "retouche après signature")
    git("switch", "-q", "en-service")
    code, out = sup("appliquer", "evolution", "--a-blanc", "--journal-simule", str(TMP / "journal-pret.txt"))
    check("branche modifiée après la signature : refus", code == 1 and "REFUS" in out, out)

    print("6. Traces et pièges")
    lignes = [json.loads(l) for l in (ETAT / "journal.jsonl").read_text().splitlines()]
    etapes = {l["etape"] for l in lignes}
    check("journal du superviseur : verifier, bac, signer, appliquer, pret, retour, refus",
          {"verifier", "bac", "signer", "appliquer", "pret", "retour", "refus"} <= etapes, etapes)
    check("bac, signature, bascule et retour : tous à blanc (les vrais passages se sont arrêtés à la vérification)",
          all(l["a_blanc"] for l in lignes if l["etape"] in ("bac", "signer", "appliquer", "pret", "retour")))
    textes = memoire()
    check("mémoire : bac, signature, bascule, évolution, retour arrière",
          all(any(m in t for t in textes) for m in ("bac à sable de la branche", "a signé l'évolution du Core",
                                                     "bascule du Core", "évolution du Core en service", "RETOUR ARRIÈRE")))
    check("AUCUNE commande système lancée (systemctl, docker, sudo, journalctl)", not PIEGE.exists(),
          PIEGE.read_text() if PIEGE.exists() else "")
    check("le dossier est toujours sur en-service, propre", git("symbolic-ref", "--short", "HEAD") == "en-service"
          and not git("status", "--porcelain"))

    print(f"\n{'ÉCHECS : ' + ', '.join(FAILS) if FAILS else 'Tout est bon.'}")
    return 1 if FAILS else 0


if __name__ == "__main__":
    raise SystemExit(main())
