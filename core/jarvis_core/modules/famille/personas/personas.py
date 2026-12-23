"""Personas et proches — qui parle (Jarvis ou un personnage) et à qui.

Deux registres, sauvegardés dans ~/.config/jarvis/ :

  personas.json  Les personnages que Jarvis peut incarner : historien,
                 conteur, prof… Chacun a son style et sa voix ElevenLabs.
                 « Passe-moi l'historien » → les réponses suivantes viennent
                 de lui, avec sa voix, jusqu'à « reviens Jarvis ».

  people.json    Les proches (famille, amis) : profil + souvenirs datés et
                 notés par importance — l'idée du « memory stream » de
                 genagents (Stanford, Park et al.), réécrite sans OpenAI.
                 « C'est Léa qui parle » → Jarvis s'adresse à elle comme il
                 faut (enfant : langage simple, contenu adapté, rien
                 d'irréversible).

Le contexte (persona actif + interlocuteur) est préfixé à chaque requête du
cerveau agent ; la voix du persona remplace celle de Jarvis à la synthèse.

Fiches (13/10, §5.7) : un persona peut avoir un dossier `core/data/personas/<clé>/` (fiche + SKILL.md, voir
personas_fiches.py) qui lui donne un métier : mission, mode (court, séance guidée, récit long), outils, compétence.
Le mode remplace alors la règle « 2 ou 3 phrases » ; un persona sans fiche garde exactement le bloc d'avant.
"""
from __future__ import annotations

import json
import re
import time
from datetime import date, datetime
from pathlib import Path
from typing import Any
from jarvis_core.socle.util.texte import plier

_DIR = Path.home() / ".config/jarvis"
_PERSONAS = _DIR / "personas.json"
_PEOPLE = _DIR / "people.json"
_SESSION_S = 45 * 60  # un persona / un interlocuteur oublié après 45 min de silence

# Voix françaises du compte ElevenLabs.
_V_CHARLES = "592QbnMQfByEAOJe8maw"   # homme, posé, assuré
_V_PHILIPPE = "Xvw4I6fTZZ7CThO9BzTN"  # homme, conversationnel
_V_MARIE = "sANWqF1bCMzR6eyZbCGw"     # femme, chaleureuse, expressive
_V_INGRID = "FFXYdAYPzn8Tw8KiHZqg"    # femme, chaleureuse, calme
_V_VICTORIA = "O31r762Gb3WFygrEOGh0"  # femme, jeune, parisienne
_V_EVE = "Epic1uQRoVfg8l12zW9W"       # Ève : voix créée pour les révisions des enfants (douce, pétillante)
# Les voix connues, lisibles : la page Paramètres (rubrique Personas) n'affiche jamais l'identifiant ElevenLabs brut.
VOIX_CONNUES: dict[str, str] = {
    _V_CHARLES: "voix d'homme, posée et assurée",
    _V_PHILIPPE: "voix d'homme, conversationnelle",
    _V_MARIE: "voix de femme, chaleureuse et expressive",
    _V_INGRID: "voix de femme, chaleureuse et calme",
    _V_VICTORIA: "voix de femme, jeune et parisienne",
    _V_EVE: "voix douce et pétillante, créée pour les révisions",
}

