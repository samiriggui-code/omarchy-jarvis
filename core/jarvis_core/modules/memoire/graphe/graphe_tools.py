"""L'outil `graphe` (le cerveau dessine) et les clics de la vue graphe (`commande`, message « graphe:… » de la page).

Sur place seulement : ni tablette, ni session distante. Une voix inconnue ou une autre IA dans la pièce ne le ferme plus (décision
de samir, 22/12 : elle lui fermait son propre graphe) ; seul un enfant reconnu reste dehors. Le check, la veille et les
illustrations gardent leur propre contrôle. La page ne garde
rien : elle demande l'état complet en s'ouvrant, et le Core le renvoie après chaque écriture. Un clic ouvre la source,
ou retire la carte du graphe (jamais la source) ; rien d'autre.
"""

from __future__ import annotations

import asyncio
import json
import logging
import re
from pathlib import Path
from typing import Any

from claude_agent_sdk import tool

from jarvis_core.socle.util._proc import _text

from . import stockage

logger = logging.getLogger("jarvis.graphe")
ACTIONS = ("ecrire", "lire", "montrer", "retirer", "fermer")
PROJETS = Path.home() / "Projects"
REFUS_ENFANT = "le graphe n'est pas ouvert aux enfants"
MAX_NOEUDS, MAX_LIENS = 15, 30  # par appel : un tour ne déverse pas quatre-vingts cartes


def acces_refuse() -> str:
    """Vide si la demande vient du PC, sur place, et pas d'un enfant reconnu ; sinon la raison."""
    from jarvis_core.agents import roles
    from jarvis_core.socle.securite import garde

    if roles.role_courant() == roles.ENFANT:
        return REFUS_ENFANT
    if garde.origine_courante()[0] not in garde.SUR_PLACE:
        return "le graphe ne s'affiche que sur l'écran du PC"
    return ""


def _montrer(*, ouvrir: bool) -> bool:
    from jarvis_core.socle.util import ui_hook

    if ui_hook.emit is None:
        return False
    if ouvrir:
        ui_hook.emit({"t": "ui_cmd", "cmd": "open"})
    return ui_hook.show("graphe_etat", ouvrir=ouvrir, **stockage.lire())


# Texte NEUF lu par le modèle (13/12).
@tool(
    "graphe",
    "Le graphe du propriétaire : des cartes reliées par des flèches, en plein écran (« fais le graphe de mes derniers "
    "mails », « montre le graphe »). action ecrire : `noeuds` (id, titre, sous_titre, resume, quand) et `liens` (de, vers, "
    "relation en deux ou trois mots) ; ça s'affiche tout seul. id = type:clé, type parmi email, tache, appel, doc, "
    "contact, projet, evenement ; un mail = email:<uid rendu par gmail>, une personne = contact:prenom-nom ; le même id "
    "met la carte à jour. Lis d'abord les vraies données avec leur outil, n'invente ni carte ni lien ; une tâche "
    "seulement si le mail demande vraiment quelque chose. Au plus 15 cartes et 30 liens par appel. action lire : ce que "
    "le graphe contient déjà (avant d'ajouter à un graphe existant). action montrer, fermer ; action retirer : `ids`, "
    "seulement si on te le demande.",
    {
        "type": "object",
        "properties": {
            "action": {"type": "string", "enum": list(ACTIONS)},
            "noeuds": {
                "type": "array",
                "maxItems": MAX_NOEUDS,
                "items": {
                    "type": "object",
                    "properties": {"id": {"type": "string"}, **{k: {"type": "string"} for k in stockage.CHAMPS}},
                    "required": ["id"],
                    "additionalProperties": False,
                },
            },
            "liens": {
                "type": "array",
                "maxItems": MAX_LIENS,
                "items": {
                    "type": "object",
                    "properties": {k: {"type": "string"} for k in ("de", "vers", "relation")},
                    "required": ["de", "vers"],
                    "additionalProperties": False,
                },
            },
            "ids": {"type": "array", "items": {"type": "string"}},
        },
        "required": ["action"],
        "additionalProperties": False,
    },
)
async def graphe(a: dict[str, Any]) -> dict[str, Any]:
    refus = acces_refuse()
    if refus:
        return _text(refus, error=True)
    action = str(a.get("action") or "")
    if action == "lire":
        e = await asyncio.to_thread(stockage.lire)
        cartes = [{k: n[k] for k in ("id", "titre", "sous_titre", "quand") if n[k]} for n in e["noeuds"]]
        return _text(json.dumps({"cartes": cartes, "liens": e["liens"], "total": e["total"]}, ensure_ascii=False))
    if action == "fermer":
        from jarvis_core.socle.util import ui_hook

        ui_hook.show("graphe_fermer")
        return _text("graphe fermé")
    if action == "ecrire":
        noeuds, liens = list(a.get("noeuds") or []), list(a.get("liens") or [])
        if not noeuds and not liens:
            return _text("rien à écrire : donne `noeuds` ou `liens`", error=True)
        if len(noeuds) > MAX_NOEUDS or len(liens) > MAX_LIENS:
            return _text(f"au plus {MAX_NOEUDS} cartes et {MAX_LIENS} liens par appel", error=True)
        try:
            n, m = await asyncio.to_thread(stockage.ecrire, noeuds, liens)
        except stockage.GrapheErreur as exc:
            return _text(f"RIEN N'EST ÉCRIT : {exc}", error=True)
        fait = f"{n} carte(s) et {m} lien(s) écrits"
    elif action == "retirer":
        fait = f"{await asyncio.to_thread(stockage.retirer, list(a.get('ids') or []))} carte(s) retirée(s)"
    elif action == "montrer":
        fait = "graphe"
    else:
        return _text("action : " + ", ".join(ACTIONS), error=True)
    vu = _montrer(ouvrir=True)
    return _text(f"{fait}, affiché" if vu else f"{fait} ; l'interface n'est pas là, rien ne s'affiche")


