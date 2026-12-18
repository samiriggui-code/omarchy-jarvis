"""Smoke — la forge (`brain/forge.py`, outil `forge`, cahier des charges §5.4 niveau 2).

Proposer (manifeste vérifié, lecture seule pour un module neuf, tamis du code, bac à sable), signer (rapport vert ET
voix + visage du propriétaire par le vrai `critique.exiger`, dont le visage et le « oui » sont simulés ici), charger
(derrière JARVIS_FORGE=1, empreinte revérifiée, jamais dans le socle), monter, retirer, et la trace en mémoire.
Le bac à sable est une doublure, sauf avec `--bac-reel` : le module de démonstration `heure_du_monde` est alors testé
dans le vrai conteneur Docker (sans réseau pour les tests). Tout est écrit dans un dossier temporaire.

    cd core && python -m jarvis_core.tests forge [--bac-reel]
"""
from __future__ import annotations

import asyncio
import json
import logging
import os
import sys
import tempfile
from pathlib import Path

FAILS: list[str] = []
TMP = Path(tempfile.mkdtemp(prefix="jarvis-forge-"))

DEMO_OUTILS = '''"""Heure du monde : l'heure qu'il est dans une grande ville (module de démonstration, lecture seule)."""
from datetime import datetime
from zoneinfo import ZoneInfo

from claude_agent_sdk import tool

VILLES = {"paris": "Europe/Paris", "londres": "Europe/London", "new york": "America/New_York",
          "montreal": "America/Toronto", "tokyo": "Asia/Tokyo", "sydney": "Australia/Sydney", "dubai": "Asia/Dubai"}


def heure(ville: str, maintenant: datetime | None = None) -> str:
    tz = VILLES.get(ville.strip().lower())
    if tz is None:
        raise KeyError(ville)
    t = (maintenant or datetime.now(ZoneInfo("UTC"))).astimezone(ZoneInfo(tz))
    return f"À {ville.strip().title()}, il est {t:%H:%M} ({tz})."


@tool("heure_du_monde", "Donne l'heure qu'il est dans une grande ville du monde (Paris, Londres, New York, Montréal, "
      "Tokyo, Sydney, Dubaï). Lecture seule.",
      {"type": "object", "properties": {"ville": {"type": "string"}}, "required": ["ville"]})
async def heure_du_monde(a):
    ville = str(a.get("ville") or "")
    try:
        return {"content": [{"type": "text", "text": heure(ville)}]}
    except KeyError:
        return {"content": [{"type": "text", "text": f"ville inconnue : {ville} (connues : {', '.join(VILLES)})"}],
                "is_error": True}
'''
DEMO_TESTS = '''import asyncio
from datetime import datetime
from zoneinfo import ZoneInfo

from outils import heure, heure_du_monde


def test_decalage_tokyo():
    midi_utc = datetime(2026, 10, 13, 12, 0, tzinfo=ZoneInfo("UTC"))
    assert heure("Tokyo", midi_utc) == "À Tokyo, il est 21:00 (Asia/Tokyo)."
    assert heure("paris", midi_utc).startswith("À Paris, il est 14:00")


def test_outil():
    assert heure_du_monde.name == "heure_du_monde"
    r = asyncio.run(heure_du_monde.handler({"ville": "Sydney"}))
    assert "Sydney" in r["content"][0]["text"] and not r.get("is_error")


def test_ville_inconnue():
    r = asyncio.run(heure_du_monde.handler({"ville": "Atlantide"}))
    assert r["is_error"] and "inconnue" in r["content"][0]["text"]
'''
DEMO_MANIFESTE = {"destination": "bureau", "module": "heure_du_monde", "titre": "Heure du monde",
                  "mission": "Dire l'heure qu'il est dans les grandes villes du monde.",
                  "outils": [{"nom": "heure_du_monde", "risque": "lecture"}], "risque": "lecture",
                  "dependances": ["tzdata"]}
DEMO_SKILL = "# Heure du monde\n\nQuand on demande « quelle heure est-il à Tokyo ? », appelle heure_du_monde(ville).\n"


