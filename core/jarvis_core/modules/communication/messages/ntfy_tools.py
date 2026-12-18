"""Notifications sur le téléphone du propriétaire par ntfy (13/10, §5.2 et §5.9 du cahier des charges).

Le serveur ntfy auto-hébergé tourne sur le VPS depuis le 14/10 (sujet `jarvis`, fermé par défaut, Jarvis publie avec
un jeton en écriture seule). Tant que `JARVIS_NTFY_URL` n'est pas réglé, `disponible()` est faux, l'outil le dit, et
les missions retombent sur la notification du bureau.

Réglages (core/.env) :
  JARVIS_NTFY_URL     adresse complète du sujet, ex. https://ntfy.exemple/jarvis-samir
  JARVIS_NTFY_TOKEN   jeton d'accès du sujet (en-tête Authorization: Bearer), jamais affiché ni journalisé

Ce qui part est filtré par la garde mémoire (`memory_guard.sanitize` : jetons, mots de passe, clés retirés) et le
masquage du mode tournage (`privacy.scrub_text`) ; rien n'est envoyé si le texte filtré est vide.

Rappeler Jarvis (14/10) : le téléphone joint le Core par le réseau privé Headscale (`telephone.py`). Toucher une
notification ouvre la conversation avec Jarvis sur le téléphone ; une QUESTION porte trois boutons, « Oui », « Non »
(la page envoie aussitôt la réponse, qui vaut une phrase tapée par le propriétaire : accord compris, jamais une action
critique) et « Répondre » (la page s'ouvre pour écrire). Les boutons sont des liens (« view ») : ils marchent sur
iPhone, et seul un appareil autorisé du réseau privé peut ouvrir la page.

Une seule décision (2/11, `brain/accords.py`) : les boutons Oui / Non d'une question sont liés à la demande d'accord
ouverte (la plus récente, jamais une action critique) ; le premier canal qui répond tranche. Si la décision est prise
ailleurs (voix, WhatsApp, interface), une courte notification « réglé » ferme la question sur le téléphone.
"""
from __future__ import annotations

import json
import logging
import os
import time
from pathlib import Path
from typing import Any
from urllib import request

from claude_agent_sdk import tool

from jarvis_core.socle.util._proc import _child, _text

logger = logging.getLogger("jarvis.ntfy")
_DERNIERS: list[float] = []          # horodatages des derniers envois (limite de débit)
_ENVOYES: list[tuple[float, str, str]] = []   # (instant, titre, message) : ce que le téléphone a reçu, pour sa réponse
LIMITE_PAR_MINUTE = 6


# Les VOLETS (14/10) : un sujet ntfy par catégorie, donc un fil par catégorie dans l'appli du téléphone. Le sujet d'un
# volet est celui de JARVIS_NTFY_URL suivi de « -<volet> » (…/jarvis → …/jarvis-alertes). Sans volet : le sujet de base,
# celui des messages de Jarvis (questions, réponses, ce qu'il t'envoie). JARVIS_NTFY_VOLETS=0 remet tout dans un fil.
VOLETS = {
    "alertes": ("🚨 Alertes", ["rotating_light"]),      # ProDesk (température, disque, mémoire, services), sécurité
    "famille": ("👧 Famille", ["girl"]),                # tablettes des filles, école
    "maison": ("🏠 Maison", ["house"]),                 # réseau, Plex, satellites, appareils
    "projets": ("🛠 Projets", ["hammer_and_wrench"]),   # missions, améliorations, échéances, déploiements
}
# Source d'un évènement (brain/evenements.py) → volet.
VOLET_DE_SOURCE = {"prodesk": "alertes", "securite": "alertes", "tablettes": "famille", "reseau": "maison",
                   "plex": "maison", "satellite": "maison", "maison": "maison", "mission": "projets",
                   "missions": "projets", "ameliorations": "projets", "memoire": "projets", "projets": "projets"}


def url_volet(volet: str = "") -> str:
    base = os.environ.get("JARVIS_NTFY_URL", "").strip().rstrip("/")
    if not base or not volet or volet not in VOLETS or os.environ.get("JARVIS_NTFY_VOLETS", "1").strip() == "0":
        return base
    return f"{base}-{volet}"


def disponible() -> bool:
    return bool(os.environ.get("JARVIS_NTFY_URL", "").strip())


def _filtrer(texte: str) -> str:
    texte = str(texte or "")
    try:
        from jarvis_core.socle.securite.memory_guard import sanitize

        texte = sanitize(texte, source="ntfy")
    except Exception:  # noqa: BLE001
        pass
    try:
        from jarvis_core.socle.securite.privacy import scrub_text

        texte = scrub_text(texte) or texte
    except Exception:  # noqa: BLE001
        pass
    return texte.strip()


