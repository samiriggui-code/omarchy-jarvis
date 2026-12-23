# AGENTS.md — guide des agents de code pour Jarvis

Les règles de travail pour un agent de code (Claude Code, Codex, Grok…) qui modifie Jarvis, en français et en court.

## 1. Principes

- **Réfléchir avant d'écrire** : lire le code touché et ses tests d'abord.
- **Simple d'abord** : pas de nouvelle couche ni de nouveau dossier sans raison ; ce qui marche ailleurs (ancien
  Jarvis, Octop) se recopie, adapté, plutôt que réécrit.
- **Chirurgical** : ne changer que ce qui est demandé ; jamais le design de l'interface ; jamais les textes lus par le
  modèle sans l'accord du mainteneur (un texte neuf est signalé).
- **Vérifiable** : chaque changement arrive avec son test (vrai point d'entrée, moins de 5 s, aucun réseau extérieur).

## 2. Les couches et qui importe qui

Le Core (`core/jarvis_core/`) est rangé en couches. Une couche n'importe que les couches **au-dessous** d'elle :

```
socle                                         rien au-dessus (config, garde, registre, moteur, langue, util, erreurs)
  ← connexions                                un client par système extérieur, sans métier
    ← modules · agents · automatisation · memoire · canaux · greffons     les capacités (se servent entre elles)
      ← boucle · surfaces                     la voix, et ce que le Core expose (ports, routes, MCP)
```

- `socle` n'importe que `socle` ; `connexions` que `socle` et `connexions` ;
- le milieu n'importe jamais `boucle` ni `surfaces` ;
- l'ancien monde (`brain/`, `desktop/`, `voice/`, `vision/`, `auth/`, `osint/`, `usage/`…) n'est pas encore rangé :
  le milieu et le haut peuvent s'en servir, `socle` et `connexions` non.

Les écarts qui existent aujourd'hui sont **nommés un par un** dans `core/tests/test_couches.py` (`EXCEPTIONS`) : le
test refuse tout nouvel écart, et signale une exception devenue inutile pour qu'on la retire. Un import fait à
l'intérieur d'une fonction compte comme un autre.

## 3. Interdits

- Démarrer Jarvis ou un service pendant un essai ; redémarrer seulement au repos (`journalctl --user -u jarvis-core`).
- Un secret, un jeton, une adresse IP, un mot de passe ou un prénom d'enfant dans le dépôt, les tests ou un commit.
- Affaiblir la garde (`socle/securite/garde.py`), les règles des commandes (`socle/securite/command_impact.py` et `commandes_dangereuses.toml`), la
  vérification des adresses MCP (`connexions/mcp/adresses.py`).
- Une action critique (paiement, envoi, déploiement, terminal, publication) sans la voix ET le visage du propriétaire.
- Un service chinois ou payant ; un appel réel à un service extérieur dans un test (faux serveur local).
- Supprimer un fichier (on range : `git mv` vers `core/archives/`) ; toucher au Pi du salon sans le mainteneur.
- Pousser sur GitHub sans que le mainteneur l'ait demandé.

## 4. Commandes

```sh
cd core && make verifier                               # ruff + mypy (code rangé : RANGES/TYPES) + pytest
cd core && .venv/bin/python -m jarvis_core.tests phase0      # la série de base
cd core && .venv/bin/python -m jarvis_core.tests --lies      # les tests liés aux fichiers modifiés
cd core && make format                                 # met en forme le code rangé
jarvis etat | verifier | config valider | mcp connecter <nom> | module recharger <id>
```

Avant chaque commit : `make verifier`, `phase0` et `--lies` verts. Commits atomiques, messages en français.

## 5. Où mettre quoi

| Je veux… | Où |
|---|---|
| un nouvel outil pour le cerveau | `modules/<destination>/<module>/` : le code, `module.toml` (outil, risque, niveau), `setup(ctx)` dans `__init__.py` |
| parler à un système extérieur | `connexions/<système>/` (`connexion.toml`, client sans métier) |
| un serveur MCP d'ailleurs | `[[mcp.serveur]]` dans `~/.config/jarvis/jarvis.toml` (fiche : `connexions/mcp/catalogue.toml`) |
| un greffon tiers (compétence ou MCP installable depuis Paramètres) | `greffons/catalogue.toml` |
| un réglage | le schéma de `socle/config/config.py` (section, clé, variable `JARVIS_*`, défaut) ; jamais lire une variable non déclarée |
| un secret | le trousseau (`socle/config/secrets.py`), par son NOM ; jamais dans jarvis.toml |
| un expert, une personnalité, une équipe | `agents/experts/<id>/` (agent.toml, SOUL.md, skills/), `agents/personnalites/`, `agents/equipes/` |
| une tâche planifiée | `automatisation/` |
| retenir ou rappeler | `memoire/` (une porte : `memoire()`) |
| un message qui arrive par une porte | `canaux/` |
| la boucle de la voix | `boucle/` |
| un port, une route, une page | `surfaces/` (la carte des ports : `surfaces/ports.py`) |
| une règle de sécurité | `socle/securite/` (données dans un fichier TOML quand c'est possible) |
| une erreur qui traverse | `JarvisError(CodeErreur.X, …)` (`socle/erreurs.py`) |
| un test | `core/tests/<famille>/test_*.py` (pytest) ; celui d'un module dans `modules/…/<module>/tests/` |
| une traduction | `omarchy/interface/public/i18n-en.json` (interface), `socle/langue/` (le Core) |

## 6. Règles de code

600 lignes par fichier, 80 par fonction, aucune exception avalée sans trace, aucun port ni chemin en dur, noms en
français, une seule configuration du journal (au démarrage du Core).
