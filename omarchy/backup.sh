#!/bin/bash
# Sauvegarde AVANT réinstallation : tout ce que Git ne contient pas.
#
#   omarchy/backup.sh /chemin/vers/le/disque/de/stockage
#
# Produit jarvis-backup-AAAAMMJJ-HHMM.tar.gz (droits 600) contenant :
#   - core/.env                      clés et mots de passe (ElevenLabs, HA, Plex, iLO, VPS)
#   - ~/.ssh                         toutes les clés SSH (dont celle de Jarvis pour le VPS)
#   - trousseau GNOME                déchiffre les mots de passe et sessions de Chromium
#   - Codex, Hermes, mise, gitconfig connexions et réglages des outils
#   - applis web Omarchy             WhatsApp, Google Messages, Discord… (sessions dans Chromium)
#   - core/data/jarvis.db + tout .env ignoré par Git dans ~/Projects
#   - ~/.config/jarvis               proches et personnages
#   - ~/.local/share/jarvis          diagrammes Archify, captures de la présentation
#   - ~/.local/state/jarvis          appareils connus du réseau
#   - /opt/jarvis/homeassistant      Home Assistant AVEC ses appairages (Apple TV, TV, Freebox…)
#   - le coffre Obsidian
#   - ~/.agents/skills/archify       compétence Archify de Claude Code
#   - ~/.claude                      Claude Code : connexion, réglages, mémoire, compétences
#   - VS Code                        réglages, connexions (GitHub…), extensions
#   - Voxtype                        dictée vocale : config (Whisper, push-to-talk) + modèle
#   - ~/.local/bin, Git, Chrome      lanceurs d'outils, config Git, profil Chrome
#   - ~/.config/omarchy              plugins (tiers compris), barre, menus, hooks + état de chaque plugin
#   - Chromium                       profil (favoris, sessions, mots de passe enregistrés)
#   - ~/Videos, ~/Pictures           enregistrements (démos), images, fonds d'écran
#   - thème Omarchy actif            ~/.local/state/omarchy/current (Matrix + son fond), polices
#   - ~/.config/hypr et terminaux    Hyprland complet, alacritty/ghostty/kitty, btop, nvim, systemd --user…
#   - jarvis-os-linux.bundle         le dépôt complet, toutes branches (même non poussées) + branche
#                                    sauvegarde-cle = branche en cours AVEC le travail non commité
#
# ⚠ L'archive contient des secrets : garde-la sur ton disque, jamais en ligne.
set -euo pipefail

DEST=${1:?Usage : omarchy/backup.sh <dossier de destination>}
REPO=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd -P)
STAMP=$(date +%Y%m%d-%H%M)
WORK=$(mkdir -p "$HOME/.cache" && mktemp -d -p "$HOME/.cache" jarvis-backup.XXXXXX)   # /tmp (tmpfs) est trop petit
trap 'rm -rf "$WORK" 2>/dev/null || sudo rm -rf "$WORK"' EXIT
step() { printf '\n\033[1;36m==> %s\033[0m\n' "$*"; }
mkdir -p "$DEST"

step "Dépôt Jarvis (toutes branches)"
# Travail non commité compris : instantané de l'arbre de travail (fichiers suivis + nouveaux, hors .gitignore)
# dans la branche sauvegarde-cle du bundle, sans toucher à l'index ni à l'arbre de travail.
SNAP=refs/heads/sauvegarde-cle
idx=$(mktemp); cp "$(git -C "$REPO" rev-parse --git-path index)" "$idx"
GIT_INDEX_FILE=$idx git -C "$REPO" add -A
tree=$(GIT_INDEX_FILE=$idx git -C "$REPO" write-tree); rm -f "$idx"
commit=$(git -C "$REPO" commit-tree "$tree" -p HEAD -m "Sauvegarde clé $STAMP : $(git -C "$REPO" branch --show-current) + travail non commité")
git -C "$REPO" update-ref "$SNAP" "$commit"
git -C "$REPO" bundle create "$WORK/jarvis-os-linux.bundle" --all
git -C "$REPO" update-ref -d "$SNAP"   # la branche n'existe que dans le bundle

step "Fichiers personnels"
cd "$HOME"
files=(Projects/jarvis-os-linux/core/.env .config/jarvis .local/share/jarvis .agents/skills/archify .claude)
[[ -d .config/Code ]] && files+=(.config/Code)          # réglages + sessions (GitHub, Microsoft)
[[ -d .vscode ]] && files+=(.vscode)                    # extensions installées, telles quelles
for d in .config/git .config/google-chrome .config/voxtype .local/share/voxtype .local/bin .config/omarchy \
         .local/state/omarchy/current .local/share/fonts Pictures \
         .config/hypr .config/alacritty .config/ghostty .config/kitty .config/foot .config/btop .config/starship.toml \
         .config/systemd .config/pipewire .config/wireplumber .config/nvim .config/aether .config/cava .config/mpv \
         .config/tmux .config/gtk-3.0 .config/gtk-4.0 .config/autostart .config/menus .config/mimeapps.list \
         .config/user-dirs.dirs .config/chromium-flags.conf .config/gh .config/lazygit .config/obs-studio .config/xournalpp; do
  [[ -e $d ]] && files+=("$d")
