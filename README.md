<p align="center"><img src="docs/captures/00-banniere.png" alt="Jarvis et ses personnages"></p>

<h1 align="center">J.A.R.V.I.S — l'ordinateur de la maison, à la voix</h1>

<p align="center">
  <b>Un vrai Jarvis façon Tony Stark pour <a href="https://omarchy.org">Omarchy</a> :</b> il pilote le PC, la maison et les projets,
  change de personnage et de voix, dirige une équipe d'experts et code des applis devant vous.
</p>

<p align="center">
  <a href="https://omarchy.org"><picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/captures/omarchy-logo-blanc.png">
    <img alt="Omarchy" src="docs/captures/omarchy-logo-noir.png" height="42">
  </picture></a>
</p>

<p align="center">
  <img alt="Arch Linux" src="https://img.shields.io/badge/Arch_Linux-1793D1?logo=archlinux&logoColor=white">
  <img alt="Hyprland" src="https://img.shields.io/badge/Hyprland-58E1FF?logo=hyprland&logoColor=black">
  <img alt="Python" src="https://img.shields.io/badge/Core-Python-3776AB?logo=python&logoColor=white">
  <img alt="Next.js" src="https://img.shields.io/badge/Interface-Next.js-000000?logo=nextdotjs&logoColor=white">
  <img alt="Claude" src="https://img.shields.io/badge/Claude-D97757?logo=claude&logoColor=white">
  <img alt="Grok" src="https://img.shields.io/badge/Grok-000000?logo=x&logoColor=white">
  <img alt="OpenAI Codex" src="https://img.shields.io/badge/OpenAI_Codex-412991?logo=openai&logoColor=white">
  <img alt="Mistral" src="https://img.shields.io/badge/Mistral-FA520F?logo=mistralai&logoColor=white">
  <img alt="Ollama" src="https://img.shields.io/badge/Ollama_(local)-000000?logo=ollama&logoColor=white">
  <img alt="ElevenLabs" src="https://img.shields.io/badge/ElevenLabs-000000?logo=elevenlabs&logoColor=white">
  <img alt="Home Assistant" src="https://img.shields.io/badge/Home_Assistant-18BCF2?logo=homeassistant&logoColor=white">
  <img alt="Raspberry Pi" src="https://img.shields.io/badge/Raspberry_Pi-A22846?logo=raspberrypi&logoColor=white">
  <img alt="Android" src="https://img.shields.io/badge/Android-34A853?logo=android&logoColor=white">
  <img alt="MediaPipe" src="https://img.shields.io/badge/MediaPipe-0097A7?logo=google&logoColor=white">
  <img alt="Licence AGPL-3.0" src="https://img.shields.io/badge/licence-AGPL--3.0-34d399">
</p>

<p align="center"><i><a href="#english">English below</a></i></p>

> « Jarvis, mets le film sur la télé du salon. » · « Relis-moi mes mails. » · « Passe-moi l'historien. »
> · « Crée-moi une appli de réservation. » · « Friday, let's practise English. »

Tout ce qu'on ferait au clavier et à la souris, Jarvis le fait à la voix, pour toute la famille.
Il répond en parlant et montre ce qu'il fait à l'écran, dans une interface holographique plein écran.

