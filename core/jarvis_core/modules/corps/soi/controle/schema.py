"""Le schéma d'un point du check, dessiné par Archify (la compétence des illustrations du graphe) et gardé sur disque : le même
dessin n'est fabriqué qu'une fois. Un point sans schéma à lui reçoit le chemin court : Jarvis → le point → ce qui a été vu."""
from __future__ import annotations

import hashlib
import json
import os
import re
import subprocess
import tempfile
from typing import Any

from jarvis_core.modules.corps.interface import dessin

CACHE = dessin.DIAGRAMS / "controle"
Boite = tuple[str, str, str, str]                      # id, type Archify, nom, précision
Fleche = tuple[str, str, str, str]                     # de, vers, mot, variante

SCHEMAS: dict[str, tuple[tuple[Boite, ...], tuple[Fleche, ...]]] = {
    "alertes": ((("j", "backend", "Jarvis", "Détecte la panne"), ("n", "messagebus", "Envoi", "L'alerte part"),
                 ("s", "external", "Serveur d'alertes", "Ne répond plus"), ("t", "frontend", "Téléphone", "Ne reçoit rien")),
                (("j", "n", "alerte", "emphasis"), ("n", "s", "délai dépassé", "security"), ("s", "t", "coupé", "dashed"))),
    "temperature": ((("f", "cloud", "Profil d'énergie", "Règle la vitesse"), ("i", "frontend", "Interface 3D", "Tourne en continu"),
                     ("c", "backend", "Processeur", "Chauffe"), ("v", "external", "Ventilateur", "Évacue la chaleur"), ("s", "security", "Seuil d'alerte", "Dépassé")),
                    (("f", "c", "pousse", "emphasis"), ("i", "c", "charge", "emphasis"), ("c", "v", "chaleur", ""), ("c", "s", "dépassé", "security"))),
    "inconnus": ((("b", "backend", "Balayage", "Tous les appareils"), ("c", "database", "Appareils connus", "Déjà nommés"),
                  ("i", "external", "Inconnus", "À reconnaître"), ("s", "security", "Votre décision", "À vous ou intrus")),
                 (("b", "c", "reconnu", "emphasis"), ("b", "i", "jamais nommé", "security"), ("i", "s", "question", "dashed"))),
    "pi": ((("j", "backend", "Jarvis", "Sur le ProDesk"), ("v", "cloud", "Adresse réglée", "Ne passe plus"), ("m", "external", "Réseau maison", "Fonctionne"),
            ("p", "frontend", "Pi", "Allumé, il répond")),
           (("j", "v", "cherche ici", "security"), ("v", "p", "coupé", "dashed"), ("j", "m", "à utiliser", "emphasis"), ("m", "p", "répond", "emphasis"))),
    "travail": ((("l", "frontend", "Dossier de Jarvis", "Travail en cours"), ("b", "database", "Branche", "À ranger"), ("g", "cloud", "GitHub", "Copie sûre")),
                (("l", "b", "à ranger", "security"), ("b", "g", "à pousser", "dashed"))),
}
PAR_CODE = {"LIE-1": "alertes", "MAC-1": "temperature", "RES-2": "inconnus", "ATE-1": "travail"}


def _candidat(cle: str, nom: str, constat: str) -> dict[str, Any]:
    boites, fleches = SCHEMAS.get(cle) or (
        (("j", "backend", "Jarvis", "Fait le contrôle"), ("p", "external", nom[:26], "Le point vérifié"), ("r", "security", "Constat", constat[:44])),
        (("j", "p", "lit", "emphasis"), ("p", "r", "résultat", "security")))
    return {"schema_version": 1, "diagram_type": "architecture", "layout": {"mode": "auto"},
            "meta": {"title": nom, "locale": "fr", "output": "schema.html", "quality_profile": "standard"},
            "components": [{"id": i, "type": t, "label": a, "sublabel": b} for i, t, a, b in boites],
            "connections": [{"from": a, "to": b, "label": m, **({"variant": v} if v else {})} for a, b, m, v in fleches]}


def chemin(code: str, nom: str, constat: str, *, genre: str = "") -> dict[str, Any]:
    """Le même schéma, en données : des boîtes et des liens, le lien « security » étant celui qui casse."""
    c = _candidat(genre or PAR_CODE.get(code, ""), nom, constat)
    return {"boites": [{"id": b["id"], "nom": b["label"], "quoi": b["sublabel"]} for b in c["components"]],
            "liens": [{"de": x["from"], "vers": x["to"], "mot": x.get("label", ""), "casse": x.get("variant") == "security",
                       "coupe": x.get("variant") == "dashed"} for x in c["connections"]]}


def _alleger(svg: str) -> str:
    """Sans la police embarquée (120 Ko) ni la légende du bas : la carte est petite, et les couleurs se lisent seules."""
    svg = re.sub(r"@font-face\s*{[^}]*}", "", svg)
    m = re.search(r'viewBox="0 0 (\d+) (\d+)"', svg)
    if m:
        w, h = int(m[1]), int(m[2])
        svg = svg.replace(m[0], f'viewBox="0 20 {w} {h - 70}"', 1).replace(f'width="{w}" height="{h}"', f'width="{w}" height="{h - 70}"', 1)
    return svg


def dessiner(code: str, nom: str, constat: str, *, theme: str = "dark", genre: str = "") -> str:
    """Le SVG du point. Lève RuntimeError si Archify manque ou refuse : la page le dit."""
    theme = theme if theme in ("dark", "light") else "dark"
    candidat = _candidat(genre or PAR_CODE.get(code, ""), nom, constat)
    cle = hashlib.sha256(json.dumps(candidat, sort_keys=True).encode()).hexdigest()[:16]
    fichier = CACHE / f"{cle}-{theme}.svg"
    if not fichier.is_file():
        dessin._verifier_archify()  # noqa: SLF001 — même version figée que les illustrations
        CACHE.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(prefix="jarvis-controle-") as tmp:
            with open(f"{tmp}/c.json", "w", encoding="utf-8") as f:
                json.dump(candidat, f, ensure_ascii=False)
            p = subprocess.run([dessin._node(), str(dessin.ARCHIFY), "export-svg", "architecture", f"{tmp}/c.json", f"{tmp}/s", "--theme", "both",  # noqa: SLF001
                                "--quality", "standard", "--json"], capture_output=True, text=True, timeout=90, cwd=tmp, env={**os.environ, **dessin._ENV})  # noqa: SLF001
            for t in ("dark", "light"):
                try:
                    svg = _alleger(open(f"{tmp}/s-{t}.svg", encoding="utf-8").read())
                except OSError as exc:
                    raise RuntimeError(f"Archify a refusé le schéma : {(p.stdout or p.stderr)[-160:]}") from exc
                (CACHE / f"{cle}-{t}.svg").write_text(svg, encoding="utf-8")
    return fichier.read_text(encoding="utf-8")
