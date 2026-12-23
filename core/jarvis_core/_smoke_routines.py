"""Routines programmées (2/11, `brain/routines.py`) : l'horaire en français, l'accord, les minuteurs, le crochet, le rendu.

Lanceur systemd FACTICE (aucun vrai `systemctl` ni `systemd-analyze`), faux client SDK pour la mission, dossiers
temporaires (JARVIS_ROUTINES_DIR, JARVIS_ROUTINES_UNITES, JARVIS_MISSIONS_DIR) : rien n'est écrit dans le vrai état.

    cd core && .venv/bin/python -m jarvis_core._smoke_routines
"""
from __future__ import annotations

import asyncio
import json
import logging
import os
import tempfile
import time
from pathlib import Path

FAILS: list[str] = []
CMDS: list[tuple[str, ...]] = []


def check(label: str, ok: bool, detail: str = "") -> None:
    print(("  OK  " if ok else "  ÉCHEC ") + label + (f" ({detail})" if detail and not ok else ""))
    if not ok:
        FAILS.append(label)


def _txt(r: dict) -> str:
    return r["content"][0]["text"]


async def attendre(cond, t: float = 3.0) -> bool:
    fin = time.monotonic() + t
    while time.monotonic() < fin:
        if cond():
            return True
        await asyncio.sleep(0.01)
    return cond()


async def faux_lanceur(*argv: str, **_k) -> tuple[int, str]:
    CMDS.append(argv)
    if argv[:2] == ("systemd-analyze", "calendar"):
        if "??" in argv[2]:
            return 1, "Failed to parse calendar specification"
        return 0, f"  Original form: {argv[2]}\nNext elapse: Mon 2026-11-09 08:00:00 CET\n"
    return 0, ""


class FauxMission:
    """Le faux client SDK d'une mission : rend un compte rendu, et garde la consigne reçue."""
    prompts: list[str] = []
    options: list = []

    def __init__(self, options) -> None:
        FauxMission.options.append(options)

    async def connect(self) -> None:
        pass

    async def disconnect(self) -> None:
        pass

    async def interrupt(self) -> None:
        pass

    async def query(self, p: str) -> None:
        FauxMission.prompts.append(p)

    async def receive_response(self):
        from claude_agent_sdk import ResultMessage, SystemMessage

        yield SystemMessage(subtype="init", data={"session_id": "s-routine"})
        yield ResultMessage(subtype="success", duration_ms=1, duration_api_ms=1, is_error=False, num_turns=2,
                            session_id="s-routine", result="IchiVol : deux positions en hausse, une en baisse.\nDétail.")


