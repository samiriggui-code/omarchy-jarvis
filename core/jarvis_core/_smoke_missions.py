"""Missions (§5.9) : lancement, progression, fin, notification, échec, arrêt, reprise, plafond, dossier, permissions.

Avec un faux `ClaudeSDKClient` (aucun appel à Claude), dans des dossiers temporaires (JARVIS_MISSIONS_DIR, journal de
la mémoire détourné) : rien n'est écrit dans le vrai état de Jarvis.

    cd core && .venv/bin/python -m jarvis_core._smoke_missions
"""
from __future__ import annotations

import asyncio
import inspect
import logging
import os
import shutil
import tempfile
from pathlib import Path

FAILS: list[str] = []


def check(label: str, ok: bool, detail: str = "") -> None:
    print(("  OK  " if ok else "  ÉCHEC ") + label + (f" ({detail})" if detail and not ok else ""))
    if not ok:
        FAILS.append(label)


async def attendre(cond, t: float = 3.0) -> bool:
    fin = asyncio.get_running_loop().time() + t
    while asyncio.get_running_loop().time() < fin:
        if cond():
            return True
        await asyncio.sleep(0.01)
    return cond()


# ── Le faux client : son comportement dépend du titre de la mission (dans la consigne envoyée) ─────────────────────
CLIENTS: list["FauxClient"] = []
REPRISE_REFUSEE: set[str] = set()       # session_id dont la reprise échoue à la connexion


class FauxClient:
    def __init__(self, options) -> None:
        self.options = options
        self.prompts: list[str] = []
        self.connecte = self.deconnecte = self.interrompu = False
        CLIENTS.append(self)

    async def connect(self) -> None:
        if self.options.resume and self.options.resume in REPRISE_REFUSEE:
            raise RuntimeError("session introuvable")
        self.connecte = True

    async def query(self, prompt: str) -> None:
        self.prompts.append(prompt)

    async def interrupt(self) -> None:
        self.interrompu = True

    async def disconnect(self) -> None:
        self.deconnecte = True

    async def receive_response(self):
        from claude_agent_sdk import AssistantMessage, ResultMessage, SystemMessage, TextBlock, ToolUseBlock

        p = self.prompts[-1]
        sid = self.options.resume or f"sess-{len(CLIENTS)}"

        def fin(texte: str, erreur: bool = False, sous: str = "success"):
            return ResultMessage(subtype=sous, duration_ms=1, duration_api_ms=1, is_error=erreur, num_turns=3,
                                 session_id=sid, result=None if erreur else texte)

        yield SystemMessage(subtype="init", data={"session_id": sid})
        if p.startswith("REPRISE"):
            yield AssistantMessage(content=[TextBlock(text="Je reprends là où j'en étais.")], model="m")
            yield fin("Repris et terminé : trois points relevés.\nDétail.")
            return
        yield AssistantMessage(content=[ToolUseBlock(id="t1", name="Read", input={"file_path": "/x/README.md"})], model="m")
        if "#boom" in p:
            raise RuntimeError("le moteur a calé")
        if "#tours" in p:
            yield AssistantMessage(content=[TextBlock(text="Partiel : deux sources lues.")], model="m")
            yield fin("", erreur=True, sous="error_max_turns")
            return
        if "#lent" in p:
            yield AssistantMessage(content=[ToolUseBlock(id="t2", name="mcp__mission__github_status", input={})], model="m")
            await asyncio.Event().wait()            # travaille « longtemps » : arrêt, plafond ou redémarrage
        yield AssistantMessage(content=[TextBlock(text="Je lis le README.")], model="m")
        yield fin("Le README décrit un assistant vocal en Python.\nSources : README.md")


def fabrique(options) -> FauxClient:
    return FauxClient(options)


