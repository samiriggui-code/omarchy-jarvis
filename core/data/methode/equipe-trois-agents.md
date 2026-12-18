# Méthode : équipe de trois agents, Jarvis orchestrateur

_Stratégie de travail de samir, à appliquer par Jarvis sur chaque projet de développement
qu'il prend en charge (outil `orchestrateur`). Le guide générique, plus bas, vient du skill
ai-operating-system ; ici, le rôle d'ARBITRE est tenu par **Jarvis, l'orchestrateur**._

## Chez Jarvis

- **Jarvis découpe** le projet selon ce guide : il écrit le cahier des charges, le contrat
  d'API et les lots dans `<projet>/.agents/coordination/`.
- **Deux sous-agents Claude Code**, un BACKEND et un FRONT, travaillent chacun dans son
  dossier, à l'intérieur du projet : `<projet>/.agents/backend` et `<projet>/.agents/front`.
  Ce sont des worktrees du même dépôt. `/.agents/` est ignoré par git, en local, dans
  `.git/info/exclude`.
- **Aucun sous-agent ne pousse**, ni n'ouvre de PR. Il livre une branche commitée en local.
- **À chaque livrable, Jarvis :**
  1. relance lui-même les contrôles : tests du backend, typecheck, build et tests du front ;
  2. décide :
     - **intégrer** le lot dans le projet original ;
     - ou **renvoyer** le lot à l'agent avec les erreurs, deux fois au plus ;
     - ou **prévenir samir** que le lot est bloqué ;
  3. vérifie le rendu du front sur le serveur de dev, qui tourne en permanence. Si Next.js
     ou React affiche une erreur, il renvoie le front corriger ;
  4. **prévient samir**, à la voix et par notification ;
  5. **note tout dans la mémoire du projet** (Obsidian, `Jarvis/Projets/<projet>.md`) :
     décision, branche, commit, contrôles. Il le note aussi dans
     `.agents/coordination/JOURNAL.md`.
- **GitHub et VPS** : seulement avec l'accord de samir, donné à la voix ou au clavier et
  vérifié par le Core. Pour pousser, c'est `orchestrateur pousser`. Pour déployer, c'est l'outil
  `deploy`.
- **Projets protégés** (304, IchiVol, GSMS, clients) : l'intégration se fait sur une branche
  `jarvis/<sujet>`, jamais sur `main`.

---

# Équipe de trois agents : arbitre, backend, front

Ce guide organise trois sessions Claude Code qui travaillent en même temps, et sans se gêner, sur le même dépôt :

- un **backend** qui livre l'API ;
- un **front** qui livre les écrans ;
- un **arbitre** qui tranche, relit et fusionne.

Il vient d'un vrai chantier (gsms-security, octobre 2026). Chaque règle répond à un problème qui a réellement coûté du temps.

## 1. Quand l'utiliser

**Oui :**
- un chantier de plusieurs heures avec une API et une interface à faire avancer ensemble ;
- un humain qui veut laisser tourner les agents sans les surveiller.

**Non :**
- une correction ou une fonctionnalité isolée : un seul agent suffit ;
- un projet sans contrat d'API stable entre le backend et le front.

## 2. Les rôles

| Agent | Fait | Ne fait jamais |
| --- | --- | --- |
| **ARBITRE** | Tranche les désaccords ; écrit le cahier des charges, les décisions et les lots ; relit chaque livraison ligne par ligne ; fusionne en local et pousse sur GitHub (lui seul) ; garde l'appli de l'humain à jour ; écrit la passation du soir | Coder une fonctionnalité ; poser à l'humain une question qu'il peut trancher lui-même |
| **BACKEND** | Modèles, migrations, API, tests, règles métier ; tient `ETAT-BACKEND.md` | Toucher au front ; changer le contrat d'API sans décision de l'arbitre |
| **FRONT** | Écrans, appels à l'API, droits affichés ; tient `ETAT-FRONT.md` | Toucher au backend ; appeler un endpoint absent du contrat |

L'humain fixe le cap et répond aux questions métier. Il ne fait pas le chef d'orchestre.

## 3. Mise en place, une seule fois, faite par l'arbitre

```
cd <depot>
git checkout main && git pull
echo "/.agents/" >> .gitignore
git worktree add .agents/backend -b backend/demarrage
git worktree add .agents/front -b front/demarrage
mkdir .agents/coordination
```

**Un projet, un seul dossier.** Tout tient dans `<projet>` :
- le dépôt lui-même, sur `main` : l'arbitre y travaille, et l'appli de l'humain tourne là ;
- `<projet>/.agents/`, l'atelier des agents, avec `backend/`, `front/` et `coordination/`. Il est ignoré par git (`/.agents/` dans `.gitignore`) : rien de l'atelier n'est commité, le travail revient sur `main` par des PR.

