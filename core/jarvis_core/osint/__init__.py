"""Le monde extérieur, en données publiques (OSIRIS, phase 3 ; branché au cerveau par `brain/monde_tools.py`).

Quatre sources sans clé, reprises de l'audit d'OSIRIS (simplifaisoul/osiris, MIT) mais réécrites ici :
séismes (USGS), catastrophes (GDACS), feux (NASA FIRMS), avions (adsb.lol).

Règles (docs : /mnt/project-files/jarvis-osiris-vision/OSIRIS_INTEGRATION.md) :
- un seul client réseau (`reseau.py`) : HTTPS, liste blanche d'hôtes, User-Agent honnête, aucun en-tête falsifié ;
- chaque réponse dit sa source et l'heure de sa donnée (`maj`) ; si la source ne répond pas, on le dit
  (`erreur`, `perime`) au lieu d'inventer ;
- aucune donnée privée ne part : ni la position de la maison au-delà de la question, ni géolocalisation par IP.

    from jarvis_core import osint
    osint.seismes(min_magnitude=4.5)
    osint.avions(49.01, 2.55, rayon_km=20)
"""
from __future__ import annotations

from . import lieux
from .sources.avions import avions
from .sources.catastrophes import catastrophes
from .sources.incendies import incendies
from .sources.seismes import seismes

__all__ = ["lieux", "avions", "catastrophes", "incendies", "seismes"]
