"""Secrets (secrets.py) : trousseau factice en mémoire, repli fichier 0600, test auprès du service avant
d'enregistrer, migration depuis un faux .env, démarrage qui ne bloque pas, routes HTTP — et jamais une valeur dans un
journal, une réponse ou l'interface.

Aucun trousseau réel ni fichier de l'utilisateur : backend keyring en mémoire, HOME et JARVIS_CONFIG factices, les
appels aux services remplacés par un faux.

    cd core && .venv/bin/python -m jarvis_core._smoke_secrets
"""
from __future__ import annotations

import http.client
import io
import json
import logging
import os
import re
import sys
import tempfile
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

TMP = Path(tempfile.mkdtemp(prefix="jarvis-secrets-"))
os.environ["HOME"] = str(TMP)
os.environ["JARVIS_CONFIG"] = str(TMP / "cfg/jarvis.toml")
for k in [k for k in os.environ if k.startswith("JARVIS_") and k != "JARVIS_CONFIG"]:
    del os.environ[k]
for k in ("ELEVENLABS_API_KEY", "GITHUB_TOKEN", "ANTHROPIC_API_KEY", "OPENROUTER_API_KEY"):
    os.environ.pop(k, None)

import keyring  # noqa: E402
from keyring.backend import KeyringBackend  # noqa: E402


class Memoire(KeyringBackend):
    """Trousseau factice : un dictionnaire, jamais le Secret Service."""
    priority = 1  # type: ignore[assignment]

    def __init__(self) -> None:
        super().__init__()
        self.d: dict[tuple[str, str], str] = {}
        self.lent = 0.0

    def get_password(self, service: str, username: str) -> str | None:
        if self.lent:
            time.sleep(self.lent)
        return self.d.get((service, username))

    def set_password(self, service: str, username: str, password: str) -> None:
        self.d[(service, username)] = password

    def delete_password(self, service: str, username: str) -> None:
        self.d.pop((service, username), None)


KR = Memoire()
keyring.set_keyring(KR)                  # AVANT tout appel : jamais le trousseau réel

FAILS: list[str] = []
JOURNAL = io.StringIO()
_h = logging.StreamHandler(JOURNAL)
logging.getLogger().addHandler(_h)
logging.getLogger().setLevel(logging.DEBUG)
VALEURS = ["el-SECRET-aaaa1111", "el-SECRET-refusee-2222", "ntfy-SECRET-3333", "gh-SECRET-4444", "env-SECRET-5555",
           "fichier-SECRET-6666", "http-SECRET-7777", "ha-SECRET-8888"]


def check(label: str, ok: bool, detail: str = "") -> None:
    print(("  OK  " if ok else "  ÉCHEC ") + label + (f" ({detail})" if detail and not ok else ""))
    if not ok:
        FAILS.append(label)


