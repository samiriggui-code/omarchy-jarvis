# Les modules du MCP Jarvis (Mark 1)

Inventaire de `samiriggui-code/jarvis-omarchy`, branche `local-13-oct` (commit `d5496e2`), refait le 13 octobre 2026. Tous les outils déclarés avec `@tool` dans `core/jarvis_core/brain/` ont été relevés : **106 outils** (111 depuis le 13/10 au soir : `seance` et `minuteur` pour les personas, `mission` pour les missions, `notifier` pour ntfy, `evenements` pour les évènements des modules ; 112 avec `forge`, la forge de modules ; puis 106 après la fusion des doublons, même soir ; 107 avec `improve`, la boucle d'amélioration de 304, le 14/10 ; 108 avec `journee`, le brief de la journée, le même jour ; 110 avec `brief`, le brief personnel du matin et du soir, et `diagnostic`, l'ancien `brief` devenant `presentation` ; 111 avec `pieces`, le routage par pièce ; 112 avec `carnet`, le carnet des personas, le 14/10 ; 113 avec `monde`, le monde extérieur en données publiques, destination **Monde**, 14/10 ; 114 avec `lire_fichier`, lire un fichier texte du disque, 14/10 ; 116 avec `vps_lire`, le VPS lu sans mot de passe, et `projets_brief`, le brief détaillé des projets qui tournent, 18/10 ; 118 avec `actus`, les actualités du brief, et `watch`, regarder une vidéo, 19/10 ; 119 avec `hermes`, l'agent local devenu un outil, 27/10 ; 122 avec `android`, la tablette murale par ADB, destination **Satellites**, `contacts`, le carnet de contacts, et `diaporama`, les présentations PowerPoint, repris de Cindy le 2/11, `lire_fichier` lisant désormais aussi les PDF, tableurs et .docx ; 126 avec `parametres`, la page Paramètres, 2/11 ; 127 avec `messageries`, l'état des bots Telegram et Discord, 3/11 ; 128 avec `atelier`, 3/11 ; 129 avec `tablette`, les applis des tablettes, 4/11 ; 130 avec `satellites`, le registre des satellites, 4/11), plus `palace_query`, qui vient du serveur MCP MemPalace branché à côté.

