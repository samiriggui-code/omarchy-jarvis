"""Code importé au premier usage (13/10, cahier des charges §5.6, étage 4).

Les modules lourds (caméra, mediapipe, FreeCAD, documents, navigateur, SQLAlchemy, SDK Claude pour la veille
WhatsApp et les approbations Autark) ne doivent pas être chargés par le démarrage du Core, mais bien par l'outil
qui s'en sert, à son premier appel. Sans caméra, sans micro, sans réseau, sans lancer Jarvis : les vérifications
« au démarrage » tournent chacune dans un interpréteur neuf (sys.modules vierge). Bilan chiffré :
docs/mesures/imports-differes-2026-10-13.md.

    cd core && .venv/bin/python -m jarvis_core._smoke_imports_differes
"""
from __future__ import annotations

import ast
import json
import logging
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

FAILS: list[str] = []
CORE = Path(__file__).resolve().parents[1]

# Jamais chargés par l'import des outils ni par le démarrage du bureau.
LOURDS = ["cv2", "mediapipe", "FreeCAD", "docx", "openpyxl", "playwright", "PIL", "sqlalchemy", "onnxruntime",
          "openwakeword", "sounddevice", "torch", "scipy", "pypdf", "pptx"]
# Le chemin du démarrage réel : main() → DesktopCore → DesktopAgent.start() (imports seulement, rien n'est lancé).
DEMARRAGE = ["jarvis_core", "jarvis_core.desktop_core", "jarvis_core.desktop.agent", "jarvis_core.brain",
             "jarvis_core.modules.satellites.registre.devices", "jarvis_core.socle.securite.policy", "jarvis_core.socle.moteur.providers", "jarvis_core.voice",
             "jarvis_core.connexions.elevenlabs.client", "jarvis_core.modules.satellites.satellite_salon.salon_gateway", "jarvis_core.modules.satellites.satellite_salon.salon_ingest",
             "jarvis_core.socle.moteur.agent_sdk", "jarvis_core.socle.util.ui_hook", "jarvis_core.surfaces.uifeed",
             "jarvis_core.desktop.proactive", "jarvis_core.desktop.wa_approvals", "jarvis_core.brain.memory_feed",
             "jarvis_core.socle.util.workspaces", "jarvis_core.desktop.cycle", "jarvis_core.brain.fil",
             "jarvis_core.brain.palace", "jarvis_core.desktop.gestures_cam", "jarvis_core.desktop.awake",
             # chargés par le veilleur et le fil du bureau dès le démarrage (14/10 : evenements importait le SDK, 3 s bloquées)
             "jarvis_core.brain.evenements", "jarvis_core.brain.decouverte", "jarvis_core.modules.famille.ecole.revisions",
             "jarvis_core.surfaces.mcp_acces",
             # la configuration unique et les secrets, posés par run() avant tout le reste (2/11)
             "jarvis_core.socle.config.config", "jarvis_core.socle.config.secrets", "jarvis_core.surfaces.reglages_http",
             # les bots Telegram et Discord, lancés par start_background (3/11)
             "jarvis_core.messageries", "jarvis_core.messageries.telegram", "jarvis_core.messageries.discord"]


def check(label: str, ok: bool, detail: str = "") -> None:
    print(("  OK  " if ok else "  ÉCHEC ") + label + (f" ({detail})" if detail and not ok else ""))
    if not ok:
        FAILS.append(label)


def _neuf(modules: list[str], cherches: list[str]) -> dict[str, bool]:
    """Importe `modules` dans un interpréteur neuf ; rend, pour chaque nom cherché, s'il est dans sys.modules."""
    code = ("import importlib, json, sys\n"
            f"for m in {modules!r}: importlib.import_module(m)\n"
            f"print(json.dumps({{c: c in sys.modules for c in {cherches!r}}}))")
    env = {**os.environ, "PYTHONPATH": str(CORE)}
    out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, env=env, cwd=CORE, timeout=120)
    if out.returncode != 0:
        raise RuntimeError(out.stderr.strip().splitlines()[-1] if out.stderr.strip() else f"code {out.returncode}")
    return json.loads(out.stdout.strip().splitlines()[-1])


