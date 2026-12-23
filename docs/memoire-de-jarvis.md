# Mémoire de Jarvis

_Note d'architecture, état au 12/10/2026. L'étude d'origine est dans [etudes/memoire-mempalace.md](etudes/memoire-mempalace.md)._

Jarvis est le second cerveau de Samir : il doit pouvoir lui rappeler à tout moment ce qui a été dit, décidé ou changé.
Les fichiers sur disque sont la vérité ; MemPalace n'est que l'index de recherche par le sens, reconstructible.

## Les quatre étages

| Étage | Où | Écrit par | Sert à |
|---|---|---|---|
| **Fil de conversation** | `~/.local/share/jarvis/fil/AAAA-MM-JJ.jsonl` | `brain/fil.py`, après chaque tour réel | reprendre la conversation après un redémarrage |
| **Résumés de session** | `fil/sessions/*.json`, `journal/sessions/*.md`, Obsidian `Journal Jarvis/AAAA-MM-JJ.md`, journal d'agent MemPalace | `fil.resumer()` | « où on en était ? », le récit d'une journée |
| **Décisions** | `journal/decisions/*.md` (aile `decisions`) | l'outil `memoire_retenir` et la capture automatique `fil.capter()` | « qu'est-ce qu'on a décidé sur X ? » |
| **Palais** | `~/.local/share/jarvis/palace` (Chroma) | `palace.py`, `memory_feed.py` | `palace_query` : tout retrouver par le sens |

## Le fil de conversation

- Un tour = une ligne JSON : heure, session, interlocuteur, demande, réponse, outils appelés et leur résultat résumé.
- Écriture par un fil dédié : une ligne entière par `write` en `O_APPEND`, puis `fsync`. La chaîne vocale n'attend
  jamais le disque, et un plantage perd au pire le tour en cours.
- Au premier démarrage, les conversations déjà consignées (`conversations/AAAA-MM-JJ.md`) des deux derniers jours y
  sont versées une fois (`origine: "import"`).
- Rétention : `JARVIS_FIL_RETENTION_DAYS` (3650 jours par défaut depuis le 22/12, pour la timeline ; 90 jours au plus pour le fil privé d'un autre adulte).

## Les sessions

Une session se ferme après 30 minutes sans échange (`JARVIS_FIL_SESSION_IDLE`) ou au démarrage suivant du Core.
Son résumé est structuré : sujets, décisions, changements faits sur les machines et les projets, tâches en suspens,
erreurs corrigées. Il est rangé dans le palais (aile `conversations` et `diary_write`) et dans la note Obsidian du jour,
réécrite en entière à chaque résumé. Le résumé est idempotent : une session n'est jamais résumée deux fois.

## Le réveil

Chaque nouvelle session du cerveau (redémarrage du Core, ou oubli après 30 minutes d'inactivité) reçoit dans son prompt
système un bloc « Ce que je dois savoir » (`fil.bloc_reveil()`) :

1. les règles et préférences de Samir (aile `decisions`, types `regle` et `preference`) ;
2. les décisions et changements des 7 derniers jours, datés ;
3. le résumé de la dernière session et ses tâches en suspens ;
4. les 30 derniers échanges des dernières 24 heures (`JARVIS_FIL_REPRISE_TOURS`, `JARVIS_FIL_REPRISE_HEURES`).

Pour une question plus ancienne ou plus précise, Jarvis interroge le palais avec `palace_query`.

## La capture automatique

Après chaque tour, des règles repèrent ce qui peut être une décision, une règle, une préférence ou un changement
d'infrastructure (« désormais… », « on garde… », « j'ai installé… », ou un outil qui agit sur une machine). Seuls ces
tours passent par un petit appel au modèle, qui confirme et rédige la décision avec son pourquoi et son projet. Elle est
rangée dans l'aile `decisions`. Un fait à valeur unique qui change (la machine du Core, une version, la pièce d'un
appareil) passe aussi par `kg_supersede`. Si Jarvis a déjà appelé `memoire_retenir` dans le tour, rien n'est capté en
double. `JARVIS_FIL_CAPTURE=0` coupe la capture.

## Les notes Obsidian : remplacées, pas empilées

`palace.notes_keeper()` vérifie toutes les 3 minutes si une note de `Jarvis/` a changé. Si oui :

1. copie filtrée des notes dans `palace-notes` (sans `Proches`, `Inventaires`, `Séances`) ;
2. ménage (`brain/_palace_menage.py`, dans le venv de MemPalace) : tiroirs des notes supprimées ou renommées retirés,
   et, pour une même note, seule la version la plus récente gardée ;
3. indexation : le mineur de MemPalace supprime les tiroirs d'une note modifiée avant de la réindexer.

Mesure du 12/10 sur le palais réel : 0 note en plusieurs versions. Les anciens « NUC » venaient des documents des
dépôts (aile `projets-docs`) et d'un libellé d'alerte, corrigés à la source.

## Confidentialité

Tout ce qui entre dans le fil, les résumés et les décisions passe par `fil.nettoyer()` : la garde mémoire du Core, puis
le masquage systématique des jetons, en-têtes `Bearer`, adresses IP et MAC, même hors du mode tournage. Le journal
est en lecture seule pour son propriétaire (`600`).

## Tests

```bash
cd core && .venv/bin/python -m jarvis_core._smoke_fil
```

Redémarrage simulé, reprise du fil, résumé de session, capture d'une décision, `kg_supersede`, filtrage, rétention,
reprise des anciennes conversations, et remplacement d'une note modifiée sur un vrai palais MemPalace temporaire.
