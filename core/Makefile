# Vérifications du Core (chantier « Jarvis structuré », étape 2).
#   make verifier   avant chaque commit : lint, types, tests
#   make tests      tous les tests (pytest, chaque _smoke dans son processus)
#   make format     met en forme le code rangé

PY      := .venv/bin/python
RUFF    := .venv/bin/ruff
MYPY    := .venv/bin/mypy
# Code rangé : règles complètes (ruff ; mypy pour TYPES). S'allongent à chaque étape du chantier.
SOCLE5B := jarvis_core/socle/erreurs.py jarvis_core/socle/util/texte.py jarvis_core/socle/util/temps.py jarvis_core/socle/util/env.py jarvis_core/socle/util/tour.py
# Étape 6A : le registre charge les modules (chargeur, et le setup(ctx) de chaque module).
REGISTRE6A := jarvis_core/socle/registre/chargeur.py $(wildcard jarvis_core/modules/*/*/__init__.py)
# Étape 6B : la garde unique (une décision pour chaque appel d'outil, branchée au crochet PreToolUse du SDK).
GARDE6B := jarvis_core/socle/securite/garde.py jarvis_core/socle/securite/boucles.py jarvis_core/socle/securite/fichiers_sensibles.py jarvis_core/socle/securite/debit.py jarvis_core/socle/securite/contenu_externe.py jarvis_core/socle/securite/journal.py
# Étape 7 : les connexions (un client par système extérieur, connexion.toml) et le client MCP générique. Les fichiers
# NEUFS seulement : les clients déplacés tels quels (omarchy/hypr.py, elevenlabs/client.py, cursor/client.py) entreront
# quand on les retouchera.
CONNEXIONS7 := $(wildcard jarvis_core/connexions/*.py jarvis_core/connexions/*/__init__.py) \
	jarvis_core/connexions/mcp/client.py jarvis_core/connexions/mcp/oauth.py jarvis_core/connexions/mcp/adresses.py jarvis_core/connexions/mail/client.py jarvis_core/connexions/agenda/client.py \
	jarvis_core/connexions/freebox/client.py jarvis_core/connexions/adb/client.py jarvis_core/socle/registre/connexions.py