async def scenario(tmp: Path) -> None:
    from jarvis_core.brain import missions as M, routines as R
    from jarvis_core.socle.securite import owner_gate as G
    from jarvis_core.socle.util import ui_hook
    from jarvis_core.modules.communication.agenda import routines_tools as RT

    R.lancer_cmd = faux_lanceur
    R.SCRIPT = tmp / "bin/routine.sh"
    RT._child = lambda: False

    print("1. L'horaire dit en français → OnCalendar")
    cas = {
        "tous les lundis à 8 h": ("Mon *-*-* 08:00:00", "tous les lundis à 8 h"),
        "chaque soir à 22 h": ("*-*-* 22:00:00", "tous les jours à 22 h"),
        "tous les jours à 7h30": ("*-*-* 07:30:00", "tous les jours à 7 h 30"),
        "du lundi au vendredi à 7 heures et demie": ("Mon..Fri *-*-* 07:30:00", "du lundi au vendredi à 7 h 30"),
        "le week-end à 10 h": ("Sat,Sun *-*-* 10:00:00", "le week-end à 10 h"),
        "le mardi et le jeudi à 18h": ("Tue,Thu *-*-* 18:00:00", "tous les mardis et jeudis à 18 h"),
        "le 1er de chaque mois à 9 h": ("*-*-01 09:00:00", "le 1er de chaque mois à 9 h"),
        "le 15 du mois à midi": ("*-*-15 12:00:00", "le 15 de chaque mois à midi"),
        "chaque premier lundi du mois à 9 h": ("Mon *-*-01..07 09:00:00", "chaque premier lundi du mois à 9 h"),
        "chaque matin": ("*-*-* 08:00:00", "tous les jours à 8 h"),
        "toutes les heures": ("*-*-* *:00:00", "toutes les heures"),
        "toutes les 3 heures": ("*-*-* 00/3:00:00", "toutes les 3 heures"),
        "tous les dimanches à 6 h du soir": ("Sun *-*-* 18:00:00", "tous les dimanches à 18 h"),
    }
    for dit, attendu in cas.items():
        try:
            got = R.horaire(dit)
        except R.HoraireIncompris as exc:
            got = ("refusé", str(exc))
        check(f"« {dit} » → {attendu[0]}", got == attendu, str(got))
    for dit in ("lundi", "demain", "", "le 31 de chaque mois à 9 h", "à 25 h tous les jours"):
        try:
            R.horaire(dit)
            check(f"« {dit} » refusé avec une raison", False)
        except R.HoraireIncompris as exc:
            check(f"« {dit} » refusé avec une raison", bool(str(exc)))
    check("prochaine fois lisible", R.prochaine_fr("Mon 2026-11-09 08:00:00 CET") == "lundi 9/11 à 8 h")

    print("2. Créer : relue à voix haute, accord du propriétaire, puis le minuteur")
    G.reset()
    a = {"action": "creer", "texte": "fais-moi le point sur IchiVol", "horaire": "tous les lundis à 8 h", "nom": "point IchiVol"}
    r = _txt(await RT.routines.handler(a))
    check("1er appel : l'horaire compris est relu, rien n'est créé", "tous les lundis à 8 h" in r and "RIEN N'EST FAIT" in r
          and "lundi 9/11 à 8 h" in r and not R.charger(), r[:200])
    check("aucun minuteur sans accord", not any(c[:2] == ("systemctl", "--user") for c in CMDS))
    G.heard("oui")
    r = _txt(await RT.routines.handler(a))
    rs = R.charger()
    check("après le oui : créée et gardée sur disque", len(rs) == 1 and "routine créée" in r, r)
    rt = next(iter(rs.values()))
    unites = Path(os.environ["JARVIS_ROUTINES_UNITES"])
    timer = (unites / f"{rt.unite}.timer").read_text(encoding="utf-8")
    service = (unites / f"{rt.unite}.service").read_text(encoding="utf-8")
    check("le minuteur porte l'expression OnCalendar", "OnCalendar=Mon *-*-* 08:00:00" in timer and "WantedBy=timers.target" in timer)
    check("le service lance routine.sh avec l'identifiant, jeton du Core en EnvironmentFile",
          f"ExecStart={R.SCRIPT} {rt.id}" in service and "EnvironmentFile=-" in service)
    check("routine.sh appelle le Core en local seulement", "http://127.0.0.1:" in R.SCRIPT.read_text()
          and "/v1/routines/declencher" in R.SCRIPT.read_text())
    check("daemon-reload puis enable --now du minuteur (lanceur factice)",
          ("systemctl", "--user", "daemon-reload") in CMDS and ("systemctl", "--user", "enable", "--now", f"{rt.unite}.timer") in CMDS)
    check("horaire incompris : rien n'est demandé ni créé",
          "pas compris" in _txt(await RT.routines.handler({**a, "horaire": "bientôt"})) and len(R.charger()) == 1)

    print("3. Lister, pause, reprendre")
    check("lister", "point IchiVol" in _txt(await RT.routines.handler({"action": "lister"})))
    _txt(await RT.routines.handler({"action": "pause", "routine": "ichivol"}))
    check("pause : minuteur désactivé, état noté", R.charger()[rt.id].etat == R.EN_PAUSE
          and ("systemctl", "--user", "disable", "--now", f"{rt.unite}.timer") in CMDS)
    issue, _ = await R.declencher(rt.id)
    check("en pause, le minuteur ne lance rien (noté « ignorée »)", issue == R.IGNOREE)
    _txt(await RT.routines.handler({"action": "reprendre", "routine": rt.id}))
    check("reprendre : actif", R.charger()[rt.id].etat == R.ACTIVE)

    print("4. Le crochet avant exécution : attend, puis « reportée »")
    from jarvis_core.brain import evenements
    from jarvis_core.modules.corps.soi import presentation

    evs: list = []
    evenements.abonner(lambda e: evs.append(e))
    os.environ["JARVIS_ROUTINES_ATTENTE_S"] = "0.3"
    presentation._tour["active"], presentation._tour["paused"] = True, False
    check("présentation en cours → bloquée", R.avant_execution() == "une présentation est en cours")
    issue, motif = await R.declencher(rt.id)
    check("elle attend puis elle est notée « reportée »", issue == R.REPORTEE and R.historique(rt.id)[0]["issue"] == R.REPORTEE, motif)
    check("le report est noté sur le bus", any(e.source == "routine" and e.type == "reportee" for e in evs))
    presentation._tour["active"] = False
    for nom, motif in (("en_veille", "Jarvis est en veille"), ("en_appel", "un appel est en cours"), ("en_brief", "un brief est en cours")):
        setattr(ui_hook, nom, lambda: True)
        check(f"{motif} → bloquée", R.avant_execution() == motif)
        setattr(ui_hook, nom, None)
    ui_hook.busy = lambda: True
    check("en pleine conversation → elle attend", R.avant_execution() == "Jarvis est en pleine conversation")
    libere = {"t": False}
    ui_hook.busy = lambda: not libere["t"]
    os.environ["JARVIS_ROUTINES_ATTENTE_S"] = "5"
    tache = asyncio.ensure_future(R.declencher(rt.id))
    await asyncio.sleep(0.2)
    check("… tant que la conversation dure, rien ne part", not tache.done() and not FauxMission.prompts)
    libere["t"] = True

    print("5. Elle part : une mission en lecture seule ; le résultat dit s'il est là")
    annonces: list[str] = []

    async def annonce(t: str) -> None:
        annonces.append(t)

    ui_hook.announce, ui_hook.emit = annonce, None
    present = {"v": True}

    async def presence() -> bool:
        return present["v"]

    R.presence = presence
    issue, mid = await asyncio.wait_for(tache, 10)
    g = M.gestionnaire()
    m = g.missions.get(mid)
    check("lancée comme mission, origine notée", issue == R.LANCEE and m is not None and m.origine == f"routine:{rt.id}", str(issue))
    await attendre(lambda: m.etat == M.TERMINEE and annonces)
    check("la consigne dit la tâche ET la lecture seule", FauxMission.prompts and "fais-moi le point sur IchiVol" in FauxMission.prompts[-1]
          and "LECTURE SEULE" in FauxMission.prompts[-1])
    opts = FauxMission.options[-1]
    check("la mission n'a aucun outil d'écriture ni critique", "Bash" in opts.disallowed_tools and "Write" in opts.disallowed_tools
          and opts.permission_mode == "dontAsk")
    check("le propriétaire est là : le résultat est dit", annonces and "IchiVol : deux positions" in annonces[-1], str(annonces))
    await attendre(lambda: R.historique(rt.id)[0]["issue"] == R.TERMINEE)
    h = R.historique(rt.id)[0]
    check("historique : terminée, par la voix", h["issue"] == R.TERMINEE and "voix" in h.get("canaux", []), str(h))

    print("6. Absent : ntfy, sinon gardé pour son retour")
    present["v"] = False
    annonces.clear()
    evs.clear()
    os.environ.pop("JARVIS_NTFY_URL", None)
    issue, mid = await R.declencher(rt.id)
    m = g.missions[mid]
    await attendre(lambda: R.historique(rt.id)[0]["issue"] == R.TERMINEE and R.historique(rt.id)[0].get("mission") == mid)
    check("sans ntfy : rien n'est dit dans une pièce vide", not annonces)
    check("gardé pour son retour (bus, priorité d'annonce)", any(e.source == "routine" and e.priorite >= 3 for e in evs),
          str([(e.source, e.priorite) for e in evs]))
    from jarvis_core.modules.communication.messages import ntfy_tools

    envoyes: list = []
    ntfy_tools.disponible = lambda: True
    ntfy_tools.envoyer = lambda *a, **k: (envoyes.append(a), (True, "envoyé"))[1]
    evs.clear()
    issue, mid = await R.declencher(rt.id)
    await attendre(lambda: envoyes)
    await attendre(lambda: R.historique(rt.id)[0].get("mission") == mid and R.historique(rt.id)[0]["issue"] == R.TERMINEE)
    check("avec ntfy : envoyé sur le téléphone", envoyes and "Routine" in envoyes[-1][0], str(envoyes))
    check("… et seulement noté sur le bus (pas redit au retour)", all(e.priorite == 1 for e in evs if e.source == "routine"))

    print("7. Lancer maintenant, historique, supprimer avec accord")
    ui_hook.busy = lambda: True                        # il parle à Jarvis : « lance-la maintenant » ne l'attend pas
    r = _txt(await RT.routines.handler({"action": "lancer_maintenant", "routine": "ichivol"}))
    check("lancer_maintenant part tout de suite", "lancée" in r, r)
    ui_hook.busy = None
    check("historique lisible", "terminée" in _txt(await RT.routines.handler({"action": "historique", "routine": rt.id})))
    G.reset()
    r = _txt(await RT.routines.handler({"action": "supprimer", "routine": rt.id}))
    check("supprimer demande l'accord", "RIEN N'EST FAIT" in r and rt.id in R.charger())
    G.heard("oui, supprime-la")
    r = _txt(await RT.routines.handler({"action": "supprimer", "routine": rt.id}))
    check("après le oui : supprimée, unités retirées", "supprimée" in r and not R.charger()
          and not (unites / f"{rt.unite}.timer").exists())
    check("l'historique reste", R.historique(rt.id))

    print("8. La route du Core : en local seulement")
    from urllib import request as U
    from urllib.error import HTTPError

    from jarvis_core.modules.satellites.satellite_salon import salon_ingest

    recus: list[str] = []

    async def faux_declencher(rid: str, **_k):
        recus.append(rid)
        return R.LANCEE, "m"

    R.declencher = faux_declencher
    os.environ.pop("JARVIS_SALON_TOKEN", None)
    srv = salon_ingest.start_salon_ingest(asyncio.get_running_loop(), lambda d: None, host="127.0.0.1", port=0)
    base = f"http://127.0.0.1:{srv.server_address[1]}/v1/routines/declencher"

    def post(corps: dict, entetes: dict | None = None) -> int:
        req = U.Request(base, data=json.dumps(corps).encode(), method="POST",
                        headers={"Content-Type": "application/json", **(entetes or {})})
        try:
            with U.urlopen(req, timeout=10) as rep:
                return rep.status
        except HTTPError as e:
            return e.code

    check("le minuteur local déclenche (202)", await asyncio.to_thread(post, {"id": "r261102-ab12"}) == 202)
    await attendre(lambda: recus)
    check("… la routine demandée", recus == ["r261102-ab12"])
    check("identifiant fabriqué refusé (400)", await asyncio.to_thread(post, {"id": "../../etc"}) == 400)
    check("relayé (X-Forwarded-For) refusé (403)",
          await asyncio.to_thread(post, {"id": "r261102-ab12"}, {"X-Forwarded-For": "1.2.3.4"}) == 403)
    os.environ["JARVIS_SALON_TOKEN"] = "jeton-test"
    check("jeton du salon réglé : sans lui, 401", await asyncio.to_thread(post, {"id": "r261102-ab12"}) == 401)
    check("avec lui, 202", await asyncio.to_thread(post, {"id": "r261102-ab12"}, {"Authorization": "Bearer jeton-test"}) == 202)
    os.environ.pop("JARVIS_SALON_TOKEN", None)
    srv.shutdown()
    await g.fermer()
    check("aucune vraie commande systemd ne vise une unité hors routines",
          all(c[0] in ("systemd-analyze", "systemctl", "qs") and (len(c) < 5 or "jarvis-routine-" in c[-1] or c[2] == "daemon-reload")
              for c in CMDS if c[0] != "qs"), str(CMDS[-3:]))


