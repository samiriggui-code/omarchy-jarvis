"""Fiches des personas (13/10, §5.7) : chargement, fusion, mode appliqué, personas sans fiche inchangés.

Sans appel à Claude, sans rien écrire dans ~/.config/jarvis/ (lu seulement), sans interface.

    cd core && .venv/bin/python -m jarvis_core._smoke_personas_fiches
"""
from __future__ import annotations

import copy
import json
import logging
import tempfile
from pathlib import Path

FAILS: list[str] = []


def check(label: str, ok: bool, detail: str = "") -> None:
    print(("  OK  " if ok else "  ÉCHEC ") + label + (f" ({detail})" if detail and not ok else ""))
    if not ok:
        FAILS.append(label)


def ancien_bloc(p: dict) -> str:
    """Le bloc du persona actif tel qu'il était avant les fiches (copie littérale de l'ancien context_block)."""
    return (f"[PERSONA ACTIF : tu incarnes {p['name']}, pas Jarvis. {p['style']} "
            "Garde les règles de réponse orale. Tu es DÉJÀ ce personnage : n'appelle pas l'outil persona pour le "
            "redevenir. Réponds court (2 ou 3 phrases), puis rends la parole. « Reviens Jarvis » met fin au personnage.]")


def activer(P, cle: str | None) -> None:
    import time

    P._state.update(persona=cle, persona_t=time.time(), speaker=None, speaker_t=0.0)


