"""Les vecteurs des passages (porté d'Octop, `embed.py`) : une chaîne de secours, locale d'abord.

    principal  Ollama, modèle `connaissances.modele` (bge-m3)          local, 1024 dimensions, multilingue
    secours    Ollama, modèle `connaissances.secours` (embeddinggemma)  local, 768 dimensions
    mistral    `mistral-embed`, seulement si la clé MISTRAL_API_KEY est au trousseau (offre gratuite)
dans l'ordre du réglage `connaissances.ordre` (principal-secours-mistral par défaut) ; Ollama à `connaissances.ollama_url`.

Un passage garde le nom du modèle qui l'a calculé (« ollama:bge-m3 ») : une question est mise en vecteur par CE
modèle-là (deux modèles ne se comparent pas). Sans aucun modèle joignable, `Indisponible` : le document est quand même
rangé, cherchable par ses mots, et ses vecteurs viendront à la prochaine réindexation.
Les vecteurs sont normalisés (longueur 1) : la similarité cosinus est un simple produit scalaire.
"""

from __future__ import annotations

import logging
import time
from collections.abc import Callable

import numpy as np

logger = logging.getLogger("jarvis.connaissances")

OLLAMA, MISTRAL = "ollama", "mistral"
LOT = 16  # passages par appel à Ollama
DOCUMENT, REQUETE = "document", "requete"
# Les préfixes que le modèle attend (embeddinggemma est entraîné avec eux ; bge-m3 et mistral-embed n'en veulent pas).
PREFIXES = {
    "embeddinggemma": {DOCUMENT: "title: none | text: ", REQUETE: "task: search result | query: "},
}
_DISPO: dict[str, tuple[float, frozenset[str]]] = {}
DISPO_S = 30.0


class Indisponible(RuntimeError):
    """Aucun modèle de vecteurs joignable (ou pas celui demandé)."""


def _reglage(id_: str) -> str:
    """Un réglage du schéma (défaut compris) : `connaissances.ollama_url` (JARVIS_OLLAMA_URL), `connaissances.modele`
    (JARVIS_CONNAISSANCES_MODELE), `connaissances.secours` (JARVIS_CONNAISSANCES_SECOURS), `connaissances.ordre`
    (JARVIS_CONNAISSANCES_ORDRE)."""
    from jarvis_core.socle.config import config

    return str(config.get(id_) or "").strip()


def url_ollama() -> str:
    return _reglage("connaissances.ollama_url")


def roles() -> dict[str, str]:
    """principal, secours, mistral → le modèle (« ollama:bge-m3 »…)."""
    from jarvis_core.connexions.mistral import client as mistral

    return {
        "principal": f"{OLLAMA}:{_reglage('connaissances.modele')}",
        "secours": f"{OLLAMA}:{_reglage('connaissances.secours')}",
        "mistral": f"{MISTRAL}:{mistral.MODELE_VECTEURS}",
    }


def chaine() -> list[str]:
    """Les modèles, dans l'ordre du réglage `connaissances.ordre` (« principal-secours-mistral »…), sans doublon."""
    r = roles()
    ordre = _reglage("connaissances.ordre").split("-")
    return list(dict.fromkeys(r[x] for x in ordre if x in r and r[x].partition(":")[2]))


def disponibles(*, frais: bool = False) -> frozenset[str]:
    """Les modèles de la chaîne joignables maintenant (gardé DISPO_S secondes)."""
    from jarvis_core.connexions.ollama import client as ollama

    from .lecture import cle_mistral

    url = url_ollama()
    vu = _DISPO.get(url)
    if vu and not frais and time.monotonic() - vu[0] < DISPO_S:
        return vu[1]
    try:
        installes = set(ollama.modeles(url))
    except ollama.OllamaIndisponible as exc:
        logger.info("connaissances · %s", exc)
        installes = set()
    ok = {m for m in chaine() if m.startswith(f"{OLLAMA}:") and m.split(":", 1)[1] in installes}
    if cle_mistral():
        ok |= {m for m in chaine() if m.startswith(f"{MISTRAL}:")}
    _DISPO[url] = (time.monotonic(), frozenset(ok))
    return _DISPO[url][1]


def oublier() -> None:
    _DISPO.clear()


def _brut(modele: str, textes: list[str]) -> list[list[float]]:
    fournisseur, _, nom = modele.partition(":")
    if fournisseur == OLLAMA:
        from jarvis_core.connexions.ollama import client as ollama

        out: list[list[float]] = []
        for debut in range(0, len(textes), LOT):
            out += ollama.vecteurs(url_ollama(), nom, textes[debut : debut + LOT])
        return out
    if fournisseur == MISTRAL:
        from jarvis_core.connexions.mistral import client as mistral

        from .lecture import base_mistral, cle_mistral

        return mistral.vecteurs(cle_mistral(), textes, modele=nom, base=base_mistral())
    raise Indisponible(f"modèle de vecteurs inconnu « {modele} »")


def _normaliser(v: list[list[float]]) -> np.ndarray:
    m = np.asarray(v, dtype=np.float32)
    n = np.linalg.norm(m, axis=1, keepdims=True)
    return np.divide(m, n, out=np.zeros_like(m), where=n > 0)


def avec(modele: str, textes: list[str], genre: str = DOCUMENT) -> np.ndarray:
    """Les vecteurs de `textes` par CE modèle (normalisés, une ligne par texte). Lève Indisponible."""
    prefixe = PREFIXES.get(modele.partition(":")[2], {}).get(genre, "")
    try:
        return _normaliser(_brut(modele, [prefixe + t for t in textes]))
    except Indisponible:
        raise
    except Exception as exc:  # OllamaIndisponible, MistralIndisponible, réponse fausse
        raise Indisponible(f"{modele} : {exc}") from exc


def calculer(textes: list[str], *, progression: Callable[[int], None] | None = None) -> tuple[str, np.ndarray]:
    """(modèle, vecteurs) par le premier modèle de la chaîne qui répond. Lève Indisponible si aucun."""
    raisons: list[str] = []
    dispo = disponibles()
    for modele in chaine():
        if modele not in dispo:
            raisons.append(f"{modele} absent")
            continue
        try:
            morceaux: list[np.ndarray] = []
            for debut in range(0, len(textes), LOT * 4):
                morceaux.append(avec(modele, textes[debut : debut + LOT * 4]))
                if progression is not None:
                    progression(min(debut + LOT * 4, len(textes)))
            return modele, (np.vstack(morceaux) if morceaux else np.zeros((0, 0), np.float32))
        except Indisponible as exc:
            logger.warning("connaissances · %s ; modèle suivant", exc)
            raisons.append(str(exc))
            oublier()
            if modele.startswith(f"{OLLAMA}:") and "timed out" in str(exc):
                # Ollama est occupé (il sert une demande à la fois) : lui demander un AUTRE modèle le forcerait à
                # décharger celui-ci et ralentirait tout le monde ; on passe directement aux secours hors d'Ollama.
                dispo = frozenset(m for m in dispo if not m.startswith(f"{OLLAMA}:"))
    raise Indisponible("aucun modèle de vecteurs : " + " ; ".join(raisons))
