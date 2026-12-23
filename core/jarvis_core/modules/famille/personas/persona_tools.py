"""Outils personas et proches exposés à l'agent (voir ``jarvis_core.modules.famille.personas.personas``)."""
from __future__ import annotations

import json
from typing import Any

from claude_agent_sdk import tool

from jarvis_core.modules.famille.personas import personas as P
from jarvis_core.socle.securite.garde import TEXTE_VOIX_INCONNUE
from jarvis_core.socle.util._proc import _text


def _aiguillage() -> str:
    """Qui appeler pour quelle demande, d'après les `declencheurs` des fiches (core/data/personas/*/fiche.json)."""
    try:
        from jarvis_core.modules.famille.personas.personas_fiches import charger

        incarnables = P.personas()        # un persona coupé (rubrique Personas) : ses déclencheurs sont ignorés
        rows = [f"{k} ← " + ", ".join(f"« {d} »" for d in f["declencheurs"][:5])
                for k, f in charger().items() if f.get("declencheurs") and k in incarnables]
    except Exception:  # noqa: BLE001 — une fiche cassée ne retire pas l'outil persona
        return ""
    return (" Qui appeler (propose-le en une phrase, puis switch) : " + " ; ".join(rows) + ".") if rows else ""


@tool(
    "persona",
    "Personnages que Jarvis incarne, chacun avec sa voix : list ; switch `name` (historien, "
    "conteur, prof, scientifique, coach, chef ou un créé) ; off (redevenir Jarvis) ; create "
    "`name` + `style` (description du personnage) pour en inventer un nouveau." + _aiguillage(),
    {
        "type": "object",
        "properties": {
            "action": {"type": "string", "enum": ["list", "switch", "off", "create"]},
            "name": {"type": "string"},
            "style": {"type": "string"},
        },
        "required": ["action"],
        "additionalProperties": False,
    },
)
async def persona(a: dict[str, Any]) -> dict[str, Any]:
    from jarvis_core.brain import ai_dialogue

    if a["action"] != "list" and ai_dialogue.active():
        return _text("verrouillé : dialogue en cours avec une autre IA — aucun changement de personnage ni de profil pendant ce mode.", error=True)
    action, name = a["action"], str(a.get("name") or "").strip()
    if action == "list":
        cur = P.active_persona()
        rows = [f"{k} — {p['name']}" for k, p in P.personas().items()]
        return _text(("actif : " + cur[0] + "\n" if cur else "") + "\n".join(rows))
    if action == "off":
        P.set_persona(None)
        return _text("Jarvis est de retour")
    if action == "create":
        if not name or not a.get("style"):
            return _text("il faut `name` et `style`", error=True)
        k = P.upsert_persona(name, name, str(a["style"]))
        P.set_persona(k)
        return _text(f"persona « {k} » créé et activé")
    k = P.find_persona(name)
    if k is None:
        return _text(f"aucun persona « {name} »", error=True)
    p = P.set_persona(k)
    return _text(f"tu es maintenant {p['name']} (dès ta prochaine phrase, avec sa voix)")


def _fiche(nom: str, limite: int) -> str:
    """La fiche d'un proche pour la personne qui parle : ce qu'un autre a confié est annoncé, jamais rendu."""
    from jarvis_core.memoire import acces

    cle = P.find_person(nom)
    d = acces.demandeur()
    if cle is None or not acces.peut_lire_personne(cle, d):
        return acces.RESERVE if cle else ""
    p = P.recall(nom, limite, d) or {}
    confies = p.pop("confies", 0)
    for m in p["memories"]:
        m.pop("de", None)
    # Texte NEUF lu par le modèle.
    suite = (f"\n({confies} autre(s) souvenir(s) confié(s) en privé : dis seulement que ça existe, jamais de quoi il "
             "s'agit, ni qui.)") if confies else ""
    return json.dumps(p, ensure_ascii=False) + suite


