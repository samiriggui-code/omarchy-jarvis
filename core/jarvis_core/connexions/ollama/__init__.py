"""Connexion Ollama (le serveur local de modèles, réglage `connaissances.ollama_url`) : les vecteurs de la base de
connaissances (`client.py`). Le client seul, sans métier : le choix des modèles et le secours sont dans
`memoire/connaissances/vecteurs.py`.

`details()` (page Paramètres, rubrique Connexions) : les modèles installés et leur taille, et si le modèle principal et
celui de secours sont là ; une seule lecture locale (`/api/tags`, 1,5 s au plus), jamais un calcul.
"""

from __future__ import annotations

from typing import Any


def details() -> dict[str, Any]:
    from jarvis_core.connexions.ollama import client
    from jarvis_core.socle.config import config

    url = str(config.get("connaissances.ollama_url") or "")
    voulus = {
        "principal": str(config.get("connaissances.modele") or ""),
        "secours": str(config.get("connaissances.secours") or ""),
    }
    try:
        installes = client.installes(url, delai=1.5)
    except client.OllamaIndisponible as exc:
        return {"joignable": False, "raison": str(exc), "lignes": [f"injoignable à {url} : {exc}"]}
    noms = {n for n, _ in installes}
    lignes = [f"{n} · {t / 1e9:.1f} Go".replace(".", ",") for n, t in installes]
    lignes += [f"{role} ({m}) : {'installé' if m in noms else 'ABSENT'}" for role, m in voulus.items() if m]
    return {
        "joignable": True,
        "adresse": url,
        "modeles": [{"nom": n, "taille": t} for n, t in installes],
        "principal_present": voulus["principal"] in noms,
        "secours_present": voulus["secours"] in noms,
        "lignes": lignes,
    }
