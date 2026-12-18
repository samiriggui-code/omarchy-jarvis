"""Passerelle des sessions Claude (via le satellite du salon) → Core.

Le satellite (`~/Projects/satellite-salon`) expose un serveur MCP aux sessions Claude de samir (portable,
téléphone, cloud) et relaie ici quatre gestes sûrs, sur `/v1/gateway/*` (contrat §4 du projet) :

  POST /v1/gateway/dire      {texte}              → Jarvis le dit à voix haute
  POST /v1/gateway/notifier  {titre, message}     → notification sur le HUD
  GET  /v1/gateway/etat                           → état de Jarvis et des projets de l'orchestrateur
  POST /v1/gateway/consigne  {consigne, projet?}  → proposée à samir, JAMAIS exécutée d'office

Une consigne n'est qu'une proposition : elle est annoncée, notée dans `data/gateway/consignes.jsonl`, et
rien ne se fait tant que samir ne l'a pas reprise lui-même de vive voix (les outils sensibles restent
derrière `owner_gate`). La passerelle relaie, elle ne contourne jamais : après un de ses gestes, les actions
critiques (`socle/securite/critique.py`) sont refusées « impossible à distance » jusqu'à la prochaine phrase dite sur place.

Jeton obligatoire (`JARVIS_SALON_TOKEN`), même en local, et en-tête `X-Jarvis-Client` (nom du client
côté satellite). Chaque client a une limite d'appels par minute.
"""
from __future__ import annotations

import json
import logging
import re
import time
from collections import defaultdict, deque
from datetime import datetime
from pathlib import Path
from typing import Any, Awaitable, Callable

logger = logging.getLogger("jarvis.salon_gateway")

ROUTES = {
    "/v1/gateway/dire": "POST",
    "/v1/gateway/notifier": "POST",
    "/v1/gateway/etat": "GET",
    "/v1/gateway/consigne": "POST",
}

MAX_TEXTE = 400
MAX_TITRE = 80
MAX_MESSAGE = 500
MAX_CONSIGNE = 2000
PAR_MINUTE = 6                     # gestes visibles (voix, notif, consigne) par client et par minute

Speak = Callable[[str], Awaitable[None]]
Notify = Callable[[str, str], Awaitable[None]]

_appels: dict[str, deque[float]] = defaultdict(deque)


def _dossier() -> Path:
    from jarvis_core.db.config import default_data_dir

    return default_data_dir() / "gateway"


def client_valide(nom: str) -> str | None:
    nom = (nom or "").strip()
    return nom if re.fullmatch(r"[\w .@-]{1,40}", nom) else None


def _limite(client: str, now: float | None = None) -> bool:
    """Vrai si le client dépasse sa limite (et l'appel n'est pas compté)."""
    now = time.monotonic() if now is None else now
    q = _appels[client]
    while q and now - q[0] > 60:
        q.popleft()
    if len(q) >= PAR_MINUTE:
        return True
    q.append(now)
    return False


def _champ(data: dict[str, Any], cle: str, maxi: int, *, requis: bool = True) -> str | None:
    v = data.get(cle)
    if v is None and not requis:
        return ""
    if not isinstance(v, str) or not v.strip() or len(v) > maxi:
        return None
    return " ".join(v.split())


def etat_projets() -> list[dict[str, Any]]:
    """Projets menés par l'orchestrateur : avancement des lots, sans le journal."""
    from jarvis_core.modules.dev.sessions import orchestrateur_tools as O
    from jarvis_core.modules.dev.sessions import studio_tools as studio

    projets = []
    for coord in sorted(studio.PROJECTS.glob("*/.agents/coordination/etat.json")):
        eq = O._equipe(coord.parents[2].name)
        if eq is None:
            continue
        e = O._etat(eq)
        lots = e["lots"]
        projets.append({
            "projet": e["projet"],
            "agents_au_travail": e["agents_au_travail"],
            "lots_integres": sum(l["etat"] == "intégré" for l in lots),
            "lots_total": len(lots),
            "lots": [{k: l[k] for k in ("role", "id", "titre", "etat")} for l in lots],
        })
    return projets


def consignes_en_attente(limite: int = 20) -> list[dict[str, Any]]:
    try:
        lignes = (_dossier() / "consignes.jsonl").read_text(encoding="utf-8").splitlines()
    except OSError:
        return []
    return [json.loads(l) for l in lignes[-limite:] if l.strip()]


