"""Interrupteurs des modules (3/11, passation discipline-cindy §1.3) : le registre `socle/registre/modules.py` devient exécutable.

Sur un jarvis.toml FACTICE (HOME et JARVIS_CONFIG dans un dossier temporaire, fichier de secrets forcé) : couper un
module retire ses outils des serveurs MCP du cerveau, des missions et de l'accès MCP ; le cerveau reprend la MÊME
session avec les nouveaux serveurs ; un appel resté en vol est refusé clairement ; le fastpath le dit d'un mot ; un
essentiel ne se coupe pas ; l'outil `parametres` passe par l'accord du propriétaire ; les routes /modules gardent les
contrôles d'origine et de jeton. Aucun outil qui agit pour de vrai n'est appelé (les outils coupés sont refusés avant).

    cd core && .venv/bin/python -m jarvis_core._smoke_modules_actifs
"""
from __future__ import annotations

import asyncio
import time
import http.client
import json
import logging
import os
import sys
import tempfile
import urllib.error
import urllib.request
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

TMP = Path(tempfile.mkdtemp(prefix="jarvis-modules-"))
os.environ["HOME"] = str(TMP)
os.environ["JARVIS_CONFIG"] = str(TMP / "cfg/jarvis.toml")
os.environ["JARVIS_SECRETS_FICHIER"] = "1"
os.environ["JARVIS_AGENT_SESSION_FILE"] = str(TMP / "agent-session.json")
for k in [k for k in os.environ if k.startswith("JARVIS_") and k not in
          ("JARVIS_CONFIG", "JARVIS_SECRETS_FICHIER", "JARVIS_AGENT_SESSION_FILE")]:
    del os.environ[k]

FAILS: list[str] = []
PORT_MCP = 8781
JETON_MCP = "jeton-de-test-modules-" + "y" * 20


def check(label: str, ok: bool, detail: str = "") -> None:
    print(("  OK  " if ok else "  ÉCHEC ") + label + (f" ({detail})" if detail and not ok else ""))
    if not ok:
        FAILS.append(label)


def noms_serveur(srv: dict) -> set[str]:
    """Les outils réellement listés par un serveur MCP du SDK (tools/list)."""
    h = srv["instance"]._request_handlers["tools/list"]
    return {t.name for t in asyncio.run(h.handler(None, None)).tools}


def tous_les_noms(serveurs: dict) -> set[str]:
    return {n for s in serveurs.values() for n in noms_serveur(s)}


def texte(r: dict) -> str:
    return "".join(c.get("text", "") for c in (r or {}).get("content", []))


def post_mcp(corps: dict) -> tuple[int, dict]:
    req = urllib.request.Request(f"http://127.0.0.1:{PORT_MCP}/mcp", data=json.dumps(corps).encode(), method="POST",
                                 headers={"Content-Type": "application/json", "Accept": "application/json, text/event-stream",
                                          "MCP-Protocol-Version": "2025-06-18", "Authorization": f"Bearer {JETON_MCP}"})
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            return r.status, json.loads(r.read() or b"{}")
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read() or b"{}")


class FauxClient:
    """À la place de ClaudeSDKClient : garde les options (serveurs MCP, reprise) sans lancer la CLI."""
    crees: list["FauxClient"] = []

    def __init__(self, options: object) -> None:
        self.options = options
        FauxClient.crees.append(self)

    async def connect(self) -> None:
        pass

    async def disconnect(self) -> None:
        pass


