"""Les traducteurs (21/12) : un par mode Archify, des données neutres (`donnees.Donnees`) au candidat JSON que
`archify finalize <mode>` valide. Tout est calculé : aucun modèle, aucun réseau.

Chaque traducteur rend un candidat complet (schema_version, diagram_type, meta) ; `rendu.py` y pose le nom du fichier.
"""
from __future__ import annotations

import hashlib
import os
import re
from datetime import datetime
from typing import Any, Callable

from .donnees import GENRES_COMPOSANT, GENRES_ETAT, GENRES_EVENEMENT, Donnees, court

LABEL, SOUS, DETAIL = 38, 46, 600                      # les budgets de texte (ceux des illustrations du 21/12)
MAX_EVENEMENTS = 60                                    # une chronologie lisible
PAS_MESSAGE = 46                                       # séquence : l'écart vertical entre deux messages
_SUR = re.compile(r"^[a-zA-Z][a-zA-Z0-9_-]*$")
VERSIONS = {"lifecycle": 3}                            # la version de schéma qu'Archify exige, quand ce n'est pas 1
Y_PREMIER = 180                                        # séquence : Archify veut le premier message à y >= 160
LABEL_FLUX = 17                                        # flux de données : ce qui tient dans une boîte (112 px)
ECART_ETIQUETTE = 20                                   # flux de données : l'écart entre deux étiquettes voisines
LIGNES_FLUX = 5                                        # flux de données : Archify place au plus 5 lignes par colonne


class Ids:
    """Des identifiants sûrs pour Archify (^[a-zA-Z][a-zA-Z0-9_-]*$), uniques, stables pour une même clé."""

    def __init__(self) -> None:
        self._vus: set[str] = set()
        self._par_cle: dict[str, str] = {}

    def neuf(self, base: str) -> str:
        s = re.sub(r"[^a-zA-Z0-9_-]+", "_", base).strip("_-")[:40] or "n"
        if not s[0].isalpha():
            s = "n" + s
        if s in self._vus:
            s = f"{s[:30]}_{hashlib.sha1(base.encode()).hexdigest()[:6]}"
        while s in self._vus:
            s += "_"
        self._vus.add(s)
        return s

    def de(self, cle: str) -> str:
        if cle not in self._par_cle:
            if _SUR.match(cle) and len(cle) <= 48 and cle not in self._vus:   # déjà sûr : gardé tel quel
                self._vus.add(cle)
                self._par_cle[cle] = cle
            else:
                self._par_cle[cle] = self.neuf(cle)
        return self._par_cle[cle]


def _meta(d: Donnees, **plus: Any) -> dict[str, Any]:
    m: dict[str, Any] = {"title": court(d.titre, 40)}
    if d.sous_titre:
        m["subtitle"] = d.sous_titre
    m.update({"locale": "fr", "output": "page.html", "quality_profile": "standard", "feedback_links": False})
    m.update(plus)
    return m


def _doc(mode: str, d: Donnees, corps: dict[str, Any], **meta: Any) -> dict[str, Any]:
    c = {"schema_version": VERSIONS.get(mode, 1), "diagram_type": mode, "meta": _meta(d, **meta), **corps}
    if d.cartes:
        c["cards"] = d.cartes
    return c


def _commun(n: Any, sortie: dict[str, Any]) -> dict[str, Any]:
    if n.sous:
        sortie["sublabel"] = court(n.sous, SOUS)
    if n.detail:
        sortie["detail"] = court(n.detail, DETAIL)
    if n.fort:
        sortie["emphasis"] = True
    return sortie


# ── les modes ──────────────────────────────────────────────────────────────────────────────────────────────────────
def arbre(d: Donnees) -> dict[str, Any]:
    ids, noeuds = Ids(), []
    for n in d.noeuds:
        x: dict[str, Any] = {"id": ids.de(n.id), "label": court(n.label, LABEL)}
        if n.parent:
            x["parent"] = ids.de(n.parent)
        if n.sous:
            x["sublabel"] = court(n.sous, SOUS)
        if n.detail:
            x["detail"] = court(n.detail, DETAIL)
        if n.replie:
            x["collapsed"] = True
        if n.fort:
            x["emphasis"] = True
        noeuds.append(x)
    return _doc("tree", d, {"nodes": noeuds})


