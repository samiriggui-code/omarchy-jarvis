# Mission : satellite-salon

_Première mission de Jarvis orchestrateur (méthode des trois agents), donnée par samir le
11 octobre 2026. Projet : `~/Projects/satellite-salon`._

## Objectif

Le Raspberry Pi déjà branché sur le réseau de la maison (le « satellite du salon ») doit
devenir **une extension du nouveau Jarvis**, celui du PC Omarchy. Il a deux rôles :

1. **L'oreille et la voix de Jarvis au salon.**
   - Le satellite capte la parole (micro, mot de réveil) et l'envoie au Core de Jarvis.
   - Il diffuse les réponses sur les enceintes.
   - Il garde la caméra du salon.
   - Il s'annonce au Core comme appareil (`pi-salon`) et donne de ses nouvelles régulièrement.
2. **La passerelle vers Jarvis** pour les sessions Claude de samir, quel que soit l'appareil :
   Claude Code sur le PC portable, Claude sur le téléphone, sessions Claude dans le cloud.
   Ces sessions passent par le satellite pour parler au Jarvis qui tourne sur le PC Omarchy.

## Ce qui existe aujourd'hui

- Le Pi tourne **avec l'ancien Jarvis** : le service satellite `jarvis-ear`.
- Côté Core du nouveau Jarvis (dépôt jarvis-omarchy), tout est déjà prévu pour un satellite :
  - `salon_ingest.py` : le Pi envoie en POST un WAV après détection de parole. Écoute sur
    `:8766`, jeton `JARVIS_SALON_TOKEN`, routes `/v1/salon/` et `/v1/devices/`.
  - `salon_speaker.py` : le Core envoie la voix au Pi (`JARVIS_SALON_SPEAKER_URL`, port 8767).
  - `salon_camera.py` : le flux MJPEG du Pi (`JARVIS_SALON_CAM_URL`, port 8768).
  - `devices.py` : le protocole des appareils, `device.register`, `device.capabilities`,
    `device.heartbeat`, et `GET /v1/devices`.
  - `remote_exec.py` : Jarvis se connecte au Pi en SSH, avec une clé dédiée.
  - Voir aussi `omarchy/env.example`, section satellite salon.

## Contraintes de samir

- **On ne casse pas le Pi en service.** Tout se prépare dans le dépôt `satellite-salon`.
  L'installation sur le Pi se fait **par Jarvis, avec l'accord de samir**, comme un
  déploiement, et avec un retour arrière possible vers l'ancien `jarvis-ear`.
- **Le PC Omarchy changera peut-être de pièce** (chambre ou bureau du salon, pas encore
  décidé). Le satellite ne met donc jamais l'adresse de Jarvis en dur. Il la trouve par
  configuration ou par le réseau local (mDNS, par exemple `jarvis-core.local`).
- **Jarvis éteint, le satellite tient debout** : il attend et se reconnecte, sans planter.
- **Sécurité de la passerelle :**
  - un jeton par client (portable, téléphone, cloud), révocable ;
  - aucune action sensible sans l'accord de samir. Le Core de Jarvis l'applique déjà avec
    `owner_gate` : la passerelle relaie, elle ne contourne jamais ;
  - aucun port ouvert sur la box sans décision de samir.
- **Pas de secret dans le dépôt** : les jetons et les clés vont dans un `.env` sur le Pi.
- Le code est en français (messages, docs), comme le reste de Jarvis.

## Choix par défaut, à valider par samir avant de lancer les agents

- **Le satellite** : un service Python sur le Pi, qui remplace `jarvis-ear` et parle le
  protocole actuel du Core (ingest, speaker, caméra, devices). Ses ports restent les mêmes,
  pour ne rien changer au Core.
- **La passerelle** : un serveur **MCP** sur le Pi (HTTP « streamable »). Les sessions Claude
  s'y branchent comme connecteur. Il expose peu d'outils, et des outils sûrs, qui relaient
  vers le Core :
  - faire dire une phrase à Jarvis ;
  - envoyer une notification ;
  - lire l'état de Jarvis et de ses projets (orchestrateur : état) ;
  - confier une consigne à l'orchestrateur, qui demandera l'accord de samir.
- **Accès hors de la maison** (téléphone, cloud) : par **Tailscale**, sans ouvrir de port
  sur la Freebox. Sinon la passerelle reste limitée au réseau local.
- **« Front »** : une petite page d'état servie par le Pi, sans framework lourd. Elle montre
  la connexion au Core, les sessions Claude branchées et leurs derniers appels, le micro,
  les enceintes et la caméra. Il faut aussi un écran de gestion des jetons des clients.
- **Si le Core de Jarvis doit changer** (une route en plus pour la passerelle, par exemple),
  l'agent ne touche pas au dépôt jarvis-omarchy. Il l'écrit dans
  `.agents/coordination/QUESTIONS-<ROLE>.md`, et samir décide.

## Découpe attendue

- **Backend** :
  - inventaire de ce qu'attend le Core (lecture de `salon_*.py`, `devices.py`,
    `remote_exec.py`) ;
  - le service satellite (micro et mot de réveil, ingest, enceintes, caméra, annonce et
    battement de cœur) ;
  - la découverte du Core ;
  - la passerelle MCP et ses jetons ;
  - les scripts d'installation et de retour arrière sur le Pi ;
  - des tests sans matériel : faux micro, faux Core.
- **Front** : la page d'état et la gestion des jetons, sur des données simulées tant que
  l'API du satellite n'est pas intégrée.
