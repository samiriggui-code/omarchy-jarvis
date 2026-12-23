"""La bibliothèque des appareils de Jarvis (module Appareils) : une fiche par modèle (ou par famille, en repli),
rangée dans fiches/<famille>/<id>.toml à côté de ce fichier (format : LISEZMOI.md du module).

Home Assistant détecte les appareils et les rend pilotables ; la bibliothèque dit CE QU'ILS SONT et ce qu'on peut en
faire. `identifier()` choisit la fiche d'un appareil d'après des PREUVES exactes (modèle annoncé en mDNS, modèle et
intégration Home Assistant, fabricant de la carte réseau, nom d'hôte…) ; `resoudre()` relie chaque bouton de la
fiche à l'entité Home Assistant qui l'exécute — ou dit pourquoi il n'est pas encore pilotable.
"""

from __future__ import annotations

import logging
import tomllib
from pathlib import Path
from typing import Any

logger = logging.getLogger("jarvis.bibliotheque")

DOSSIER = Path(__file__).resolve().parent / "fiches"
NIVEAUX = ("pilotable", "partiel", "lecture", "non_pilotable")
VOIES = ("ha", "jarvis", "appareil")
_CACHE: dict[str, Any] = {"empreinte": None, "fiches": {}}

# Le poids de chaque preuve. Une preuve exacte (le modèle annoncé par l'appareil) l'emporte sur tout le reste.
POIDS = {"mdns_modele": 100, "paquet_ha": 100, "nom_modele": 60, "ha_modele": 45, "oui": 30, "ha_integration": 25, "nom_reseau": 20,
         "fabricant_reseau": 10, "ha_fabricant": 8, "type_reseau": 8, "mdns_service": 6}
SEUIL_PRECIS = 30           # en dessous, une fiche précise ne s'impose pas : la fiche de la famille la remplace


def _plier(t: str) -> str:
    from jarvis_core.socle.util.texte import cle_alnum

    return cle_alnum(str(t))


def fiches() -> dict[str, dict[str, Any]]:
    """Toutes les fiches, relues quand un fichier change. Une fiche illisible est écartée (et dite au journal)."""
    chemins = sorted(DOSSIER.glob("*/*.toml"))
    empreinte = tuple((str(p), p.stat().st_mtime_ns) for p in chemins)
    if empreinte == _CACHE["empreinte"]:
        return _CACHE["fiches"]
    vues: dict[str, dict[str, Any]] = {}
    for p in chemins:
        try:
            f = tomllib.loads(p.read_text(encoding="utf-8"))
        except (OSError, tomllib.TOMLDecodeError) as exc:
            logger.warning("fiche illisible %s : %s", p.name, exc)
            continue
        f.setdefault("id", p.stem)
        f.setdefault("famille", p.parent.name)
        f.setdefault("identifier", {})
        f.setdefault("pilotage", {})
        f.setdefault("action", [])
        f.setdefault("parametre", [])
        f.setdefault("caracteristiques", {})
        vues[f["id"]] = f
    _CACHE.update(empreinte=empreinte, fiches=vues)
    return vues


def _contient(valeurs: list[str], dans: str) -> bool:
    d = dans.lower()
    return bool(d) and any(v and str(v).lower() in d for v in valeurs)