def demo(**changes) -> dict:
    f = {"manifeste": dict(DEMO_MANIFESTE), "outils": DEMO_OUTILS, "tests": DEMO_TESTS, "skill": DEMO_SKILL}
    for k, v in changes.items():
        if k.startswith("man_"):
            f["manifeste"][k[4:]] = v
        else:
            f[k] = v
    return f


def check(label: str, ok: bool, detail: str = "") -> None:
    print(("  OK  " if ok else "  ÉCHEC ") + label + (f" ({str(detail)[:300]})" if detail and not ok else ""))
    if not ok:
        FAILS.append(label)


async def bac_vert(d: Path, nom: str) -> dict:
    VUS.append(sorted(p.name for p in d.iterdir()))
    return {"ok": True, "verdict": "doublure : tests passés", "composants": []}


async def bac_rouge(d: Path, nom: str) -> dict:
    return {"ok": False, "verdict": "doublure : 1 test en échec"}


VUS: list[list[str]] = []


def _prepare() -> None:
    from jarvis_core.socle.config import foyer
    from jarvis_core.brain import memory_feed
    from jarvis_core.socle.securite import critique

    os.environ["JARVIS_FORGE_DIR"] = str(TMP / "forge")
    os.environ.pop("JARVIS_FORGE", None)
    for k in ("JARVIS_CRITIQUE_VISAGE", "JARVIS_CRITIQUE_VISAGE_S"):
        os.environ.pop(k, None)
    foyer.owner = lambda: "Samir"
    critique.visage_enregistre = lambda: True
    memory_feed.JOURNAL = TMP / "journal"


def _neuf() -> None:
    from jarvis_core.socle.securite import critique
    from jarvis_core.socle.securite import owner_gate

    owner_gate.reset()
    critique.reset()


def _traces() -> list[str]:
    d = TMP / "journal" / "decisions"
    return [f.read_text(encoding="utf-8") for f in sorted(d.glob("*.md"))] if d.is_dir() else []


def signer_devant_jarvis(nom: str) -> dict:
    """La signature simulée par le VRAI garde-fou : visage du propriétaire reconnu, puis son « oui » après la demande."""
    from jarvis_core.brain import forge as F
    from jarvis_core.socle.securite import critique
    from jarvis_core.socle.securite import owner_gate

    _neuf()
    critique.visage_vu("Samir")
    r = F.signer(nom)
    owner_gate.heard("oui")
    return F.signer(nom) if r.get("attente") else r


async def test_verifier() -> None:
    from jarvis_core.brain import forge as F

    print("1. La vérification du manifeste et du code (rien n'est écrit)")
    errs, man = F.verifier("heure_du_monde", demo())
    check("le module de démonstration passe", not errs and man.get("destination") == "bureau", errs)
    cas = {
        "nom invalide": ("Heure-Monde!", demo(), "nom de module invalide"),
        "destination inconnue": ("x_dest", demo(man_destination="cuisine"), "destination inconnue"),
        "collision avec un outil de Jarvis (weather)": ("x_meteo", demo(man_outils=[{"nom": "weather", "risque": "lecture"}]),
                                                        "existe déjà (Jarvis)"),
        "module du registre déjà pris (cinema)": ("x_cine", demo(man_module="cinema"), "existe déjà dans le registre"),
        "module neuf en action : refusé (§5.4)": ("x_action", demo(man_risque="action"), "LECTURE SEULE"),
        "outil neuf en action : refusé": ("x_action2", demo(man_outils=[{"nom": "heure_du_monde", "risque": "action"}]),
                                          "LECTURE SEULE"),
        "outil critique : jamais par la forge": ("x_crit", demo(man_risque="critique"), "pas d'outil critique"),
        "outils écrits ≠ manifeste": ("x_diff", demo(man_outils=[{"nom": "heure_ailleurs", "risque": "lecture"}]),
                                      "outils écrits"),
        "module en lecture qui lance un sous-processus": ("x_sub", demo(outils="import subprocess\n" + DEMO_OUTILS),
                                                         "import subprocess"),
        "module en lecture qui écrit un fichier": ("x_ecr", demo(outils=DEMO_OUTILS + "\nopen('/tmp/x', 'w').write('x')\n"),
                                                   "open() en écriture"),
        "module en lecture qui efface (Path.unlink)": ("x_eff", demo(outils=DEMO_OUTILS + "\nimport pathlib\npathlib.Path('x').unlink()\n"),
                                                       "appel unlink()"),
        "tests sans test": ("x_tests", demo(tests="x = 1\n"), "aucun test"),
        "fichier manquant (SKILL.md)": ("x_skill", demo(skill=""), "fichiers manquants"),
        "fichier en trop": ("x_trop", {**demo(), "setup.py": "x"}, "fichiers non prévus"),
        "dépendance douteuse": ("x_dep", demo(man_dependances=["requests; rm -rf /"]), "dependances"),
    }
    for label, (nom, fichiers, attendu) in cas.items():
        errs, _ = F.verifier(nom, fichiers)
        check(label, any(attendu in e for e in errs), errs)
    check("rien n'a été écrit par verifier", not (TMP / "forge").exists())


