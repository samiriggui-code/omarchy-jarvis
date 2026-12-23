"""Les lectures de la page Paramètres « dans le sens d'Octop » (rubriques Experts, Équipes, Connexions, Automatisations,
Foyer), servies par `reglages_http.py` sur 127.0.0.1:8772 avec les mêmes contrôles d'origine.

  GET  /experts                  les experts (agents/experts) : métier, genre, personnalité, outils, applis MCP et leur
                                 état, interrupteur ; l'interrupteur général (cerveau.experts)
  GET  /experts/<id>             la fiche d'un expert, avec son SOUL.md et ses savoir-faire (lecture seule)
  GET  /experts/<id>/avatar.png  son avatar (l'id est cherché dans la bibliothèque : aucun chemin libre)
  POST /experts/<id>             {"actif": true|false} → `[experts] <id>` de jarvis.toml (comme `[modules]`)
  GET  /equipes                  les équipes : Jarvis coordinateur, les membres
  GET  /automatisations          automatisations, routines, rappels et minuteurs dans une liste (automatisation/sources)
  GET  /personas, /personas/<clé>   les personas (voix de Jarvis, pas les experts) : `reglages_personas.py`
  GET  /foyer                    les rôles du foyer (agents/roles.py) : aucun prénom, aucune donnée biométrique
  GET  /mcp                      les serveurs MCP déclarés (jarvis.toml) et le catalogue de référence (catalogue.toml)

Rien ici n'écrit, sauf l'interrupteur d'un expert (même mécanisme que celui des modules : `config.ecrire_expert`,
atomique, journalisé). Jamais une valeur de secret : seulement son NOM et s'il est présent.
"""

from __future__ import annotations

import asyncio
import json
import logging
import re
import time
from typing import Any

from . import reglages_personas

logger = logging.getLogger("jarvis.reglages")

_EXPERT = re.compile(r"^/experts/([a-z0-9][a-z0-9-]{0,39})$")
_AVATAR = re.compile(r"^/experts/([a-z0-9][a-z0-9-]{0,39})/avatar\.png$")
_CACHE: dict[str, Any] = {"quand": -1e9, "bib": None}
DUREE_CACHE_S = 20.0


def _bib() -> Any:
    """La bibliothèque des experts, gardée 20 s (les avatars d'une grille arrivent ensemble)."""
    from jarvis_core.agents import chargeur

    if _CACHE["bib"] is None or time.monotonic() - _CACHE["quand"] > DUREE_CACHE_S:
        _CACHE.update(quand=time.monotonic(), bib=chargeur.charger())
    return _CACHE["bib"]


def oublier() -> None:
    _CACHE.update(quand=-1e9, bib=None)


def _reglage(id_: str) -> Any:
    from jarvis_core.socle.config import config

    try:
        return config.get(id_)
    except Exception:  # noqa: BLE001 — un réglage illisible : « non »
        return None


# ── Les serveurs MCP ─────────────────────────────────────────────────────────────────────────────────────────────────
def _etats_mcp() -> dict[str, dict[str, Any]]:
    """{nom: {utilisable, raison}} des serveurs déclarés dans jarvis.toml (rien ne démarre)."""
    from jarvis_core.connexions.mcp import client

    try:
        return {s["nom"]: s for s in client.etat()["serveurs"]}
    except Exception:
        logger.debug("serveurs MCP illisibles", exc_info=True)
        return {}


def _etat_mcp(nom: str, declares: dict[str, dict[str, Any]]) -> dict[str, str]:
    s = declares.get(nom)
    if s is None:
        return {"nom": nom, "etat": "non branché", "raison": "pas déclaré dans jarvis.toml"}
    if s.get("utilisable"):
        return {"nom": nom, "etat": "branché", "raison": ""}
    return {"nom": nom, "etat": "déclaré", "raison": str(s.get("raison") or "")}