def main() -> int:
    logging.disable(logging.CRITICAL)
    from jarvis_core.modules.famille.personas import personas as P
    from jarvis_core.modules.famille.personas import personas_fiches as F

    defauts_avant = copy.deepcopy(P.DEFAULT_PERSONAS)

    print("1. Les fiches du dépôt")
    fiches = F.charger()
    check("les huit personas de personas.py ont leur fiche (plus ceux créés par samir)", set(P.DEFAULT_PERSONAS) <= set(fiches), str(sorted(fiches)))
    check("modes : coach, chef et Ève en séance, Ingrid en court",
          [fiches[k]["mode"] for k in ("coach", "chef", "eve", "prof")] == ["seance", "seance", "seance", "court"])
    check("voix = les id ElevenLabs de personas.py",
          (fiches["coach"]["voice_id"], fiches["chef"]["voice_id"], fiches["eve"]["voice_id"], fiches["prof"]["voice_id"])
          == (P._V_VICTORIA, P._V_PHILIPPE, P._V_EVE, P._V_INGRID))
    # Les personas d'origine (personas.py) ; ceux que samir a créés (personas.json : Hugo, Friday, kabyle) ont aussi
    # une fiche depuis le 17/11, leur voix et leur nom sont alors ceux de leur fiche.
    origine = [k for k in fiches if k in P.DEFAULT_PERSONAS]
    check("toutes les fiches d'origine : la voix et le nom de personas.py", all(
        fiches[k]["voice_id"] == P.DEFAULT_PERSONAS[k]["voice_id"] and fiches[k]["name"] == P.DEFAULT_PERSONAS[k]["name"]
        for k in origine), str([k for k in origine if fiches[k]["voice_id"] != P.DEFAULT_PERSONAS[k]["voice_id"]]))
    check("modes : la conteuse, l'historien et l'astronaute en récit, le scientifique en court",
          [fiches[k]["mode"] for k in ("conteur", "historien", "espace", "scientifique")] == ["recit", "recit", "recit", "court"])
    check("costume = le décor et la couleur d'avant", all(fiches[k]["ambiance"] == P.DEFAULT_PERSONAS[k]["ambiance"]
                                                         and fiches[k]["color"] == P.DEFAULT_PERSONAS[k]["color"] for k in origine))
    check("chaque fiche a sa compétence (SKILL.md, section L'essentiel), compacte",
          all(0 < len(f["competence"]) <= 1500 for f in fiches.values()), str({k: len(f["competence"]) for k, f in fiches.items()}))
    check("la compétence est la version compacte, pas la méthode détaillée",
          "Méthode détaillée" not in fiches["coach"]["competence"] and "seance" in fiches["coach"]["competence"])
    check("Victoria : jamais de conseil médical, médecin si douleur",
          "Jamais de conseil médical" in fiches["coach"]["competence"] and "va voir un médecin" in fiches["coach"]["competence"])
    check("Victoria : séance, échauffement, 4 semaines, fatigue", all(m in fiches["coach"]["competence"] for m in
                                                                       ("seance", "échauffement", "4 semaines", "Fatigue")))
    check("Gaston : recette et minuteur dans ses outils", {"recette", "minuteur"} <= set(fiches["chef"]["outils"]))
    check("Victoria : l'outil seance dans ses outils", "seance" in fiches["coach"]["outils"])
    check("rituels et mesure renseignés", all(f["rituels"] and f["mesure"] for f in fiches.values()))
    check("Marie : saga suivie dans le carnet, décor, lumière à la demande, jamais effrayant",
          {"ambiance", "house_command", "people", "carnet"} <= set(fiches["conteur"]["outils"])
          and all(m in fiches["conteur"]["competence"] for m in ("saga", "carnet", "Jamais effrayant")))
    check("Charles : documentary et frise (display timeline), sources, faits et hypothèses",
          {"documentary", "display"} <= set(fiches["historien"]["outils"])
          and all(m in fiches["historien"]["competence"] for m in ("timeline", "sources", "suppose")))
    check("Philippe : expériences avec matériel et sécurité, minuteur",
          {"display", "minuteur"} <= set(fiches["scientifique"]["outils"])
          and all(m in fiches["scientifique"]["competence"] for m in ("expérience", "matériel", "sécurité")))
    check("Stella : documentary, météo du soir, rappel, sans positions inventées",
          {"documentary", "weather", "remind"} <= set(fiches["espace"]["outils"]) and "weather" in fiches["espace"]["competence"])
    a_venir = {k: (F.DOSSIER / k / "SKILL.md").read_text(encoding="utf-8") for k in ("conteur", "historien", "scientifique", "espace")}
    check("conteuse, historien, scientifique, astronaute : une section « À venir » hors de L'essentiel",
          all("## À venir" in t for t in a_venir.values())
          and not any("À venir" in fiches[k]["competence"] for k in a_venir))
    check("carte du ciel et lumière automatique notées à venir (pas d'outil inventé)",
          "carte du ciel" in a_venir["espace"].split("## À venir")[1]
          and "lumière tamisée" in a_venir["conteur"].split("## À venir")[1])
    from jarvis_core.brain import omarchy_tools as O

    from jarvis_core.socle.registre import modules as M

    # Un outil d'un module coupé par son réglage (connaissances) existe aussi : la consigne ne le cite pas tant qu'il l'est.
    noms = {t.name for t in O.TOOLS} | {o.nom for m in M.modules() if m.reglage for o in m.outils}
    check("chaque outil cité par une fiche existe", all(o in noms for f in fiches.values() for o in f["outils"]),
          str(sorted({o for f in fiches.values() for o in f["outils"]} - noms)))

    print("2. Fiches invalides ignorées, YAML lu")
    with tempfile.TemporaryDirectory() as d:
        racine = Path(d)
        for cle, fiche in {"bon": {"costume": {"nom": "Bon"}, "mission": "m", "mode": "recit"},
                           "mode-faux": {"costume": {"nom": "X"}, "mission": "m", "mode": "bavard"},
                           "sans-mission": {"costume": {"nom": "X"}, "mode": "court"},
                           "cle-fausse": {"cle": "autre", "costume": {"nom": "X"}, "mission": "m", "mode": "court"}}.items():
            (racine / cle).mkdir()
            (racine / cle / "fiche.json").write_text(json.dumps(fiche), encoding="utf-8")
        (racine / "casse").mkdir()
        (racine / "casse" / "fiche.json").write_text("{pas du json", encoding="utf-8")
        (racine / "yaml").mkdir()
        (racine / "yaml" / "fiche.yaml").write_text("costume: {nom: Lu en YAML}\nmission: m\nmode: court\n", encoding="utf-8")
        (racine / "bon" / "SKILL.md").write_text("# Titre\n\n## L'essentiel\n- **Un** point.\n- Deux.\n\n## Détail\nlong\n",
                                                 encoding="utf-8")
        essai = F.charger(racine)
        check("seules les fiches valides sont gardées", sorted(essai) == ["bon", "yaml"], str(sorted(essai)))
        check("essentiel : puces jointes, sans gras, sans le détail", essai["bon"]["competence"] == "Un point. Deux.",
              essai["bon"]["competence"])
        check("fiche YAML lue", essai.get("yaml", {}).get("name") == "Lu en YAML")
        cree = F.fusionner(P.DEFAULT_PERSONAS, essai)
        check("une fiche sans persona en crée un (style = sa mission)", cree["bon"]["style"] == "m" and cree["bon"]["name"] == "Bon")
        check("mode récit : récit long permis, pas « 2 ou 3 phrases »",
              "Récit long permis" in P.bloc_persona(cree["bon"]) and "2 ou 3 phrases" not in P.bloc_persona(cree["bon"]))
    F._cache["cle"] = None

    print("3. Fusion avec DEFAULT_PERSONAS")
    tous = P.personas()
    check("DEFAULT_PERSONAS n'est pas modifié", P.DEFAULT_PERSONAS == defauts_avant)
    check("tous les personas de personas.py ont leur fiche", not [k for k in P.DEFAULT_PERSONAS if k not in fiches])
    # Un persona sans fiche (créé par l'outil persona, ou ancien) doit rester tel quel : on en simule un.
    nu = {"name": "Albert, le sans-fiche", "style": "Un costume, pas de métier.", "voice_id": "v", "ambiance": "Moon"}
    base = dict(P.DEFAULT_PERSONAS, nu=nu)
    fusion = F.fusionner(base, fiches)
    check("persona sans fiche : aucun champ de métier ajouté", not (set(fusion["nu"]) & set(F.METIER)))
    check("persona sans fiche : le même objet qu'avant", fusion["nu"] is nu)
    locaux = P._load(P._PERSONAS, {})       # personas redéfinis dans ~/.config/jarvis/personas.json (lu seulement)
    for k in fiches:
        style = (locaux.get(k) or P.DEFAULT_PERSONAS[k])["style"]
        check(f"{k} : style d'avant gardé{' (redéfini localement)' if k in locaux else ''}, métier ajouté",
              tous[k]["style"] == style and tous[k]["mode"] == fiches[k]["mode"] and tous[k]["mission"])
    check("Ève garde son rythme (followup_s, nudge_s)", tous["eve"].get("followup_s") == 90 and tous["eve"].get("nudge_s") == 20)
    check("voix active d'un persona à fiche inchangée", tous["coach"]["voice_id"] == P.DEFAULT_PERSONAS["coach"]["voice_id"])
    # Un persona redéfini dans personas.json garde son costume, mais reçoit le métier de sa fiche.
    garde = P._load
    P._load = lambda path, default: ({"coach": {"name": "Coach maison", "style": "à ma façon", "voice_id": "v"}}
                                     if path == P._PERSONAS else garde(path, default))
    try:
        perso = P.personas()["coach"]
        check("persona redéfini : son costume, le métier de la fiche", perso["name"] == "Coach maison" and perso["voice_id"] == "v"
              and perso["mode"] == "seance" and perso["style"] == "à ma façon")
    finally:
        P._load = garde

    print("4. Le bloc de contexte applique le mode")
    check("persona sans fiche (pas de mode) : bloc identique à celui d'avant", P.bloc_persona(nu) == ancien_bloc(nu))
    garde_p = P.personas
    P.personas = lambda: fusion
    try:
        activer(P, "nu")
        check("persona sans fiche actif : context_block identique à celui d'avant", P.context_block() == ancien_bloc(nu))
    finally:
        P.personas = garde_p
    for k in ("conteur", "historien", "espace"):
        activer(P, k)
        bloc = P.context_block()
        check(f"{k} : récit long permis, pas « 2 ou 3 phrases »", "Récit long permis" in bloc and "2 ou 3 phrases" not in bloc
              and len(bloc) < 2500, str(len(bloc)))
    activer(P, "scientifique")
    bloc = P.context_block()
    check("scientifique (mode court) : la règle d'avant, plus son métier",
          "Réponds court (2 ou 3 phrases), puis rends la parole." in bloc and "Outils de ton métier : display" in bloc)
    activer(P, "coach")
    bloc = P.context_block()
    check("coach : la séance guidée remplace « 2 ou 3 phrases »", "UNE seule étape par tour" in bloc and "2 ou 3 phrases" not in bloc)
    check("coach : mission, méthode et outils dans le bloc", tous["coach"]["mission"] in bloc and "Ta méthode :" in bloc
          and "Outils de ton métier : seance" in bloc)
    bp = P.bloc_persona(tous["coach"])
    check("coach : le début et la fin du bloc d'avant gardés", bp.startswith("[PERSONA ACTIF : tu incarnes Victoria, la coach, pas Jarvis.")
          and bp.endswith("« Reviens Jarvis » met fin au personnage.]") and bloc.startswith(bp))
    check("coach : la ligne du carnet suit le bloc (persona à fiche)", "[CARNET " in bloc[len(bp):])
    check("coach : bloc compact (moins de 2 500 caractères)", len(bloc) < 2500, str(len(bloc)))
    activer(P, "prof")
    bloc = P.context_block()
    check("Ingrid (mode court) : la règle d'avant, plus son métier", "Réponds court (2 ou 3 phrases), puis rends la parole." in bloc
          and "Ta mission :" in bloc)
    activer(P, "chef")
    check("Gaston : séance guidée, recette et minuteur", "UNE seule étape par tour" in P.context_block() and "minuteur" in P.context_block())
    activer(P, None)
    check("sans persona : pas de bloc persona", "PERSONA ACTIF" not in P.context_block())

    print("5. Aucune donnée personnelle dans les fiches")
    texte = " ".join(f.read_text(encoding="utf-8").lower() for f in F.DOSSIER.glob("*/*") if f.is_file() and f.suffix in (".json", ".md", ".yaml"))
    proches = P.people()                      # lu seulement ; les noms ne sont jamais affichés
    noms_proches = {str(v.get("name") or "").strip().lower() for v in proches.values()} - {""}
    check("aucun prénom de proche dans core/data/personas", not any(n in texte for n in noms_proches if len(n) > 2),
          f"{sum(1 for n in noms_proches if len(n) > 2 and n in texte)} prénom(s) trouvé(s)")
    check("aucune classe (CP… CM2) dans les fiches", not any(c in texte for c in (" cp ", " ce1", " ce2", " cm1", " cm2")))

    print(f"\n{'ÉCHECS : ' + ', '.join(FAILS) if FAILS else 'Tout est bon.'}")
    return 1 if FAILS else 0


if __name__ == "__main__":
    raise SystemExit(main())
