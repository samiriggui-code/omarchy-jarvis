"""Test : besoins, santé et découverte des modules (socle/registre/modules_sante.py, étapes 2 à 4 de la refonte, 3/11).

Aucun trousseau réel ni fichier de l'utilisateur : trousseau en mémoire, HOME et JARVIS_CONFIG factices. Le Home
Assistant est un faux serveur local (le vrai test du jeton, `secrets.tester`, l'interroge) ; l'annonce mDNS est simulée.
Les vrais points d'entrée : les manifestes du registre, `modules_sante.tester` / `decouvrir`, et les routes HTTP de la
page Paramètres (`surfaces/reglages_http.py`, avec leur contrôle de jeton).

    cd core && .venv/bin/python -m jarvis_core._smoke_modules_sante
"""
from __future__ import annotations

import asyncio
import json
import os
import sys
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib import error, request

TMP = Path(tempfile.mkdtemp(prefix="jarvis-modules-sante-"))
os.environ["HOME"] = str(TMP)
os.environ["JARVIS_CONFIG"] = str(TMP / "cfg/jarvis.toml")
for k in [k for k in os.environ if k.startswith("JARVIS_") and k != "JARVIS_CONFIG"]:
    del os.environ[k]
for k in ("ELEVENLABS_API_KEY", "GITHUB_TOKEN", "ANTHROPIC_API_KEY", "OPENROUTER_API_KEY"):
    os.environ.pop(k, None)

import keyring  # noqa: E402
from keyring.backend import KeyringBackend  # noqa: E402


class Memoire(KeyringBackend):
    priority = 1  # type: ignore[assignment]

    def __init__(self) -> None:
        super().__init__()
        self.d: dict[tuple[str, str], str] = {}

    def get_password(self, service: str, username: str) -> str | None:
        return self.d.get((service, username))

    def set_password(self, service: str, username: str, password: str) -> None:
        self.d[(service, username)] = password

    def delete_password(self, service: str, username: str) -> None:
        self.d.pop((service, username), None)


keyring.set_keyring(Memoire())           # AVANT tout appel : jamais le trousseau réel

ECHECS: list[str] = []
BON = "ha-jeton-de-test"
APPELS: list[str] = []


def check(nom: str, ok: bool, detail: str = "") -> None:
    print(("  OK  " if ok else "  ÉCHEC  ") + nom + (f" — {detail}" if detail and not ok else ""))
    if not ok:
        ECHECS.append(nom)


class _FauxHA(BaseHTTPRequestHandler):
    def log_message(self, *a: object) -> None:
        pass

    def do_GET(self) -> None:  # noqa: N802
        APPELS.append(self.path)
        code = 200 if self.headers.get("Authorization") == f"Bearer {BON}" else 401
        self.send_response(code)
        self.send_header("Content-Length", "2")
        self.end_headers()
        self.wfile.write(b"{}")


def _appel(port: int, chemin: str, corps: dict | None = None, jeton: str | None = None) -> tuple[int, dict]:
    h = {"Host": f"127.0.0.1:{port}", "Origin": "http://127.0.0.1:8768"}
    data = None
    if corps is not None:
        data = json.dumps(corps).encode()
        h["Content-Type"] = "application/json"
        if jeton:
            h["X-Jarvis-Jeton"] = jeton
    req = request.Request(f"http://127.0.0.1:{port}{chemin}", data=data, headers=h, method="POST" if data else "GET")
    try:
        with request.urlopen(req, timeout=15) as r:
            return r.status, json.loads(r.read() or b"{}")
    except error.HTTPError as exc:
        return exc.code, json.loads(exc.read() or b"{}")


