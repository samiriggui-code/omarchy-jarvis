"""Captures et vérifications de la vue Veille (lot 1, docs/claude/handoff/2026-12-21-veille-orbe/PROMPT.md).

Le HUD compilé (out/) est ouvert dans un Chromium sans écran, avec le vrai GPU, devant un faux Core (banc.py). La vue
Veille est ouverte par son bouton, puis : sans données, avec un message « veille_etat » d'essai, en mode démo, en
plongée, pendant une simulation, et sur un écran étroit. À chaque étape : une capture, et les règles du lot vérifiées
(une seule orbe 3D, « Aucune menace » sans données, le bandeau du mode démo).

    /usr/bin/python3 tests/banc_veille.py <dossier de sortie>
"""
from __future__ import annotations

import functools
import http.server
import json
import sys
import threading
import time
from pathlib import Path

ICI = Path(__file__).resolve().parent
sys.path.insert(0, str(ICI))
from banc import OUT, FauxCore  # noqa: E402
from banc_orbe import COMPTEUR, RELEVE, Chromium, capture  # noqa: E402

# Un état d'essai, au format du lot 2 : il vérifie le chemin du message, rien de plus.
ESSAI = {"t": "media", "kind": "veille_etat",
         "compteurs": {"lus": 3210, "ecartes": 3198, "relies": 12, "ouvertes": 1},
         "menaces": [{"id": "essai-1", "titre": "Menace d'essai", "resume": "Message veille_etat envoyé par le banc.", "etat": "analyse",
                      "confiance": 50, "cible": "banc", "signaux": [{"id": f"s{i}", "source": "Banc d'essai"} for i in range(6)]},
                     {"id": "essai-2", "titre": "Écartée (cachée)", "resume": "", "etat": "ecartee", "confiance": 10, "cible": "", "signaux": []},
                     {"id": "", "titre": "Sans id (refusée)", "etat": "analyse"}],
         "journal": [{"qui": "Banc", "quoi": "état d'essai envoyé"}]}

ETAT = """(() => {
const v = document.querySelector('[data-vue-veille]');
return {vue: !!v, demo: !!document.querySelector('[data-vue-veille][data-demo]'),
  toiles: [...document.querySelectorAll('canvas')].filter(c => c.isConnected && c.getBoundingClientRect().width > 0).length,
  orbeJarvis: document.querySelectorAll('[data-orbe]').length,
  rien: !!document.querySelector('.ve-rien'), fiche: document.querySelector('.ve-fiche h2')?.textContent || null,
  menaces: [...document.querySelectorAll('.ve-nom')].map(b => b.dataset.menace),
  chiffres: [...document.querySelectorAll('.ve-chiffres dd')].map(d => d.textContent),
  bandeau: document.querySelector('.ve-demo')?.textContent || null};
})()"""


def cliquer(c: Chromium, texte: str) -> bool:
    return bool(c.js(f"(() => {{ const b = [...document.querySelectorAll('button')].find(b => b.textContent.includes({json.dumps(texte)})); "
                     "if (b) b.click(); return !!b; })()"))


def etape(c: Chromium, sortie: Path, nom: str, attente: float, bilan: dict) -> dict:
    time.sleep(attente)
    e = c.js(ETAT) or {}
    capture(c, None, sortie / f"{nom}.png")
    bilan[nom] = e
    print(nom, json.dumps(e, ensure_ascii=False), flush=True)
    return e


def verifier(cond: bool, msg: str, erreurs: list[str]) -> None:
    if not cond:
        erreurs.append(msg)
        print("  ÉCHEC :", msg, flush=True)