async def scenario(root: Path, home_tmp: Path) -> None:
    from jarvis_core.brain import missions as M
    from jarvis_core.socle.util import ui_hook

    annonces: list[str] = []
    emis: list[dict] = []

    async def annonce(texte: str) -> None:
        annonces.append(texte)

    ui_hook.announce, ui_hook.emit = annonce, emis.append

    # ── 1. Lancement, progression, fin, notification ─────────────────────────────────────────────────────────────
    print("1. Lancement, progression, fin, notification")
    g = M.Gestionnaire(fabrique)
    await g.demarrer()
    m = g.lancer("Résumé README", "rapide : résume le README du projet")
    check("lancée tout de suite (en cours)", m.etat == M.EN_COURS, m.etat)
    check("fichier d'état écrit", (root / "etat" / f"{m.id}.json").is_file())
    await attendre(lambda: m.etat == M.TERMINEE)
    check("terminée", m.etat == M.TERMINEE, f"{m.etat} {m.erreur}")
    check("résultat gardé", m.resultat.startswith("Le README décrit"), m.resultat)
    check("progression : dernier outil et nombre d'outils", m.dernier_outil == "Read" and m.outils_utilises == 1,
          f"{m.dernier_outil} {m.outils_utilises}")
    check("session_id noté pour la reprise", m.session_id.startswith("sess-"), m.session_id)
    c = CLIENTS[-1]
    check("une session À PART (son propre client), consigne de mission envoyée",
          "Mission « Résumé README »" in c.prompts[0] and "Consigne :" in c.prompts[0])
    check("client déconnecté à la fin", c.deconnecte)
    await attendre(lambda: bool(annonces) and bool(m.notifie))
    check("annonce courte à voix haute (titre + première ligne)", bool(annonces) and "Résumé README" in annonces[-1]
          and "assistant vocal" in annonces[-1] and len(annonces[-1]) <= 300, str(annonces))
    await attendre(lambda: any(e.get("kind") == "display" for e in emis))
    check("résultat affiché par display (ajouté à la scène)", any(e.get("kind") == "display" and e.get("mode") == "add"
                                                                  for e in emis), str(emis)[:200])
    traces = list((root / "journal" / "decisions").glob("*.md"))
    check("trace dans la mémoire (aile decisions)", bool(traces) and "Résumé README" in traces[0].read_text(encoding="utf-8"),
          str(traces))
    check("canaux notés : écran, voix, mémoire", m.notifie == ["écran", "voix", "mémoire"], str(m.notifie))
    relu = M.charger_tout()[m.id]
    check("l'état sur disque est à jour", relu.etat == M.TERMINEE and relu.session_id == m.session_id)

    # Sans bureau : notification (point d'entrée ntfy), pas de voix
    from jarvis_core.socle.util import _proc

    envoyes: list[tuple] = []
    vrai_spawn, _proc._spawn = _proc._spawn, (lambda *a, **k: envoyes.append(a))
    ui_hook.announce = None
    try:
        canaux = await M.notifier(m)
    finally:
        _proc._spawn, ui_hook.announce = vrai_spawn, annonce
    check("sans bureau : notification à la place de la voix", "notification" in canaux and "voix" not in canaux
          and envoyes and envoyes[0][0] == "notify-send", f"{canaux} {envoyes}")

    # ── 2. Échecs ────────────────────────────────────────────────────────────────────────────────────────────────
    print("2. Échecs")
    n_annonces = len(annonces)
    e1 = g.lancer("Moteur", "#boom")
    await attendre(lambda: e1.etat == M.ECHOUEE)
    check("exception de la session → échouée, raison gardée", e1.etat == M.ECHOUEE and "calé" in e1.erreur, e1.erreur)
    e2 = g.lancer("Longue", "#tours : beaucoup de tours")
    await attendre(lambda: e2.etat == M.ECHOUEE)
    check("plafond de tours → échouée, travail partiel gardé", "plafond" in e2.erreur and "Partiel" in e2.resultat,
          f"{e2.erreur} | {e2.resultat}")
    await attendre(lambda: len(annonces) >= n_annonces + 2)
    check("l'échec est annoncé aussi", any("n'a pas abouti" in a for a in annonces[n_annonces:]), str(annonces[n_annonces:]))

    # ── 3. Arrêt ─────────────────────────────────────────────────────────────────────────────────────────────────
    print("3. Arrêt")
    n_annonces = len(annonces)
    a = g.lancer("Arrêtable", "#lent : lis tout")
    await attendre(lambda: a.dernier_outil == "github_status")
    check("progression en direct (outil de Jarvis, préfixe retiré)", a.dernier_outil == "github_status", a.dernier_outil)
    client_a = CLIENTS[-1]
    await g.arreter(a.id)
    check("arrêtée", a.etat == M.ARRETEE, a.etat)
    check("session interrompue et déconnectée", client_a.interrompu and client_a.deconnecte)
    await asyncio.sleep(0.05)
    check("un arrêt demandé n'est pas annoncé", len(annonces) == n_annonces, str(annonces[n_annonces:]))
    check("arrêt retrouvé par un bout du titre", (await g.arreter("arrêtable")) is a)

    # ── 4. Plafond ───────────────────────────────────────────────────────────────────────────────────────────────
    print("4. Plafond de missions simultanées")
    os.environ["JARVIS_MISSIONS_MAX"] = "2"
    p1, p2, p3 = (g.lancer(f"Plafond {i}", "#lent") for i in range(3))
    await asyncio.sleep(0.05)
    check("deux en cours, la troisième attend", (p1.etat, p2.etat, p3.etat) == (M.EN_COURS, M.EN_COURS, M.EN_ATTENTE),
          str((p1.etat, p2.etat, p3.etat)))
    await g.arreter(p1.id)
    await attendre(lambda: p3.etat == M.EN_COURS)
    check("une place libérée : l'attente démarre", p3.etat == M.EN_COURS, p3.etat)
    await g.arreter(p2.id)
    await g.arreter(p3.id)

    # ── 5. Un propriétaire par dossier ───────────────────────────────────────────────────────────────────────────
    print("5. Un propriétaire par dossier")
    proj = home_tmp / "projet"
    (proj / "sous").mkdir(parents=True)
    d1 = g.lancer("Audit", "#lent", str(proj))
    for label, dossier in (("même dossier", proj), ("sous-dossier", proj / "sous"), ("dossier parent", home_tmp)):
        try:
            g.lancer("Autre", "#lent", str(dossier))
            check(f"{label} : refusé", False, "accepté")
        except M.MissionRefusee as exc:
            check(f"{label} : refusé", "déjà tenu" in str(exc), str(exc))
    for label, dossier in (("hors de l'espace du propriétaire", "/etc"), ("introuvable", str(home_tmp / "nope"))):
        try:
            g.lancer("Ailleurs", "#lent", dossier)
            check(f"dossier {label} : refusé", False, "accepté")
        except M.MissionRefusee:
            check(f"dossier {label} : refusé", True)
    await attendre(lambda: d1.dernier_outil == "github_status")
    check("la mission travaille dans son dossier (cwd)", CLIENTS[-1].options.cwd == str(proj.resolve()),
          str(CLIENTS[-1].options.cwd))
    await g.arreter(d1.id)
    d2 = g.lancer("Audit 2", "rapide", str(proj))
    check("dossier libéré : une nouvelle mission y est acceptée", d2.dossier == str(proj.resolve()))
    await attendre(lambda: d2.etat == M.TERMINEE)
    try:
        g.lancer("", "")
        check("consigne vide refusée", False)
    except M.MissionRefusee:
        check("consigne vide refusée", True)

    # ── 6. Reprise après redémarrage ─────────────────────────────────────────────────────────────────────────────
    print("6. Reprise après un redémarrage du Core")
    r = g.lancer("Survivante", "#lent : longue lecture")
    await attendre(lambda: bool(r.session_id) and r.dernier_outil == "github_status")
    sid = r.session_id
    r2 = g.lancer("Survivante sans reprise", "#lent")
    await attendre(lambda: bool(r2.session_id))
    REPRISE_REFUSEE.add(r2.session_id)
    await g.fermer()                                     # le Core s'arrête : pas un arrêt demandé
    relu = M.charger_tout()
    check("après l'arrêt du Core : toujours « en cours » sur disque, session notée",
          relu[r.id].etat == M.EN_COURS and relu[r.id].session_id == sid, f"{relu[r.id].etat} {relu[r.id].session_id}")
    g2 = M.Gestionnaire(fabrique)                        # nouvelle instance : relit le disque
    n = len(CLIENTS)
    repris = await g2.demarrer()
    check("la reprise liste les missions coupées", set(repris) == {"Survivante", "Survivante sans reprise"}, str(repris))
    await attendre(lambda: g2.missions[r.id].etat == M.TERMINEE
                   and any("Survivante sans reprise" in (c.prompts or [""])[0] for c in CLIENTS[n:]))
    nouveaux = CLIENTS[n:]
    avec_resume = [c for c in nouveaux if c.options.resume == sid]
    check("reprise avec resume = le session_id noté", bool(avec_resume) and avec_resume[0].prompts[0].startswith("REPRISE"),
          str([(c.options.resume, c.prompts[:1]) for c in nouveaux]))
    m_r = g2.missions[r.id]
    check("reprise menée au bout, comptée", m_r.etat == M.TERMINEE and m_r.reprises == 1 and "Repris" in m_r.resultat,
          f"{m_r.etat} {m_r.reprises} {m_r.resultat}")
    m_r2 = g2.missions[r2.id]
    sans = [c for c in nouveaux if c.options.resume is None and c.prompts and "Survivante sans reprise" in c.prompts[0]]
    check("reprise impossible → nouvelle session, consigne d'origine + note de reprise",
          m_r2.etat == M.EN_COURS and m_r2.reprises == 1 and bool(sans) and "REPRISE APRÈS UN REDÉMARRAGE" in sans[0].prompts[0],
          f"{m_r2.etat} {[c.prompts for c in sans]}")
    check("demarrer est idempotent", await g2.demarrer() == [])
    # Trop de reprises : plus relancée
    usee = M.Mission(id="usee", titre="Usée", consigne="#lent", etat=M.EN_COURS, session_id="s-usee", reprises=M.REPRISES_MAX)
    M.sauver(usee)
    g3 = M.Gestionnaire(fabrique)
    n = len(CLIENTS)
    await g3.demarrer()
    check(f"après {M.REPRISES_MAX} reprises : échouée, pas relancée (pas de boucle)",
          g3.missions["usee"].etat == M.ECHOUEE and len(CLIENTS) == n, g3.missions["usee"].etat)
    await g3.fermer()
    await g2.fermer()

    # ── 7. L'outil `mission` ─────────────────────────────────────────────────────────────────────────────────────
    print("7. L'outil mission")
    from jarvis_core.modules.dev.sessions import missions_tools as T

    M._G = M.Gestionnaire(fabrique)

    async def appel(**a) -> tuple[str, bool]:
        r = await T.mission.handler(a)
        return r["content"][0]["text"], bool(r.get("is_error"))

    txt, err = await appel(action="lancer", titre="Outil", consigne="rapide : résume")
    check("lancer", not err and "mission lancée" in txt, txt)
    mid = next(m for m in M._G.liste() if m.titre == "Outil").id
    await attendre(lambda: M._G.missions[mid].etat == M.TERMINEE)
    emis.clear()
    txt, err = await appel(action="etat")
    check("etat : toutes les missions, résumé texte", not err and "Outil" in txt, txt)
    await attendre(lambda: any(e.get("kind") == "display" for e in emis))
    check("cockpit affiché par display (tableau : mission, état, dernière étape)",
          any(e.get("kind") == "display" and e["panels"][0]["type"] == "table"
              and e["panels"][0]["columns"][:3] == ["Mission", "État", "Dernière étape"] for e in emis), str(emis)[:300])
    txt, err = await appel(action="resultat", mission="outil")
    check("resultat", not err and "Le README décrit" in txt, txt)
    txt, err = await appel(action="etat", mission="introuvable-xyz")
    check("mission inconnue : erreur claire", err and "aucune mission" in txt, txt)
    txt, err = await appel(action="lancer", titre="L", consigne="#lent")
    txt, err = await appel(action="arreter", mission="L")
    check("arreter", not err and M.ARRETEE in txt, txt)
    vrai_child, T._child = T._child, (lambda: True)
    try:
        txt, err = await appel(action="lancer", titre="Enfant", consigne="rapide")
        check("un enfant ne lance pas de mission", err and "enfant" in txt, txt)
        txt, err = await appel(action="etat")
        check("mais il peut voir où elles en sont", not err)
    finally:
        T._child = vrai_child

    # Passerelle : une consigne proposée par une session Claude devient une mission, seulement après le oui (§5.9).
    from jarvis_core.modules.satellites.satellite_salon import salon_gateway as G
    from jarvis_core.socle.securite import owner_gate

    gw = root / "gateway"
    G._dossier = lambda: gw

    async def rien(*_a, **_k) -> None:
        return None

    G.reset()
    code, _ = await G.traiter("POST", "/v1/gateway/consigne", "portable", {"consigne": "résume le README du projet"},
                              speak=rien, notify=rien)
    txt, err = await appel(action="proposees")
    check("passerelle : la consigne est listée", code == 200 and not err and "1. de portable" in txt, txt)
    owner_gate.reset()
    txt, err = await appel(action="accepter", proposition=1)
    check("passerelle : rien ne part sans le oui", "RIEN N'EST FAIT" in txt and not any(
        m.titre.startswith("Consigne de") for m in M._G.liste()), txt)
    owner_gate.heard("oui")
    txt, err = await appel(action="accepter", proposition=1)
    check("passerelle : après le oui, lancée comme mission", not err and "mission lancée depuis la passerelle" in txt, txt)
    txt, err = await appel(action="proposees")
    check("passerelle : retirée de la liste une fois acceptée", "aucune consigne" in txt, txt)
    await G.traiter("POST", "/v1/gateway/consigne", "cloud", {"consigne": "autre chose"}, speak=rien, notify=rien)
    txt, err = await appel(action="ecarter", proposition=1)
    check("passerelle : écarter", not err and "écartée" in txt and "aucune" in (await appel(action="proposees"))[0])
    await M._G.fermer()
    M._G = None