def main() -> int:
    t0 = time.monotonic()
    ha = ThreadingHTTPServer(("127.0.0.1", 0), _FauxHA)
    threading.Thread(target=ha.serve_forever, daemon=True).start()
    os.environ["JARVIS_HASS_URL"] = f"http://127.0.0.1:{ha.server_address[1]}"

    from jarvis_core.socle.config import config
    from jarvis_core.socle.config import secrets
    from jarvis_core.socle.registre import modules as M
    from jarvis_core.socle.registre import modules_sante as S
    from jarvis_core.surfaces import reglages_http

    secrets._oublier_coffre()

    print("1. Les manifestes")
    ha_mod = M.module("home_assistant")
    check("les besoins sont lus", ha_mod.besoins.secrets == ("JARVIS_HASS_TOKEN",) and
          ha_mod.besoins.reglages == ("maison.home_assistant_url",))
    check("les sondes et la découverte aussi", ha_mod.sondes == ("secret:JARVIS_HASS_TOKEN",) and
          ha_mod.decouverte[0].startswith("mdns:_home-assistant._tcp:"))
    check("le registre et ses besoins sont cohérents", M._verifier_besoins() == [], str(M._verifier_besoins()[:3]))
    faux = TMP / "manifestes"
    (faux / "maison" / "x").mkdir(parents=True)
    (faux / "destinations.toml").write_text('[[destination]]\nid = "maison"\nnom = "Maison"\n')
    (faux / "maison" / "x" / "module.toml").write_text(
        '[module]\nid = "x"\ndestination = "maison"\nnom = "X"\nmission = "m"\n'
        '[besoins]\nsecret = ["FAUTE"]\n[besoins.option]\nlogiciels = ["y"]\n[sante]\nsondes = ["unite:jarvis-core"]\n')
    _, mods, _, erreurs = M.charger(faux)
    check("une clé inconnue de [besoins] est signalée", any("[besoins] secret" in e for e in erreurs), str(erreurs))
    check("et de [besoins.option] aussi", any("[besoins.option] logiciels" in e for e in erreurs))
    check("le module reste chargé (le Core ne tombe pas)", [m.module for m in mods] == ["x"] and mods[0].sondes == ("unite:jarvis-core",))
    for s, bon in (("secret:JARVIS_HASS_TOKEN", True), ("secret:INVENTE", False), ("shell:rm -rf /", False),
                   ("http:maison.home_assistant_url/api/", True), ("http:maison.inconnu", False), ("unite:a;b", False),
                   ("tcp:serveurs.vps_hote:serveurs.vps_port", True), ("tcp:serveurs.vps_hote:serveurs.nope", False),
                   ("local:9444/", True), ("local:abc", False)):
        check(f"sonde {'acceptée' if bon else 'refusée'} : {s}", (S.valider_sonde(s) == "") == bon, S.valider_sonde(s))
    check("découverte mal écrite refusée", S.valider_decouverte("mdns:pas-un-type:maison.home_assistant_url") != "" and
          S.valider_decouverte("adb") == "" and S.valider_decouverte("ssdp") != "")

    print("2. Besoins et santé")
    r = asyncio.run(S.tester("home_assistant"))
    check("sans jeton : « non configuré », la clé est nommée", r["etat"] == "non configuré" and "Home Assistant" in r["besoins"]["manquants"], str(r["etat"]))
    check("rien n'est sondé tant qu'un besoin manque", r["sondes"] == [] and APPELS == [])
    secrets.coffre().ecrire("JARVIS_HASS_TOKEN", BON)
    r = asyncio.run(S.tester("home_assistant"))
    check("jeton accepté par le (faux) Home Assistant : ok", r["etat"] == "ok" and r["sondes"][0]["ok"] is True, str(r))
    check("la latence est mesurée", isinstance(r["sondes"][0]["ms"], int) and r["quand"] > 0)
    check("le service a bien été interrogé, en lecture", APPELS and APPELS[-1].startswith("/api/"))
    check("jamais la valeur d'un secret dans le résultat", BON not in json.dumps(r))
    secrets.coffre().ecrire("JARVIS_HASS_TOKEN", "faux-jeton")
    r = asyncio.run(S.tester("home_assistant"))
    check("jeton refusé : « en panne »", r["etat"] == "en panne" and r["sondes"][0]["detail"] == secrets.REFUSEE, str(r))
    secrets.coffre().ecrire("JARVIS_HASS_TOKEN", BON)

    r = asyncio.run(S.tester("messages"))
    tg = next(x for x in r["sondes"] if x["sonde"] == "secret:JARVIS_TELEGRAM_TOKEN")
    check("une clé facultative absente n'est pas une panne", tg["ok"] is None and tg["detail"] == "non configuré")
    check("et elle est signalée comme option", "Telegram" in r["besoins"]["options_manquantes"])
    r = asyncio.run(S.tester("memoire"))
    check("sans coffre Obsidian réglé : prêt (rien de compté)", r["etat"] == "prêt", r["etat"])
    (TMP / "coffre").mkdir()
    config.set("memoire", {"obsidian": str(TMP / "coffre")})
    r = asyncio.run(S.tester("memoire"))
    check("le dossier réglé existe : ok", r["etat"] == "ok", str(r["sondes"]))
    check("etat() rend le dernier test sans rien sonder", S.etat("memoire")["etat"] == "ok" and S.etat("ecole")["etat"] == "prêt")
    check("un module jamais testé qui a des sondes est « à tester »", S.etat("vision")["etat"] in ("à tester", "non configuré"))

    config.ecrire_module("cinema", False)
    r = asyncio.run(S.tester("cinema"))
    check("un module coupé n'est pas sondé", r["etat"] == "coupé" and r["sondes"] == [])
    config.ecrire_module("cinema", True)
    r = asyncio.run(S.tester("cinema"))
    check("son besoin de module (Home Assistant) est réuni", all(b["ok"] for b in r["besoins"]["liste"] if b["genre"] == "module"))

    print("3. Découverte")
    S._avahi = lambda typ: [{"nom": "Maison", "hote": "ha.local", "adresse": "192.0.2.10", "port": 8123}] if "home-assistant" in typ else []
    d = asyncio.run(S.decouvrir("home_assistant"))
    p = d["propositions"][0]
    check("le service annoncé devient une valeur proposée", p["reglage"] == "maison.home_assistant_url" and p["valeur"] == "http://192.0.2.10:8123")
    check("rien n'est écrit", config.get("maison.home_assistant_url") == os.environ["JARVIS_HASS_URL"])
    S._masquer = lambda: True
    d = asyncio.run(S.decouvrir("home_assistant"))
    check("mode tournage : l'adresse est masquée", d["propositions"][0]["valeur"] == "•••")
    S._masquer = lambda: False

    print("4. Les routes de Paramètres")
    srv = reglages_http.demarrer(0)
    port = srv.server_address[1]
    jeton = reglages_http.jeton()
    code, data = _appel(port, "/modules")
    mods = {m["module"]: m for d in data["destinations"] for m in d["modules"]}
    check("GET /modules donne le dernier test de chaque module, sans resonder",
          code == 200 and mods["home_assistant"]["sante"]["etat"] == "en panne" and mods["memoire"]["sante"]["etat"] == "ok" and
          mods["home_assistant"]["decouverte"] is True and mods["ecole"]["decouverte"] is False)
    code, _ = _appel(port, "/secrets/JARVIS_HASS_TOKEN", {"valeur": BON}, jeton)
    code, data = _appel(port, "/modules")
    ha_ = next(m for d in data["destinations"] for m in d["modules"] if m["module"] == "home_assistant")
    check("une clé enregistrée : son module repasse « à tester »", ha_["sante"]["etat"] == "à tester", ha_["sante"]["etat"])
    code, _ = _appel(port, "/modules/home_assistant/tester", {})
    check("tester sans jeton de session : refusé", code == 403)
    code, data = _appel(port, "/modules/home_assistant/tester", {}, jeton)
    check("tester avec le jeton : le module est sondé", code == 200 and data["sante"]["etat"] == "ok")
    code, _ = _appel(port, "/modules/inconnu/tester", {}, jeton)
    check("module inconnu : 404", code == 404)
    code, data = _appel(port, "/modules/home_assistant/decouvrir", {}, jeton)
    check("découvrir par la route : la proposition revient", code == 200 and data["propositions"][0]["valeur"] == "http://192.0.2.10:8123")
    code, data = _appel(port, "/modules/tester", {}, jeton)
    tous = [m for d in data.get("destinations", []) for m in d["modules"]]
    check("tout tester : chaque module a un état", code == 200 and len(tous) == len(M.modules()) and
          all(m["sante"]["etat"] in S.ETATS for m in tous))
    srv.shutdown()
    ha.shutdown()

    duree = time.monotonic() - t0
    check("moins de 5 s", duree < 5, f"{duree:.1f} s")
    print("\nTout est bon." if not ECHECS else f"\n{len(ECHECS)} échec(s) : {', '.join(ECHECS)}")
    return 1 if ECHECS else 0


if __name__ == "__main__":
    sys.exit(main())