@tool(
    "people",
    "Les proches de l'utilisateur (famille, amis) et ce que Jarvis sait d'eux. action : "
    "list ; get `name` ; upsert `name` (+ relation, age, birth AAAA-MM-JJ, interests) pour "
    "créer/compléter un profil ; remember `name` + `fact` (+ importance 1-10) pour retenir "
    "quelque chose ; speaking `name` quand on t'annonce qui parle (« c'est Léa ») — "
    "speaking sans nom = de nouveau l'utilisateur principal. upsert accepte aussi horaires "
    "({\"coucher\": \"20:30\"}) : les heures des rituels des personas (l'histoire du soir).",
    {
        "type": "object",
        "properties": {
            "action": {"type": "string", "enum": ["list", "get", "upsert", "remember", "speaking"]},
            "name": {"type": "string"},
            "relation": {"type": "string"},
            "age": {"type": "integer"},
            "birth": {"type": "string"},
            "interests": {"type": "string"},
            "fact": {"type": "string"},
            "importance": {"type": "integer", "minimum": 1, "maximum": 10},
            "horaires": {"type": "object", "additionalProperties": {"type": "string"}},
        },
        "required": ["action"],
        "additionalProperties": False,
    },
)
async def people(a: dict[str, Any]) -> dict[str, Any]:
    from jarvis_core.brain import ai_dialogue

    if a["action"] != "list" and ai_dialogue.active():
        return _text("verrouillé : dialogue en cours avec une autre IA — aucun changement de personnage ni de profil pendant ce mode.", error=True)
    action, name = a["action"], str(a.get("name") or "").strip()
    if action == "list":
        rows = [f"{p['name']} ({p.get('relation') or '?'}) — {len(p.get('memories', []))} souvenirs"
                for p in P.people().values()]
        return _text("\n".join(rows) or "aucun proche enregistré")
    if action == "speaking":
        from jarvis_core.socle.util._proc import ADULT_AGE, _child

        if _child():                                   # un enfant ne se déclare pas adulte (« c'est papa qui parle »)
            target = P.recall(name) if name else None
            if not name or not target or target.get("age") is None or target["age"] >= ADULT_AGE:
                return _text("c'est un enfant qui parle : je ne change pas d'interlocuteur pour un adulte sur sa seule parole.",
                             error=True)
        if not name:
            P.set_speaker(None)
            return _text("c'est de nouveau l'utilisateur principal qui parle")
        k = P.set_speaker(name)
        if k is None:
            k = P.upsert_person(name)
            P.set_speaker(name)
            return _text(f"{name} n'était pas connu : profil créé, demande-lui son âge et ce qu'il/elle aime")
        return _text(_fiche(k, 8))
    if not name:
        return _text("nom manquant", error=True)
    if action == "get":
        fiche = _fiche(name, 12)
        return _text(fiche or f"je ne connais pas {name}", error=not fiche)
    if action == "upsert":
        from jarvis_core.memoire import acces
        from jarvis_core.socle.util._proc import _child

        if _child() and (a.get("age") is not None or a.get("horaires")):
            return _text("c'est un enfant qui parle : l'âge et les horaires se règlent avec papa ou maman.", error=True)
        if acces.demandeur().role == acces.INVITE:          # l'âge d'une fiche ouvre ou ferme le verrou enfant
            return _text(TEXTE_VOIX_INCONNUE, error=True)
        k = P.upsert_person(name, relation=a.get("relation"), age=a.get("age"),
                            birth=a.get("birth"), interests=a.get("interests"), horaires=a.get("horaires"))
        return _text(f"profil de {name} enregistré ({k})")
    if not a.get("fact"):
        return _text("rien à retenir", error=True)
    from jarvis_core.memoire import Portee, memoire

    memoire().retenir(Portee.personne(name), str(a["fact"]), importance=int(a.get("importance") or 5))   # → people.json
    return _text(f"retenu pour {name}")


@tool(
    "carnet",
    "Le carnet d'un persona : où on en est de son PROGRAMME avec un proche (la saga de Marie, le menu de Gaston, "
    "le cycle de Victoria), ce qui a été fait, ses préférences. Rangé hors du dépôt. action : lire ; noter `texte` "
    "(une ligne : la séance, le chapitre, le plat) ; programme (`nom` pour en commencer un, `total` d'étapes, "
    "`etape`, `avancer` à true pour passer à la suivante, `detail` : la dernière scène, le menu…) ; preference "
    "`cle` + `valeur` (valeur vide = l'oublier). Par défaut : le persona actif et la personne qui parle (`maison` "
    "pour le foyer, `proprietaire` pour lui). À la fin d'une séance : noter, puis programme avancer.",
    {
        "type": "object",
        "properties": {
            "action": {"type": "string", "enum": ["lire", "noter", "programme", "preference"]},
            "persona": {"type": "string"},
            "proche": {"type": "string"},
            "texte": {"type": "string"},
            "nom": {"type": "string"},
            "etape": {"type": "integer", "minimum": 1},
            "total": {"type": "integer", "minimum": 1},
            "avancer": {"type": "boolean"},
            "detail": {"type": "string"},
            "cle": {"type": "string"},
            "valeur": {"type": "string"},
        },
        "required": ["action"],
        "additionalProperties": False,
    },
)
async def carnet(a: dict[str, Any]) -> dict[str, Any]:
    from jarvis_core.modules.famille.personas import carnets
    from jarvis_core.brain import ai_dialogue
    from jarvis_core.memoire import acces

    action = a["action"]
    if action != "lire" and ai_dialogue.active():
        return _text("verrouillé : dialogue en cours avec une autre IA — le carnet ne change pas pendant ce mode.", error=True)
    cur = P.active_persona()
    cle = P.find_persona(str(a.get("persona") or "")) if a.get("persona") else (cur[0] if cur else None)
    if not cle:
        return _text("quel persona ? (aucun n'est actif : donne `persona`)", error=True)
    p = P.personas().get(cle, {})
    demande = str(a.get("proche") or "").strip()
    if demande:
        proche = demande if demande in (carnets.MAISON, carnets.PROPRIETAIRE) else (P.find_person(demande) or demande)
    else:
        proche = P.proche_du_carnet(p)
    d = acces.demandeur()
    if d.role == acces.ENFANT and not acces.peut_lire_carnet(cle, proche, d):      # ni lire ni changer celui d'un autre
        return _text(acces.RESERVE, error=True)
    try:
        if action == "noter":
            from jarvis_core.memoire import Portee, memoire

            memoire().retenir(Portee.personne(proche, expert=cle), str(a.get("texte") or ""))   # → carnets.noter
        elif action == "programme":
            carnets.programme(cle, proche, nom=a.get("nom"), etape=a.get("etape"), total=a.get("total"),
                              detail=a.get("detail"), avancer=bool(a.get("avancer")))
        elif action == "preference":
            carnets.preference(cle, proche, str(a.get("cle") or ""), str(a.get("valeur") or ""))
    except ValueError as exc:
        return _text(str(exc), error=True)
    if not acces.peut_lire_carnet(cle, proche, d):
        return _text("c'est noté" if action != "lire" else acces.RESERVE, error=action == "lire")
    return _text(f"carnet de {p.get('name', cle)} pour {proche} : " + (carnets.resume(cle, proche) or "vide"))


