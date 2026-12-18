#!/bin/bash
# Home Assistant sur le poste Omarchy (ex-NUC) : Docker + conteneur
# jarvis-homeassistant, config versionnée de omarchy/homeassistant/.
# Idempotent — relançable. Demande le mot de passe sudo.
set -euo pipefail

REPO=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd -P)
SRC=$REPO/omarchy/homeassistant
DEST=/opt/jarvis/homeassistant

step() { printf '\n\033[1;36m==> %s\033[0m\n' "$*"; }

step "Docker"
pacman -Q docker-compose &>/dev/null || sudo pacman -S --needed --noconfirm docker-compose
sudo systemctl enable --now docker.service
id -nG "$USER" | grep -qw docker || sudo usermod -aG docker "$USER"

step "Configuration Home Assistant → $DEST"
sudo mkdir -p "$DEST/config/themes"
sudo cp "$SRC/compose.nuc.yaml" "$DEST/compose.yaml"
# Fichiers versionnés : écrasés à chaque passage. Le reste (.storage,
# intégrations, utilisateurs) appartient à HA et n'est jamais touché.
sudo cp "$SRC/configuration.yaml" "$DEST/config/configuration.yaml"
sudo cp -r "$SRC/packages" "$SRC/dashboards" "$DEST/config/"
# Carte réseau du foyer (adresses des appareils) : privée, hors du dépôt.
PRIV=$HOME/.config/jarvis/homeassistant/packages
[[ -d $PRIV ]] && sudo cp "$PRIV"/*.yaml "$DEST/config/packages/" 2>/dev/null || true
for f in automations.yaml scripts.yaml scenes.yaml; do
  [[ -f $DEST/config/$f ]] || echo "[]" | sudo tee "$DEST/config/$f" >/dev/null
done
# scripts/scenes sont des dictionnaires, pas des listes.
for f in scripts.yaml scenes.yaml; do
  [[ $(sudo cat "$DEST/config/$f") == "[]" ]] && echo "{}" | sudo tee "$DEST/config/$f" >/dev/null
done
true

step "Démarrage du conteneur"
(cd "$DEST" && sudo docker compose up -d)

step "Attente de Home Assistant (premier démarrage : 1 à 2 min)"
for _ in $(seq 1 60); do
  curl -s -o /dev/null --max-time 2 http://127.0.0.1:8123/ && break
  sleep 3
done
curl -s -o /dev/null --max-time 2 http://127.0.0.1:8123/ \
  && echo "Home Assistant prêt : http://127.0.0.1:8123" \
  || echo "Toujours en démarrage — suis : sudo docker logs -f jarvis-homeassistant"