**Aucun dossier n'est créé à côté du projet**, dans le dossier de travail de l'humain. Des dossiers `<projet>-moteur`, `<projet>-front` ou `<projet>-coordination` éparpillés, et il ne sait plus qui fait quoi. Un worktree se range avec `git worktree move`, jamais avec un simple déplacement de dossier. On ne supprime un worktree qu'après avoir commité et poussé son travail.

**Règle absolue : un agent, un dossier.**
- Deux agents dans le même dossier git, c'est la collision assurée : checkout et commit croisés, travail non commité embarqué par l'autre, branche créée au mauvais endroit.
- L'arbitre reste dans le dossier principal, sur `main`. C'est souvent aussi le dossier où tourne l'appli de l'humain.

**Lancer chaque session dans son dossier**, puis la renommer tout de suite (`/rename arbitre`, `/rename backend`, `/rename front`). Les messages entre sessions deviennent lisibles. Seul l'humain peut renommer une session.

Phrase de lancement type :

> Tu es l'agent <RÔLE>. Lis le skill ai-operating-system, puis son fichier equipe-trois-agents.md, puis le fichier de passation le plus récent dans <projet>/.agents/coordination, et suis-les. Travaille de façon autonome jusqu'à la fin de tes lots, sans me demander de nouvelles.

## 4. Le tableau commun (`<projet>/.agents/coordination/`, hors git)

**Chaque fichier n'a qu'un seul rédacteur.** Les autres le lisent seulement.

| Fichier | Rédacteur | Contenu |
| --- | --- | --- |
| `PROPOSITION-BACKEND.md` | backend | Périmètre, modèles, **contrat d'API complet**, lots ; puis son avis sur la proposition du front |
| `PROPOSITION-FRONT.md` | front | Routes, écrans, endpoints nécessaires (existants ou manquants), lots ; puis son avis sur la proposition du backend |
| `DECISIONS.md` | arbitre | Décisions datées et numérotées (D1, D2…), avec le pourquoi |
| `CDC.md` + `CDC-CONTRAT.md` | arbitre | Cahier des charges, et contrat d'API **figé** (copie de la proposition du backend, avec ses amendements) |
| `TACHES.md` | arbitre | Lots numérotés, dépendances, critères d'acceptation, statut ; en tête, la mention `VALIDÉ PAR ARBITRE` |
| `REVUES.md` | arbitre | Verdict de chaque livraison : fusionnée, ou corrections à faire |
| `ETAT-BACKEND.md`, `ETAT-FRONT.md` | chaque agent | Lot en cours, branches livrées (commit, contrôles), endpoints livrés ou attendus |
| `QUESTIONS.md` | tous (une section chacun) | Points pour l'humain, avec le choix par défaut retenu en attendant |
| `PASSATION-AAAA-MM-JJ.md` | arbitre | État du soir et reprise du lendemain |

**Trace dans git :** après chaque arbitrage, chaque revue et chaque fusion, l'arbitre recopie le tableau dans `docs/coordination/`, commite et pousse. Rien ne se perd, et l'humain retrouve tout sur GitHub.

## 5. Déroulé

### Phase A : réfléchir avant de coder (personne ne code)

1. Le backend et le front lisent le code existant et écrivent chacun leur proposition.
2. Chacun lit la proposition de l'autre et ajoute son avis **à la fin de son propre fichier**. Le contrat d'API doit être le même des deux côtés.
3. L'arbitre tranche chaque désaccord dans `DECISIONS.md`, fige le contrat et écrit les lots.
4. **Si un avis tarde, l'arbitre tranche quand même.** Il le note dans une décision, et le retardataire conteste après coup dans `QUESTIONS.md`. Personne ne reste bloqué en attendant.

### Phase B : livrer

**Les agents livrent en local, seul l'arbitre met à jour le projet original et GitHub.** Les dossiers `.agents/backend` et `.agents/front` partagent le dépôt git du projet : une branche commitée par un agent est visible tout de suite dans le dossier original, sans aucun `push`.

- **Un lot correspond à une branche (`backend/lot-NN-nom`, `front/lot-NN-nom`), commitée dans le dossier de l'agent.** Pas de `git push`, pas de PR.
- Avant de livrer, l'auteur lance lui-même les contrôles (tests, migrations, typecheck, build). Il écrit ensuite « LIVRÉ : branche, commit, contrôles OK » dans son `ETAT` et prévient l'arbitre.
- **L'arbitre décide, dans le dossier original :**
  - il relit `git diff main...<branche>` et relance les contrôles ;
  - il fusionne avec `git merge --no-ff <branche>` ;
  - il remet l'appli de l'humain à niveau ;
  - puis il lance `git push origin main` si le lot doit partir sur GitHub. La CI tourne alors sur `main`.