def permissions() -> None:
    print("8. Outils autorisés (aucun critique, pas de Bash)")
    from jarvis_core.brain import missions as M
    from jarvis_core.socle.registre import modules as R
    from jarvis_core.brain.omarchy_tools import TOOLS

    permis = M.outils_mission()
    outils = {t.name: t for t in TOOLS}
    check("des outils de lecture sont permis", len(permis) >= 8 and "github_status" in permis and "note_search" in permis,
          str(permis))
    check("aucun outil critique", all(R.risque(n) != R.CRITIQUE for n in permis), str([n for n in permis if R.risque(n) == R.CRITIQUE]))
    check("seules actions : la liste fermée ACTIONS_SANS_EFFET", {n for n in permis if R.risque(n) == R.ACTION} == set(M.ACTIONS_SANS_EFFET),
          str({n for n in permis if R.risque(n) == R.ACTION}))
    check("pas de mission dans une mission", "mission" not in permis)
    check("aucun outil qui prend la scène", not set(permis) & M.SCENE)
    scene = [n for n in permis if any(k in inspect.getsource(outils[n].handler)
                                      for k in ("show(", "cue(", "say(", "announce", "emit(", "_spawn"))]
    check("aucun outil permis n'affiche, ne parle ni ne lance de programme", not scene, str(scene))
    for interdit in ("terminal", "deploy", "vps", "pi", "omarchy_run", "house_command", "gmail", "whatsapp", "browser",
                     "computer", "orchestrateur", "studio", "sandbox", "memoire_retenir"):
        if interdit in permis:
            check(f"{interdit} interdit", False)
    m = M.Mission(id="x", titre="t", consigne="c", tours_max=M.tours_max(500))
    o = M.options_mission(m)
    check("outils intégrés chargés : lecture et web seulement", list(o.tools) == list(M.CLAUDE_CODE), str(o.tools))
    check("Bash ni chargé ni permis, et refusé", "Bash" not in o.allowed_tools and "Bash" in o.disallowed_tools
          and not any(x in o.allowed_tools for x in ("Write", "Edit", "Task", "Agent")))
    check("fichiers de secrets refusés à la lecture", "Read(**/.env)" in o.disallowed_tools and "Read(~/.ssh/**)" in o.disallowed_tools)
    check("permission_mode dontAsk", o.permission_mode == "dontAsk")
    check(f"max_turns plafonné ({M.TOURS_PLAFOND})", o.max_turns == M.TOURS_PLAFOND, str(o.max_turns))
    check("ni hooks ni réglages de dépôt", o.setting_sources == [] and o.strict_mcp_config)
    check("un serveur MCP à part pour la mission", M.SERVEUR in o.mcp_servers and "desktop" not in o.mcp_servers
          and "socle" not in o.mcp_servers, str(list(o.mcp_servers)))
    attendus = {f"mcp__{M.SERVEUR}__{n}" for n in permis}
    check("allowed_tools = lecture Claude Code + outils permis (+ palace_query)",
          set(o.allowed_tools) - {"mcp__mempalace__palace_query"} == attendus | set(M.CLAUDE_CODE))
    check("reprise : resume transmis", M.options_mission(m, "sess-42").resume == "sess-42")
    print(f"     {len(permis)} outils de Jarvis permis : {', '.join(permis)}")

    print("9. La mémoire à l'ouverture d'une mission (§5.8, point 3)")
    from jarvis_core.brain import fil, memory_feed

    journal = Path(tempfile.mkdtemp(prefix="smoke-missions-journal-"))
    (journal / "decisions").mkdir()
    from datetime import datetime as _dt

    jour = _dt.now().strftime("%Y-%m-%d")
    (journal / "decisions" / f"{jour}_0900-regle.md").write_text("# règle\nToujours répondre en français.\n", encoding="utf-8")
    (journal / "decisions" / f"{jour}_0910-ichivol.md").write_text(
        "# décision — projet ichivol\nIchiVol garde la stratégie Ichimoku sur les portefeuilles virtuels.\n", encoding="utf-8")
    (journal / "decisions" / f"{jour}_0920-four.md").write_text("# fait\nLe four de la cuisine est réparé.\n", encoding="utf-8")
    ancien, memory_feed.JOURNAL = memory_feed.JOURNAL, journal
    try:
        c = M.consigne_initiale(M.Mission(id="mem", titre="Synthèse IchiVol", consigne="Compare la stratégie Ichimoku d'IchiVol"))
        check("règles du propriétaire jointes", "Toujours répondre en français" in c, c[:300])
        check("décision liée jointe", "stratégie Ichimoku sur les portefeuilles" in c)
        check("décision sans rapport laissée", "four de la cuisine" not in c)
        d = fil.decisions_projet("IchiVol")
        check("atelier : décisions du projet pour le brief de Claude Code", "stratégie Ichimoku" in d
              and "four" not in d and "Toujours répondre en français" in d, d[:200])
        check("atelier : projet sans décision → seulement les règles", "Décisions en vigueur" not in fil.decisions_projet("Autark"))
        os.environ["JARVIS_FIL"] = "0"
        check("mémoire coupée (JARVIS_FIL=0) : consigne nue", "mémoire de Jarvis" not in M.consigne_initiale(
            M.Mission(id="mem2", titre="Synthèse IchiVol", consigne="Ichimoku")))
    finally:
        os.environ.pop("JARVIS_FIL", None)
        memory_feed.JOURNAL = ancien


