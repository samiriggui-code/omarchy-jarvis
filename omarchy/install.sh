#!/bin/bash
# Installe JARVIS sur un poste Omarchy : Core (service utilisateur), plugin
# orbe dans la barre + orbe flottante, réveil vocal. Idempotent — relançable à volonté.
set -euo pipefail

REPO=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd -P)
CORE=$REPO/core
PLUGIN_ID=io.github.jarvis-os.jarvis
BINDINGS=$HOME/.config/hypr/bindings.lua

step() { printf '\n\033[1;36m==> %s\033[0m\n' "$*"; }

step "Paquets système"
need=()
for p in portaudio playerctl; do pacman -Q "$p" &>/dev/null || need+=("$p"); done
if ((${#need[@]})); then sudo pacman -S --needed --noconfirm "${need[@]}"; fi

step "Python 3.12 + environnement du Core"
(cd "$CORE" && mise use python@3.12 >/dev/null)
[[ -x $CORE/.venv/bin/python ]] || (cd "$CORE" && mise exec -- python -m venv .venv)
"$CORE/.venv/bin/pip" install -q --upgrade pip
grep -v '^openwakeword' "$CORE/requirements.txt" > "$CORE/.venv/requirements.omarchy.txt"
"$CORE/.venv/bin/pip" install -q -r "$CORE/.venv/requirements.omarchy.txt" -r "$REPO/omarchy/requirements.txt"
"$CORE/.venv/bin/pip" install -q --no-deps openwakeword
"$CORE/.venv/bin/python" -c "import openwakeword.utils as u; u.download_models(['hey_jarvis'])"

step "Configuration core/.env"
if [[ ! -f $CORE/.env ]]; then
  sed "s|\$HOME|$HOME|g" "$REPO/omarchy/env.example" > "$CORE/.env"
  chmod 600 "$CORE/.env"
  echo "core/.env créé — ajoute ELEVENLABS_API_KEY pour la voix."
else
  echo "core/.env existe déjà — inchangé."
fi

step "Plugin orbe Omarchy"
mkdir -p "$HOME/.config/omarchy/plugins"
ln -sfn "$REPO/omarchy/plugin" "$HOME/.config/omarchy/plugins/$PLUGIN_ID"
omarchy-shell -q shell rescanPlugins || true
sleep 1
omarchy plugin enable "$PLUGIN_ID" || true

step "Raccourcis Hyprland (anciennes versions : retirés, Jarvis = mot de réveil)"
if grep -q "JARVIS BEGIN" "$BINDINGS" 2>/dev/null; then
  sed -i '/-- JARVIS BEGIN/,/-- JARVIS END/d' "$BINDINGS"
  hyprctl reload >/dev/null || true
fi

step "Service utilisateur jarvis-core"
mkdir -p "$HOME/.config/systemd/user"
install -m 644 "$REPO/omarchy/systemd/jarvis-core.service" "$HOME/.config/systemd/user/jarvis-core.service"
systemctl --user daemon-reload
systemctl --user enable --now jarvis-core.service
systemctl --user restart jarvis-core.service

step "Le Core publié sur le réseau local (mDNS : jarvis-core.local, pour les satellites)"
if command -v avahi-publish >/dev/null; then
  install -m 644 "$REPO/omarchy/systemd/jarvis-mdns.service" "$HOME/.config/systemd/user/jarvis-mdns.service"
  systemctl --user daemon-reload
  systemctl --user enable --now jarvis-mdns.service
else
  echo "avahi absent : les satellites devront connaître l'adresse du Core (JARVIS_CORE_URL)"
fi

step "Interface HOLO (compilée ; démarre cachée avec la session, s'ouvre au « Hey Jarvis »)"
# Comme bootstrap.sh : sans elle, install.sh laissait Jarvis sans interface (analyse d'intégration du 13/10).
if command -v npm >/dev/null; then
  (cd "$REPO/omarchy/interface" && npm ci --no-audit --no-fund && NODE_OPTIONS=--max-old-space-size=4096 npx next build)
  install -m 644 "$REPO/omarchy/systemd/jarvis-interface.service" "$HOME/.config/systemd/user/jarvis-interface.service"
  systemctl --user daemon-reload
  systemctl --user enable jarvis-interface.service
else
  echo "npm absent : interface non installée (installez Node.js, puis relancez install.sh)"
fi

step "Terminé"
echo "Dites « Hey Jarvis » — l'orbe flottante apparaît en bas à droite."
echo "Logs : journalctl --user -u jarvis-core -f"
