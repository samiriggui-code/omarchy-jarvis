"""Lecture pure des sources de la veille. Aucun fichier, aucun réseau : on leur donne déjà le texte."""

from __future__ import annotations

import hashlib
import re
from typing import Any

_SSH = re.compile(r"Failed password|Invalid user|authentication failure|Failed publickey", re.I)
_ZEEK = re.compile(r"Beacon|SQL_Injection|Scan::|LongConn", re.I)


def empreinte(*parts: str) -> str:
    return hashlib.sha256("|".join(parts).encode()).hexdigest()[:16]


def signal(source: str, type_: str, cible: str, brut: str, quand: str = "") -> dict[str, str]:
    brut = " ".join(brut.split())[:240]
    return {"source": source, "type": type_, "cible": cible[:120], "quand": quand[:40], "brut_resume": brut,
            "empreinte": empreinte(source, type_, cible, brut)}


def distance(a: str, b: str) -> int:
    """Écart d'édition, plafonné : au-delà de 2, les noms ne se ressemblent pas."""
    if abs(len(a) - len(b)) > 2:
        return 3
    prev = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        cur = [i]
        for j, cb in enumerate(b, 1):
            cur.append(min(prev[j] + 1, cur[-1] + 1, prev[j - 1] + (ca != cb)))
        prev = cur
    return prev[-1]


def ressemble(nom: str, domaine: str) -> bool:
    """Un nom de certificat qui imite un domaine, sans être lui ni un de ses sous-domaines."""
    a, b = nom.lower().strip().rstrip("."), domaine.lower().strip().rstrip(".")
    if not a or not b or a == b or a.endswith("." + b):
        return False
    if a.split(".")[-1] != b.split(".")[-1]:
        return False
    return 0 < distance(a, b) <= 2


def confusables(domaine: str) -> list[str]:
    """Quelques noms proches, au plus six : de quoi interroger les certificats sans tout essayer."""
    label, _, reste = domaine.lower().partition(".")
    if not label or not reste:
        return []
    echanges = {"o": "0", "l": "1", "i": "1", "e": "3", "a": "4", "s": "5"}
    vus: list[str] = []
    for i, ch in enumerate(label):
        if ch in echanges and len(vus) < 6:
            vus.append(f"{label[:i]}{echanges[ch]}{label[i + 1:]}.{reste}")
    return vus


def inconnus(vus: list[dict[str, str]], connus: set[str]) -> list[dict[str, str]]:
    """Un signal par adresse matérielle jamais notée. `vus` : mac, nom."""
    rendus = []
    for v in vus:
        mac = str(v.get("mac") or "").upper()
        if not mac or mac in connus:
            continue
        nom = str(v.get("nom") or "appareil sans nom")
        rendus.append(signal("Réseau maison", "appareil", nom, f"Appareil jamais vu : {nom} ({mac})"))
    return rendus


def journaux(lignes: list[str]) -> list[dict[str, str]]:
    """Un signal par échec d'ouverture de session. La cible est l'hôte nommé dans la ligne, sinon « ssh »."""
    rendus = []
    for ligne in lignes:
        if not _SSH.search(ligne):
            continue
        m = re.search(r"from (\S+)", ligne) or re.search(r"\b(\d{1,3}(?:\.\d{1,3}){3})\b", ligne)
        cible = m.group(1) if m else "ssh"
        rendus.append(signal("Journaux du serveur", "ssh", cible, ligne[-180:]))
    return rendus


def certificats(noms: list[str], domaines: list[str]) -> list[dict[str, str]]:
    rendus = []
    for nom in noms:
        for domaine in domaines:
            if ressemble(nom, domaine):
                rendus.append(signal("Certificats publics", "certificat", nom, f"Certificat pour {nom}, proche de {domaine}"))
                break
    return rendus


def failles(catalogue: list[dict[str, Any]], dependances: set[str]) -> list[dict[str, str]]:
    """Une faille du catalogue dont le produit est une dépendance. `catalogue` : product, name, cve."""
    connus = {d.lower() for d in dependances if d}
    rendus = []
    for item in catalogue:
        produit = str(item.get("product") or "")
        if not produit or produit.lower() not in connus:
            continue
        cve = str(item.get("cve") or "")
        nom = str(item.get("name") or produit)
        rendus.append(signal("Catalogue KEV", "faille", produit, f"{cve} {nom}".strip()))
    return rendus


def zeek(lignes: list[str]) -> list[dict[str, str]]:
    rendus = []
    for ligne in lignes:
        if not _ZEEK.search(ligne):
            continue
        rendus.append(signal("Zeek et RITA", "reseau", "un poste du réseau", ligne[-180:]))
    return rendus


def fuites(trouvailles: list[dict[str, str]]) -> list[dict[str, str]]:
    """`trouvailles` déjà lues : adresse, nom (de la fuite), date. Jamais un mot de passe."""
    return [signal("Base de fuites", "fuite", t.get("adresse") or "adresse",
                   f"Vue dans une fuite : {t.get('nom') or 'sans nom'} ({t.get('date') or ''})".strip())
            for t in trouvailles if t.get("adresse")]
