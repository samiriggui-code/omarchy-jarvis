"""Révisions par enfant (14/10, étude mémoire §6) : les clics du quiz notés, ce qui coince revient en premier.

Sans interface ni voix : les personnes et le dossier des révisions sont temporaires.

    cd core && .venv/bin/python -m jarvis_core.tests revisions
"""
from __future__ import annotations

import asyncio
import json
import logging
import tempfile
from pathlib import Path

FAILS: list[str] = []


def check(label: str, ok: bool, detail: str = "") -> None:
    print(("  OK  " if ok else "  ÉCHEC ") + label + (f" ({detail})" if detail and not ok else ""))
    if not ok:
        FAILS.append(label)


async def scenario() -> None:
    from jarvis_core.modules.famille.personas import personas
    from jarvis_core.modules.famille.ecole import revisions as R
    from jarvis_core.modules.famille.ecole import school_tools as S
    from jarvis_core.socle.util import ui_hook

    R.ROOT = Path(tempfile.mkdtemp(prefix="smoke-revisions-"))
    montre: list = []
    ui_hook.show = lambda kind, **d: montre.append((kind, d)) or True
    cle = {"k": "eleve-a"}
    personas.active_speaker = lambda: {"age": 10}            # une enfant identifiée
    personas._state["speaker"] = cle["k"]

    print("1. Les clics du quiz sont notés pour l'enfant qui révise")
    await S.quiz.handler({"subject": "volcans", "count": 3})
    titre = montre[-1][1]["title"]
    qs = montre[-1][1]["questions"]
    check("quiz affiché, leçon retenue", titre.startswith("Quiz · ") and R._en_cours["sujet"] == titre, titre)
    q0, q1 = qs[0], qs[1]
    faux = (q0["reponse"] + 1) % len(q0["choix"])
    check("un clic faux est reconnu", R.noter_clic(f"▸ Réponse (clic) à la question 1 « {q0['question']} » : "
                                                  f"« {q0['choix'][faux]} » — FAUX (la bonne réponse : « x »)."))
    R.noter_clic(f"▸ Réponse (clic) à la question 2 « {q1['question']} » : « {q1['choix'][q1['reponse']]} » — JUSTE.")
    check("une phrase ordinaire n'est pas un clic", not R.noter_clic("bonjour Jarvis"))
    f = R.ROOT / "eleve-a.jsonl"
    lignes = [json.loads(x) for x in f.read_text(encoding="utf-8").splitlines()]
    check("deux réponses notées, fichier 600, hors dépôt", len(lignes) == 2 and oct(f.stat().st_mode)[-3:] == "600"
          and lignes[0]["juste"] is False and lignes[1]["juste"] is True)
    check("bilan par leçon", R.bilan("eleve-a").get(titre) == {"justes": 1, "fausses": 1}, str(R.bilan("eleve-a")))

    print("2. Ce qui coince revient")
    check("à revoir : la question ratée seulement", R.a_revoir("eleve-a", titre) == [q0["question"]])
    for _ in range(5):
        await S.quiz.handler({"subject": "volcans", "count": 3})
        if montre[-1][1]["questions"][0]["question"] != q0["question"]:
            break
    check("le quiz suivant la repose en premier", montre[-1][1]["questions"][0]["question"] == q0["question"])
    sortie = json.dumps(await S.revision.handler({"subject": "volcans"}), ensure_ascii=False)
    check("la leçon la rappelle à Jarvis", "a_revoir" in sortie and q0["question"][:30] in sortie)
    R.noter_clic(f"▸ Réponse (clic) à la question 1 « {q0['question']} » : « {q0['choix'][q0['reponse']]} » — JUSTE.")
    check("réussie ensuite : plus à revoir", R.a_revoir("eleve-a", titre) == [])
    n = len(montre)
    await S.quiz.handler({"reponse_vocale": {"question": q1["question"], "juste": False}})
    check("réponse à la voix notée (fausse) : à revoir", R.a_revoir("eleve-a", titre) == [q1["question"]])
    check("rien ne s'affiche pour une réponse vocale", len(montre) == n)

    print("3. Chaque enfant a ses révisions")
    personas._state["speaker"] = "eleve-b"
    check("l'autre enfant n'hérite de rien", R.a_revoir(R.courante(), titre) == [] and R.courante() == "eleve-b")
    personas.active_speaker = lambda: None
    check("personne d'identifié : « inconnu », jamais le fichier d'un autre", R.courante() == "inconnu")


async def palais() -> None:
    print("4. Un enfant n'ouvre pas la mémoire des parents (palace_query)")
    from jarvis_core.socle.util import _proc
    from jarvis_core.socle.moteur import agent_sdk as A

    vrai = _proc._child
    try:
        _proc._child = lambda: True
        r = await A._garde_palais({"tool_name": "mcp__mempalace__palace_query"}, None, None)
        check("enfant : refusé, sans inviter à se dire adulte", r.get("hookSpecificOutput", {}).get("permissionDecision") == "deny"
              and "JAMAIS" in r["hookSpecificOutput"]["permissionDecisionReason"])
        _proc._child = lambda: False
        check("adulte : rien ne bloque", await A._garde_palais({}, None, None) == {})
    finally:
        _proc._child = vrai
    h = A._gardes_hooks()["PreToolUse"][0]
    check("la garde unique (étape 6B) vise tous les outils, palace_query compris", h.matcher is None)


def main() -> int:
    logging.disable(logging.CRITICAL)
    asyncio.run(scenario())
    asyncio.run(palais())
    print(f"\n{'ÉCHECS : ' + ', '.join(FAILS) if FAILS else 'Tout est bon.'}")
    return 1 if FAILS else 0


if __name__ == "__main__":
    raise SystemExit(main())
