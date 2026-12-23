"""Le registre charge les modules (chantier « Jarvis structuré », étape 6A).

- Le catalogue assemblé par le registre (`setup(ctx)` de chaque module) est IDENTIQUE à celui de l'ancienne liste
  d'imports de `brain/omarchy_tools.py` (recalculée ici depuis ces mêmes listes) : mêmes noms, descriptions, schémas.
- Un module coupé n'est ni importé ni enregistré ; un essentiel reste chargé ; le refus à l'appel demeure.
- Chaque module déclare les réglages qu'il lit (`reglages_du_module`).
"""

from __future__ import annotations

import ast
import importlib
import json
import os
import subprocess
import sys
from pathlib import Path

CORE = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(CORE))

from jarvis_core.socle.config import config as C  # noqa: E402
from jarvis_core.socle.registre import chargeur  # noqa: E402
from jarvis_core.socle.registre import modules as R  # noqa: E402

# L'ancien chemin : la liste d'imports de brain/omarchy_tools.py jusqu'à l'étape 5B, dans son ordre.
ANCIENNES_LISTES = [
    ("bureau.mains.desktop_plus_tools", "DESKTOP_PLUS_TOOLS"),
    ("maison.appareils.maison_tools", "MAISON_TOOLS"),
    ("dev.projets.dev_tools", "DEV_TOOLS"),
    ("dev.production.hostinger_tools", "HOSTINGER_TOOLS"),
    ("corps.vision.camera_tools", "CAMERA_TOOLS"),
    ("maison.cinema.tv_tools", "TV_TOOLS"),
    ("corps.son.sound_tools", "SOUND_TOOLS"),
    ("communication.messages.social_tools", "SOCIAL_TOOLS"),
    ("corps.interface.diagram_tools", "DIAGRAM_TOOLS"),
    ("communication.agenda.reminder_tools", "REMINDER_TOOLS"),
    ("dev.sessions.sandbox_tools", "SANDBOX_TOOLS"),
    ("dev.sessions.agents_tools", "AGENTS_TOOLS"),
    ("corps.interface.display_tools", "DISPLAY_TOOLS"),
    ("bureau.systeme.apps_tools", "APPS_TOOLS"),
    ("communication.messages.whatsapp_tools", "WHATSAPP_TOOLS"),
    ("dev.production.deployed_tools", "DEPLOYED_TOOLS"),
    ("famille.personas.persona_tools", "PERSONA_TOOLS"),
    ("maison.meteo.weather_tools", "WEATHER_TOOLS"),
    ("corps.soi.self_tools", "SELF_TOOLS"),
    ("corps.interface.documentary_tools", "DOCUMENTARY_TOOLS"),
    ("corps.soi.presentation", "PRESENTATION_TOOLS"),
    ("dev.finance.trading_tools", "TRADING_TOOLS"),
    ("dev.sessions.autark_tools", "AUTARK_TOOLS"),
    ("dev.sessions.hermes_tools", "HERMES_TOOLS"),
    ("famille.ecole.school_tools", "SCHOOL_TOOLS"),
    ("dev.sessions.studio_tools", "STUDIO_TOOLS"),
    ("dev.sessions.orchestrateur_tools", "ORCHESTRATEUR_TOOLS"),
    ("bureau.omarchy.computer_tools", "COMPUTER_TOOLS"),
    ("bureau.bureautique.office_tools", "OFFICE_TOOLS"),
    ("bureau.mains.browser_tools", "BROWSER_TOOLS"),
    ("communication.messages.mail_tools", "MAIL_TOOLS"),
    ("maison.home_assistant.house_tools", "HOUSE_TOOLS"),
    ("maison.cinema.server_tools", "SERVER_TOOLS"),
    ("memoire.memoire.notes_tools", "NOTES_TOOLS"),
    ("memoire.memoire.memoire_tools", "MEMOIRE_TOOLS"),
    ("corps.interface.artifact_tools", "ARTIFACT_TOOLS"),
    ("dev.projets.dev_protocol_tools", "DEV_PROTOCOL_TOOLS"),
    ("corps.son.audio_tools", "AUDIO_TOOLS"),
    ("communication.messages.dialogue_tools", "DIALOGUE_TOOLS"),
    ("satellites.satellite_salon.satellite_tools", "SATELLITE_TOOLS"),
    ("satellites.satellite_salon.pi_tools", "PI_TOOLS"),
    ("corps.interface.affichage_tools", "AFFICHAGE_TOOLS"),
    ("maison.cinema.streaming_tools", "STREAMING_TOOLS"),
    ("maison.cinema.freebox_tools", "FREEBOX_TOOLS"),
    ("bureau.omarchy.applis_tools", "APPLIS_TOOLS"),
    ("famille.personas.recette_tools", "RECETTE_TOOLS"),
    ("corps.interface.sentinelle_tools", "SENTINELLE_TOOLS"),
    ("famille.personas.seance_tools", "SEANCE_TOOLS"),
    ("famille.personas.minuteur_tools", "MINUTEUR_TOOLS"),
    ("dev.sessions.missions_tools", "MISSIONS_TOOLS"),
    ("communication.messages.ntfy_tools", "NTFY_TOOLS"),
    ("corps.soi.evenements_tools", "EVENEMENTS_TOOLS"),
    ("dev.sessions.forge_tools", "FORGE_TOOLS"),
    ("bureau.bureautique.fichiers_tools", "FICHIERS_TOOLS"),
    ("dev.projets.improve_tools", "IMPROVE_TOOLS"),
    ("dev.projets.projets_tools", "PROJETS_TOOLS"),
    ("corps.soi.journee_tools", "JOURNEE_TOOLS"),
    ("corps.soi.brief_tools", "BRIEF_TOOLS"),
    ("monde.monde.monde_tools", "MONDE_TOOLS"),
    ("monde.monde.actus_tools", "ACTUS_TOOLS"),
    ("monde.monde.watch_tools", "WATCH_TOOLS"),
    ("satellites.android.android_tools", "ANDROID_TOOLS"),
    ("communication.messages.contacts_tools", "CONTACTS_TOOLS"),
    ("communication.agenda.routines_tools", "ROUTINES_TOOLS"),
    ("corps.soi.accords_tools", "ACCORDS_TOOLS"),
    ("corps.soi.parametres_tools", "PARAMETRES_TOOLS"),
    ("communication.messages.messageries_tools", "MESSAGERIES_TOOLS"),
    ("dev.projets.atelier_tools", "ATELIER_TOOLS"),
    ("satellites.android.tablettes_tools", "TABLETTES_TOOLS"),
    ("satellites.registre.satellites_tools", "REGISTRE_TOOLS"),
]


