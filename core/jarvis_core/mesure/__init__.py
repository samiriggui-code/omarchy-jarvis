"""La mesure (feuille de route du moteur, étape 2) : ce que Jarvis a fait, en combien de temps, pour quel coût.

Couche du milieu (comme `memoire/` ou `automatisation/`) : elle lit les journaux que d'autres écrivent, sans jamais
les modifier ni les remplacer.

- `traces`   : les trois journaux d'un tour (fil, consommation, latence) reliés, et rangés dans une base de recherche ;
- `qualite`  : ce que chaque tour laisse voir de sa réussite, déduit de ce que Jarvis voit déjà ;
- `rapport`  : durée, coût et réussite par modèle, par outil et par origine (`jarvis mesures`).
"""
