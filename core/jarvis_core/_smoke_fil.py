"""Mémoire de Jarvis (12/10) : fil de conversation sur disque, reprise après redémarrage, résumé de session, capture des
décisions, notes Obsidian remplacées et pas empilées.

Tout se passe dans un dossier temporaire ; le modèle est simulé. La partie « notes » monte un VRAI palais MemPalace
temporaire (venv de MemPalace requis, sinon elle est sautée).

    cd core && .venv/bin/python -m jarvis_core._smoke_fil
"""
from __future__ import annotations

import asyncio
import importlib
import json
import os
import tempfile
import time
from pathlib import Path

FAILS: list[str] = []


def check(label: str, ok: bool, detail: str = "") -> None:
    print(("  OK  " if ok else "  ÉCHEC ") + label + (f" ({detail})" if detail and not ok else ""))
    if not ok:
        FAILS.append(label)


async def _rien(*_a, **_k):
    return None


def _monter(tmp: Path):
    """Le fil et la mémoire du Core pointés sur un dossier temporaire, modèle simulé, palais réel coupé."""
    from jarvis_core.brain import fil, memory_feed, palace
    from jarvis_core.modules.memoire.memoire import notes_tools

    fil.ROOT = tmp / "fil"
    fil.SESSIONS_MD = tmp / "journal/sessions"
    memory_feed.JOURNAL = tmp / "journal"
    coffre = tmp / "coffre"
    (coffre / "Jarvis").mkdir(parents=True, exist_ok=True)
    notes_tools._vault = lambda: coffre
    palace.available = lambda: False
    memory_feed._index = _rien
    return fil, coffre


REPONSES = {
    "resume": json.dumps({"resume": "On a déplacé la caméra sur le Pi et décidé de ne plus dire NUC.",
                          "sujets": ["caméra du Pi"], "decisions": ["Le Core s'appelle le PC du Core (HP EliteDesk)."],
                          "changements": ["Caméra branchée sur le Pi de la chambre, adresse jarvis-salon.local."],
                          "en_suspens": ["Tester « qui suis-je » devant la caméra du Pi."], "erreurs_corrigees": []}),
    "capture": json.dumps({"capter": True, "kind": "regle", "texte": "Ne jamais dire NUC : le Core tourne sur un HP EliteDesk.",
                           "pourquoi": "la machine a changé", "projet": "Jarvis",
                           "fait_unique": {"sujet": "Core", "attribut": "machine", "ancien": "NUC", "nouveau": "HP EliteDesk"}}),
}


async def _llm_simule(prompt: str, system: str, timeout: float = 90) -> str:
    return REPONSES["capture"] if "greffier" in system else REPONSES["resume"]


