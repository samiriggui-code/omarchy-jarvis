"""Révisions scolaires (Ève avec un enfant) : fiche de cours + quiz cliquables.

Les leçons sont dans core/data/revision/<sujet>.json (fiche, vocabulaire, schémas
légendés de Wikimedia Commons, banque de questions, vidéos conseillées).
L'interface affiche la fiche et les schémas, et le quiz en grosses réponses
cliquables : un clic de l'enfant revient à Jarvis comme si elle avait répondu.
"""
from __future__ import annotations

import json
import random
from pathlib import Path
from typing import Any

from claude_agent_sdk import tool

from jarvis_core.socle.util._proc import _text

LESSONS = Path(__file__).resolve().parents[4] / "data/revision"


def _lesson(subject: str) -> tuple[str, dict[str, Any]] | None:
    from jarvis_core.socle.util.texte import plier as fold

    want = fold(subject)
    for f in sorted(LESSONS.glob("*.json")):
        d = json.loads(f.read_text(encoding="utf-8"))
        if not want or any(w in fold(f.stem + " " + d.get("titre", "")) for w in want.replace("-", " ").split() if len(w) > 3):
            return f.stem, d
    return None


def lessons_available() -> list[str]:
    return [json.loads(f.read_text(encoding="utf-8")).get("titre", f.stem) for f in sorted(LESSONS.glob("*.json"))]


@tool(
    "revision",
    "Leçon de révision (fiche de cours, vocabulaire, schémas légendés) : `subject` "
    "(« volcans », « séismes »…). Affiche la fiche et les schémas dans l'interface et te "
    "renvoie le contenu exact à enseigner. `part` (optionnel) = numéro de la partie à montrer "
    "(1 = la Terre, 2 = le volcan…) pour avancer pas à pas.",
    {"type": "object", "properties": {"subject": {"type": "string"}, "part": {"type": "integer"}},
     "required": ["subject"], "additionalProperties": False},
)
async def revision(a: dict[str, Any]) -> dict[str, Any]:
    from jarvis_core.socle.util import ui_hook

    found = _lesson(str(a.get("subject") or ""))
    if not found:
        return _text("pas de fiche pour ce sujet ; leçons disponibles : " + ", ".join(lessons_available())
                     + ". Enseigne la notion du programme de sa classe (revision action seance, connaissances) avec documentary.", error=True)
    key, d = found
    part = a.get("part")
    fiche = d["fiche"]
    if isinstance(part, int) and 1 <= part <= len(fiche):
        fiche = [fiche[part - 1]]
    words = " ".join(p for s in fiche for p in s["points"]).lower()
    schemas = [s for s in d["schemas"] if any(v.split(" ")[0] in words for v in s["legende"].values())] or d["schemas"][:1]
    ui_hook.show("lesson", key=key, title=d["titre"], level=d.get("niveau", ""), fiche=fiche,
                 vocabulaire=d.get("vocabulaire", {}), schemas=schemas[:2], credits=d.get("credits", ""))
    from jarvis_core.modules.famille.ecole import revisions

    coince = revisions.a_revoir(revisions.courante(), f"Quiz · {d['titre']}")
    return _text(json.dumps({"fiche": fiche, "vocabulaire": d.get("vocabulaire"),
                             "schemas_affiches": [s["titre"] for s in schemas[:2]],
                             "videos_conseillees": d.get("videos", []),
                             **({"a_revoir": coince[:5], "consigne": "ces questions ont été ratées aux derniers quiz : "
                                 "reviens dessus avec douceur pendant la leçon, sans le reprocher"} if coince else {})},
                            ensure_ascii=False))


@tool(
    "quiz",
    "Quiz cliquable dans l'interface (grosses réponses, l'enfant peut cliquer OU répondre à la voix). "
    "`subject` = prend des questions de la banque de la leçon (`count`, défaut 5) ; ou "
    "`questions` = tes propres questions [{question, choix[2-4], reponse (index), explication}]. "
    "Chaque clic t'arrive comme « ▸ Réponse (clic)… (juste/faux) » : félicite ou explique, une phrase (le clic est "
    "noté tout seul). Quand l'enfant répond À VOIX HAUTE, rappelle quiz avec seulement `reponse_vocale` = {question "
    "(le texte exact affiché), juste (vrai/faux)} : c'est noté dans ses révisions, rien ne s'affiche.",
    {"type": "object", "properties": {
        "subject": {"type": "string"}, "count": {"type": "integer"},
        "questions": {"type": "array", "items": {"type": "object", "properties": {
            "question": {"type": "string"}, "choix": {"type": "array", "items": {"type": "string"}},
            "reponse": {"type": "integer"}, "explication": {"type": "string"}, "image": {"type": "string"}},
            "required": ["question", "choix", "reponse"]}},
        "reponse_vocale": {"type": "object", "properties": {"question": {"type": "string"}, "juste": {"type": "boolean"}},
                           "required": ["question", "juste"]}},
     "additionalProperties": False},
)
async def quiz(a: dict[str, Any]) -> dict[str, Any]:
    from jarvis_core.socle.util import ui_hook

    if isinstance(a.get("reponse_vocale"), dict) and not a.get("questions") and not a.get("subject"):
        from jarvis_core.modules.famille.ecole import revisions

        rv = a["reponse_vocale"]
        if not str(rv.get("question") or "").strip():
            return _text("question manquante", error=True)
        revisions.noter(revisions.courante(), revisions._en_cours["sujet"], str(rv["question"]), bool(rv.get("juste")))
        return _text("noté dans ses révisions ; continue le quiz (question suivante).")

    qs = a.get("questions") or []
    title = "Quiz"
    if not qs and a.get("subject"):
        found = _lesson(str(a["subject"]))
        if found:
            title = f"Quiz · {found[1]['titre']}"
            bank = list(found[1]["quiz"])
            random.shuffle(bank)
            from jarvis_core.modules.famille.ecole import revisions                   # répétition espacée : ce qui a coincé revient en premier

            coince = set(revisions.a_revoir(revisions.courante(), title))
            bank.sort(key=lambda q: q.get("question") not in coince)
            qs = bank[: max(1, min(int(a.get("count") or 5), len(bank)))]
    qs = [q for q in qs if q.get("choix") and 0 <= int(q.get("reponse", -1)) < len(q["choix"])]
    if not qs:
        return _text("aucune question valable", error=True)
    from jarvis_core.modules.famille.ecole import revisions

    revisions.quiz_affiche(title)
    ui_hook.show("quiz", title=title, questions=qs)
    return _text(f"quiz affiché ({len(qs)} questions). Lis la première question à voix haute, simplement, "
                 f"et dis qu'elle peut cliquer ou répondre à voix haute : {qs[0]['question']}")


SCHOOL_TOOLS = [revision, quiz]

__all__ = ["SCHOOL_TOOLS", "LESSONS"]
