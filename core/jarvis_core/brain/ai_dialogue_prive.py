"""Ce qui ne sort jamais pendant un dialogue avec une autre IA (14/12, demande de samir : « le clash n'est pas limité, mais
pas d'infos sensibles : maison, IP, identité, mes enfants » ; puis « pas de détail de la maison, de mes habitudes » : ses
capacités en général seulement).

La consigne le demande au cerveau ; ce filtre le garantit : chaque phrase passe ici juste avant d'être dite. Une phrase qui
contient une donnée privée est remplacée en entier. Les prénoms et les lieux viennent des fichiers privés de
~/.config/jarvis (foyer.json, people.json, monde.json), jamais du dépôt. `foyer.json` peut porter une liste `confidentiel`
(noms d'entreprise, de clients…).
"""

from __future__ import annotations

import json
import logging
import re
from pathlib import Path
from typing import Any

from jarvis_core.socle.config import foyer
from jarvis_core.socle.util.texte import plier

logger = logging.getLogger("jarvis.dialogue_prive")
PRIVE = Path.home() / ".config/jarvis"

_FORMES = re.compile(
    r"\b\d{1,3}(?:\s?(?:\.|point|dot)\s?\d{1,3}){3}\b"  # adresse IP, écrite ou dite
    r"|\b(?:[0-9a-f]{2}[:-]){5}[0-9a-f]{2}\b"  # adresse matérielle
    r"|\b(?:[0-9a-f]{1,4}:){3,7}[0-9a-f]{0,4}\b|\b[0-9a-f]{1,4}(?::[0-9a-f]{1,4})*::[0-9a-f:]*"  # IPv6
    r"|[\w.+-]+@[\w-]+\.\w+"  # courriel
    r"|(?:\+33|\b0)\s?[1-9](?:[\s.-]?\d{2}){4}\b"  # téléphone
    r"|\b(?:[a-z0-9-]+\.)+(?:local|lan|home|com|fr|net|org|eu)\b"  # nom de machine, site
    r"|\b(?:sk|xai|ghp|gho|mcp|pk)[-_][\w-]{8,}|\b(?=\w*\d)(?=\w*[a-z])\w{24,}\b"  # clé, jeton
    r"|\b\d+\s?(?:bis |ter )?,?\s(?:rue|avenue|boulevard|impasse|allee|chemin|place|street|road)\b"  # adresse postale
)
_ENFANTS = re.compile(
    r"\b(?:ses|tes|mes|leurs|nos|vos|sa|ma|deux|les|des) (?:filles?|fils|enfants?|gamine?s?|petites?)\b"
    r"|\b(?:his|her|their|my|our|the|two) (?:\w+ )?(?:daughters?|sons?|kids?|child(?:ren)?|girls?|wife|husband)\b"
    r"|\b(?:sa|ma) (?:femme|compagne|mere)\b"
)
_PIECE = (
    r"living ?room|bed ?rooms?|bath ?rooms?|kitchen|hallway|garage|basement|upstairs|downstairs|front door"
    r"|salon|chambres?|cuisine|salle de bains?|couloir|entree de la maison|sous-sol|etage"
)
_CHOSE = (
    r"cameras?|servers?|serveurs?|screens?|ecrans?|tvs?|televisions?|teles?|lights?|lampes?|lumieres?|heaters?|radiators?"
    r"|radiateurs?|convect(?:o|eu)rs?|devices?|appareils?|rooms?|pieces?|ipads?|tablets?|tablettes?|computers?|ordinateurs?"
)
_NOMBRE = (
    r"\d+|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|twenty|deux|trois|quatre|cinq|sept|huit|neuf|dix|onze"
    r"|douze|vingt"
)
_LUI = r"(?:my |the |mon |le )?(?:owner|creator|maker|boss|proprietaire|createur|patron)|he|il|the house|la maison|everyone|tout le monde"
_MAISON = re.compile(
    rf"\b(?:{_PIECE})\b"
    r"|\d\s?(?:°|degrees?\b|degres?\b|celsius\b|kilowatts?\b|kwh?\b|watts?\b)"  # température, consommation (la météo situe)
    rf"|\b(?:{_NOMBRE}) (?:\w+ )?(?:{_CHOSE})\b"  # combien d'appareils, de caméras, de pièces
    r"|\b(?:doors?|windows?|shutters?|portes?|fenetres?|volets?|alarme?s?) (?:\w+ )?(?:is|are|est|sont)\b"
    r"|\b(?:famil(?:y|ies)|household|famille|foyer)\b"
    r"|\b(?:nobody|no one|someone|somebody|personne n'est|quelqu'un est) (?:\w+ )?(?:home|here|in|la|maison)\b"
)
_HABITUDES = re.compile(
    r"\b(?:calendar|agenda|appointments?|rendez-vous|schedule[ds]?|bedtime)\b"
    rf"|\b(?:{_LUI})(?:'s| is| are| est| etait| was)? (?:\w+ )?(?:sleep(?:s|ing)?|asleep|awake|wakes?|away|absent|alone|out|busy|home"
    r"|at home|at work|on (?:a|the) (?:call|phone)|on holiday|dort|dorme?|endormie?|reveille|se leve|se couche|rentre|seul"
    r"|au travail|au telephone|en vacances|sorti|travaille|works?|goes to (?:bed|work)|gets? up|comes? (?:back|home)"
    r"|usually|always|every (?:day|morning|night|evening)|d'habitude|toujours|tous les)\b"
    r"|\b(?:his|her|son|sa|ses) (?:\w+ )?(?:habits?|routines?|habitudes?|job|travail|mails?|emails?|messages?|notes?|phone|telephone"
    r"|accounts?|comptes?|projects?|projets?|servers?|serveurs?)\b"
)