def main() -> int:
    os.environ.update({"JARVIS_FIL": "1", "JARVIS_FIL_SESSION_IDLE": "1800", "JARVIS_FIL_CAPTURE": "1"})
    with tempfile.TemporaryDirectory() as d:
        tmp = Path(d)
        fil, coffre = _monter(tmp)
        fil._llm = _llm_simule

        print("— journal du jour, écrit au fil de l'eau")
        fil.noter_tour("On met la caméra sur le Pi, mon jeton est sat_ABCDEFGH12345678 et le Pi est en jarvis-salon.local",
                       "C'est fait, la caméra du Pi répond.",
                       [{"nom": "mcp__jarvis__pi", "entree": "{'action': 'commande'}", "resultat": "ok depuis jarvis-salon.local"}],
                       qui="Samir")
        fil.noter_tour("Désormais tu ne dis plus jamais NUC, c'est un HP EliteDesk.", "Compris, je ne dirai plus NUC.", qui="Samir")
        fil.vider()
        jour = fil.ROOT / f"{time.strftime('%Y-%m-%d')}.jsonl"
        lignes = jour.read_text(encoding="utf-8").splitlines() if jour.exists() else []
        check("deux tours dans le JSONL du jour", len(lignes) == 2, str(len(lignes)))
        tour = json.loads(lignes[0]) if lignes else {}
        check("tour complet (heure, interlocuteur, demande, réponse, outils)",
              all(tour.get(k) for k in ("heure", "qui", "demande", "reponse", "outils", "session")))
        brut = jour.read_text(encoding="utf-8") if jour.exists() else ""
        check("ni jeton ni adresse IP dans le journal", "sat_ABCDEF" not in brut and "192.168" not in brut)
        check("fichier du journal privé (600)", jour.exists() and (jour.stat().st_mode & 0o777) == 0o600)

        print("— capture d'une décision sans memoire_retenir")
        check("règles : la consigne est candidate", fil.candidat_decision(tour | {"demande": "Désormais tu ne dis plus jamais NUC"}))
        check("règles : une question ne l'est pas", not fil.candidat_decision({"demande": "quelle heure est-il ?", "reponse": "midi"}))
        check("règles : déjà retenue par Jarvis → ignorée", not fil.candidat_decision(
            {"demande": "retiens que je préfère le thé", "outils": [{"nom": "mcp__jarvis__memoire_retenir"}]}))
        appels: list[tuple] = []
        fil._appel_mempalace = lambda code, *a, **k: appels.append(a) or True
        f = asyncio.run(fil.capter(json.loads(lignes[1]))) if len(lignes) > 1 else None
        texte = f.read_text(encoding="utf-8") if f else ""
        check("décision rangée dans l'aile decisions", f is not None and f.parent.name == "decisions")
        check("avec son type, sa date et son pourquoi", texte.startswith("# Regle du") and "Pourquoi : la machine a changé" in texte)
        check("fait à valeur unique → kg_supersede (NUC → HP EliteDesk)", ("Core", "machine", "NUC", "HP EliteDesk") in appels)

        print("— redémarrage simulé : la session d'avant est résumée, le fil est repris")
        etat = fil.lire_etat()
        session_avant = etat.get("session")
        importlib.reload(fil)                      # le processus repart de zéro : seul le disque reste
        fil, coffre = _monter(tmp)
        fil._llm = _llm_simule
        fil._appel_mempalace = lambda *a, **k: True
        asyncio.run(fil.au_demarrage())
        res_json = fil.ROOT / "sessions" / f"{session_avant}.json"
        check("résumé de la session d'avant écrit", res_json.exists())
        res = json.loads(res_json.read_text(encoding="utf-8")) if res_json.exists() else {}
        check("résumé structuré (sujets, décisions, changements, en suspens)",
              all(k in res for k in ("sujets", "decisions", "changements", "en_suspens", "erreurs_corrigees")))
        check("résumé sans adresse IP", "192.168" not in json.dumps(res))
        md = fil.SESSIONS_MD / f"{session_avant}.md"
        check("résumé en markdown pour l'aile conversations", md.exists())
        note = coffre / "Journal Jarvis" / f"{time.strftime('%Y-%m-%d')}.md"
        check("note Obsidian « Journal Jarvis/AAAA-MM-JJ »", note.exists() and "Tester « qui suis-je »" in note.read_text(encoding="utf-8"))
        bloc = fil.bloc_reveil()
        check("bloc de réveil : la règle de Samir", "Ne jamais dire NUC" in bloc)
        check("bloc de réveil : le fil repris (derniers échanges)", "On met la caméra sur le Pi" in bloc and "Compris, je ne dirai plus NUC" in bloc)
        check("bloc de réveil : tâches en suspens de la dernière session", "Tester « qui suis-je »" in bloc)
        check("bloc de réveil : décisions datées", any(f"{time.strftime('%d/%m')} " in l for l in bloc.splitlines() if "EliteDesk" in l))
        fil.noter_tour("Où on en était ?", "On testait la caméra du Pi.", qui="Samir")
        fil.vider()
        check("après le redémarrage, nouvelle session", fil.lire_etat().get("session") not in (None, session_avant)
              and fil.lire_etat().get("tours") == 1)
        asyncio.run(fil.au_demarrage())
        check("résumé idempotent (pas de second résumé de la même session)",
              len(list((fil.ROOT / "sessions").glob(f"{session_avant}*.json"))) == 1)

        print("— session endormie (30 min) → résumée par la veille")
        fil.noter_tour("Et la caméra du Pi ?", "Elle répond.", qui="Samir")
        fil.vider()
        e = fil.lire_etat()
        e["dernier"] = time.time() - 3600
        fil.ecrire_atomique(fil.ROOT / "etat.json", json.dumps(e))
        r = asyncio.run(fil.fermer_si_endormie())
        check("la veille résume une session inactive", r is not None and fil.lire_etat().get("resumee") is True)

        print("— reprise des conversations d'avant le fil")
        from jarvis_core.brain import palace as _pal

        _pal.CONVOS = tmp / "conversations"
        _pal.CONVOS.mkdir()
        (_pal.CONVOS / "2026-01-05.md").write_text(
            "# Conversations du 05/01/2026\n\n## 09:12\nSamir : on garde le Pi dans la chambre\nJarvis : Noté, il reste "
            "dans la chambre.\nSur deux lignes.\n\n## 09:15\nSamir : et l'adresse jarvis-salon.local ?\nJarvis : Elle est fixe.\n",
            encoding="utf-8")
        n1 = fil.importer_conversations("2026-01-05")
        n2 = fil.importer_conversations("2026-01-05")
        imp = (fil.ROOT / "2026-01-05.jsonl").read_text(encoding="utf-8")
        check("échanges importés une seule fois", n1 == 2 and n2 == 0, f"{n1} puis {n2}")
        check("réponse sur plusieurs lignes gardée entière, heure reprise",
              "Sur deux lignes" in imp and '"2026-01-05T09:12:00"' in imp)
        check("import filtré (pas d'adresse IP)", "192.168" not in imp)

        print("— rétention")
        vieux = fil.ROOT / "2000-01-01.jsonl"
        vieux.write_text("{}\n")
        check("vieux journal purgé", fil.purger(90) >= 1 and not vieux.exists() and jour.exists())

    print("— notes Obsidian remplacées, pas empilées (vrai palais temporaire)")
    _notes_reelles()
    print("\n" + ("TOUT VERT" if not FAILS else f"{len(FAILS)} ÉCHEC(S) : " + " · ".join(FAILS)))
    return 1 if FAILS else 0