- **Le cerveau** : né sur Claude (Claude Agent SDK), Jarvis accepte désormais d'autres cerveaux. Le moteur principal
  se choisit dans les Paramètres : Claude (compte Claude.ai ou clé d'API), Grok, Mistral, un modèle local (Ollama),
  OpenCode, Codex ou l'agent d'Omarchy. Si le moteur choisi tombe (limite, crédit, clé refusée), le suivant de la
  chaîne, réglable, prend la main.
- **La voix et l'oreille** : ElevenLabs (synthèse, transcription Scribe), voix Pipecat en flux, réveil local
  « Hey Jarvis » (openWakeWord) ou par son nom (Vosk).
- **Le corps** : le Core Python (`core/`), environ 70 outils : bureau Omarchy, maison (Home Assistant, Freebox,
  Plex et télés), caméra, messages et agenda, navigateur, mémoire en graphe, atelier de développement…

## 🎬 En vidéo

Tournées le 22 décembre 2026 sur l'interface, avec des données de démonstration. Cliquez sur une image pour ouvrir la vidéo.

| | |
|---|---|
| <a href="docs/captures/video-presentation.mp4"><img src="docs/captures/video-presentation.jpg" alt="Jarvis se présente" width="400"></a><br>**[Jarvis se présente](docs/captures/video-presentation.mp4)** · 1 min 40, avec le son : il montre sa constellation, la maison, l'observatoire et le check. | <a href="docs/captures/video-constellation.mp4"><img src="docs/captures/video-constellation.jpg" alt="La constellation" width="400"></a><br>**[La constellation](docs/captures/video-constellation.mp4)** · 44 s : l'orbe devient la maison, une planète, un graphe, en points de lumière. |
| <a href="docs/captures/video-check-systeme.mp4"><img src="docs/captures/video-check-systeme.jpg" alt="Le check du système" width="400"></a><br>**[Le check du système](docs/captures/video-check-systeme.mp4)** · 29 s, muette : la roue vérifie machine, réseau et satellites, puis ouvre la panne. | <a href="docs/captures/video-maison-et-parametres.mp4"><img src="docs/captures/video-maison-et-parametres.jpg" alt="Maison et Paramètres" width="400"></a><br>**[Maison et Paramètres](docs/captures/video-maison-et-parametres.mp4)** · 1 min : les appareils par famille et par pièce, puis les réglages. |
| <a href="docs/captures/video-parametres.mp4"><img src="docs/captures/video-parametres.jpg" alt="Les Paramètres" width="400"></a><br>**[Les Paramètres](docs/captures/video-parametres.mp4)** · 30 s : chaque rubrique prend sa forme. | <a href="docs/captures/video-fenetres-reliees.mp4"><img src="docs/captures/video-fenetres-reliees.jpg" alt="Les fenêtres reliées" width="400"></a><br>**[Les fenêtres reliées](docs/captures/video-fenetres-reliees.mp4)** · 21 s, muette : mails, agenda et consommation reliés à l'orbe. |

## 🎙️ Les voix et les avatars : prêts à l'emploi, ou les vôtres

Les personnages utilisent des voix de la **bibliothèque publique d'ElevenLabs** : ajoutez-les à votre compte
(Voice Library) et elles marchent telles quelles avec leur identifiant, déjà écrit dans `core/data/personas/<id>/fiche.json`.

| Personnage | Voix ElevenLabs | Identifiant |
|---|---|---|
| Charles, l'historien | Charles Pestel | `592QbnMQfByEAOJe8maw` |
| Marie, la conteuse | Marie | `sANWqF1bCMzR6eyZbCGw` |
| Ingrid, la maîtresse | Ingrid | `FFXYdAYPzn8Tw8KiHZqg` |
| Victoria, la coach · Stella, l'astronaute | Victoria | `O31r762Gb3WFygrEOGh0` |
| Gaston · Hugo · Philippe · Jarvis en kabyle | Philippe | `Xvw4I6fTZZ7CThO9BzTN` |
| Friday | Brian (voix de base) | `nPczCjzI2devNBz1zQrb` |

**La voix de Jarvis et celle d'Ève sont personnelles** : elles ne sont pas partagées. Donnez-leur la vôtre :

1. Sur [ElevenLabs](https://elevenlabs.io), créez une voix : **Voice Design** (décrivez-la en une phrase),
   **clonage instantané** de votre propre voix (une minute d'enregistrement), ou choisissez-en une dans la Voice Library.
2. Copiez son identifiant (*Voice ID*).
3. Collez-le dans **Paramètres → Voix** (ou `JARVIS_ELEVENLABS_VOICE_JARVIS` dans `core/.env`) ; pour un personnage,
   dans le champ `voix` de sa fiche.
4. **L'avatar** : remplacez `core/data/personas/<id>/avatar.png` (ou `core/data/jarvis/avatar.png`) par votre image,
   détourée sur fond transparent.

Pas d'ElevenLabs ? **Voicebox**, en local, peut parler à sa place (expérimental).

## 🐧 Un vrai bureau Omarchy, piloté par la voix

![Le bureau Omarchy de Jarvis](docs/captures/13-bureau-omarchy.png)

Jarvis n'est pas une appli posée sur le bureau : **il fait corps avec Omarchy**.

- **Hyprland** : il ouvre, range, déplace et ferme les fenêtres, change de bureau, met en plein écran, tout à la voix.
- **Les commandes `omarchy-*`** : thèmes, fonds d'écran, captures, mises à jour, réglages ; les applis d'Omarchy
  s'ouvrent dans sa fenêtre.
- **La compétence d'Omarchy** : le `SKILL.md` officiel d'Omarchy est branché dans le cerveau, **quel qu'il soit**
  (Claude, Grok, Codex…). Jarvis connaît donc Omarchy comme Omarchy se connaît, et y ajoute ses propres outils.
- **La barre** : l'orbe de Jarvis vit dans la barre d'Omarchy (plugin), avec ses indicateurs.
- **Les mains** : clavier, souris, presse-papiers et terminal ; il regarde l'écran pour savoir où cliquer.

```mermaid
flowchart LR
  M["🎙️ Micro · tablette · Pi"] --> O["Oreille<br/>réveil local, Scribe"]
  O --> C{"🧠 Cerveau au choix<br/>Claude · Grok · OpenAI Codex<br/>Mistral · Ollama local · OpenCode"}
  K["📘 Compétence Omarchy<br/>+ consignes de Jarvis"] --> C
  C --> G["🛡️ Garde<br/>voix et visage du propriétaire"]
  G --> J["⚙️ Core Jarvis<br/>~70 outils"]
  J --> H["🖥️ Hyprland + omarchy-*"]
  J --> Ma["🏠 Home Assistant · Freebox · Plex · télés"]
  J --> A["🛠️ Atelier · projets · VPS"]
  J --> V["👁️ Caméra · visages · gestes · objets"]
  J --> I["✨ Interface holographique"]
  J --> S["🔊 Voix<br/>ElevenLabs ou Voicebox local"]
```

## 💡 Pourquoi Omarchy ?

Un assistant qui doit **tout faire à la voix** a besoin d'un système où tout se commande. C'est exactement Omarchy :

- **Tout est une commande.** Thèmes, fonds, captures, mises à jour, réglages, applis : chaque geste d'Omarchy existe
  en commande `omarchy-*`. Ce qu'un humain fait au clavier, Jarvis le fait par la même commande, sans simuler de clics.
- **Hyprland se pilote de l'extérieur.** Fenêtres, bureaux, plein écran, focus : tout passe par `hyprctl`. Un bureau
  pensé pour le clavier est un bureau tout prêt pour la voix.
- **Omarchy parle déjà aux IA.** Il publie sa propre compétence (`SKILL.md`) pour les agents : Jarvis la donne à son
  cerveau et connaît le système de l'intérieur, sans deviner.
- **Tout est en fichiers texte.** Configuration, barre, thèmes : Jarvis les lit, les explique et les modifie,
  et tout reste versionnable.
- **Arch, à jour et complet.** Paquets récents (pacman, AUR) : l'atelier installe, compile et lance n'importe quel projet,
  avec votre mot de passe quand il le faut.
- **Léger et beau.** Il tourne sur un mini-PC de 2017 sans carte graphique, et ses thèmes habillent aussi l'interface
  de Jarvis (thème Jarvis Neon).

## 🔌 Choisissez vos briques

Jarvis tourne avec **vos clés** ou vos modèles : rien n'est imposé.

| Brique | Au choix |
|---|---|
| 🧠 **Cerveau** | Claude (compte Claude.ai ou clé d'API Anthropic), Grok (xAI), OpenAI (Codex), Mistral, un modèle **local** avec Ollama, OpenCode, ou l'agent d'Omarchy. Une chaîne de relève prend la main si le premier tombe. |
| 🔊 **Voix** | ElevenLabs (une voix par personnage, en flux), ou Voicebox en local (expérimental). |
| 👂 **Oreille** | Transcription ElevenLabs Scribe ; réveil 100 % local, « Hey Jarvis » (openWakeWord) ou par son nom (Vosk). |
| 🏠 **Maison** | Home Assistant, et tout ce qu'il pilote : lumières, chauffage, prises, capteurs, électroménager. |
| 📡 **Satellites** | Une tablette Android murale, un Raspberry Pi (micro, caméra, haut-parleur), ou tout appareil qui parle son protocole. |

## 🔧 Il se connaît, se diagnostique et se répare

- **Son propre code** : dans l'atelier, avec votre accord, Jarvis peut ouvrir son dépôt, y faire coder un agent
  (Claude Code ou Grok, dans un bac à sable) et vous montrer le chantier.
- **Son diagnostic** : il relit son journal, regroupe les anomalies (plantages, pannes d'appareils, actions ratées)
  et vous les présente dans le brief du matin et du soir, ou à la demande.
- **Son tableau de bord** : chaque module, clé et service se teste d'un clic dans les Paramètres.

## 👁️ Il voit : visages, gestes, objets

- **Les visages** : il reconnaît les membres du foyer (MediaPipe Face Mesh, calcul sur la machine) ; c'est le visage
  du propriétaire, avec sa voix, qui débloque les actions critiques.
- **Les gestes** : ✌️ le réveille, ✋ met tout en pause (sa voix, les vidéos, les lecteurs), ✊ reprend.
- **Les objets** : « scanne la table », « allume la caméra, je vais te montrer des objets » (détection d'objets sur la machine) ; la caméra en direct dans l'interface.

## 🏠 La maison, à la voix, de partout

- **Tout équipement** relié à Home Assistant, à la Freebox ou au réseau : « éteins la télé du salon »,
  « baisse le chauffage », « où en est la machine à laver ? ».
- **La tablette murale** : le cockpit Maison sur une tablette Android en mode kiosque.
- **Les satellites** : un Raspberry Pi au salon (ou toute autre extension) écoute « Jarvis » et répond sur ses
  enceintes ; on lui parle depuis n'importe quelle pièce.

## 📺 Il surveille tout : production, réseaux sociaux, Plex, maison

| | |
|---|---|
| ![Plex](docs/captures/15-plex.png) | ![La maison en un coup d'œil](docs/captures/16-maison-vue.png) |
| **Plex** : toute la bibliothèque en affiches ; « mets Metropolis sur la télé du salon » et le film se lance sur la bonne télé (Plex, applis des télés, Freebox, Netflix et compagnie). | **La maison** : les télés et ce qu'elles jouent, le temps passé par les tablettes des enfants, le lave-linge (programme, fin, puissance), la Freebox. |
| ![Le serveur de production](docs/captures/17-vps.png) | ![Les réseaux sociaux](docs/captures/18-social.png) |
| **La production** : santé du serveur, charge sur 24 h, conteneurs, alertes ; il prévient avant que ça casse. | **Les réseaux sociaux** : notifications, médias prêts, posts rédigés ; rien ne part sans votre « oui ». |

Avec **Home Assistant**, tout ce qu'il intègre devient pilotable à la voix : modules **Zigbee**, Z-Wave ou Matter,
chauffage et thermostats, lumières, prises, capteurs, **caméras** et **alarmes**. Jarvis s'appuie dessus plutôt que de
réinventer chaque protocole.

## 🧩 Un Core adaptable : expérimental, open source, à votre main

Jarvis est **expérimental** et **ouvert** : chacun le règle comme il veut.

- **Une capacité = un module.** Chaque module se décrit dans un petit `module.toml` (ses outils, leur niveau de risque,
  leurs garde-fous). Déclarez-le : Jarvis le charge, l'expose à son cerveau et l'affiche dans les Paramètres, avec son
  interrupteur.
- **Il explore votre réseau.** Jarvis scanne le réseau local, reconnaît les appareils (télés, box, caméras, alarmes,
  électroménager…) grâce à une bibliothèque de fiches, et dit ce qu'il peut en faire. Un appareil inconnu ? Ajoutez
  sa fiche, et il gagne une capacité.
- **Tout se règle dans l'interface.** Cerveau, voix, écoute, modules, personnages, experts, automatisations : plus de
  270 réglages, sans toucher à un fichier.
- **Coupez ce qui ne vous sert pas.** Pas de Plex, pas de Freebox, pas de tablette ? Le module s'éteint, le reste tourne.

## ✨ Ce que je sais faire

![Ce que je sais faire](docs/captures/06-capacites.png)

Demandez-lui « qu'est-ce que tu sais faire ? » : il déroule ses familles de capacités, l'une après l'autre, à la voix.

## 🛠️ L'atelier, façon Tony Stark

![L'atelier : une appli codée en direct](docs/captures/07-atelier.png)

**« Jarvis, crée-moi une appli de commandes. »** Il crée le projet, fait coder Claude Code (ou Grok quand Claude est
en limite, dans un bac à sable), coche chaque étape du chantier, montre le terminal en direct, dessine le diagramme
d'architecture, lance le serveur et ouvre VS Code. Il suit aussi vos projets : état GitHub, serveurs de dev,
missions en fond, déploiement sur le VPS.

![L'atelier demande le mot de passe pour installer les paquets](docs/captures/14-atelier-mot-de-passe.png)

**Installer, compiler, lancer** : quand une étape demande les droits d'administrateur (ici `sudo pacman` pour les
dépendances), Jarvis met le chantier en pause et ouvre une fenêtre de mot de passe à l'écran. Vous autorisez ou refusez ;
il ne lit pas et ne garde pas le mot de passe, qui sert uniquement à vérifier votre accord.

## 🎭 Les personnages et leurs voix

![Jarvis et ses 11 personnages](docs/captures/personnages.png)

« Passe-moi Stella » : Jarvis prend la voix, le décor, le style et la méthode du personnage, jusqu'à « Reviens Jarvis ».
Chacun a **son avatar et sa voix ElevenLabs**, ses outils, ses déclencheurs et ses rituels (« un soir de ciel dégagé :
on cherche Orion ? »). Gaston guide une recette pas à pas avec ses minuteurs, Ève fait réviser avec des quiz,
Ingrid aide aux devoirs, Marie raconte l'histoire du soir.

| | |
|---|---|
| ![Les fiches des personnages](docs/captures/08-personas.png) | ![Friday, la version anglaise](docs/captures/12-friday.png) |
| **Les fiches** : mission, voix, outils, déclencheurs, relais entre personnages et mesures de réussite. | **Friday** : le clone anglophone de Jarvis. Même maison, même mémoire, et toute l'interface passe en anglais. |

## 👔 Une équipe d'experts sous ses ordres

![Les 14 experts](docs/captures/experts.png)

Jarvis reste le chef : il confie une tâche à l'expert qui convient, et l'expert n'a jamais plus de droits que lui.
Les experts travaillent en **équipes** (Atelier, Commerce, Contenu, Gestion) ; chacun a son caractère, ses outils
et ses applis branchées (GitHub, Figma, Notion, Canva…).

| | |
|---|---|
| ![Les équipes](docs/captures/10-equipes.png) | ![Les experts](docs/captures/09-experts.png) |
| **Les équipes** : Jarvis coordonne, choisit qui travaille et garde la parole. | **Les experts** : quatorze fiches, chacune avec ses outils et ses applis. |

## ⚙️ Automatisations, maison, mémoire

| | |
|---|---|
| ![Les automatisations](docs/captures/11-automatisations.png) | ![La Maison](docs/captures/02-maison.png) |
| **Automatisations** : ce que Jarvis fait seul (horaire, intervalle, date, évènement), les routines, rappels et minuteurs, et les rituels proposés par les personnages. | **Maison** : le cockpit des appareils (Home Assistant, Freebox, télés), par catégorie, pièce ou étage. |
| ![Les fenêtres de Jarvis](docs/captures/04-fenetres.png) | ![Le graphe de la mémoire](docs/captures/05-memoire-graphe.png) |
| **Fenêtres** : ce que Jarvis affiche en parlant, deux par colonne au plus, repliables dans la barre du bas. | **Graphe** : la mémoire en cartes reliées (mails, contacts, tâches, missions). |
| ![Jarvis au repos](docs/captures/01-jarvis.png) | ![Les Paramètres](docs/captures/03-parametres.png) |
| **Jarvis au repos** : l'orbe, et l'état de la machine autour (réseau, disque, cerveau, CPU, température). | **Paramètres** : le tableau de bord et tous les réglages, sans toucher à un fichier. |

Les fenêtres, l'atelier, Friday et le graphe montrent des données de démonstration.

## Tout le détail

On lui parle comme à quelqu'un de la maison : « Jarvis, mets le film sur la télé du salon », « relis-moi mes mails »,
« passe-moi l'historien », « crée-moi une appli de réservation ». Il répond à la voix et montre ce qu'il fait à l'écran.

### 🖥️ Le PC, comme une personne
- **Le bureau Omarchy** : ouvrir et ranger les applis, changer de bureau, lancer les commandes `omarchy-*`, notifications, mode film.
- **Les mains** : fenêtres, clavier et souris, presse-papiers, terminal, navigateur ; il regarde l'écran pour savoir où cliquer.
- **La bureautique** : rédiger un courrier (Word, PDF), tenir un tableau (Excel), monter une présentation (PowerPoint), lire n'importe quel fichier du disque.
- **La santé de la machine** : processeur, mémoire, disque, conteneurs Docker, sécurité, et ce que coûtent les agents IA.

### 🏠 La maison
- **Home Assistant** : lumières, chauffage, prises et capteurs, à la voix ou depuis le cockpit Maison.
- **Les appareils** : l'inventaire du réseau, une fiche par appareil (télés, box, électroménager, mobiles) et ce que Jarvis peut en faire.
- **Le cinéma** : Plex, les applis des télés, la Freebox, le streaming (« mets la suite de ma série »).
- **Le son** : ce qui joue, le volume, le casque ou les enceintes du salon.
- **La météo** et **le réseau local** (qui est connecté, quels ports).

### 💬 Messages et agenda
- **Mails, WhatsApp, réseaux sociaux** : lire, résumer, répondre ; un carnet de contacts qui comprend « maman » ou « tonton Ali ».
- **L'agenda, les rappels et les routines** : brief du matin et du soir, rappels à l'heure dite.
- **Les automatisations** : des tâches que Jarvis fait seul (horaire, intervalle, date, évènement).
- **Face à une autre IA** : il dialogue avec un autre assistant vocal dans la pièce, avec humour, sans jamais rien dire de privé.

### 🎭 Les personnages
Jarvis change de voix, de style et de rôle à la demande (« passe-moi le prof »), chacun avec son avatar et sa voix ElevenLabs :
**Charles** l'historien, **Marie** la conteuse, **Ingrid** la maîtresse, **Ève** la complice de révision,
**Hugo** le mathématicien, **Philippe** le scientifique, **Stella** l'astronaute, **Victoria** la coach,
**Gaston** le chef (recettes guidées pas à pas, minuteurs), **Friday** en anglais, et Jarvis **en kabyle**.

### 🎓 Famille et école
- **Les révisions** : fiches de cours, schémas et quiz cliquables, au niveau de l'enfant (« je veux réviser mes volcans »).
- **Les proches** : Jarvis reconnaît les membres de la famille à la voix et au visage, et adapte ce qu'il permet.

### 🛠️ L'atelier de développement
- **« Crée-moi une appli… »** : Jarvis crée le projet, fait coder Claude Code (ou Grok quand Claude est en limite, dans un bac à sable),
  montre la progression à l'écran, dessine le diagramme d'architecture, lance le serveur et ouvre VS Code.
- **Les projets** : état GitHub, brief, diagrammes, serveurs de dev, missions en fond, orchestrateur d'agents.
- **La production** : le VPS, ses conteneurs, le déploiement et la visite des applis en ligne.

### 👔 Les experts métier
Quatorze agents spécialisés, chacun avec ses outils : accueil WhatsApp, assistant personnel, comptabilité, contenu et réseaux,
design, développement, données, support informatique, juridique, marketing, prospection, SEO, veille et presse, vente.

### 🧠 La mémoire
- **Notes et décisions** retenues pour toujours, retrouvées en un mot.
- **Les connaissances** : il cherche dans vos documents rangés sur le PC, et cite ses sources.
- **Le graphe** : mails, tâches, personnes et projets dessinés en cartes reliées.

### 👁️ La vision et le monde
- **La caméra** : photo, direct, objets, et qui est dans la pièce.
- **Le monde** : actualités, séismes, feux, avions autour d'un lieu, et il regarde une vidéo en ligne pour vous la résumer.

### 📡 Les satellites
Une tablette murale Android et un Raspberry Pi au salon (micro, caméra, haut-parleur) s'enregistrent auprès de Jarvis :
on lui parle depuis n'importe quelle pièce.

### 🔒 La sécurité
Les actions critiques (paiement, envoi, déploiement, commandes du terminal, publication…) demandent **la voix et le visage
du propriétaire**, jamais à distance ; chaque outil passe par une garde qui refuse ce qui n'est pas permis.

## Prérequis

**Jarvis fonctionne exclusivement sous Omarchy.** Il pilote Hyprland, la barre, les thèmes et les commandes
`omarchy-*` : il ne tourne ni sur une autre distribution, ni sur macOS, ni sur Windows.

| | Minimum | Recommandé |
|---|---|---|
| Système | Omarchy à jour | Omarchy à jour |
| Processeur | 4 cœurs (Intel Core i5 de 7ᵉ génération) | 6 cœurs ou plus |
| Mémoire | 16 Go | 32 Go |
| Graphique | circuit intégré (Intel HD 630) | carte NVIDIA, 8 Go de mémoire vidéo ou plus, pour un cerveau local (Ollama) |
| Disque | SSD, 20 Go libres | SSD NVMe |
| Audio | un micro et un haut-parleur | un micro à réduction d'écho (pieuvre ou casque) |
| Caméra | facultative | une webcam, pour la reconnaissance du propriétaire |

Avec un cerveau dans le cloud (Claude, Grok, Mistral), aucune carte graphique n'est nécessaire : Jarvis tourne
au quotidien sur un mini-PC sans carte dédiée (Intel Core i5-7500, 24 Go de mémoire, Intel HD 630). La carte graphique ne sert qu'à faire tourner un modèle local.

Comptes à prévoir : au moins un cerveau (abonnement Claude, ou clé Anthropic, xAI ou Mistral, ou Ollama en local)
et ElevenLabs pour la voix. Home Assistant, Plex, Freebox, Gmail : facultatifs.

## Installation

Jarvis est né pour une maison précise : comptez un peu d'adaptation.

```bash
git clone https://github.com/samiriggui-code/omarchy-jarvis.git ~/Projects/jarvis-os-linux
cd ~/Projects/jarvis-os-linux
cp omarchy/env.example core/.env                                     # vos clés (jamais commitées)
mkdir -p ~/.config/jarvis && cp omarchy/foyer.example.json ~/.config/jarvis/foyer.json   # votre foyer
omarchy/bootstrap.sh                                                 # dépendances, services, raccourcis
```

Ensuite, tout se règle dans **Paramètres** (le bouton en haut de l'interface), et `jarvis etat` dit ce qui manque.

## Ce qu'il y a dans le dépôt

| Dossier | Rôle |
|---|---|
| `core/jarvis_core/` | Le Core (service `jarvis-core`) : socle (config, moteurs, sécurité), boucle vocale, modules (bureau, maison, communication, mémoire, dev…), agents experts. |
| `core/data/` | Connaissances, personnages (voix et avatars), fiches de révision. |
| `omarchy/interface/` | L'interface plein écran (Next.js, export statique) et sa surcouche GTK (`overlay.py`). |
| `omarchy/plugin/` | L'orbe dans la barre Omarchy. |
| `omarchy/homeassistant/` | Configuration Home Assistant versionnée. |
| `omarchy/tablette/`, `omarchy/pi-salon/` | Les satellites : tablette murale Android et Raspberry Pi du salon. |
| `omarchy/systemd/`, `omarchy/bin/`, `omarchy/dotfiles/` | Services utilisateur, commandes, réglages Omarchy. |

## Données personnelles

Rien de personnel dans le dépôt : le foyer (`~/.config/jarvis/foyer.json`), les proches, les clés (`core/.env`),
les profils de visage et de voix vivent hors de git.

## Licence

[GNU AGPL 3.0](LICENSE). Vous pouvez utiliser, modifier et redistribuer Jarvis ; si vous le faites tourner pour
d'autres personnes, vous devez publier vos modifications sous la même licence.

---

## English

<p align="center"><img src="docs/captures/12-friday.png" alt="Friday, the English-speaking Jarvis" width="900"></p>

**JARVIS is a voice layer for [Omarchy](https://omarchy.org) (Arch Linux + Hyprland)**: everything you would do
with the keyboard and mouse, Jarvis does by voice, for the whole family. The interface and the code are in French.

- **Brain**: born on Claude (Claude Agent SDK), Jarvis now accepts other brains. The main engine is picked in
  Settings: Claude (Claude.ai account or API key), Grok, Mistral, a local model (Ollama), OpenCode, Codex or
  Omarchy's agent. If it fails (usage limit, credit, rejected key), the next engine in a configurable chain takes over.
- **Voice and ears**: ElevenLabs (speech, Scribe transcription), streaming Pipecat voice, local wake word
  "Hey Jarvis" (openWakeWord) or by name (Vosk).
- **Body**: a Python Core with about 70 tools: Omarchy desktop, home (Home Assistant, Freebox, Plex and TVs),
  camera, messages and calendar, browser, graph memory, a coding workshop…

**What it does**: drives the PC like a person (windows, keyboard and mouse, browser, Office documents),
runs the home (Home Assistant, devices, Plex, Freebox, TVs, sound), reads and answers mail and WhatsApp, keeps the
calendar and routines, switches between characters with their own voices (historian, storyteller, teacher, revision
buddy, mathematician, scientist, astronaut, coach, chef, Friday in English, Jarvis in Kabyle), helps kids revise with
quizzes, builds software in its coding workshop (Claude Code, or Grok in a sandbox), runs 14 business expert agents,
remembers notes and decisions, draws a memory graph, sees through the camera, follows the outside world, and talks to
you from a wall tablet or a Raspberry Pi in the living room. **Friday** is Jarvis's English-speaking clone: same house, same memory, and the whole interface switches to English. Critical actions require the owner's voice and face.

**It watches everything**: production servers (health, containers, alerts), social networks, the Plex library (and
plays a film on the right TV), the kids' tablets screen time, the washing machine, the heating, and anything Home
Assistant integrates (Zigbee, Z-Wave, Matter, cameras, alarms). **Experimental and hackable**: one capability = one module
declared in a small `module.toml`; Jarvis scans the local network, recognises devices from a library of device sheets and
tells you what it can do with them; 270+ settings in the UI.

**Why Omarchy?** An assistant that does everything by voice needs a system where everything is a command: every
Omarchy action exists as an `omarchy-*` command, Hyprland is fully scriptable through `hyprctl`, Omarchy ships its own
skill for AI agents, all configuration is plain text, Arch keeps packages fresh so the workshop can install, build and
run any project (asking for your password on screen when `sudo` is needed), and it runs light on a 2017 mini PC.

**Built into Omarchy**: Jarvis drives Hyprland and the `omarchy-*` commands, lives in the Omarchy bar, and loads
Omarchy's official skill into whatever brain you pick. **Bring your own keys**: Claude (Claude.ai account or Anthropic
API key), Grok, OpenAI (Codex), Mistral, a local model with Ollama, or OpenCode; ElevenLabs or a local Voicebox for the
voice. It can work on **its own code** in its workshop (with your approval), **diagnoses itself** from its logs,
recognises **faces, hand gestures and objects** through the camera (MediaPipe, on the machine), and controls **any
device** behind Home Assistant, from a wall tablet or a Raspberry Pi satellite.

**Requirements: Omarchy only** (it drives Hyprland and the `omarchy-*` commands). Runs daily on a mini PC with
an Intel Core i5-7500, 24 GB RAM and integrated graphics (16 GB minimum): with a cloud brain, no GPU is needed. An NVIDIA GPU
with 8 GB of VRAM or more is recommended only to run a local brain with Ollama. You also need a microphone,
a speaker, at least one brain (Claude, Anthropic, xAI or Mistral key, or Ollama) and an ElevenLabs account.

**Voices**: the personas use public ElevenLabs Voice Library voices (IDs listed above, ready to use once added to your account); Jarvis's and Ève's voices are personal: create your own with Voice Design or an instant clone and paste its Voice ID in Settings.

**Install**: see the commands above, then configure everything from the **Settings** panel.

**License**: [GNU AGPL 3.0](LICENSE).
