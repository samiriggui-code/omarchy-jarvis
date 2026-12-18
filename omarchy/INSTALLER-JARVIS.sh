#!/bin/bash
# Sur la clé, à côté de jarvis-backup-*.tar.gz. Après une installation NEUVE d'Omarchy :
#   bash /run/media/$USER/<clé>/INSTALLER-JARVIS.sh
# Récupère Jarvis depuis la sauvegarde (hors ligne) puis lance le paramétrage complet.
set -euo pipefail
HERE=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd -P)
BACKUP=$(ls -t "$HERE"/jarvis-backup-*.tar.gz 2>/dev/null | head -1 || true)
[[ -n $BACKUP ]] || { echo "Aucune sauvegarde jarvis-backup-*.tar.gz à côté de ce script ($HERE)." >&2; exit 1; }
REPO=$HOME/Projects/jarvis-os-linux
echo "Sauvegarde : $BACKUP"
if [[ ! -d $REPO/.git ]]; then
  tmp=$(mktemp -d)
  tar -xzf "$BACKUP" -C "$tmp" ./jarvis-os-linux.bundle
  mkdir -p "$HOME/Projects"
  # sauvegarde-cle = la branche en cours + le travail non commité au moment de la sauvegarde
  br=omarchy; git ls-remote --heads "$tmp/jarvis-os-linux.bundle" sauvegarde-cle | grep -q . && br=sauvegarde-cle
  git clone -b "$br" "$tmp/jarvis-os-linux.bundle" "$REPO"
  rm -rf "$tmp"
fi
exec bash "$REPO/omarchy/bootstrap.sh" "$BACKUP"