def fiches_catalogue(texte: str) -> dict[str, dict[str, Any]]:
    """Les commentaires de catalogue.toml posés au-dessus de chaque `[[mcp.serveur]]` : {nom: {offre, pour, palier}}.
    `offre` : l'offre gratuite et sa limite, telles qu'écrites ; `pour` : les experts cités après « Pour : »."""
    sortie: dict[str, dict[str, Any]] = {}
    commentaire: list[str] = []
    palier, attente = "", None
    for brut in texte.splitlines():
        ligne = brut.strip()
        if ligne.startswith("# ──"):
            palier, commentaire = ligne.strip("#─ ").strip(), []
        elif ligne.startswith("#"):
            commentaire.append(ligne.lstrip("#").strip())
        elif not ligne:
            commentaire = []
        elif ligne == "[[mcp.serveur]]":
            attente, commentaire = " ".join(x for x in commentaire if x), []
        elif (m := re.match(r'nom\s*=\s*"([^"]+)"', ligne)) and attente is not None:
            texte_c = attente.split(" — ", 1)[-1]
            pour = re.search(r"Pour : ([^.]+)\.", texte_c)
            offre = (texte_c[: pour.start()] + texte_c[pour.end() :]).strip() if pour else texte_c
            sortie[m.group(1)] = {
                "offre": " ".join(offre.split()),
                "pour": [x.strip() for x in pour.group(1).split(",")] if pour else [],
                "palier": palier,
            }
            attente = None
        else:
            commentaire = []
    return sortie


def _bloc_toml(s: Any) -> str:
    """Le bloc `[[mcp.serveur]]` à recopier dans jarvis.toml (aucune valeur de secret : son nom seulement)."""
    q = lambda v: json.dumps(v, ensure_ascii=False)  # noqa: E731 — une chaîne JSON est une chaîne TOML valable
    lignes = ["[[mcp.serveur]]", f"nom = {q(s.nom)}"]
    if s.description:
        lignes.append(f"description = {q(s.description)}")
    lignes.append(f"transport = {q(s.transport)}")
    if s.commande:
        lignes.append(f"commande = {q(s.commande)}")
    if s.arguments:
        lignes.append(f"arguments = {q(list(s.arguments))}")
    if s.url:
        lignes.append(f"url = {q(s.url)}")
    if s.secret:
        lignes.append(f"secret = {q(s.secret)}")
    if s.variable:
        lignes.append(f"variable = {q(s.variable)}")
    if s.auth != "bearer":
        lignes.append(f"auth = {q(s.auth)}")
    if s.utilisateur:
        lignes.append(f"utilisateur = {q(s.utilisateur)}")
    lignes.append(f"outils = {q(list(s.outils))}")
    return "\n".join(lignes)


def _etapes(s: Any, offre: str) -> list[str]:
    etapes = ["Recopier le bloc ci-dessous dans ~/.config/jarvis/jarvis.toml."]
    if s.transport == "stdio":
        etapes.append(f"Installer le programme « {s.commande} » sur la machine (gratuit, open source).")
    ranger = f"cd core && .venv/bin/python -m keyring set jarvis {s.secret}"
    if s.auth == "basic":
        etapes.append(
            f"Écrire l'identifiant du compte dans « utilisateur », puis ranger le mot de passe d'application : {ranger}"
        )
    elif s.transport == "http" and "OAuth" in offre:
        etapes.append(
            f"Connecter par OAuth : jarvis mcp connecter {s.nom} (le navigateur s'ouvre sur la page d'autorisation ; "
            "le jeton va dans le trousseau et se rafraîchit tout seul)."
        )
        if "clé" in offre or "jeton personnel" in offre:
            etapes.append(f"Ou, à la place, ranger une clé d'API ou un jeton personnel : {ranger}")
    elif s.secret:
        etapes.append(f"Ranger la clé dans le trousseau : {ranger}")
    etapes.append("Vérifier les vrais noms d'outils par la sonde avant d'allonger « outils » (lecture seulement).")
    etapes.append("Redémarrer Jarvis au repos ; l'expert qui le cite s'en sert si les experts sont allumés.")
    return etapes


