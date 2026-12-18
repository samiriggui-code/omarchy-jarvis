#!/bin/bash
# Après une installation NEUVE d'Omarchy : remet la personnalisation et déploie Jarvis.
#
#   1. Récupérer le dépôt (au choix) :
#        git clone https://github.com/samiriggui-code/omarchy-jarvis.git ~/Projects/jarvis-os-linux
#      ou, depuis la sauvegarde (marche hors ligne, même sans push) :
#        mkdir -p /tmp/jb && tar -xzf jarvis-backup-*.tar.gz -C /tmp/jb ./jarvis-os-linux.bundle
#        git clone -b omarchy /tmp/jb/jarvis-os-linux.bundle ~/Projects/jarvis-os-linux
#   2. ~/Projects/jarvis-os-linux/omarchy/bootstrap.sh [jarvis-backup-….tar.gz]
#
# Idempotent : relançable sans risque. Demande le mot de passe sudo (paquets,
# Docker, Home Assistant). Sans archive de sauvegarde, Jarvis s'installe mais
# sans clés (core/.env à remplir) ni appairages Home Assistant.
set -euo pipefail

BACKUP=${1:-}
REPO=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd -P)
DOT=$REPO/omarchy/dotfiles
PROJECTS=$HOME/Projects
FOYER=$HOME/.config/jarvis/foyer.json
foyer() { python3 -c "import json,sys;d=json.load(open(sys.argv[1]));print(d['proprietaire'].get(sys.argv[2],''))" "$FOYER" "$1" 2>/dev/null; }
step() { printf '\n\033[1;36m==> %s\033[0m\n' "$*"; }
[[ -z $BACKUP || -f $BACKUP ]] || { echo "Sauvegarde introuvable : $BACKUP" >&2; exit 1; }

step "Identité Git"
OWNER=$(foyer github)
if ! git config --global user.name >/dev/null && [[ -n $OWNER ]]; then git config --global user.name "$OWNER"; fi
mail=$(foyer email)
if ! git config --global user.email >/dev/null && [[ -n $mail ]]; then git config --global user.email "$mail"; fi