def noter(f: dict[str, Any], p: dict[str, Any]) -> tuple[int, list[str]]:
    """(points, preuves retenues) d'une fiche pour les preuves `p` d'un appareil."""
    idf = f.get("identifier") or {}
    pts, pourquoi = 0, []

    def oui(cle: str, ok: bool, quoi: str) -> None:
        nonlocal pts
        if ok:
            pts += POIDS[cle]
            pourquoi.append(quoi)

    modeles = {m.lower() for m in p.get("mdns_modeles", ())}
    oui("mdns_modele", any(str(m).lower() in modeles for m in idf.get("mdns_modele", ())), "modèle annoncé sur le réseau")
    oui("ha_modele", any(_contient(idf.get("ha_modele", []), m) for m in p.get("ha_modeles", ())), "modèle dans Home Assistant")
    oui("ha_integration", bool(set(idf.get("ha_integration", ())) & set(p.get("ha_integrations", ()))),
        "intégration Home Assistant")
    oui("ha_fabricant", any(_contient(idf.get("ha_fabricant", []), m) for m in p.get("ha_fabricants", ())),
        "fabricant dans Home Assistant")
    macs = [m.upper() for m in p.get("macs", ())]
    oui("oui", any(m.startswith(str(o).upper()) for o in idf.get("oui", ()) for m in macs), "préfixe de l'adresse matérielle")
    oui("fabricant_reseau", _contient(idf.get("fabricant_reseau", []), p.get("fabricant_reseau", "")),
        "fabricant de la carte réseau")
    nom = _plier(p.get("nom_reseau", ""))
    oui("nom_reseau", bool(nom) and any(_plier(n) and _plier(n) in nom for n in idf.get("nom_reseau", ())), "nom sur le réseau")
    oui("nom_modele", bool(nom) and any(_plier(n) and _plier(n) in nom for n in idf.get("nom_modele", ())),
        "nom d'usine de l'appareil sur le réseau")
    oui("type_reseau", p.get("type_reseau", "") in idf.get("type_reseau", ()), "type vu par la box")
    oui("mdns_service", bool(set(idf.get("mdns_service", ())) & set(p.get("mdns_services", ()))), "service annoncé")
    oui("paquet_ha", bool(set(idf.get("paquet_ha", ())) & set(p.get("paquets", ()))), "paquet Home Assistant de Jarvis")
    return pts, pourquoi


def declaree(nom_reseau: str) -> dict[str, Any] | None:
    """La fiche que le propriétaire a donnée pour ce nom d'appareil (~/.config/jarvis/references_appareils.toml, local :
    ces noms portent des prénoms). Sa parole vaut une preuve exacte ; une fiche inconnue est ignorée."""
    try:
        table = tomllib.loads((Path.home() / ".config/jarvis/references_appareils.toml").read_text(encoding="utf-8"))
    except (OSError, tomllib.TOMLDecodeError):
        return None
    voulu = _plier(nom_reseau)
    ident = next((v for k, v in table.items() if voulu and _plier(k) == voulu), None)
    f = fiches().get(str(ident)) if ident else None
    return {"fiche": f, "points": 100, "preuves": ["référence donnée par le propriétaire"], "certitude": "exacte"} if f else None


def les_miens() -> list[dict[str, Any]]:
    """Les appareils que le propriétaire déclare lui-même (~/.config/jarvis/mes_appareils.toml, local) : ils restent dans la maison
    même absents du réseau, et gardent le nom qu'il leur donne. `[[appareil]] nom, piece, fiche`, et de quoi les reconnaître :
    `reseau` (noms exacts sur le réseau ou dans Home Assistant) ou `usb` (morceau du nom d'une caméra branchée au PC)."""
    try:
        liste = tomllib.loads((Path.home() / ".config/jarvis/mes_appareils.toml").read_text(encoding="utf-8")).get("appareil")
    except (OSError, tomllib.TOMLDecodeError):
        return []
    return [x for x in liste if isinstance(x, dict) and str(x.get("nom") or "").strip()] if isinstance(liste, list) else []


