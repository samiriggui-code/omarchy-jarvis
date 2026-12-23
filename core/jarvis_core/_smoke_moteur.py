"""Contrat moteur (§5.1, §5.10 étape 7) : une phrase entre, du texte sort ; Claude par défaut, à l'identique.

Sans réseau ni vrai moteur : un faux AgentBrain, un faux ``omarchy-default-agent``, de faux ``opencode`` / ``codex``
(scripts temporaires) qui répondent, traînent ou échouent.

    cd core && .venv/bin/python -m jarvis_core._smoke_moteur
"""
from __future__ import annotations

import asyncio
import json
import logging
import os
import sys
import tempfile
import time
from pathlib import Path

FAILS: list[str] = []


def check(label: str, ok: bool, detail: str = "") -> None:
    print(("  OK  " if ok else "  ÉCHEC ") + label + (f" ({detail})" if detail and not ok else ""))
    if not ok:
        FAILS.append(label)


class FauxBrain:
    """Le même visage qu'AgentBrain : reply, interrupt, reset, on_tool, on_tool_result."""

    def __init__(self) -> None:
        self.appels: list[tuple] = []
        self.on_tool = None
        self.on_tool_result = None

    async def reply(self, prompt: str, *, system: str) -> str:
        self.appels.append(("reply", prompt, system))
        if self.on_tool:
            self.on_tool("affichage", {"action": "etat"})
        if self.on_tool_result:
            self.on_tool_result("affichage", "rien à l'écran")
        return "réponse de Claude"

    async def interrupt(self) -> None:
        self.appels.append(("interrupt",))

    async def reset(self) -> None:
        self.appels.append(("reset",))


def _script(dossier: Path, nom: str, corps: str) -> Path:
    p = dossier / nom
    p.write_text(f"#!{sys.executable}\nimport json, os, sys, time\n{corps}\n", encoding="utf-8")
    p.chmod(0o755)
    return p


def _env(**kv: str | None) -> None:
    for k, v in kv.items():
        if v is None:
            os.environ.pop(k, None)
        else:
            os.environ[k] = v