async def test_proposer() -> None:
    from jarvis_core.brain import forge as F

    print("2. Proposer : écrit, teste au bac à sable, trace")
    r = await F.proposer("x_action", demo(man_risque="action"), executer=bac_vert)
    check("refus avant le bac à sable : rien d'écrit, rien de testé", r["statut"] == "refuse" and not VUS
          and not (TMP / "forge" / "x_action").exists(), r)
    check("…et le refus est tracé dans la mémoire", any("refusée avant le bac à sable" in t for t in _traces()))
    r = await F.proposer("heure_du_monde", demo(), executer=bac_rouge)
    check("bac rouge : statut echec", r["statut"] == "echec" and not r["ok"], r)
    check("pas de signature sans rapport vert", "rapport vert" in F.signer("heure_du_monde")["message"])
    r = await F.proposer("heure_du_monde", demo(), executer=bac_vert)
    check("bac vert : statut teste", r["ok"] and r["statut"] == "teste", r)
    check("le bac reçoit outils.py, tests.py, la doublure du SDK, pytest.ini, requirements.txt",
          VUS and VUS[-1] == ["conftest.py", "outils.py", "pytest.ini", "requirements.txt", "tests.py"], VUS)
    d = TMP / "forge" / "heure_du_monde"
    check("le dossier du module a ses quatre fichiers et son état",
          sorted(p.name for p in d.iterdir()) == ["SKILL.md", "etat.json", "manifeste.json", "outils.py", "tests.py"])
    e = F.lire_etat("heure_du_monde")
    check("l'état garde le rapport, l'empreinte et le niveau lecture",
          e["rapport"]["ok"] and e["empreinte"] == F.empreinte("heure_du_monde") and e["niveau"] == "lecture")
    check("la proposition est tracée (une décision)", any("module « heure_du_monde » proposé" in t and "VERT" in t
                                                          for t in _traces()))