# ── les clics de la page ─────────────────────────────────────────────────────────────────────────────────────────────
Message = tuple[str, dict[str, Any]]  # (kind, données) pour ui_hook.show


async def commande(arg: str) -> list[Message]:
    """« graphe <ordre> » venu de la page du PC : etat · placer <id> <x> <y> · ranger · ouvrir <id> · retirer <id>. → ce qu'il faut
    montrer (l'appelant l'envoie à l'écran du PC, même si un tour de la tablette est en cours)."""
    from jarvis_core.agents import roles

    if roles.role_courant() == roles.ENFANT:
        return [("graphe_etat", {"ouvrir": False, "noeuds": [], "liens": [], "total": 0, "refus": REFUS_ENFANT})]
    ordre, _, reste = arg.strip().partition(" ")
    if ordre in ("illustrations", "illustrer"):
        return await _illustration(ordre, reste.strip())
    if ordre == "placer":
        try:
            ident, x, y = reste.split()
            await asyncio.to_thread(stockage.placer, ident, float(x), float(y))
        except ValueError:
            logger.warning("graphe : place illisible")
        return []
    if ordre == "ouvrir":
        return await _ouvrir(reste.strip())
    if ordre == "ranger":
        await asyncio.to_thread(stockage.ranger)
    elif ordre == "retirer":
        await asyncio.to_thread(stockage.retirer, [reste.strip()])
    elif ordre != "etat":
        return []
    return [("graphe_etat", {"ouvrir": False, **await asyncio.to_thread(stockage.lire)})]


async def _illustration(ordre: str, reste: str) -> list[Message]:
    """« illustrations » : les sujets, leurs modes et leur dernière date · « illustrer <sujet> [<mode>] » : la fabriquer
    (service dessin, Archify) et l'ouvrir. Le mode absent : celui par défaut du sujet."""
    from jarvis_core.modules.corps.interface import dessin

    if ordre == "illustrations":
        return [("graphe_illustrations", {"sujets": dessin.liste()})]
    sujet, _, mode = reste.partition(" ")
    try:
        r = await asyncio.to_thread(dessin.dessiner, sujet, mode.strip(), dessin.Demandeur.courant())
    except Exception as exc:  # noqa: BLE001 — sujet ou mode inconnu, droits, Archify absent ou en échec : la page le dit
        logger.warning("graphe : illustration %s impossible (%s)", sujet[:30], type(exc).__name__)
        return [("graphe_illustration", {"nom": "", "titre": "", "erreur": str(exc)[:200]}),
                ("graphe_illustrations", {"sujets": dessin.liste()})]
    return [("graphe_illustration", {"nom": r["nom"], "titre": r["titre"]}),
            ("graphe_illustrations", {"sujets": dessin.liste()})]