def parcours(c: Chromium, core: FauxCore, sortie: Path, bilan: dict, erreurs: list[str]) -> None:
    verifier(cliquer(c, "OBSERVATOIRE") and cliquer(c, "Veille"), "Observatoire ou onglet Veille absent", erreurs)
    e = etape(c, sortie, "1-sans-donnees", 3, bilan)
    verifier(e.get("vue") and e.get("rien") and e.get("toiles") == 1 and e.get("orbeJarvis") == 0, "sans données : une seule orbe et « Aucune menace »", erreurs)
    verifier(set(e.get("chiffres") or []) == {"—"}, "sans données, pas de chiffre inventé", erreurs)

    core.send(ESSAI)
    e = etape(c, sortie, "2-message-essai", 3, bilan)
    verifier(e.get("menaces") == ["essai-1"] and not e.get("rien"), "veille_etat : une menace lue, l'écartée et la mal formée laissées", erreurs)
    verifier(e.get("chiffres", [None])[0] == "3\u202f210", "veille_etat : les compteurs du Core", erreurs)

    cliquer(c, "MODE DÉMO")
    e = etape(c, sortie, "3-demo-ensemble", 3, bilan)
    verifier(e.get("demo") and bool(e.get("bandeau")) and len(e.get("menaces") or []) == 7, "mode démo : bandeau et sept menaces", erreurs)
    c.js(COMPTEUR)
    time.sleep(4)
    r = c.js(RELEVE) or {}
    bilan["images_s_demo"] = round(r.get("n", 0) / 4, 1)

    cliquer(c, "PLONGER")
    e = etape(c, sortie, "4-plongee", 3, bilan)
    verifier(e.get("fiche") == "Identifiants exposés", "plonger : la première menace confirmée", erreurs)
    cliquer(c, "Suivante")
    e = etape(c, sortie, "5-suivante", 2.5, bilan)
    verifier(e.get("fiche") == "Nom de domaine imité", "suivante", erreurs)
    c.appel("Input.dispatchKeyEvent", {"type": "keyDown", "key": "Escape", "code": "Escape", "windowsVirtualKeyCode": 27})
    e = etape(c, sortie, "6-echap", 1.5, bilan)
    verifier(e.get("fiche") is None, "Échap revient à la vue d'ensemble", erreurs)

    cliquer(c, "SIMULER")
    etape(c, sortie, "7-simulation", 1.2, bilan)
    e = etape(c, sortie, "8-simulation-confirmee", 3.5, bilan)
    verifier(e.get("fiche") == "Fichier suspect téléchargé", "simulation : la menace arrive puis s'ouvre", erreurs)

    c.appel("Emulation.setDeviceMetricsOverride", {"width": 800, "height": 1000, "deviceScaleFactor": 1, "mobile": False})
    etape(c, sortie, "9-etroit-plongee", 3, bilan)
    c.appel("Emulation.clearDeviceMetricsOverride")

    cliquer(c, "QUITTER LA DÉMO")
    e = etape(c, sortie, "10-retour-donnees", 2, bilan)
    verifier(not e.get("demo") and e.get("menaces") == ["essai-1"], "quitter la démo : retour aux données du Core", erreurs)
    cliquer(c, "JARVIS")
    e = etape(c, sortie, "11-retour-jarvis", 2, bilan)
    verifier(not e.get("vue") and e.get("orbeJarvis") == 1, "retour à Jarvis : son orbe revient", erreurs)


def main() -> None:
    sortie = Path(sys.argv[1])
    sortie.mkdir(parents=True, exist_ok=True)
    core = FauxCore()
    h = functools.partial(type("Muet", (http.server.SimpleHTTPRequestHandler,), {"log_message": lambda *a: None}), directory=str(OUT))
    web = http.server.ThreadingHTTPServer(("127.0.0.1", 0), h)
    threading.Thread(target=web.serve_forever, daemon=True).start()
    c = Chromium()
    bilan: dict = {}
    erreurs: list[str] = []
    try:
        c.appel("Page.navigate", {"url": f"http://127.0.0.1:{web.server_address[1]}/?ws={core.port}"})
        t = time.time()
        while (not core.client or not c.js("!!document.querySelector('canvas')")) and time.time() - t < 20:
            time.sleep(0.2)
        time.sleep(2)
        parcours(c, core, sortie, bilan, erreurs)
    finally:
        c.fermer()
        web.shutdown()
    bilan["erreurs"] = erreurs
    (sortie / "bilan.json").write_text(json.dumps(bilan, ensure_ascii=False, indent=1), encoding="utf-8")
    print("OK" if not erreurs else f"{len(erreurs)} ÉCHEC(S)", flush=True)
    sys.exit(1 if erreurs else 0)


if __name__ == "__main__":
    main()