async def test_signer_charger() -> None:
    from jarvis_core.brain import forge as F, omarchy_tools as O
    from jarvis_core.socle.securite import critique
    from jarvis_core.socle.securite import owner_gate

    print("3. Signer : rapport vert PUIS voix + visage (le vrai critique.exiger)")
    _neuf()
    r = F.signer("heure_du_monde")
    check("sans visage : rien n'est signé, consigne « qui suis-je »", not r["ok"] and "qui suis-je" in r["message"], r)
    owner_gate.heard("oui")
    check("un « oui » sans visage ne signe pas", not F.signer("heure_du_monde")["ok"])
    _neuf()
    critique.signaler_distant("passerelle des sessions Claude")
    r = F.signer("heure_du_monde")
    check("depuis une session distante : impossible", not r["ok"] and "DISTANCE" in r["message"], r)
    _neuf()
    critique.visage_vu("Samir")
    r = F.signer("heure_du_monde")
    check("visage reconnu : l'accord est demandé", not r["ok"] and r.get("attente") and "accord" in r["message"], r)
    owner_gate.heard("non")
    check("« non » : pas signé", not F.signer("heure_du_monde")["ok"])
    check("statut toujours « teste »", F.lire_etat("heure_du_monde")["statut"] == "teste")
    r = signer_devant_jarvis("heure_du_monde")
    check("visage + « oui » : signé", r["ok"] and F.lire_etat("heure_du_monde")["statut"] == "signe", r)
    check("la signature est tracée", any("a signé le module « heure_du_monde »" in t for t in _traces()))

    print("4. Charger : derrière JARVIS_FORGE=1, jamais dans le socle, empreinte revérifiée")
    noms = [t.name for t in O.TOOLS]
    check("JARVIS_FORGE absent : aucun outil forgé", O.outils_forges() == [] and
          not any(n.endswith("__heure_du_monde") for n in O.allowed_tool_names()))
    check("…et la liste autorisée est exactement celle de TOOLS", len(O.allowed_tool_names()) == len(noms))
    os.environ["JARVIS_FORGE"] = "1"
    try:
        forges = O.outils_forges()
        check("JARVIS_FORGE=1 : heure_du_monde chargé", [t.name for t in forges] == ["heure_du_monde"],
              [t.name for t in forges])
        check("autorisé sous le serveur différé « forge » (mcp__forge__)", "mcp__forge__heure_du_monde" in O.allowed_tool_names())
        serveurs = O.build_servers()
        check("le socle n'a pas bougé", serveurs[O.SOCLE_NAME].get("alwaysLoad") is True)
        check("le mode d'emploi (SKILL.md) suit la description", "Mode d'emploi" in forges[0].description
              and "quelle heure est-il à Tokyo" in forges[0].description)
        res = await forges[0].handler({"ville": "Tokyo"})
        check("l'outil répond", "Tokyo" in res["content"][0]["text"], res)
        check("l'état dit « chargé »", F.etat("heure_du_monde")["modules"][0]["charge"])
        f = TMP / "forge" / "heure_du_monde" / "outils.py"
        f.write_text(f.read_text(encoding="utf-8") + "\n# retouche après signature\n", encoding="utf-8")
        check("fichier modifié après la signature : plus chargé", O.outils_forges() == [])
        check("…et l'état le dit", F.etat("heure_du_monde")["modules"][0]["fichiers_modifies_depuis"])
        r = await F.proposer("heure_du_monde", demo(), executer=bac_vert)
        check("reproposé : la signature est effacée", r["ok"] and F.lire_etat("heure_du_monde")["statut"] == "teste"
              and O.outils_forges() == [])
        signer_devant_jarvis("heure_du_monde")
        check("resigné : rechargé", [t.name for t in O.outils_forges()] == ["heure_du_monde"])
    finally:
        os.environ.pop("JARVIS_FORGE", None)


async def test_monter_retirer() -> None:
    from jarvis_core.brain import forge as F
    from jarvis_core.socle.securite import critique
    from jarvis_core.socle.securite import owner_gate

    print("5. Monter et retirer")
    r = F.monter("heure_du_monde", "critique")
    check("monter en critique : refusé", not r["ok"] and "refusé" in r["message"], r)
    _neuf()
    r = F.monter("heure_du_monde", "action")
    check("monter en action sans visage : refusé", not r["ok"] and "qui suis-je" in r["message"], r)
    _neuf()
    critique.visage_vu("Samir")
    F.monter("heure_du_monde", "action")
    owner_gate.heard("oui")
    r = F.monter("heure_du_monde", "action")
    check("visage + « oui » : monté en action", r["ok"] and F.lire_etat("heure_du_monde")["niveau"] == "action", r)
    check("la montée est tracée", any("a monté le module « heure_du_monde » de lecture à action" in t for t in _traces()))
    errs, _ = F.verifier("heure_du_monde", demo(man_risque="action",
                                                man_outils=[{"nom": "heure_du_monde", "risque": "action"}]),
                         niveau="action")
    check("au niveau action, un outil d'action peut être proposé", not errs, errs)
    r = F.retirer("heure_du_monde", "essai terminé")
    e = F.lire_etat("heure_du_monde")
    check("retiré : statut retire, retour en lecture, fichiers gardés",
          r["ok"] and e["statut"] == "retire" and e["niveau"] == "lecture" and (TMP / "forge/heure_du_monde/outils.py").is_file())
    os.environ["JARVIS_FORGE"] = "1"
    check("retiré : plus chargé", F.charger_signes() == [])
    os.environ.pop("JARVIS_FORGE", None)
    check("le retrait est tracé", any("module « heure_du_monde » retiré (essai terminé)" in t for t in _traces()))
    n = sum("Forge (" in t for t in _traces())
    check("une décision par geste dans la mémoire (au moins refus, proposition, signature, montée, retrait)", n >= 5, str(n))


