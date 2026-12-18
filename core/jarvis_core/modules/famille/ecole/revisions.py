"""Les révisions de chaque enfant (14/10, étude mémoire §6, CDC §4.3) : ce qui est réussi, ce qui coince.

Chaque réponse cliquée dans un quiz (« ▸ Réponse (clic) … JUSTE / FAUX », envoyée par l'interface) est notée pour la
personne qui révise (`personas.active_speaker`), avec la leçon en cours. Rien ne quitte la maison : un fichier par
personne dans `~/.local/share/jarvis/revisions/<clé>.jsonl` (600), jamais dans le dépôt ni dans le palais.

Répétition espacée : `a_revoir(cle, sujet)` rend les questions ratées depuis 30 jours et pas réussies depuis ; le quiz
d'une leçon les repose en premier, et la leçon les rappelle à Jarvis (« reviens sur ce qui coince »).
"""
from __future__ import annotations

import json
import logging
import os
import re
import time
from pathlib import Path
from typing import Any

logger = logging.getLogger("jarvis.revisions")

ROOT = Path.home() / ".local/share/jarvis/revisions"
FENETRE_S = 30 * 86400
_en_cours: dict[str, str] = {"sujet": ""}          # la leçon du quiz affiché
_CLIC = re.compile(r"^▸ Réponse \(clic\) à la question \d+ « (?P<q>.+?) » : « (?P<r>.*?) » — (?P<v>JUSTE|FAUX)")


def _cle() -> str:
    from jarvis_core.modules.famille.personas import personas

    k = personas._state.get("speaker") if personas.active_speaker() else None
    return re.sub(r"[^a-z0-9_-]", "", str(k or "").lower()) or "inconnu"


def quiz_affiche(sujet: str) -> None:
    _en_cours["sujet"] = sujet or ""


def noter(cle: str, sujet: str, question: str, juste: bool) -> None:
    try:
        ROOT.mkdir(parents=True, exist_ok=True)
        f = ROOT / f"{cle}.jsonl"
        with f.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps({"t": time.time(), "sujet": sujet, "question": question[:300], "juste": juste},
                                ensure_ascii=False) + "\n")
        os.chmod(f, 0o600)
    except OSError as exc:
        logger.info("révisions : écriture impossible (%s)", type(exc).__name__)


def noter_clic(texte: str) -> bool:
    """Le message d'un clic de quiz → noté pour la personne qui révise. Vrai si c'en était un."""
    m = _CLIC.match(texte.strip())
    if not m:
        return False
    noter(_cle(), _en_cours["sujet"], m["q"], m["v"] == "JUSTE")
    return True


def _lignes(cle: str) -> list[dict[str, Any]]:
    try:
        return [json.loads(x) for x in (ROOT / f"{cle}.jsonl").read_text(encoding="utf-8").splitlines() if x.strip()]
    except (OSError, ValueError):
        return []


def a_revoir(cle: str, sujet: str = "") -> list[str]:
    """Questions ratées depuis 30 jours et pas réussies depuis (la plus récente issue compte), pour ce sujet."""
    limite = time.time() - FENETRE_S
    dernier: dict[str, bool] = {}
    for x in _lignes(cle):
        if x.get("t", 0) >= limite and (not sujet or x.get("sujet") == sujet):
            dernier[x["question"]] = bool(x.get("juste"))
    return [q for q, ok in dernier.items() if not ok]


def bilan(cle: str) -> dict[str, dict[str, int]]:
    """Par sujet : réponses justes et fausses des 30 derniers jours."""
    limite = time.time() - FENETRE_S
    out: dict[str, dict[str, int]] = {}
    for x in _lignes(cle):
        if x.get("t", 0) >= limite:
            s = out.setdefault(x.get("sujet") or "sans leçon", {"justes": 0, "fausses": 0})
            s["justes" if x.get("juste") else "fausses"] += 1
    return out


def courante() -> str:
    return _cle()


__all__ = ["a_revoir", "bilan", "courante", "noter", "noter_clic", "quiz_affiche"]
