"""Quelle phrase d'attente dire, selon la SITUATION (12/10) — banque core/dialogues/attente.yaml.

Avant : « ack_working » au hasard (« Je vérifie », « Recherche en cours »…) quelle que soit la demande, et « Cela demande
un peu plus de temps » dès 12 s. « Je vérifie » tombait sur « écris-moi un prompt ». Maintenant, comme JARVIS dans les
films, la phrase nomme ce qui se passe vraiment :
  - début (2 s) : le TYPE de demande (rédaction, média, maison, projet, état, recherche ; sinon neutre) ;
  - pendant : l'OUTIL réellement lancé (téléchargement, compilation, tests, déploiement, box…) ;
  - « long » : seulement si plus de 25 s se sont écoulées, ou si un outil connu pour être lent tourne.
Les phrases de « regard » (att_recherche, att_etat : « je vérifie », « recherche en cours ») ne sortent que s'il y a
vraiment quelque chose à chercher ou à contrôler. Logique pure, testée (_smoke_repliques).
"""
from __future__ import annotations

import re
from typing import Any
from jarvis_core.socle.util.texte import plier_nfd

LONGUE_S = 25.0            # au-delà, une tâche est « vraiment longue »

# Ordre = priorité : une question d'état (« le serveur Plex répond ? ») passe avant le média ; « regarde un film » reste du média.
_SITUATIONS: list[tuple[str, re.Pattern[str]]] = [
    ("redaction", re.compile(r"\b(ecri[st]?|ecrire|ecrivez|redige[sz]?|rediger|redaction|prompt|mail|e-?mail|courriel|lettre|"
                             r"message|texto|sms|reformule|resume[sz]?|traduis|traduire|note (que|ceci|ca)|prends note)\b")),
    ("etat", re.compile(r"\b(verifie|controle|etat|statut|comment va|ca marche|fonctionne|diagnostic|temperature|batterie|"
                        r"en ligne|repond|regarde si|est-ce que .{0,30} (allume|marche|tourne))\b")),
    ("media", re.compile(r"\b(film|episode|serie|saison|musique|chanson|playlist|youtube|netflix|plex|prime video|disney|hbo|"
                         r"infuse|chaine|box|tele|television|bande[- ]annonce|cinema|documentaire|regarder|ecouter|mets[- ]moi|"
                         r"tf1|france [2-5]|m6|arte|6ter|w9|tmc|canal\+?|bfm|lci)\b")),
    ("maison", re.compile(r"\b(lumiere|lampe|allume|eteins|eteindre|chauffage|volet|lave[- ]linge|machine a laver|thermostat|"
                          r"prise|ecran du salon|volume|aspirateur)\b")),
    ("projet", re.compile(r"\b(projet|code|deploie|deploiement|compile|compilation|build|teste|tests|serveur de dev|chantier|"
                          r"mission dev|commit|depot|branche|bug|globalitss|global-it-ss|ichivol|autark)\b")),
    ("recherche", re.compile(r"\b(cherche|recherche|trouve|renseigne|internet|google|actualite|actu|prix|combien coute|meteo|"
                             r"qui est|c'est quoi|qu'est-ce que|horaires?|programme tele|programme de)\b")),
]

DEBUT = {"redaction": "att_redaction", "media": "att_media", "maison": "att_maison", "projet": "att_projet",
         "etat": "att_etat", "recherche": "att_recherche", "question": "att_neutre"}

REGARD = {"att_recherche", "att_etat"}           # « je vérifie », « recherche en cours »… : seulement si c'est vrai

# Outils connus pour être lents (au moins une vingtaine de secondes).
LENTS = {"plex_play", "tv_app", "freebox", "dev_run", "dev_servers", "sandbox", "studio", "orchestrateur", "deploy",
         "app_tour", "artefact", "mission_launch", "documentary", "pi", "satellite_deploy"}


def plier(t: str) -> str:
    t = plier_nfd(t or "")
    return re.sub(r"[’`]", "'", t)


def situation(demande: str) -> str:
    d = plier(demande)
    return next((nom for nom, rx in _SITUATIONS if rx.search(d)), "question")


def evenement_debut(sit: str) -> str:
    return DEBUT.get(sit, "att_neutre")


def evenement_outil(nom: str, args: dict[str, Any] | None = None) -> str | None:
    """L'opération réellement lancée → la phrase qui la nomme (None : rien de pré-enregistré pour cet outil)."""
    court = nom.rsplit("__", 1)[-1]
    a = args or {}
    if court in ("WebSearch", "WebFetch", "plex_search", "note_search", "palace_query", "memoire_recherche"):
        return "att_recherche"
    if court in ("house_devices", "home_overview", "self_overview", "affichage", "satellite", "diag", "security_check"):
        return "att_etat"
    if court in ("house_command", "house_service"):
        return "att_maison"
    if court == "plex_play":
        return "att_media_box" if a.get("room") == "salon" else "att_media"
    if court == "tv_app" or (court == "freebox" and a.get("action") == "chaine"):
        return "att_media_box" if (a.get("room") or "salon") == "salon" else "att_media"
    if court == "claude_prompt":
        return "att_redaction"
    if court == "dev_run":
        c = plier(str(a.get("command") or a.get("cmd") or ""))
        if re.search(r"\b(clone|pull|fetch|install|download|telecharge)\b", c):
            return "att_telechargement"
        if re.search(r"\b(build|compile|tsc|cargo build|make)\b", c):
            return "att_compilation"
        if re.search(r"\b(test|pytest|vitest|jest)\b", c):
            return "att_tests"
        return "att_projet"
    if court == "sandbox":
        return "att_tests"
    if court == "dev_servers":
        return "att_relance"
    if court.startswith("deploy") or court in ("hostinger", "vps_deploy"):
        return "att_deploiement"
    if court.startswith("orchestrateur") or (court == "studio" and a.get("action") in ("task", "create")):
        return "att_agent"
    return None


def est_lent(nom: str, args: dict[str, Any] | None = None) -> bool:
    court = nom.rsplit("__", 1)[-1]
    if court == "freebox":
        return (args or {}).get("action") == "chaine"
    return court in LENTS or court.startswith(("orchestrateur", "deploy"))


def regard_permis(evenement: str, sit: str, outils: list[str]) -> bool:
    """« Je vérifie / je regarde / recherche en cours » : seulement pour une recherche ou un contrôle, ou si un outil
    qui cherche ou contrôle a VRAIMENT été lancé."""
    if evenement not in REGARD:
        return True
    return sit in ("recherche", "etat") or any(evenement_outil(o) in REGARD for o in outils)


def vraiment_long(ecoule_s: float, lents_en_cours: int) -> bool:
    return ecoule_s >= LONGUE_S or lents_en_cours > 0


__all__ = ["DEBUT", "LENTS", "LONGUE_S", "REGARD", "est_lent", "evenement_debut", "evenement_outil", "regard_permis",
           "situation", "vraiment_long"]