def _absents(label: str, modules: list[str], cherches: list[str]) -> None:
    try:
        vus = _neuf(modules, cherches)
    except Exception as exc:  # noqa: BLE001
        check(label, False, str(exc))
        return
    presents = [c for c, v in vus.items() if v]
    check(label, not presents, "chargés : " + ", ".join(presents))


def _source_de(nom: str) -> Path:
    """Le fichier réel d'un module d'outils : il vit dans modules/<destination>/<module>/ (étape 1 de la refonte du 5/11 :
    plus de renvoi `jarvis_core.brain.<nom>`). Trouvé par son nom de fichier, sans l'importer."""
    trouves = sorted((Path(__file__).parent / "modules").glob(f"*/*/{nom}.py"))
    assert len(trouves) == 1, f"{nom} : {len(trouves)} fichier(s) dans modules/"
    return trouves[0]


def _importe_dans_une_fonction(fichier: Path, fonction: str, module: str) -> bool:
    """`module` est importé DANS `fonction` (premier usage) et pas en tête du fichier."""
    arbre = ast.parse(fichier.read_text(encoding="utf-8"))

    def noms(noeuds) -> set[str]:
        vus: set[str] = set()
        for n in noeuds:
            for s in ast.walk(n):
                if isinstance(s, ast.Import):
                    vus |= {a.name.split(".")[0] for a in s.names}
                elif isinstance(s, ast.ImportFrom) and s.module and not s.level:
                    vus.add(s.module.split(".")[0])
        return vus

    en_tete = noms([n for n in arbre.body if isinstance(n, (ast.Import, ast.ImportFrom))])
    fonctions = [n for n in ast.walk(arbre) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and n.name == fonction]
    return module not in en_tete and any(module in noms([f]) for f in fonctions)