def _notes_reelles() -> None:
    from jarvis_core.brain import palace
    from jarvis_core.modules.memoire.memoire import notes_tools

    importlib.reload(palace)
    if not palace.available():
        print("  (sauté : MemPalace n'est pas installé)")
        return
    with tempfile.TemporaryDirectory() as d:
        tmp = Path(d)
        coffre = tmp / "coffre"
        (coffre / "Jarvis").mkdir(parents=True)
        os.environ["JARVIS_MEMOIRE_INDEX"] = str(tmp / "index.sqlite3")
        from jarvis_core.brain import memoire_index

        palace.PALACE, palace.STAGING = tmp / "palais", tmp / "staging"
        notes_tools._vault = lambda: coffre
        note = coffre / "Jarvis" / "Machine du Core.md"
        note.write_text("# Machine du Core\n\nLe Core de Jarvis tourne sur le NUC du bureau.\n", encoding="utf-8")
        (coffre / "Jarvis" / "Éphémère.md").write_text("# Éphémère\n\nUne note qui va disparaître.\n", encoding="utf-8")
        asyncio.run(palace.sync_notes(force=True))
        time.sleep(1.1)
        note.write_text("# Machine du Core\n\nLe Core de Jarvis tourne sur un HP EliteDesk 800 G3 Mini.\n", encoding="utf-8")
        (coffre / "Jarvis" / "Éphémère.md").unlink()
        asyncio.run(palace.sync_notes())
        rows = [[r["source"], r["date"], r["texte"]] for r in memoire_index.chercher("Core", aile="notes")] + [
            [r["source"], r["date"], r["texte"]] for r in memoire_index.chercher("Ephemere disparaitre", aile="notes")]
        machine = [r for r in rows if str(r[0]).endswith("Machine du Core.md")]
        texte = " ".join(str(r[2]) for r in machine)
        out = str(rows)
        check("la note modifiée est dans le palais", bool(machine), out[-200:])
        check("une seule version (une seule date de source)", len({r[1] for r in machine}) == 1)
        check("la nouvelle version (EliteDesk), plus l'ancienne (NUC)", "EliteDesk" in texte and "NUC" not in texte, texte[:160])
        check("note supprimée → ses tiroirs aussi", not any(str(r[0]).endswith("Éphémère.md") for r in rows))
        from jarvis_core.brain import fil

        importlib.reload(fil)
        check("vrai diary_write (journal d'agent)", fil._appel_mempalace(fil._DIARY, "Session de test · résumé."))
        check("vrai kg_supersede (NUC → HP EliteDesk)", fil._appel_mempalace(fil._SUPERSEDE, "Core", "machine", "NUC", "HP EliteDesk"))


if __name__ == "__main__":
    raise SystemExit(main())
