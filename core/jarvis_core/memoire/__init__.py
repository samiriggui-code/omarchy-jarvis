"""La mémoire unique et hiérarchique de Jarvis (chantier « Jarvis structuré », étape 8b, décision E12).

Une seule porte (`memoire()`), quatre portées (foyer ⊃ personne, projet, conversation), quatre opérations (retenir,
rappeler, chercher, oublier), posées sur les stockages qui existent déjà et sans en changer le format :
`modele.py` (portée, souvenir), `adaptateurs.py` (un par stockage), `aiguillage.py` (la classe `Memoire`), `migration.py` (la
fusion physique future, en un seul fichier SQLite : écrite et testée, jamais lancée sans samir).

La base de connaissances (vos documents) n'est pas ici : c'est GsKnora, branché comme serveur MCP extérieur
(`connexions/mcp`, exemple commenté dans `gsknora.exemple.toml`).
"""

from jarvis_core.memoire.aiguillage import Memoire, memoire
from jarvis_core.memoire.modele import FOYER, NIVEAUX, Portee, Souvenir

__all__ = ["FOYER", "NIVEAUX", "Memoire", "Portee", "Souvenir", "memoire"]