done
[[ -d .config/chromium ]] && files+=(.config/chromium)
[[ -d Videos ]] && files+=(Videos)
code --list-extensions > "$WORK/vscode-extensions.txt" 2>/dev/null || true
omarchy plugin list --json > "$WORK/omarchy-plugins.json" 2>/dev/null || true   # état activé/désactivé de chaque plugin
for d in .ssh .local/share/keyrings .codex .hermes .config/mise .gitconfig .local/share/applications .config/obsidian \
         Projects/jarvis-os-linux/core/data/jarvis.db; do
  [[ -e $d ]] && files+=("$d")
done
# Tout fichier .env / secret ignoré par Git dans les projets.
for proj in Projects/*/; do
  while IFS= read -r f; do files+=("$proj$f"); done < <(git -C "$proj" ls-files --others --ignored --exclude-standard 2>/dev/null \
    | grep -vE "node_modules/|\.venv/|/\.next/|^\.next/|^out/|/out/" | grep -E "(^|/)\.env($|\.)|secrets?\.|\.pem$|wg-.*\.conf$" || true)
done
[[ -d .local/state/jarvis ]] && files+=(.local/state/jarvis)
vault=$(python3 -c "import json;v=json.load(open('$HOME/.config/obsidian/obsidian.json'))['vaults'];print(next(iter(v.values()))['path'])" 2>/dev/null || true)
if [[ -n $vault && -d $vault ]]; then files+=("${vault#"$HOME"/}"); echo "$vault" > "$WORK/obsidian-vault-path"; fi
tar -czf "$WORK/home.tar.gz" --warning=no-file-changed --ignore-failed-read --exclude='*.log' --exclude='.claude/cache' --exclude='.claude/shell-snapshots' \
  --exclude='.config/chromium/*/Cache' --exclude='.config/chromium/*/Code Cache' --exclude='.config/chromium/Singleton*' \
  --exclude='.config/Code/Cache*' --exclude='.config/Code/Code Cache' --exclude='.config/Code/GPUCache' \
  --exclude='.config/Code/CachedData' --exclude='.config/Code/logs' --exclude='.config/Code/code.lock' \
  --exclude='.local/share/jarvis/whatsapp-profile/*/Cache' --exclude='.local/share/jarvis/whatsapp-profile/*/Code Cache' \
  --exclude='.local/share/jarvis/whatsapp-profile/*/GPUCache' --exclude='.local/share/jarvis/whatsapp-profile/Singleton*' "${files[@]}" \
  || [[ $? -eq 1 ]]   # 1 = un fichier a changé pendant la copie (journal en cours) : sans gravité
printf '  %s\n' "${files[@]}"

step "Home Assistant (arrêt bref pour une copie cohérente)"
# REUSE_HA=<ancienne archive> : reprend sa copie de Home Assistant (pas de sudo).
if [[ -n ${REUSE_HA:-} ]]; then
  tar -xzf "$REUSE_HA" -C "$WORK" ./homeassistant.tar.gz && echo "copie de Home Assistant reprise de $REUSE_HA"
elif [[ -d /opt/jarvis/homeassistant ]] && docker info >/dev/null 2>&1; then
  # Groupe docker : pas besoin de sudo, la copie se fait en root dans l'image de Home Assistant.
  (cd /opt/jarvis/homeassistant && docker compose stop) || true
  docker run --rm --entrypoint sh -v /opt/jarvis:/src:ro -v "$WORK":/out ghcr.io/home-assistant/home-assistant:stable \
    -c "tar -czf /out/homeassistant.tar.gz -C /src homeassistant && chown $(id -u):$(id -g) /out/homeassistant.tar.gz"
  (cd /opt/jarvis/homeassistant && docker compose start) || true
elif [[ -d /opt/jarvis/homeassistant ]]; then
  (cd /opt/jarvis/homeassistant && sudo docker compose stop) || true
  sudo tar -czf "$WORK/homeassistant.tar.gz" -C /opt/jarvis homeassistant
  (cd /opt/jarvis/homeassistant && sudo docker compose start) || true
  sudo chown "$USER:" "$WORK/homeassistant.tar.gz"
else
  echo "pas de Home Assistant sur ce poste"
fi

step "Archive"
OUT="$DEST/jarvis-backup-$STAMP.tar.gz"
tar -czf "$OUT" -C "$WORK" .
chmod 600 "$OUT" 2>/dev/null || true   # sans effet sur une clé NTFS
ls -lh "$OUT"
# Lanceur à côté de l'archive : après l'installation neuve, une seule commande.
cp "$REPO/omarchy/INSTALLER-JARVIS.sh" "$DEST/INSTALLER-JARVIS.sh"
echo
echo "Après l'installation neuve d'Omarchy :  bash $DEST/INSTALLER-JARVIS.sh"