def identifier(p: dict[str, Any], famille: str | tuple[str, ...] = "") -> dict[str, Any] | None:
    """La fiche de l'appareil, d'après ses preuves, et la certitude :
      exacte   — le modèle qu'il annonce lui-même (mDNS) ;
      forte    — des preuves concordantes (registre de Home Assistant, carte réseau…) ;
      probable — son seul nom, et seulement si la fiche est de SA famille (`famille`, devinée par l'inventaire) ;
      famille  — rien ne prouve le modèle : la fiche générique de sa famille (la plus prouvée, sinon la plus générale).
    Une fiche ne gagne que seule en tête : à égalité, on ne choisit pas. None si rien ne va."""
    familles = (famille,) if isinstance(famille, str) else tuple(famille)
    familles = tuple(f for f in familles if f)
    tout = fiches()
    notes = [(noter(f, p), f) for f in tout.values()]
    precises = sorted(((n, f) for n, f in notes if not f.get("generique")), key=lambda x: -x[0][0])
    if precises:
        (pts, pourquoi), f = precises[0]
        seul = len(precises) == 1 or pts > precises[1][0][0]
        if seul and pts >= SEUIL_PRECIS:
            return {"fiche": f, "points": pts, "preuves": pourquoi, "certitude": "exacte" if pts >= 100 else "forte"}
        if seul and pts >= 20 and f.get("famille") in familles:
            return {"fiche": f, "points": pts, "preuves": pourquoi, "certitude": "probable"}
    generiques = [(n, f) for n, f in notes if f.get("generique") and (not familles or f.get("famille") in familles)]
    if not generiques:
        return None
    # la plus prouvée ; à égalité, la plus générale (sans fabricant) — « Téléviseur connecté » avant « LG webOS »
    generiques.sort(key=lambda x: (-x[0][0], x[1].get("fabricant", "") not in ("", "Divers", "Générique"), x[1].get("nom", "")))
    (pts, pourquoi), f = generiques[0]
    if not familles and pts < 10:                  # sans famille : au moins le fabricant de la carte, ou le nom
        return None
    return {"fiche": f, "points": pts, "preuves": pourquoi, "certitude": "famille"}


# Domaines où un appareil a souvent PLUSIEURS entités aux rôles différents (Redémarrer / Éteindre, programme / essorage) :
# sans désignation sûre, le bouton ne se relie à rien plutôt que de viser au hasard.
AMBIGUS = ("button", "select", "number", "switch", "input_boolean", "input_select", "input_number")


def _cible(a: dict[str, Any], cibles: list[dict[str, Any]]) -> tuple[dict[str, Any] | None, str]:
    """L'entité que vise un bouton de fiche, ou (None, pourquoi).
    - `entite = ["redemarr", "reboot"]` dans la fiche : l'entité dont l'identifiant ou le nom contient un motif ;
    - un select_option : seulement les select qui proposent CETTE option (« run » : l'état de la machine) ;
    - sinon, hors réglages et diagnostics de Home Assistant ;
    - plusieurs possibles dans un domaine ambigu : aucune."""
    if not cibles:
        return None, "pas encore raccordé à Home Assistant"
    motifs = a.get("entite") or []
    motifs = [motifs] if isinstance(motifs, str) else list(motifs)
    if motifs:                                     # « =switch.ecran_salon » : CETTE entité, pas « …_muet »
        cibles = [c for c in cibles if any(c["id"] == m[1:] if m.startswith("=") else
                                           (_plier(m) and (_plier(m) in _plier(c["id"]) or _plier(m) in _plier(c["nom"]))) for m in motifs)]
    else:
        cibles = [c for c in cibles if c.get("categorie_ha") not in ("config", "diagnostic")] or cibles
    option = (a.get("donnees") or {}).get("option")
    if a.get("service") == "select_option" and option is not None:
        cibles = [c for c in cibles if str(option) in (c.get("options") or [])]
    if not cibles:
        return None, "Home Assistant n'expose pas cette commande pour cet appareil"
    vivantes = [c for c in cibles if c.get("etat") != "unavailable"] or cibles
    if len(vivantes) > 1 and a.get("domaine") in AMBIGUS:
        return None, "plusieurs commandes possibles : la fiche doit préciser laquelle"
    return vivantes[0], ""