def _ascii_entete(valeur: str) -> str:
    """Hors ASCII, un en-tête est encodé en RFC 2047 (UTF-8), que ntfy décode : envoyé tel quel en latin-1, « é »
    arrivait illisible (ntfy lit de l'UTF-8)."""
    try:
        valeur.encode("ascii")
        return valeur
    except UnicodeEncodeError:
        import base64

        return "=?UTF-8?B?" + base64.b64encode(valeur.encode()).decode() + "?="


def recents(fenetre_s: float = 3600) -> list[tuple[float, str, str]]:
    """Les notifications envoyées depuis `fenetre_s` (5 au plus) : le contexte d'une réponse venue du téléphone."""
    return [e for e in _ENVOYES if time.time() - e[0] <= fenetre_s]


def boutons_question(demande: str = "") -> list[tuple[str, str]]:
    """« Oui », « Non », « Répondre » : la page de Jarvis sur le téléphone (vide si le téléphone n'est pas relié).
    `demande` : l'identifiant de la demande d'accord que les boutons tranchent (accords.py)."""
    try:
        from jarvis_core.modules.satellites.android.telephone import lien_page
    except Exception:  # noqa: BLE001
        return []
    page = lien_page()
    if not page:
        return []
    return [("Oui", lien_page("oui", demande=demande)), ("Non", lien_page("non", demande=demande)), ("Répondre", page)]


def _demande_ouverte(demande: str) -> str:
    """La demande d'accord à laquelle une question répond : celle donnée, sinon la plus récente encore ouverte (posée
    dans les 10 dernières minutes, jamais une action critique). Vide s'il n'y en a pas."""
    try:
        from jarvis_core.brain import accords

        if demande:
            d = accords.trouver(demande)
            return d.id if d is not None and d.ouverte() and not d.critique else ""
        d = accords.derniere_ouverte(depuis_s=600)
        return d.id if d is not None else ""
    except Exception:  # noqa: BLE001
        return ""


def _sur_decision(d: Any) -> None:
    """Une demande montrée sur le téléphone a été tranchée ailleurs : la question y est close."""
    if "ntfy" not in getattr(d, "canaux", []) or not disponible():
        return
    from jarvis_core.brain import accords

    import threading

    threading.Thread(target=envoyer, args=("Jarvis · réglé", f"« {d.quoi} » : {accords.phrase_decision(d)}."),
                     kwargs={"priorite": 2, "tags": ["white_check_mark"]}, daemon=True).start()


def envoyer(titre: str, message: str, *, priorite: int = 3, tags: list[str] | None = None, lien: str = "",
            image: str = "", boutons: list[tuple[str, str]] | None = None, question: bool = False,
            volet: str = "", delai: float = 10.0, demande: str = "") -> tuple[bool, str]:
    """(envoyé ?, raison). `image` : chemin d'un fichier local (joint) ou URL (attachée par ntfy). `boutons` :
    [(libellé, url)] ouverts sur le téléphone. `question` : boutons Oui / Non / Répondre qui rappellent Jarvis.
    Sans `lien`, toucher la notification ouvre Jarvis sur le téléphone. Ne lève jamais."""
    url = url_volet(volet)
    if not url:
        return False, "ntfy n'est pas encore en place (JARVIS_NTFY_URL absent)"
    titre, message = _filtrer(titre)[:120], _filtrer(message)[:3500]
    if not message:
        return False, "message vide après filtrage"
    maintenant = time.monotonic()
    _DERNIERS[:] = [t for t in _DERNIERS if maintenant - t < 60]
    if len(_DERNIERS) >= LIMITE_PAR_MINUTE:
        return False, f"limite atteinte ({LIMITE_PAR_MINUTE} notifications par minute)"
    entetes = {"Title": _ascii_entete(titre or "Jarvis"), "Priority": str(max(1, min(5, int(priorite))))}
    if volet in VOLETS and not tags:
        tags = VOLETS[volet][1]
    if tags:
        entetes["Tags"] = ",".join(t for t in tags if t)[:200]
    if not lien:
        try:
            from jarvis_core.modules.satellites.android.telephone import lien_page

            lien = lien_page()
        except Exception:  # noqa: BLE001
            lien = ""
    if lien:
        entetes["Click"] = lien
    demande_liee = _demande_ouverte(demande) if question else ""
    boutons = (boutons_question(demande_liee) if question else []) + list(boutons or [])
    if boutons:
        entetes["Actions"] = _ascii_entete("; ".join(f"view, {l.replace(',', ' ').replace(';', ' ')}, {u}"
                                                     for l, u in boutons[:3]))
    jeton = os.environ.get("JARVIS_NTFY_TOKEN", "").strip()
    if jeton:
        entetes["Authorization"] = f"Bearer {jeton}"
    corps, methode = message.encode(), "POST"
    if image and not image.startswith(("http://", "https://")):
        p = Path(image).expanduser()
        if not p.is_file():
            return False, "image introuvable"
        # Fichier joint : le corps est le fichier, le message passe en en-tête.
        corps, methode = p.read_bytes(), "PUT"
        entetes["Filename"] = p.name
        entetes["Message"] = _ascii_entete(message.replace("\n", " ")[:1000])
    elif image:
        entetes["Attach"] = image
    try:
        req = request.Request(url, data=corps, method=methode, headers=entetes)
        with request.urlopen(req, timeout=delai) as r:
            ok = 200 <= r.status < 300
            reponse = r.read(2000).decode(errors="replace")
    except Exception as exc:  # noqa: BLE001
        logger.info("ntfy : envoi impossible (%s)", type(exc).__name__)
        return False, f"envoi impossible ({type(exc).__name__})"
    if ok:
        _DERNIERS.append(maintenant)
        _ENVOYES[:] = [*_ENVOYES[-4:], (time.time(), titre, message[:400])]
        try:
            ident = json.loads(reponse).get("id", "")
        except ValueError:
            ident = ""
        logger.info("ntfy · envoyé · « %s »%s", titre[:60], f" · {ident}" if ident else "")
        if question and demande_liee:
            from jarvis_core.brain import accords

            accords.presenter(demande_liee, "ntfy")
        return True, "envoyé"
    return False, "le serveur ntfy a refusé"