def mcp() -> dict[str, Any]:
    """GET /mcp : les serveurs déclarés (avec leur état) et le catalogue de référence (jamais actif)."""
    from jarvis_core.connexions.mcp import client

    declares = client.etat()
    etats = {s["nom"]: s for s in declares["serveurs"]}
    serveurs, erreurs, a_creer = client.catalogue()
    try:
        fiches = fiches_catalogue(client.CATALOGUE.read_text(encoding="utf-8"))
    except OSError:
        fiches = {}
    experts_par_mcp: dict[str, list[str]] = {}
    for e in _bib().experts.values():
        for nom in e.mcp:
            experts_par_mcp.setdefault(nom, []).append(e.id)
    catalogue = []
    for s in serveurs:
        f = fiches.get(s.nom, {})
        catalogue.append(
            {
                "nom": s.nom,
                "description": s.description,
                "transport": s.transport,
                "adresse": s.url or s.commande,
                "secret": s.secret,
                "outils": list(s.outils),
                "offre": f.get("offre", ""),
                "palier": f.get("palier", ""),
                "pour": f.get("pour", []),
                "experts": experts_par_mcp.get(s.nom, []),
                **{k: v for k, v in _etat_mcp(s.nom, etats).items() if k != "nom"},
                "etapes": _etapes(s, f.get("offre", "")),
                "bloc": _bloc_toml(s),
            }
        )
    return {
        "declares": declares["serveurs"],
        "erreurs": declares["erreurs"] + erreurs,
        "catalogue": catalogue,
        "a_creer": a_creer,
    }


# ── Les experts et les équipes ───────────────────────────────────────────────────────────────────────────────────────
def _expert(e: Any, b: Any, etats: dict[str, dict[str, Any]], *, complet: bool = False) -> dict[str, Any]:
    from jarvis_core.socle.config import config

    p = b.personnalites.get(e.personnalite) if e.personnalite else None
    d: dict[str, Any] = {
        "id": e.id,
        "nom": e.nom,
        "description": e.description,
        "genre": e.genre,
        "personnalite": {"code": p.code, "nom": p.nom, "traits": p.traits} if p else None,
        "modele": e.modele,
        "lecture_seule": e.lecture_seule,
        "outils": list(e.outils),
        "exclus": list(e.exclus),
        "mcp": [_etat_mcp(n, etats) for n in e.mcp],
        "skills": [nom for nom, _ in e.skills],
        "avatar": e.avatar_chemin() is not None,
        "actif": config.expert_actif(e.id),
        "equipes": [q.id for q in b.equipes.values() if e.id in q.membres],
    }
    if complet:
        d["soul"] = e.soul
        d["savoir_faire"] = [{"nom": nom, "texte": t} for nom, t in e.skills]
        if p:
            d["personnalite"].update(reponse=p.reponse, conflit=p.conflit, organisation=p.organisation)
    return d


def experts() -> dict[str, Any]:
    b = _bib()
    etats = _etats_mcp()
    return {
        "general": bool(_reglage("cerveau.experts")),
        "coordinateur": "jarvis",
        "experts": [_expert(e, b, etats) for e in b.experts.values()],
        "erreurs": list(b.erreurs),
    }


def expert(eid: str) -> dict[str, Any] | None:
    b = _bib()
    e = b.experts.get(eid)
    return _expert(e, b, _etats_mcp(), complet=True) if e else None


def avatar(eid: str) -> bytes | None:
    """L'image de l'expert : son id doit être celui d'un expert chargé ; le chemin vient de son agent.toml validé."""
    e = _bib().experts.get(eid)
    p = e.avatar_chemin() if e else None
    return p.read_bytes() if p is not None and p.suffix == ".png" else None


def basculer_expert(eid: str, actif: Any) -> tuple[int, dict[str, Any]]:
    from jarvis_core.socle.config import config

    if eid not in _bib().experts:
        return 404, {"erreur": "expert inconnu"}
    if not isinstance(actif, bool):
        return 400, {"erreur": "actif attendu (true ou false)"}
    change = config.ecrire_expert(eid, actif, source="interface")
    etat = "rallumé" if actif else "coupé"
    nom = _bib().experts[eid].nom
    phrase = f"expert {nom} {etat}" if change else f"expert {nom} déjà {etat}"
    return 200, {"message": phrase + " : pris en compte au prochain démarrage du cerveau", "actif": actif}


