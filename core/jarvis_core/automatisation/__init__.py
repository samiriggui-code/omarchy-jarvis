"""automatisation/ (chantier « Jarvis structuré », étape 8B) : une seule façon de décrire ce que Jarvis fait seul.

declencheurs.py   la chaîne du déclencheur : cron:, interval:, date:, evenement: ; prochaines échéances
modele.py         Automatisation = déclencheur + action (phrase à Jarvis ou à un expert, ou outil du registre)
                  + destination (voix, notification, écran, aucune) ; fichier JSON hors du dépôt, historique
execution.py      la garde (origine PLANIFIE), l'action, le rendu à la destination
planificateur.py  APScheduler dans le Core, COUPÉ par défaut (JARVIS_AUTOMATISATIONS)
sources.py        l'interface unique : automatisations, routines, rappels et minuteurs vus dans le même modèle
outils.py         l'outil `automatisations` (module communication/automatisations, coupé avec le réglage)
"""
