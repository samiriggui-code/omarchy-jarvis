# État du dépôt après le chantier « Jarvis structuré » (17 novembre 2026)

Branche `jarvis/structure`. Étapes 1 à 10 commitées, étape 11 (commande `jarvis`, carte des ports, installation,
cette page) écrite et testée, **pas encore commitée**. Jarvis tourne comme avant : chaque nouveauté est coupée par
défaut ou en option.

Le plan approuvé : `(dépôt privé) docs/jarvis/jarvis-structure.html`. Le tirage de topologie :
`docs/diagrammes/tirages/20-jarvis-structure/` (diff avec le tirage 19 : `diff-19-20.html`).

## 1. Arborescence commentée

```
core/
├── jarvis_core/                 le Core Python (processus jarvis-core)
│   ├── __init__.py, __main__.py démarrage : jarvis.toml → environnement, puis DesktopCore + DesktopAgent
│   ├── cli.py                   la commande `jarvis` (étape 11)
│   ├── installation.py          poser unités, raccourcis, commandes (à blanc par défaut, étape 11)
│   ├── socle/                   ce qui tourne sans aucun module
│   │   ├── config/              UNE configuration : config.py (schéma, jarvis.toml), secrets.py (trousseau), foyer.py
│   │   ├── securite/            garde.py (LA garde, crochet PreToolUse), owner_gate, critique, policy, project_policy…
│   │   ├── registre/            modules.py (manifestes), chargeur.py (setup(ctx)), connexions.py, modules_sante.py
│   │   ├── moteur/              agent_sdk.py (le cerveau), moteur.py, providers.py, claude_code.py (lanceur unique)
│   │   ├── langue/              français et anglais
│   │   ├── util/                texte (accents), temps, env (lecture typée), _proc, ui_hook, workspaces
│   │   └── erreurs.py           JarvisError et ses codes
│   ├── connexions/              un client par système extérieur, sans métier (connexion.toml chacun)
│   │   └── adb/ agenda/ cursor/ elevenlabs/ freebox/ mail/ mcp/ omarchy/
│   ├── agents/                  Jarvis et ses experts : experts/<id>/ (agent.toml, SOUL.md, skills/),
│   │                            personnalites/ (16 profils), equipes/, delegation.py, roles.py
│   ├── automatisation/          déclencheurs cron/intervalle/date/évènement, exécution gardée, planificateur
│   ├── memoire/                 une porte (memoire()) posée sur les stockages existants ; migration.py jamais lancée
│   ├── canaux/                  une chaîne pour tout message entrant (identité → rôle → origine → cerveau → réponse)
│   ├── greffons/                compétences et serveurs MCP choisis dans catalogue.toml (épinglés), installés et
│   │                            allumés depuis Paramètres ; une compétence ne s'allume qu'au « oui » de samir (21/12)
│   ├── boucle/                  la boucle vocale en étapes nommées ; pipecat/ : la voix en service à part (option)
│   ├── surfaces/                ce que le Core expose : bridge (8767), uiproxy, uifeed, reglages_http (8772),
│   │                            mcp_acces (8771), ws/, ports.py (la carte des ports, étape 11)
│   ├── modules/<destination>/<module>/   un dossier par capacité : module.toml, __init__.py (setup), outils, tests/
│   ├── desktop/                 DesktopAgent (agent.py), fastpath, gestes, diagnostic, veilleur
│   ├── brain/                   services restants : fil, missions, routines, forge, ressources, palace, omarchy_tools
│   ├── voice/ vision/ auth/ osint/ artifacts/ messageries/ …   inchangés
│   └── _smoke_*.py, tests.py    les tests transversaux et leur lanceur
├── tests/                       pytest (un sous-dossier par famille ; test_cli.py, test_installation.py)
├── archives/                    ancien-monde (Orchestrator, WebSocket 8765…), tests-avant-omarchy : hors du paquet
├── Makefile                     make verifier = ruff + mypy + pytest ; RANGES/TYPES s'allongent à chaque étape
└── pyproject.toml, requirements*.txt
omarchy/                         la machine : bin/ (jarvis, jarvis-*), systemd/, interface/, dotfiles/, installer,
                                 install.sh et bootstrap.sh (machine neuve), pi-salon/, tablette/, vps/, skills/, hooks/
docs/                            ETAT.md (cette page), CAHIER-DES-CHARGES.md, diagrammes/, claude/handoff/, mark1/, …
```