def _ancien_catalogue() -> list:
    from jarvis_core.brain import omarchy_tools as O

    outils = [O.list_apps, O.open_app, O.open_url, O.notify]
    for chemin, liste in ANCIENNES_LISTES:
        outils += getattr(importlib.import_module(f"jarvis_core.modules.{chemin}"), liste)
    return [chargeur._remplir(t) for t in outils if hasattr(t, "name")]


def _fiche(t: object) -> tuple[str, str]:
    schema = json.dumps(t.input_schema, sort_keys=True, default=str)  # type: ignore[attr-defined]
    return t.description or "", schema  # type: ignore[attr-defined]


def test_catalogue_identique_a_l_ancien_chemin() -> None:
    ancien = _ancien_catalogue()
    nouveau = chargeur.catalogue(tous=True)
    # arrivés après l'ancien chemin : étape 8B (automatisation/outils.py), connaissances (memoire/connaissances/outils.py), scene (corps/scene/scene_tools.py, 17/11), graphe (memoire/graphe/graphe_tools.py, 14/12), menaces (monde/veille, 21/12)
    neufs = {"automatisations", "connaissances", "connaissances_ajouter", "scene", "graphe", "menaces"}
    # Lectures de fond (19/12) : ajoutées aux listes existantes (MAIL_TOOLS, ACTUS_TOOLS…), donc vues des deux côtés.
    de_fond = {"mails_lire", "agenda_lire", "actus_lire", "monde_lire", "diagnostic_lire", "machine_lire"}
    assert de_fond <= {t.name for t in ancien}
    # afficher_artefact (22/12) : ajouté à ARTIFACT_TOOLS
    assert len(ancien) == 131 + len(de_fond)
    assert sorted(t.name for t in nouveau if t.name not in neufs) == sorted(t.name for t in ancien)
    assert len({t.name for t in nouveau}) == len(nouveau)
    a = {t.name: _fiche(t) for t in ancien}
    differents = [t.name for t in nouveau if t.name not in neufs and _fiche(t) != a[t.name]]
    assert not differents, f"descriptions ou schémas changés : {differents}"
    # L'ordre est celui du registre (destinations, modules, outils du manifeste).
    assert [t.name for t in nouveau] == [o.nom for m in R.modules() for o in m.outils]
    assert not chargeur.erreurs()


