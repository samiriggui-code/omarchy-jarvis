# Les modules de Jarvis

Un dossier par module, rangé par destination : `modules/<destination>/<module>/`. Son `module.toml` est la **seule
source** du registre (`socle/registre/modules.py` le lit et n'en recopie rien). Ce qui en découle : les serveurs MCP du
cerveau, les interrupteurs de la page Paramètres, la compétence `jarvis` (`socle/moteur/competence.py`) et le tableau
`docs/mark1/registre-modules.md`.

Les destinations et leur ordre sont dans `destinations.toml`.

## Le manifeste

```toml
[module]
id = "home_assistant"          # = le nom du dossier
destination = "maison"         # = le dossier parent, déclaré dans destinations.toml
nom = "Home Assistant"
ordre = 1                      # place dans sa destination
mission = "…"                  # lue par le modèle (compétence jarvis) : ne change pas sans l'accord de samir
essentiel = "…"                # facultatif : ce module ne se coupe pas, et pourquoi (montré dans Paramètres)
externes = ["palace_query"]    # facultatif : outils d'un autre serveur MCP rangés ici

[[outil]]
nom = "house_command"
risque = "critique"            # lecture | action | critique (cahier des charges §5.3)
note = "…"

[[outil.garde]]                # un garde-fou que le CODE de l'outil applique
id = "critique"                # clé de modules.GARDES
appel = "critique.exiger("     # extrait EXACT du code : verifier() le cherche dans le fichier de l'outil
portee = "…"                   # facultatif : quand il s'applique
fichier = "…"                  # facultatif : autre fichier que celui de l'outil (relatif à core/jarvis_core)
```

Une clé inconnue, un manifeste illisible ou mal rangé ne font pas tomber le Core : le module manque, et
`python -m jarvis_core.socle.registre.modules` (ou `_smoke_manifestes`) dit pourquoi.

## Après une modification

```sh
cd core
.venv/bin/python -m jarvis_core.socle.registre.modules --markdown    # régénère docs/mark1/registre-modules.md
.venv/bin/python -m jarvis_core._smoke_manifestes
.venv/bin/python -m jarvis_core._smoke_modules
```

## Besoins, santé, découverte (fait le 3/11)

```toml
[besoins]                          # sans eux : « non configuré », rien n'est sondé
secrets = ["JARVIS_HASS_TOKEN"]    # noms de secrets.NOMS
reglages = ["maison.home_assistant_url"]
commandes = ["adb"]                # logiciels de la machine
modules = ["home_assistant"]       # autres modules, allumés
lus = ["maison.plex_client"]       # réglages lus par le code (ajustements) : ni requis ni signalés (6A)
[besoins.option]                   # l'améliorent seulement : signalés, jamais bloquants
secrets = ["JARVIS_PLEX_TOKEN"]
[sante]
sondes = ["secret:JARVIS_HASS_TOKEN", "http:maison.freebox_url/api_version", "unite:jarvis-whatsapp"]
[decouverte]
sources = ["mdns:_home-assistant._tcp:maison.home_assistant_url", "adb"]
```

Sondes et découvertes : liste FERMÉE interprétée par `socle/registre/modules_sante.py` (secret, http, local, tcp, unite, socket,
chemin ; mdns, adb). Un manifeste ne lance jamais de commande libre. La découverte propose, elle n'écrit rien. Pas de
sonde réseau vers le Pi du salon sans l'accord de samir. Dans Paramètres (carte Modules) : l'état de chaque module, ce
qui manque, Tester, Découvrir, Utiliser, Tout tester. Test : `_smoke_modules_sante`.

## Le code des modules (étape 5, fait le 3/11)

Les fichiers d'outils qui n'appartiennent qu'à UN module vivent dans son dossier (58 fichiers), par exemple
`modules/maison/cinema/freebox_tools.py`. Leurs imports sont absolus (`from jarvis_core.brain import ui_hook`).
`brain/<nom>.py` reste un RENVOI : `sys.modules[__name__]` y est le module du dossier, donc
`from jarvis_core.brain import freebox_tools`, `from .freebox_tools import …` et les remplacements faits par les tests
désignent le même objet. Un nouveau fichier d'outils s'écrit directement dans le dossier de son module ; il est
donné au registre par le `setup(ctx)` du module (voir « Le registre charge les modules » plus bas).

Restent dans `brain/`, partagés entre plusieurs modules : `apps_tools`, `computer_tools`, `desktop_plus_tools`,
`dev_protocol_tools`, `dev_tools`, `house_tools`, `mail_tools`, `notes_tools`, `projets_tools`, `studio_tools` ; et
`omarchy_tools` (l'assemblage des outils et des serveurs MCP).

## L'étape 6 : la racine du Core rangée (fait le 4/11)

Les fichiers de la racine de `core/jarvis_core/` qui n'appartiennent qu'à un module l'ont rejoint (15 fichiers) :
`plex`, `plex_android` → `maison/cinema` ; `homeassistant` → `maison/home_assistant` ; `satellite`, `salon_camera`,
`salon_gateway`, `salon_ingest`, `salon_speaker` → `satellites/satellite_salon` ; `devices`, `device_software`,
`routage` → `satellites/registre` ; `tablette` (avec `tablette_satellite.js`), `tablette_maison` →
`satellites/android` ; `hypr` → `bureau/omarchy`. Comme à l'étape 5, l'ancien nom reste un RENVOI ; mais cette fois
les 136 imports du code visent directement le vrai chemin (deux fils qui importaient le même renvoi en même temps ont
déjà fait rater un démarrage). Vérifié par toute la série de tests, avant et après : mêmes résultats.

Restent à la racine, faute de module qui leur corresponde (à décider) : l'ancien orchestrateur (`orchestrator*`,
`capabilities`, `capability_routing`, `surface*`, `composer`, `device_dispatch`, `executors/`, `intents/`, `routing/`),
le téléphone (`telephone`, `telephone_maison`), et le socle commun (`config`, `secrets`, `privacy`, `policy`, `bus`,
`metrics`, `desktop_core`).

## Les tests dans leur module (fait le 4/11)

Comme les `__tests__` de Cindy : un test propre à un module vit dans `modules/<destination>/<module>/tests/` (35
tests), les transversaux à la racine du Core. `python -m jarvis_core.tests <nom>` lance un test où qu'il soit,
`--lies` ceux qui touchent les fichiers modifiés, `--tout` tous en parallèle. Un nouveau test d'un module s'écrit
directement dans son dossier `tests/`, avec des imports absolus (`from jarvis_core.… import …`).

## Revérification du 17/11 (chantier « Jarvis structuré », étape 4)

Plus aucun renvoi ni `*_tools.py` de module dans `brain/` (seul `omarchy_tools`, l'assemblage). Ont rejoint leur
module : `brain/diagnostic.py` → `corps/soi` ; `research/web.py` → `dev/sessions` (avec `sgai_worker.py`, qu'il lance
par son chemin, ressorti de l'archive) ; les tests `routage` → `satellites/registre`, `reprise` → `dev/sessions`,
`presentation_pptx` → `bureau/bureautique`, `camera_source` → `corps/vision`. `brain/` garde le cerveau et les
briques communes (étape suivante : `socle/`).

## Le registre charge les modules (chantier « Jarvis structuré », étape 6A)

Chaque module donne ses outils par `setup(ctx)` dans son `__init__.py` : `ctx.outil(*OUTILS)`. Un fichier partagé
(`desktop_plus_tools`, `house_tools`…) peut être donné tel quel : `ctx` ne garde que les outils que le manifeste range
dans ce module, dans l'ordre du manifeste. `socle/registre/chargeur.py` importe chaque module ACTIF, appelle son
`setup` et assemble le catalogue dans l'ordre du registre ; `brain/omarchy_tools.py` n'a plus de liste d'imports
(`TOOLS` y est lu au registre à chaque fois, `tous()` donne aussi les modules coupés). Un module coupé n'est ni importé
ni enregistré ; rallumé, il est chargé au tour suivant ; le refus à l'appel reste en filet de sécurité. Un fichier
partagé reste importé tant qu'un autre module actif s'en sert. `modules.reglages_du_module(id)` : les réglages dont
le module se sert (requis, optionnels, `lus`), aussi dans `etat_modules()`. Tests : `tests/socle/test_registre_charge.py`.

## La suite

Scinder les fichiers partagés par module ; ranger les règles de voix et les dialogues de chaque module dans son
dossier ; le guide du premier démarrage, qui s'appuiera sur les besoins et la découverte.