def resoudre(f: dict[str, Any], composants: list[dict[str, Any]], nom: str) -> dict[str, Any]:
    """La fiche telle qu'elle s'applique à CET appareil : chaque bouton relié à son entité (ou la raison de son
    absence), et le niveau de pilotage réel (une fiche « pilotable » sans entité Home Assistant est « à raccorder »)."""
    par_dom: dict[str, list[dict[str, Any]]] = {}
    for c in composants:
        par_dom.setdefault(c["domaine"], []).append(c)
    actions = []
    for a in f.get("action", []):
        voie = a.get("voie", "appareil")
        r = {k: a.get(k) for k in ("cle", "libelle", "groupe", "icone", "voie", "confirmer", "critique") if a.get(k) is not None}
        r.setdefault("groupe", "Commandes")
        if a.get("critique"):
            r.update(disponible=False, raison="action critique : au PC, avec ta voix et ton visage")
        elif voie == "ha":
            c, raison = _cible(a, par_dom.get(str(a.get("domaine") or ""), []))
            if c is None:
                r.update(disponible=False, raison=raison)
            else:
                r.update(disponible=True, entite=c["id"], service=a.get("service"), donnees=a.get("donnees") or {})
        elif voie == "jarvis":
            r.update(disponible=True, demande=str(a.get("demande") or a.get("libelle") or "").replace("{nom}", nom))
        else:
            r.update(disponible=False, raison="se fait sur l'appareil lui-même")
        actions.append(r)
    pilotables = sum(1 for a in actions if a.get("disponible") and a["voie"] == "ha")
    voulu = (f.get("pilotage") or {}).get("niveau", "lecture")
    if voulu in ("pilotable", "partiel") and not pilotables and not any(a.get("disponible") for a in actions):
        niveau = "a_raccorder"
    elif voulu == "pilotable" and pilotables < sum(1 for a in actions if a["voie"] == "ha"):
        niveau = "partiel"
    else:
        niveau = voulu
    return {"id": f["id"], "nom": f.get("nom", f["id"]), "fabricant": f.get("fabricant", ""), "famille": f.get("famille", ""),
            "generique": bool(f.get("generique")), "annee": f.get("annee"), "resume": f.get("resume", ""),
            "modele_3d": f.get("modele_3d", ""), "niveau": niveau, "voies": (f.get("pilotage") or {}).get("voies", []),
            "note": (f.get("pilotage") or {}).get("note", ""), "raccorder": (f.get("pilotage") or {}).get("raccorder", ""),
            "actions": actions, "parametres": f.get("parametre", []), "caracteristiques": f.get("caracteristiques", {})}


def services_permis(domaine: str) -> set[str]:
    """Les services Home Assistant qu'au moins une fiche déclare (voie ha, non critique) pour ce domaine : la
    tablette n'appelle rien d'autre."""
    return {str(a.get("service")) for f in fiches().values() for a in f.get("action", [])
            if a.get("voie") == "ha" and a.get("domaine") == domaine and a.get("service") and not a.get("critique")}


def sommaire() -> list[dict[str, Any]]:
    """La bibliothèque entière, en bref (vue « Bibliothèque »)."""
    return [{"id": f["id"], "nom": f.get("nom", f["id"]), "fabricant": f.get("fabricant", ""), "famille": f.get("famille", ""),
             "categorie": f.get("categorie", "capteurs"), "generique": bool(f.get("generique")),
             "niveau": (f.get("pilotage") or {}).get("niveau", "lecture"), "photo": f.get("photo", ""),
             "resume": f.get("resume", "")} for f in sorted(fiches().values(), key=lambda f: (f.get("generique", False), f.get("nom", "")))]


def detail(ident: str) -> dict[str, Any] | None:
    """Une fiche seule (vue Bibliothèque) : sans appareil, son niveau est celui qu'elle DÉCLARE, pas « à raccorder »."""
    f = fiches().get(ident)
    if f is None:
        return None
    return resoudre(f, [], f.get("nom", ident)) | {"photo": f.get("photo", ""), "categorie": f.get("categorie", ""),
                                                   "niveau": (f.get("pilotage") or {}).get("niveau", "lecture"), "raccorder": ""}