@tool(
    "notifier",
    "Envoie une notification sur le TÉLÉPHONE du propriétaire (ntfy) : quand il n'est pas devant Jarvis, pour un "
    "résultat qui l'attend, une alerte, une liste (courses), un lien. Champs : titre, message, priorite (1 à 5, 3 par "
    "défaut ; 4-5 pour une alerte), tags (mots ou émojis ntfy), lien (ouvert au toucher), image (chemin d'un fichier "
    "ou URL), boutons ([{libelle, url}], 3 au plus), question (true quand tu attends sa réponse, un accord ou un "
    "choix : boutons Oui / Non / Répondre qui le ramènent vers toi sur son téléphone ; son « oui » vaut accord, "
    "jamais pour une action critique). Toucher la notification ouvre Jarvis sur son téléphone. "
    "volet (le fil où elle arrive sur son téléphone : alertes, famille, maison, projets ; sans volet = tes messages). "
    "Jamais de secret, de mot de passe ni d'adresse dans le message. "
    "Si ntfy n'est pas encore installé, l'outil le dit : propose alors notify (écran du PC) ou un mail.",
    {"type": "object", "properties": {
        "titre": {"type": "string"}, "message": {"type": "string"}, "priorite": {"type": "integer"},
        "tags": {"type": "array", "items": {"type": "string"}}, "lien": {"type": "string"}, "image": {"type": "string"},
        "boutons": {"type": "array", "items": {"type": "object", "properties": {
            "libelle": {"type": "string"}, "url": {"type": "string"}}, "required": ["libelle", "url"]}},
        "question": {"type": "boolean"}, "volet": {"type": "string", "enum": ["alertes", "famille", "maison", "projets"]}},
     "required": ["message"], "additionalProperties": False},
)
async def notifier(a: dict[str, Any]) -> dict[str, Any]:
    if _child():
        return _text("c'est un enfant qui parle : les notifications du téléphone de papa ou maman attendront", error=True)
    import asyncio

    ok, raison = await asyncio.to_thread(
        envoyer, str(a.get("titre") or "Jarvis"), str(a.get("message") or ""), priorite=int(a.get("priorite") or 3),
        tags=[str(t) for t in a.get("tags") or []], lien=str(a.get("lien") or ""), image=str(a.get("image") or ""),
        boutons=[(str(b.get("libelle", "")), str(b.get("url", ""))) for b in a.get("boutons") or [] if b.get("url")],
        question=bool(a.get("question")), volet=str(a.get("volet") or ""))
    return _text("notification envoyée sur le téléphone" if ok else f"pas envoyée : {raison}", error=not ok)


NTFY_TOOLS = [notifier]

try:                                          # la file d'accords prévient le téléphone d'une décision prise ailleurs
    from jarvis_core.brain import accords as _accords

    _accords.abonner("ntfy", _sur_decision)
except Exception:  # noqa: BLE001
    pass

__all__ = ["NTFY_TOOLS", "disponible", "envoyer"]