step "Paquets ajoutés à Omarchy"
pkgs=(gtk-layer-shell webkit2gtk-4.1 python-gobject portaudio playerctl docker docker-compose vlc vlc-plugins-all yt-dlp wtype cava cliphist gst-plugins-good gst-plugins-bad gst-libav socat)
need=(); for p in "${pkgs[@]}"; do pacman -Q "$p" &>/dev/null || need+=("$p"); done
((${#need[@]})) && sudo pacman -S --needed --noconfirm "${need[@]}"
for p in visual-studio-code-bin voxtype-bin; do pacman -Q "$p" &>/dev/null || yay -S --needed --noconfirm "$p"; done

step "Outils de développement (mise) : Claude Code, Codex, gh, Java, Node"
mise use --global claude@latest codex@latest gh@latest java@latest node@26

step "Restauration de la sauvegarde"
if [[ -n $BACKUP ]]; then
  WORK=$(mktemp -d); trap 'sudo rm -rf "$WORK"' EXIT
  tar -xzf "$BACKUP" -C "$WORK"
  # Fichiers personnels : .env, clé VPS, proches/personnages, diagrammes, notes, Archify.
  tar -xzf "$WORK/home.tar.gz" -C "$HOME"
  chmod 600 "$REPO/core/.env" 2>/dev/null || true
  if [[ -d $HOME/.ssh ]]; then
    chmod 700 "$HOME/.ssh"
    find "$HOME/.ssh" -type f ! -name '*.pub' ! -name 'known_hosts*' -exec chmod 600 {} +
  fi
  [[ -d $HOME/.local/share/keyrings ]] && chmod 700 "$HOME/.local/share/keyrings"
  find "$HOME/Projects" -maxdepth 3 -name '.env*' -type f -exec chmod 600 {} + 2>/dev/null || true
  # Home Assistant avec ses appairages, AVANT son premier démarrage.
  if [[ -f $WORK/homeassistant.tar.gz && ! -d /opt/jarvis/homeassistant/config/.storage ]]; then
    sudo mkdir -p /opt/jarvis && sudo tar -xzf "$WORK/homeassistant.tar.gz" -C /opt/jarvis
  fi
  # Coffre Obsidian : on le déclare pour qu'Obsidian (et Jarvis) le retrouvent.
  if [[ -f $WORK/obsidian-vault-path ]]; then
    vault=$(cat "$WORK/obsidian-vault-path")
    mkdir -p "$HOME/.config/obsidian"
    [[ -f $HOME/.config/obsidian/obsidian.json ]] || \
      printf '{"vaults":{"jarvis":{"path":"%s","ts":%s,"open":true}}}\n' "$vault" "$(date +%s000)" > "$HOME/.config/obsidian/obsidian.json"
  fi
  # Extensions VS Code.
  if [[ -f $WORK/vscode-extensions.txt ]] && command -v code >/dev/null; then
    while read -r ext; do code --install-extension "$ext" --force >/dev/null 2>&1 || true; done < "$WORK/vscode-extensions.txt"
  fi
  # Identité du propriétaire (foyer.json vient d'être restauré)
  OWNER=$(foyer github); mail=$(foyer email)
  [[ -n $OWNER ]] && { git config --global user.name >/dev/null || git config --global user.name "$OWNER"; }
  [[ -n $mail ]] && { git config --global user.email >/dev/null || git config --global user.email "$mail"; }
  echo "sauvegarde restaurée"
else
  echo "pas d'archive : étape sautée (core/.env sera créé vide)"
fi

step "Réglages Omarchy (clavier, fenêtres, veilleuse, raccourcis, barre)"
# ~/.config/hypr restauré de la sauvegarde = réglages les plus récents : on n'écrase pas avec les dotfiles du dépôt.
RESTORED=0; [[ -n ${WORK:-} ]] && tar -tzf "$WORK/home.tar.gz" .config/hypr/bindings.lua >/dev/null 2>&1 && RESTORED=1
(( RESTORED )) || for f in "$DOT"/hypr/*; do
  t=$HOME/.config/hypr/$(basename "$f")
  [[ -f $t ]] && ! cmp -s "$f" "$t" && cp "$t" "$t.avant-jarvis"
  cp "$f" "$t"
done
mkdir -p "$HOME/.config/omarchy"
(( RESTORED )) || cp "$DOT"/omarchy/shell.toml "$HOME/.config/omarchy/shell.toml"
# shell.json (barre) après les plugins, sinon Omarchy retire les widgets inconnus.

THEME=$(cat "$HOME/.local/state/omarchy/current/theme.name" 2>/dev/null || true)
if [[ -z $THEME ]]; then
  step "Fond d'écran : le trou noir (Event Horizon)"
  mkdir -p "$HOME/Pictures/Wallpapers/event-horizon"
  bg=$HOME/Pictures/Wallpapers/event-horizon/01-event-horizon.jpg
  cp "$REPO/omarchy/interface/public/backgrounds/black-hole.jpg" "$bg"
  omarchy-theme-bg-set "$bg" || true
fi

step "Plugins Omarchy tiers"
for url in https://github.com/pedroolivy/omarchy-flightline.git \
           https://github.com/28allday/omarchy-network-scan.git \
           https://github.com/alexmirkovic99-hue/omarchy-system-stats.git; do
  if compgen -G "$HOME/.config/omarchy/plugins/*$(basename "$url" .git | sed 's/^omarchy-//')*" >/dev/null; then
    continue   # déjà restauré depuis la sauvegarde
  fi
  omarchy plugin add "$url" --enable --yes || echo "⚠ plugin non installé : $url"
done

step "Compétence Archify pour Claude Code"
if [[ -d $HOME/.agents/skills/archify ]]; then
  mkdir -p "$HOME/.claude/skills"
  ln -sfn ../../.agents/skills/archify "$HOME/.claude/skills/archify"
fi

step "Home Assistant (Docker)"
"$REPO/omarchy/homeassistant.sh"

step "Jarvis : Core, voix, plugin orbe, service"
"$REPO/omarchy/install.sh"

step "Pack vocal (réponses préenregistrées) depuis l'historique ElevenLabs — sans repayer"
if [[ ! -f $REPO/core/data/voice/cache/jarvis3/manifest.json ]]; then
  (cd "$REPO/core" && set -a && . ./.env && set +a && .venv/bin/python scripts/restore_voice_cache_from_history.py --voice-name jarvis3) \
    || echo "⚠ pack vocal non reconstruit (Jarvis synthétisera à la demande)"
fi

step "Modules Python de Jarvis : versions exactes de la machine d'origine"
"$REPO/core/.venv/bin/pip" install -q --no-deps -r "$REPO/omarchy/requirements.lock.txt" || echo "⚠ verrou pip partiellement appliqué"
systemctl --user restart jarvis-core

step "Dictée vocale Voxtype (Whisper, push-to-talk) "
if command -v voxtype >/dev/null; then
  [[ -f $HOME/.config/voxtype/config.toml ]] || { mkdir -p "$HOME/.config/voxtype"; cp "${OMARCHY_PATH:-$HOME/.local/share/omarchy}/default/voxtype/config.toml" "$HOME/.config/voxtype/"; }
  ls "$HOME"/.local/share/voxtype/models/* &>/dev/null || voxtype setup --download --no-post-install || true
  voxtype setup systemd || true
  systemctl --user enable --now voxtype.service || true
fi

step "Raccourci d'interface (F12 / Super+Maj+J → jarvis-ui)"
mkdir -p "$HOME/.local/bin" && ln -sfn "$REPO/omarchy/bin/jarvis-ui" "$HOME/.local/bin/jarvis-ui"

step "Artefacts (jarvis artifact …, serveur local 127.0.0.1:8769)"
install -m 644 "$REPO/omarchy/systemd/jarvis-temp-log.service" "$REPO/omarchy/systemd/jarvis-temp-log.timer" "$HOME/.config/systemd/user/" 2>/dev/null \
  && systemctl --user enable --now jarvis-temp-log.timer || true      # température du processeur dans le journal, chaque minute
for b in jarvis jarvis-artifact jarvis-audio jarvis-voix-bilan; do ln -sfn "$REPO/omarchy/bin/$b" "$HOME/.local/bin/$b"; done
mkdir -p "$HOME/.config/systemd/user"
install -m 644 "$REPO/omarchy/systemd/jarvis-artifacts.service" "$HOME/.config/systemd/user/jarvis-artifacts.service"
systemctl --user daemon-reload
systemctl --user enable --now jarvis-artifacts.service || true

step "Barre Omarchy et état de chaque plugin (comme sur la machine d'origine)"
[[ -n ${WORK:-} && -f $WORK/omarchy-plugins.json ]] || cp "$DOT"/omarchy/shell.json "$HOME/.config/omarchy/shell.json"
omarchy-shell -q shell rescanPlugins >/dev/null 2>&1 || true
if [[ -n ${WORK:-} && -f $WORK/omarchy-plugins.json ]]; then
  python3 - "$WORK/omarchy-plugins.json" <<'PY'
import json, subprocess, sys
for p in json.load(open(sys.argv[1])):
    if p.get("canDisable", True):
        subprocess.run(["omarchy", "plugin", "enable" if p["enabled"] else "disable", p["id"]], capture_output=True)
PY
fi
omarchy-restart-shell >/dev/null 2>&1 || true

step "Interface HOLO (compilée ; démarre cachée avec la session, s'ouvre au « Hey Jarvis »)"
(cd "$REPO/omarchy/interface" && npm ci --no-audit --no-fund && NODE_OPTIONS=--max-old-space-size=4096 npx next build)
install -m 644 "$REPO/omarchy/systemd/jarvis-interface.service" "$HOME/.config/systemd/user/jarvis-interface.service"
install -m 644 "$REPO/omarchy/systemd/jarvis-clean-recording.service" "$HOME/.config/systemd/user/jarvis-clean-recording.service"
install -m 644 "$REPO/omarchy/systemd/jarvis-whatsapp.service" "$HOME/.config/systemd/user/jarvis-whatsapp.service"
systemctl --user daemon-reload
systemctl --user enable jarvis-interface jarvis-clean-recording   # son des enregistrements nettoyé automatiquement
systemctl --user enable jarvis-whatsapp     # WhatsApp Web permanent : profil dédié (restauré avec ~/.local/share/jarvis), fenêtre cachée
# Le lanceur « WhatsApp » du menu ouvre / cache cette fenêtre-là (une seule session), pas un second profil du navigateur
cat > "$HOME/.local/share/applications/WhatsApp.desktop" <<DESK
[Desktop Entry]
Version=1.0
Name=WhatsApp
Comment=WhatsApp Web permanent (jarvis-whatsapp)
Exec=$HOME/Projects/jarvis-os-linux/omarchy/bin/jarvis-whatsapp toggle
Terminal=false
Type=Application
Icon=whatsapp
StartupNotify=true
DESK

step "Réglages Jarvis sur Omarchy (remis automatiquement après chaque mise à jour d'Omarchy)"
mkdir -p "$HOME/.config/omarchy/hooks/post-update.d"
printf '#!/bin/bash\n# Après chaque mise à jour d'"'"'Omarchy : on remet les réglages de Jarvis (icône de la barre, F12, plugins, AZERTY, verrouillage…).\nexec "$HOME/Projects/jarvis-os-linux/omarchy/bin/jarvis-restore-omarchy"\n' > "$HOME/.config/omarchy/hooks/post-update.d/jarvis.hook"
chmod +x "$HOME/.config/omarchy/hooks/post-update.d/jarvis.hook" "$REPO/omarchy/bin/jarvis-restore-omarchy"
"$REPO/omarchy/bin/jarvis-restore-omarchy" --no-reload || true

step "Mémoire persistante (index SQLite FTS5 de brain/memoire_index.py : aucune installation, aucun modèle)"
mkdir -p "$HOME/.local/share/jarvis/conversations"

step "Recherche web de Mission Dev (ScrapeGraphAI isolé, télémétrie coupée)"
SG="$HOME/.local/share/jarvis/sgai-venv"
[[ -x $SG/bin/python ]] || { python3.12 -m venv "$SG" 2>/dev/null || "$HOME/.local/share/mise/installs/python/3.12.15/bin/python3" -m venv "$SG"; "$SG/bin/pip" install -q "scrapegraphai==2.3.1" || echo "⚠ ScrapeGraphAI non installé"; }
printf '[DEFAULT]\nanonymous_id = desactive-par-jarvis\ntelemetry_enabled = false\n' > "$HOME/.scrapegraphai.conf"
TIKTOKEN_CACHE_DIR="$HOME/.local/share/jarvis/tiktoken" "$SG/bin/python" -c "import tiktoken; [tiktoken.get_encoding(e) for e in ('o200k_base','cl100k_base')]" || true

step "Micro : l'entrée de la carte mère, ou la caméra LG si elle est branchée"
cam=$(pactl list short sources | awk '/LGE_AN-VC500/ && !/monitor/ {print $2; exit}')
# Annulation d'écho (micro « sans écho ») : Jarvis entend « stop » pendant qu'il parle, enregistrements sans écho.
# Le module prend le micro choisi ; pas de gain logiciel au-dessus de 100 % (une voix saturée, l'écho ne s'annule plus).
mkdir -p "$HOME/.config/pipewire/pipewire.conf.d" "$HOME/.config/wireplumber/wireplumber.conf.d"
install -m 644 "$REPO/omarchy/dotfiles/pipewire/60-jarvis-echo-cancel.conf" "$HOME/.config/pipewire/pipewire.conf.d/"
install -m 644 "$REPO/omarchy/dotfiles/wireplumber/51-jarvis-micro.conf" "$HOME/.config/wireplumber/wireplumber.conf.d/"
if [[ -n $cam ]]; then
  sed -i "s|target.object = \"alsa_input[^\"]*\"|target.object = \"$cam\"|" "$HOME/.config/pipewire/pipewire.conf.d/60-jarvis-echo-cancel.conf"
  pactl set-source-volume "$cam" 100% || true
  echo "micro : $cam (caméra)"
else
  echo "micro : entrée de la carte mère"
fi
systemctl --user restart pipewire pipewire-pulse wireplumber || true
sleep 3
pactl set-default-sink jarvis_aec_sink || true
pactl set-default-source jarvis_aec_source || true

step "Projets GitHub dans ~/Projects"
mkdir -p "$PROJECTS"
# Vos propres dépôts : ajoutez ici les « git clone » de vos projets.
[[ -d $PROJECTS/genagents ]] || git clone -q https://github.com/joonspk-research/genagents.git "$PROJECTS/genagents" || true

if [[ -n ${THEME:-} && -d $HOME/.config/omarchy/themes/$THEME ]]; then
  step "Thème restauré : $THEME (et son fond d'écran)"
  bgname=$(basename "$(readlink "$HOME/.local/state/omarchy/current/background" 2>/dev/null)")
  omarchy-theme-set "$THEME" || true
  [[ -n $bgname && -f $HOME/.config/omarchy/themes/$THEME/backgrounds/$bgname ]] && \
    omarchy-theme-bg-set "$HOME/.config/omarchy/themes/$THEME/backgrounds/$bgname" || true
fi

step "Terminé — à faire à la main"
cat <<'EOF'
  1. claude           → vérifier la connexion (restaurée depuis la sauvegarde, sinon se connecter)
  2. gh auth login    → GitHub (projets, CI)
  3. Si pas d'archive : remplir core/.env (clés ElevenLabs, Home Assistant, Plex, iLO, VPS)
     puis : systemctl --user restart jarvis-core
  4. Se déconnecter / reconnecter une fois (groupe docker)
  5. Dire « Hey Jarvis »
     Interface HOLO à la demande : systemctl --user start jarvis-interface
     Démo enregistrée : python3 ~/Projects/jarvis-os-linux/omarchy/demo/showcase.py
EOF