def main() -> int:
    from jarvis_core.socle.config import config as C
    from jarvis_core.socle.config import secrets as S

    S._oublier_coffre()
    appels: list[tuple[str, dict]] = []
    reponse = {"code": 200}

    def faux_get(url: str, headers: dict, timeout: float = 8.0) -> int:
        appels.append((url, headers))
        return reponse["code"]

    S._http_get = faux_get   # type: ignore[assignment]

    print("1. Inventaire et coffre")
    pat = re.compile(r"""["']([A-Z][A-Z0-9_]*(?:_API_KEY|_TOKEN|_PASSWORD|_TOKEN_SECRET))["']""")
    lus = {m.group(1) for f in (ROOT / "jarvis_core").rglob("*.py") if not f.name.startswith("_smoke")
           and f.name != "secrets.py" for m in pat.finditer(f.read_text(encoding="utf-8"))}
    # ADMIN_TOKEN : variable d'un fichier du VPS, lue là-bas, pas ici. Les deux autres ne sont jamais lues : elles sont
    # VIDÉES pour Claude Code (socle/moteur/_claude.py), qui ne doit pas passer par le forfait.
    hors = {"ADMIN_TOKEN", "ANTHROPIC_AUTH_TOKEN", "CLAUDE_CODE_OAUTH_TOKEN"}
    check("chaque clé lue par le code est un secret connu", lus - hors <= set(S.NOMS) | set(S.ALIAS), str(sorted(lus - hors - set(S.NOMS) - set(S.ALIAS))))
    check("le trousseau factice est choisi", S.coffre().nom == "trousseau")
    check("absente au départ", S.etat("ELEVENLABS_API_KEY") == S.ABSENTE)

    print("2. Enregistrer après test")
    reponse["code"] = 401
    r = S.enregistrer("ELEVENLABS_API_KEY", VALEURS[1])
    check("clé refusée par le service : pas enregistrée", not r["ok"] and r["verdict"] == S.REFUSEE and not KR.d)
    check("le test ElevenLabs est GET /v1/user, clé dans l'en-tête", appels and appels[-1][0].endswith("/v1/user")
          and appels[-1][1].get("xi-api-key") == VALEURS[1])
    reponse["code"] = 200
    r = S.enregistrer("ELEVENLABS_API_KEY", VALEURS[0])
    check("clé acceptée : rangée au trousseau, service « jarvis »", r["ok"] and KR.d.get(("jarvis", "ELEVENLABS_API_KEY")) == VALEURS[0])
    check("l'environnement suit pour le code existant", os.environ.get("ELEVENLABS_API_KEY") == VALEURS[0])
    check("présente", S.etat("ELEVENLABS_API_KEY") == S.PRESENTE and S.secret("ELEVENLABS_API_KEY") == VALEURS[0])
    check("la réponse ne contient pas la valeur", VALEURS[0] not in json.dumps(r))
    r = S.enregistrer("JARVIS_SALON_TOKEN", VALEURS[2])
    check("non testable : enregistrée sans test", r["ok"] and r["verdict"] == S.NON_TESTABLE)
    reponse["code"] = 0
    check("Home Assistant sans adresse réglée : l'adresse par défaut du code", S.tester("JARVIS_HASS_TOKEN", "x") == S.INJOIGNABLE
          and appels[-1][0] == "http://127.0.0.1:8123/api/")
    os.environ["JARVIS_HASS_URL"] = "http://ha.test:8123"
    reponse["code"] = 0
    r = S.enregistrer("JARVIS_HASS_TOKEN", VALEURS[7])
    check("Home Assistant : GET /api/ avec le jeton", appels[-1][0] == "http://ha.test:8123/api/"
          and appels[-1][1].get("Authorization") == f"Bearer {VALEURS[7]}")
    check("service injoignable : enregistrée, « à vérifier »", r["ok"] and S.etat("JARVIS_HASS_TOKEN") == S.A_VERIFIER)
    reponse["code"] = 403
    check("tester() : refusée", S.tester("JARVIS_HASS_TOKEN") == S.REFUSEE and S.etat("JARVIS_HASS_TOKEN") == S.REFUSEE)
    check("Plex sans adresse : non testable", S.tester("JARVIS_PLEX_TOKEN", "x") == S.NON_TESTABLE)
    check("effacer", S.effacer("JARVIS_SALON_TOKEN")["ok"] and S.etat("JARVIS_SALON_TOKEN") == S.ABSENTE
          and "JARVIS_SALON_TOKEN" not in os.environ)
    print("2 bis. Les clés des autres services : une lecture gratuite chacune, la clé dans l'en-tête")
    reponse["code"] = 200
    for nom, fin, entete in (("XAI_API_KEY", "/api-key", "Authorization"), ("OPENAI_API_KEY", "/v1/models", "Authorization"),
                             ("GROQ_API_KEY", "/openai/v1/models", "Authorization"),
                             ("GEMINI_API_KEY", "/models?pageSize=1", "x-goog-api-key"),
                             ("CURSOR_API_KEY", "/v0/me", "Authorization"),
                             ("HOSTINGER_API_TOKEN", "/virtual-machines", "Authorization")):
        ok = S.tester(nom, "cle-factice") == S.OK
        url, h = appels[-1]
        check(f"{nom} testée", ok and url.endswith(fin) and "cle-factice" not in url
              and (entete != "Authorization" or h.get(entete, "").split()[0] in ("Bearer", "Basic")))
    reponse["code"] = 400
    check("Gemini : un 400 veut dire clé invalide", S.tester("GEMINI_API_KEY", "x") == S.REFUSEE)
    check("ailleurs, un 400 n'est pas un refus", S.tester("OPENAI_API_KEY", "x") == S.INJOIGNABLE)
    os.environ["JARVIS_NTFY_URL"] = "https://ntfy.test/sujet"
    reponse["code"] = 200
    S.tester("JARVIS_NTFY_TOKEN", "x")
    check("ntfy : le compte, à la racine du serveur (pas sous le sujet)", appels[-1][0] == "https://ntfy.test/v1/account")
    check("vide refusé", not S.enregistrer("XAI_API_KEY", "  ")["ok"])
    check("deux lignes refusées", not S.enregistrer("XAI_API_KEY", "a\nb")["ok"])
    try:
        S.etat("PAS_UN_SECRET")
        check("secret inconnu refusé", False)
    except KeyError:
        check("secret inconnu refusé", True)
    check("etats() : jamais de champ valeur", all("valeur" not in e for e in S.etats())
          and VALEURS[0] not in json.dumps(S.etats(), ensure_ascii=False))

    print("3. Démarrage : le trousseau fait foi, sans bloquer")
    env = {"ELEVENLABS_API_KEY": VALEURS[4]}
    b = S.appliquer(env)
    check("valeur de .env différente : remplacée par le trousseau", env["ELEVENLABS_API_KEY"] == VALEURS[0]
          and "ELEVENLABS_API_KEY" in b["remplaces"])
    KR.lent = 1.0
    t0 = time.monotonic()
    env = {"ELEVENLABS_API_KEY": VALEURS[4]}
    b = S.appliquer(env, delai=0.2)
    check("trousseau muet : le démarrage n'attend pas", time.monotonic() - t0 < 0.8 and env["ELEVENLABS_API_KEY"] == VALEURS[4]
          and not b["poses"])
    KR.lent = 0.0
    time.sleep(1.1)

    print("4. Migration depuis un faux core/.env")
    KR.d.clear()
    S._oublier_coffre()
    dotenv = TMP / "faux.env"
    dotenv.write_text(f"ELEVENLABS_API_KEY={VALEURS[0]}\nJARVIS_GITHUB_TOKEN={VALEURS[3]}\nJARVIS_FOLLOWUP_S=30\n"
                      "OPENROUTER_API_KEY=\n", encoding="utf-8")
    avant = dotenv.read_bytes()
    rap = S.migrer(dotenv, ecrire=False)
    check("à blanc : rien dans le trousseau", not KR.d and set(rap["ranges"]) == {"ELEVENLABS_API_KEY", "GITHUB_TOKEN (depuis JARVIS_GITHUB_TOKEN)"},
          str(rap["ranges"]))
    rap = S.migrer(dotenv, ecrire=True)
    check("--ecrire : rangés (l'ancien nom sous le nom canonique)", KR.d.get(("jarvis", "GITHUB_TOKEN")) == VALEURS[3]
          and KR.d.get(("jarvis", "ELEVENLABS_API_KEY")) == VALEURS[0])
    check(".env n'est pas modifié", dotenv.read_bytes() == avant)
    check("les lignes à retirer sont listées (pas la clé vide, pas un réglage)",
          rap["lignes_a_retirer"] == ["ELEVENLABS_API_KEY", "JARVIS_GITHUB_TOKEN"], str(rap["lignes_a_retirer"]))
    sortie = io.StringIO()
    vieux, sys.stdout = sys.stdout, sortie
    try:
        S.main(["migrer", "--env", str(dotenv)])
        S.main(["etat"])
    finally:
        sys.stdout = vieux
    check("la commande migrer est à blanc par défaut et dit « déjà dans le coffre »", "à blanc" in sortie.getvalue()
          and "Déjà dans le coffre" in sortie.getvalue())
    check("aucune valeur dans la sortie des commandes", not any(v in sortie.getvalue() for v in VALEURS))

    print("5. Repli : fichier secrets.toml 0600")
    os.environ["JARVIS_SECRETS_FICHIER"] = "1"
    S._oublier_coffre()
    reponse["code"] = 200
    r = S.enregistrer("CURSOR_API_KEY", VALEURS[5])
    f = C.chemin().parent / "secrets.toml"
    check("coffre fichier choisi", S.coffre().nom == "fichier" and r["ok"])
    check("secrets.toml en 0600", f.is_file() and (f.stat().st_mode & 0o777) == 0o600)
    check("relu depuis le fichier", S.secret("CURSOR_API_KEY") == VALEURS[5])
    check("jamais dans jarvis.toml", not C.chemin().is_file() or VALEURS[5] not in C.chemin().read_text(encoding="utf-8"))

    print("6. Routes HTTP")
    del os.environ["JARVIS_SECRETS_FICHIER"]
    S._oublier_coffre()
    from jarvis_core.surfaces import reglages_http as H

    srv = H.demarrer(0)
    port = srv.server_address[1]
    BON = "http://127.0.0.1:8768"

    def req(methode: str, chemin: str, corps: dict | None = None, **entetes: str) -> tuple[int, str]:
        c = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
        h = {"Host": f"127.0.0.1:{port}", "Origin": BON, **{k.replace("_", "-"): v for k, v in entetes.items()}}
        brut = json.dumps(corps).encode() if corps is not None else None
        if brut is not None:
            h.setdefault("Content-Type", "application/json")
        c.request(methode, chemin, body=brut, headers=h)
        r = c.getresponse()
        data = r.read().decode()
        c.close()
        return r.status, data

    jeton = json.loads(req("GET", "/config/jeton")[1])["jeton"]
    code, corps = req("POST", "/secrets/OPENROUTER_API_KEY", {"valeur": VALEURS[6]}, X_Jarvis_Jeton=jeton)
    check("POST /secrets/<nom> : enregistré après test", code == 200 and json.loads(corps)["ok"]
          and appels[-1][0] == "https://openrouter.ai/api/v1/key")
    check("la réponse ne renvoie pas la valeur", VALEURS[6] not in corps)
    code, corps = req("GET", "/config")
    check("GET /config : état présente, aucune valeur", code == 200 and not any(v in corps for v in VALEURS)
          and any(s["nom"] == "OPENROUTER_API_KEY" and s["etat"] == "présente" for s in json.loads(corps)["secrets"]))
    reponse["code"] = 401
    code, corps = req("POST", "/secrets/OPENROUTER_API_KEY/tester", {}, X_Jarvis_Jeton=jeton)
    check("POST /secrets/<nom>/tester : verdict", code == 200 and json.loads(corps)["verdict"] == S.REFUSEE)
    code, corps = req("POST", "/secrets/ANTHROPIC_API_KEY", {"valeur": "mauvaise"}, X_Jarvis_Jeton=jeton)
    check("clé refusée : 400, rien rangé", code == 400 and ("jarvis", "ANTHROPIC_API_KEY") not in KR.d)
    check("secret inconnu : 404", req("POST", "/secrets/PAS_UN_SECRET", {"valeur": "x"}, X_Jarvis_Jeton=jeton)[0] == 404)
    check("sans jeton : 403", req("POST", "/secrets/OPENROUTER_API_KEY", {"valeur": "x"})[0] == 403)
    check("inter-sites : 403", req("POST", "/secrets/OPENROUTER_API_KEY", {"valeur": "x"}, X_Jarvis_Jeton=jeton,
                                   Sec_Fetch_Site="cross-site")[0] == 403)
    check("origine étrangère : 403", req("POST", "/secrets/OPENROUTER_API_KEY", {"valeur": "x"}, X_Jarvis_Jeton=jeton,
                                         Origin="http://evil.example")[0] == 403)
    code, corps = req("POST", "/secrets/OPENROUTER_API_KEY", {"effacer": True}, X_Jarvis_Jeton=jeton)
    check("effacer par la route", code == 200 and json.loads(corps)["etat"] == S.ABSENTE)
    srv.shutdown()

    for t in threading.enumerate():
        if t.name == "jarvis-secrets":
            t.join(2)
    journal = JOURNAL.getvalue()
    check("aucune valeur de secret dans tout le journal", not any(v in journal for v in VALEURS),
          str([v for v in VALEURS if v in journal]))
    print(f"\n{'ÉCHECS : ' + ', '.join(FAILS) if FAILS else 'Tout est bon.'}")
    return 1 if FAILS else 0


if __name__ == "__main__":
    raise SystemExit(main())