async def main_async(tmp: Path) -> None:
    from jarvis_core.socle.moteur import agent_sdk
    from jarvis_core.socle.moteur import moteur as M

    faux = FauxBrain()
    agent_sdk._BRAIN = faux                     # get_brain() rend le faux : c'est lui que MoteurClaude doit relayer
    _env(JARVIS_MOTEUR=None, JARVIS_ROUTAGE_MOTEUR=None, JARVIS_MOTEUR_LOCAL=None, JARVIS_MOTEUR_DELAI=None,
         JARVIS_OPENCODE_BIN=None, JARVIS_CODEX_BIN=None, JARVIS_OPENCODE_MODEL=None, JARVIS_CODEX_MODEL=None,
         XAI_API_KEY=None, JARVIS_BASCULE=None, JARVIS_GROK_MODEL=None, JARVIS_CHAINE=None, JARVIS_BASCULE_PAUSE=None,
         ANTHROPIC_API_KEY=None, JARVIS_AGENTS_OUTILS="0")      # sections 1 à 6 : agents sans outils (la 7 les branche)
    # Hermétique : ni le vrai .env du Core (sa clé xAI changeait le moteur par défaut), ni la vraie mémoire.
    M.ENV_FICHIER = tmp / "absent.env"
    memo: list[tuple] = []
    M.memoriser = lambda demande, reponse, outils=None, *, moteur="": memo.append((moteur, reponse, list(outils or [])))
    M.contexte_recent = lambda *a, **k: "[Derniers échanges]\n- Samir : allume le salon\n  Jarvis : C'est fait.\n\n"
    M.claude_identifie = lambda: True
    M._oublier_choix()

    print("1. Par défaut : Claude, à l'identique")
    m = M.choisir_moteur()
    check("moteur par défaut = claude", isinstance(m, M.MoteurClaude) and m.nom == "claude", type(m).__name__)
    check("même instance d'un appel à l'autre", M.choisir_moteur() is m)
    check("capacités : outils Jarvis et reprise de session", m.capacites.outils_jarvis and m.capacites.reprise_session)
    check("get_brain() existe toujours", agent_sdk.get_brain() is faux)
    vus: list = []
    m.on_tool = lambda n, a: vus.append(("outil", n, a))
    m.on_tool_result = lambda n, t: vus.append(("resultat", n, t))
    check("on_tool posé sur AgentBrain lui-même", faux.on_tool is not None and m.on_tool is faux.on_tool)
    check("on_tool_result posé sur AgentBrain", faux.on_tool_result is not None and m.on_tool_result is faux.on_tool_result)
    r = await m.repondre("L'utilisateur dit : bonjour", consigne="CONSIGNE")
    check("repondre → AgentBrain.reply(demande, system=consigne)",
          faux.appels == [("reply", "L'utilisateur dit : bonjour", "CONSIGNE")], str(faux.appels))
    check("le texte d'AgentBrain revient tel quel", r == "réponse de Claude", r)
    check("les rappels d'outils arrivent au bureau",
          vus == [("outil", "affichage", {"action": "etat"}), ("resultat", "affichage", "rien à l'écran")], str(vus))
    await m.interrompre()
    await m.oublier()
    check("interrompre → interrupt, oublier → reset", faux.appels[1:] == [("interrupt",), ("reset",)], str(faux.appels))

    # Le vrai chemin : providers._agent_structured passe par le contrat et appelle reply comme avant.
    faux.appels.clear()
    from jarvis_core.socle.moteur.providers import AIProviderManager

    try:
        out = await AIProviderManager()._agent_structured("L'utilisateur dit : salut")
        appel = faux.appels[0] if faux.appels else ()
        check("providers._agent_structured → reply une fois, consigne système complète",
              len(faux.appels) == 1 and appel[0] == "reply" and appel[1].endswith("L'utilisateur dit : salut")
              and isinstance(appel[2], str) and len(appel[2]) > 50, str(faux.appels)[:200])
        check("providers rend la réplique dans le ResultPanel", out.get("speech") == "réponse de Claude"
              and out.get("props", {}).get("body") == "réponse de Claude", str(out)[:200])
    except Exception as exc:  # noqa: BLE001
        check("providers._agent_structured joue sans erreur", False, repr(exc))

    src_p = (Path(__file__).parent / "socle" / "moteur" / "providers.py").read_text(encoding="utf-8")
    src_d = (Path(__file__).parent / "desktop" / "agent.py").read_text(encoding="utf-8")
    check("providers passe par choisir_moteur", "choisir_moteur().repondre(" in src_p and "get_brain()" not in src_p)
    check("desktop/agent : rappels et interruption via le contrat",
          src_d.count("choisir_moteur().interrompre()") == 3 and "choisir_moteur().on_tool =" in src_d
          and "get_brain()" not in src_d)

    print("2. JARVIS_MOTEUR=omarchy (faux omarchy-default-agent)")
    bin_dir = tmp / "bin"
    bin_dir.mkdir()
    chemin = os.environ.get("PATH", "")
    os.environ["PATH"] = f"{bin_dir}{os.pathsep}{chemin}"
    trace = tmp / "omarchy-args.txt"
    for agent, attendu in (("opencode", M.MoteurOpencode), ("codex", M.MoteurCodex), ("claude", M.MoteurClaude),
                           ("pi", M.MoteurClaude), ("", M.MoteurClaude)):
        _script(bin_dir, "omarchy-default-agent",
                f"open({str(trace)!r}, 'a').write(repr(sys.argv[1:]) + '\\n')\n"
                + (f"print({agent!r})" if agent else "pass"))
        _env(JARVIS_MOTEUR="omarchy")
        M._oublier_choix()
        m = M.choisir_moteur()
        check(f"agent Omarchy « {agent or '(aucun)'} » → {attendu.__name__}", type(m) is attendu, type(m).__name__)
    check("omarchy-default-agent appelé sans paramètre (lecture seule)",
          set(trace.read_text().split("\n")) <= {"[]", ""}, trace.read_text())
    _env(JARVIS_MOTEUR="omarchy")
    M._oublier_choix()
    M.choisir_moteur()
    M.choisir_moteur()
    check("lu une seule fois par processus", trace.read_text().count("[]") == 6, trace.read_text())
    (bin_dir / "omarchy-default-agent").unlink()
    M._oublier_choix()
    check("sans omarchy-default-agent → Claude", type(M.choisir_moteur()) is M.MoteurClaude)
    _env(JARVIS_MOTEUR="nimportequoi")
    M._oublier_choix()
    check("JARVIS_MOTEUR inconnu → Claude", type(M.choisir_moteur()) is M.MoteurClaude)
    os.environ["PATH"] = chemin

    print("3. Adaptateurs en ligne de commande (faux exécutables)")
    argv_f = tmp / "argv.json"
    env_f = tmp / "env.json"
    oc = _script(tmp, "faux-opencode",
                 f"json.dump(sys.argv[1:], open({str(argv_f)!r}, 'w'))\n"
                 f"json.dump(os.environ.get('OPENCODE_CONFIG_CONTENT'), open({str(env_f)!r}, 'w'))\n"
                 "print(json.dumps({'type': 'step_start', 'part': {'type': 'step-start'}}))\n"
                 "print(json.dumps({'type': 'text', 'part': {'type': 'text', 'text': 'Je réfléchis.'}}))\n"
                 "print(json.dumps({'type': 'text', 'part': {'type': 'text', 'text': 'Bonjour à vous.'}}))\n")
    _env(JARVIS_MOTEUR="opencode", JARVIS_OPENCODE_BIN=str(oc), JARVIS_OPENCODE_MODEL="ollama/qwen3")
    M._oublier_choix()
    m = M.choisir_moteur()
    check("JARVIS_MOTEUR=opencode → MoteurOpencode", type(m) is M.MoteurOpencode)
    check("capacités déclarées : ni outils Jarvis ni reprise", not m.capacites.outils_jarvis and not m.capacites.reprise_session)
    faux.appels.clear()
    r = await m.repondre("L'utilisateur dit : salut", consigne="Tu es Jarvis.")
    args = json.loads(argv_f.read_text())
    check("opencode : texte du dernier message", r == "Bonjour à vous.", r)
    check("opencode run --pure --format json -m <modèle>",
          args[:4] == ["run", "--pure", "--format", "json"] and "-m" in args and args[args.index("-m") + 1] == "ollama/qwen3",
          str(args[:8]))
    check("consigne et demande passent dans le message", "Tu es Jarvis." in args[-1] and args[-1].endswith("salut"), args[-1][-80:])
    conf = json.loads(json.loads(env_f.read_text()))
    check("opencode : tous ses outils refusés", conf["permission"].get("*") == "deny" and conf["permission"]["bash"] == "deny")
    check("Claude pas dérangé quand opencode répond", faux.appels == [], str(faux.appels))
    vus.clear()
    m.on_tool = lambda n, a: vus.append(n)
    check("les rappels posés sur l'adaptateur vont aussi au repli Claude", faux.on_tool is not None and faux.on_tool is m.on_tool)

    # Délai dépassé → repli
    lent = _script(tmp, "opencode-lent", "time.sleep(30)")
    _env(JARVIS_OPENCODE_BIN=str(lent), JARVIS_MOTEUR_DELAI="1")
    grab = Grab()
    logging.getLogger("jarvis.moteur").addHandler(grab)
    t0 = time.monotonic()
    r = await m.repondre("L'utilisateur dit : salut", consigne="C")
    dt = time.monotonic() - t0
    check("délai dépassé → Claude répond", r == "réponse de Claude" and faux.appels[-1][0] == "reply", r)
    check("délai tenu (≈ 1 s)", dt < 5, f"{dt:.1f} s")
    check("le refus est dit clairement", any("indisponible" in l and "Claude reprend la main" in l for l in grab.lines), str(grab.lines))

    # Erreur → repli
    casse = _script(tmp, "opencode-casse", "sys.stderr.write('Error: no provider configured\\n'); sys.exit(3)")
    _env(JARVIS_OPENCODE_BIN=str(casse), JARVIS_MOTEUR_DELAI="10")
    grab.lines.clear()
    faux.appels.clear()
    r = await m.repondre("L'utilisateur dit : salut", consigne="C")
    check("erreur → Claude répond", r == "réponse de Claude" and len(faux.appels) == 1, r)
    check("l'erreur du CLI est dans le journal", any("code 3" in l and "no provider" in l for l in grab.lines), str(grab.lines))

    refus = _script(tmp, "opencode-refus",
                    "print(json.dumps({'type': 'error', 'error': {'name': 'APIError', 'data': "
                    "{'message': 'free tier refused', 'statusCode': 403}}})); sys.exit(1)")
    _env(JARVIS_OPENCODE_BIN=str(refus))
    grab.lines.clear()
    faux.appels.clear()
    r = await m.repondre("x", consigne="C")
    check("événement d'erreur JSON (403) → Claude, motif lu", r == "réponse de Claude"
          and any("APIError : free tier refused" in l for l in grab.lines), str(grab.lines))

    vide = _script(tmp, "opencode-vide", "pass")
    _env(JARVIS_OPENCODE_BIN=str(vide))
    faux.appels.clear()
    r = await m.repondre("x", consigne="C")
    check("réponse vide → Claude", r == "réponse de Claude" and len(faux.appels) == 1, r)
    _env(JARVIS_OPENCODE_BIN=str(tmp / "absent"))
    faux.appels.clear()
    r = await m.repondre("x", consigne="C")
    check("exécutable absent → Claude", r == "réponse de Claude" and len(faux.appels) == 1, r)

    # Interruption : le CLI en cours est tué
    _env(JARVIS_OPENCODE_BIN=str(lent), JARVIS_MOTEUR_DELAI="30")
    faux.appels.clear()
    tache = asyncio.ensure_future(m.repondre("x", consigne="C"))
    await asyncio.sleep(0.8)
    t0 = time.monotonic()
    await m.interrompre()
    r = await asyncio.wait_for(tache, timeout=10)
    check("interrompre tue le CLI en cours (puis repli)", time.monotonic() - t0 < 5 and ("interrupt",) in faux.appels, str(faux.appels))

    # Codex : -o fichier, bac à sable en lecture seule
    cx = _script(tmp, "faux-codex",
                 f"json.dump(sys.argv[1:], open({str(argv_f)!r}, 'w'))\n"
                 "a = sys.argv[1:]\n"
                 "open(a[a.index('-o') + 1], 'w').write('Bonjour, ici Codex.\\n')\n"
                 "print('[journal de codex] tokens used: 12')\n")
    _env(JARVIS_MOTEUR="codex", JARVIS_CODEX_BIN=str(cx), JARVIS_MOTEUR_DELAI="10")
    M._oublier_choix()
    m = M.choisir_moteur()
    faux.appels.clear()
    r = await m.repondre("L'utilisateur dit : salut", consigne="Tu es Jarvis.")
    args = json.loads(argv_f.read_text())
    check("JARVIS_MOTEUR=codex → MoteurCodex", type(m) is M.MoteurCodex)
    check("codex : dernière réponse lue dans -o", r == "Bonjour, ici Codex.", r)
    check("codex exec --sandbox read-only --skip-git-repo-check --ephemeral",
          args[0] == "exec" and args[args.index("--sandbox") + 1] == "read-only"
          and "--skip-git-repo-check" in args and "--ephemeral" in args, str(args[:10]))
    check("Claude pas dérangé quand codex répond", faux.appels == [])
    cxk = _script(tmp, "codex-casse", "sys.stderr.write('Not logged in\\n'); sys.exit(1)")
    _env(JARVIS_CODEX_BIN=str(cxk))
    r = await m.repondre("x", consigne="C")
    check("codex non connecté → Claude", r == "réponse de Claude", r)

    print("4. Routage local / Claude (§5.1)")
    _env(JARVIS_MOTEUR=None, JARVIS_ROUTAGE_MOTEUR=None, JARVIS_OPENCODE_BIN=str(oc), JARVIS_MOTEUR_DELAI="10")
    M._oublier_choix()
    check("routage désactivé par défaut", not M.routage_actif() and M.router("bonjour") == "claude")
    check("sans routage, choisir_moteur reste Claude", type(M.choisir_moteur()) is M.MoteurClaude)
    _env(JARVIS_ROUTAGE_MOTEUR="1")
    M._oublier_choix()
    conversation = ["bonjour", "merci beaucoup", "comment ça va ?", "tu es drôle", "raconte-moi une blague",
                    "Persona : Jarvis\nL'utilisateur dit : salut Jarvis"]
    action = ["allume la lumière du salon", "mets Netflix sur la télé", "quelle heure est-il ?", "quel temps fera-t-il demain",
              "envoie un WhatsApp à Léa", "montre-moi l'architecture", "qu'est-ce qu'on a dit hier sur IchiVol ?",
              "ouvre VS Code", "Consigne interne : étape 2 du brief", "lance le film Stargate", "cherche le prix du cuivre",
              "x" * 250, ""]
    for p in conversation:
        check(f"conversation → local : {p[-30:]!r}", M.router(p) == "opencode", M.router(p))
    for p in action:
        check(f"action / outil → claude : {p[:30]!r}", M.router(p) == "claude", M.router(p))
    _env(JARVIS_MOTEUR_LOCAL="codex")
    check("JARVIS_MOTEUR_LOCAL=codex", M.router("bonjour") == "codex")
    _env(JARVIS_MOTEUR_LOCAL="claude")
    check("JARVIS_MOTEUR_LOCAL=claude → tout à Claude", M.router("bonjour") == "claude")
    _env(JARVIS_MOTEUR_LOCAL=None)
    M._oublier_choix()
    rt = M.choisir_moteur()
    check("routage actif → MoteurRoute (claude + opencode)", isinstance(rt, M.MoteurRoute)
          and set(rt.moteurs) == {"claude", "opencode"}, type(rt).__name__)
    rt.on_tool = lambda n, a: None
    check("rappels posés sur tous les moteurs", faux.on_tool is rt.on_tool and rt.moteurs["opencode"].on_tool is rt.on_tool)
    faux.appels.clear()
    r1 = await rt.repondre("L'utilisateur dit : bonjour", consigne="C")
    r2 = await rt.repondre("L'utilisateur dit : allume la lumière", consigne="C")
    check("conversation servie par opencode", r1 == "Bonjour à vous.", r1)
    check("action servie par Claude (avec ses outils)", r2 == "réponse de Claude" and len(faux.appels) == 1, r2)
    faux.appels.clear()
    await rt.interrompre()
    check("interrompre vaut pour tous les moteurs (Claude compris)", ("interrupt",) in faux.appels, str(faux.appels))
    _env(JARVIS_ROUTAGE_MOTEUR=None, JARVIS_OPENCODE_BIN=None, JARVIS_CODEX_BIN=None, JARVIS_MOTEUR_DELAI=None,
         JARVIS_OPENCODE_MODEL=None)
    M._oublier_choix()

    print("5. Bascule Claude ↔ Grok 4.7 (sans réseau)")
    check("sans clé xAI, le défaut reste Claude", type(M.choisir_moteur()) is M.MoteurClaude)
    check("la phrase d'échec de Claude est reconnue",
          M.phrase_echec_claude("Je n'arrive pas à joindre mon moteur de raisonnement pour le moment."))
    check("la limite hebdo de Claude est un échec",
          M.motif_indisponible("You've hit your weekly limit · resets 5am (Europe/Paris)") == "sans crédit")
    check("une clé absente est un échec",
          M.motif_indisponible("Not logged in · Please run /login") == "clé absente")
    check("une phrase normale n'est pas un échec",
          M.motif_indisponible("Il est vingt et une heures.") == "")
    # Les faux positifs du 16/10 : une vraie réponse qui contient « crédits », « quota », « clé d'API »…
    for normale in ("Il te reste trois mille crédits ElevenLabs.", "Ta clé d'API Freebox est bien enregistrée.",
                    "Le quota de la box est à moitié utilisé.", "La facture est payée, le billing est à jour.",
                    "Le serveur est overloaded, je le redémarre.", "Tu as atteint la limite de vitesse sur l'A7."):
        check(f"vraie réponse, pas une panne : « {normale[:40]} »", M.motif_indisponible(normale) == "",
              M.motif_indisponible(normale))
    check("HTTP 429 → limite", M.motif_erreur_api(429, "") == "limite")
    check("HTTP 429 + « You've hit your weekly limit » → sans crédit",
          M.motif_erreur_api(429, "You've hit your weekly limit") == "sans crédit")
    check("HTTP 402 → sans crédit", M.motif_erreur_api(402) == "sans crédit")
    check("HTTP 401 / 403 → clé absente", M.motif_erreur_api(401) == M.motif_erreur_api(403) == "clé absente")
    check("erreur inconnue → bloqué", M.motif_erreur_api(None, "Connection reset") == "bloqué")
    check("pause : limite 15 min, clé absente 30 min, bloqué 0",
          (M._pause_s("limite"), M._pause_s("clé absente"), M._pause_s("bloqué")) == (900.0, 1800.0, 0.0))
    appels: list[tuple] = []
    charges: list[list] = []
    systemes: list[str] = []

    def faux_grok(cle: str, modele: str, messages: list, tools: list) -> dict:
        dernier = messages[-1].get("content") if messages else ""
        appels.append((cle, modele, dernier if isinstance(dernier, str) else ""))
        if messages and isinstance(messages[0], dict) and messages[0].get("role") == "system":
            systemes.append(str(messages[0].get("content") or ""))
        noms = [t.get("function", {}).get("name") for t in tools]
        charges.append(noms)
        if cle == "sans-credit":
            raise M.MoteurIndisponible(f"{M.motif_erreur_api(402, '')} (HTTP 402 : run out of credits)")
        faits = [m for m in messages if isinstance(m, dict) and m.get("role") == "tool"]
        if any("21 h" in str(m.get("content") or "") for m in faits):
            return {"role": "assistant", "content": "Il est vingt et une heures."}
        if "heure" in noms:
            return {"role": "assistant", "content": "", "tool_calls": [
                {"id": "appel-1", "type": "function", "function": {"name": "heure", "arguments": "{}"}},
            ]}
        # Les messages seulement, pas la consigne système (sa carte des outils peut dire « toutes les heures »).
        texte_msgs = " ".join(str(m.get("content") or "") for m in messages
                              if isinstance(m, dict) and m.get("role") != "system")
        if "ToolSearch" in noms and "heure" in texte_msgs:
            return {"role": "assistant", "content": "", "tool_calls": [
                {"id": "appel-cherche", "type": "function",
                 "function": {"name": "ToolSearch", "arguments": '{"query": "select:mcp__monde__heure"}'}},
            ]}
        return {"role": "assistant", "content": "Réponse de Grok."}

    vrai = M.MoteurGrok.appel
    M.MoteurGrok.appel = staticmethod(faux_grok)
    try:
        _env(XAI_API_KEY="cle-test", JARVIS_GROK_MODEL="grok-4.7", JARVIS_TOOL_SEARCH=None)
        M._oublier_choix()
        b = M.choisir_moteur()
        check("clé xAI → bascule, Claude reste le principal", isinstance(b, M.MoteurBascule)
              and b.principal.nom == "claude" and b.secours.nom == "grok", type(b).__name__)
        faux.appels.clear()
        memo.clear()
        r = await b.repondre("L'utilisateur dit : salut", consigne="Tu es Jarvis.")
        check("Claude répond : Grok n'est pas appelé", r == "réponse de Claude" and appels == [], r)
        check("Claude a répondu : rien d'écrit par le contrat (agent_sdk écrit sa mémoire lui-même)", memo == [], str(memo))

        async def bloque(prompt: str, *, system: str) -> str:
            faux.echec = "limite"                  # ce que pose AgentBrain sur un résultat HTTP 429
            return "Je n'arrive pas à joindre mon moteur de raisonnement pour le moment."

        faux.reply = bloque  # type: ignore[method-assign]
        r = await b.repondre("L'utilisateur dit : salut", consigne="Tu es Jarvis.")
        check("Claude en limite (code 429) → Grok 4.7 prend ce tour", r == "Réponse de Grok." and appels[-1][1] == "grok-4.7", r)
        consigne_grok = systemes[-1] if systemes else ""
        check("Grok reçoit la compétence Jarvis",
              "Règles qui ne changent pas, quel que soit le cerveau" in consigne_grok, consigne_grok[:80])
        check("Grok reçoit les règles de voix",
              "Tu parles à voix haute" in consigne_grok and "via une synthèse vocale" in consigne_grok,
              consigne_grok[:80])
        check("Grok reçoit les derniers échanges du fil", "Derniers échanges" in appels[-1][2], appels[-1][2][:80])
        check("le tour de Grok entre dans la mémoire", memo and memo[-1][:2] == ("grok", "Réponse de Grok."), str(memo))
        systemes_local: list[str] = []
        vrai_local = M.MoteurLocal.appel

        def faux_local(cle: str, modele: str, messages: list, tools: list) -> dict:
            if messages and isinstance(messages[0], dict) and messages[0].get("role") == "system":
                systemes_local.append(str(messages[0].get("content") or ""))
            return {"role": "assistant", "content": "Réponse locale."}

        M.MoteurLocal.appel = staticmethod(faux_local)
        try:
            r_local = await M.MoteurLocal().repondre("L'utilisateur dit : salut", consigne="Tu es Jarvis.")
        finally:
            M.MoteurLocal.appel = vrai_local
        consigne_local = systemes_local[-1] if systemes_local else ""
        check("le modèle local sans outils reçoit la compétence et les règles de voix",
              r_local == "Réponse locale."
              and "Règles qui ne changent pas, quel que soit le cerveau" in consigne_local
              and "via une synthèse vocale" in consigne_local,
              consigne_local[:80])
        check("Claude est écarté 15 min", b.etat()[0]["motif"] == "limite" and b.etat()[0]["ecarte_s"] > 800, str(b.etat()))
        n_claude = len(faux.appels)
        await b.repondre("L'utilisateur dit : et demain ?", consigne="Tu es Jarvis.")
        check("tant qu'il est écarté, Claude n'est même pas essayé", len(faux.appels) == n_claude, str(faux.appels[-1:]))

        # Une réponse normale de Claude qui parle de crédits ne fait plus basculer.
        b._ecarte.clear()

        async def credits(prompt: str, *, system: str) -> str:
            faux.echec = ""
            return "Il te reste trois mille crédits ElevenLabs."

        faux.reply = credits  # type: ignore[method-assign]
        n_grok = len(appels)
        r = await b.repondre("L'utilisateur dit : combien de crédits ?", consigne="Tu es Jarvis.")
        check("« il te reste trois mille crédits » : Claude répond, pas de bascule",
              r == "Il te reste trois mille crédits ElevenLabs." and len(appels) == n_grok, r)
        # « interrompu » : des outils ont pu agir, on ne rejoue pas la demande ailleurs.

        async def coupe(prompt: str, *, system: str) -> str:
            faux.echec = "interrompu"
            return "Je me suis interrompu en route. Redites-moi ce que vous vouliez, je vérifie où j'en étais."

        faux.reply = coupe  # type: ignore[method-assign]
        r = await b.repondre("L'utilisateur dit : éteins tout", consigne="Tu es Jarvis.")
        check("Claude interrompu en route : pas rejoué sur Grok", r.startswith("Je me suis interrompu") and len(appels) == n_grok, r)
        faux.reply = bloque  # type: ignore[method-assign]
        check("ce tour n'envoie que le socle et ToolSearch",
              "ToolSearch" in charges[0] and "sound" in charges[0] and "freebox" not in charges[0],
              str(charges[0][:8]))
        _env(JARVIS_TOOL_SEARCH="0")
        tout, reste = M._exposition(M.outils_jarvis())
        noms_tout = [s["function"]["name"] for s in tout]
        check("JARVIS_TOOL_SEARCH=0 charge tout le catalogue",
              "freebox" in noms_tout and "ToolSearch" not in noms_tout and reste == {}, str(len(noms_tout)))
        _env(JARVIS_TOOL_SEARCH=None)
        large = {f"outil_{i}": type("O", (), {"name": f"outil_{i}", "description": "maison télé"})() for i in range(6)}
        quatre, _, _, tronque = M._choisir_differes("maison télé", large, set())
        check("une recherche charge quatre outils au plus", len(quatre) == 4 and tronque, str(len(quatre)))
        un, _, _, _ = M._choisir_differes("select:mcp__maison__outil_2,mcp__maison__outil_4", large, set())
        check("select ne charge que les outils nommés", [o.name for o in un] == ["outil_2", "outil_4"])

        class _Heure:
            name = "heure"
            description = "Donne l'heure."
            input_schema: dict = {}

            async def handler(self, args: dict) -> dict:
                return {"content": [{"type": "text", "text": "21 h 42"}]}

        vrai_catalogue = M.MoteurGrok.__dict__["catalogue"]
        M.MoteurGrok.catalogue = staticmethod(lambda: [_Heure()])
        vus: list = []
        b.on_tool = lambda n, a: vus.append(n)
        avant = len(charges)
        try:
            r = await b.repondre("L'utilisateur dit : quelle heure est-il ?", consigne="Tu es Jarvis.")
        finally:
            M.MoteurGrok.catalogue = vrai_catalogue
        suite = charges[avant:]
        check("l'outil différé n'est pas dans le premier envoi", suite[0] == ["ToolSearch"], str(suite[0]))
        check("ToolSearch le charge, puis Grok l'appelle et dit le résultat",
              r == "Il est vingt et une heures." and vus == ["ToolSearch", "heure"] and any("heure" in noms for noms in suite[1:]),
              f"{r} {vus} {suite}")
        _env(JARVIS_MOTEUR="grok", XAI_API_KEY="sans-credit")
        M._oublier_choix()
        g = M.choisir_moteur()
        faux.reply = FauxBrain.reply.__get__(faux, FauxBrain)  # type: ignore[method-assign]
        faux.echec = ""
        faux.appels.clear()
        r = await g.repondre("L'utilisateur dit : salut", consigne="C")
        check("Grok sans crédit → Claude prend ce tour", r == "réponse de Claude" and len(faux.appels) == 1, r)
        check("… et Grok est écarté (402)", g.etat()[0]["motif"].startswith("sans crédit"), str(g.etat()))
        _env(JARVIS_MOTEUR=None, JARVIS_BASCULE="0", XAI_API_KEY="cle-test")
        M._oublier_choix()
        check("JARVIS_BASCULE=0 → Claude seul, même avec une clé", type(M.choisir_moteur()) is M.MoteurClaude)

        print("6. Chaîne réglable (JARVIS_CHAINE) et cerveau seul en panne")
        cx_ok = _script(tmp, "codex-chaine",
                        "a = sys.argv[1:]\nopen(a[a.index('-o') + 1], 'w').write('Ici Codex, en relève.\\n')\n")
        _env(JARVIS_BASCULE=None, JARVIS_CHAINE="claude,grok,codex", XAI_API_KEY="sans-credit",
             JARVIS_CODEX_BIN=str(cx_ok), JARVIS_MOTEUR_DELAI="10")
        M._oublier_choix()
        c = M.choisir_moteur()
        check("JARVIS_CHAINE=claude,grok,codex → trois maillons", [m.nom for m in c.moteurs] == ["claude", "grok", "codex"],
              str([m.nom for m in c.moteurs]))
        check("un maillon en ligne de commande n'a pas de repli propre", c.moteurs[2].repli is None)
        faux.reply = bloque  # type: ignore[method-assign]
        memo.clear()
        r = await c.repondre("L'utilisateur dit : salut", consigne="C")
        check("Claude en limite, Grok sans crédit → Codex répond", r == "Ici Codex, en relève.", r)
        check("le tour de Codex entre dans la mémoire", memo and memo[-1][:2] == ("codex", "Ici Codex, en relève."), str(memo))
        _env(JARVIS_CODEX_BIN=str(tmp / "absent"))
        c._ecarte.clear()
        r = await c.repondre("L'utilisateur dit : salut", consigne="C")
        check("toute la chaîne en panne → une phrase, pas une exception", r == M.AUCUN_CERVEAU, r)
        # L'abonnement d'abord, la clé d'API en relève : chacun sa connexion, une clé refusée ne touche pas l'abonnement.
        from jarvis_core.socle.moteur import agent_sdk
        from jarvis_core.socle.moteur._claude import sur_la_cle

        _env(JARVIS_CHAINE="claude,claude-api,grok", XAI_API_KEY="sans-credit", ANTHROPIC_API_KEY="cle-test")
        M._oublier_choix()
        c = M.choisir_moteur()
        check("JARVIS_CHAINE=claude,claude-api,grok → abonnement, clé d'API, Grok",
              [m.nom for m in c.moteurs] == ["claude", "claude-api", "grok"], str([m.nom for m in c.moteurs]))
        check("claude-api est un maillon sans repli propre, sur sa clé", M.MoteurClaudeApi._identifie())
        vrai_api, brain_api = agent_sdk.get_brain_api, FauxBrain()
        agent_sdk.get_brain_api = lambda: brain_api  # type: ignore[assignment]
        faux.reply = bloque  # type: ignore[method-assign]
        r = await c.repondre("L'utilisateur dit : salut", consigne="C")
        check("abonnement en limite → la clé d'API répond", c.dernier == "claude-api", c.dernier)
        c._ecarte.clear()
        _env(ANTHROPIC_API_KEY=None)
        vrai_fichier, M.ENV_FICHIER = M.ENV_FICHIER, tmp / "absent.env"
        c.dernier = ""
        check("sans clé, claude-api ne se dit pas identifié", not M.MoteurClaudeApi._identifie())
        M.ENV_FICHIER = vrai_fichier
        agent_sdk.get_brain_api = vrai_api  # type: ignore[assignment]
        faux.reply = FauxBrain.reply.__get__(faux, FauxBrain)  # type: ignore[method-assign]
        _env(ANTHROPIC_API_KEY=None)
        check("sans clé, une valeur factice : jamais de repli silencieux sur le forfait", sur_la_cle()["ANTHROPIC_API_KEY"] == "sans-cle-api")
        check("le jeton du forfait est écarté", sur_la_cle()["CLAUDE_CODE_OAUTH_TOKEN"] == "" and sur_la_cle()["ANTHROPIC_AUTH_TOKEN"] == "")
        faux.reply = bloque  # type: ignore[method-assign]
        # Un cerveau seul en panne (sans chaîne) : providers rattrape l'exception.
        _env(JARVIS_CHAINE=None, JARVIS_BASCULE="0", XAI_API_KEY=None)
        M._oublier_choix()
        from jarvis_core.socle.moteur.providers import AIProviderManager

        try:
            out = await AIProviderManager()._agent_structured("L'utilisateur dit : salut")
            check("Claude seul en panne → providers répond quand même", out.get("speech") == M.AUCUN_CERVEAU,
                  str(out.get("speech")))
        except Exception as exc:  # noqa: BLE001
            check("Claude seul en panne → providers répond quand même", False, repr(exc))
        faux.reply = FauxBrain.reply.__get__(faux, FauxBrain)  # type: ignore[method-assign]
        faux.echec = ""

        print("7. Agents en ligne de commande AVEC les outils de Jarvis (serveur MCP, profil cerveau)")
        from jarvis_core.surfaces import mcp_acces as A

        vrai_assurer = A.assurer_cerveau

        async def assurer_faux(delai: float = 10.0) -> bool:
            return True

        A.assurer_cerveau = assurer_faux                 # pas de vrai serveur ici (_smoke_mcp_acces le teste)
        os.environ[A.VAR_JETON_CERVEAU] = "jeton-cerveau-de-test-" + "z" * 10
        trace_env = tmp / "env-outils.json"
        cx_outils = _script(tmp, "codex-outils",
                            f"json.dump({{'argv': sys.argv[1:], 'jeton': os.environ.get({A.VAR_JETON_CERVEAU!r})}}, "
                            f"open({str(trace_env)!r}, 'w'))\n"
                            "a = sys.argv[1:]\nopen(a[a.index('-o') + 1], 'w').write('La télé est allumée.\\n')\n")
        oc_outils = _script(tmp, "opencode-outils",
                            f"json.dump({{'conf': os.environ.get('OPENCODE_CONFIG_CONTENT'), 'msg': sys.argv[-1]}}, "
                            f"open({str(trace_env)!r}, 'w'))\n"
                            "print(json.dumps({'type': 'text', 'part': {'type': 'text', 'text': 'Fait.'}}))\n")
        try:
            _env(JARVIS_AGENTS_OUTILS=None, JARVIS_BASCULE="0", JARVIS_MOTEUR="codex", JARVIS_CODEX_BIN=str(cx_outils),
                 JARVIS_MOTEUR_DELAI="10")
            M._oublier_choix()
            m = M.choisir_moteur()
            check("par défaut, un agent en ligne de commande a les outils de Jarvis", m.capacites.outils_jarvis)
            r = await m.repondre("L'utilisateur dit : allume la télé", consigne="Tu es Jarvis.")
            vu = json.loads(trace_env.read_text())
            a = vu["argv"]
            check("codex : serveur MCP jarvis en HTTP sur 127.0.0.1",
                  f'mcp_servers.jarvis.url="{A.url()}"' in a, str(a)[:300])
            check("codex : le jeton passe par le NOM d'une variable, jamais sur la ligne de commande",
                  f'mcp_servers.jarvis.bearer_token_env_var="{A.VAR_JETON_CERVEAU}"' in a
                  and not any(os.environ[A.VAR_JETON_CERVEAU] in x for x in a) and vu["jeton"] == os.environ[A.VAR_JETON_CERVEAU])
            check("codex : toujours en lecture seule pour ses propres outils", a[a.index("--sandbox") + 1] == "read-only")
            check("codex : la consigne lui dit qu'il a les outils et la compétence jarvis",
                  "compétence « jarvis »" in a[-1] and "aucun outil" not in a[-1], a[-1][:200])
            check("codex : réponse lue", r == "La télé est allumée.", r)
            _env(JARVIS_MOTEUR="opencode", JARVIS_OPENCODE_BIN=str(oc_outils))
            M._oublier_choix()
            m = M.choisir_moteur()
            r = await m.repondre("L'utilisateur dit : allume la télé", consigne="Tu es Jarvis.")
            conf = json.loads(json.loads(trace_env.read_text())["conf"])
            serveur = conf["mcp"].get("jarvis", {})
            check("opencode : serveur MCP jarvis distant, jeton lu dans l'environnement",
                  serveur.get("type") == "remote" and serveur.get("url") == A.url()
                  and serveur.get("headers", {}).get("Authorization") == f"Bearer {{env:{A.VAR_JETON_CERVEAU}}}", str(serveur))
            check("opencode : ses outils fermés, seuls ceux de Jarvis permis",
                  conf["permission"]["*"] == "deny" and conf["permission"]["bash"] == "deny"
                  and conf["permission"].get("jarvis_*") == "allow", str(conf["permission"]))
            # Les outils appelés par l'agent, via le serveur, arrivent à l'interface comme ceux de Claude.
            m.on_tool = lambda n, a: None
            pendant: list = []
            ancien_lancer = asyncio.create_subprocess_exec

            async def espion(*args, **kw):
                pendant.append(A.RAPPELS.get("on_tool"))
                return await ancien_lancer(*args, **kw)

            asyncio.create_subprocess_exec = espion           # type: ignore[assignment]
            try:
                await m.repondre("L'utilisateur dit : allume la télé", consigne="Tu es Jarvis.")
            finally:
                asyncio.create_subprocess_exec = ancien_lancer  # type: ignore[assignment]
            check("… posés pendant le tour, retirés après", pendant and pendant[0] is m.on_tool
                  and A.RAPPELS.get("on_tool") is None, str(pendant))

            async def assurer_ko(delai: float = 10.0) -> bool:
                return False

            A.assurer_cerveau = assurer_ko
            r = await m.repondre("L'utilisateur dit : allume la télé", consigne="Tu es Jarvis.")
            conf = json.loads(json.loads(trace_env.read_text())["conf"])
            check("serveur MCP indisponible : il répond quand même, sans outils", r == "Fait." and conf["mcp"] == {}, r)
            _env(JARVIS_AGENTS_OUTILS="0")
            check("JARVIS_AGENTS_OUTILS=0 : retour à l'agent qui parle seulement", not m.capacites.outils_jarvis)
        finally:
            A.assurer_cerveau = vrai_assurer
            os.environ.pop(A.VAR_JETON_CERVEAU, None)
    finally:
        M.MoteurGrok.appel = vrai
        _env(XAI_API_KEY=None, JARVIS_BASCULE=None, JARVIS_GROK_MODEL=None, JARVIS_MOTEUR=None, JARVIS_TOOL_SEARCH=None,
             JARVIS_CHAINE=None, JARVIS_CODEX_BIN=None, JARVIS_MOTEUR_DELAI=None)
        M._oublier_choix()


class Grab(logging.Handler):
    def __init__(self) -> None:
        super().__init__()
        self.lines: list[str] = []

    def emit(self, record: logging.LogRecord) -> None:
        self.lines.append(record.getMessage())


def main() -> int:
    logging.basicConfig(level=logging.CRITICAL)
    logging.getLogger("jarvis.moteur").setLevel(logging.INFO)
    logging.getLogger("jarvis.moteur").propagate = False
    logging.getLogger("jarvis.moteur").addHandler(logging.NullHandler())   # pas d'écho sur la console
    with tempfile.TemporaryDirectory(prefix="jarvis-smoke-moteur-") as tmp:
        asyncio.run(main_async(Path(tmp)))
    print(f"\n{'ÉCHECS : ' + ', '.join(FAILS) if FAILS else 'tout est vert'}")
    return 1 if FAILS else 0


if __name__ == "__main__":
    sys.exit(main())