# Étape 8A : agents/ (experts en dossiers, personnalités, équipes, délégation par les sous-agents du SDK, rôles du foyer).
AGENTS8A := $(wildcard jarvis_core/agents/*.py)
# Étape 8B : automatisation/ (déclencheurs cron/interval/date/evenement, modèle, exécution gardée, planificateur coupé
# par défaut, vue unique des routines, rappels et minuteurs). Le __init__.py de son module est déjà dans REGISTRE6A.
AUTOMATISATION8B := $(wildcard jarvis_core/automatisation/*.py)
# Étape 8b : memoire/ (une interface hiérarchique posée sur les stockages existants, migration future testée).
MEMOIRE8B := $(wildcard jarvis_core/memoire/*.py)
# Moteur, étape 2 : mesure/ (traces reliées, qualité, rapport) : lit les journaux, n'en écrit aucun.
MESURE := $(wildcard jarvis_core/mesure/*.py)
# Étape 8c : canaux/ (une chaîne unique : message entrant → identité et rôle → origine → cerveau → réponse, et un
# adaptateur par porte) et le lanceur unique de Claude Code (atelier, orchestrateur, diagrammes).
CANAUX8C := $(wildcard jarvis_core/canaux/*.py) jarvis_core/socle/moteur/claude_code.py
# Étape 9 : boucle/ (la boucle vocale rangée en étapes nommées, le choix du moteur) et la voix Pipecat en processus à
# part (boucle/pipecat/). Les fichiers NEUFS seulement : les modules de la boucle classique, déplacés tels quels
# (ecoute, micro, fin_de_parole, transcription, attente, parole_anticipee, synthese_flux, coupure, gardes,
# journal_voix), entreront quand on les retouchera.
BOUCLE9 := jarvis_core/boucle/__init__.py $(wildcard jarvis_core/boucle/pipecat/*.py)
# Voix, suite de l'étape 9 (17/11) : la source du micro (micro.py, retouché : ecoute.micro_source) et le banc du mot de
# réveil (banc_reveil.py, neuf, porté de voix-pc/evaluer.py).
BOUCLE9 += jarvis_core/boucle/micro.py jarvis_core/boucle/banc_reveil.py
# Étape 10 : surfaces/ (ce que le Core expose : pont et relais 8767, Paramètres 8772, MCP 8771, routes WebSocket). Le
# fichier NEUF seulement : bridge, uiproxy, uifeed, reglages_http, mcp_acces et ws/, déplacés tels quels, entreront
# quand on les retouchera.
SURFACES10 := jarvis_core/surfaces/__init__.py jarvis_core/surfaces/reglages_lecture.py jarvis_core/surfaces/reglages_personas.py \
	jarvis_core/surfaces/reglages_automatisations.py
# Étape 11 : la commande `jarvis` (etat, verifier, config, init, installer, run), l'installation sur la session (à blanc
# par défaut) et la carte des ports.
OUTILS11 := jarvis_core/cli.py jarvis_core/installation.py jarvis_core/surfaces/ports.py
# École (17/11) : le programme scolaire de l'année (action `programme` de revision, coupée par défaut) et son extraction
# depuis les programmes officiels (scripts/, hors du paquet).
ECOLE := jarvis_core/modules/famille/ecole/programme.py scripts/ecole_extraire.py scripts/ecole_notions.py
# Connaissances (17/11) : les bases de documents sur ce PC (port du moteur d'Octop), leurs connexions (ollama, mistral),
# leur rubrique des Paramètres et l'import des programmes scolaires.
# (les __init__.py des connexions sont déjà dans CONNEXIONS7)
CONNAISSANCES := $(wildcard jarvis_core/memoire/connaissances/*.py) jarvis_core/connexions/ollama/client.py \
	jarvis_core/connexions/mistral/client.py jarvis_core/surfaces/reglages_connaissances.py scripts/connaissances_ecole.py
RANGES  := jarvis_core/_smoke_correctifs_1711.py $(SOCLE5B) $(REGISTRE6A) $(GARDE6B) $(CONNEXIONS7) $(AGENTS8A) $(AUTOMATISATION8B) $(MEMOIRE8B) $(MESURE) $(CANAUX8C) $(BOUCLE9) $(SURFACES10) $(OUTILS11) $(ECOLE) $(CONNAISSANCES) tests
# mail/client.py : types d'imaplib à resserrer (code repris tel quel) ; ruff seulement pour l'instant.
TYPES   := $(SOCLE5B) $(REGISTRE6A) $(GARDE6B) $(filter-out jarvis_core/connexions/mail/client.py,$(CONNEXIONS7)) $(AGENTS8A) $(AUTOMATISATION8B) $(MEMOIRE8B) $(MESURE) $(CANAUX8C) $(BOUCLE9) $(SURFACES10) $(OUTILS11) $(ECOLE) $(CONNAISSANCES) tests
GRAVES  := E9,F63,F7,F82

.PHONY: verifier lint lint-rapide types tests format outils

verifier: lint types tests

lint:
	$(RUFF) check --select $(GRAVES) jarvis_core
	$(RUFF) check $(RANGES)
	$(RUFF) format --check $(RANGES)

# Pour le crochet pre-commit (.pre-commit-config.yaml à la racine) : les mêmes règles que `lint`, sans le balayage large.
lint-rapide:
	$(RUFF) check $(RANGES)
	$(RUFF) format --check $(RANGES)

types:
	$(MYPY) $(TYPES)

tests:
	$(PY) -m pytest -n auto --dist loadgroup

format:
	$(RUFF) check --fix $(RANGES)
	$(RUFF) format $(RANGES)

outils:
	uv pip install --python $(PY) -r requirements-dev.txt
