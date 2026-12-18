"""Les surfaces : ce que le Core expose vers l'extérieur (chantier « Jarvis structuré », étape 10).

Chaque fichier est un point d'entrée, toujours sur 127.0.0.1, rangé ici tel quel (déplacements, aucune logique
changée) :

  bridge.py         le pont de l'orbe (prise Unix) et son WebSocket 8767 pour l'interface (JARVIS_UI_WS_PORT)
  uiproxy.py        le relais HTTP du même port 8767 (caméra, captures, diagrammes, médias, Plex, météo…)
  uifeed.py         ce que le HUD affiche en continu (système toutes les 2 s, maison, voix, crédits), par le pont
  reglages_http.py  la page Paramètres et le cockpit Maison du bureau (8772, jeton de session)
  mcp_acces.py      le serveur MCP de Jarvis (8771) pour les sessions Claude et les cerveaux en ligne de commande
  ws/               la table des routes WebSocket et le traitement d'un message de chat (repris par DesktopCore)

Restent ailleurs, parce qu'ils portent aussi leur logique : les artefacts (`artifacts/server.py`, 8769, avec leur
génération et leur stockage) et les portes des satellites (`modules/satellites/` : tablette, téléphone, Pi du salon).
Ce paquet n'importe rien à son chargement : chaque surface est chargée par celui qui la démarre.
"""
