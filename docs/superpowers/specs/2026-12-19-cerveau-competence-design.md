# Même Jarvis, quel que soit le cerveau

Date : 2026-12-19. Validé par Samir.

## Intention

Le cerveau branché peut être Claude, Grok, GPT, Mistral ou un autre. Jarvis se comporte comme d'habitude, ni plus ni moins. Comme Omarchy, Jarvis donne son mode d'emploi par une compétence `SKILL.md`. Le cerveau s'y branche pour prendre en main Omarchy et Jarvis.

## Aujourd'hui

- La compétence `jarvis` est générée et publiée dans `~/.local/share/jarvis/skills/jarvis/SKILL.md`, puis liée chez Claude, Codex et `~/.agents`.
- Claude charge les compétences de l'utilisateur et reçoit les règles de voix.
- Grok, Mistral, GPT et le modèle local appellent une API. Ils ne lisent pas le fichier de compétence. Ils reçoivent seulement la carte courte des outils.

## Dessin

- Une seule compétence Jarvis, déjà publiée.
- Claude et Codex continuent de la lire dans leur dossier de compétences.
- Grok, Mistral, GPT et le modèle local reçoivent ce même texte dans leur consigne, avec les règles de voix que Claude reçoit déjà.
- Les outils et la garde du Core restent ceux d'aujourd'hui.
- Codex et les autres agents en ligne de commande gardent leur branchement actuel.

## Hors de ce dessin

- Pas de nouveau routeur, pas de nouvelle mémoire, pas de changement d'outils.
- Pas de redémarrage du Core dans ce chantier, sauf demande.
