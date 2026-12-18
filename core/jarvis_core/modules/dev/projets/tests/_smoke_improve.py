"""Boucle d'amélioration 304NotModified (14/10, CDC §4.5) : collecte, calculs, rapport, registre, validation, lundi.

Sans réseau ni VPS : un faux SSH exécute la commande « distante » dans un faux VPS local (dossier temporaire, faux
curl qui sert des JSON réalistes et n'accepte que le bon jeton). On vérifie que les agrégats sont justes, que les
propositions sortent, qu'AUCUN texte de question, réponse ou commentaire n'est écrit nulle part (fichiers, journal,
évènements, consigne de l'atelier), que le jeton n'est dans aucune commande locale, que « valide Pn » lance `studio`
task en mode protégé, et que l'analyse du lundi ne part qu'une fois.

    cd core && .venv/bin/python -m jarvis_core.tests improve
"""
from __future__ import annotations

import asyncio
import json
import logging
import math
import os
import random
import re
import tempfile
import time
from datetime import datetime, timedelta
from pathlib import Path

FAILS: list[str] = []
JETON = "tok-SECRET-304-a1b2c3d4e5f6"


def check(label: str, ok: bool, detail: str = "") -> None:
    print(("  OK  " if ok else "  ÉCHEC ") + label + (f" ({detail})" if detail and not ok else ""))
    if not ok:
        FAILS.append(label)


class Journal(logging.Handler):
    """Tout ce que Jarvis journalise pendant le test, pour y chercher les textes d'utilisateur."""

    def __init__(self) -> None:
        super().__init__(logging.DEBUG)
        self.lignes: list[str] = []

    def emit(self, record: logging.LogRecord) -> None:
        try:
            self.lignes.append(record.getMessage())
        except Exception:  # noqa: BLE001
            self.lignes.append(str(record.msg))


# ── Le faux jeu de données (réaliste, inventé) ──────────────────────────────────────────────────────────────────────
_SUJETS = {
    "impots": ["Comment corriger une erreur de revenus déclarés après la date limite de dépôt en ligne",
               "Quel formulaire remplir pour une régularisation de prélèvement à la source oubliée cette année",
               "Mon avis de taxe foncière arrive au mauvais nom depuis la succession de mon oncle"],
    "caf": ["Comment déclarer un changement de situation familiale pour la prime d'activité ce trimestre",
            "Pourquoi mon aide au logement baisse alors que mon loyer augmente depuis septembre"],
    "sante": ["Quel délai pour le remboursement d'une consultation chez un spécialiste sans médecin traitant"],
}


def jeu(n_par_domaine: dict[str, int], tronque: bool = False) -> tuple[dict, list[str]]:
    """(données servies par le faux VPS, textes d'utilisateur à ne jamais retrouver)."""
    rnd = random.Random(304)
    maintenant = datetime.now()
    reqs, textes, rid = [], [], 0
    for dom, n in n_par_domaine.items():
        for i in range(n):
            rid += 1
            q = f"{_SUJETS[dom][i % len(_SUJETS[dom])]} numéro {rid} merci beaucoup"
            rep = f"Selon la documentation officielle vous devez contacter votre centre {rid} avant la fin du mois prochain"
            textes += [q, rep]
            oc = "unanswered" if (dom == "impots" and i % 5 == 0) else ("hit" if i % 3 == 0 else "miss")
            reqs.append({"id": rid, "created_at": (maintenant - timedelta(hours=rid % 150)).isoformat(),
                         "question": q, "domain": dom, "outcome": oc,
                         "reason": ("no_official_source" if i % 2 else "timeout") if oc == "unanswered" else None,
                         "latency_ms": 400 + rnd.randint(0, 9000) if dom == "impots" else 300 + rnd.randint(0, 2000),
                         "cost_eur": 0.0 if oc == "hit" else 0.004, "answer": rep, "sources": ["https://exemple.gouv.fr/x"]})
    fbs = []
    for i, r in enumerate([r for r in reqs if r["domain"] == "impots"][:20]):
        com = f"La réponse ne parle pas du tout de mon cas précis de succession familiale {i} hélas"
        textes.append(com)
        fbs.append({"id": i + 1, "request_id": r["id"], "useful": i % 5 >= 2, "issue": "incomplete" if i % 5 < 2 else None,
                    "comment": com, "question": r["question"], "answer": r["answer"], "created_at": r["created_at"]})
    domaines = []
    for dom in n_par_domaine:
        rs = [r for r in reqs if r["domain"] == dom]
        domaines.append({"domain": dom, "hit": sum(r["outcome"] == "hit" for r in rs),
                         "miss": sum(r["outcome"] == "miss" for r in rs),
                         "unanswered": sum(r["outcome"] == "unanswered" for r in rs),
                         "cache_rate": 0.0, "cost_eur": round(sum(r["cost_eur"] for r in rs), 4), "ttl": 86400,
                         "useful_feedback": 0})
    servis = sorted(reqs, key=lambda r: -r["id"])[:500] if tronque else reqs
    return {"domains": {"domains": domaines}, "stats": {"total": len(reqs), "days": 7},
            "requests": servis, "feedback": fbs}, textes