def main() -> int:
    logging.disable(logging.CRITICAL)
    from jarvis_core.socle.config import config as C
    from jarvis_core.socle.registre import modules as M
    from jarvis_core.brain import omarchy_tools as O

    tous = {t.name for t in O.TOOLS}
    cinema = {o.nom for o in M.module("cinema").outils}
    mains = {o.nom for o in M.module("mains").outils}

    print("1. Par défaut, tout est actif")
    # Sauf un module qui dépend d'un réglage oui/non resté faux ([module] reglage : automatisations, étape 8B).
    par_reglage = {m.module for m in M.modules() if not M.reglage_actif(m)}
    check("aucun module coupé sans [modules] (hors réglage)", M.coupes() == par_reglage
          and M.outils_coupes() == {o.nom for m in M.modules() if m.module in par_reglage for o in m.outils})
    check("tous les outils servis", tous_les_noms(O.build_servers()) == tous)
    check("essentiels connus du registre", set(M.ESSENTIELS) <= {m.module for m in M.modules()})
    check("au moins interface, soi, mémoire, son", {"interface", "soi", "memoire", "son"} <= set(M.ESSENTIELS))
    check("chaque essentiel dit pourquoi", all(M.essentiel(m) for m in M.ESSENTIELS))
    check("verifier() ne trouve rien", not M.verifier(), "; ".join(M.verifier()[:3]))

    print("2. La décision unique")
    d = M.decision("deploy")
    check("deploy : critique, refusé à distance, enfant", d.niveau == M.CRITIQUE and d.distant and d.enfant == "toujours"
          and d.permis)
    check("deploy depuis une session distante : refusé", not M.decision("deploy", contexte={"distant": True}).permis)
    check("deploy pour le cerveau en ligne de commande : refusé", not M.decision("deploy", contexte={"canal": "cerveau"}).permis)
    check("gmail send : owner_gate", M.niveau("gmail", "send") == M.OWNER_GATE)
    check("appli lancer : action (owner_gate seulement pour les services)", M.niveau("appli", "lancer") == M.ACTION)
    check("weather : lecture", M.niveau("weather") == M.LECTURE)
    check("gmail pour un enfant : refusé d'avance", not M.decision("gmail", contexte={"enfant": True}).permis)
    check("plex_search en mission : permis", M.decision("plex_search", contexte={"canal": "mission"}).permis)
    check("display en mission : refusé (prend la scène)", not M.decision("display", contexte={"canal": "mission"}).permis)
    check("parametres module : owner_gate", M.niveau("parametres", "module") == M.OWNER_GATE)
    check("parametres lire : action, sans accord", M.niveau("parametres", "lire") == M.ACTION)

    print("3. Un essentiel ne se coupe pas")
    fait, phrase = M.basculer("son", False)
    check("basculer(son, false) refusé", not fait and "essentiel" in phrase, phrase)
    check("module inconnu refusé", not M.basculer("inconnu", False)[0])
    C.ecrire_module("son", False, source="test")           # écrit à la main dans le fichier : ignoré quand même
    check("son = false écrit dans le fichier : reste actif", M.actif("son") and "son" not in M.coupes())
    check("… et sound reste servi", "sound" in tous_les_noms(O.build_servers()))

    print("4. Le cerveau : serveurs reconstruits, même session")
    import claude_agent_sdk

    from jarvis_core.socle.moteur import agent_sdk

    vrai_client = claude_agent_sdk.ClaudeSDKClient
    claude_agent_sdk.ClaudeSDKClient = FauxClient
    try:
        cerveau = agent_sdk.AgentBrain()
        cerveau._reprise = None
        asyncio.run(cerveau._ensure("consigne"))
        premier = FauxClient.crees[-1]
        check("premier client : tous les outils", tous_les_noms(
            {k: v for k, v in premier.options.mcp_servers.items() if k != "mempalace"}) == tous)
        cerveau._sid = "session-de-test-1234"
        cerveau._last_turn = __import__("time").monotonic()   # un échange récent, sinon la session paraît « oubliée » selon l'uptime
        cerveau._last_turn = time.monotonic()      # un échange vient d'avoir lieu (sinon : oubli après 30 min de silence)
        asyncio.run(cerveau._ensure("consigne"))
        check("rien de changé : même client", FauxClient.crees[-1] is premier and cerveau._client is premier)

        cerveau._last_turn = time.monotonic()
        fait, phrase = M.basculer("cinema", False, source="test")
        check("couper Cinéma", fait and "coupé" in phrase, phrase)
        check("jarvis.toml : [modules] cinema = false", "cinema = false" in C.chemin().read_text(encoding="utf-8"))
        asyncio.run(cerveau._ensure("consigne"))
        second = FauxClient.crees[-1]
        check("au tour suivant : nouveau client", second is not premier and cerveau._client is second)
        check("… qui REPREND la même session", second.options.resume == "session-de-test-1234", str(second.options.resume))
        servis = tous_les_noms({k: v for k, v in second.options.mcp_servers.items() if k != "mempalace"})
        check("… sans les outils de Cinéma", not (servis & cinema) and servis == tous - cinema, str(servis & cinema))
        check("… ni dans allowed_tools", not any(n.endswith(f"__{o}") for n in second.options.allowed_tools for o in cinema))
        check("… la consigne garde le fil (pas de réveil sur une reprise)", "consigne" in second.options.system_prompt)
    finally:
        claude_agent_sdk.ClaudeSDKClient = vrai_client

    print("5. Un appel resté en vol est refusé clairement")
    r = asyncio.run(O.garde_module(next(t for t in O.tous() if t.name == "tv_app")).handler({"app": "netflix"}))
    check("tv_app enveloppé : refusé, « coupé dans les Paramètres »", r.get("is_error") and "coupé dans les Paramètres" in texte(r),
          texte(r))
    srv = O.build_servers()
    appel = srv["socle"]["instance"]._request_handlers["tools/call"]
    r = asyncio.run(appel.handler(None, SimpleNamespace(name="tv_app", arguments={})))
    check("le serveur ne connaît plus tv_app", bool(getattr(r, "is_error", None) or getattr(r, "isError", None)))
    check("refus_coupe(tv_app) dit le module", "Cinéma" in (M.refus_coupe("tv_app") or ""))
    check("refus_coupe(weather) : rien", M.refus_coupe("weather") is None)

    print("6. Missions")
    from jarvis_core.brain import missions as Mi

    om = Mi.outils_mission()
    check("plex_search hors des missions", "plex_search" not in om)
    check("note_read reste", "note_read" in om)
    check("allowed_tools d'une mission sans Cinéma", not any(n.endswith("__plex_search") for n in Mi.outils_autorises()))
    m = Mi.Mission(id="t", titre="essai", consigne="rien")
    opts = Mi.options_mission(m)
    check("serveur de mission sans Cinéma", not (noms_serveur(opts.mcp_servers[Mi.SERVEUR]) & cinema))

    print("7. Accès MCP")
    from jarvis_core.surfaces import mcp_acces as A

    check("profil cerveau sans Cinéma", not (set(A.outils(A.CERVEAU)) & cinema))
    check("profil sessions sans Cinéma", not (set(A.outils(A.SESSIONS)) & cinema))
    asyncio.run(_scenario_mcp(M, A, C))

    print("8. Fastpath")
    from jarvis_core.desktop import fastpath

    dit = asyncio.run(fastpath.try_fast("mets Netflix sur la télé du salon"))
    check("« mets Netflix sur la télé » : module coupé, dit d'un mot", dit is not None and "Cinéma" in dit and "coupé" in dit, str(dit))
    M.basculer("mains", False, source="test")
    vus: list[str] = []
    fastpath.on_tool = lambda nom, _a: vus.append(nom)
    dit = asyncio.run(fastpath.try_fast("ferme la fenêtre"))
    fastpath.on_tool = None
    check("« ferme la fenêtre » avec Mains coupé : refusé avant l'outil", dit is not None and "coupé" in dit and not vus,
          f"{dit} {vus}")
    check("Mains coupé : window retiré du socle", not (noms_serveur(O.build_servers()["socle"]) & mains))
    M.basculer("mains", True, source="test")
    check("Mains rallumé : window revient", "window" in noms_serveur(O.build_servers()["socle"]))

    print("9. L'outil parametres")
    from jarvis_core.socle.securite import owner_gate
    from jarvis_core.modules.corps.soi.parametres_tools import parametres

    r = asyncio.run(parametres.handler({"action": "modules"}))
    check("action modules : Cinéma COUPÉ, Son essentiel", "Cinéma (cinema) : COUPÉ" in texte(r) and "Son (son) : essentiel" in texte(r),
          texte(r)[:200])
    r = asyncio.run(parametres.handler({"action": "module", "module": "son", "actif": False}))
    check("couper Son à la voix : refusé (essentiel)", r.get("is_error") and "essentiel" in texte(r))
    owner_gate.reset()
    owner_gate.heard("coupe le module météo")
    r = asyncio.run(parametres.handler({"action": "module", "module": "météo", "actif": False}))
    check("couper Météo : l'accord du propriétaire est demandé", r.get("is_error") and "RIEN N'EST FAIT" in texte(r)
          and M.actif("meteo"), texte(r)[:120])
    owner_gate.heard("oui")
    r = asyncio.run(parametres.handler({"action": "module", "module": "météo", "actif": False}))
    check("après « oui » : Météo coupé", not r.get("is_error") and not M.actif("meteo"), texte(r))
    check("weather (socle) retiré", "weather" not in tous_les_noms(O.build_servers()))
    r = asyncio.run(parametres.handler({"action": "module", "module": "meteo", "actif": True}))
    check("le rallumer redemande l'accord", r.get("is_error") and not M.actif("meteo"))
    owner_gate.heard("oui")
    asyncio.run(parametres.handler({"action": "module", "module": "meteo", "actif": True}))
    check("après « oui » : Météo rallumé", M.actif("meteo"))
    from jarvis_core.modules.corps.soi import parametres_tools as PT

    PT._child = lambda: True                                       # un enfant parle
    r = asyncio.run(parametres.handler({"action": "module", "module": "meteo", "actif": False}))
    check("un enfant ne coupe pas un module", r.get("is_error") and "enfant" in texte(r) and M.actif("meteo"))
    from jarvis_core.socle.util._proc import _child as vrai_child

    PT._child = vrai_child

    print("10. Routes /modules")
    _routes(M)

    print("11. Rallumer")
    M.basculer("cinema", True, source="test")
    check("Cinéma rallumé : tout est servi", tous_les_noms(O.build_servers()) == tous)
    check("plex_search revient aux missions", "plex_search" in Mi.outils_mission())

    print(f"\n{'ÉCHECS : ' + ', '.join(FAILS) if FAILS else 'Tout est bon.'}")
    return 1 if FAILS else 0


