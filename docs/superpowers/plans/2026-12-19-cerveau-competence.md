# Même Jarvis, quel que soit le cerveau

> Pour l'exécution : le dessin validé est `docs/superpowers/specs/2026-12-19-cerveau-competence-design.md`.

**But :** Grok, Mistral, GPT et le modèle local reçoivent la même compétence Jarvis et les mêmes règles de voix que Claude.

**Architecture :** `competence.texte_cerveau()` lit le `SKILL.md` publié, ou le régénère s'il manque, puis ajoute les règles de voix. `MoteurGrok` l'ajoute à la consigne, avec ou sans outils. Mistral, GPT et le local héritent de ce chemin. Claude et Codex ne changent pas.

**Spec :** `docs/superpowers/specs/2026-12-19-cerveau-competence-design.md`

## Contraintes

- Pas de nouveau texte lu par le modèle : la compétence et les règles de voix existent déjà.
- `moteur.py` dépasse déjà 600 lignes : la lecture du texte reste dans `competence.py`.
- Pas de commit ni de redémarrage sans demande.
- Le dépôt de travail porte déjà des modifications du graphe : ne pas les toucher.

## Tâche 1 : la consigne commune

**Fichiers :**
- Modifier : `core/jarvis_core/socle/moteur/competence.py`
- Modifier : `core/jarvis_core/socle/moteur/moteur.py`
- Test : `core/jarvis_core/_smoke_competence.py`
- Test : `core/jarvis_core/_smoke_moteur.py`

**Produit :** `texte_cerveau() -> str`

- [ ] Le test de compétence exige que `texte_cerveau()` contienne « Règles qui ne changent pas, quel que soit le cerveau » et « Tu parles à voix haute ».
- [ ] Le test moteur exige que le message système envoyé à Grok contienne ces deux phrases.
- [ ] Lancer les deux tests : ils doivent échouer avant le code.
- [ ] Écrire `texte_cerveau()` et l'ajouter dans `MoteurGrok._repondre` et `MoteurGrok._sans_outils`.
- [ ] Relancer `competence`, `moteur` et `--lies`.
