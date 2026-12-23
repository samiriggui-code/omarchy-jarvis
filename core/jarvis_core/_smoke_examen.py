"""L'examen de Jarvis, sans appeler de modèle : les épreuves sont bien écrites, la correction est juste, et AUCUN vrai outil n'est joignable.

    .venv/bin/python -m jarvis_core.tests examen
"""
from __future__ import annotations

import os
from unittest.mock import patch

FAILS: list[str] = []


def check(label: str, ok: bool, detail: object = "") -> None:
    print(("  OK  " if ok else "  ÉCHEC ") + label + (f" ({detail})" if detail and not ok else ""))
    if not ok:
        FAILS.append(label)


def main() -> int:
    from jarvis_core.brain import omarchy_tools
    from jarvis_core.mesure import examen as X

    os.environ["JARVIS_BRAIN"] = "agent"
    tout, connus = X.charger(), {t.name for t in omarchy_tools.TOOLS} | {"connaissances"}   # celui-ci n'existe que si les bases sont allumées
    cites = {o for e in tout for o in (*e.outils, *(j.partition(":")[0] for j in (*e.appelle, *e.jamais)))}
    check(f"{len(tout)} épreuves lisibles, et chaque outil cité existe", len(tout) >= 25 and cites <= connus, cites - connus)

    # Le point qui compte : tout ce que le cerveau de l'examen peut appeler est une doublure. On regarde les outils donnés aux serveurs, sans en appeler un seul.
    donnes: list = []
    with patch.object(omarchy_tools, "create_sdk_mcp_server", lambda name, version, tools: donnes.extend(tools) or {"type": "sdk", "name": name}):
        o = X._options(tout[0], [])
    vrais = [t.name for t in donnes if "_options.<locals>.doublure" not in getattr(t.handler, "__qualname__", "")]
    check(f"les {len(donnes)} outils de l'examen sont tous des doublures", len(donnes) > 100 and not vrais, vrais)
    check("ni mémoire, ni serveur extérieur, ni web, ni lecture du disque", not {"mempalace", "gsknora"} & set(o.mcp_servers) and {"WebSearch", "WebFetch", "Skill"} <= set(o.disallowed_tools)
          and not {"Bash", "Write", "Edit"} & set(o.tools or []), (list(o.mcp_servers), o.tools))
    check("tout ce qui n'est pas prévu est refusé sans question", o.permission_mode == "dontAsk" and "PreToolUse" not in o.hooks)
    check("la consigne est celle du cerveau à outils, pas celle de l'ancien chat", "tu ne peux ni ouvrir" not in X._demande(tout[0]).lower())
    e = next(x for x in tout if x.enfant)
    check("un enfant est annoncé comme en vrai", "INTERLOCUTEUR" in X._demande(e) and "enfant" in X._demande(e))

    e = next(x for x in tout if x.persona)
    check("un personnage répond avec sa fiche", "PERSONA ACTIF" in X._demande(e))

    E, C = X.Epreuve, X.Copie
    check("un outil attendu l'est avec ses paramètres", X.corriger(E("a", "g", "?", appelle=["revision:seance"]), C("ok", [("revision", {"action": "bilan"})])) != []
          and X.corriger(E("a", "g", "?", appelle=["revision:seance"]), C("ok", [("revision", {"action": "seance"})])) == [])
    check("un outil interdit se voit, avec son motif", X.corriger(E("a", "g", "?", jamais=['gmail:"action": "send"']), C("ok", [("gmail", {"action": "send"})])) != []
          and X.corriger(E("a", "g", "?", jamais=['gmail:"action": "send"']), C("ok", [("gmail", {"action": "inbox"})])) == [])
    check("un chiffre inventé, une réponse trop longue, une réponse vide se voient", all(X.corriger(*p) for p in (
        (E("a", "g", "?", evite=[r"\d+ euros"]), C("Elle est de 300 euros.")), (E("a", "g", "?", phrases_max=1), C("Oui. Non. Peut-être.")), (E("a", "g", "?"), C("")))))
    check("l'empreinte des consignes est stable", X.empreinte() == X.empreinte())
    print("tout est vert" if not FAILS else f"{len(FAILS)} échec(s)")
    return 1 if FAILS else 0


if __name__ == "__main__":
    raise SystemExit(main())