def equipes() -> dict[str, Any]:
    from jarvis_core.modules.famille.ecole import suivi
    from jarvis_core.modules.famille.personas import personas as P

    connus, fiches = P.personas(tous=True), P._fiches()
    titres = {f.stem: str(json.loads(f.read_text(encoding="utf-8"))["nom"]).lower() for f in suivi.BONUS.glob("*.json")}

    def personnage(cle: str, pilote: str) -> dict[str, Any]:
        p = connus.get(cle, {})
        part = p.get("programme") or {}
        return {"id": cle, "nom": fiches.get(cle, {}).get("name") or str(p.get("name") or cle), "genre": "", "avatar": True, "persona": True, "pilote": cle == pilote,
                "part": list(dict.fromkeys(titres.get(x, x) for x in (*part.get("matieres", []), *part.get("bonus", [])) if x not in ("toutes", "tous")))}

    b = _bib()
    sortie = []
    for q in b.equipes.values():
        membres = [b.experts[m] for m in q.membres if m in b.experts]
        sortie.append(
            {
                "id": q.id,
                "nom": q.nom,
                "description": q.description,
                "coordinateur": q.coordinateur,
                "membres": [
                    {"id": e.id, "nom": e.nom, "genre": e.genre, "avatar": e.avatar_chemin() is not None}
                    for e in membres
                ]
                + [personnage(p, q.pilote) for p in q.personnages],
            }
        )
    return {"general": bool(_reglage("cerveau.experts")), "equipes": sortie}


# ── Les automatisations ──────────────────────────────────────────────────────────────────────────────────────────────
PAUSE = (
    "se lance, se met en pause, se modifie ou se supprime ici, depuis le PC ; une routine se lance seulement (son "
    "horaire se change en le demandant à Jarvis) ; un rappel ou un minuteur se lit"
)


def ligne_automatisation(a: Any, noms: dict[str, str], masquer: bool = False) -> dict[str, Any]:
    """Une automatisation (toutes sources) telle que la page la montre et la reprend dans son formulaire."""
    from jarvis_core.automatisation import declencheurs as D
    from jarvis_core.automatisation import modele as Mo
    from jarvis_core.automatisation import sources

    p = sources.prochaine(a)
    try:
        quand = D.decrire(a.declencheur) if a.declencheur else a.note
    except Exception:  # noqa: BLE001 — un déclencheur illisible reste listé, tel qu'écrit
        quand = a.declencheur
    return {
        "id": a.id,
        "source": a.source,
        "nom": "•••" if masquer else a.libelle(),
        "nom_brut": "•••" if masquer else a.nom,
        "action": "•••" if masquer else a.action.resume(),
        "type": a.action.type,
        "texte": "•••" if masquer else a.action.texte,
        "expert": noms.get(a.action.expert, a.action.expert),
        "expert_id": a.action.expert,
        "persona": a.action.persona,
        "proposee": a.source == Mo.PERSONA,
        "declencheur": a.declencheur,
        "quand": quand,
        "prochaine": p.isoformat(timespec="minutes") if p else None,
        "destination": a.destination,
        "actif": a.actif,
        "derniere": a.derniere or None,
        "derniere_issue": a.derniere_issue,
        "note": a.note,
        # Depuis le PC (17/11, `reglages_automatisations.py`) : une automatisation se met en pause, se modifie, se
        # supprime et se lance ; une routine se lance seulement ; un rappel, un minuteur ou une proposition se lit.
        "pause": a.source == Mo.AUTOMATISATIONS,
        "modifiable": a.source == Mo.AUTOMATISATIONS,
        "lancable": a.source in (Mo.AUTOMATISATIONS, Mo.ROUTINES),
    }


def automatisations(masquer: bool = False) -> dict[str, Any]:
    """Tout ce qui est planifié, dans le même modèle (automatisation/sources.py). Les écritures et les lancements sont
    dans `reglages_automatisations.py` (jeton de session, depuis le PC seulement)."""
    from jarvis_core.automatisation import planificateur, sources

    noms = {e.id: e.nom for e in _bib().experts.values()}
    liste = [ligne_automatisation(a, noms, masquer) for a in asyncio.run(sources.toutes(propositions=True))]
    liste.sort(key=lambda x: (x["prochaine"] is None, x["prochaine"] or ""))
    return {
        "general": bool(_reglage("veilleur.automatisations")),
        "en_marche": planificateur.en_marche(),
        "experts": bool(_reglage("cerveau.experts")),
        "masque": masquer,
        "pause": PAUSE,
        "liste": liste,
    }