def erd(d: Donnees) -> dict[str, Any]:
    ids, entites = Ids(), []
    for n in d.noeuds:
        x: dict[str, Any] = {"id": ids.de(n.id), "label": court(n.label, LABEL)}
        if n.groupe:
            x["tag"] = court(n.groupe, 24)
        _commun(n, x)
        attrs = []
        for a in n.attributs:
            y: dict[str, Any] = {"name": a.nom}
            if a.type:
                y["type"] = a.type
            cles = [c for c in a.cle.split(",") if c]
            if cles:
                y["key"] = cles[0] if len(cles) == 1 else cles
            if "fk" in cles and a.ref:
                table, _, col = a.ref.partition(".")
                y["references"] = f"{ids.de(table)}.{col}"
            attrs.append(y)
        if attrs:
            x["attributes"] = attrs
        entites.append(x)
    relations = []
    for l in d.liens:
        r: dict[str, Any] = {"from": ids.de(l.de), "to": ids.de(l.vers),
                             "fromCardinality": "many" if l.plusieurs else "one", "toCardinality": "one"}
        if l.label:
            r["label"] = court(l.label, 30)
        if l.optionnel:
            r["fromOptional"] = True
        if l.detail:
            r["detail"] = court(l.detail, DETAIL)
        relations.append(r)
    corps: dict[str, Any] = {"entities": entites}
    if relations:
        corps["relationships"] = relations
    return _doc("erd", d, corps)


def _fuseau() -> str:
    lien = os.path.realpath("/etc/localtime")
    return lien.split("zoneinfo/", 1)[1] if "zoneinfo/" in lien else "UTC"


def chronologie(d: Donnees) -> dict[str, Any]:
    ids, voies = Ids(), {}
    for v, label in d.voies:
        voies[v] = ids.de(f"voie {v}")
    evts = sorted(d.evenements, key=lambda e: e.quand)[-MAX_EVENEMENTS:]
    sortie = []
    for e in evts:
        x: dict[str, Any] = {"id": ids.de(e.id), "at": datetime.fromtimestamp(e.quand).astimezone().isoformat(timespec="seconds"),
                             "title": court(e.titre, 60)}
        if e.detail:
            x["detail"] = court(e.detail, DETAIL)
        if e.voie in voies:
            x["lane"] = voies[e.voie]
        if e.genre in GENRES_EVENEMENT and e.genre != "default":
            x["kind"] = e.genre
        sortie.append(x)
    corps: dict[str, Any] = {"events": sortie, "layout": {"breaks": "auto"}}
    utiles = {e.voie for e in evts}
    if voies:
        corps["lanes"] = [{"id": voies[v], "label": court(label, 30)} for v, label in d.voies if v in utiles]
    return _doc("timeline", d, corps, evidence="observed", timezone=_fuseau())


def cycle_de_vie(d: Donnees) -> dict[str, Any]:
    ids = Ids()
    etats = []
    for n in d.noeuds:
        x: dict[str, Any] = {"id": ids.de(n.id), "type": n.genre if n.genre in GENRES_ETAT else "neutral",
                             "label": court(n.label, LABEL)}
        etats.append(_commun(n, x))
    transitions = []
    for l in d.liens:
        t: dict[str, Any] = {"from": ids.de(l.de), "to": ids.de(l.vers)}
        if l.label:
            t["label"] = court(l.label, 30)
        if l.detail:
            t["detail"] = court(l.detail, DETAIL)
        transitions.append(t)
    return _doc("lifecycle", d, {"mainPath": [ids.de(c) for c in d.chemin], "states": etats, "transitions": transitions})


