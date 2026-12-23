"""Accès MCP pour les autres sessions Claude (14/10, CDC §5.2) : fermé par défaut, jeton, lecture seule, local.

Démarre le vrai serveur HTTP sur un port d'essai (127.0.0.1) ; aucun outil qui écrit, envoie ou lance n'est appelé.

    cd core && .venv/bin/python -m jarvis_core._smoke_mcp_acces
"""
from __future__ import annotations

import asyncio
import json
import logging
import os
import urllib.error
import urllib.request

FAILS: list[str] = []
PORT = 8779
JETON = "jeton-de-test-" + "x" * 20


def check(label: str, ok: bool, detail: str = "") -> None:
    print(("  OK  " if ok else "  ÉCHEC ") + label + (f" ({detail})" if detail and not ok else ""))
    if not ok:
        FAILS.append(label)


def post(corps: dict, jeton: str | None = JETON) -> tuple[int, dict]:
    req = urllib.request.Request(f"http://127.0.0.1:{PORT}/mcp", data=json.dumps(corps).encode(), method="POST",
                                 headers={"Content-Type": "application/json", "Accept": "application/json, text/event-stream",
                                          "MCP-Protocol-Version": "2025-06-18",
                                          **({"Authorization": f"Bearer {jeton}"} if jeton else {})})
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            return r.status, json.loads(r.read() or b"{}")
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read() or b"{}")


