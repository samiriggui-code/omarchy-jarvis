# Paquets Home Assistant versionnés.
# La carte réseau du foyer est privée : ~/.config/jarvis/homeassistant/packages/ (modèle : ../jarvis_reseau.example.yaml).

Versionnés ici (sans adresse ni secret), copiés tels quels dans /config/packages :
- `jarvis_ecran_salon.yaml` : l'écran Samsung du salon (affichage pro série DME) en MDC — alimentation, volume, source,
  muet. Script `../jarvis/mdc.py` → /config/jarvis/mdc.py ; son adresse dans /config/jarvis/mdc_host (privée).
- `jarvis_temps_ecran.yaml` : temps d'écran approximatif des tablettes, aujourd'hui (history_stats).
- `jarvis_lave_linge.yaml` : notification de fin de cycle du lave-linge.
- `jarvis_proliant.yaml` : serveur ProLiant (iLO 4) — alimentation, santé, températures, ventilateur ; identifiants dans secrets.yaml.