def main() -> int:
    logging.disable(logging.CRITICAL)

    print("1. Au démarrage : rien de lourd")
    _absents("import des outils (omarchy_tools) et du bureau (desktop.agent)",
             ["jarvis_core.brain.omarchy_tools", "jarvis_core.desktop.agent"], LOURDS)
    _absents("chemin du démarrage (DesktopCore → DesktopAgent.start) : ni SDK Claude, ni outils, ni SQLAlchemy",
             DEMARRAGE, LOURDS + ["claude_agent_sdk", "mcp", "jarvis_core.brain.omarchy_tools",
                                  "jarvis_core.modules.dev.sessions.autark_tools", "jarvis_core.modules.communication.messages.whatsapp_tools"])
    _absents("les bots de messagerie : ni SDK Claude ni websockets avant la connexion de Discord",
             ["jarvis_core.messageries", "jarvis_core.messageries.telegram", "jarvis_core.messageries.discord"],
             ["claude_agent_sdk", "websockets", "jarvis_core.brain.omarchy_tools"])
    _absents("la voix (profils) ne charge plus SQLAlchemy", ["jarvis_core.voice"], ["sqlalchemy", "jarvis_core.auth.user_manager"])

    print("2. Au premier usage : chaque outil importe ce dont il a besoin")
    import numpy as np

    from jarvis_core.modules.corps.vision import camera_tools
    jpeg = camera_tools._jpeg(np.zeros((8, 8, 3), dtype=np.uint8))
    check("caméra : _jpeg importe cv2 et encode", "cv2" in sys.modules and jpeg[:2] == b"\xff\xd8")

    from jarvis_core.modules.bureau.bureautique import office_tools
    with tempfile.TemporaryDirectory() as tmp:
        office_tools._build_docx({"title": "Essai", "body": "Bonjour."}, Path(tmp) / "essai.docx")
        check("Word : _build_docx importe docx", "docx" in sys.modules and (Path(tmp) / "essai.docx").exists())
        office_tools._write_sheet(Path(tmp) / "essai.xlsx", "Feuille", ["a"], [[1]], False, False)
        check("Excel : _write_sheet importe openpyxl", "openpyxl" in sys.modules and (Path(tmp) / "essai.xlsx").exists())

    brain = CORE / "jarvis_core" / "brain"
    desktop = CORE / "jarvis_core" / "desktop"
    check("gestes : mediapipe et cv2 importés dans la boucle de la caméra (_loop)",
          _importe_dans_une_fonction(desktop / "gestures_cam.py", "_loop", "mediapipe")
          and _importe_dans_une_fonction(desktop / "gestures_cam.py", "_loop", "cv2"))
    check("navigateur : playwright importé à l'ouverture de la page (_page)",
          _importe_dans_une_fonction(_source_de("browser_tools"), "_page", "playwright"))
    # 2/11 : les modèles d'écoute sont chargés une fois dans _modeles (gardés à chaque réouverture du flux, défaut 5).
    check("micro : openwakeword importé dans _modeles, sounddevice dans _listen_forever",
          _importe_dans_une_fonction(desktop / "agent.py", "_modeles", "openwakeword")
          and _importe_dans_une_fonction(desktop / "agent.py", "_listen_forever", "sounddevice"))

    print("3. Ce qui a été rendu paresseux le 13/10")
    from jarvis_core.desktop import wa_approvals
    avant = "jarvis_core.modules.dev.sessions.autark_tools" in sys.modules
    api, _ = wa_approvals._conf()
    check("approbations Autark : _conf importe autark_tools au premier appel",
          "jarvis_core.modules.dev.sessions.autark_tools" in sys.modules and api.startswith("http"), f"déjà là={avant}, api={api}")
    check("approbations Autark : _get et _conf restent remplaçables (mêmes noms)",
          callable(wa_approvals._get) and wa_approvals._get.__module__ == wa_approvals.__name__)

    import asyncio
    from jarvis_core.desktop import agent as A
    vu: dict[str, bool] = {}

    async def veille() -> None:
        t = asyncio.ensure_future(A._whatsapp_keeper())
        for _ in range(200):                       # la veille dort 45 s après l'import : on l'arrête dès l'import fait
            if "jarvis_core.modules.communication.messages.whatsapp_tools" in sys.modules:
                break
            await asyncio.sleep(0.05)
        vu["importe"] = "jarvis_core.modules.communication.messages.whatsapp_tools" in sys.modules
        vu["tourne"] = not t.done()
        t.cancel()

    asyncio.run(veille())
    check("veille WhatsApp : whatsapp_tools importé hors de la boucle, puis keeper() démarre",
          vu.get("importe") and vu.get("tourne"), str(vu))

    from jarvis_core import auth, db
    from jarvis_core.auth import UserManager
    check("auth : UserManager importé à la demande (SQLAlchemy chargé à ce moment)",
          UserManager.__name__ == "UserManager" and "sqlalchemy" in sys.modules and auth.UserManager is UserManager)
    from jarvis_core.db import session_scope
    check("db : session_scope importé à la demande", callable(session_scope) and db.session_scope is session_scope)
    try:
        auth.n_existe_pas  # noqa: B018
        check("auth : un nom inconnu lève toujours AttributeError", False)
    except AttributeError:
        check("auth : un nom inconnu lève toujours AttributeError", True)

    print("4. Le serveur du salon ne fait plus de recherche DNS inverse")
    from http.server import BaseHTTPRequestHandler

    from jarvis_core.modules.satellites.satellite_salon.salon_ingest import _Server
    t0 = time.perf_counter()
    srv = _Server(("0.0.0.0", 0), BaseHTTPRequestHandler)
    duree = time.perf_counter() - t0
    srv.server_close()
    check("liaison sur 0.0.0.0 en moins d'une seconde (getfqdn évité)", duree < 1.0, f"{duree:.2f} s")
    check("server_name et server_port renseignés", srv.server_name == "0.0.0.0" and srv.server_port > 0)

    print(f"\n{'ÉCHECS : ' + ', '.join(FAILS) if FAILS else 'Tout est bon.'}")
    return 1 if FAILS else 0


if __name__ == "__main__":
    raise SystemExit(main())