# Fiches des personnages (nom, spécialité) : (clé, spécialité FR, spécialité EN). Jamais le texte brut de leur description.
_CARDS = [
    ("historien", "l'Histoire racontée comme un récit vivant : dates, contexte, anecdotes.",
     "history told as a living story: dates, context, anecdotes."),
    ("conteur", "des contes doux, drôles et merveilleux, pour les enfants.", "gentle, funny, magical tales for children."),
    ("prof", "l'aide aux devoirs : elle guide, elle ne donne jamais la réponse toute faite.",
     "homework help: she guides, she never just hands over the answer."),
    ("coach", "le sport et le bien-être : exercices, échauffement, motivation.", "sport and wellbeing: exercises, warm-ups, motivation."),
    ("scientifique", "le pourquoi des choses : espace, nature, corps humain, technologie.",
     "the why of things: space, nature, the human body, technology."),
    ("chef", "des recettes faisables avec ce qu'on a, étape par étape.", "recipes you can actually make with what you have, step by step."),
    ("mathematicien", "les nombres, la géométrie, les énigmes et l'histoire des maths.", "numbers, geometry, riddles and the history of maths."),
    ("espace", "l'espace : planètes, étoiles et constellations.", "space: planets, stars and constellations."),
    ("eve", "la complice de révision des enfants : leçons, quiz et encouragements.", "the children's revision partner: lessons, quizzes and encouragement."),
]
_COLORS = ["#59ebff", "#ff6fb5", "#34d399", "#ff941f", "#6b8cff", "#c13fe0", "#f5c542", "#7a2eeb", "#ff5c8a"]


@tool(
    "persona_cards",
    "Présente tes PERSONNAGES un par un, empilés à l'écran : pour chacun une fenêtre avec son NOM et sa SPÉCIALITÉ, et "
    "il dit lui-même une courte phrase (« Charles, l'historien : … »). À utiliser dans le brief (étape famille) ou à "
    "« montre-moi tes personnages / qui sont tes personnages ». Ne les commente pas un par un : une phrase de conclusion.",
    {"type": "object", "properties": {}, "additionalProperties": False},
)
async def persona_cards(_: dict[str, Any]) -> dict[str, Any]:
    import asyncio

    from jarvis_core.socle.langue.lang import tr
    from jarvis_core.socle.util import ui_hook

    known = P.personas()
    rows = [("jarvis", "Jarvis", "l'original, conçu en français pour la maison : il pilote tout.",
             "the original, built in French for the house: he runs everything."),
            *[(k, known[k]["name"], fr, en) for k, fr, en in _CARDS if k in known],
            ("friday", "Friday", "le clone anglophone de Jarvis : même maison, même mémoire, en anglais.",
             "Jarvis's English-language clone: same house, same memory, in English.")]
    if ui_hook.emit is not None:
        ui_hook.emit({"t": "ui_cmd", "cmd": "open"})
    panels: list[dict[str, Any]] = []
    for i, (key, name, fr, en) in enumerate(rows):
        panels.append({"type": "text", "title": name, "subtitle": tr("personnage", "persona"), "text": tr(fr, en),
                       "zone": "L" if i % 2 == 0 else "R", "color": _COLORS[i % len(_COLORS)], "width": 440})
        ui_hook.show("display", title=tr("Mes personnages", "My personas"),
                     subtitle=tr(f"{len(panels)} sur {len(rows)}", f"{len(panels)} of {len(rows)}"), mode="replace",
                     panels=[dict(p) for p in panels])
        if ui_hook.say is not None:
            try:
                await ui_hook.say(f"{name} : {tr(fr, en)}")
            except Exception:  # noqa: BLE001
                await asyncio.sleep(2)
        await asyncio.sleep(0.6)
    return _text(tr(f"{len(rows)} personnages présentés (noms et spécialités) : conclus en UNE phrase, sans les redécrire.",
                    f"{len(rows)} personas presented (names and specialties): wrap up in ONE sentence, don't redescribe them."))

PERSONA_TOOLS = [persona, people, persona_cards, carnet]

__all__ = ["PERSONA_TOOLS"]
