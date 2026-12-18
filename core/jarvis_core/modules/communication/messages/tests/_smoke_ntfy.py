"""Notifications ntfy (13/10) : un faux serveur ntfy local reçoit ce que Jarvis enverrait au téléphone.

Aucun appel au vrai serveur (qui n'existe pas encore) : `JARVIS_NTFY_URL` pointe sur 127.0.0.1.

    cd core && .venv/bin/python -m jarvis_core.tests ntfy
"""
from __future__ import annotations

import asyncio
import json
import logging
import os
import tempfile
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

FAILS: list[str] = []
RECU: list[dict] = []


def check(label: str, ok: bool, detail: str = "") -> None:
    print(("  OK  " if ok else "  ÉCHEC ") + label + (f" ({detail})" if detail and not ok else ""))
    if not ok:
        FAILS.append(label)


class Faux(BaseHTTPRequestHandler):
    def _recevoir(self) -> None:
        n = int(self.headers.get("Content-Length") or 0)
        RECU.append({"methode": self.command, "chemin": self.path, "entetes": dict(self.headers),
                     "corps": self.rfile.read(n)})
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(json.dumps({"id": f"m{len(RECU)}"}).encode())

    do_POST = do_PUT = _recevoir

    def log_message(self, *_a) -> None:
        pass


def main() -> int:
    logging.disable(logging.CRITICAL)
    serveur = HTTPServer(("127.0.0.1", 0), Faux)
    threading.Thread(target=serveur.serve_forever, daemon=True).start()
    url = f"http://127.0.0.1:{serveur.server_port}/jarvis-test"
    from jarvis_core.modules.communication.messages import ntfy_tools as N

    print("1. Sans réglage : rien ne part")
    os.environ.pop("JARVIS_NTFY_URL", None)
    ok, raison = N.envoyer("Titre", "Bonjour")
    check("pas disponible, pas envoyé, raison claire", not N.disponible() and not ok and "pas encore en place" in raison, raison)
    check("aucune requête", not RECU)

    print("2. Avec le serveur : en-têtes, jeton, filtrage")
    os.environ["JARVIS_NTFY_URL"], os.environ["JARVIS_NTFY_TOKEN"] = url, "tk_jeton_de_test"
    ok, raison = N.envoyer("Mission · IchiVol", "La synthèse est prête.", priorite=4, tags=["robot"], lien="https://exemple.fr",
                           boutons=[("Ouvrir", "https://exemple.fr/a")])
    r = RECU[-1] if RECU else {}
    e = r.get("entetes", {})
    check("envoyé en POST sur le sujet", ok and r.get("methode") == "POST" and r.get("chemin") == "/jarvis-test", raison)
    check("titre, priorité, tags, lien", e.get("Title") and e.get("Priority") == "4" and e.get("Tags") == "robot"
          and e.get("Click") == "https://exemple.fr", str(e))
    check("bouton « view »", e.get("Actions") == "view, Ouvrir, https://exemple.fr/a", str(e.get("Actions")))
    check("jeton en Bearer", e.get("Authorization") == "Bearer tk_jeton_de_test")
    check("titre accentué encodé (RFC 2047) sans casser l'en-tête", "=?UTF-8?B?" in e.get("Title", "") or e.get("Title") == "Mission · IchiVol")
    check("corps = message", r.get("corps") == "La synthèse est prête.".encode())
    secret = "sk-ant-api03-" + "A" * 40
    N.envoyer("Clé", f"voici la clé {secret} pour toi")
    check("un secret n'est jamais envoyé", secret.encode() not in RECU[-1]["corps"], RECU[-1]["corps"][:80].decode(errors="replace"))

    def _decode(v: str) -> str:            # en-tête hors ASCII : RFC 2047 (UTF-8), comme ntfy le décode
        from email.header import decode_header

        return "".join(b.decode(c or "utf-8") if isinstance(b, bytes) else b for b, c in decode_header(v))

    print("3. Image jointe")
    with tempfile.TemporaryDirectory() as d:
        img = Path(d) / "capture.png"
        img.write_bytes(b"\x89PNG faux")
        ok, _ = N.envoyer("Capture", "La caméra du salon", image=str(img))
        r = RECU[-1]
        check("PUT avec le fichier en corps et le message en en-tête", ok and r["methode"] == "PUT" and r["corps"] == b"\x89PNG faux"
              and r["entetes"].get("Filename") == "capture.png" and "caméra" in _decode(r["entetes"].get("Message", "")).lower())
    ok, raison = N.envoyer("Capture", "x", image="/nexiste/pas.png")
    check("image absente : refus clair", not ok and "introuvable" in raison)

    print("4. Limite de débit")
    N._DERNIERS.clear()
    resultats = [N.envoyer("t", f"message {i}")[0] for i in range(N.LIMITE_PAR_MINUTE + 2)]
    check(f"{N.LIMITE_PAR_MINUTE} par minute au plus", resultats.count(True) == N.LIMITE_PAR_MINUTE, str(resultats))
    N._DERNIERS.clear()

    print("5. L'outil et les missions")
    from jarvis_core.modules.communication.messages import ntfy_tools

    ntfy_tools._child = lambda: True
    sortie = asyncio.run(ntfy_tools.notifier.handler({"message": "coucou"}))
    check("un enfant ne notifie pas", "enfant" in json.dumps(sortie, ensure_ascii=False))
    ntfy_tools._child = lambda: False
    n = len(RECU)
    sortie = asyncio.run(ntfy_tools.notifier.handler({"titre": "Courses", "message": "lait, pain"}))
    check("l'outil envoie", len(RECU) == n + 1 and "envoyée" in json.dumps(sortie, ensure_ascii=False))
    from jarvis_core.brain import missions as M

    m = M.Mission(id="t1", titre="Synthèse IchiVol", consigne="x") if "id" in M.Mission.__dataclass_fields__ else None
    if m is not None:
        m.etat, m.resultat = M.TERMINEE, "Trois points clés."
        n = len(RECU)
        check("une mission finie passe par ntfy quand il est en place", M._ntfy(m) and len(RECU) == n + 1
              and b"Synth" in RECU[-1]["entetes"].get("Title", "").encode() + RECU[-1]["corps"])
    os.environ.pop("JARVIS_NTFY_URL", None)
    os.environ.pop("JARVIS_NTFY_TOKEN", None)
    serveur.shutdown()
    print(f"\n{'ÉCHECS : ' + ', '.join(FAILS) if FAILS else 'Tout est bon.'}")
    return 1 if FAILS else 0


if __name__ == "__main__":
    raise SystemExit(main())