async def _scenario_mcp(M, A, C) -> None:
    """Le vrai serveur HTTP (profil sessions) : la coupure est relue à chaque requête, sans redémarrer le serveur."""
    from jarvis_core.brain import evenements as E

    E.JOURNAL = TMP / "evenements.jsonl"
    M.basculer("cinema", True, source="test")
    os.environ["JARVIS_MCP_TOKEN"] = JETON_MCP
    A.PORT = PORT_MCP
    tache = asyncio.create_task(A.demarrer())
    await asyncio.sleep(2)
    try:
        code, r = await asyncio.to_thread(post_mcp, {"jsonrpc": "2.0", "id": 1, "method": "tools/list"})
        avant = {t["name"] for t in r.get("result", {}).get("tools", [])}
        check("serveur MCP : plex_search listé tant que Cinéma est actif", code == 200 and "plex_search" in avant, str(code))
        M.basculer("cinema", False, source="test")
        code, r = await asyncio.to_thread(post_mcp, {"jsonrpc": "2.0", "id": 2, "method": "tools/list"})
        apres = {t["name"] for t in r.get("result", {}).get("tools", [])}
        check("Cinéma coupé : plex_search disparaît de tools/list", code == 200 and "plex_search" not in apres
              and apres == avant - {"plex_search"}, str(avant - apres))
        code, r = await asyncio.to_thread(post_mcp, {"jsonrpc": "2.0", "id": 3, "method": "tools/call",
                                                     "params": {"name": "plex_search", "arguments": {"query": "x"}}})
        res = r.get("result", {})
        txt = " ".join(c.get("text", "") for c in res.get("content", []))
        check("appel de plex_search : refusé, « coupé dans les Paramètres »", res.get("isError") and "coupé" in txt, txt[:120])
    finally:
        await A.arreter()
        tache.cancel()
        os.environ.pop("JARVIS_MCP_TOKEN", None)


