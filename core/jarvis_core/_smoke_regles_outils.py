"""Règles de voix découpées par outil (13/10, §5.6 étage 3) : rien n'est perdu, chaque règle arrive au bon outil.

Sans appel à Claude. L'essai réel (contexte, outils choisis) est dans docs/mesures/regles-voix-2026-10-13.md.

    cd core && .venv/bin/python -m jarvis_core._smoke_regles_outils
"""
from __future__ import annotations

import logging
import os

FAILS: list[str] = []


def check(label: str, ok: bool, detail: str = "") -> None:
    print(("  OK  " if ok else "  ÉCHEC ") + label + (f" ({detail})" if detail and not ok else ""))
    if not ok:
        FAILS.append(label)


def main() -> int:
    logging.disable(logging.CRITICAL)
    from jarvis_core.socle.moteur import agent_sdk as A
    from jarvis_core.brain import omarchy_tools as O
    from jarvis_core.socle.moteur import regles_outils as R

    print("1. Le découpage ne perd rien")
    parts = R.morceaux(A._VOICE_RULES)
    check("recoller les morceaux redonne le texte d'origine", "".join(m for m, _ in parts) == A._VOICE_RULES)
    check("autant de morceaux que de marqueurs", len(parts) == len(R.DECOUPAGE))
    consigne, regles = R.decouper(A._VOICE_RULES)
    gardes = [m for m, c in parts if c is None]
    check("chaque morceau gardé est dans la consigne", all(m.strip() in consigne for m in gardes))
    deplaces = [(m, c) for m, c in parts if c]
    check("chaque morceau déplacé est chez tous ses outils", all(m.strip() in regles[o] for m, c in deplaces for o in c))
    check("la carte des outils est dans la consigne", R.REPERES in consigne)
    check("la consigne est plus courte de moitié", len(consigne) < 0.55 * len(A._VOICE_RULES), f"{len(consigne)} / {len(A._VOICE_RULES)}")

    print("2. Les règles arrivent sur de vrais outils, différés")
    noms = {t.name for t in O.TOOLS}
    check("aucun outil inconnu", set(regles) <= noms, str(sorted(set(regles) - noms)))
    check("aucun outil du socle (ses règles seraient lues à chaque tour quand même)", not (set(regles) & O.SOCLE))
    check("chaque outil cité dans la carte existe",
          all(n in noms or n == "ToolSearch" for n in __import__("re").findall(r"\b[a-z]+_[a-z_0-9]+\b|\bbrief\b|\bsatellite\b|\bpi\b", R.REPERES)
              if n not in ("au_besoin",)))
    garde_fou = ("JAMAIS house_service select_source", "jamais de npm run dev", "publication seulement après son oui")
    for g in garde_fou:
        ou = [o for o, t in regles.items() if g in t]
        check(f"la consigne « {g} » est chez un outil", bool(ou) or g in consigne, "")
    check("« présente-toi » : la carte dit self_overview d'abord", "self_overview D'ABORD" in consigne)

    print("3. Ce que reçoit le cerveau")
    os.environ.pop("JARVIS_TOOL_SEARCH", None)
    A._palace_servers = lambda: {}
    A._reveil = lambda: ""
    outils = {t.name: t for t in O.avec_regles(O.TOOLS)}
    check("description de tv_app = d'origine + ses règles", outils["tv_app"].description.startswith(
        next(t for t in O.TOOLS if t.name == "tv_app").description) and "Règles de Jarvis pour cet outil" in outils["tv_app"].description)
    check("description d'un outil sans règle inchangée", outils["weather"].description == next(t for t in O.TOOLS if t.name == "weather").description)
    ajoutees = "".join(t.description.split("Règles de Jarvis pour cet outil :", 1)[1] for t in outils.values()
                       if "Règles de Jarvis pour cet outil :" in t.description)
    check("%OWNER% remplacé dans les règles ajoutées", "%OWNER%" not in ajoutees)
    check("aucune description d'outil ne garde %OWNER%", not [t.name for t in O.TOOLS if "%OWNER%" in t.description],
          str([t.name for t in O.TOOLS if "%OWNER%" in t.description]))
    opts = A.AgentBrain()._options("consigne")
    check("la consigne du cerveau contient les repères", R.REPERES[:60] in opts.system_prompt)
    check("et plus la règle détaillée de la télé", "TÉLÉ : « Netflix / Prime / Plex" not in opts.system_prompt)
    os.environ["JARVIS_TOOL_SEARCH"] = "0"
    opts = A.AgentBrain()._options("consigne")
    check("retour (JARVIS_TOOL_SEARCH=0) : toutes les règles dans la consigne", "TÉLÉ : « Netflix / Prime / Plex" in opts.system_prompt
          and R.REPERES[:60] not in opts.system_prompt)
    os.environ.pop("JARVIS_TOOL_SEARCH", None)

    print(f"\n{'ÉCHECS : ' + ', '.join(FAILS) if FAILS else 'Tout est bon.'}")
    return 1 if FAILS else 0


if __name__ == "__main__":
    raise SystemExit(main())