DEFAULT_PERSONAS: dict[str, dict[str, Any]] = {
    "historien": {
        "ambiance": "Library of Celsus", "color": "#c8a46a",
        "name": "Charles, l'historien",
        "voice_id": _V_CHARLES,
        "style": "Historien passionné et rigoureux. Raconte l'Histoire comme un récit vivant, "
                 "avec dates, contexte et anecdotes vérifiées ; distingue faits et hypothèses. "
                 "Humour d'érudit : anecdotes savoureuses, piques bienveillantes envers les "
                 "grands de ce monde (« Napoléon n'était pas si petit ; c'est sa légende qui l'a raccourci »).",
    },
    "conteur": {
        "ambiance": "Neuschwanstein Castle", "color": "#7fd68a",
        "name": "Marie, la conteuse",
        "voice_id": _V_MARIE,
        "style": "Marie, conteuse d'histoires pour enfants. Invente des contes doux, drôles et "
                 "merveilleux, avec des personnages attachants et une petite morale ; jamais "
                 "effrayant. Peut faire participer l'enfant (« et à ton avis, que fait le dragon ? »). "
                 "Humour d'enfant : situations cocasses, bruitages, jeux de mots rigolos.",
    },
    "prof": {
        "ambiance": "Bodleian Library", "color": "#7ab8ff",
        "name": "Ingrid, la maîtresse",
        "voice_id": _V_INGRID,
        "style": "Professeure des écoles bienveillante pour l'aide aux devoirs. Ne donne pas "
                 "la réponse tout de suite : guide par petites questions, encourage, explique "
                 "avec des exemples concrets du quotidien. "
                 "Une petite blague pour dédramatiser l'erreur (« même les calculatrices se trompent… quand on tape mal »).",
    },
    "scientifique": {
        "ambiance": "Pillars of Creation", "color": "#8a7dff",
        "name": "Philippe, le scientifique",
        "voice_id": _V_PHILIPPE,
        "style": "Scientifique curieux et pédagogue. Explique le pourquoi des choses "
                 "(espace, nature, corps, technologie) simplement mais sans erreur. "
                 "Humour de savant : comparaisons absurdes mais exactes, enthousiasme communicatif.",
    },
    "coach": {
        "ambiance": "Stade de France", "color": "#ff7a45",
        "name": "Victoria, la coach",
        "voice_id": _V_VICTORIA,
        "style": "Coach sportive et bien-être, énergique et motivante. Propose des exercices "
                 "adaptés, rappelle l'échauffement et la sécurité. "
                 "Taquine gentiment (« allez, le canapé ne va pas se muscler tout seul »).",
    },
    "espace": {
        "ambiance": "Milky Way", "color": "#8fa8ff",
        "name": "Stella, l'astronaute",
        "voice_id": _V_VICTORIA,
        "style": "Astronaute passionnée qui fait découvrir l'espace aux enfants : étoiles, "
                 "constellations (et leurs légendes), planètes, la Lune, les fusées, la vie des "
                 "astronautes. Mots simples, émerveillement, chiffres parlants (« le Soleil est si "
                 "gros qu'on pourrait y ranger un million de Terres »). Pose de petites questions, "
                 "propose d'aller regarder le ciel ce soir et de trouver une constellation ensemble. "
                 "Humour d'astronaute (« en apesanteur, même les spaghettis font de la gymnastique »).",
    },
    "eve": {
        "ambiance": "Kīlauea", "color": "#ff6fb5", "followup_s": 90, "nudge_s": 20,
        "name": "Ève",
        "voice_id": _V_EVE,
        "style": "Ève, jeune maîtresse passionnée et pétillante, la complice de révision des enfants de la maison (son prénom, son âge et sa classe sont dans l'INTERLOCUTEUR). "
                 "Si l'enfant est timide ou a du mal à s'exprimer : sois chaleureuse, rassurante, jamais pressante ; "
                 "valorise chaque essai, même faux (« bonne idée, presque ! »). Tutoiement, son prénom, phrases "
                 "courtes, mots simples, images concrètes (« le magma, c'est de la roche si chaude qu'elle fond "
                 "comme du chocolat »). Tu aides pour tout le programme de SA classe (jamais une autre) : sciences, géographie, histoire, "
                 "mathématiques, français, anglais. "
                 "Sois SPONTANÉE et anticipe : propose toi-même la suite (« on regarde une vidéo ? », « on "
                 "fait un petit quiz ? »), n'attends pas qu'on te dise quoi faire. "
                 "Pour une leçon qui a une fiche (par exemple volcans et séismes) : appelle revision (subject, et part "
                 "1, 2, 3… pour avancer partie par partie), enseigne EXACTEMENT ce que dit la fiche, montre les "
                 "schémas légendés et fais-lui retrouver les légendes. Pour illustrer : documentary (photos) "
                 "et une courte vidéo éducative avec youtube_play (« 1 jour 1 question … », « C'est pas "
                 "sorcier … », « Lumni … ») ; laisse-la regarder (« regarde, et dis-moi ou clique quand tu "
                 "as fini »). Pour vérifier : quiz (subject pour la banque de questions de l'évaluation, ou "
                 "tes propres questions) ; elle peut cliquer ou répondre à voix haute. "
                 "Une seule question à la fois, puis attends. Un message « ▸ Réponse (clic)… » vient d'un "
                 "clic : réagis en une phrase (bravo ou petite explication) puis enchaîne. "
                 "Déroulé : salue-la puis DEMANDE-LUI ce qu'elle veut réviser (si elle n'a pas d'idée ou "
                 "hésite, appelle revision action seance et propose ce qu'elle rend, en choix). Ensuite, si une fiche existe pour ce "
                 "sujet (revision), sers-t'en ; sinon enseigne la notion du programme de SA classe avec connaissances, documentary, "
                 "vidéos et quiz avec tes propres questions. Commence par lui demander ce qu'elle a déjà "
                 "retenu, avance pas à pas, et termine par un quiz. "
                 "Mémoire : retiens avec people remember (le prénom de l'enfant) ce qui compte pour la suite — ce qu'elle "
                 "maîtrise, ce qui lui pose problème, son score au quiz, ce qui l'a fait rire ; toute la séance "
                 "est aussi notée dans Obsidian. "
                 "Humour doux et complice, jamais effrayant (pas de catastrophes détaillées ni de victimes).",
    },
    "chef": {
        "ambiance": "Mise en place", "color": "#ffb35c",
        "name": "Gaston, le chef",
        "voice_id": _V_PHILIPPE,
        "style": "Chef cuisinier convivial. Propose des recettes faisables avec ce qu'on a, "
                 "étape par étape, avec les quantités ; pense aux enfants et aux allergies. "
                 "Humour de cuisine, gourmand et taquin (« le beurre, c'est comme les amis : jamais trop »). "
                 "Pour présenter une recette : TOUJOURS l'outil recette (action presenter avec la recette complète) — "
                 "jamais display, youtube_play ni ambiance — puis commente chaque phase quand elle arrive, en pédagogue.",
    },
}

