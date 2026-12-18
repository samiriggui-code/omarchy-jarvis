"""HUD : le crédit ElevenLabs vient de l'API, jamais d'un faux chiffre (§2.5 de la passation du 2/11).

Un faux serveur HTTP local joue `GET /v1/user/subscription` ; le test passe par le vrai point
d'entrée du HUD (`surfaces.uifeed._voice`) : lecture, cache 10 min, relecture après une synthèse,
« non configuré » sans clé, erreur sans nombres.

Usage (depuis core/, venv) :
  python -m jarvis_core._smoke_hud_voix
"""
from __future__ import annotations

import json
import os
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


def check(label: str, cond: bool, detail: str = "") -> None:
    status = "OK" if cond else "FAIL"
    suffix = f" — {detail}" if detail else ""
    print(f"  [{status}] {label}{suffix}")
    if not cond:
        raise SystemExit(1)


class _Faux(BaseHTTPRequestHandler):
    appels: list[str] = []
    cles: list[str] = []
    reponse: dict[str, Any] = {}
    code = 200

    def do_GET(self) -> None:  # noqa: N802
        type(self).appels.append(self.path)
        type(self).cles.append(self.headers.get("xi-api-key") or "")
        corps = json.dumps(type(self).reponse).encode()
        self.send_response(type(self).code)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(corps)

    def log_message(self, *_: Any) -> None:
        pass


def main() -> None:
    from jarvis_core import usage
    from jarvis_core.surfaces import uifeed
    from jarvis_core.connexions.elevenlabs import client as elevenlabs

    serveur = ThreadingHTTPServer(("127.0.0.1", 0), _Faux)
    threading.Thread(target=serveur.serve_forever, daemon=True).start()
    usage.ELEVENLABS_API = f"http://127.0.0.1:{serveur.server_address[1]}"
    ancienne = os.environ.get("ELEVENLABS_API_KEY")
    try:
        print("\n-- clé présente : lecture de l'abonnement --")
        os.environ["ELEVENLABS_API_KEY"] = "cle-de-test"
        _Faux.reponse = {"character_count": 187_700, "character_limit": 218_100, "tier": "creator",
                         "status": "active", "next_character_count_reset_unix": 1_796_000_000}
        uifeed._voice_cache = (0.0, None)
        v = uifeed._voice()
        check("route /v1/user/subscription", _Faux.appels[-1:] == ["/v1/user/subscription"], str(_Faux.appels))
        check("clé envoyée en xi-api-key", _Faux.cles[-1] == "cle-de-test")
        check("chiffres de l'API", v.get("used") == 187_700 and v.get("limit") == 218_100, str(v))
        check("remise à zéro et statut", v.get("reset") == 1_796_000_000 and v.get("status") == "active"
              and v.get("tier") == "creator", str(v))

        print("\n-- cache : pas de relecture avant 10 min, sauf après une synthèse --")
        n = len(_Faux.appels)
        uifeed._voice()
        check("relu du cache", len(_Faux.appels) == n)
        elevenlabs._synthese_faite()
        uifeed._voice()
        check("synthèse récente, moins de 30 s : pas encore relu", len(_Faux.appels) == n)
        t, val = uifeed._voice_cache
        uifeed._voice_cache = (t - uifeed.VOIX_APRES_SYNTHESE_S - 1, val)
        _Faux.reponse = {**_Faux.reponse, "character_count": 188_000}
        v = uifeed._voice()
        check("synthèse faite : crédit relu", len(_Faux.appels) == n + 1 and v.get("used") == 188_000, str(v))
        n = len(_Faux.appels)
        t, val = uifeed._voice_cache
        uifeed._voice_cache = (t - uifeed.VOIX_RELECTURE_S - 1, val)
        uifeed._voice()
        check("10 min passées : crédit relu", len(_Faux.appels) == n + 1)

        print("\n-- API en échec : aucun chiffre --")
        _Faux.code, _Faux.reponse = 500, {"detail": "panne"}
        uifeed._voice_cache = (0.0, None)
        v = uifeed._voice()
        check("erreur signalée, sans nombres", v.get("configured") is True and "error" in v
              and "used" not in v and "limit" not in v, str(v))

        print("\n-- sans clé : « non configuré » --")
        _Faux.code = 200
        os.environ.pop("ELEVENLABS_API_KEY", None)
        orig = elevenlabs.ENV_PATH
        elevenlabs.ENV_PATH = Path("/nonexistent/.env")
        try:
            uifeed._voice_cache = (0.0, None)
            n = len(_Faux.appels)
            v = uifeed._voice()
        finally:
            elevenlabs.ENV_PATH = orig
        check("configured: False, sans chiffres", v == {"configured": False}, str(v))
        check("aucun appel réseau sans clé", len(_Faux.appels) == n)
    finally:
        serveur.shutdown()
        if ancienne is None:
            os.environ.pop("ELEVENLABS_API_KEY", None)
        else:
            os.environ["ELEVENLABS_API_KEY"] = ancienne
    print("\n_smoke_hud_voix : OK")


if __name__ == "__main__":
    t0 = time.monotonic()
    main()
    print(f"({time.monotonic() - t0:.1f} s)")