def main() -> int:
    logging.disable(logging.CRITICAL)
    root = Path(tempfile.mkdtemp(prefix="smoke-missions-"))
    cache = Path.home() / ".cache"
    cache.mkdir(exist_ok=True)
    home_tmp = Path(tempfile.mkdtemp(prefix="smoke-missions-", dir=cache))
    os.environ["JARVIS_MISSIONS_DIR"] = str(root / "etat")
    os.environ["JARVIS_MISSIONS_INDEX"] = "0"
    os.environ["JARVIS_BASCULE"] = "0"          # ces essais portent sur Claude seul, sans la relève
    os.environ["JARVIS_MISSIONS_MAX"] = "4"
    from jarvis_core.brain import evenements, memory_feed
    from jarvis_core.socle.util import ui_hook

    vrai_journal = memory_feed.JOURNAL
    memory_feed.JOURNAL = root / "journal"
    # Jamais le vrai journal des évènements (19/12) : 268 passages de ce test y avaient laissé 2 144 fausses missions
    # « terminées » ou « échouées », que Jarvis relit pour dire ce qui s'est passé.
    vrais_evenements = evenements.JOURNAL
    evenements.JOURNAL = root / "evenements.jsonl"
    try:
        permissions()
        asyncio.run(scenario(root, home_tmp))
    finally:
        memory_feed.JOURNAL = vrai_journal
        evenements.JOURNAL = vrais_evenements
        ui_hook.announce = ui_hook.emit = None
        shutil.rmtree(root, ignore_errors=True)
        shutil.rmtree(home_tmp, ignore_errors=True)
    print(f"\n{'ÉCHECS : ' + ', '.join(FAILS) if FAILS else 'Tout est bon.'}")
    return 1 if FAILS else 0


if __name__ == "__main__":
    raise SystemExit(main())