def preparer_vps(racine: Path, donnees: dict) -> Path:
    vps = racine / "faux-vps"
    (vps / "bin").mkdir(parents=True, exist_ok=True)
    (vps / "304.env").write_text(f'PRICE_PER_REQUEST_EUR=0.01\nADMIN_TOKEN="{JETON}"\n', encoding="utf-8")
    for k, v in donnees.items():
        (vps / f"{k}.json").write_text(json.dumps(v, ensure_ascii=False), encoding="utf-8")
    curl = vps / "bin" / "curl"
    curl.write_text(f"""#!/bin/sh
entete=$(cat)
printf '%s\\n' "$entete" >> "$FAUX_VPS/entetes"
printf '%s\\n' "$*" >> "$FAUX_VPS/args"
for a in "$@"; do url="$a"; done
if [ "$entete" != "Authorization: Bearer {JETON}" ]; then echo "curl: (22) The requested URL returned error: 401" >&2; exit 22; fi
case "$url" in
  */internal/domains*) cat "$FAUX_VPS/domains.json";;
  */internal/stats*) cat "$FAUX_VPS/stats.json";;
  */internal/requests*) cat "$FAUX_VPS/requests.json";;
  */internal/feedback*) cat "$FAUX_VPS/feedback.json";;
  *) echo "curl: (22) The requested URL returned error: 404" >&2; exit 22;;
esac
""", encoding="utf-8")
    curl.chmod(0o755)
    return vps