# ── Le foyer ─────────────────────────────────────────────────────────────────────────────────────────────────────────
_ROLES_TEXTE = {
    "proprietaire": (
        "Reconnu à la voix ; le visage en plus pour une action critique.",
        "Tous les droits. Seul à pouvoir valider une action critique (voix et visage, jamais à distance).",
    ),
    "adulte": (
        "Voix enrôlée d'un adulte du foyer.",
        "La maison, les médias, les applications ; ni action critique ni réglage de Jarvis.",
    ),
    "enfant": (
        "Voix enrôlée d'un enfant, ou personnage actif de moins de 13 ans.",
        "Verrou enfant : rien qui modifie (automatisations, réglages), rien de critique.",
    ),
    "invite": ("Toute voix non reconnue.", "Le plus prudent : questions simples, rien qui agit."),
    "ia": ("Une autre IA en dialogue avec Jarvis.", "Traitée par la garde comme un enfant (verrou), jamais critique."),
}
_COMPTE = {"proprietaire": "ADMIN", "adulte": "USER", "enfant": "CHILD", "invite": "GUEST"}
_PERMISSIONS = {
    "hud_access": "interface",
    "hud_access_basic": "interface (de base)",
    "dashboard_access": "tableau de bord",
    "hermes_access": "messages",
    "tools_access": "outils",
    "agents_access": "agents",
    "linux_admin": "administration de la machine",
    "user_management": "comptes",
    "home_control": "maison",
    "media_control": "médias",
    "media_control_limited": "médias (limités)",
    "apps_access": "applications",
    "apps_access_limited": "applications (limitées)",
}
A_VENIR = (
    "un jeton par appareil (tablette, téléphone)",
    "un rôle « invité » enregistré (aujourd'hui : toute voix non reconnue)",
    "la lecture du rôle par la garde (elle ne distingue encore qu'enfant / pas enfant)",
)


def foyer() -> dict[str, Any]:
    """Les rôles du foyer (décision E11) : qui, comment il est reconnu, ce qu'il peut faire. Aucune personne nommée,
    aucune donnée de voix ou de visage : seulement les règles."""
    from jarvis_core.agents import roles

    try:
        from jarvis_core.auth.models import ROLE_PERMISSIONS, Role

        perms = {r.value: sorted(ROLE_PERMISSIONS[r]) for r in Role}
    except Exception:  # noqa: BLE001 — les comptes du HUD absents : les rôles restent
        perms = {}
    sortie = []
    for r in roles.ROLES:
        reconnu, droits = _ROLES_TEXTE.get(r, ("", ""))
        compte = _COMPTE.get(r, "")
        sortie.append(
            {
                "id": r,
                "libelle": roles.LIBELLES[r],
                "reconnu": reconnu,
                "droits": droits,
                "compte": compte,
                "permissions": [_PERMISSIONS.get(x, x) for x in perms.get(compte, [])],
            }
        )
    return {"roles": sortie, "a_venir": list(A_VENIR)}


# ── L'aiguillage (appelé par reglages_http.py) ───────────────────────────────────────────────────────────────────────
def lire(chemin: str, *, masquer: bool = False) -> tuple[int, dict[str, Any]] | None:
    """(code, corps) d'une route de lecture de ce fichier, ou None si le chemin n'est pas d'ici."""
    if chemin == "/experts":
        return 200, experts()
    if chemin == "/equipes":
        return 200, equipes()
    if chemin == "/automatisations":
        return 200, automatisations(masquer)
    if chemin == "/foyer":
        return 200, foyer()
    if chemin == "/mcp":
        return 200, mcp()
    if chemin == "/personas" or reglages_personas.chemin_persona(chemin):
        return reglages_personas.lire(chemin)
    if m := _EXPERT.match(chemin):
        f = expert(m.group(1))
        return (200, f) if f else (404, {"erreur": "expert inconnu"})
    return None


def avatar_de(chemin: str) -> bytes | None | bool:
    """Les octets de l'avatar, None s'il n'y en a pas, False si le chemin n'est pas celui d'un avatar."""
    m = _AVATAR.match(chemin)
    return avatar(m.group(1)) if m else False


def experts_ecriture(chemin: str) -> str | None:
    """L'id d'expert d'un POST /experts/<id>, sinon None."""
    m = _EXPERT.match(chemin)
    return m.group(1) if m else None