- Après chaque fusion, chaque agent intègre `main` dans son dossier avec `git merge main`, sans `fetch` : c'est le même dépôt.
- **L'auteur n'attend pas la revue.** Il enchaîne sur le lot suivant, avec une branche partie de la précédente si besoin.
- Le front n'appelle que des endpoints du contrat. Si un endpoint n'est pas encore fusionné, il travaille sur des données simulées qui respectent le contrat, puis les branche dès la fusion.
- Tout changement de contrat passe par une décision de l'arbitre.

### Phase C : arrêt du soir

L'humain dit stop. L'arbitre demande alors à chacun de :
- finir l'écran ou la tâche en cours, sans rien commencer ;
- commiter et pousser ;
- mettre son `ETAT` à jour ;
- envoyer une ligne de bilan.

L'arbitre écrit ensuite `PASSATION-<date>.md` : ce qui est fusionné, les branches livrées pas encore fusionnées, l'ordre de reprise, les phrases de relance, l'état de l'appli locale et les questions ouvertes. Il commite et pousse.

## 6. La revue de l'arbitre

Pour fusionner, toutes les cases doivent être cochées :

- [ ] Le lot correspond au cahier des charges, ni plus ni moins.
- [ ] Les contrôles relancés par l'arbitre sont verts sur le dernier commit, ou bien l'échec est **prouvé étranger** à la livraison. Dans ce cas, c'est écrit dans `REVUES.md` et un correctif est demandé tout de suite.
- [ ] Les droits sont vérifiés par rôle, avec des tests sur les refus (403 et 404).
- [ ] Les objets liés appartiennent au même périmètre (site, client, compte).
- [ ] La migration est réversible, testée aller, retour, aller.
- [ ] Pas de doublon avec un module existant, pas de secret dans le code.
- [ ] Le diff est relu en entier, et l'arbitre a cherché lui-même les **chemins de contournement** (une donnée cachée dans la liste mais visible ailleurs ; un objet désactivé dont les alertes continuent ; un test qui dépend de l'heure).

**Une correction se demande sur la même branche, avec un test qui la prouve.** Les remarques qui ne bloquent pas vont dans `REVUES.md`, à traiter dans un lot suivant.

## 7. Les pièges vécus et leur parade

| Piège | Parade |
| --- | --- |
| Deux agents dans le même dossier git | Un worktree par agent dès le départ (section 3) |
| Des dossiers d'agents éparpillés dans le dossier de travail de l'humain : il ne sait plus qui fait quoi | Tout dans `<projet>/.agents/`, ignoré par git (section 3). Un ancien worktree se commite, se pousse, puis se supprime avec `git worktree remove` |
| L'humain ne voit rien après plusieurs heures de travail | **Les écrans visibles d'abord.** Chaque entrée « bientôt » des menus devient un écran branché sur les endpoints existants, une livraison par écran, au moins une toutes les 45 min. La refonte et les écrans qui attendent le backend viennent ensuite. |
| L'appli locale de l'humain cassée après une fusion (dépendance manquante, migrations en retard) | **Après chaque fusion**, l'arbitre lance l'installation des dépendances si le fichier des dépendances a changé, puis les migrations, et vérifie que les pages principales répondent 200 |
| Une base locale vide : des écrans finis mais rien à voir | Un **jeu de démonstration** créé par l'API (un client, un site, des comptes de test par rôle) |
| Un agent qui se croit arbitre et refait la mise en place | Une seule phrase de lancement par rôle ; l'arbitre vérifie les worktrees avant d'agir |
| Une fiche de passation périmée (numérotation déjà prise, règle dépassée) | L'arbitre compare la passation à `main`, puis corrige par une décision (D1…) au lieu de suivre aveuglément |
| Un ordre de priorité qui cache la valeur en fin de file | L'arbitre corrige son propre arbitrage par une nouvelle décision, et le dit franchement |
| Un test qui dépend de l'heure (UTC contre heure locale) | Toujours calculer les dates attendues dans le fuseau du message |
| Des questions posées à l'humain en cours de route | Choix par défaut raisonnable, noté dans `QUESTIONS.md` ; on continue |

## 8. Communication entre sessions

- Les messages passent par `SendMessage`. La première ligne doit se suffire à elle-même.
- Commencer par le rôle : « ARBITRE : … », « BACKEND : … ».
- Une session peut retenir un message tant que l'humain ne l'a pas validé dans sa fenêtre. Si un agent ne bouge pas, c'est la première chose à vérifier.
- Un agent ne fait jamais pour un autre une action que l'humain lui a refusée.
- Quand l'humain dit « attends » dans la fenêtre d'un agent, ce dernier attend sa confirmation directe, pas celle de l'arbitre.

## 9. Ce qui reste déterministe

Ce guide applique la doctrine du skill : l'orchestration est faite de **règles écrites et de fichiers**, pas d'un agent de plus. Ce sont des fichiers à rédacteur unique, des décisions numérotées, une grille de revue et des contrôles de CI.

Les agents raisonnent là où c'est utile : concevoir, coder, relire. L'humain garde la main sur le métier, les priorités et l'arrêt du soir.