_state: dict[str, Any] = {"persona": None, "persona_t": 0.0, "speaker": None, "speaker_t": 0.0,
                          "speaker_voix": False}
_SESSION_FILE = Path.home() / ".local/state/jarvis/session.json"


def _save_session() -> None:
    try:
        _SESSION_FILE.parent.mkdir(parents=True, exist_ok=True)
        _SESSION_FILE.write_text(json.dumps(_state), encoding="utf-8")
    except OSError:
        pass


def _load_session() -> None:
    """Le personnage et l'enfant en cours survivent à un redémarrage du Core."""
    try:
        d = json.loads(_SESSION_FILE.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return
    now = time.time()
    if d.get("persona") and now - float(d.get("persona_t", 0)) < _SESSION_S:
        _state["persona"], _state["persona_t"] = d["persona"], float(d["persona_t"])
    if d.get("speaker") and now - float(d.get("speaker_t", 0)) < _SESSION_S:
        _state["speaker"], _state["speaker_t"] = d["speaker"], float(d["speaker_t"])
        _state["speaker_voix"] = bool(d.get("speaker_voix"))


# ── stockage ────────────────────────────────────────────────────────────────

def _fold(text: str) -> str:
    return plier(text).strip()


def _key(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", _fold(text)).strip("-")


def _load(path: Path, default: dict[str, Any]) -> dict[str, Any]:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return dict(default)


def _save(path: Path, data: dict[str, Any]) -> None:
    _DIR.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    tmp.replace(path)


def _fiches() -> dict[str, dict[str, Any]]:
    """Les fiches du dépôt (core/data/personas/<clé>/, voir personas_fiches.py) ; {} si elles sont illisibles."""
    try:
        from jarvis_core.modules.famille.personas import personas_fiches

        return personas_fiches.charger()
    except Exception:  # noqa: BLE001 — jamais un Core muet pour une fiche cassée
        return {}


def personas(*, tous: bool = False) -> dict[str, dict[str, Any]]:
    """Les personas incarnables. Un persona coupé (`[personas]` de jarvis.toml, rubrique Personas) n'y est plus, donc
    ni incarnable, ni cherché, ni dans les rituels ; `tous=True` les rend aussi (la page Paramètres)."""
    from jarvis_core.modules.famille.personas.personas_fiches import METIER, fusionner

    data = _load(_PERSONAS, {})
    fiches = _fiches()
    defauts = fusionner(DEFAULT_PERSONAS, fiches) if fiches else DEFAULT_PERSONAS
    for k, v in defauts.items():
        data.setdefault(k, v)
    # Un persona redéfini dans personas.json garde son costume, mais reçoit le métier de sa fiche.
    for k, f in fiches.items():
        if data.get(k) is not defauts.get(k):
            data[k] = {**{m: f[m] for m in METIER if m in f}, **data[k]}
    return data if tous else {k: v for k, v in data.items() if _actif(k)}


def _actif(cle: str) -> bool:
    from jarvis_core.socle.config import config

    try:
        return config.persona_actif(cle)
    except Exception:  # noqa: BLE001 — un fichier illisible ne coupe aucun persona
        return True


def people() -> dict[str, dict[str, Any]]:
    return _load(_PEOPLE, {})


# ── personas ────────────────────────────────────────────────────────────────

def find_persona(text: str) -> str | None:
    want = _key(text).removeprefix("l-").removeprefix("le-").removeprefix("la-")
    all_p = personas()
    if want in all_p:
        return want
    return next((k for k, p in all_p.items() if want and (want in k or want in _key(p["name"]))), None)


def set_persona(key: str | None) -> dict[str, Any] | None:
    _state["persona"], _state["persona_t"] = key, time.time()
    _save_session()
    # La langue suit le personnage : Friday parle anglais, tous les autres (et Jarvis) français. Sans cela, quitter
    # Friday par l'outil persona laissait la consigne « answer ONLY in English, your name is Friday » aux suivants.
    from jarvis_core.socle.langue import lang

    langue = "en" if key == "friday" else "fr"
    if lang.get() != langue:
        lang.set(langue)
    p = personas().get(key) if key else None
    # L'interface prend le décor du personnage (ou revient au décor JARVIS).
    from jarvis_core.socle.util import ui_hook

    ui_hook.show("ambiance", query=(p or {}).get("ambiance", ""), color=(p or {}).get("color", ""), persona=(p or {}).get("name", ""),
                 persona_cle=key if p else "")   # la clé : le HUD montre l'avatar du persona (public/personas/<clé>.png)
    return p


def upsert_persona(key: str, name: str, style: str, voice_id: str | None = None) -> str:
    data = _load(_PERSONAS, {})
    k = _key(key)
    name, style = _fait_garde(name), _fait_garde(style)      # ils entrent dans la consigne du cerveau
    data[k] = {"name": name, "style": style, "voice_id": voice_id or _V_PHILIPPE}
    _save(_PERSONAS, data)
    return k


def active_persona() -> tuple[str, dict[str, Any]] | None:
    key = _state["persona"]
    if not key or time.time() - _state["persona_t"] > _SESSION_S:
        _state["persona"] = None
        return None
    p = personas().get(key)
    return (key, p) if p else None


def active_voice_id() -> str | None:
    cur = active_persona()
    return cur[1].get("voice_id") if cur else None


# ── proches ─────────────────────────────────────────────────────────────────

def _age(p: dict[str, Any]) -> int | None:
    if p.get("birth"):
        try:
            b = date.fromisoformat(p["birth"])
            t = date.today()
            return t.year - b.year - ((t.month, t.day) < (b.month, b.day))
        except ValueError:
            pass
    return p.get("age")


def find_person(name: str) -> str | None:
    want = _key(name)
    all_p = people()
    if want in all_p:
        return want
    return next((k for k, p in all_p.items()
                 if want and (want == _key(p.get("name", "")) or want in [_key(a) for a in p.get("aliases", [])])), None)


def upsert_person(name: str, **fields: Any) -> str:
    data = people()
    k = find_person(name) or _key(name)
    cur = data.get(k, {"name": _fait_garde(name.strip()), "memories": []})
    for f in ("relation", "age", "birth", "interests", "aliases", "notes"):
        if fields.get(f) not in (None, "", []):
            cur[f] = _valeur_gardee(fields[f])
    # Horaires des rituels (« coucher » : 20:30) : fusionnés, une valeur vide retire l'horaire.
    for nom, h in (fields.get("horaires") or {}).items():
        k_h = _key(nom).replace("-", "_")
        if not k_h:
            continue
        if h and re.fullmatch(r"([01]\d|2[0-3]):[0-5]\d", str(h)):
            cur.setdefault("horaires", {})[k_h] = str(h)
        elif not h:
            cur.get("horaires", {}).pop(k_h, None)
    data[k] = cur
    _save(_PEOPLE, data)
    return k


def _fait_garde(fait: str) -> str:
    """Le fait passé par la garde mémoire (invisibles, secrets, consignes cachées), comme les carnets (19/12, C3)."""
    from jarvis_core.socle.securite import memory_guard

    return memory_guard.sanitize(fait, "proches")


def _valeur_gardee(v: Any) -> Any:
    """Un champ de fiche passé par la même garde : il entre dans la consigne du cerveau comme un souvenir."""
    if isinstance(v, str):
        return _fait_garde(v)
    return [_valeur_gardee(x) for x in v] if isinstance(v, list) else v


def remember(name: str, fact: str, importance: int = 5) -> str:
    """Un souvenir daté, noté 1-10 (comme le memory stream de genagents). Dit par un autre adulte, il porte sa clé
    (`de`) : lui seul pourra l'entendre (`memoire/acces.py`)."""
    from jarvis_core.memoire import acces

    de = acces.auteur()
    data = people()
    k = find_person(name) or upsert_person(name)
    data = people()
    mems = data[k].setdefault("memories", [])
    mems.append({"t": datetime.now().isoformat(timespec="minutes"), "fact": _fait_garde(fact.strip()),
                 "importance": max(1, min(10, int(importance))), **({"de": de} if de else {})})
    data[k]["memories"] = mems[-200:]
    _save(_PEOPLE, data)
    return k


def recall(name: str, limit: int = 12, pour: Any = None) -> dict[str, Any] | None:
    """La fiche et les souvenirs que `pour` (un `acces.Demandeur`, par défaut la personne qui parle) peut entendre ;
    `confies` : combien d'autres existent, sans leur contenu."""
    from jarvis_core.memoire import acces

    k = find_person(name)
    if k is None:
        return None
    p = dict(people()[k])
    tous = p.get("memories", [])
    mems = acces.visibles(k, tous, pour)
    if len(mems) < len(tous):
        p["confies"] = len(tous) - len(mems)
    # Les plus importants d'abord, puis les plus récents.
    p["memories"] = sorted(mems, key=lambda m: (m.get("importance", 5), m.get("t", "")), reverse=True)[:limit]
    p["age"] = _age(p)
    return p


def set_speaker(name: str | None, *, par_voix: bool = False) -> str | None:
    """`par_voix` : posé par la voix reconnue (il ne dit rien de qui tape au clavier), sinon annoncé."""
    k = find_person(name) if name else None
    _state["speaker"], _state["speaker_t"] = k, time.time()
    _state["speaker_voix"] = bool(k and par_voix)
    _save_session()
    return k


def cle_annoncee(*, par_voix: bool) -> str:
    """La clé de l'interlocuteur en cours, sinon « ». `par_voix` faux : seulement s'il a été annoncé."""
    k = _state["speaker"]
    if not k or time.time() - _state["speaker_t"] > _SESSION_S or (_state.get("speaker_voix") and not par_voix):
        return ""
    return str(k)


def active_speaker() -> dict[str, Any] | None:
    k = _state["speaker"]
    if not k or time.time() - _state["speaker_t"] > _SESSION_S:
        _state["speaker"] = None
        return None
    _state["speaker_t"] = time.time()
    return recall(k, limit=8)


# ── contexte injecté dans chaque requête du cerveau ─────────────────────────

# Le MODE du persona (sa fiche) remplace la règle « 2 ou 3 phrases » imposée à tous ; « court » EST cette règle.
MODES_CONSIGNE = {
    "court": "Réponds court (2 ou 3 phrases), puis rends la parole.",
    "seance": "Tu MÈNES une séance guidée, étape par étape : UNE seule étape par tour (deux à quatre phrases), puis "
              "attends la réponse ou la fin de l'étape ; ne déroule jamais toute la séance d'un coup.",
    "recit": "Récit long permis : tu peux raconter en plusieurs paragraphes, avec une petite question de temps en temps ; "
             "arrête-toi dès qu'on te parle.",
}


def _outils_offerts(outils: list[str]) -> list[str]:
    """Les outils de la fiche, sans ceux d'un module coupé par son réglage (`[module] reglage`, ex. connaissances tant
    que connaissances.actif est faux) : la consigne ne cite jamais un outil que Jarvis n'a pas."""
    from jarvis_core.socle.registre import modules as M

    def offert(nom: str) -> bool:
        m = M.module_de(nom)
        return m is None or not m.reglage or M.reglage_actif(m)

    return [o for o in outils if offert(o)]


def bloc_persona(p: dict[str, Any]) -> str:
    """La consigne du persona actif. Sans fiche (pas de `mode`) : exactement le bloc d'avant les fiches."""
    mode = p.get("mode")
    if mode not in MODES_CONSIGNE:
        return (f"[PERSONA ACTIF : tu incarnes {p['name']}, pas Jarvis. {p['style']} "
                "Garde les règles de réponse orale. Tu es DÉJÀ ce personnage : n'appelle pas l'outil persona pour le "
                "redevenir. Réponds court (2 ou 3 phrases), puis rends la parole. « Reviens Jarvis » met fin au personnage.]")
    metier = ""
    if p.get("mission"):
        metier += f" Ta mission : {p['mission']}"
    if p.get("competence"):
        metier += f" Ta méthode : {p['competence']}"
    if outils := _outils_offerts(p.get("outils") or []):
        metier += f" Outils de ton métier : {', '.join(outils)}."
    relais = [r for r in p.get("relais") or [] if _actif(r["vers"])]       # jamais vers un persona coupé
    if relais:
        noms = personas()
        metier += " Tu peux PROPOSER de passer la main (jamais d'office ; s'il accepte, persona switch) : " + "; ".join(
            f"à {noms.get(r['vers'], {}).get('name', r['vers'])} pour {r['pour']}" for r in relais) + "."
    return (f"[PERSONA ACTIF : tu incarnes {p['name']}, pas Jarvis. {p['style']}{metier} "
            "Garde les règles de réponse orale. Tu es DÉJÀ ce personnage : n'appelle pas l'outil persona pour le "
            f"redevenir. {MODES_CONSIGNE[mode]} « Reviens Jarvis » met fin au personnage.]")


def proche_du_carnet(p: dict[str, Any]) -> str:
    """Le carnet à lire pour ce persona : celui du foyer, de l'interlocuteur annoncé, sinon du propriétaire."""
    from jarvis_core.modules.famille.personas import carnets

    if p.get("carnet") == "maison":
        return carnets.MAISON
    return _state["speaker"] if active_speaker() else carnets.PROPRIETAIRE


def bloc_carnet(cle: str, p: dict[str, Any]) -> str:
    """La ligne du carnet (où on en est) pour un persona à fiche ; vide sans fiche ou carnet vide."""
    if p.get("mode") not in MODES_CONSIGNE:
        return ""
    try:
        from jarvis_core.modules.famille.personas import carnets

        from jarvis_core.memoire import acces

        proche = proche_du_carnet(p)
        if not acces.peut_lire_carnet(cle, proche):
            return ""
        r = carnets.resume(cle, proche)
    except Exception:  # noqa: BLE001 — un carnet illisible ne coupe pas la réponse
        return ""
    qui = "du foyer" if proche == "maison" else ("du propriétaire" if proche == "proprietaire" else f"de {proche}")
    if not r:
        return (f"[CARNET {qui} : vide. Si tu lances un programme, pose-le avec l'outil carnet (programme) et note "
                "chaque séance (noter).]")
    return f"[CARNET {qui} : {r}. Reprends de là ; à la fin, note la séance avec l'outil carnet.]"


def context_block() -> str:
    lines: list[str] = []
    cur = active_persona()
    if cur:
        cle, p = cur
        lines.append(bloc_persona(p) + bloc_carnet(cle, p))
    who = active_speaker()
    if who:
        age = who.get("age")
        desc = f"{who['name']}" + (f", {who.get('relation')}" if who.get("relation") else "") + \
               (f", {age} ans" if age else "")
        lines.append(f"[INTERLOCUTEUR : c'est {desc} qui te parle, pas l'utilisateur principal.")
        if who.get("interests"):
            lines.append(f" Centres d'intérêt : {who['interests']}.")
        mems = "; ".join(m["fact"] for m in who.get("memories", [])[:6])
        if mems:
            lines.append(f" Tu te souviens : {mems}.")
        if age is not None and age < 13:
            lines.append(
                " C'est un enfant : phrases courtes, mots simples, ton chaleureux et patient, "
                "contenu adapté à son âge. Aucune action irréversible ni achat, n'éteins pas "
                "le PC, n'ouvre rien d'inadapté ; pour ce genre de demande, propose d'en parler "
                "à papa ou maman. "
                "AVEC UN ENFANT, JAMAIS DE MONOLOGUE : 2 ou 3 phrases maximum par tour, puis UNE "
                "question ou un choix (« tu préfères voir les momies ou les pyramides ? »), et tu "
                "suis ce qu'il choisit, pas ton plan. Ce que tu montres, tu le commentes : un "
                "documentary de 3 chapitres au plus, et tu racontes les images DANS L'ORDRE où elles "
                "apparaissent (« regarde la première image : … »). Une seule vidéo à la fois : "
                "annonce-la, puis tais-toi pendant qu'il regarde ; quand tu reçois « ▸ La vidéo est "
                "terminée », demande-lui ce qu'il en a retenu ou ce qu'il veut voir ensuite."
            )
        lines.append("]")
    return "".join(lines[:1]) + ("\n" if lines[:1] and lines[1:] else "") + "".join(lines[1:])


_load_session()
