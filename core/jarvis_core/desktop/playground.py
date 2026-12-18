"""Le playground de la page Paramètres : une requête à l'API Anthropic, payée à la clé, pour essayer un prompt.

Mêmes capacités que le playground de la Console (qui demande un compte connecté) : modèle, effort, consigne, cache des
prompts, outil conseiller (advisor). La clé ne sort jamais d'ici ; chaque appel entre dans le compteur du crédit.
"""
from __future__ import annotations

import json
import os
import time
from typing import Any
from urllib import error, request

MODELES = ("claude-opus-5-5", "claude-sonnet-5-5", "claude-haiku-5-5", "claude-fable-5-1")
EFFORTS = ("low", "medium", "high", "xhigh", "max")
MAX_TOKENS = 16_000
BETA_CONSEILLER = "advisor-tool-2026-03-01"


def corps_requete(c: dict[str, Any]) -> tuple[dict[str, Any], dict[str, str]] | str:
    """Le corps et les en-têtes de la requête, ou la raison du refus."""
    modele, conseiller = str(c.get("modele") or ""), str(c.get("conseiller") or "")
    message = str(c.get("message") or "").strip()
    effort = str(c.get("effort") or "medium")
    if modele not in MODELES or (conseiller and conseiller not in MODELES):
        return "modèle inconnu"
    if effort not in EFFORTS:
        return "effort inconnu"
    if not message:
        return "message vide"
    try:
        max_tokens = max(1, min(MAX_TOKENS, int(c.get("max_tokens") or 4096)))
    except (TypeError, ValueError):
        return "max_tokens invalide"
    corps: dict[str, Any] = {"model": modele, "max_tokens": max_tokens, "output_config": {"effort": effort},
                             "messages": [{"role": "user", "content": message}]}
    if str(c.get("systeme") or "").strip():
        corps["system"] = str(c["systeme"])
    if c.get("cache"):
        corps["cache_control"] = {"type": "ephemeral"}
    entetes = {"content-type": "application/json", "anthropic-version": "2023-06-01"}
    if conseiller:
        corps["tools"] = [{"type": "advisor_20260301", "name": "advisor", "model": conseiller, "max_uses": 3}]
        entetes["anthropic-beta"] = BETA_CONSEILLER
    return corps, entetes


def executer(c: dict[str, Any]) -> tuple[int, dict[str, Any]]:
    from ..usage import _noter_api_direct, cout_tour

    pret = corps_requete(c)
    if isinstance(pret, str):
        return 400, {"erreur": pret}
    corps, entetes = pret
    cle = os.environ.get("ANTHROPIC_API_KEY", "").strip()
    if not cle:
        return 400, {"erreur": "clé d'API Anthropic absente"}
    req = request.Request("https://api.anthropic.com/v1/messages", data=json.dumps(corps).encode("utf-8"),
                          headers={**entetes, "x-api-key": cle}, method="POST")
    debut = time.monotonic()
    try:
        with request.urlopen(req, timeout=280) as r:
            d = json.load(r)
    except error.HTTPError as exc:
        try:
            detail = str((json.load(exc).get("error") or {}).get("message") or "")
        except ValueError:
            detail = ""
        return 200, {"erreur": f"HTTP {exc.code} : {detail[:300]}"}
    except OSError as exc:
        return 200, {"erreur": f"API injoignable ({type(exc).__name__})"}
    usage = d.get("usage") or {}
    cout = cout_tour(corps["model"], usage)
    _noter_api_direct(corps["model"], int(usage.get("input_tokens") or 0), int(usage.get("output_tokens") or 0), cout)
    return 200, {"texte": "".join(b.get("text", "") for b in d.get("content") or [] if b.get("type") == "text"),
                 "stop_reason": d.get("stop_reason"), "usage": usage, "cout_usd": cout,
                 "ms": round((time.monotonic() - debut) * 1000)}