def main() -> int:
    logging.disable(logging.CRITICAL)
    with tempfile.TemporaryDirectory() as tmp:
        t = Path(tmp)
        os.environ.update({"JARVIS_ROUTINES_DIR": str(t / "routines"), "JARVIS_ROUTINES_UNITES": str(t / "unites"),
                           "JARVIS_MISSIONS_DIR": str(t / "missions"), "JARVIS_MISSIONS_INDEX": "0",
                           "JARVIS_LIMITE_FICHIER": str(t / "limite.json"),
                           "JARVIS_AUTOMATISATIONS_DIR": str(t / "automatisations")})
        os.environ.pop("JARVIS_AUTOMATISATIONS", None)  # ici le chemin systemd ; l'autre est dans tests/automatisation
        from jarvis_core.brain import evenements, memory_feed, missions

        evenements.JOURNAL = t / "evenements.jsonl"
        memory_feed.remember = lambda *a, **k: None
        missions._G = missions.Gestionnaire(FauxMission)
        missions._G.demarre = True
        asyncio.run(scenario(t))
    print(f"\n{'ÉCHECS : ' + ', '.join(FAILS) if FAILS else 'Tout est bon.'}")
    return 1 if FAILS else 0


if __name__ == "__main__":
    raise SystemExit(main())