async def test_outil() -> None:
    from jarvis_core.socle.util import _proc
    from jarvis_core.socle.registre import modules as M
    from jarvis_core.modules.dev.sessions import forge_tools

    print("6. L'outil forge et le registre")
    check("forge rangé dans le registre, niveau action", M.risque("forge") == M.ACTION
          and M.module_de("forge").module == "sessions")
    check("garde-fous de forge vérifiés dans le code", not [e for e in M.verifier() if e.startswith("forge")])
    res = await forge_tools.forge.handler({"action": "etat"})
    data = json.loads(res["content"][0]["text"])
    check("etat : liste les modules forgés", any(m["nom"] == "heure_du_monde" for m in data["modules"])
          and data["forge_active"] is False, data)
    vrai = forge_tools._child
    forge_tools._child = lambda: True
    try:
        res = await forge_tools.forge.handler({"action": "signer", "nom": "heure_du_monde"})
        check("un enfant ne signe pas", res.get("is_error") and "enfant" in res["content"][0]["text"])
        res = await forge_tools.forge.handler({"action": "etat"})
        check("…mais il peut regarder l'état", not res.get("is_error"))
    finally:
        forge_tools._child = vrai


async def test_bac_reel() -> None:
    from jarvis_core.brain import forge as F

    print("7. ESSAI RÉEL : heure_du_monde dans le vrai bac à sable Docker (tests sans réseau)")
    os.environ["JARVIS_FORGE_DIR"] = str(TMP / "forge-reel")
    r = await F.proposer("heure_du_monde", demo())
    rap = r.get("rapport") or {}
    for c in rap.get("composants", []):
        print(f"      {c.get('composant')} : installation {c.get('installation')}, tests {c.get('tests')}, "
              f"{c.get('duree_s')} s, {c.get('resume')}")
    check("bac à sable réel : vert", r.get("ok"), rap)
    check("3 tests passés dans le conteneur", any("3 passed" in s for c in rap.get("composants", [])
                                                   for s in c.get("resume", [])), rap)
    r = signer_devant_jarvis("heure_du_monde")
    check("signature simulée (visage + « oui » simulés) : signé", r["ok"], r)
    os.environ["JARVIS_FORGE"] = "1"
    from jarvis_core.brain import omarchy_tools as O

    t = O.outils_forges()
    res = await t[0].handler({"ville": "Tokyo"}) if t else {}
    print("      réponse :", (res.get("content") or [{}])[0].get("text"))
    check("chargé derrière JARVIS_FORGE=1 et il répond", bool(t) and "Tokyo" in res["content"][0]["text"])
    os.environ.pop("JARVIS_FORGE", None)


async def main() -> int:
    logging.disable(logging.CRITICAL)
    _prepare()
    await test_verifier()
    await test_proposer()
    await test_signer_charger()
    await test_monter_retirer()
    await test_outil()
    if "--bac-reel" in sys.argv:
        await test_bac_reel()
    print(f"\n{'ÉCHECS : ' + ', '.join(FAILS) if FAILS else 'Tout est bon.'}")
    return 1 if FAILS else 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
