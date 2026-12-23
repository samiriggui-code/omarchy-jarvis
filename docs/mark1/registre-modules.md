# Registre des modules du MCP Jarvis

Fichier GÉNÉRÉ par `python -m jarvis_core.socle.registre.modules --markdown` (depuis `core/`) à partir des manifestes `core/jarvis_core/modules/<destination>/<module>/module.toml` (lus par `socle/registre/modules.py`) : ne pas l'éditer à la main. Le registre décrit, vérifie et décide (interrupteurs des modules). Les actions critiques sont gardées dans le code des outils par `socle/securite/critique.py`. Cahier des charges §5.2, §5.3 et §5.5 ; inventaire : `modules-mcp-mark1.md`.

**9 destinations, 31 modules, 143 outils** (dans le code : 143) : 70 en lecture, 63 en action, 10 critiques.

Interrupteurs (3/11) : chaque module se coupe dans la page Paramètres (carte « Modules », section `[modules]` de jarvis.toml), sauf les **essentiels** : `interface`, `son`, `soi`, `memoire`, `personas`. Un module coupé disparaît des serveurs MCP au tour suivant, des missions et de l'accès MCP ; `decision()` est la seule fonction qui rassemble registre et état, sans remplacer aucun garde-fou du code des outils.

Niveaux (§5.3, d'après ce que fait le code de l'outil, son action la plus forte ; prudent quand c'est ambigu) : **lecture** = consulte et montre, rien ne change hors de l'interface ; **action** = change quelque chose, avec les garde-fous existants ; **critique** = production, alimentation d'une machine, accès physique, réseau ou système en root, identités ; voix **et** visage du propriétaire (`critique`).

## Vue d'ensemble

| Destination | Modules | Outils | Lecture | Action | Critique |
|---|---|---|---|---|---|
| Corps | 5 | 36 | 23 | 11 | 2 |
| Bureau | 4 | 27 | 12 | 13 | 2 |
| Maison | 5 | 14 | 6 | 5 | 3 |
| Communication | 3 | 13 | 4 | 9 | 0 |
| Dev | 4 | 25 | 10 | 13 | 2 |
| Mémoire | 3 | 7 | 3 | 4 | 0 |
| Famille et école | 2 | 9 | 5 | 4 | 0 |
| Satellites | 3 | 6 | 2 | 3 | 1 |
| Monde | 2 | 6 | 5 | 1 | 0 |
| **Total** | **31** | **143** | **70** | **63** | **10** |

## Garde-fous

| Garde-fou | Ce qu'il garantit |
|---|---|
| `owner_gate` | accord explicite dit APRÈS la demande, vérifié par le Core (socle/securite/owner_gate.py) : voix reconnue d'un adulte du foyer, ou texte tapé ; jeton à usage unique, 2 minutes |
| `project_policy` | projet protégé (socle/securite/project_policy.py) : phrase « je confirme le déploiement de » suivie du projet, pour ce commit, ou diff contrôlé et branche de travail |
| `pwgate` | mot de passe tapé par le propriétaire dans la fenêtre de l'interface (socle/securite/pwgate.py), jamais vu du cerveau |
| `sudo_terminal` | mot de passe sudo tapé par le propriétaire dans un terminal ouvert à l'écran |
| `command_impact` | commande classée (destructive ou non) et journalisée (socle/securite/command_impact.py) |
| `memory_guard` | texte nettoyé avant d'entrer en mémoire : secrets masqués, lignes d'injection retirées (socle/securite/memory_guard.py) |
| `enfant` | refusé si un enfant parle ou pendant un dialogue avec une autre IA (`_child()`, socle/util/_proc.py) |
| `dialogue_ia` | verrouillé pendant un dialogue avec une autre IA (`ai_dialogue.active()`) |
| `critique` | action critique (socle/securite/critique.py) : refusée depuis une session distante ; visage du propriétaire reconnu à la caméra du Core depuis moins de 60 s (JARVIS_CRITIQUE_VISAGE_S), PUIS accord owner_gate ; JARVIS_CRITIQUE_VISAGE=0 = accord vocal seul |
| `visage` | visage de la personne reconnu à la caméra (FACE_SUCCESS au bon prénom) |
| `liste_fermee` | seules passent les sous-commandes, commandes ou domaines d'une liste fermée |
| `confirme_modele` | confirmation posée par le modèle lui-même (paramètre), NON vérifiée par le Core |
| `distance` | refusé depuis une session distante (passerelle des sessions Claude), sans visage exigé |

## Outils critiques : où en sont les garde-fous

La cible §5.3 est la voix **et** le visage du propriétaire, jamais à distance : `socle/securite/critique.py` (garde-fou `critique`) l'applique depuis le 13/10. « pour : … » = le visage n'est exigé que pour ces actions de l'outil (les autres sont des lectures ou des actions).

| Outil | Module | Garde-fous actuels | Voix | Visage | Pourquoi critique |
|---|---|---|---|---|---|
| `face_enroll` | Vision | `enfant`, `visage` (réenregistrement d'un profil existant), `critique` (dès que le propriétaire a un visage), `owner_gate` (première installation : accord vocal seul) | oui | pour : réenregistrement d'un profil existant ; dès que le propriétaire a un visage | critique par prudence : crée ou remplace un visage et une voix, ceux-là mêmes qui ouvriront les actions critiques ; visage du propriétaire + son accord, sauf tant qu'aucun visage du propriétaire n'existe |
| `voice_enroll` | Vision | `enfant`, `visage`, `owner_gate` (accord du propriétaire, après le bon visage) | oui | oui | critique par prudence : remplace l'empreinte vocale qui rend un accord valable (owner_gate) ; visage de la personne exigé, mais aucun accord vocal du propriétaire |
| `omarchy_run` | Omarchy | `enfant` (hors thème, toggle, rappel, capture, menu, version, verrouillage), `liste_fermee` (catalogue `omarchy commands`, liste fermée s'il est muet), `command_impact`, `critique` (familles système (dont reboot, shutdown, logout) ou commande destructive ; pas system lock), `sudo_terminal` (commandes administrateur) | oui | pour : familles système (dont reboot, shutdown, logout) ou commande destructive ; pas system lock | critique par prudence : installe, supprime, met à jour, touche aux disques et à l'alimentation (absorbe l'outil omarchy le 13/10 : thème, rappel, capture, verrouillage) |
| `terminal` | Mains | `enfant`, `command_impact`, `confirme_modele` (commande destructive), `pwgate` (chaque commande) | **non** | **non** | commande shell libre : peut changer le réseau ou le système ; seul garde-fou fort : le mot de passe |
| `house_command` | Home Assistant | `liste_fermee` (domaines light, switch, fan, cover, climate, media_player, scene, script), `critique` (cover, lock, alarm_control_panel, script) | oui | pour : cover, lock, alarm_control_panel, script | scindé par domaine : lumières, prises, climat, médias, scènes = action sans accord ; `cover` (portail, garage, volets), `lock`, `alarm_control_panel`, `script` = critique |
| `house_service` | Home Assistant | `liste_fermee` (mêmes domaines), `critique` (cover, lock, alarm_control_panel, script) | oui | pour : cover, lock, alarm_control_panel, script | service libre sur une entité : même scission par domaine que house_command |
| `plex_server` | Cinéma | `enfant` (on, off, restart), `critique` (on, off, restart) | oui | pour : on, off, restart | alimentation du serveur ProLiant par l'iLO (allumer, éteindre, redémarrer) |
| `vps` | Production | `enfant` (restart), `critique` (restart) | oui | pour : restart | status et logs en lecture ; restart redémarre un conteneur de production |
| `deploy` | Production | `enfant`, `critique` (projet protégé), `project_policy` (projet protégé), `critique` (projet non protégé) | oui | pour : projet protégé ; projet non protégé | met en production (git pull, reconstruction des conteneurs) ; visage du propriétaire puis sa parole |
| `pi` | Satellite du salon | `enfant`, `pwgate` (cle et sudo : mot de passe du Pi), `command_impact` (commande), `critique` (commande qui n'est pas une lecture évidente) | oui | pour : commande qui n'est pas une lecture évidente | commandes sur une autre machine (dont sudo) et copie d'un projet ; « commande » : lecture libre, le reste critique (copier n'a pas d'accord : il ne fait qu'écraser le dossier du projet sur le Pi) |

## Corps

### Interface (`interface`)

Composer ce que Jarvis montre dans son interface : fenêtres, récits, diagrammes, vidéos, décor.

**Essentiel**, ne se coupe pas : Jarvis s'affiche par ce module (fenêtres, ranger, fermer) : sans lui, plus rien à l'écran.

| Outil | Risque | Garde-fous | Socle | Note |
|---|---|---|---|---|
| `display` | lecture | aucun | oui |  |
| `ambiance` | lecture | aucun |  | change seulement le décor de l'interface (image Wikipédia ou image locale) |
| `documentary` | lecture | aucun |  |  |
| `diagram` | lecture | aucun |  |  |
| `artefact` | action | `enfant` (new, edit) |  | fait générer une page par Claude et l'écrit sur le disque (ouverte en bac à sable) |
| `afficher_artefact` | action | `enfant` (création) |  | écrit une page sur le disque et l'affiche en bac à sable, sans réseau ni action possible |
| `youtube_play` | lecture | aucun |  |  |
| `player` | lecture | aucun |  | lit un fichier ou un dossier local dans l'interface |
| `flight_map` | lecture | aucun |  |  |
| `affichage` | action | `enfant` (ranger, fermer, déplacer) | oui | range, ferme ou agrandit des fenêtres (y compris sur les bureaux du PC) |
| `sentinelle` | lecture | aucun |  |  |

### Vision (`vision`)

Voir par la caméra : photo, direct, objets, et reconnaître qui est là.

| Outil | Risque | Garde-fous | Socle | Note |
|---|---|---|---|---|
| `camera_look` | lecture | aucun |  |  |
| `camera_live` | lecture | aucun |  | absorbe camera_show (13/10) |
| `object_focus` | lecture | aucun |  |  |
| `camera_scan` | lecture | aucun |  |  |
| `scan_boxes` | lecture | aucun |  |  |
| `camera_memory` | lecture | aucun |  |  |
| `who_is_there` | action | aucun |  | prudent : déclare l'interlocuteur reconnu, ce qui change les règles enfant/adulte appliquées ensuite |
| `face_enroll` | critique | `enfant`, `visage` (réenregistrement d'un profil existant), `critique` (dès que le propriétaire a un visage), `owner_gate` (première installation : accord vocal seul) |  | critique par prudence : crée ou remplace un visage et une voix, ceux-là mêmes qui ouvriront les actions critiques ; visage du propriétaire + son accord, sauf tant qu'aucun visage du propriétaire n'existe |
| `voice_enroll` | critique | `enfant`, `visage`, `owner_gate` (accord du propriétaire, après le bon visage) |  | critique par prudence : remplace l'empreinte vocale qui rend un accord valable (owner_gate) ; visage de la personne exigé, mais aucun accord vocal du propriétaire |

### Son (`son`)

Le son du PC et de la maison : ce qui joue, volume, lecteur, sorties, casque ou salon.

**Essentiel**, ne se coupe pas : couper le son, le volume et le casque : il faut toujours pouvoir faire taire la maison.

| Outil | Risque | Garde-fous | Socle | Note |
|---|---|---|---|---|
| `sound` | action | aucun | oui | ce qui joue, tout couper, bande-son, volume, lecteur, sorties (absorbe audio, volume, media le 13/10) |
| `audio_mode` | action | aucun |  |  |

### Soi (`soi`)

Jarvis se présente : qui il est, ce qu'il sait faire, ses évolutions, le brief, la veille, ce qui s'est passé.

**Essentiel**, ne se coupe pas : veille, accords, limite d'usage et Paramètres : c'est par lui qu'on rallume un module à la voix.

| Outil | Risque | Garde-fous | Socle | Note |
|---|---|---|---|---|
| `self_overview` | lecture | aucun |  |  |
| `capabilities` | lecture | aucun |  |  |
| `presentation` | action | aucun |  | la présentation publique (l'ancien brief, tout masqué) ; note dans Obsidian pendant la visite (sans memory_guard aujourd'hui) |
| `brief` | lecture | aucun |  | le brief personnel du matin et du soir (privé, refusé pendant une présentation) |
| `diagnostic` | lecture | aucun |  | Jarvis relit son journal : anomalies et décisions à prendre (gardé dans Obsidian) |
| `jarvis_updates` | lecture | aucun |  |  |
| `veille` | action | aucun | oui | change l'écoute de Jarvis (seul son nom le réveille) |
| `evenements` | lecture | aucun |  | ce que les modules ont signalé d'eux-mêmes (réseau, Plex, missions) ; les annonces passent par le veilleur du bureau, jamais par l'outil |
| `journee` | lecture | aucun |  | le brief de la journée : le rapport du soir (rapport.py) relu et montré en fenêtres |
| `accords` | lecture | aucun |  | la file d'accords unique (brain/accords.py) : ce qui attend l'accord du propriétaire, qui a tranché et sur quel canal ; n'accorde rien |
| `limite_usage` | action | `enfant` (annuler) |  | la limite d'usage du compte (brain/limite_usage.py) : état, et annuler la reprise automatique |
| `parametres` | action | `enfant` (module), `owner_gate` (module), `enfant` (regler), `owner_gate` (regler), `enfant` (regler_appareil), `owner_gate` (regler_appareil) |  | ouvre et parcourt le panneau Paramètres, lit les réglages et les modules ; coupe ou rallume un module (jamais un essentiel) ; change un réglage avec l'accord du propriétaire (jamais la section Sécurité), une clé seulement présente ou absente |
| `diagnostic_lire` | lecture | aucun |  | en fond : les anomalies des services de Jarvis (72 h au plus), sans fenêtre ; ni historique ni note |

### Scène (`scene`)

Piloter les fenêtres du HUD rangées en tuiles : lister, montrer, replier, fermer, agrandir, placer, grouper, épingler.

| Outil | Risque | Garde-fous | Socle | Note |
|---|---|---|---|---|
| `scene` | action | `enfant` (tout sauf lister) |  | range et ferme les fenêtres du HUD (jamais celles du bureau) ; le navigateur sur un autre bureau seulement si l'interlocuteur l'a demandé |


## Bureau

### Omarchy (`omarchy`)

Piloter le bureau Omarchy : commandes, applis, liens, notifications, bureaux.

| Outil | Risque | Garde-fous | Socle | Note |
|---|---|---|---|---|
| `omarchy_commands` | lecture | aucun |  |  |
| `omarchy_run` | critique | `enfant` (hors thème, toggle, rappel, capture, menu, version, verrouillage), `liste_fermee` (catalogue `omarchy commands`, liste fermée s'il est muet), `command_impact`, `critique` (familles système (dont reboot, shutdown, logout) ou commande destructive ; pas system lock), `sudo_terminal` (commandes administrateur) |  | critique par prudence : installe, supprime, met à jour, touche aux disques et à l'alimentation (absorbe l'outil omarchy le 13/10 : thème, rappel, capture, verrouillage) |
| `shell_plugin` | action | aucun |  | pilote les plugins de la barre (Bluetooth, nuit, notifications…) |
| `list_apps` | lecture | aucun |  |  |
| `open_app` | action | aucun |  |  |
| `open_url` | action | aucun | oui | prudent : ouvre une page dans le navigateur du PC (hors interface) |
| `notify` | lecture | aucun | oui | affiche une notification, rien d'autre |
| `notifications_read` | lecture | aucun |  |  |
| `movie_mode` | action | aucun |  |  |
| `appli` | action | `enfant` (service, theme, enregistrer), `owner_gate` (démarrer, arrêter, redémarrer un service utilisateur) |  | lance et pilote les applis d'Omarchy, imprime, gère les services utilisateur (jamais jarvis-core) |
| `bureaux` | lecture | aucun |  |  |

### Mains (`mains`)

Agir sur le PC comme une personne : fenêtres, écran, presse-papiers, clavier et souris, terminal, navigateur.

| Outil | Risque | Garde-fous | Socle | Note |
|---|---|---|---|---|
| `window` | action | `enfant` (close_all), `owner_gate` (close_all) | oui |  |
| `screen_look` | lecture | aucun | oui |  |
| `clipboard` | action | aucun |  |  |
| `computer` | action | `enfant`, `pwgate` (clavier interdit pendant une saisie de mot de passe) |  | prudence : clavier et souris dans la session ; sans mot de passe ni paiement, sudo reste bloqué |
| `terminal` | critique | `enfant`, `command_impact`, `confirme_modele` (commande destructive), `pwgate` (chaque commande) |  | commande shell libre : peut changer le réseau ou le système ; seul garde-fou fort : le mot de passe |
| `search_open` | action | aucun |  | prudent : ouvre une recherche dans le navigateur du PC |
| `browser` | action | `enfant`, `owner_gate` (clic qui envoie ou publie), `owner_gate` (Entrée) |  | démarches et formulaires ; jamais de mot de passe ni de carte |

### Système (`systeme`)

La santé de la machine : processeur, mémoire, disque, Docker, sécurité, consommation des agents IA.

| Outil | Risque | Garde-fous | Socle | Note |
|---|---|---|---|---|
| `system_monitor` | lecture | aucun |  | absorbe system_status (ecran false : une ligne, rien à l'écran) le 13/10 |
| `machine_lire` | lecture | aucun |  | en fond : CPU, mémoire, disque, températures, programmes les plus gourmands, sans fenêtre |
| `docker_view` | lecture | aucun |  |  |
| `security_check` | lecture | aucun |  |  |
| `ai_usage` | lecture | aucun |  |  |

### Bureautique (`bureautique`)

Rédiger des courriers (Word, PDF), tenir des tableaux (Excel), faire des présentations (PowerPoint) et lire les fichiers et documents du disque.

| Outil | Risque | Garde-fous | Socle | Note |
|---|---|---|---|---|
| `document` | action | aucun |  |  |
| `spreadsheet` | action | aucun |  |  |
| `diaporama` | action | `liste_fermee` (images sous ~/Pictures, ~/Downloads, ~/Documents, ~/Projects) |  | écrit un .pptx dans ~/Documents/Jarvis ; open l'ouvre par appli (Impress), posé dans l'interface |
| `lire_fichier` | lecture | `enfant`, `liste_fermee` (dossiers permis) |  | lecture seule : texte, PDF (pas d'OCR : un scan est dit tel quel), tableurs .xlsx/.ods/.csv, Word .docx ; jamais les fichiers de secrets ; clés masquées ; contenu rendu comme une donnée ; servi aux missions |


## Maison

### Home Assistant (`home_assistant`)

La maison simple par Home Assistant : appareils, états, ordres allumé/éteint.

| Outil | Risque | Garde-fous | Socle | Note |
|---|---|---|---|---|
| `house_devices` | lecture | aucun |  |  |
| `house_command` | critique | `liste_fermee` (domaines light, switch, fan, cover, climate, media_player, scene, script), `critique` (cover, lock, alarm_control_panel, script) |  | scindé par domaine : lumières, prises, climat, médias, scènes = action sans accord ; `cover` (portail, garage, volets), `lock`, `alarm_control_panel`, `script` = critique |
| `house_service` | critique | `liste_fermee` (mêmes domaines), `critique` (cover, lock, alarm_control_panel, script) |  | service libre sur une entité : même scission par domaine que house_command |
| `home_overview` | lecture | aucun |  |  |

### Cinéma (`cinema`)

Films, séries et télé : Plex, applis des télés, Freebox, streaming, serveur Plex.

| Outil | Risque | Garde-fous | Socle | Note |
|---|---|---|---|---|
| `plex_play` | action | aucun |  |  |
| `plex_search` | lecture | aucun |  |  |
| `plex_library` | lecture | aucun |  |  |
| `tv_app` | action | aucun |  |  |
| `plex_server` | critique | `enfant` (on, off, restart), `critique` (on, off, restart) |  | alimentation du serveur ProLiant par l'iLO (allumer, éteindre, redémarrer) |
| `freebox` | action | `enfant` (téléchargements), `owner_gate` (telecharger) |  | téléchargements de la box ; la configuration du réseau n'existe pas encore (elle sera critique) |
| `streaming` | action | `enfant` (ouvrir) |  |  |

### Réseau (`reseau`)

Voir le réseau local : appareils, adresses, ports.

| Outil | Risque | Garde-fous | Socle | Note |
|---|---|---|---|---|
| `network_scan` | lecture | aucun |  | balayage actif du réseau local, sans rien y changer |

### Météo (`meteo`)

Les prévisions météo fiables.

| Outil | Risque | Garde-fous | Socle | Note |
|---|---|---|---|---|
| `weather` | lecture | aucun | oui |  |

### Appareils (`appareils`)

L'inventaire des appareils de la maison et leurs fiches : ce qu'est chaque appareil, ce que Jarvis peut en faire.

| Outil | Risque | Garde-fous | Socle | Note |
|---|---|---|---|---|
| `maison` | action | `enfant` (agir), `owner_gate` (agir), `liste_fermee` (lire, fiche, etat, ouvrir, aller, defiler, retour, fermer, agir) |  | lit le cockpit Maison (appareils, fiches, boutons, sans adresse ni nom réseau), y navigue à l'écran et se sert de ses boutons : les commandes de tablette_maison.commande, liste fermée, jamais un domaine critique |


## Communication

### Messages (`messages`)

Lire et envoyer : mails, WhatsApp, réseaux sociaux, dialogue avec une autre IA, et le carnet de contacts.

| Outil | Risque | Garde-fous | Socle | Note |
|---|---|---|---|---|
| `gmail` | action | `enfant`, `owner_gate` (send, reply) |  |  |
| `mails_lire` | lecture | `enfant` |  | en fond : inbox, search, read sans fenêtre ; ne sait pas envoyer, ne marque rien comme lu |
| `agenda_lire` | lecture | aucun |  | en fond : les évènements de l'agenda sans fenêtre (iCal, lecture seule par nature) |
| `whatsapp` | action | `enfant` (message, call, read), `owner_gate` (envoi d'un message), `owner_gate` (appel) |  |  |
| `notifier` | action | `enfant` |  | téléphone du propriétaire par ntfy ; inactif tant que JARVIS_NTFY_URL n'est pas réglé ; texte filtré par la garde mémoire |
| `messageries` | lecture | aucun |  | état des bots Telegram et Discord (jarvis_core/messageries/) ; les bots ne répondent qu'au propriétaire, chaque message est une demande distante (critique.signaler_distant) ; n'envoie rien |
| `social` | action | `enfant` |  | prépare la publication ; le clic « Publier » passe par browser, donc par owner_gate |
| `dialogue_ia` | action | `enfant` (start), `pwgate` (partage du code avec l'autre IA) |  |  |
| `contacts` | action | `enfant` (ajouter, modifier, supprimer, fusionner, importer, exporter), `owner_gate` (supprimer), `owner_gate` (fusionner), `liste_fermee` (import vCard) |  | carnet hors dépôt (~/.local/share/jarvis/contacts.json, 0600) ; journal sans données (compteurs) ; masqué en tournage ; resoudre sert à gmail et whatsapp ; les proches restent dans people |

### Agenda (`agenda`)

L'agenda, les rappels à l'heure dite et les routines programmées.

| Outil | Risque | Garde-fous | Socle | Note |
|---|---|---|---|---|
| `agenda` | lecture | aucun |  |  |
| `remind` | action | aucun | oui |  |
| `routines` | action | `enfant` (creer, pause, reprendre, lancer, supprimer), `owner_gate` (creer (horaire relu à voix haute)), `owner_gate` (supprimer) |  | minuteur systemd utilisateur par routine (~/.config/systemd/user) ; le travail est une mission en lecture seule (brain/missions.py), après le crochet avant exécution (présentation, tournage, appel, veille) |

### Automatisations (`automatisations`)

Les tâches que Jarvis fait seul à un moment donné (cron, intervalle, date, évènement) et la vue de tout ce qui est planifié.

| Outil | Risque | Garde-fous | Socle | Note |
|---|---|---|---|---|
| `automatisations` | action | `enfant` (creer, modifier, supprimer), `owner_gate` (creer), `owner_gate` (modifier), `owner_gate` (supprimer) |  | créer, modifier, supprimer : accord du propriétaire ; une automatisation passe par la garde, origine planifiée (jamais critique, jamais d'accord) |


## Dev

### Projets (`projets`)

Les projets du propriétaire : GitHub, ouverture, brief, diagrammes, commandes et serveurs de dev.

| Outil | Risque | Garde-fous | Socle | Note |
|---|---|---|---|---|
| `github_status` | lecture | aucun |  |  |
| `open_project` | action | aucun |  | clone le dépôt s'il manque, ouvre VS Code et un terminal |
| `project_brief` | lecture | aucun |  |  |
| `project_diagram` | action | `enfant` |  | lance Claude Code en arrière-plan |
| `project_diagrams` | lecture | aucun |  |  |
| `dev_run` | action | `enfant`, `liste_fermee` (liste fermée de commandes de dev, projets du propriétaire), `command_impact` |  |  |
| `dev_servers` | action | `enfant` (ensure, stop) |  |  |
| `atelier` | action | `enfant` (pile, arreter, liberer, relancer, nettoyer, ecrire), `owner_gate` (liberer : arrêter ce qui traîne, après son oui), `owner_gate` (nettoyer : cache de construction de Docker) |  | fiche de lancement des projets (brain/pile_dev.py, pile légère déduite par brain/pile_auto.py), ce qui tourne (brain/ressources.py) ; n'arrête rien sans l'accord du propriétaire, ne supprime jamais un volume ni une image |
| `improve` | action | `enfant` (analyse, validate, reject), `memory_guard` (rapport et registre) |  | lit l'activité de 304 sur le VPS (GET, par SSH, jeton resté sur le serveur), écrit le rapport dans Obsidian ; validate lance studio task en mode protégé, jamais de déploiement |
| `projets_brief` | lecture | aucun |  | lit 304, IchiVol et Autark (SSH en lecture, API de lecture), affiche des fenêtres ; questions et commentaires des agents à l'écran seulement |

### Production (`production`)

La production : le VPS, ses conteneurs, le déploiement et la visite des applis en ligne.

| Outil | Risque | Garde-fous | Socle | Note |
|---|---|---|---|---|
| `vps` | critique | `enfant` (restart), `critique` (restart) |  | status et logs en lecture ; restart redémarre un conteneur de production |
| `vps_lire` | lecture | `liste_fermee` (commandes de lecture seulement, noms validés) |  | lecture du VPS par la clé SSH de Jarvis, sans mot de passe |
| `deploy` | critique | `enfant`, `critique` (projet protégé), `project_policy` (projet protégé), `critique` (projet non protégé) |  | met en production (git pull, reconstruction des conteneurs) ; visage du propriétaire puis sa parole |
| `vps_health` | lecture | aucun |  |  |
| `app_tour` | lecture | aucun |  |  |

### Sessions et agents (`sessions`)

Faire travailler des agents : atelier de projets, orchestrateur, agents de VS Code, bac à sable, Autark, Hermes, prompts pour Claude Code, missions en fond, forge de modules.

| Outil | Risque | Garde-fous | Socle | Note |
|---|---|---|---|---|
| `studio` | action | `enfant` (idea, search, clone, create, launch, task, research, commit, relire, corriger), `project_policy` (commits des projets protégés), `owner_gate` (commit d'un projet protégé, après le oui), `memory_guard` (mémoire du projet) |  |  |
| `orchestrateur` | action | `enfant` (adopter, lancer, pousser, stop), `project_policy`, `owner_gate` (pousser) |  | lance des sous-agents et pousse leurs branches ; pas de déploiement |
| `coding_agents` | lecture | aucun |  |  |
| `sandbox` | action | `enfant` |  | conteneur Docker jetable, tests sans réseau |
| `autark` | lecture | aucun |  |  |
| `hermes` | action | `enfant` (tache), `memory_guard` (consigne envoyée à Hermes) |  | confie une tâche à Hermes (agent local, 127.0.0.1) ; Hermes refuse lui-même les commandes dangereuses (approvals.unattended_mode: deny) |
| `claude_prompt` | action | aucun |  | écrit dans Obsidian et le presse-papiers (sans memory_guard aujourd'hui) |
| `mission` | action | `enfant` (lancer, arreter, accepter, ecarter), `owner_gate` (consigne d'une session Claude, après le oui) |  | lance une session Claude à part, en fond (§5.9) ; la mission n'a que des outils de lecture et note_write (brain/missions.py) |
| `forge` | action | `enfant` (proposer, signer, monter, retirer), `critique` (signer), `critique` (monter), `critique` (evolution (demande au superviseur)) |  | écrit un module candidat dans ~/.local/share/jarvis/forge et le teste au bac à sable (§5.4) ; un module neuf est en lecture ; signature et montée : voix + visage ; chargé seulement avec JARVIS_FORGE=1 ; evolution écrit la demande du Core pour omarchy/bin/jarvis-superviseur (signature au terminal, mot de passe) |

### Finance (`finance`)

IchiVol, l'application de trading (portefeuilles virtuels), en lecture seule.

| Outil | Risque | Garde-fous | Socle | Note |
|---|---|---|---|---|
| `ichivol` | lecture | aucun |  |  |


## Mémoire

### Mémoire (`memoire`)

Noter, relire, chercher, et retenir les décisions pour toujours.

**Essentiel**, ne se coupe pas : noter, relire et retenir : sans lui Jarvis oublie ce qu'on lui confie.

| Outil | Risque | Garde-fous | Socle | Note |
|---|---|---|---|---|
| `note_write` | action | `memory_guard` | oui |  |
| `note_read` | lecture | aucun |  |  |
| `note_search` | lecture | aucun | oui |  |
| `memoire_retenir` | action | `enfant`, `memory_guard` (écriture dans le journal) | oui |  |

Rangé ici, servi par un autre serveur MCP : `palace_query`.

### Connaissances (`connaissances`)

Chercher dans vos documents rangés sur ce PC (école, famille, maison, projets), avec leurs sources ; en ajouter avec votre accord.

| Outil | Risque | Garde-fous | Socle | Note |
|---|---|---|---|---|
| `connaissances` | lecture | aucun |  | les bases lues dépendent du rôle de qui parle : un enfant, école et famille ; un invité ou une autre IA, aucune |
| `connaissances_ajouter` | action | `enfant`, `owner_gate` |  | copie seulement l'index : le fichier d'origine n'est jamais touché ; accord du propriétaire |

### Graphe (`graphe`)

Dessiner à l'écran les liens entre les mails, les tâches, les personnes et les projets du propriétaire.

| Outil | Risque | Garde-fous | Socle | Note |
|---|---|---|---|---|
| `graphe` | action | `enfant`, `memory_guard` (textes des cartes et des liens) |  | écrit seulement dans son propre fichier (graphe.sqlite3) ; sur place, à l'écran du PC, fermé aux enfants reconnus |


## Famille et école

### Personas et proches (`personas`)

Les personnages de Jarvis, leurs carnets, les proches, et la recette guidée de Gaston.

**Essentiel**, ne se coupe pas : les voix des personnages et les proches (âges qui fixent les règles enfant) : sans lui, Jarvis resterait coincé dans un personnage.

| Outil | Risque | Garde-fous | Socle | Note |
|---|---|---|---|---|
| `persona` | action | `dialogue_ia` | oui | change de personnage, en crée un |
| `people` | action | `enfant` (âge et horaires), `enfant` (speaking) | oui | écrit les profils des proches et déclare qui parle |
| `persona_cards` | lecture | aucun |  |  |
| `carnet` | action | `dialogue_ia` |  | écrit le carnet d'un persona (programme, historique) dans ~/.config/jarvis/carnets |
| `recette` | lecture | aucun |  |  |
| `seance` | lecture | aucun |  | séance guidée de la coach : affichage et minuteur d'étape, sans effet hors du bureau |
| `minuteur` | action | aucun |  | minuteurs du chef : systemd-run --user sur ce PC, annonce par l'orbe |

### École (`ecole`)

Les révisions d'Ingrid et Ève : fiches, schémas et quiz.

| Outil | Risque | Garde-fous | Socle | Note |
|---|---|---|---|---|
| `revision` | lecture | aucun |  |  |
| `quiz` | lecture | aucun |  |  |


## Satellites

### Satellite du salon (`satellite_salon`)

Le Raspberry Pi du salon : son état réel, sa caméra, son journal, et son déploiement.

| Outil | Risque | Garde-fous | Socle | Note |
|---|---|---|---|---|
| `satellite` | lecture | aucun |  |  |
| `pieces` | action | `enfant` (dire) |  | routage des capacités par pièce (routage.py) : état par pièce, dire une phrase dans une pièce |
| `pi` | critique | `enfant`, `pwgate` (cle et sudo : mot de passe du Pi), `command_impact` (commande), `critique` (commande qui n'est pas une lecture évidente) |  | commandes sur une autre machine (dont sudo) et copie d'un projet ; « commande » : lecture libre, le reste critique (copier n'a pas d'accord : il ne fait qu'écraser le dossier du projet sur le Pi) |

### Appareils Android (`android`)

Les appareils Android branchés par ADB, d'abord la tablette murale : état, capture d'écran, lancer une appli, toucher, glisser, taper, touches.

| Outil | Risque | Garde-fous | Socle | Note |
|---|---|---|---|---|
| `android` | action | `enfant` (lancer, toucher, glisser, taper, touche), `liste_fermee` (actions et touches d'une liste fermée, commandes construites par l'outil ; jamais d'installation ni de shell libre), `liste_fermee` (aucun geste sur une télé Android (tv_app, plex_play, freebox)) |  | lecture pour appareils, etat, applis, capture (montrée dans l'interface, jamais écrite sur le disque) ; gestes par adb sur ce PC (JARVIS_ADB) ; préparation en écran mural : omarchy/bin/jarvis-tablette-kiosque |
| `tablette` | action | `liste_fermee` (applis, ouvrir, plex, etat, recharger ; seulement une appli déjà installée, trouvée dans la liste envoyée par la tablette) |  | les tablettes connectées par l'application Jarvis (tablette.py) : la liste de leurs applis, en ouvrir une sur la tablette qui parle, leur diagnostic (etat), relancer l'application Jarvis (recharger, pas Android) ; rien installé ni désinstallé, aucun réglage touché |

### Registre des satellites (`registre`)

Tous les satellites de Jarvis qui s'enregistrent auprès de lui (Pi, tablettes…) : leurs capacités, leur état, leur diagnostic.

| Outil | Risque | Garde-fous | Socle | Note |
|---|---|---|---|---|
| `satellites` | lecture | `liste_fermee` (liste, diagnostic ; lecture seule) |  | lit le registre des appareils (devices.py, gardé dans ~/.config/jarvis/satellites.json) et le diagnostic propre à chaque type (tablette.etat_tablettes, satellite.lire pour le Pi du salon) ; aucune nouvelle sonde réseau, jamais d'adresse rendue |


## Monde

### Monde (`monde`)

Le monde extérieur en données publiques : séismes, catastrophes, feux, avions autour d'un lieu (sources de l'audit OSIRIS, paquet osint/), actualités, et regarder une vidéo en ligne.

| Outil | Risque | Garde-fous | Socle | Note |
|---|---|---|---|---|
| `monde` | lecture | aucun |  | lit des sources publiques sur liste blanche (osint/reseau.py) ; n'alerte personne |
| `actus` | lecture | aucun |  | actualités du brief : presse (RSS), vidéos YouTube publiques, Hacker News, dépôts GitHub (gh api), notifications Facebook et LinkedIn lues dans le navigateur de Jarvis ; rien n'est cliqué ni publié |
| `monde_lire` | lecture | aucun |  | en fond : séismes forts, catastrophes, feux proches, sans fenêtre ni coordonnées |
| `actus_lire` | lecture | aucun |  | en fond : presse, Hacker News, dépôts GitHub, sans fenêtre ; jamais les notifications Facebook et LinkedIn |
| `watch` | lecture | aucun |  | regarde une vidéo en ligne (compétence /watch) : téléchargée par yt-dlp épinglé dans un dossier temporaire supprimé après l'analyse ; sous-titres ou WhisperX local, jamais de cookie du navigateur ni d'audio envoyé dehors |

### Veille (`veille`)

Surveiller les domaines, les adresses et le réseau du propriétaire, et montrer les menaces dans la vue Veille.

| Outil | Risque | Garde-fous | Socle | Note |
|---|---|---|---|---|
| `menaces` | action | `enfant`, `memory_guard` (textes des menaces et des signaux) |  | écrit seulement dans veille.sqlite3 ; réservé au propriétaire, sur place ; aucune fuite envoyée tant que le réglage est coupé |