def _cle_consigne(c: dict[str, Any]) -> str:
    return f"{c.get('quand', '')}|{c.get('client', '')}"


def consignes_a_traiter(limite: int = 10) -> list[dict[str, Any]]:
    """Les consignes proposées par les sessions Claude que samir n'a encore ni acceptées ni écartées (§5.9)."""
    try:
        faites = {l.strip() for l in (_dossier() / "consignes-traitees.txt").read_text(encoding="utf-8").splitlines()}
    except OSError:
        faites = set()
    return [c for c in consignes_en_attente(50) if _cle_consigne(c) not in faites][-limite:]


def marquer_traitee(c: dict[str, Any]) -> None:
    d = _dossier()
    d.mkdir(parents=True, exist_ok=True)
    with (d / "consignes-traitees.txt").open("a", encoding="utf-8") as f:
        f.write(_cle_consigne(c) + "\n")


async def traiter(methode: str, chemin: str, client: str, data: dict[str, Any], *,
                  speak: Speak, notify: Notify) -> tuple[int, dict[str, Any]]:
    """Une requête de la passerelle, déjà authentifiée par jeton. → (code HTTP, corps)."""
    attendu = ROUTES.get(chemin)
    if attendu is None:
        return 404, {"ok": False, "error": "not found"}
    if methode != attendu:
        return 405, {"ok": False, "error": f"{attendu} requis"}
    nom = client_valide(client)
    if nom is None:
        return 400, {"ok": False, "error": "en-tête X-Jarvis-Client manquant ou invalide"}

    if chemin == "/v1/gateway/etat":
        try:
            projets = etat_projets()
        except Exception:  # noqa: BLE001
            logger.warning("passerelle · état des projets illisible", exc_info=True)
            projets = []
        return 200, {"ok": True, "etat": {"core": "jarvis", "heure": datetime.now().isoformat(timespec="seconds"),
                                          "projets": projets, "consignes_en_attente": len(consignes_en_attente())}}

    if _limite(nom):
        return 429, {"ok": False, "error": "trop d'appels, réessaie dans une minute"}

    # Un geste distant (voix, notification, consigne) : jusqu'à la prochaine phrase dite ou tapée sur place, aucune
    # action critique n'est possible (socle/securite/critique.py, « impossible à distance »).
    # Garde unique (étape 6B) par la chaîne des canaux (8c) : origine APPAREIL à l'entrée, distance signalée.
    from jarvis_core import canaux

    canaux.entrer(canaux.adaptateurs.passerelle(nom))

    if chemin == "/v1/gateway/dire":
        texte = _champ(data, "texte", MAX_TEXTE)
        if texte is None:
            return 422, {"ok": False, "error": f"texte requis (1 à {MAX_TEXTE} caractères)"}
        logger.info("passerelle · %s fait dire : %s", nom, texte[:80])
        await speak(texte)
        return 200, {"ok": True}

    if chemin == "/v1/gateway/notifier":
        titre, message = _champ(data, "titre", MAX_TITRE), _champ(data, "message", MAX_MESSAGE)
        if titre is None or message is None:
            return 422, {"ok": False, "error": f"titre (≤ {MAX_TITRE}) et message (≤ {MAX_MESSAGE}) requis"}
        await notify(f"{titre} — {message}", "info")
        return 200, {"ok": True}

    # /v1/gateway/consigne : proposée à samir, jamais exécutée ici.
    consigne = _champ(data, "consigne", MAX_CONSIGNE)
    projet = _champ(data, "projet", 60, requis=False)
    if consigne is None or projet is None:
        return 422, {"ok": False, "error": f"consigne requise (≤ {MAX_CONSIGNE}), projet optionnel (≤ 60)"}
    entree = {"quand": datetime.now().isoformat(timespec="seconds"), "client": nom, "projet": projet,
              "consigne": consigne}
    d = _dossier()
    d.mkdir(parents=True, exist_ok=True)
    with (d / "consignes.jsonl").open("a", encoding="utf-8") as f:
        f.write(json.dumps(entree, ensure_ascii=False) + "\n")
    pour = f" pour {projet}" if projet else ""
    await notify(f"Consigne de {nom}{pour} : {consigne[:300]}", "warning")
    await speak(f"Une session Claude, {nom}, me propose une consigne{pour}. Je ne fais rien sans ton accord : "
                "elle est sur l'écran.")
    return 200, {"ok": True, "recu": True, "accord_requis": True}


def reset() -> None:
    """Remise à zéro (tests)."""
    _appels.clear()
