# Provenance

- Source : https://github.com/bradautomates/claude-video (licence MIT, voir `LICENSE`), dossier `skills/watch/`
- Commit audité : `03ceb42f7fa2c4439aca01752118044baabffb8f` (25/09/2026), skill v0.3.2
- Fork consulté pour la transcription locale : https://github.com/mathiaschu/watch (`14c780e`). Non repris : l'amont a
  depuis sa propre transcription locale (WhisperX), et le fork ajoute justement `--cookies-from-browser`.
- Installé à la main dans `~/.local/share/jarvis/skills/watch/` (lien `~/.claude/skills/watch`), PAS par le
  marketplace de plugins : il installerait la dernière version, non relue.

## Audit (19/10/2026)

- Réseau : yt-dlp (métadonnées, une piste de sous-titres, la vidéo) ; `gemini.py` (Google) et `whisper.py` (Groq,
  OpenAI) envoient la vidéo ou l'audio dehors : coupés (voir plus bas). `setup.py` télécharge uv, PyTorch CPU et
  WhisperX 3.8.6 (versions épinglées) et les modèles Hugging Face, à l'installation seulement.
- Sous-processus : yt-dlp, ffmpeg/ffprobe, l'exécutable WhisperX, uv. Pas d'eval/exec, pas de shell.
- Le contenu des vidéos est traité comme donnée (consigne du SKILL.md, reprise dans la description de l'outil Jarvis).

## Différences avec l'original

- `scripts/config.py` : `load_gemini_key()` et `load_api_key()` ne rendent jamais de clé ; le moteur `gemini` et les
  backends `groq`/`openai` lèvent une erreur ; `auto` devient `whisperx`. Rien d'autre que la vidéo ne sort.
- `scripts/download.py` : `--cookies-from-browser` refusé (il ouvrirait toutes les sessions du navigateur).
- `scripts/setup.py` : `torchvision==0.23.0` pris sur l'index CPU de PyTorch avec torch 2.8.0 ; sans ça, la version
  PyPI casse transformers (`torchvision::nms does not exist`) et WhisperX ne démarre pas sous Linux.
- Retiré : `scripts/build-skill.sh` (outil de publication).
- `uv` n'est pas installé par `curl | sh` : l'installation WhisperX a été lancée avec `mise exec uv@latest -- python3
  scripts/setup.py --engine local --backend whisperx --detail balanced`.

## Côté Jarvis

L'outil `watch` (`core/jarvis_core/brain/watch_tools.py`) appelle `scripts/watch.py --engine local`, retire les clés
et réglages de cookies de l'environnement, exige yt-dlp `2026.08.19` (épinglé ; `JARVIS_WATCH_YTDLP` pour en
accepter une autre), rend au plus 24 images et la transcription, et supprime le dossier de travail
(`~/.cache/jarvis/watch/run-*`) après chaque analyse. Pour figer aussi le paquet : `IgnorePkg = yt-dlp` dans
`/etc/pacman.conf` (sudo).

## Mettre à jour

Recloner, relire le diff de `skills/watch/` depuis le commit ci-dessus, réappliquer les changements, recopier dans
`~/.local/share/jarvis/skills/watch/`, puis `python3 scripts/setup.py --check`.
