"""Client Ollama : la liste des modèles installés et les vecteurs (`POST /api/embed`, Ollama 0.3 et plus).

Rien que la bibliothèque standard ; l'adresse est passée par l'appelant (réglage `connaissances.ollama_url`).
Une panne (serveur arrêté, modèle absent, délai dépassé) lève `OllamaIndisponible` : l'appelant passe au secours.
"""

from __future__ import annotations

import json
import urllib.error
import urllib.request
from typing import Any

DELAI_S = 600.0  # Ollama sert une demande à la fois : partagé (un autre programme qui calcule), un lot attend son tour
DELAI_LISTE_S = 3.0


class OllamaIndisponible(RuntimeError):
    """Ollama ne répond pas, ou pas avec des vecteurs."""


def _appel(url: str, chemin: str, corps: dict[str, Any] | None, delai: float) -> Any:
    if not url.startswith(("http://", "https://")):
        raise OllamaIndisponible(f"adresse d'Ollama invalide : {url!r}")
    brut = None if corps is None else json.dumps(corps).encode()
    req = urllib.request.Request(
        url.rstrip("/") + chemin,
        data=brut,
        method="GET" if corps is None else "POST",
        headers={"Content-Type": "application/json", "User-Agent": "jarvis-connaissances"},
    )
    try:
        with urllib.request.urlopen(req, timeout=delai) as r:
            return json.loads(r.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="replace")[:200]
        raise OllamaIndisponible(f"Ollama : HTTP {exc.code} {detail}") from exc
    except (urllib.error.URLError, OSError, ValueError) as exc:
        raise OllamaIndisponible(f"Ollama injoignable : {getattr(exc, 'reason', exc)}") from exc


def installes(url: str, delai: float = DELAI_LISTE_S) -> list[tuple[str, int]]:
    """(modèle, taille en octets) de chaque modèle installé, sans le suffixe « :latest »."""
    d = _appel(url, "/api/tags", None, delai)
    out = []
    for m in d.get("models") or [] if isinstance(d, dict) else []:
        if isinstance(m, dict) and (nom := str(m.get("name") or m.get("model") or "")):
            out.append((nom.removesuffix(":latest"), int(m.get("size") or 0)))
    return out


def modeles(url: str) -> list[str]:
    """Les modèles installés (« bge-m3 », « embeddinggemma »…)."""
    return [n for n, _ in installes(url)]


def vecteurs(url: str, modele: str, textes: list[str], delai: float | None = None) -> list[list[float]]:
    """Un vecteur par texte, dans l'ordre. Lève OllamaIndisponible."""
    if not textes:
        return []
    d = _appel(url, "/api/embed", {"model": modele, "input": textes}, DELAI_S if delai is None else delai)
    v = d.get("embeddings") if isinstance(d, dict) else None
    if not isinstance(v, list) or len(v) != len(textes) or not all(isinstance(x, list) and x for x in v):
        raise OllamaIndisponible(f"Ollama : réponse sans vecteurs pour {modele}")
    return [[float(y) for y in x] for x in v]
