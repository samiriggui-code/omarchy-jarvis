"""Configuration unique (config.py) : schéma, bornes, priorité TOML > environnement, journal sans secret, migration à
blanc sur de faux fichiers (dont un faux endpoint.conf à 0,5), routes HTTP de la page Paramètres.

Tout se passe dans un dossier temporaire : HOME et JARVIS_CONFIG factices, fichier de secrets forcé (jamais le
trousseau réel), aucun fichier de l'utilisateur lu ni écrit.

    cd core && .venv/bin/python -m jarvis_core._smoke_config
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
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

TMP = Path(tempfile.mkdtemp(prefix="jarvis-config-"))
os.environ["HOME"] = str(TMP)
os.environ["JARVIS_CONFIG"] = str(TMP / "cfg/jarvis.toml")
os.environ["JARVIS_SECRETS_FICHIER"] = "1"
for k in [k for k in os.environ if k.startswith("JARVIS_") and k not in ("JARVIS_CONFIG", "JARVIS_SECRETS_FICHIER")]:
    del os.environ[k]
SECRET = "sk-test-NE-DOIT-JAMAIS-SORTIR-4242"
os.environ["ELEVENLABS_API_KEY"] = SECRET

FAILS: list[str] = []
JOURNAL = io.StringIO()
_h = logging.StreamHandler(JOURNAL)
_h.setLevel(logging.DEBUG)
logging.getLogger().addHandler(_h)
logging.getLogger().setLevel(logging.DEBUG)

# Noms qui ressemblent à une variable mais n'en sont pas : constantes, préfixes, variable d'un fichier distant.
NON_VARIABLES = {"ADMIN_TOKEN", "JARVIS_ELEVENLABS_VOICE_ID", "JARVIS_MAIN", "JARVIS_VENDOR", "JARVIS_PI_SSH", "JARVIS_VPS_SSH"}


def check(label: str, ok: bool, detail: str = "") -> None:
    print(("  OK  " if ok else "  ÉCHEC ") + label + (f" ({detail})" if detail and not ok else ""))
    if not ok:
        FAILS.append(label)


def main() -> int:
    from jarvis_core.socle.config import config as C
    from jarvis_core.socle.config import secrets as S

    print("1. Le schéma")
    for sec in ("voix", "ecoute", "reveil", "maison", "messages", "securite", "appareils", "veilleur"):
        check(f"section [{sec}]", C.section(sec) is not None and bool(C.reglages(sec)))
    check("chaque réglage : libellé et aide d'une ligne", all(r.libelle and r.aide and "\n" not in r.aide and len(r.aide) <= 160
                                                            for r in C.SCHEMA), str([r.id for r in C.SCHEMA if len(r.aide) > 160]))
    check("types connus, sections connues", all(r.type in C.TYPES and C.section(r.section) for r in C.SCHEMA))
    mauvais = []
    for r in C.SCHEMA:
        try:
            if r.defaut is not None and C.normaliser(r, r.defaut) != r.defaut:
                mauvais.append(r.id)
        except C.Invalide:
            mauvais.append(r.id)
    check("chaque défaut passe sa propre validation", not mauvais, str(mauvais))
    check("bornes ordonnées", all(r.min is None or r.max is None or r.min <= r.max for r in C.SCHEMA))
    check("une variable par réglage, un id par réglage",
          len({r.env for r in C.SCHEMA}) == len(C.SCHEMA) == len({r.id for r in C.SCHEMA}))
    check("aucun secret au schéma", not ({r.env for r in C.SCHEMA} & (set(S.NOMS) | set(S.ALIAS))))
    check("aucune variable à la fois technique et au schéma", not ({r.env for r in C.SCHEMA} & set(C.TECHNIQUES)))
    pat = re.compile(r"""["'](JARVIS_[A-Z0-9_]*[A-Z0-9]|[A-Z][A-Z0-9_]*(?:_API_KEY|_TOKEN))["']""")
    code = {f: f.read_text(encoding="utf-8") for f in (ROOT / "jarvis_core").rglob("*.py")
            if not f.name.startswith("_smoke") and f.name not in ("config.py", "secrets.py")}
    lus = {m.group(1) for t in code.values() for m in pat.finditer(t)}
    connus = {r.env for r in C.SCHEMA} | set(C.TECHNIQUES) | set(S.NOMS) | set(S.ALIAS) | NON_VARIABLES
    check("chaque variable lue par le code est classée (schéma, technique ou secret)", lus <= connus, str(sorted(lus - connus)))
    scripts = [f.read_text(encoding="utf-8", errors="replace") for f in (ROOT.parent / "omarchy/bin").iterdir() if f.is_file()]
    scripts += [f.read_text(encoding="utf-8") for f in (ROOT.parent / "omarchy/interface").glob("*.py")]   # interface.moteur
    tout = "".join(code.values()) + "".join(scripts)   # un réglage peut être lu par un script lancé par le Core (jarvis-audio)
    check("chaque variable du schéma est lue par le code", all(r.env in tout for r in C.SCHEMA),
          str([r.env for r in C.SCHEMA if r.env not in tout]))
    check("fin de phrase : 0,8 par défaut, 0,5 connu pour périmé", C.reglage("ecoute.fin_prob").defaut == 0.8
          and 0.5 in C.reglage("ecoute.fin_prob").perimes)

    print("2. Validation et bornes")
    _, err = C.set("ecoute", {"fin_prob": 1.5})
    check("hors bornes refusé", "fin_prob" in err and "entre" in err["fin_prob"], str(err))
    _, err = C.set("ecoute", {"fin_prob": "abc"})
    check("texte au lieu d'un nombre refusé", "fin_prob" in err)
    _, err = C.set("cerveau", {"moteur": "chatgpt"})
    check("choix inconnu refusé", "moteur" in err)
    _, err = C.set("ecoute", {"inexistant": 1})
    check("réglage inconnu refusé", "inexistant" in err)
    _, err = C.set("securite", {"impact_commandes": False})
    check("réglage verrouillé refusé par l'interface", "impact_commandes" in err and "verrouillé" in err["impact_commandes"])
    _, err = C.set("ecoute", {"suite_s": 30, "fin_prob": 2})
    check("tout ou rien : une erreur, rien n'est écrit", "fin_prob" in err and not C.fichier_existe())
    _, err = C.set("maison", {"home_assistant_url": "ftp://x\nbad"})
    check("texte sur deux lignes refusé", "home_assistant_url" in err)
    vals, err = C.set("ecoute", {"suite_s": "35", "fin_silero": "oui", "fin_prob": "0,8"})
    check("valeurs normalisées (« 35 », « oui », « 0,8 »)", not err and vals["ecoute.suite_s"] == 35.0
          and vals["ecoute.fin_silero"] is True and vals["ecoute.fin_prob"] == 0.8, f"{err} {vals}")
    p = C.chemin()
    check("jarvis.toml écrit en 0600", p.is_file() and (p.stat().st_mode & 0o777) == 0o600, oct(p.stat().st_mode))
    check("aucun fichier temporaire laissé", not list(p.parent.glob(".*.tmp")))
    check("l'environnement suit : JARVIS_FOLLOWUP_S=35", os.environ.get("JARVIS_FOLLOWUP_S") == "35")
    check("défaut écrit : la variable est retirée (le code garde 0,8)", "JARVIS_ENDPOINT_PROB" not in os.environ)
    p.write_text("# commentaire gardé\n" + p.read_text(encoding="utf-8"), encoding="utf-8")
    C.set("voix", {"flux": False})
    check("les commentaires du fichier restent", "# commentaire gardé" in p.read_text(encoding="utf-8"))
    vals, err = C.set("veilleur", {"services_surveilles": "a, b ,c"})
    check("liste « a, b ,c » → [a, b, c]", vals.get("veilleur.services_surveilles") == ["a", "b", "c"], str(vals))
    check("liste dans l'environnement : a,b,c", os.environ.get("JARVIS_SERVICES_SURVEILLES") == "a,b,c")
    vals, err = C.set("reveil", {"seuil_coupure": ""})
    check("vide = le défaut du code, écrit exprès", not err and C.ecrit("reveil.seuil_coupure") and C.get("reveil.seuil_coupure") is None)

    print("3. Priorité : le TOML fait foi")
    from jarvis_core.boucle import fin_de_parole as endpoint

    env = {"JARVIS_ENDPOINT_PROB": "0.5", "JARVIS_FOLLOWUP_S": "20", "JARVIS_WAKE_THRESHOLD": "0.3",
           "JARVIS_BARGE_THRESHOLD": "0.4"}
    os.environ.update(env)
    JOURNAL.truncate(0)
    bilan = C.appliquer()
    check("endpoint.conf à 0,5 ignoré : le code lit 0,8", endpoint.default_prob() == 0.8, str(endpoint.default_prob()))
    check("réglage différent : posé (JARVIS_FOLLOWUP_S=35)", os.environ.get("JARVIS_FOLLOWUP_S") == "35")
    check("vide écrit exprès : JARVIS_BARGE_THRESHOLD retirée", "JARVIS_BARGE_THRESHOLD" not in os.environ)
    check("absent du TOML : l'environnement reste (0,3)", os.environ.get("JARVIS_WAKE_THRESHOLD") == "0.3"
          and "JARVIS_WAKE_THRESHOLD" in bilan["prises_env"])
    check("chaque variable écartée est dite", {"JARVIS_ENDPOINT_PROB", "JARVIS_FOLLOWUP_S", "JARVIS_BARGE_THRESHOLD"}
          <= set(bilan["ignorees"]), str(bilan))
    check("le journal dit « ignorée, le TOML fait foi »", "ignorée, le TOML fait foi" in JOURNAL.getvalue())
    check("get() rend la valeur vue par le code", C.get("reveil.seuil") == 0.3 and C.source("reveil.seuil") == "environnement"
          and C.source("ecoute.suite_s") == "fichier" and C.source("voix.langue") == "defaut")
    sauve = p.read_text(encoding="utf-8")
    p.rename(p.with_suffix(".bak"))
    os.environ["JARVIS_ENDPOINT_PROB"] = "0.5"
    C.appliquer()
    check("sans jarvis.toml : rien ne change (l'environnement fait foi)", os.environ.get("JARVIS_ENDPOINT_PROB") == "0.5")
    p.with_suffix(".bak").rename(p)
    C.appliquer()

    print("4. Rechargement à chaud")
    time.sleep(0.01)
    p.write_text(sauve.replace("suite_s = 35", "suite_s = 50"), encoding="utf-8")
    os.utime(p, ns=(time.time_ns(), time.time_ns() + 10**9))
    changes = C.recharger_si_change()
    check("fichier modifié à la main : relu (mtime)", C.get("ecoute.suite_s") == 50.0 and any(r.id == "ecoute.suite_s" for r, _, _ in changes))
    check("a_redemarrer : la fenêtre de suite attend le prochain démarrage", C.a_redemarrer("ecoute.suite_s"))
    check("aucun changement : rien à relire", C.recharger_si_change() == [])

    print("5. Journal sans secret")
    lignes = [json.loads(l) for l in C.chemin_journal().read_text(encoding="utf-8").splitlines()]
    check("chaque changement est journalisé (clé, avant, après)", any(l["cle"] == "ecoute.suite_s" and l["apres"] == "35"
                                                                     for l in lignes) and all({"cle", "avant", "apres"} <= set(l) for l in lignes))
    check("journal en 0600", (C.chemin_journal().stat().st_mode & 0o777) == 0o600)
    check("un nom de secret serait masqué", C.montrer_valeur(C.Reglage("x", "y", "JARVIS_X_TOKEN", "texte", None, "l", "a"), "abc") == "•••")

    print("6. Migration à blanc sur de faux fichiers")
    faux = TMP / "faux"
    (faux / "dropins").mkdir(parents=True)
    dotenv = faux / ".env"
    dotenv.write_text(f"JARVIS_FOLLOWUP_S=30\nELEVENLABS_API_KEY={SECRET}\nJARVIS_DESKTOP=1\nJARVIS_FOO_INCONNU=1\n"
                      "JARVIS_HASS_URL=http://127.0.0.1:8123\nJARVIS_WAKE_THRESHOLD=pas-un-nombre\n", encoding="utf-8")
    (faux / "dropins/endpoint.conf").write_text("[Service]\nEnvironment=JARVIS_ENDPOINT_PROB=0.5\n", encoding="utf-8")
    (faux / "dropins/barge.conf").write_text('[Service]\nEnvironment="JARVIS_BARGE_VAD=1" JARVIS_BARGE_VAD_PROB=0.7\n', encoding="utf-8")
    sp = faux / "dropins/speaker.conf"
    sp.write_text("[Service]\nEnvironment=JARVIS_FOLLOWUP_S=25\n", encoding="utf-8")
    os.utime(dotenv, (time.time() - 3600, time.time() - 3600))
    os.environ["JARVIS_CONFIG"] = str(TMP / "migration/jarvis.toml")
    rap = C.migrer(dotenv, faux / "dropins", environ={}, ecrire=False)
    check("à blanc : rien n'est écrit", not C.fichier_existe() and not rap["ecrit"])
    fin = [c for c in rap["conflits"] if c.startswith("ecoute.fin_prob")]
    check("endpoint.conf 0,5 : conflit signalé, 0,8 retenu (valeur périmée)", fin and "périmée" in fin[0] and "0.8 retenu" in fin[0], str(rap["conflits"]))
    suite = [c for c in rap["conflits"] if c.startswith("ecoute.suite_s")]
    check(".env 30 contre speaker.conf 25 : le plus récent l'emporte", suite and "25 retenu" in suite[0], str(suite))
    check("repris : la coupure Silero de barge.conf", any(l.startswith("coupure.silero = True") for l in rap["repris"]))
    check("valeur illisible signalée", any("JARVIS_WAKE_THRESHOLD" in l for l in rap["invalides"]))
    check("secret renvoyé à secrets.py", "ELEVENLABS_API_KEY" in rap["secrets"])
    check("variable technique laissée à l'environnement", "JARVIS_DESKTOP" in rap["techniques"])
    check("variable inconnue signalée", "JARVIS_FOO_INCONNU" in rap["inconnues"])
    check("lignes des drop-ins à retirer listées", "endpoint.conf : JARVIS_ENDPOINT_PROB" in rap["dropins_a_retirer"])
    sortie = io.StringIO()
    vieux, sys.stdout = sys.stdout, sortie
    try:
        C.main(["migrer", "--env", str(dotenv), "--dropins", str(faux / "dropins")])
    finally:
        sys.stdout = vieux
    check("la commande migrer est à blanc par défaut", "à blanc" in sortie.getvalue() and not C.fichier_existe())
    check("le rapport ne montre aucun secret", SECRET not in sortie.getvalue())
    rap = C.migrer(dotenv, faux / "dropins", environ={}, ecrire=True)
    texte = C.chemin().read_text(encoding="utf-8") if C.fichier_existe() else ""
    check("--ecrire : jarvis.toml écrit, 0600", rap["ecrit"] and (C.chemin().stat().st_mode & 0o777) == 0o600)
    check("fin_prob = 0.8 écrit en clair (le drop-in ne l'emportera plus)", re.search(r"fin_prob = 0\.8\b", texte) is not None, texte)
    check("jarvis.toml sans aucun secret", SECRET not in texte and "ELEVENLABS" not in texte)
    os.environ["JARVIS_ENDPOINT_PROB"] = "0.5"
    C.appliquer()
    check("après migration, le Core lit 0,8 malgré endpoint.conf", endpoint.default_prob() == 0.8)
    rap2 = C.migrer(dotenv, faux / "dropins", environ={}, ecrire=False)
    check("relancée : ce qui est déjà dans le TOML est gardé", rap2["deja"] and not rap2["repris"])

    print("7. L'outil pi écrit dans le TOML (plus dans .env)")
    check("set_env pose l'hôte du Pi", C.set_env({"JARVIS_PI_SSH_HOST": "pi.local", "JARVIS_PI_SSH_USER": "jarvis"}, source="test")
          and C.get("serveurs.pi_hote") == "pi.local" and os.environ.get("JARVIS_PI_SSH_HOST") == "pi.local")
    os.environ["JARVIS_CONFIG"] = str(TMP / "aucun/jarvis.toml")
    check("sans TOML : set_env rend False (l'outil garde .env)", C.set_env({"JARVIS_PI_SSH_HOST": "x"}, source="test") is False)
    os.environ["JARVIS_CONFIG"] = str(TMP / "cfg/jarvis.toml")

    print("8. Routes HTTP de la page Paramètres")
    from jarvis_core.surfaces import reglages_http as H

    srv = H.demarrer(0)
    port = srv.server_address[1]
    BON = "http://127.0.0.1:8768"

    def req(methode: str, chemin: str, corps: dict | None = None, **entetes: str) -> tuple[int, dict, dict]:
        c = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
        h = {"Host": f"127.0.0.1:{port}", **{k.replace("_", "-"): v for k, v in entetes.items()}}
        brut = json.dumps(corps).encode() if corps is not None else None
        if brut is not None:
            h.setdefault("Content-Type", "application/json")
        c.request(methode, chemin, body=brut, headers=h)
        r = c.getresponse()
        data = r.read()
        c.close()
        return r.status, (json.loads(data) if data else {}), dict(r.getheaders())

    code, vue, h = req("GET", "/config", Origin=BON)
    check("GET /config depuis l'interface : 200", code == 200 and len(vue.get("sections", [])) == len(C.SECTIONS), str(code))
    check("CORS : seulement l'origine de l'interface", h.get("Access-Control-Allow-Origin") == BON)
    check("les secrets réduits à leur état, jamais la valeur", SECRET not in json.dumps(vue)
          and all("valeur" not in s for s in vue["secrets"]) and any(s["nom"] == "ELEVENLABS_API_KEY" and s["etat"] == "présente"
                                                                  for s in vue["secrets"]))
    # les micros de la machine, proposés au réglage « Micro » : un faux pactl (deux sources, un « Monitor of »)
    faux = TMP / "bin"
    faux.mkdir(exist_ok=True)
    (faux / "pactl").write_text("#!/bin/sh\n"
                                "if [ \"$1\" = get-default-source ]; then echo src_b; exit 0; fi\n"
                                "cat <<'J'\n" + json.dumps([
                                    {"name": "src_a", "description": "Micro A", "monitor_source": "", "properties": {}},
                                    {"name": "sink.monitor", "description": "Monitor of Sortie", "monitor_source": "sink",
                                     "properties": {"device.class": "monitor"}},
                                    {"name": "src_b", "description": "Micro B", "monitor_source": "", "properties": {}}])
                                + "\nJ\n")
    (faux / "pactl").chmod(0o755)
    chemin_avant = os.environ["PATH"]
    os.environ["PATH"] = f"{faux}:{chemin_avant}"
    code, m, _ = req("GET", "/micros", Origin=BON)
    check("GET /micros : les sources, sans les « Monitor of », le défaut marqué",
          code == 200 and m["micros"] == [{"nom": "Micro A", "defaut": False}, {"nom": "Micro B", "defaut": True}], str(m))
    _, vue2, _ = req("GET", "/config", Origin=BON)
    micro = next(r for sec in vue2["sections"] if sec["id"] == "ecoute" for r in sec["reglages"] if r["cle"] == "micro")
    check("le réglage « Micro » porte ces propositions", micro.get("propositions") == ["Micro A", "Micro B"], str(micro))
    os.environ["PATH"] = chemin_avant
    check("Origin étranger refusé", req("GET", "/config", Origin="http://evil.example")[0] == 403)
    check("Sec-Fetch-Site: cross-site refusé", req("GET", "/config", Sec_Fetch_Site="cross-site")[0] == 403)
    check("Host étranger refusé (rebinding)", req("GET", "/config", Host="evil.example")[0] == 403)
    check("jeton refusé à une page étrangère", req("GET", "/config/jeton", Origin="http://evil.example")[0] == 403)
    code, j, _ = req("GET", "/config/jeton", Origin=BON)
    jeton = j.get("jeton", "")
    check("jeton de session donné à l'interface", code == 200 and len(jeton) >= 32)
    check("POST sans jeton refusé", req("POST", "/config/ecoute", {"suite_s": 40}, Origin=BON)[0] == 403)
    check("POST avec un faux jeton refusé", req("POST", "/config/ecoute", {"suite_s": 40}, Origin=BON, X_Jarvis_Jeton="faux")[0] == 403)
    check("POST d'une origine étrangère refusé, même avec le jeton",
          req("POST", "/config/ecoute", {"suite_s": 40}, Origin="http://evil.example", X_Jarvis_Jeton=jeton)[0] == 403)
    code, r, _ = req("POST", "/config/ecoute", {"suite_s": 40}, Origin=BON, X_Jarvis_Jeton=jeton)
    check("POST /config/ecoute : valeurs normalisées", code == 200 and r["valeurs"]["suite_s"] == 40.0, f"{code} {r}")
    code, r, _ = req("POST", "/config/ecoute", {"fin_prob": 3}, Origin=BON, X_Jarvis_Jeton=jeton)
    check("POST invalide : 400 et l'erreur du champ", code == 400 and "fin_prob" in r.get("erreurs", {}))
    code, r, _ = req("POST", "/config/securite", {"forge": True}, Origin=BON, X_Jarvis_Jeton=jeton)
    check("POST d'un réglage verrouillé : 400", code == 400 and "forge" in r.get("erreurs", {}))
    code, _, h = req("OPTIONS", "/config/ecoute", Origin=BON, Access_Control_Request_Method="POST")
    check("pré-vérification de l'interface acceptée", code == 204 and "X-Jarvis-Jeton" in h.get("Access-Control-Allow-Headers", ""))
    check("pré-vérification étrangère refusée", req("OPTIONS", "/config/ecoute", Origin="http://evil.example")[0] == 403)
    srv.shutdown()

    print("9. Rien de lourd au chargement")
    import subprocess

    out = subprocess.run([sys.executable, "-c", "import sys, jarvis_core.socle.config.config, jarvis_core.socle.config.secrets;"
                          "print(sorted(m for m in ('tomlkit','keyring','dotenv','websockets') if m in sys.modules))"],
                         capture_output=True, text=True, cwd=ROOT, timeout=60)
    check("config et secrets n'importent ni tomlkit, ni keyring, ni dotenv", out.stdout.strip() == "[]", out.stdout + out.stderr)

    check("aucun secret dans tout le journal du test", SECRET not in JOURNAL.getvalue())
    print(f"\n{'ÉCHECS : ' + ', '.join(FAILS) if FAILS else 'Tout est bon.'}")
    return 1 if FAILS else 0


if __name__ == "__main__":
    raise SystemExit(main())