def test_omarchy_tools_delegue_au_registre() -> None:
    from jarvis_core.brain import omarchy_tools as O

    source = Path(O.__file__).read_text(encoding="utf-8")
    assert "jarvis_core.modules." not in source  # plus de liste d'imports à la main
    assert [t.name for t in O.tous()] == [t.name for t in chargeur.catalogue(tous=True)]


_SCRIPT_COUPE = """
import json, logging, sys
logging.disable(logging.CRITICAL)
from jarvis_core.brain import omarchy_tools as O
from jarvis_core.socle.registre import chargeur, modules as R
noms = [t.name for t in O.TOOLS]
print(json.dumps({
    "noms": noms,
    "charges": sorted(chargeur.charges()),
    "importes": sorted(m for m in sys.modules if m.startswith("jarvis_core.modules.maison.cinema.")
                       and m.endswith("_tools")),
    "refus": R.refus_coupe("tv_app"),
    "coupes": sorted(R.coupes()),
}))
"""


def test_un_module_coupe_n_est_ni_importe_ni_enregistre(tmp_path: Path) -> None:
    cfg = tmp_path / "cfg/jarvis.toml"
    cfg.parent.mkdir()
    cfg.write_text("[modules]\ncinema = false\nson = false\n", encoding="utf-8")
    env = {k: v for k, v in os.environ.items() if not k.startswith("JARVIS_")}
    env |= {"HOME": str(tmp_path), "JARVIS_CONFIG": str(cfg), "JARVIS_SECRETS_FICHIER": "1", "PYTHONPATH": str(CORE)}
    r = subprocess.run(
        [sys.executable, "-c", _SCRIPT_COUPE],
        cwd=CORE,
        env=env,
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )
    assert r.returncode == 0, r.stderr[-2000:]
    sortie = json.loads(r.stdout.strip().splitlines()[-1])
    cinema = {o.nom for o in R.module("cinema").outils}  # type: ignore[union-attr]
    son = {o.nom for o in R.module("son").outils}  # type: ignore[union-attr]
    # « son » est essentiel : il ne se coupe pas ; « automatisations » et « connaissances » le sont tant que leur réglage
    # est faux (défaut).
    assert sortie["coupes"] == ["automatisations", "cinema", "connaissances"]
    assert not cinema & set(sortie["noms"])
    assert son <= set(sortie["noms"])
    assert "cinema" not in sortie["charges"] and "son" in sortie["charges"]
    # Ses fichiers d'outils ne sont pas importés. (`cinema/plex.py`, bibliothèque lue aussi par home_assistant,
    # android et la mémoire, l'est par eux : ce n'est pas un outil de Cinéma.)
    assert not sortie["importes"], sortie["importes"]
    assert sortie["refus"] and "coupé dans les Paramètres" in sortie["refus"]  # le filet de sécurité reste


def _reglages_lus(dossier: Path) -> set[str]:
    """Les réglages du schéma cités en texte littéral (variable JARVIS_* ou « section.cle ») par le code du module."""
    par_env = {r.env: r.id for r in C.SCHEMA}
    ids = {r.id for r in C.SCHEMA}
    lus: set[str] = set()
    for p in dossier.rglob("*.py"):
        if "tests" in p.relative_to(dossier).parts:
            continue
        for n in ast.walk(ast.parse(p.read_text(encoding="utf-8"))):
            if isinstance(n, ast.Constant) and isinstance(n.value, str):
                if n.value in par_env:
                    lus.add(par_env[n.value])
                elif n.value in ids:
                    lus.add(n.value)
    return lus


def test_chaque_module_declare_les_reglages_qu_il_lit() -> None:
    manquants = {}
    for m in R.modules():
        lus = _reglages_lus(R.MANIFESTES / m.destination / m.module)
        if reste := sorted(lus - set(R.reglages_du_module(m.module))):
            manquants[m.module] = reste
    assert not manquants, f"réglages lus mais absents du manifeste ([besoins] lus) : {manquants}"


def test_reglages_du_module() -> None:
    assert R.reglages_du_module("inconnu") == ()
    tous = {r.id for r in C.SCHEMA}
    for m in R.modules():
        regs = R.reglages_du_module(m.module)
        assert len(set(regs)) == len(regs)
        assert set(regs) <= tous, m.module
        assert set(m.besoins.reglages + m.besoins.option_reglages + m.besoins.lus) == set(regs)
    assert "maison.home_assistant_url" in R.reglages_du_module("home_assistant")
    etat = {x["module"]: x for d in R.etat_modules() for x in d["modules"]}
    assert all(etat[m.module]["reglages"] == list(R.reglages_du_module(m.module)) for m in R.modules())