def _routes(M) -> None:
    from jarvis_core.surfaces import reglages_http as H

    srv = H.demarrer(0)
    port = srv.server_address[1]
    BON = "http://127.0.0.1:8768"

    def req(methode: str, chemin: str, corps: dict | None = None, **entetes: str) -> tuple[int, dict]:
        c = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
        h = {"Host": f"127.0.0.1:{port}", **{k.replace("_", "-"): v for k, v in entetes.items()}}
        brut = json.dumps(corps).encode() if corps is not None else None
        if brut is not None:
            h.setdefault("Content-Type", "application/json")
        c.request(methode, chemin, body=brut, headers=h)
        r = c.getresponse()
        data = r.read()
        c.close()
        return r.status, (json.loads(data) if data else {})

    code, vue = req("GET", "/modules", Origin=BON)
    dests = vue.get("destinations", [])
    mods = {m["module"]: m for d in dests for m in d["modules"]}
    check("GET /modules : 200, 9 destinations, 25 modules", code == 200 and len(dests) == len(M.DESTINATIONS)
          and len(mods) == len(M.modules()), str(code))
    check("… outils, niveau, essentiel, actif", all({"outils", "niveau", "essentiel", "actif"} <= set(m) for m in mods.values()))
    check("… Cinéma coupé, Son essentiel avec sa raison", mods["cinema"]["actif"] is False and mods["son"]["essentiel"]
          and mods["son"]["raison"])
    check("… niveau d'un module = son outil le plus fort", mods["production"]["niveau"] == "critique")
    check("GET /modules depuis une origine étrangère : 403", req("GET", "/modules", Origin="http://evil.example")[0] == 403)
    check("GET /modules avec un Host inattendu : 403", req("GET", "/modules", Host="evil.example")[0] == 403)
    jeton = req("GET", "/config/jeton", Origin=BON)[1].get("jeton", "")
    check("POST sans jeton : 403", req("POST", "/modules/cinema", {"actif": True}, Origin=BON)[0] == 403)
    check("POST avec un faux jeton : 403", req("POST", "/modules/cinema", {"actif": True}, Origin=BON, X_Jarvis_Jeton="faux")[0] == 403)
    check("POST d'une origine étrangère, même avec le jeton : 403",
          req("POST", "/modules/cinema", {"actif": True}, Origin="http://evil.example", X_Jarvis_Jeton=jeton)[0] == 403)
    check("… et Cinéma toujours coupé", not M.actif("cinema"))
    code, r = req("POST", "/modules/son", {"actif": False}, Origin=BON, X_Jarvis_Jeton=jeton)
    check("POST /modules/son : essentiel refusé (400)", code == 400 and "essentiel" in r.get("erreur", ""), str(r))
    check("POST /modules/inconnu : 404", req("POST", "/modules/inconnu", {"actif": False}, Origin=BON, X_Jarvis_Jeton=jeton)[0] == 404)
    check("POST sans booléen : 400", req("POST", "/modules/cinema", {"actif": "oui"}, Origin=BON, X_Jarvis_Jeton=jeton)[0] == 400)
    code, r = req("POST", "/modules/cinema", {"actif": True}, Origin=BON, X_Jarvis_Jeton=jeton)
    check("POST /modules/cinema actif : 200, rallumé", code == 200 and M.actif("cinema") and r.get("destinations"), str(r)[:120])
    code, r = req("POST", "/modules/cinema", {"actif": False}, Origin=BON, X_Jarvis_Jeton=jeton)
    check("POST /modules/cinema coupé : 200", code == 200 and not M.actif("cinema"))
    srv.shutdown()


if __name__ == "__main__":
    raise SystemExit(main())