def main() -> int:
    racine = Path(tempfile.mkdtemp(prefix="smoke-improve-"))
    coffre = racine / "coffre"
    coffre.mkdir()
    os.environ.update({"JARVIS_OBSIDIAN_VAULT": str(coffre), "JARVIS_VPS_SSH_HOST": "vps.exemple.test",
                       "JARVIS_VPS_SSH_USER": "jarvis", "JARVIS_304_API_URL": "http://10.9.8.7:8304",
                       "JARVIS_304_ENV_FILE": str(racine / "faux-vps" / "304.env"), "JARVIS_GITHUB_OWNER": "proprio",
                       "ADMIN_TOKEN": JETON, "JARVIS_EVENEMENTS_REPOS": "0"})   # même un jeton local ne doit pas fuiter
    os.environ.pop("JARVIS_304_TOKEN_VAR", None)
    journal = Journal()
    logging.getLogger().addHandler(journal)
    logging.getLogger().setLevel(logging.DEBUG)
    for bruyant in ("asyncio", "httpx", "httpcore", "urllib3", "PIL"):
        logging.getLogger(bruyant).setLevel(logging.WARNING)

    from jarvis_core.brain import ameliorations as A
    from jarvis_core.brain import evenements as E
    from jarvis_core.modules.dev.projets import improve_tools as I
    from jarvis_core.socle.securite import project_policy
    from jarvis_core.modules.dev.sessions import studio_tools

    A.ETAT = racine / "state" / "ameliorations.json"
    E.JOURNAL = racine / "state" / "evenements.jsonl"
    donnees, textes = jeu({"impots": 228, "caf": 50, "sante": 30})
    vps = preparer_vps(racine, donnees)
    commandes: list[list[str]] = []
    reel_run = A._run

    async def faux_run(*argv: str, timeout: float = 20.0, limit: int = 2000) -> tuple[int, str]:
        commandes.append(list(argv))
        if argv[0] == "ssh":                       # le « VPS » : la commande distante tourne dans le faux VPS
            proc = await asyncio.create_subprocess_exec(
                "bash", "-c", argv[-1], stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT,
                env={**{k: v for k, v in os.environ.items() if k != "ADMIN_TOKEN"},
                     "PATH": f"{vps / 'bin'}:{os.environ['PATH']}", "FAUX_VPS": str(vps)})
            out, _ = await proc.communicate()
            return proc.returncode or 0, out.decode()[-limit:]
        if argv[:3] == ("gh", "pr", "list"):
            return 0, json.dumps([{"state": "OPEN", "url": "https://github.com/proprio/304NotModified/pull/7"}])
        return 1, "commande inattendue"

    A._run = faux_run
    sorties: list[str] = []

    async def outil(**a) -> dict:
        r = await I.improve.handler(a)
        sorties.append(r["content"][0]["text"])
        return r

    print("1. Commande distante : jeton sur le serveur, GET uniquement")
    cmd = A.commande_distante()
    check("le jeton n'est pas dans la commande", JETON not in cmd)
    check("lu sur le serveur, passé à curl par l'entrée standard", "-H @-" in cmd and "ADMIN_TOKEN=" in cmd and '"$T"' in cmd)
    appels_curl = re.findall(r"curl [^|;]*", cmd)
    check("GET seulement (curl sans -X, -d, --data ; ni POST, PUT, DELETE)", len(appels_curl) == 4
          and not any(m in c for c in appels_curl for m in (" -X", " -d", "--data", "-F ", "-T ", "--upload"))
          and not any(m in cmd for m in ("POST", "PUT", "DELETE", "PATCH")), str(appels_curl[:1]))
    check("les quatre routes, plafond 500", all(f"/internal/{p}" in cmd for p in ("domains?days=7", "stats?days=7",
                                                                              "requests?limit=500", "feedback?limit=500")))
    os.environ["JARVIS_304_API_URL"] = "http://10.9.8.7:8304; rm -rf /"
    try:
        A.commande_distante()
        check("adresse d'API piégée refusée", False)
    except A.CollecteImpossible:
        check("adresse d'API piégée refusée", True)
    os.environ["JARVIS_304_API_URL"] = ""
    try:
        A.commande_distante()
        check("adresse d'API absente : message clair", False)
    except A.CollecteImpossible as exc:
        check("adresse d'API absente : message clair", "JARVIS_304_API_URL" in str(exc))
    os.environ["JARVIS_304_API_URL"] = "http://10.9.8.7:8304"

    print("2. Collecte et agrégats")
    collecte = asyncio.run(A.collecter())
    check("les quatre sections lues", all(collecte.get(k) is not None for k in ("domains", "stats", "requests", "feedback")),
          str(collecte.get("erreurs")))
    check("le faux curl a reçu l'en-tête par l'entrée standard", (vps / "entetes").read_text().count(f"Bearer {JETON}") == 4)
    check("le jeton n'est dans aucun argument de curl, même sur le VPS", JETON not in (vps / "args").read_text())
    agr = A.calculer(collecte)
    imp = agr["domaines"]["impots"]
    rs = [r for r in donnees["requests"] if r["domain"] == "impots"]
    una = sum(r["outcome"] == "unanswered" for r in rs)
    lat = sorted(r["latency_ms"] for r in donnees["requests"])
    p95 = lat[math.ceil(0.95 * len(lat)) - 1]
    check("total : 308 requêtes", agr["total"]["n"] == 308, str(agr["total"]["n"]))
    check("impots : sans réponse 46 / 228", imp["unanswered"] == una == 46 and abs(imp["sans_reponse"] - 46 / 228) < 1e-3,
          f"{imp['unanswered']} {imp['sans_reponse']}")
    check("impots : taux de cache juste", abs(imp["cache"] - sum(r["outcome"] == "hit" for r in rs) / 228) < 1e-3)
    check("p95 global juste (rang le plus proche)", agr["total"]["p95"] == p95, f"{agr['total']['p95']} / {p95}")
    check("impots : 8 « pas utile » sur 20 retours (jointure par request_id)",
          imp["pas_utiles"] == 8 and imp["retours"] == 20 and imp["problemes"] == {"incomplete": 8}, str(imp))
    check("coût total juste", abs(agr["total"]["cout"] - sum(r["cost_eur"] for r in donnees["requests"])) < 1e-6)
    check("raisons : des codes seulement", set(imp["raisons"]) <= {"no_official_source", "timeout"})
    check("pas tronquée (308 < 500)", not any(agr["tronque"].values()))
    props = A.proposer(agr)
    cles = {p["cle"] for p in props}
    check("propositions : sans réponse et « pas utile » sur impots, fournisseur non enregistré",
          {"sans_reponse|impots", "pas_utile|impots", "outil|fournisseur"} <= cles, str(cles))
    check("caf (4 % sans réponse) : rien", not any("caf" in c and "sans_reponse" in c for c in cles))

    print("3. Outil improve : analyse, rapport, registre")
    r = asyncio.run(outil(action="analyse", project="304"))
    resume = json.loads(sorties[-1]) if not r.get("is_error") else {}
    check("analyse réussie", not r.get("is_error"), sorties[-1][:200])
    dos = coffre / "Jarvis" / "Projets" / "304NotModified" / "Améliorations"
    note = dos / f"{A.semaine()}.md"
    check("note Obsidian AAAA-Sxx.md écrite", note.is_file(), str(list(dos.glob("*")) if dos.exists() else "absent"))
    texte = note.read_text(encoding="utf-8") if note.is_file() else ""
    check("le rapport a P1..Pn avec constat, cause, correction, fichiers",
          "### P1 · " in texte and "**Constat**" in texte and "**Cause probable**" in texte and "**Fichiers du dépôt 304**" in texte)
    check("le rapport dit que l'analyse est complète", "Analyse complète" in texte and "tronquée" not in texte.split("## Chiffres")[0].replace("Analyse complète", ""))
    check("registre écrit", (dos / "Registre.md").is_file() and "| P1 |" in (dos / "Registre.md").read_text(encoding="utf-8"))
    n_props = len(resume.get("nouvelles", []))
    check("propositions numérotées P1..Pn", [p["id"] for p in resume.get("nouvelles", [])] == [f"P{i}" for i in range(1, n_props + 1)])
    evs = [e for e in E.historique(10) if e.source == "ameliorations"]
    check("annonce courte par le bus d'évènements, priorité 2", len(evs) == 1 and evs[0].priorite == 2
          and "304NotModified" in evs[0].texte, str([(e.priorite, e.texte) for e in evs]))
    check("état : dernière analyse notée", time.time() - A.derniere_analyse() < 60)
    check("project_brief : N propositions en attente", A.nb_en_attente("304NotModified") == n_props > 0)

    print("4. Une deuxième analyse ne repropose pas ce qui est ouvert ; tronquée quand le plafond est atteint")
    donnees2, textes2 = jeu({"impots": 400, "caf": 150, "sante": 60}, tronque=True)
    textes += textes2
    for k, v in donnees2.items():
        (vps / f"{k}.json").write_text(json.dumps(v, ensure_ascii=False), encoding="utf-8")
    r2 = asyncio.run(outil(action="analyse"))
    resume2 = json.loads(sorties[-1]) if not r2.get("is_error") else {}
    check("tronquée signalée (500 lignes)", resume2.get("tronque") is True)
    texte2 = note.read_text(encoding="utf-8")
    check("le rapport dit « Analyse tronquée »", "Analyse tronquée" in texte2)
    check("proposition « filtrer par date » ajoutée", any("date" in p["titre"] for p in resume2.get("nouvelles", [])),
          str(resume2.get("nouvelles")))
    check("pas de doublon : sans réponse impots reste P-n ouvert",
          sum("sans réponse" in p["titre"] and "impots" in p["titre"] for p in A.propositions("304NotModified")) == 1)
    check("tendance calculée", "n" in resume2.get("tendance", {}) and "Tendance depuis" in texte2)

    print("5. Validation et refus")
    lancees: list[dict] = []
    reel_handler = studio_tools.studio.handler

    async def faux_studio(a: dict) -> dict:
        lancees.append({**a, "protege": project_policy.is_protected(a["name"])})
        return {"content": [{"type": "text", "text": "consigne confiée à Claude Code"}]}

    studio_tools.studio.handler = faux_studio
    try:
        p1 = A.trouver("304NotModified", "P1")
        asyncio.run(outil(action="validate", project="304NotModified", id="p1"))
        check("validate → studio task, projet protégé", len(lancees) == 1 and lancees[0]["action"] == "task"
              and lancees[0]["name"] == "304NotModified" and lancees[0]["protege"], str(lancees))
        check("la consigne reprend la proposition", lancees and lancees[0]["text"].startswith(f"P1 {p1['titre']}"))
        v = A.trouver("304NotModified", "P1")
        check("P1 validée, branche jarvis/p1-…", v["statut"] == "validée" and v["branche"].startswith("jarvis/p1-"), str(v.get("branche")))
        r = asyncio.run(outil(action="validate", id="P1"))
        check("revalider P1 : refusé", r.get("is_error") and len(lancees) == 1)

        async def studio_occupe(a: dict) -> dict:
            return {"content": [{"type": "text", "text": "un travail est déjà en cours"}], "is_error": True}

        studio_tools.studio.handler = studio_occupe
        r = asyncio.run(outil(action="validate", id="P2"))
        check("atelier occupé : P2 reste proposée", r.get("is_error") and A.trouver("304NotModified", "P2")["statut"] == "proposée")
        studio_tools.studio.handler = faux_studio
    finally:
        studio_tools.studio.handler = reel_handler
    asyncio.run(outil(action="reject", id="P2", reason="pas prioritaire"))
    check("P2 refusée", A.trouver("304NotModified", "P2")["statut"] == "refusée")
    r = asyncio.run(outil(action="list"))
    liste = json.loads(sorties[-1]).get("en_attente", []) if not r.get("is_error") else []
    check("list : P2 absente, P1 suivie sur GitHub → PR ouverte",
          "P2" not in {p["id"] for p in liste} and any(p["id"] == "P1" and p["statut"] == "PR ouverte" for p in liste),
          str(liste)[:300])
    check("registre : PR ouverte et refusée", "PR ouverte" in (dos / "Registre.md").read_text(encoding="utf-8")
          and "refusée" in (dos / "Registre.md").read_text(encoding="utf-8"))
    vrai_child = I._child
    I._child = lambda: True
    r = asyncio.run(outil(action="analyse"))
    check("un enfant ne lance pas d'analyse", r.get("is_error") and "enfant" in sorties[-1])
    I._child = vrai_child

    print("6. Confidentialité : aucun texte d'utilisateur nulle part, jamais le jeton")
    ecrits = [f.read_text(encoding="utf-8", errors="replace") for f in racine.rglob("*")
              if f.is_file() and "faux-vps" not in f.parts]
    tout = "\n".join(ecrits + journal.lignes + sorties + [e.texte for e in E.historique(50)]
                     + [l["text"] for l in lancees])
    plie = tout.lower()
    trouves = [t for t in textes if t.lower()[:40] in plie]
    check(f"aucune question, réponse ni commentaire ({len(textes)} textes cherchés, {len(ecrits)} fichiers écrits)",
          not trouves, trouves[0][:60] if trouves else "")
    interdites = set()
    for t in textes:
        interdites |= A._six(A._mots(t))
    check("pas même 6 mots de suite", not (A._six(A._mots(tout)) & interdites))
    check("le jeton n'est dans aucune commande locale", all(JETON not in " ".join(c) for c in commandes) and commandes)
    check("le jeton n'est dans aucun fichier écrit ni journal", JETON not in tout)
    try:
        A._propre("Rapport : " + textes[0], interdites)
        check("contrôle avant écriture : une question recopiée est refusée", False)
    except A.FuiteRefusee:
        check("contrôle avant écriture : une question recopiée est refusée", True)
    check("état en 600", oct(A.ETAT.stat().st_mode & 0o777) == "0o600")

    print("7. Le lundi : une seule fois, après 9 h, désactivable")
    from jarvis_core.desktop import proactive as P

    P._AMELIORATIONS = A.ETAT
    appels: list[datetime] = []
    reel_analyser = A.analyser

    class Bureau:
        async def announce(self, t: str, force: bool = False) -> None:
            pass

    async def lundi() -> None:
        horloge = {"t": 0.0}

        async def faux_analyser(projet: str = A.PROJET_304, *, annoncer: bool = True) -> dict:
            appels.append(datetime.fromtimestamp(horloge["t"]))
            etat = A.lire_etat()
            etat["projets"]["304NotModified"]["derniere_analyse"] = horloge["t"]
            A._ecrire_etat(etat)
            return {}

        A.analyser = faux_analyser
        v = P.Proactive(Bureau())

        async def tic(quand: datetime, veilleur=v) -> None:
            horloge["t"] = quand.timestamp()
            await veilleur._check_ameliorations(quand)
            if veilleur._ameliorations_tache is not None:
                await veilleur._ameliorations_tache
                veilleur._ameliorations_tache = None

        lun = datetime(2026, 10, 26, 8, 30)                       # un lundi, 8 jours après la dernière analyse réelle
        etat = A.lire_etat()
        etat["projets"]["304NotModified"]["derniere_analyse"] = (lun - timedelta(days=8)).timestamp()
        A._ecrire_etat(etat)
        await tic(lun)
        check("lundi 8 h 30 : pas encore", not appels)
        await tic(lun.replace(hour=9, minute=5))
        check("lundi 9 h 05 : l'analyse part", len(appels) == 1)
        for h in (10, 14, 18):
            await tic(lun.replace(hour=h))
        await tic(lun.replace(hour=11), P.Proactive(Bureau()))    # même après un redémarrage du Core
        check("le reste du lundi : une seule fois", len(appels) == 1, str(appels))
        await tic(lun + timedelta(days=1, hours=2))
        check("mardi : rien", len(appels) == 1)
        os.environ["JARVIS_IMPROVE_HEBDO"] = "0"
        await tic(lun + timedelta(days=7, hours=2))
        check("JARVIS_IMPROVE_HEBDO=0 : rien", len(appels) == 1)
        os.environ.pop("JARVIS_IMPROVE_HEBDO")
        await tic(lun + timedelta(days=7, hours=2))
        check("lundi suivant : de nouveau", len(appels) == 2)

    try:
        asyncio.run(lundi())
    finally:
        A.analyser = reel_analyser
        A._run = reel_run

    import subprocess
    import sys

    vu = subprocess.run([sys.executable, "-c", "import sys, jarvis_core.brain.ameliorations, jarvis_core.desktop.proactive; "
                         "print('claude_agent_sdk' in sys.modules, 'jarvis_core.modules.dev.projets.improve_tools' in sys.modules)"],
                        capture_output=True, text=True, cwd=Path(__file__).resolve().parents[5], timeout=120)
    check("ameliorations et le veilleur n'importent ni le SDK de Claude ni l'outil", vu.stdout.strip() == "False False",
          vu.stdout.strip() or vu.stderr.strip()[-200:])

    print(f"\n{'ÉCHECS : ' + ', '.join(FAILS) if FAILS else 'Tout est bon.'}")
    return 1 if FAILS else 0


if __name__ == "__main__":
    raise SystemExit(main())