async def _ouvrir(ident: str) -> list[Message]:
    """Ce qu'il y a derrière la carte, retrouvé dans NOTRE fichier (la page ne dit que l'identifiant)."""
    c = await asyncio.to_thread(stockage.carte, ident)
    if c is None:
        return []
    cle = ident.partition(":")[2]
    if c["type"] == "email":
        return await _ouvrir_mail(cle)
    if c["type"] == "contact":
        return await _mails_de(c["titre"])
    if c["type"] == "projet":
        return await asyncio.to_thread(_ouvrir_projet, c["titre"], cle)
    if c["type"] == "evenement" and cle.startswith("mission-"):
        return await asyncio.to_thread(_ouvrir_mission, cle.removeprefix("mission-"))
    if c["type"] == "doc" and cle.startswith("relecture-"):
        return await asyncio.to_thread(_ouvrir_relecture, cle)
    return []


def _ouvrir_relecture(cle: str) -> list[Message]:
    """Le rapport d'une relecture de code dans VS Code, retrouvé dans le dossier des relectures (jamais un chemin reçu)."""
    from jarvis_core.modules.dev.sessions import relecture
    from jarvis_core.socle.util._proc import _spawn

    rapport = relecture.rapport_de_carte(cle)
    if rapport is None:
        return [("notice", {"text": "Le rapport de cette relecture n'est plus là."})]
    _spawn("code", str(rapport))
    return [("graphe_fermer", {})]


async def _ouvrir_mail(uid: str) -> list[Message]:
    from jarvis_core.connexions.mail.client import _creds, _imap

    m = None
    if uid.isdigit() and _creds():
        try:
            m = await asyncio.to_thread(_imap, "read", "", uid)
        except Exception as exc:  # noqa: BLE001 — le mail a pu être supprimé ou rangé
            logger.info("graphe : mail illisible (%s)", type(exc).__name__)
    if m is None:
        return [("notice", {"text": "Je ne retrouve plus ce mail dans la boîte de réception."})]
    return [("mail_read", {k: m[k] for k in ("de", "objet", "date", "texte")})]


async def _mails_de(nom: str) -> list[Message]:
    from jarvis_core.connexions.mail.client import _creds, _imap
    from jarvis_core.socle.util.texte import plier_ascii

    cherche = " ".join(re.findall(r"[a-z0-9@._-]+", plier_ascii(nom)))  # ni guillemet ni opérateur de recherche
    lignes = None
    if cherche and _creds():
        try:
            lignes = await asyncio.to_thread(_imap, "search", f"from:({cherche})")
        except Exception as exc:  # noqa: BLE001 — réseau ou Gmail
            logger.info("graphe : recherche impossible (%s)", type(exc).__name__)
    if not lignes:
        return [("notice", {"text": f"Je ne trouve pas de mail de {nom}."})]
    return [("mail", {"title": f"Mails de {nom}", "rows": lignes})]


def _ouvrir_projet(*noms: str) -> list[Message]:
    """Le dossier du projet dans VS Code, s'il existe sous ~/Projects (cherché dans la liste, jamais un chemin reçu)."""
    from jarvis_core.socle.util._proc import _spawn

    voulus = {re.sub(r"[\W_]+", "", n.lower()) for n in noms}
    for d in sorted(PROJETS.iterdir()) if PROJETS.is_dir() else []:
        if d.is_dir() and re.sub(r"[\W_]+", "", d.name.lower()) in voulus:
            _spawn("code", str(d))
            return [("graphe_fermer", {})]
    return [("notice", {"text": f"Je ne trouve pas de dossier « {noms[0]} » dans vos projets."})]


def _ouvrir_mission(mid: str) -> list[Message]:
    from jarvis_core.brain import missions

    m = missions.charger_tout().get(mid)
    if m is None:
        return [("notice", {"text": "Je ne retrouve plus le compte rendu de cette mission."})]
    texte = (m.resultat or m.erreur or m.etape)[:3500] or "(pas de compte rendu)"
    panneau = {"type": "text", "title": f"Mission · {m.titre}", "subtitle": m.etat, "zone": "R", "text": texte}
    return [("display", {"title": "Missions", "mode": "add", "panels": [panneau]})]


GRAPHE_TOOLS = [graphe]

__all__ = ["GRAPHE_TOOLS", "commande"]