def _regrouper(d: Donnees) -> tuple[list[Any], list[Any]]:
    """Au plus LIGNES_FLUX nœuds par colonne : au-delà, les derniers sont réunis en un nœud « + N autres » (leurs noms
    dans le détail) et leurs flux passent par lui, sans doublon. Rien n'est caché : le nombre et les noms restent."""
    from .donnees import Lien, Noeud

    noeuds, vers = [], {}
    par_etape: dict[int, list[Any]] = {}
    for n in d.noeuds:
        par_etape.setdefault(n.etape, []).append(n)
    for etape, liste in par_etape.items():
        if len(liste) <= LIGNES_FLUX:
            noeuds += liste
            continue
        gardes, reste = liste[: LIGNES_FLUX - 1], liste[LIGNES_FLUX - 1:]
        autres = Noeud(f"autres_{etape}", f"+ {len(reste)} autres", d.etapes[etape] if etape < len(d.etapes) else "",
                       ", ".join(n.label for n in reste), genre=reste[0].genre, etape=etape)
        noeuds += gardes + [autres]
        vers.update({n.id: autres.id for n in reste})
    liens, vus = [], set()
    for l in d.liens:
        de, a = vers.get(l.de, l.de), vers.get(l.vers, l.vers)
        if (de, a) in vus or de == a:
            continue
        vus.add((de, a))
        liens.append(Lien(de, a, l.label, l.detail))
    return noeuds, liens


def flux(d: Donnees) -> dict[str, Any]:
    ids, rangs = Ids(), {}
    noeuds_, liens_ = _regrouper(d)
    noeuds = []
    for n in noeuds_:
        rang = rangs.get(n.etape, 0)
        rangs[n.etape] = rang + 1
        label = court(n.label, LABEL_FLUX)
        x: dict[str, Any] = {"id": ids.de(n.id), "type": n.genre if n.genre in GENRES_COMPOSANT else "backend",
                             "label": label, "stage": n.etape, "row": rang}
        if label != n.label and not n.detail:          # le nom complet reste lisible au survol
            n.detail = n.label
        if n.groupe:
            x["tag"] = court(n.groupe, 24)
        noeuds.append(_commun(n, x))
    flots, freres = [], {}
    for l in liens_:
        freres.setdefault(l.de, []).append(l)
    for l in liens_:
        f: dict[str, Any] = {"from": ids.de(l.de), "to": ids.de(l.vers), "label": court(l.label or "→", 30)}
        groupe = freres[l.de]
        if len(groupe) > 1:                            # plusieurs flux d'un même nœud : leurs étiquettes s'écartent
            f["labelDy"] = round((groupe.index(l) - (len(groupe) - 1) / 2) * ECART_ETIQUETTE)
        if l.detail:
            f["detail"] = court(l.detail, DETAIL)
        flots.append(f)
    return _doc("dataflow", d, {"stages": [{"label": court(e, 24)} for e in d.etapes], "nodes": noeuds, "flows": flots})


def sequence(d: Donnees) -> dict[str, Any]:
    ids = Ids()
    acteurs = []
    for n in d.noeuds:
        x: dict[str, Any] = {"id": ids.de(n.id), "type": n.genre if n.genre in GENRES_COMPOSANT else "backend",
                             "label": court(n.label, LABEL)}
        acteurs.append(_commun(n, x))
    messages = []
    for i, l in enumerate(d.liens):
        m: dict[str, Any] = {"from": ids.de(l.de), "to": ids.de(l.vers), "y": Y_PREMIER + i * PAS_MESSAGE,
                             "label": court(l.label or "→", 40)}
        if l.detail:
            m["detail"] = court(l.detail, DETAIL)
        messages.append(m)
    return _doc("sequence", d, {"participants": acteurs, "messages": messages})


# mode → (nom Archify du type, libellé, traducteur)
TRADUCTEURS: dict[str, tuple[str, str, Callable[[Donnees], dict[str, Any]]]] = {
    "tree": ("tree", "arbre", arbre),
    "erd": ("erd", "schéma", erd),
    "timeline": ("timeline", "chronologie", chronologie),
    "lifecycle": ("lifecycle", "cycle de vie", cycle_de_vie),
    "dataflow": ("dataflow", "flux", flux),
    "sequence": ("sequence", "séquence", sequence),
}