async def scenario() -> None:
    from jarvis_core.surfaces import mcp_acces as A
    from jarvis_core.socle.securite import critique
    from jarvis_core.socle.securite import owner_gate
    from jarvis_core.brain.missions import outils_mission
    from jarvis_core.socle.registre import modules as M

    print("1. Fermé par défaut")
    os.environ.pop("JARVIS_MCP_TOKEN", None)
    await asyncio.wait_for(A.demarrer(), 2)
    check("sans JARVIS_MCP_TOKEN : rien ne démarre", True)
    os.environ["JARVIS_MCP_TOKEN"] = "court"
    await asyncio.wait_for(A.demarrer(), 2)
    check("jeton trop court : refusé, rien ne démarre", True)

    print("2. Le serveur, local et à jeton")
    os.environ["JARVIS_MCP_TOKEN"] = JETON
    A.PORT = PORT
    tache = asyncio.create_task(A.demarrer())
    await asyncio.sleep(2)
    code, _ = await asyncio.to_thread(post, {"jsonrpc": "2.0", "id": 1, "method": "tools/list"}, None)
    check("sans jeton : 401", code == 401, str(code))
    code, _ = await asyncio.to_thread(post, {"jsonrpc": "2.0", "id": 1, "method": "tools/list"}, "mauvais" * 5)
    check("mauvais jeton : 401", code == 401, str(code))
    code, r = await asyncio.to_thread(post, {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {
        "protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "essai", "version": "1"}}})
    check("initialize", code == 200 and r.get("result", {}).get("serverInfo", {}).get("name") == "jarvis", str(r)[:200])
    code, r = await asyncio.to_thread(post, {"jsonrpc": "2.0", "id": 2, "method": "tools/list"})
    noms = {t["name"] for t in r.get("result", {}).get("tools", [])}
    # Les lectures de fond (mails, agenda…) sont aux missions SEULES (`canaux` du manifeste) : jamais à une autre session.
    reserves = {o.nom for mod in M.modules() for o in mod.outils if o.canaux and "sessions" not in o.canaux}
    check("outils = ceux d'une mission (lecture, hors scène), sans ceux réservés aux missions",
          noms == set(outils_mission()) - reserves and noms, f"{sorted(noms)} / {sorted(outils_mission())}")
    check("ni mails ni agenda pour une autre session", {"mails_lire", "agenda_lire"} <= reserves and not noms & reserves,
          str(sorted(noms & reserves)))
    check("aucun outil qui écrit ou lance (terminal, deploy, whatsapp, studio, omarchy_run)",
          not noms & {"terminal", "deploy", "whatsapp", "studio", "omarchy_run", "house_command", "computer"})
    check("schémas en JSON Schema", all(t["inputSchema"].get("type") == "object" for t in r["result"]["tools"]))

    print("3. Appels")
    owner_gate.heard("bonjour")                               # une phrase sur place : pas de geste distant en cours
    check("avant : pas de geste distant", critique.distant() is None)
    code, r = await asyncio.to_thread(post, {"jsonrpc": "2.0", "id": 3, "method": "tools/call",
                                             "params": {"name": "list_apps", "arguments": {}}})
    check("un outil exposé répond", code == 200 and not r["result"].get("isError") and r["result"]["content"], str(r)[:200])
    check("l'appel compte comme un geste distant (actions critiques refusées)", critique.distant() is not None)
    code, r = await asyncio.to_thread(post, {"jsonrpc": "2.0", "id": 4, "method": "tools/call",
                                             "params": {"name": "terminal", "arguments": {"command": "ls"}}})
    check("un outil non exposé est refusé", r["result"].get("isError") is True and "non exposé" in json.dumps(r, ensure_ascii=False))

    print("3 bis. Limite de débit (brique B2 du moteur), coupée par défaut")
    from jarvis_core.socle.securite import debit
    appel = {"jsonrpc": "2.0", "id": 5, "method": "tools/call", "params": {"name": "list_apps", "arguments": {}}}
    avant, debit.SEAUX = debit.SEAUX, debit.Seaux(horloge=lambda: 0.0)      # horloge arrêtée : le seau ne se remplit pas
    debit.LIMITES, limites = debit.Limites({**debit.LIMITES.niveaux, "lecture": debit.Limite(2, 1)}), debit.LIMITES
    try:
        reps = [await asyncio.to_thread(post, appel) for _ in range(4)]
        check("coupée : quatre appels de suite passent", all(not r["result"].get("isError") for _, r in reps))
        os.environ["JARVIS_DEBIT_OUTILS"] = "1"
        reps = [await asyncio.to_thread(post, appel) for _ in range(3)]
        check("allumée : les deux premiers appels d'une autre session passent",
              all(not r["result"].get("isError") for _, r in reps[:2]), str(reps[:2])[:200])
        texte = json.dumps(reps[2][1], ensure_ascii=False)
        check("… le troisième est refusé, avec la raison", reps[2][1]["result"].get("isError") is True
              and debit.TEXTE_DEBIT.split("{outil}")[0] in texte, texte[:200])
    finally:
        os.environ.pop("JARVIS_DEBIT_OUTILS", None)
        debit.SEAUX, debit.LIMITES = avant, limites

    print("4. Profil cerveau (un agent en ligne de commande comme cerveau de Jarvis)")
    from jarvis_core.socle.registre import modules as M

    jc = A.jeton_cerveau()
    check("jeton cerveau créé, gardé dans l'environnement du Core", len(jc) >= 24 and os.environ.get(A.VAR_JETON_CERVEAU) == jc)
    check("même jeton d'un appel à l'autre", A.jeton_cerveau() == jc)
    code, r = await asyncio.to_thread(post, {"jsonrpc": "2.0", "id": 5, "method": "tools/list"}, jc)
    noms_c = {t["name"] for t in r.get("result", {}).get("tools", [])}
    critiques = {o.nom for o in M.critiques()}
    check("le même serveur sert le profil cerveau", code == 200 and len(noms_c) > len(noms), f"{code} {len(noms_c)}")
    check("cerveau : lecture ET action (window, tv_app, sound, plex_play…)", {"window", "tv_app", "sound", "plex_play"} <= noms_c,
          str(sorted(noms_c)[:12]))
    check("cerveau : omarchy_run et terminal restent dehors (critiques au registre)", not noms_c & {"omarchy_run", "terminal"})
    check("cerveau : JAMAIS un outil critique", not noms_c & critiques, str(sorted(noms_c & critiques)))
    vus: list = []
    A.RAPPELS["on_tool"] = lambda n, a: vus.append(("outil", n))
    A.RAPPELS["on_tool_result"] = lambda n, t: vus.append(("resultat", n))
    owner_gate.heard("bonjour")
    code, r = await asyncio.to_thread(post, {"jsonrpc": "2.0", "id": 6, "method": "tools/call",
                                             "params": {"name": "list_apps", "arguments": {}}}, jc)
    check("cerveau : un outil répond", code == 200 and not r["result"].get("isError"), str(r)[:200])
    check("cerveau : l'appel n'est PAS un geste distant (il répond à une phrase dite ici)", critique.distant() is None)
    check("cerveau : l'interface voit l'outil et son résultat", vus == [("outil", "list_apps"), ("resultat", "list_apps")], str(vus))
    code, r = await asyncio.to_thread(post, {"jsonrpc": "2.0", "id": 7, "method": "tools/call",
                                             "params": {"name": "house_command", "arguments": {"phrase": "ouvre la porte"}}}, jc)
    check("cerveau : un outil critique est refusé", r["result"].get("isError") is True and "non exposé" in json.dumps(r, ensure_ascii=False))
    code, r = await asyncio.to_thread(post, {"jsonrpc": "2.0", "id": 8, "method": "tools/list"})
    check("le jeton des sessions garde son profil étroit", {t["name"] for t in r["result"]["tools"]} == noms)
    A.RAPPELS["on_tool"] = A.RAPPELS["on_tool_result"] = None
    await A.arreter()
    try:
        await asyncio.wait_for(tache, 10)
    except (asyncio.CancelledError, Exception):  # noqa: BLE001
        pass

    print("5. Démarrage à la demande du profil cerveau (sans JARVIS_MCP_TOKEN)")
    os.environ.pop("JARVIS_MCP_TOKEN", None)
    await asyncio.sleep(0.5)
    ok = await A.assurer_cerveau(10)
    check("assurer_cerveau démarre le serveur et attend qu'il réponde", ok)
    code, _ = await asyncio.to_thread(post, {"jsonrpc": "2.0", "id": 9, "method": "tools/list"}, jc)
    check("… le profil cerveau répond", code == 200, str(code))
    code, _ = await asyncio.to_thread(post, {"jsonrpc": "2.0", "id": 10, "method": "tools/list"}, JETON)
    check("… et pas le profil sessions (pas de JARVIS_MCP_TOKEN)", code == 401, str(code))
    check("deuxième appel : pas de second serveur", await A.assurer_cerveau(2))
    await A.arreter()


def main() -> int:
    logging.disable(logging.CRITICAL)
    from jarvis_core.brain import evenements as E
    import tempfile
    from pathlib import Path

    E.JOURNAL = Path(tempfile.mkdtemp(prefix="smoke-mcp-")) / "evenements.jsonl"
    asyncio.run(scenario())
    print(f"\n{'ÉCHECS : ' + ', '.join(FAILS) if FAILS else 'Tout est bon.'}")
    return 1 if FAILS else 0


if __name__ == "__main__":
    raise SystemExit(main())