La première version de cet inventaire partait de `d0c3faa` (11/10) et comptait 90 outils ; elle annonçait aussi 21 modules, mais son propre tableau en donnait 22 (erreur d'addition). 16 outils sont arrivés du 11 au 13/10, et la destination **Satellites**, prévue pour Mark 1, existe déjà.

**Résultat : 8 destinations, 23 modules** (9 et 24 depuis le 14/10 avec la destination Monde ; 25 depuis le 2/11 avec le module Appareils Android).

Le registre de ces modules, avec le niveau de risque de chaque outil (§5.3) et ses garde-fous lus dans le code, est dans `core/jarvis_core/brain/modules.py` ; son tableau généré : [`registre-modules.md`](registre-modules.md). En cas d'écart, le code fait foi (`python -m jarvis_core._smoke_modules` compare les deux).

## Vue d'ensemble

| Destination | Modules | Outils |
|---|---|---|
| Corps (interface, yeux, son, identité, scène) | 5 | 36 |
| Bureau (Omarchy et le PC) | 4 | 27 |
| Maison | 5 | 14 |
| Communication | 3 | 13 |
| Dev | 4 | 25 |
| Mémoire | 3 | 7 (+ `palace_query`) |
| Famille et école | 2 | 9 |
| Satellites | 3 | 6 |
| Monde | 2 | 6 |
| **Total** | **31** | **143** |

## Détail par destination

Les outils arrivés depuis le 11/10 sont en **gras**.

### Corps

| Module | Outils | Fichiers actuels |
|---|---|---|
| **Interface** (ce que Jarvis affiche) | `display`, `ambiance`, `documentary`, `diagram`, `artefact`, **`afficher_artefact`**, `youtube_play`, `player`, `flight_map`, **`affichage`**, **`sentinelle`** | `display_tools`, `desktop_plus_tools`, `documentary_tools`, `diagram_tools`, `artifact_tools`, `apps_tools`, `affichage_tools`, `sentinelle_tools` |
| **Vision** (caméra et visages) | `camera_look`, `camera_live`, `object_focus`, `camera_scan`, `scan_boxes`, `camera_memory`, `who_is_there`, `face_enroll`, **`voice_enroll`** | `camera_tools` |
| **Son** | `sound`, **`audio_mode`** | `sound_tools`, `audio_tools` |
| **Scène** (les fenêtres du HUD en tuiles, 17/11) | **`scene`** | `scene_tools` |
| **Soi** (Jarvis se présente) | `self_overview`, `capabilities`, **`presentation`** (l'ancien `brief`), `jarvis_updates`, **`veille`**, **`evenements`**, **`journee`**, **`brief`** (personnel), **`diagnostic`**, **`accords`** (la file d'accords unique, 2/11), **`limite_usage`** (2/11) , **`parametres`** (la page Paramètres, 2/11), **`diagnostic_lire`** (en fond, 19/12) | `self_tools`, `presentation`, `studio_tools`, `desktop_plus_tools`, `evenements_tools`, `journee_tools`, `brief_tools`, `accords_tools`, `parametres_tools` |

- `affichage` : ce qui est vraiment à l'écran (interface et bureaux), et les gestes dessus (ranger, rouvrir, fermer, agrandir, faire défiler).
- `scene` : lister, montrer, replier dans la réserve, fermer, agrandir, placer, grouper, épingler, faire flotter les fenêtres du HUD rangées en tuiles ; le navigateur sur un autre bureau seulement si l'interlocuteur l'a demandé. Module coupé avec le réglage `interface.scene` (l'ancien affichage en colonnes revient).
- `sentinelle` : une Sentinelle de Matrix en 3D animée dans l'interface (three.js).
- `voice_enroll` : refaire l'empreinte de voix de la personne devant la caméra (liée à son visage).
- `audio_mode` : casque Bluetooth ou enceintes du salon.
- `veille` : Jarvis n'écoute plus la conversation, seul son nom le réveille ; le micro reste ouvert.

### Bureau

| Module | Outils | Fichiers actuels |
|---|---|---|
| **Omarchy** | `omarchy_commands`, `omarchy_run`, `shell_plugin`, `list_apps`, `open_app`, `open_url`, `notify`, `notifications_read`, `movie_mode`, **`appli`**, **`bureaux`** | `omarchy_tools`, `computer_tools`, `desktop_plus_tools`, `applis_tools`, `dev_protocol_tools` |
| **Mains** (fenêtres, écran, clavier, terminal) | `window`, `screen_look`, `clipboard`, `computer`, `terminal`, `search_open`, `browser` | `desktop_plus_tools`, `computer_tools`, `browser_tools` |
| **Système** (santé de la machine) | `system_monitor`, **`machine_lire`** (en fond, 19/12), `docker_view`, `security_check`, `ai_usage` | `apps_tools`, `desktop_plus_tools` |
| **Bureautique** | `document`, `spreadsheet`, **`diaporama`**, **`lire_fichier`** | `office_tools`, `fichiers_tools` |

- `appli` : une application d'Omarchy (LibreOffice, Pinta, btop…) lancée puis posée dans un cadre de l'interface, pilotée par Jarvis.
- `lire_fichier` (2/11) : lit aussi les PDF (texte par pages ; un scan sans texte est dit tel quel, pas d'OCR), les tableurs .xlsx, .ods, .csv (feuilles, en-têtes, lignes) et les .docx, par tranches, avec les mêmes règles. `diaporama` (2/11) : une présentation .pptx (titre, diapos avec points, image, notes) dans `~/Documents/Jarvis`, ouverte par `appli` dans Impress. Repris de Cindy (`cindy-docs`).
- `bureaux` : ce qui occupe chacun des 5 bureaux, où se trouve le propriétaire, et quel bureau est libre pour un affichage.

### Maison

| Module | Outils | Fichiers actuels |
|---|---|---|
| **Home Assistant** (le simple) | `house_devices`, `house_command`, `house_service`, `home_overview` | `house_tools` |
| **Cinéma** (Plex, télés, Freebox, streaming, en direct) | `plex_play`, `plex_search`, `plex_library`, `tv_app`, `plex_server`, **`freebox`**, **`streaming`** | `house_tools`, `tv_tools`, `server_tools`, `freebox_tools`, `streaming_tools` (+ `plex.py`, `plex_android.py`) |
| **Réseau** | `network_scan` | `desktop_plus_tools` |
| **Météo** | `weather` | `weather_tools` |
| **Appareils** (inventaire et bibliothèque des fiches) | **`maison`** | `maison_tools`, `inventaire`, `bibliotheque` (+ `fiches/`) |

- Appareils (4/11) : l'inventaire de la maison (`modules/maison/appareils/inventaire.py`) réunit ce que Home Assistant déclare (`home_assistant/registre.py`), ce qui est connecté sur le réseau (`reseau/decouverte.py`) et la bibliothèque des fiches (`appareils/fiches/`). Il nourrit le cockpit Maison de la tablette ; pas encore d'outil pour le cerveau.
- `plex_play` au salon passe par l'appli Plex du Freebox Player, pilotée écran par écran par ADB (`plex_android.py`, transport `androidtv.adb_command` de Home Assistant) ; dans la chambre, par Infuse sur l'Apple TV.
- `freebox` : l'API de la box (programme télé, téléchargements, enregistrements) et le changement de chaîne dans Free TV par ADB. Rangé au cinéma parce que c'est son usage aujourd'hui ; la partie configuration du réseau ira au module réseau quand elle existera.
- `streaming` : Netflix, Prime Video, Disney+ et HBO Max dans une fenêtre de l'interface (Chromium avec Widevine, posé sous l'interface).

### Communication

| Module | Outils | Fichiers actuels |
|---|---|---|
| **Messages** | `gmail`, **`mails_lire`**, **`agenda_lire`** (en fond, 19/12), `whatsapp`, `social`, **`dialogue_ia`**, **`notifier`**, **`contacts`**, **`messageries`** | `mail_tools`, `whatsapp_tools`, `social_tools`, `dialogue_tools`, `ntfy_tools`, `contacts_tools`, `messageries_tools` |
| **Agenda** | `agenda`, `remind`, **`routines`** (routines programmées, 2/11) | `mail_tools`, `reminder_tools`, `routines_tools` |
| **Automatisations** (étape 8B, coupé par défaut) | **`automatisations`** | `outils` (+ `automatisation/` : déclencheurs, modèle, exécution, planificateur, sources) |

- `automatisations` (17/11, étape 8B) : une tâche que Jarvis fait seul (déclencheur `cron:`, `interval:`, `date:` ou `evenement:`, action phrase ou outil, destination voix, notification, écran ou aucune) ; la liste de tout ce qui est planifié (routines, rappels, minuteurs compris). Son module est coupé tant que le réglage `veilleur.automatisations` (JARVIS_AUTOMATISATIONS) est faux.
- `dialogue_ia` : Jarvis converse à voix haute avec une autre IA ; ce qu'elle dit est une donnée, jamais un ordre.
- `contacts` (2/11, repris de Cindy) : le carnet de contacts (numéros, e-mails, groupe, notes courtes), hors dépôt dans `~/.local/share/jarvis/contacts.json` ; recherche floue, `resoudre` (« écris à maman ») utilisé par `gmail` et `whatsapp`, import et export vCard, doublons, fusion et suppression avec l'accord du propriétaire. Les proches restent dans `people`.
- `messageries` (3/11, repris de Cindy) : l'état des bots Telegram et Discord (`core/jarvis_core/messageries/`), en lecture seule. Les bots ne répondent qu'au propriétaire ; un message reçu est une demande distante (tour du téléphone, aucune action critique) et ses demandes d'accord y ont des boutons Oui / Non liés à la file d'accords unique.

### Dev

| Module | Outils | Fichiers actuels |
|---|---|---|
| **Projets** | `github_status`, `open_project`, `project_brief`, `project_diagram`, `project_diagrams`, **`dev_run`**, **`dev_servers`**, **`improve`**, **`projets_brief`**, **`atelier`** | `dev_tools`, `dev_protocol_tools`, `improve_tools`, `projets_tools`, `atelier_tools` (+ `ameliorations.py`, `pile_dev.py`, `ressources.py`) |
| **Production** | `vps`, **`vps_lire`**, `deploy`, `vps_health`, `app_tour` | `dev_tools`, `projets_tools`, `hostinger_tools`, `deployed_tools` |
| **Sessions et agents** | `studio`, `orchestrateur`, `coding_agents`, `sandbox`, `autark`, **`hermes`**, **`claude_prompt`**, `mission`, `forge` | `studio_tools`, `orchestrateur_tools`, `agents_tools`, `sandbox_tools`, `autark_tools`, `hermes_tools`, `notes_tools`, `missions_tools`, `forge_tools` |
| **Finance** (IchiVol, lecture seule) | `ichivol` | `trading_tools` |

- `dev_run` : une commande de développement sûre (cloner un dépôt du propriétaire, installer, tester, `git fetch`/`pull`/`status`) dans `~/Projects/<projet>`, sans mot de passe.
- `projets_brief` : le brief détaillé des projets qui tournent (304, IchiVol, Autark), en fenêtres : requêtes, canaux, agents, répétitions, coûts et recettes, classement, spécialités, impressions des agents, passages ; portefeuilles virtuels et moteur d'IchiVol ; erreurs, clés suspectes, dépôt local et CI.
- `vps_lire` : le VPS lu sans mot de passe (clé SSH, liste fermée de commandes de lecture) : état, conteneur, unité systemd, erreurs, projets de /opt, disque.
- `dev_servers` : les serveurs de dev des projets ; réutilise ce qui tourne, sinon en démarre un sur un port libre.
- `claude_prompt` : un prompt complet pour Claude Code, rangé dans Obsidian et copié.
- `improve` : la boucle d'amélioration (CDC §4.5) ; analyse de 304NotModified par SSH (lecture seule, agrégats seulement), rapport et registre des propositions dans Obsidian, « valide P2 » → `studio` task en mode protégé.

### Mémoire

| Module | Outils | Fichiers actuels |
|---|---|---|
| **Mémoire** | `note_write`, `note_read`, `note_search`, `memoire_retenir`, et `palace_query` (MemPalace, serveur MCP séparé) | `notes_tools`, `memoire_tools`, `palace` |
| **Connaissances** (17/11, coupé par défaut : `connaissances.actif`) | `connaissances`, `connaissances_ajouter` | `outils` (`memoire/connaissances/`) |
| **Graphe** (13/12, plein écran au PC, propriétaire seul) | `graphe` | `graphe_tools`, `stockage` (`memoire/graphe/`) |

L'essentiel de la mémoire n'est pas un outil mais le corps : le fil de conversation, les résumés de session, la capture automatique des décisions et le réveil (`brain/fil.py`, `docs/memoire-de-jarvis.md`, cahier des charges §5.8).

### Famille et école

| Module | Outils | Fichiers actuels |
|---|---|---|
| **Personas et proches** | `persona`, `people`, `persona_cards`, **`carnet`**, **`recette`**, **`seance`**, **`minuteur`** | `persona_tools`, `recette_tools`, `seance_tools`, `minuteur_tools` |
| **École** (Ingrid et Ève) | `revision`, `quiz` | `school_tools`, `programme` |

- `recette` : la séance guidée de Gaston, phase par phase (voir `personas-mark1.md`).

### Satellites

| Module | Outils | Fichiers actuels |
|---|---|---|
| **Satellite du salon** (Raspberry Pi) | **`satellite`**, **`pieces`**, **`pi`** | `satellite_tools`, `pi_tools` (+ `satellite.py`, `routage.py`, `salon_ingest.py`, `salon_gateway.py`, `devices.py`) |
| **Appareils Android** (la tablette murale, 2/11) | **`android`**, **`tablette`** | `android_tools`, `tablettes_tools` (+ `omarchy/bin/jarvis-tablette-kiosque`, `tablette.py`) |
| **Registre des satellites** (4/11) | **`satellites`** | `satellites_tools` (+ `devices.py`, `routage.py`) |

- `satellite` : l'état réel du Pi, sa caméra et son journal dans une fenêtre de l'interface, sans adresse ni jeton.
- `pieces` (14/10) : le routage des capacités par pièce (`routage.py`) — qui fait quoi dans chaque pièce, et dire une phrase dans une pièce ; la pièce d'un satellite est son étiquette.
- `pi` : clé SSH dédiée, commandes, sudo et copie d'un projet vers le Pi.
- `android` (2/11, repris de Cindy) : les appareils Android branchés en ADB, d'abord la tablette Samsung SM-T550 qui servira d'écran mural. Lecture (appareils, état, applis, capture montrée dans l'interface sans être gardée) et gestes d'une liste fermée (lancer, toucher, glisser, taper, touche) ; jamais d'installation ni de shell libre, aucun geste sur une télé Android (les télés restent à `tv_app`, `plex_play`, `freebox`). `jarvis-tablette-kiosque` (à blanc, `--appliquer`) garde l'écran allumé en charge et ouvre le navigateur en plein écran.
- `tablette` (4/11) : les tablettes connectées par l'application Jarvis (`tablette.py`) ; la liste de leurs applications et en ouvrir une sur la tablette qui parle, leur diagnostic, relancer l'application. Rien installé ni désinstallé, aucun réglage touché.
- `satellites` (4/11) : le registre de TOUS les satellites qui s'enregistrent auprès de Jarvis (`devices.py`, gardé dans `~/.config/jarvis/satellites.json` d'un démarrage à l'autre) ; liste (type, pièce, en ligne, dernier signe de vie, capacités) et diagnostic (registre, présence au dernier balayage du réseau, examen propre au type, problèmes trouvés). Lecture seule, sans nouvelle sonde ni adresse.
- Hors outils, côté Core : la parole du Pi arrive en WAV (`salon_ingest.py`), le registre des appareils reçoit les annonces et les capacités (`devices.py`, lecture seule), et la passerelle des sessions Claude relaie quatre gestes sûrs (`salon_gateway.py`).

### Monde

| Module | Outils | Fichiers actuels |
|---|---|---|
| **Monde** (le monde extérieur, 14/10) | **`monde`**, **`actus`**, **`watch`**, **`monde_lire`**, **`actus_lire`** (en fond, 19/12) | `monde_tools`, `actus_tools`, `watch_tools` (+ paquet `osint/` : `reseau.py`, `cache.py`, `lieux.py`, `sources/`) |
| **Veille** (menaces sur les domaines, les adresses et le réseau, 21/12) | **`menaces`** | `veille_tools` |

- Lectures de fond (19/12) : `mails_lire`, `agenda_lire`, `actus_lire`, `monde_lire`, `diagnostic_lire`, `machine_lire` rendent du texte sans fenêtre, sans envoi ni écriture, pour les missions seulement (`canaux = ["mission"]` dans leur manifeste, appliqué par `modules.decision`).
- `monde` : séismes (USGS), catastrophes en cours (GDACS), feux vus par satellite (NASA FIRMS), avions autour d'un lieu (adsb.lol), et le résumé de la nuit pour le brief du matin. Sources publiques sans clé, liste blanche d'hôtes, chaque réponse dit sa source et son heure. Repris de l'audit d'OSIRIS (`/mnt/project-files/jarvis-osiris-vision/`), réécrit ici. Lecture seule ; la maison est réglée à la main (`~/.config/jarvis/monde.json`), jamais par géolocalisation IP.
- `actus` (19/10) : les actualités du brief (presse RSS, vidéos YouTube publiques, Hacker News, dépôts GitHub, notifications Facebook et LinkedIn lues sans rien cliquer).
- `watch` (19/10) : regarder une vidéo en ligne, compétence /watch (bradautomates/claude-video) copiée et auditée dans `omarchy/skills/watch/`. Images datées et transcription rendues au cerveau ; yt-dlp épinglé, jamais de cookie du navigateur, Gemini et transcription cloud coupés (WhisperX en local), dossier de travail supprimé après chaque analyse.
- `menaces` (21/12) : la vue Veille. Lecture seule des appareils inconnus, des journaux SSH, des certificats publics, du catalogue KEV et de Zeek s'il est là. Les fuites d'identifiants ne partent que si le réglage est ouvert. Jarvis propose, rien n'est bloqué. L'outil s'appelle `menaces` : `veille` est déjà l'écoute de Jarvis.

## Ce qui reste dans le Core (pas dans le MCP)

Ce ne sont pas des outils appelés par le moteur, mais le corps lui-même :
- la boucle de conversation, l'écoute et la voix : `desktop/agent.py`, `desktop/stt.py`, `voice/` (dont la voix en flux continu, `voice/flux.py`) ;
- la mémoire continue : `brain/fil.py` (fil, résumés, capture, réveil) ;
- le fastpath : `desktop/fastpath.py` ;
- le veilleur d'initiative : `desktop/proactive.py`, qui devient la source des évènements ;
- l'arrivée des satellites : `salon_ingest.py`, `salon_gateway.py`, `devices.py` ;
- les garde-fous : `owner_gate`, `project_policy`, `pwgate`, `memory_guard`, `command_impact` ; ils restent hors de portée de Claude.

## Ce que l'inventaire révèle

- **Des doublons à fusionner** pendant le découpage :
  - `camera_show` et `camera_live` ouvrent le même flux ;
  - `system_status` et `system_monitor` font presque la même chose ;
  - `omarchy` (sous-commandes à la main) et `omarchy_run` (catalogue complet) aussi ;
  - le son est réparti sur cinq outils (`sound`, `audio`, `volume`, `media`, `audio_mode`).

  **Fait le 13/10** : `camera_show` → `camera_live` ; `system_status` → `system_monitor` (`ecran` false = la ligne d'état, rien à l'écran) ; `omarchy` → `omarchy_run` (verrouillage sans accord, liste fermée si le catalogue est muet, `critique.exiger` inchangé pour reboot, shutdown, logout) ; `audio`, `volume`, `media` → `sound` (actions volume, lecteur, sorties). `audio_mode` reste à part (casque ou salon). 112 → 106 outils ; `_smoke_doublons` vérifie que chaque ancienne action reste faisable.
- **Les fichiers ne suivent pas les destinations.** `desktop_plus_tools.py` mélange 15 outils de huit modules différents (mains, Omarchy, son, soi, système, réseau, interface, vision ; « six » dans la première version, recompté sur le code le 13/10). Le découpage en modules est donc surtout un rangement : le code des outils change peu.
- **WhatsApp** reste un module, mais les alertes passent à **ntfy** (un outil `notifier` à ajouter dans Communication).
- **Les nouvelles destinations de Mark 1** n'en sont pas toutes au même point. Satellites existe (le Pi du salon). Réseau a `network_scan` et la Freebox par son API ; la configuration du réseau reste à faire. Atelier part de rien. Sécurité et véhicules partent de rien.
- **La gestion des sessions Claude** voulue pour les satellites a déjà son premier morceau : la passerelle `salon_gateway.py` (dire, notifier, lire l'état, proposer une consigne jamais exécutée d'office). Pour lancer et suivre des sessions, elle s'appuiera sur `coding_agents` (agents Claude Code ouverts dans VS Code), `studio` et `orchestrateur`.

## Règle de chargement : jamais tout d'un trait

Demandée par samir le 13/10/2026. Aujourd'hui, `agent_sdk.py` donne à Claude les 106 outils et une très longue consigne qui les décrit tous, à chaque session. Dans Mark 1, le chargement se fait par étages :

1. **Socle toujours chargé** : une poignée d'outils (afficher, mémoire, son) et un outil « ouvrir une destination ».
2. **Modules à la demande** : ouvrir une destination active ses modules ; le serveur MCP signale que la liste d'outils a changé ; on referme au changement de sujet.
3. **Compétences à la demande** : la consigne actuelle est découpée en une compétence par module ; seule la description courte est lue d'avance.
4. **Code importé au premier usage** : les modules lourds (caméra, mediapipe, FreeCAD) ne s'importent qu'à leur premier appel.
5. **Fastpath d'abord** : les ordres simples ne chargent ni le moteur ni les outils.

À vérifier pendant le chantier : si l'Agent SDK propose, comme Claude Code, la recherche d'outils MCP différés, s'appuyer dessus en plus.