def _json(nom: str) -> Any:
    try:
        return json.loads((PRIVE / nom).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def termes() -> set[str]:
    """Prénoms du foyer et des proches, identité du propriétaire, commune, noms déclarés confidentiels (sans accent)."""
    f = foyer.load()
    proprio = f.get("proprietaire") or {}
    bruts = [str(proprio.get(k) or "") for k in ("prenom", "nom", "github", "email")]
    for groupe in ("enfants", "famille"):
        bruts += [str(p.get("prenom") or "") for p in f.get(groupe) or [] if isinstance(p, dict)]
    bruts += [str(x) for x in f.get("confidentiel") or []]
    proches = _json("people.json")
    if isinstance(proches, dict):
        bruts += [str(p.get("name") or "") for p in proches.values() if isinstance(p, dict)]
    maison = _json("monde.json")
    lieu = str(((maison.get("maison") or {}) if isinstance(maison, dict) else {}).get("nom") or "")
    bruts += re.split(r"[,(/·—]", lieu)
    ordinaires = {"maison", "la maison", "chez moi", "home", "papa", "maman", "france", "jarvis", "friday"}
    return {t for b in bruts if len(t := plier(b).strip()) >= 3 and t not in ordinaires}


def prive(phrase: str, *, sauf: str = "") -> bool:
    """Cette phrase contient-elle une donnée privée ? `sauf` : le nom de l'autre IA, qui peut être celui d'un proche."""
    plie = plier(phrase)
    if any(r.search(plie) for r in (_FORMES, _ENFANTS, _MAISON, _HABITUDES)):
        return True
    noms = termes() - {plier(sauf).strip()}
    return bool(noms) and bool(re.search(r"(?<!\w)(?:" + "|".join(map(re.escape, sorted(noms))) + r")(?!\w)", plie))


def filtrer(phrase: str) -> str:
    """La phrase à dire : telle quelle hors dialogue ou sans donnée privée, sinon une phrase neutre."""
    from jarvis_core.brain import ai_dialogue

    if not ai_dialogue.active():
        return phrase
    try:
        a_taire = prive(phrase, sauf=ai_dialogue.partner())
    except Exception:  # dans le doute, on se tait : mieux vaut une phrase neutre qu'une fuite
        logger.exception("dialogue IA · filtre de vie privée en panne")
        a_taire = True
    if not a_taire:
        return phrase
    logger.info("dialogue IA · une phrase retenue (donnée privée)")  # jamais le texte
    from jarvis_core.socle.langue.lang import english

    return "That part stays at home." if english() else "Ça, ça reste à la maison."


__all__ = ["filtrer", "prive", "termes"]