Sens des imports : `modules → connexions → socle`. Règles (sur le code touché) : 600 lignes par fichier, 80 par
fonction, aucune exception avalée sans trace, aucun port ni chemin en dur, noms en français.

## 2. La commande `jarvis`

`omarchy/bin/jarvis` (lien dans `~/.local/bin` après installation), ou `cd core && .venv/bin/python -m jarvis_core.cli`.

| Commande | Ce qu'elle fait |
|---|---|
| `jarvis etat [--json]` | Lecture seule, rien ne démarre : unités de `omarchy/systemd` (`systemctl --user show`), ports en écoute (table du noyau), réglages clés, modules actifs/coupés, connexions et ce qui leur manque, experts, automatisations |
| `jarvis verifier [--lies]` | `make verifier`, puis `jarvis_core.tests phase0` (et `--lies`) ; bilan vert/rouge |
| `jarvis config [montrer]` | les réglages en vigueur et leur source |
| `jarvis config valider [fichier]` | jarvis.toml contre le schéma : clé ou section inconnue, valeur hors bornes, module inconnu ou essentiel coupé, `[[mcp.serveur]]` mal écrit |
| `jarvis config get/set <section.cle> [valeur]` | par le schéma (`config.get`/`config.set`) ; un réglage verrouillé est refusé |
| `jarvis init [--creer]` | les dossiers de données manquants (`~/.config/jarvis`, `~/.local/share/jarvis/…`, `~/.local/state/jarvis`), 0700, à blanc par défaut ; l'existant n'est jamais touché |
| `jarvis installer [--poser] [--cible D]` | voir §4 |
| `jarvis mcp connecter <nom>` | OAuth 2.1 (PKCE, découverte, enregistrement dynamique) d'un serveur MCP http déclaré : le navigateur s'ouvre, le code revient sur 127.0.0.1 (port éphémère), jeton d'accès et de rafraîchissement au trousseau (`MCP_<NOM>_OAUTH`), rafraîchi tout seul ; le client l'envoie à la place du secret. `auth = "basic"` + `utilisateur` : Basic (WordPress) |
| `jarvis module recharger <id>` | relit un module sans redémarrer : la demande est déposée (`~/.local/state/jarvis/recharger/`), le Core purge le paquet du module (`sys.modules`), refait `setup(ctx)` et reconstruit ses serveurs au tour suivant (même session). Refusé pour le socle (module essentiel ou porteur d'un outil du socle). Seul le paquet du module est relu (pas un fichier partagé rangé ailleurs) |
| `jarvis run [--force]` | le Core au premier plan ; refusé si le service `jarvis-core` tourne (deux Cores se disputeraient le micro et les ports) |

`jarvis artifact …` et `jarvis ui …` restent comme avant.

## 3. Carte des ports et proposition de fusion

Source unique : `core/jarvis_core/surfaces/ports.py` (les défauts y sont vérifiés contre le code qui ouvre chaque port).

| Port | Réglage | Qui écoute | Où | Serveur | Clients |
|---|---|---|---|---|---|
| 8766 | `JARVIS_SALON_INGEST_PORT` | jarvis-core : arrivée des satellites | 127.0.0.1 (réseau avec jeton) | http.server | Pi du salon (nginx), téléphone, mDNS |
| 8767 | `JARVIS_UI_WS_PORT` | jarvis-core : pont WebSocket + relais HTTP | 127.0.0.1 | websockets | interface HUD, tablette (relais), jarvis-ui |
| 8768 | `JARVIS_UI_PORT` | jarvis-interface : pages compilées | 127.0.0.1 | http.server | fenêtre WebKit ; origine admise par 8767 et 8772 |
| 8769 | `JARVIS_ARTIFACTS_PORT` | jarvis-artifacts | 127.0.0.1 | http.server | navigateur, `jarvis artifact`, outil artifact |
| 8771 | `JARVIS_MCP_PORT` | jarvis-core : serveur MCP (jeton) | 127.0.0.1 | uvicorn | sessions Claude Code (`claude mcp add`), cerveaux CLI |
| 8772 | `JARVIS_REGLAGES_PORT` | jarvis-core : Paramètres, cockpit Maison | 127.0.0.1 | http.server (fil du pont) | interface, tablette (relais) |
| 8774 | `JARVIS_TABLETTE_PORT` | jarvis-core : tablette murale | réseau local, TLS | aiohttp | tablette |
| 8775 | `JARVIS_TABLETTE_PORT_HA` | jarvis-core : tunnel vers Home Assistant | réseau local, TLS | aiohttp | tablette |
| 9444 | `JARVIS_WHATSAPP_PORT` | jarvis-whatsapp : débogage Chromium | 127.0.0.1 | Chromium | outil whatsapp, accords WhatsApp |

Prises Unix (`$XDG_RUNTIME_DIR/jarvis/`) : `orb.sock` (orbe, commandes), `voix-pipecat.sock` et
`voix-pipecat-commandes.sock` (voix Pipecat), `mission-mpv.sock`. Ailleurs : 8765 (ancien Orchestrator, archivé),
8767/8768/8770 sur le Pi du salon, 8123 Home Assistant, 8787–8789 AUTARK.

**Décision de l'étape 11 : aucune fusion.** Chaque port a des clients hors du Core (interface et son origine 8768,
tablette, Pi, sessions Claude configurées sur 8771) ; aucune fusion n'était purement interne.

