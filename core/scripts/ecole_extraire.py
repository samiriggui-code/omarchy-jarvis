"""Programme de l'année par niveau (CE2, CM2, 6e), tiré des programmes officiels téléchargés.

Entrée : les PDF dans `~/jarvis-data/ecole/<niveau>/officiel/` (education.gouv.fr, éduscol ; journal : sources.json).
Sortie : `~/jarvis-data/ecole/<niveau>/programme.json` et `programme.md` (hors du dépôt).

    python scripts/ecole_extraire.py                  # écrit les trois programmes
    python scripts/ecole_extraire.py --objectifs      # seulement les objectifs de français et de maths (JSON, stdout)

- Français et mathématiques : objectifs d'apprentissage annuels extraits des tableaux (pdftotext -layout et -bbox).
- Autres matières : notions relevées à la main (`ecole_notions.py`), chacune VÉRIFIÉE dans le texte officiel (page).
- Chaque élément porte `source` : « officiel » (tiré du texte) ou « proposition » (répartition en périodes, préparation
  de la 6e) ; une proposition n'est jamais présentée comme officielle.
- Périodes : les cinq périodes de la zone C (calendrier officiel 2026-2027) ; 2027-2028 non publié → dates indicatives.

Aucun réseau. Utilise poppler (pdftotext).
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
import unicodedata
from datetime import date
from functools import cache
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))
import ecole_notions as N

BASE = Path.home() / "jarvis-data/ecole"
NIVEAUX = {
    "Cours préparatoire": "CP",
    "Cours élémentaire première année": "CE1",
    "Cours élémentaire deuxième année": "CE2",
    "Cours moyen première année": "CM1",
    "Cours moyen deuxième année": "CM2",
    "Sixième": "6e",
}
SOURCES = [
    ("ce2", "c2-francais-annexe3-BO41-2024.pdf", "français", "Français cycle 2, BO n°41 du 31/10/2024, annexe 3"),
    (
        "ce2",
        "c2-maths-annexe4-BO41-2024.pdf",
        "mathématiques",
        "Mathématiques cycle 2, BO n°41 du 31/10/2024, annexe 4",
    ),
    ("cm2", "c3-francais-BO16-2025.pdf", "français", "Français cycle 3, BO n°16 du 17/04/2025"),
    ("cm2", "c3-maths-BO16-2025.pdf", "mathématiques", "Mathématiques cycle 3, BO n°16 du 17/04/2025"),
]
_FIN = (".", ";", ",", ":", "?")
CODES = {
    "français": "fr",
    "mathématiques": "ma",
    "sciences": "sc",
    "histoire-géographie": "hg",
    "EMC": "emc",
    "anglais": "en",
    "EPS": "eps",
}
_AUTRE_NIVEAU = re.compile(r"\b(du|de|au|en) CP\b|\bCE1\b|\bCM1\b|cours moyen première", re.I)
_PERIODE = re.compile(r"(périodes? \d|\d(?:re|e|ère) période|premières? périodes?|dernière période)", re.I)


# ── texte des PDF ─────────────────────────────────────────────────────────────


@cache
def _texte(pdf: Path) -> str:
    return subprocess.run(["pdftotext", "-layout", str(pdf), "-"], capture_output=True, text=True, check=True).stdout


def _pages(pdf: Path) -> list[list[str]]:
    return [p.split("\n") for p in _texte(pdf).split("\f")]


def plier(s: str) -> str:
    """Minuscules, sans accents ni apostrophes typographiques, espaces réduits : pour chercher un motif."""
    s = unicodedata.normalize("NFKD", s.replace("’", "'").replace("œ", "oe").replace("Œ", "oe"))
    s = "".join(c for c in s if not unicodedata.combining(c)).lower()
    return re.sub(r"\s+", " ", s).strip()


@cache
def pages_pliees(cle: str) -> tuple[str, ...]:
    chemin, _ = N.DOCS[cle]
    if chemin.startswith("ocr:"):
        base = BASE / chemin[4:]
        fichiers = sorted(base.parent.glob(base.name + "-*.txt"))
        return tuple(plier(f.read_text(encoding="utf-8")) for f in fichiers)
    return tuple(plier(p) for p in _texte(BASE / chemin).split("\f"))


def page_de(cle: str, motif: str) -> int:
    """La page (1…) où se trouve le motif ; ValueError s'il n'y est pas."""
    m = plier(motif)
    for n, p in enumerate(pages_pliees(cle), 1):
        if m in p:
            return n
    raise ValueError(f"motif introuvable dans {cle} : {motif!r}")


# ── français et maths : objectifs annuels (tableaux « Objectifs d'apprentissage ») ──────────


def _tableaux_bbox(pdf: Path) -> list[list[str]]:
    """Colonne de gauche (objectifs) de chaque tableau « Objectifs / Exemples de réussite », via les coordonnées."""
    xml = subprocess.run(
        ["pdftotext", "-bbox-layout", str(pdf), "-"], capture_output=True, text=True, check=True
    ).stdout
    tableaux: list[list[str]] = []
    actif: list[str] | None = None
    limite = 0.0
    marge = 0.0
    for page in xml.split("<page ")[1:]:
        lignes = []
        for m in re.finditer(r'<line xMin="([\d.]+)" yMin="([\d.]+)" xMax="([\d.]+)"[^>]*>(.*?)</line>', page, re.S):
            mots = re.findall(r">([^<]*)</word>", m[4])
            lignes.append((float(m[2]), float(m[1]), float(m[3]), " ".join(mots)))
        lignes.sort()
        for _y, x0, _x1, t in lignes:
            if t.startswith("Objectifs d’apprentissage"):
                pos = page.find(t.split()[0] + "<")
                ex = re.search(r'xMin="([\d.]+)"[^>]*>Exemples<', page[pos : pos + 3000])
                actif = None
                if ex:
                    limite = float(ex[1]) - 8
                    marge = x0
                    actif = []
                    tableaux.append(actif)
                continue
            if actif is None or x0 >= limite or t.startswith(("Objectifs d’apprentissage", "Exemples de")):
                continue
            if x0 < marge - 1:
                actif = None
                continue
            if t.startswith("-") and x0 <= marge + 1:
                actif.append(t[1:].strip())
            elif actif and not t.startswith("En fin"):
                actif[-1] += " " + t
    return tableaux


def _titre(lignes: list[str], i: int) -> bool:
    s = lignes[i]
    if i > 0 and lignes[i - 1].strip() in NIVEAUX:
        return bool(s.strip()) and not s.startswith((" ", "-")) and len(s) <= 95
    if not s.strip() or s.startswith((" ", "-", "—")) or len(s) > 95 or s.rstrip().endswith(_FIN):
        return False
    return i == 0 or not lignes[i - 1].strip()


def _rubriques(txt: list[str]) -> set[str]:
    """Les rubriques du sommaire (lignes en retrait du début du document) : des noms de domaines sûrs."""
    return {ligne.strip() for ligne in txt[:120] if ligne.startswith("  ") and 3 < len(ligne.strip()) < 70}


def extraire(pdf: Path, matiere: str, doc: str) -> dict[str, list[dict[str, Any]]]:
    lignes: list[tuple[str, int]] = []
    for n, page in enumerate(_pages(pdf), 1):
        lignes += [(ligne, n) for ligne in page] + [("", n)]
    txt = [x[0] for x in lignes]
    rubriques = _rubriques(txt)
    out: dict[str, list[dict[str, Any]]] = {}
    bbox = iter(_tableaux_bbox(pdf))
    niveau = ""
    dernier = ""
    rubrique = ""
    i = 0
    while i < len(txt):
        s = txt[i].strip()
        if s in NIVEAUX:
            niveau = NIVEAUX[s]
        elif s.startswith("Cours moyen première et deuxième") or s == "Sixième":
            niveau = NIVEAUX.get(s, "")
        if i > 120 and s in rubriques and not txt[i].startswith(" "):
            rubrique = s
        if s.startswith("Objectifs d’apprentissage"):
            col = txt[i].find("Exemples")
            objs_bbox = next(bbox, []) if col > 0 else []
            if not niveau:
                i += 1
                continue
            domaine = ""
            for j in range(i - 1, max(i - 90, 0), -1):
                if _titre(txt, j) and txt[j].strip() not in NIVEAUX and not txt[j].startswith("Objectifs"):
                    domaine = txt[j].strip()
                    break
            if niveau == "6e" and rubrique and domaine.removesuffix(" (suite)") not in rubriques:
                domaine = rubrique  # 6e : tableaux « Connaissances et capacités attendues » → la rubrique du sommaire
            if domaine == dernier:
                domaine = f"{domaine} (suite)"
            dernier = domaine.removesuffix(" (suite)")
            objs: list[str] = list(objs_bbox)
            i += 1
            while i < len(txt):
                ligne = txt[i]
                if col > 0:
                    if ligne.strip().startswith("Objectifs d’apprentissage") or (
                        ligne.strip() and _titre(txt, i) and len(ligne) < col
                    ):
                        break
                else:
                    if not ligne.strip():
                        if txt[i + 1].strip() and txt[i + 1][:1].islower():
                            i += 1
                            continue
                        break
                    if ligne[:1].islower() and objs:
                        objs[-1] += " " + ligne.strip()
                    else:
                        objs.append(ligne.strip())
                i += 1
            if objs:
                out.setdefault(niveau, []).append(
                    {
                        "matiere": matiere,
                        "domaine": domaine,
                        "objectifs": objs,
                        "reference": {"doc": doc, "page": lignes[min(i, len(lignes) - 1)][1]},
                    }
                )
            continue
        i += 1
    return out


def tout() -> dict[str, list[dict[str, Any]]]:
    res: dict[str, list[dict[str, Any]]] = {}
    for dossier, fichier, matiere, doc in SOURCES:
        for niv, blocs in extraire(BASE / dossier / "officiel" / fichier, matiere, doc).items():
            res.setdefault(niv, []).extend(blocs)
    return res


def _citations(cle: str, niveau: str, matiere: str, motif: re.Pattern[str], n_max: int = 12) -> list[dict[str, Any]]:
    """Les lignes du texte officiel, dans la partie de ce niveau, qui répondent au motif (citées telles quelles)."""
    chemin, doc = N.DOCS[cle]
    out: list[dict[str, Any]] = []
    courant = ""
    vues = 0
    for n, page in enumerate(_pages(BASE / chemin), 1):
        for k, ligne in enumerate(page):
            vues += 1
            s = ligne.strip()
            if s in NIVEAUX and vues > 120:  # le sommaire (début du document) cite aussi les niveaux
                courant = NIVEAUX[s]
            if courant != niveau or len(s) < 30 or not motif.search(s) or _AUTRE_NIVEAU.search(s):
                continue
            gauche = re.split(r"\s{3,}", s)[0]
            suite = page[k + 1].strip() if k + 1 < len(page) else ""
            texte = gauche if gauche.endswith(".") or not suite else gauche + " " + re.split(r"\s{3,}", suite)[0]
            out.append(
                {"matiere": matiere, "texte": _court(texte, 240), "ref": {"doc": doc, "page": n}, "source": "officiel"}
            )
    return out[:n_max]


# ── assemblage du programme ───────────────────────────────────────────────────


def _court(s: str, n: int = 160) -> str:
    s = re.sub(r"\s+", " ", s).strip()
    return s if len(s) <= n else s[: s.rfind(" ", 0, n)].rstrip(",;:") + "…"


def _domaines(niveau: str, objectifs: dict[str, list[dict[str, Any]]]) -> dict[str, dict[str, list[dict[str, Any]]]]:
    """{matière: {domaine: [notions]}} : objectifs extraits (français, maths) puis notions relevées à la main."""
    out: dict[str, dict[str, list[dict[str, Any]]]] = {}
    for b in objectifs.get(niveau, []):
        dom = re.sub(r"\s*\(suite\)?$", "", b["domaine"]).strip() or b["matiere"]
        for o in b["objectifs"]:
            out.setdefault(b["matiere"], {}).setdefault(dom, []).append(
                {"libelle": _court(o), "ref": dict(b["reference"]), "source": "officiel"}
            )
    for niv, mat, dom, lib, cle, motif in N.NOTIONS:
        if niv == niveau:
            out.setdefault(mat, {}).setdefault(dom, []).append(
                {"libelle": lib, "ref": {"doc": N.DOCS[cle][1], "page": page_de(cle, motif)}, "source": "officiel"}
            )
    for mat, doms in out.items():
        k = 0
        for notions in doms.values():
            for x in notions:
                k += 1
                x["id"] = f"{niveau.lower()}-{CODES.get(mat, mat[:3])}-{k}"
    return out


def _periodes(annee: str) -> list[dict[str, Any]]:
    cal = N.CALENDRIER_ZONE_C.get(annee)
    if cal:
        return [
            {"numero": i, "debut": d, "fin": f, "vacances_apres": v, "source_dates": "officiel"}
            for i, (d, f, v) in enumerate(cal["periodes"], 1)
        ]
    return [
        {
            "numero": i,
            "debut": d,
            "fin": f,
            "source_dates": "proposition",
            "note": "calendrier 2027-2028 non publié : dates indicatives, à caler sur le calendrier officiel",
        }
        for i, (d, f) in enumerate(N.MOIS_INDICATIFS_2027, 1)
    ]


def _repartir(domaines: dict[str, dict[str, list[dict[str, Any]]]], periodes: list[dict[str, Any]]) -> None:
    """Proposition : dans chaque domaine, les notions sont étalées dans l'ordre du programme sur les cinq périodes ; un
    petit domaine (moins de notions que de périodes) commence à la période suivant celle du petit domaine d'avant."""
    for p in periodes:
        p.update(notions=[], source="proposition")
    n = len(periodes)
    decalage = 0
    for doms in domaines.values():
        for notions in doms.values():
            depart = 0
            if len(notions) < n:
                depart, decalage = decalage, (decalage + len(notions)) % n
            for i, x in enumerate(notions):
                periodes[(depart + i * n // len(notions)) % n]["notions"].append(x["id"])


def _preparer_6e(domaines: dict[str, dict[str, list[dict[str, Any]]]]) -> dict[str, Any]:
    cfg = N.PREPARER_6E
    ids = [x["id"] for mat, noms in cfg["domaines"].items() for dom in noms for x in domaines.get(mat, {}).get(dom, [])]
    vers_cm2 = re.compile(r"\b(au|du|en|le) CM2\b|cours moyen", re.I)
    citations = _citations("ma3", "6e", "mathématiques", vers_cm2, 8) + _citations("fr3", "6e", "français", vers_cm2, 4)
    return {
        "titre": "Préparer la 6e",
        "debut": cfg["debut"],
        "fin": cfg["fin"],
        "source": "proposition",
        "explication": "Notions de CM2 sur lesquelles le programme de 6e s'appuie directement (mêmes domaines "
        "dans le programme de 6e) : à consolider en fin d'année. Choix proposé, pas un texte officiel.",
        "notions": ids,
        "citations_officielles": citations,
    }


def programme(niveau: str, objectifs: dict[str, list[dict[str, Any]]]) -> dict[str, Any]:
    cfg = N.NIVEAUX[niveau]
    annee = str(cfg["annee"])
    domaines = _domaines(niveau, objectifs)
    periodes = _periodes(annee)
    _repartir(domaines, periodes)
    attendus = [
        {"matiere": m, "libelle": lib, "ref": {"doc": N.DOCS[c][1], "page": page_de(c, motif)}, "source": "officiel"}
        for niv, m, lib, c, motif in N.ATTENDUS
        if niv == niveau
    ]
    attendus += [
        {
            "matiere": m,
            "libelle": "Les objectifs d'apprentissage annuels de ce niveau (dans les nouveaux "
            "programmes, ils tiennent lieu d'attendus de fin d'année, éduscol 6910)",
            "ref": {"doc": N.DOCS[str(cfg[k])][1], "page": None},
            "source": "officiel",
        }
        for k, m in (("fr", "français"), ("ma", "mathématiques"))
    ]
    indices = _citations(str(cfg["fr"]), niveau, "français", _PERIODE) + _citations(
        str(cfg["ma"]), niveau, "mathématiques", _PERIODE
    )
    out: dict[str, Any] = {
        "niveau": niveau,
        "cycle": cfg["cycle"],
        "annee_scolaire": annee,
        "zone": "C",
        "genere_le": date.today().isoformat(),
        "note": cfg["note"],
        "avertissement": "« officiel » = tiré du texte (référence et page) ; « proposition » = choix de Jarvis "
        "(répartition en périodes, préparation de la 6e), à ajuster avec l'enseignant.",
        "matieres": [
            {"nom": m, "domaines": [{"nom": d, "notions": ns} for d, ns in doms.items()]}
            for m, doms in domaines.items()
        ],
        "attendus": attendus,
        "indices_periodes": indices,
        "periodes": periodes,
    }
    if niveau == "CM2":
        out["preparer_6e"] = _preparer_6e(domaines)
    return out


def en_markdown(p: dict[str, Any]) -> str:
    noms = {x["id"]: (m["nom"], x["libelle"]) for m in p["matieres"] for d in m["domaines"] for x in d["notions"]}
    lignes = [
        f"# Programme {p['niveau']} — {p['annee_scolaire']} (zone {p['zone']})",
        "",
        p["note"],
        "",
        f"_{p['avertissement']}_",
        "",
    ]
    for m in p["matieres"]:
        lignes.append(f"## {m['nom'][:1].upper() + m['nom'][1:]} (officiel)")
        for d in m["domaines"]:
            lignes.append(f"### {d['nom']}")
            lignes += [f"- {x['libelle']} _({x['ref']['doc']}, p. {x['ref']['page']})_" for x in d["notions"]]
        lignes.append("")
    lignes.append("## Attendus (officiel)")
    lignes += [f"- **{a['matiere']}** : {a['libelle']}" for a in p["attendus"]]
    lignes += ["", "## Périodes (répartition proposée)"]
    for per in p["periodes"]:
        lignes.append(f"### Période {per['numero']} : {per['debut']} → {per['fin']} (dates : {per['source_dates']})")
        lignes += [f"- {noms[i][0]} : {noms[i][1]}" for i in per["notions"]]
    if p.get("indices_periodes"):
        lignes += ["", "## Ce que le texte officiel dit des périodes"]
        lignes += [f"- {x['matiere']} : « {x['texte']} » _(p. {x['ref']['page']})_" for x in p["indices_periodes"]]
    if p.get("preparer_6e"):
        q = p["preparer_6e"]
        lignes += ["", f"## {q['titre']} ({q['debut']} → {q['fin']}, proposition)", q["explication"]]
        lignes += [f"- {noms[i][0]} : {noms[i][1]}" for i in q["notions"]]
        lignes += [
            f"- (officiel, programme de 6e) « {c['texte']} » _(p. {c['ref']['page']})_"
            for c in q["citations_officielles"]
        ]
    return "\n".join(lignes) + "\n"


def ecrire(base: Path = BASE) -> dict[str, int]:
    objectifs = tout()
    compte: dict[str, int] = {}
    for niveau in N.NIVEAUX:
        p = programme(niveau, objectifs)
        dossier = base / niveau.lower()
        dossier.mkdir(parents=True, exist_ok=True)
        (dossier / "programme.json").write_text(json.dumps(p, ensure_ascii=False, indent=1), encoding="utf-8")
        (dossier / "programme.md").write_text(en_markdown(p), encoding="utf-8")
        compte[niveau] = sum(len(d["notions"]) for m in p["matieres"] for d in m["domaines"])
    return compte


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--objectifs", action="store_true", help="seulement les objectifs extraits (JSON sur stdout)")
    a = ap.parse_args()
    if a.objectifs:
        print(json.dumps(tout(), ensure_ascii=False, indent=1))
    else:
        print(json.dumps(ecrire(), ensure_ascii=False))
