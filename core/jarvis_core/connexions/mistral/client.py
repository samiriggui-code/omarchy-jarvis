"""Client Mistral : `POST /v1/embeddings` (mistral-embed) et `POST /v1/ocr` (mistral-ocr-latest).

La clé est passée par l'appelant (jamais lue ici, jamais journalisée). `base` remplace l'adresse publique (faux serveur
des tests). Une panne lève `MistralIndisponible`.
"""

from __future__ import annotations

import base64
import json
import mimetypes
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

BASE = "https://api.mistral.ai"
MODELE_VECTEURS = "mistral-embed"
MODELE_OCR = "mistral-ocr-latest"
LOT = 16  # textes par requête de vecteurs
DELAI_S = 60.0
DELAI_OCR_S = 180.0


class MistralIndisponible(RuntimeError):
    """Mistral refuse ou ne répond pas."""


def _poster(base: str, chemin: str, cle: str, corps: dict[str, Any], delai: float) -> Any:
    if not cle:
        raise MistralIndisponible("pas de clé MISTRAL_API_KEY")
    req = urllib.request.Request(
        base.rstrip("/") + chemin,
        data=json.dumps(corps).encode(),
        method="POST",
        headers={"Content-Type": "application/json", "Authorization": f"Bearer {cle}", "User-Agent": "jarvis"},
    )
    try:
        with urllib.request.urlopen(req, timeout=delai) as r:
            return json.loads(r.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        raise MistralIndisponible(f"Mistral : HTTP {exc.code}") from exc
    except (urllib.error.URLError, OSError, ValueError) as exc:
        raise MistralIndisponible(f"Mistral injoignable : {getattr(exc, 'reason', exc)}") from exc


def vecteurs(cle: str, textes: list[str], *, modele: str = MODELE_VECTEURS, base: str = BASE) -> list[list[float]]:
    """Un vecteur par texte, dans l'ordre (par lots de LOT, rangés par leur `index`)."""
    out: list[list[float]] = []
    for debut in range(0, len(textes), LOT):
        lot = textes[debut : debut + LOT]
        d = _poster(base, "/v1/embeddings", cle, {"model": modele, "input": lot}, DELAI_S)
        rangs: list[list[float] | None] = [None] * len(lot)
        for item in d.get("data") or [] if isinstance(d, dict) else []:
            i = item.get("index") if isinstance(item, dict) else None
            v = item.get("embedding") if isinstance(item, dict) else None
            if isinstance(i, int) and 0 <= i < len(lot) and isinstance(v, list) and v:
                rangs[i] = [float(x) for x in v]
        if any(r is None for r in rangs):
            raise MistralIndisponible("Mistral : réponse incomplète (vecteurs manquants)")
        out += [r for r in rangs if r is not None]
    return out


def ocr(cle: str, chemin: Path, *, base: str = BASE) -> list[str]:
    """Le texte de chaque page d'un PDF ou d'une image (markdown rendu par Mistral OCR), dans l'ordre des pages."""
    type_ = mimetypes.guess_type(chemin.name)[0] or "application/octet-stream"
    donnee = f"data:{type_};base64," + base64.b64encode(chemin.read_bytes()).decode()
    document = (
        {"type": "image_url", "image_url": donnee}
        if type_.startswith("image/")
        else {"type": "document_url", "document_url": donnee}
    )
    d = _poster(base, "/v1/ocr", cle, {"model": MODELE_OCR, "document": document}, DELAI_OCR_S)
    pages = d.get("pages") if isinstance(d, dict) else None
    if not isinstance(pages, list):
        raise MistralIndisponible("Mistral OCR : réponse sans pages")
    pages = sorted((p for p in pages if isinstance(p, dict)), key=lambda p: int(p.get("index") or 0))
    return [str(p.get("markdown") or "") for p in pages]