**Proposition à valider** (une seule étape, à faire au repos) : un serveur aiohttp unique sur 8767, qui sert le
WebSocket, le relais, les routes `/config…` de 8772 (aiohttp accepte les corps de requête, la raison d'être de 8772
disparaît) et le MCP sous `/mcp` (application ASGI montée). Clients à changer ensemble : `omarchy/interface/lib/api/*`
(8772 → 8767), le relais de la tablette (`REGLAGES_LOCAL`), la configuration MCP des sessions Claude (8771 → 8767/mcp,
garder 8771 en renvoi un temps). Restent à part : 8766 (le Pi, via nginx), 8768 (l'interface statique, son origine
sert de garde), 8769 (service séparé), 8774/8775 (TLS sur le réseau), 9444 (Chromium). Gain : trois serveurs de moins
dans le Core, une seule garde d'origine.

## 4. Installation

`omarchy/installer` (ou `jarvis installer`), **à blanc par défaut** :

- unités `omarchy/systemd/*.service|*.timer` → `~/.config/systemd/user/` (copie 0644) ;
- commandes exécutables `omarchy/bin/jarvis*` → liens dans `~/.local/bin/` ;
- raccourcis F12 et Super+Maj+J → `jarvis-ui toggle`, ajoutés à `~/.config/hypr/bindings.lua` avec le bloc de
  `jarvis-restore-omarchy` (jamais d'écrasement ; fichier absent : rien).

`--poser` écrit, `--cible D` remplace `$HOME` (essais). Rien n'est démarré ni activé : seul `daemon-reload` est lancé
quand on pose dans `$HOME`, et la commande `systemctl --user enable …` est affichée. Idempotent. `install.sh` et
`bootstrap.sh` (machine neuve : paquets, Python, interface, Home Assistant) ne changent pas.

## 5. Réglages nouveaux du chantier (jarvis.toml)

| Réglage (section.clé) | Variable | Défaut | Effet |
|---|---|---|---|
| `voix.moteur` | `JARVIS_VOIX` | `classique` | `pipecat` : micro et voix au service `jarvis-voix-pipecat` (venv `~/.local/share/jarvis/venv-voix`), le Core sert de cerveau par une prise locale |
| `cerveau.experts` | `JARVIS_EXPERTS` | non | Jarvis délègue à ses experts (`agents/experts`) par les sous-agents du SDK ; chaque appel passe par la garde |
| `cerveau.rappel_memoire` | `JARVIS_MEMOIRE_RAPPEL` | non | souvenirs joints APRÈS la demande dans un bloc `<souvenirs>` (Jarvis : le foyer ; un expert : sa portée personne + expert, joints à sa tâche par le crochet PreToolUse, après la garde) ; le prompt système ne bouge pas (`memoire/rappel.py`) |
| `veilleur.automatisations` | `JARVIS_AUTOMATISATIONS` | non | planificateur APScheduler dans le Core et l'outil `automatisations` (le module reste coupé sinon) |
| `cerveau.openrouter_modele` | `JARVIS_OPENROUTER_MODEL` | vide | plus de modèle chinois : vide = repli Claude (Anthropic) |
| `ecoute.casque_bluetooth` | `JARVIS_BT_HEADSET` | vide | casque du mode casque |
| `ecoute.micro_source` | `JARVIS_MIC_SOURCE` | vide | nœud PipeWire lu par le micro (voix classique ET Pipecat), ex. `jarvis_aec_source` ; vide = la source par défaut (comme avant) |
| `connaissances.actif` | `JARVIS_CONNAISSANCES` | non | les outils `connaissances` (chercher avec citations) et `connaissances_ajouter` (accord) ; bases SQLite sur ce PC (`memoire/connaissances/`, Paramètres › Pilotage › Connaissances) |
| `connaissances.ollama_url` | `JARVIS_OLLAMA_URL` | http://127.0.0.1:11434 | l'Ollama qui calcule les vecteurs (rien à voir avec `cerveau.llm_local_url`) |
| `connaissances.modele` / `.secours` / `.ordre` | `JARVIS_CONNAISSANCES_MODELE` / `_SECOURS` / `_ORDRE` | bge-m3 / embeddinggemma / principal-secours-mistral | les modèles des vecteurs et l'ordre des secours (mistral-embed seulement avec la clé) |
| `[greffons]` | — | vide | `<nom> = true` (allumé) ou `false` (installé, coupé) ; écrit par Paramètres › Greffons (`greffons/`, 21/12), un serveur MCP greffé ne sert que si son greffon est allumé |
| `[[mcp.serveur]]` | — | aucun | serveurs MCP extérieurs (nom, transport, commande ou adresse, secret nommé dans le trousseau, outils permis) ; exemple : `core/jarvis_core/memoire/gsknora.exemple.toml` |
| `[mcp] reseaux_permis` | — | aucun | réseaux privés où un serveur MCP http peut être (ex. `["192.168.1.0/24"]`) ; ailleurs : https obligatoire (http seulement vers 127.0.0.1/localhost écrit), tout réseau privé refusé, écrit ou résolu (`connexions/mcp/adresses.py`) |
| `[modules]` | — | tous actifs | un booléen par module ; les essentiels ne se coupent pas |

Variables techniques nouvelles : `JARVIS_AUTOMATISATIONS_DIR` (tests). Tous les réglages « redémarrage » prennent
effet au prochain démarrage du Core.

**Basculer et revenir** (au repos, après `journalctl --user -u jarvis-core`) :

```sh
jarvis config set cerveau.experts oui            # revenir : jarvis config set cerveau.experts non
jarvis config set veilleur.automatisations oui   # revenir : … non
jarvis config set voix.moteur pipecat            # + systemctl --user enable --now jarvis-voix-pipecat ; revenir : classique
systemctl --user restart jarvis-core
jarvis etat                                      # vérifier
```

Un module se coupe par la page Paramètres ou `[modules] <id> = false` (revenir : `true`).

### La voix (17/11) : anti-écho, mode Pipecat, seuil du réveil

**Anti-écho (AEC)** : il existe déjà et il est posé. `omarchy/dotfiles/pipewire/60-jarvis-echo-cancel.conf`
(`libpipewire-module-echo-cancel`, moteur `aec/libspa-aec-webrtc`, libre) crée `jarvis_aec_source` (Micro Jarvis, sans
écho) et `jarvis_aec_sink` ; la copie de `~/.config/pipewire/pipewire.conf.d/` lit la webcam. La commande
`jarvis-echo-cancel` le pose ou le retire sans rien redémarrer :

```sh
jarvis-echo-cancel                       # à blanc : ce qui serait fait (aujourd'hui : « déjà en place, identique »)
jarvis-echo-cancel --poser [--micro <nœud alsa_input…>]   # l'ancienne copie est renommée .avant-<date>
jarvis-echo-cancel --retirer             # renommée .retire-<date> (PipeWire ne lit que les *.conf)
systemctl --user restart pipewire pipewire-pulse wireplumber   # au repos, Jarvis arrêté (affiché, jamais lancé)
jarvis config set ecoute.micro_source jarvis_aec_source        # le micro de Jarvis lit l'AEC même si la source
                                                               # par défaut change (sinon : jarvis-audio salon)
```

Avec `ecoute.micro_source`, `boucle/micro.py` déplace les seuls flux de capture du processus (`pactl
move-source-output`) : le Core à l'ouverture du micro, le service Pipecat dès que son micro s'ouvre ; « micro sans
écho » (diagnostic, coupure à la voix) est jugé sur ce nœud.

**Mode Pipecat, fini côté Core** : les annonces (`announce`, et les courtes phrases pendant un outil) partent vers la
voix Pipecat (paquet `annonce`), notification si la voix n'est pas connectée ; `_busy()` voit ses tours et ses états
(écoute, réflexion, parole) : annonces, consignes internes et téléphone attendent ; « qui parle » arrive au cerveau
par la même indication que la voix classique (`_declare_speaker`, devant la phrase) ; la réponse en texte est un état
de la connexion de la voix (`texte_seul`), le téléphone garde `orch._texte_seul` : ils ne se marchent plus dessus.

**Mot de réveil** (banc hors ligne, `core/jarvis_core/boucle/banc_reveil.py`, résultat dans
`docs/mesures/reveil-calme-2026-11-17.json`) :

```sh
cd core && .venv/bin/python -m jarvis_core.boucle.banc_reveil      # banc : ~/.local/share/jarvis/banc-voix
```

Au calme, « hey jarvis » sur la source AEC (25 prises) : 40 % détectés de 0,2 à 0,3, 28 % à 0,5, 16 % à 0,9 (score
médian 0,12) ; « jarvis » seul (4 prises) : 50 % à 0,2, 0 % dès 0,5. Aucun seuil n'atteint 90 % : le modèle générique
« hey_jarvis » ne connaît pas la voix de samir ; le seuil ne le sauve pas (garder `reveil.seuil = 0.2`, le raccourci et
l'orbe d'abord, décision E7). Faux réveils par heure : pas de prise de bruit enregistrée (à faire, ci-dessous).
Enregistrer (au repos, `systemctl --user stop jarvis-core`), avec `jarvis banc` (`boucle/banc_enregistrer.py`, repris tel
quel du dépôt privé ; les 30 prises du 16/11 ont été copiées dans `~/.local/share/jarvis/banc-voix`) :

```sh
jarvis banc verifier                                         # sources aec et brut, essai de 3 s
jarvis banc reveil --phrase "jarvis" --condition calme --nombre 20
jarvis banc bruit --minutes 60 --condition tele              # faux réveils par heure
jarvis banc bilan
```

## 5 bis. La scène du HUD en tuiles (17 novembre 2026)

Les fenêtres du HUD se rangent comme celles d'Hyprland (disposition « dwindle » de son bureau), avec
`react-mosaic-component` (Apache-2.0). Réglage `interface.scene` (`JARVIS_SCENE`), **allumé par défaut** parce que
l'ancien affichage reste disponible : coupé, le HUD retrouve ses colonnes empilées façon Time Machine (`Stage.tsx`,
intact) et l'outil `scene` n'est plus offert au cerveau (module `corps/scene`, coupé par son réglage). Autres réglages de la
section `[interface]` : `scene_couleurs` (`hud` : cyan du HUD ou couleur du persona en scène ; `hyprland` : actif `#00ff41`,
inactif `#595959aa`), `scene_ecart` (`lisible` : petit écart ; `aucun` : tuiles collées), `scene_max` (6 tuiles au plus à l'écran), `scene_repli_s`
(30 s avant qu'une fenêtre finie se replie ; 0 = jamais). Le Core les envoie au HUD à chaque connexion.

- **Une scène qui reste** (`components/hud/useScene.ts`, `scene.ts`) : chaque fenêtre a un identifiant stable, un type, un état
  (`active`, `attente`, `finie`, `repliee`), une origine (Jarvis, persona, expert) et une date. Plus de vidage à chaque demande.
- **Dwindle autour de l'orbe** (`Mosaique.tsx`) : un arbre de tuiles de chaque côté de l'orbe, qui reste dégagée ; la 1re fenêtre
  prend la zone, la suivante coupe la fenêtre focalisée selon son plus long côté ; séparateurs tirables, titre à tirer pour
  réorganiser ; au-delà de `scene_max`, les plus anciennes inactives vont dans la réserve. Les fenêtres ne sont jamais
  démontées en changeant de tuile (une vidéo ne repart pas) : react-mosaic ne dessine que les emplacements.
- **Réserve** (`ReserveScene.tsx`) : bande d'onglets en bas (icône, titre, couleur de l'origine). Quiz terminé, vidéo finie, réponse lue :
  la fenêtre s'y replie seule ; un clic ou l'outil `scene montrer` la ramène.
- **Groupes** (onglets dans une tuile), **flottant** (vidéo, image : déplacer, redimensionner), **épingler** (« garde ça affiché »).
- **Core** : `socle/util/scene.py` retient le contenu des fenêtres envoyées (clé stable `scene_cle` : le même contenu met à jour sa
  fenêtre) et le rejoue à une interface qui se reconnecte (`surfaces/bridge.py`, écran du PC seulement). L'état réel revient du HUD
  (`etat:`) : fenêtres, réserve, groupes. Outil `scene` : `modules/corps/scene/`. Tests : `core/tests/surfaces/test_scene.py`.

## 6. Ce qui reste à faire

1. Commiter l'étape 11 (puis régénérer le tirage pour y faire entrer la commande `jarvis`).
2. Valider ou refuser la fusion des ports (§3).
3. Faire les essais réels, au repos : `cerveau.experts`, `veilleur.automatisations`, `voix.moteur = pipecat` (mesurer
   avant de basculer, décision E7) ; en Pipecat : une annonce, « qui parle » avec le moteur des profils (ONNX par défaut), `ecoute.micro_source`.
4. Le reste du code déplacé tel quel (boucle classique, surfaces, clients repris) entre dans RANGES/TYPES quand on le
   retouche ; `agent.py` reste à découper.
5. Fusion physique de la mémoire (`memoire/migration.py`) : écrite et testée, jamais lancée sans samir.
6. Les 14 experts du plan (`agents/experts/`, équipes atelier, commerce, contenu, gestion) sont écrits, coupés par
   défaut ; serveurs MCP conseillés : `connexions/mcp/catalogue.toml` (référence, jamais actif) ; GsKnora déclaré dans
   jarvis.toml (jeton à ranger, identifiant du point MCP à remplacer).
7. `topologie.py` : les tirages 00 à 14 ne se régénèrent plus à l'identique (déjà le cas avant le chantier), le 16
   échoue (fichier `brain/pile_dev.py` cité avant d'exister) ; 15, 17, 18, 19 et 20 se régénèrent à l'identique.
