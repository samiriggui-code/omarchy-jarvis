"""Le carnet de contacts (2/11) : qui joindre, et comment — repris de Cindy (`lizi-mcps/src/contacts/`), réécrit ici.

Une fiche : nom, surnoms (« maman », « Tonton Ali »), numéros, e-mails, groupe (famille, école, travail…), notes
courtes, et `proche` : la clé d'un proche de l'outil `people` quand la personne y est. Le carnet ne double pas `people` :
les proches (âge, relation, souvenirs, qui parle) y restent ; le carnet ne garde que les COORDONNÉES, et peut pointer
vers le proche. `resoudre` (« écris à maman ») rend la bonne fiche pour WhatsApp et les mails : gmail l'utilise quand
`to` n'est pas une adresse, whatsapp quand le nom donné n'est pas trouvé tel quel dans WhatsApp Web.

Données personnelles :
  - stockées HORS du dépôt : ~/.local/share/jarvis/contacts.json (fichier 0600, dossier 0700), écriture atomique ;
  - le journal ne garde que des compteurs (jamais un nom, un numéro, une adresse) ;
  - écriture refusée quand un enfant parle (ou pendant un dialogue avec une autre IA) ; la fusion et la suppression
    attendent l'accord du propriétaire dit à voix haute (owner_gate) ;
  - en mode tournage (privacy.confidential), numéros et adresses sont masqués à l'écran et dans ce qui est rendu au
    cerveau (sauf `resoudre`, dont l'adresse sert à écrire : elle n'est alors ni affichée ni à prononcer) ;
  - import et export vCard (.vcf) : un fichier de ~/Downloads (mêmes règles que lire_fichier), l'export y est écrit en 0600.
"""
from __future__ import annotations

import difflib
import json
import logging
import os
import quopri
import re
import secrets
import time
from pathlib import Path
from typing import Any

from claude_agent_sdk import tool

from jarvis_core.socle.util._proc import _child, _text
from jarvis_core.socle.util.texte import plier

logger = logging.getLogger("jarvis.brain.contacts")

FICHES_MAX = 10_000
NOTES_MAX = 300
VCF_MAX = 5 * 1024 * 1024
SEUIL_TROUVE = 0.6          # chercher : au-dessus, la fiche est proposée
SEUIL_SUR = 0.85            # resoudre : au-dessus, et seule à ce niveau, la fiche est retenue sans demander
_SYNONYMES = {"maman": "mere", "mere": "maman", "papa": "pere", "pere": "papa", "mamie": "grand-mere",
              "papi": "grand-pere", "papy": "grand-pere"}
CHAMPS = ("nom", "surnoms", "numeros", "emails", "groupe", "notes", "proche")


def chemin() -> Path:
    return Path.home() / ".local/share/jarvis/contacts.json"


# ── stockage ────────────────────────────────────────────────────────────────────────────────────────────────────────
def charger() -> dict[str, dict[str, Any]]:
    try:
        data = json.loads(chemin().read_text(encoding="utf-8"))
        fiches = data.get("fiches") if isinstance(data, dict) else None
        return {k: v for k, v in (fiches or {}).items() if isinstance(v, dict) and v.get("nom")}
    except (OSError, ValueError):
        return {}


def garder(fiches: dict[str, dict[str, Any]]) -> None:
    p = chemin()
    p.parent.mkdir(parents=True, exist_ok=True)
    try:
        p.parent.chmod(0o700)
    except OSError:
        pass
    tmp = p.with_name(f".contacts-{secrets.token_hex(4)}.tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump({"version": 1, "fiches": fiches}, f, ensure_ascii=False, indent=1)
    os.replace(tmp, p)
    p.chmod(0o600)


def _plier(s: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"[^a-z0-9@.+ -]+", " ", plier(str(s or "")))).strip()


def numero_normal(n: str) -> str:
    """Pour comparer : chiffres seuls, au format international (+33…) pour un numéro français à 10 chiffres."""
    t = re.sub(r"[^\d+]", "", str(n or ""))
    if t.startswith("00"):
        t = "+" + t[2:]
    if re.fullmatch(r"0\d{9}", t):
        t = "+33" + t[1:]
    return t


def _liste(v: Any) -> list[str]:
    if v is None:
        return []
    if isinstance(v, str):
        v = [v]
    vus, out = set(), []
    for x in v:
        x = str(x or "").strip()[:120]
        if x and x.lower() not in vus:
            vus.add(x.lower())
            out.append(x)
    return out[:20]


def _nettoyer(champs: dict[str, Any]) -> tuple[dict[str, Any], str]:
    """(champs valides, refus). Seuls les champs connus passent ; e-mails et numéros sont vérifiés."""
    out: dict[str, Any] = {}
    for k in CHAMPS:
        if k not in champs or champs[k] is None:
            continue
        v = champs[k]
        if k in ("surnoms", "numeros", "emails"):
            out[k] = _liste(v)
        else:
            out[k] = str(v).strip()[: NOTES_MAX if k == "notes" else 120]
    if "emails" in out:
        mauvais = [e for e in out["emails"] if not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", e)]
        if mauvais:
            return {}, f"adresse e-mail invalide ({len(mauvais)})"
    if "numeros" in out:
        if any(len(re.sub(r"\D", "", n)) < 3 for n in out["numeros"]):
            return {}, "numéro invalide"
    if "proche" in out and out["proche"]:
        from jarvis_core.modules.famille.personas import personas as P

        cle = P.find_person(out["proche"])
        if cle is None:
            return {}, f"aucun proche « {out['proche']} » dans people : crée-le d'abord (people upsert) ou laisse proche vide"
        out["proche"] = cle
    return out, ""


# ── recherche ───────────────────────────────────────────────────────────────────────────────────────────────────────
def _score(q: str, f: dict[str, Any], proches: set[str]) -> float:
    if f.get("proche") and f["proche"] in proches:
        return 1.0
    chiffres = re.sub(r"\D", "", q)
    if len(chiffres) >= 4 and any(chiffres in re.sub(r"\D", "", numero_normal(n)) or chiffres in re.sub(r"\D", "", n)
                                  for n in f.get("numeros", [])):
        return 1.0
    if "@" in q and any(q == _plier(e) for e in f.get("emails", [])):
        return 1.0
    meilleur = 0.0
    for nom in [f.get("nom", ""), *f.get("surnoms", [])]:
        n = _plier(nom)
        if not n:
            continue
        if n == q or _SYNONYMES.get(q) == n:
            return 1.0
        mots = n.split()
        if q in mots or (len(q) >= 3 and any(m.startswith(q) for m in mots)):
            meilleur = max(meilleur, 0.9)
        elif len(q) >= 3 and q in n:
            meilleur = max(meilleur, 0.8)
        r = max([difflib.SequenceMatcher(None, q, n).ratio(), *(difflib.SequenceMatcher(None, q, m).ratio() for m in mots)])
        meilleur = max(meilleur, r * 0.95)
    if len(q) >= 4 and any(q in _plier(e) for e in f.get("emails", [])):
        meilleur = max(meilleur, 0.85)
    return meilleur


def _proches(q: str) -> set[str]:
    """Les clés des proches de `people` que la demande désigne (nom, surnom ou relation : « maman »)."""
    try:
        from jarvis_core.modules.famille.personas import personas as P

        tous = P.people()
    except Exception:  # noqa: BLE001 — sans people, le carnet marche seul
        return set()
    voulus = {q, _SYNONYMES.get(q, q)}
    return {k for k, p in tous.items()
            if voulus & {_plier(p.get("name", "")), _plier(p.get("relation", "")), *(_plier(a) for a in p.get("aliases", []))}}


def chercher(requete: str, fiches: dict[str, dict[str, Any]] | None = None, limite: int = 10) -> list[tuple[float, str]]:
    fiches = charger() if fiches is None else fiches
    q = _plier(requete)
    if not q:
        return []
    proches = _proches(q)
    notes = sorted(((round(_score(q, f, proches), 3), k) for k, f in fiches.items()), reverse=True)
    return [(s, k) for s, k in notes if s >= SEUIL_TROUVE][:limite]


def resoudre(qui: str, canal: str = "") -> tuple[dict[str, Any] | None, list[dict[str, Any]], str]:
    """(fiche retenue, candidats si c'est ambigu, raison). Retenue seulement si elle est sûre ET seule à ce niveau, et
    qu'elle a de quoi joindre la personne par ce canal (mail : un e-mail ; whatsapp, telephone : un numéro ou un nom)."""
    fiches = charger()
    hits = chercher(qui, fiches, 5)
    surs = [(s, k) for s, k in hits if s >= SEUIL_SUR]
    if not hits:
        return None, [], f"personne ne correspond à « {qui} » dans le carnet"
    if len(surs) != 1 and not (surs and surs[0][0] == 1.0 and (len(surs) == 1 or surs[1][0] < 1.0)):
        return None, [fiches[k] for _, k in hits], "plusieurs fiches possibles : demande laquelle"
    f = fiches[surs[0][1]]
    if canal == "mail" and not f.get("emails"):
        return None, [f], f"la fiche « {f['nom']} » n'a pas d'adresse e-mail"
    if canal == "telephone" and not f.get("numeros"):
        return None, [f], f"la fiche « {f['nom']} » n'a pas de numéro"
    return f, [], ""


def adresse_pour(qui: str) -> tuple[str, str]:
    """Pour gmail : (adresse e-mail, raison du refus). L'adresse n'est rendue que si la fiche est sûre et seule."""
    if not str(qui or "").strip():
        return "", "destinataire manquant"
    f, cands, raison = resoudre(qui, "mail")
    if f is None:
        noms = ", ".join(c["nom"] for c in cands[:5])
        return "", f"« {qui} » n'est pas une adresse e-mail et le carnet ne tranche pas : {raison}" + (
            f" ({noms}) ; rappelle contacts resoudre ou donne l'adresse" if noms else " ; donne l'adresse")
    return f["emails"][0], ""


def noms_whatsapp(qui: str) -> list[str]:
    """Pour whatsapp, quand `qui` n'est pas trouvé tel quel : le nom et les surnoms de LA fiche sûre (sinon rien)."""
    f, _, _ = resoudre(qui, "whatsapp")
    if f is None:
        return []
    return [n for n in [f["nom"], *f.get("surnoms", [])] if _plier(n) != _plier(qui)]


# ── doublons et fusion ──────────────────────────────────────────────────────────────────────────────────────────────
def doublons(fiches: dict[str, dict[str, Any]]) -> list[list[str]]:
    """Groupes d'identifiants qui désignent sans doute la même personne : même numéro, même e-mail, ou même nom."""
    parent = {k: k for k in fiches}

    def racine(k: str) -> str:
        while parent[k] != k:
            k = parent[k]
        return k

    vus: dict[str, str] = {}
    for k, f in fiches.items():
        cles = [f"n:{numero_normal(n)}" for n in f.get("numeros", []) if len(numero_normal(n)) >= 6]
        cles += [f"e:{e.lower()}" for e in f.get("emails", [])]
        cles.append(f"m:{_plier(f['nom'])}")
        for c in cles:
            if c in vus:
                parent[racine(k)] = racine(vus[c])
            else:
                vus[c] = k
    groupes: dict[str, list[str]] = {}
    for k in fiches:
        groupes.setdefault(racine(k), []).append(k)
    return [sorted(g) for g in groupes.values() if len(g) > 1]


def fusion(fiches: dict[str, dict[str, Any]], garde: str, autres: list[str]) -> dict[str, Any]:
    f = dict(fiches[garde])
    for k in autres:
        o = fiches[k]
        for champ in ("surnoms", "numeros", "emails"):
            f[champ] = _liste([*f.get(champ, []), *o.get(champ, [])])
        if _plier(o["nom"]) != _plier(f["nom"]):
            f["surnoms"] = _liste([*f.get("surnoms", []), o["nom"]])
        for champ in ("groupe", "proche"):
            if not f.get(champ) and o.get(champ):
                f[champ] = o[champ]
        if o.get("notes") and o["notes"] not in f.get("notes", ""):
            f["notes"] = (f.get("notes", "") + " · " + o["notes"]).strip(" ·")[:NOTES_MAX]
    numeros, vus = [], set()
    for n in f.get("numeros", []):                       # même numéro écrit deux fois autrement : gardé une fois
        if numero_normal(n) not in vus:
            vus.add(numero_normal(n))
            numeros.append(n)
    f["numeros"] = numeros
    f["modifie"] = time.strftime("%Y-%m-%d")
    return f


# ── vCard ───────────────────────────────────────────────────────────────────────────────────────────────────────────
def _vcf_lignes(texte: str) -> list[str]:
    """Lignes logiques : repliement RFC (espace en début de ligne) et quoted-printable (« = » en fin de ligne)."""
    out: list[str] = []
    for brute in texte.replace("\r\n", "\n").replace("\r", "\n").split("\n"):
        if out and brute[:1] in (" ", "\t"):
            out[-1] += brute[1:]
        elif out and out[-1].endswith("=") and "QUOTED-PRINTABLE" in out[-1].split(":", 1)[0].upper():
            out[-1] = out[-1][:-1] + brute
        else:
            out.append(brute)
    return out


def _vcf_valeur(params: list[str], valeur: str) -> str:
    p = {x.split("=", 1)[0].upper(): (x.split("=", 1)[1] if "=" in x else "") for x in params}
    if p.get("ENCODING", "").upper() == "QUOTED-PRINTABLE" or "QUOTED-PRINTABLE" in p:
        valeur = quopri.decodestring(valeur.encode("latin-1", "replace")).decode(p.get("CHARSET") or "utf-8", "replace")
    return re.sub(r"\\([nN,;\\])", lambda m: "\n" if m.group(1) in "nN" else m.group(1), valeur)


def lire_vcf(texte: str) -> list[dict[str, Any]]:
    cartes, c = [], None
    for ligne in _vcf_lignes(texte):
        if ":" not in ligne:
            continue
        tete, valeur = ligne.split(":", 1)
        nom, *params = tete.split(";")
        nom = nom.split(".")[-1].upper()
        if nom == "BEGIN" and valeur.strip().upper() == "VCARD":
            c = {"nom": "", "n": "", "surnoms": [], "numeros": [], "emails": [], "groupe": "", "notes": ""}
            continue
        if c is None:
            continue
        if nom == "END":
            n = c.pop("n")
            c["nom"] = c["nom"] or n
            if c["nom"]:
                cartes.append(c)
            c = None
            if len(cartes) >= FICHES_MAX:
                break
            continue
        v = _vcf_valeur(params, valeur).strip()
        if nom == "FN":
            c["nom"] = v[:120]
        elif nom == "N":
            parts = (re.split(r"(?<!\\);", valeur) + [""] * 5)[:5]
            parts = [_vcf_valeur(params, x).strip() for x in parts]
            c["n"] = " ".join(x for x in (parts[1], parts[0]) if x)[:120]
        elif nom == "NICKNAME":
            c["surnoms"] += [x.strip() for x in v.split(",") if x.strip()]
        elif nom == "TEL" and v:
            c["numeros"].append(v[:40])
        elif nom == "EMAIL" and "@" in v:
            c["emails"].append(v[:120])
        elif nom == "CATEGORIES" and v and not c["groupe"]:
            c["groupe"] = v.split(",")[0].strip()[:60]
        elif nom == "NOTE":
            c["notes"] = v[:NOTES_MAX]
    return cartes


def _vcf_echapper(s: str) -> str:
    return str(s).replace("\\", "\\\\").replace("\n", "\\n").replace(",", "\\,").replace(";", "\\;")


def ecrire_vcf(fiches: dict[str, dict[str, Any]]) -> str:
    out = []
    for f in fiches.values():
        out += ["BEGIN:VCARD", "VERSION:3.0", f"FN:{_vcf_echapper(f['nom'])}", f"N:;{_vcf_echapper(f['nom'])};;;"]
        if f.get("surnoms"):
            out.append("NICKNAME:" + ",".join(_vcf_echapper(s) for s in f["surnoms"]))
        out += [f"TEL:{_vcf_echapper(n)}" for n in f.get("numeros", [])]
        out += [f"EMAIL:{_vcf_echapper(e)}" for e in f.get("emails", [])]
        if f.get("groupe"):
            out.append(f"CATEGORIES:{_vcf_echapper(f['groupe'])}")
        if f.get("notes"):
            out.append(f"NOTE:{_vcf_echapper(f['notes'])}")
        out.append("END:VCARD")
    return "\r\n".join(out) + "\r\n"


def importer(cartes: list[dict[str, Any]], fiches: dict[str, dict[str, Any]]) -> dict[str, int]:
    """Ajoute les cartes ; une carte qui a le numéro ou l'e-mail d'une fiche existante la complète (pas de doublon)."""
    n = {"ajoutees": 0, "completees": 0, "ignorees": 0}
    for c in cartes:
        champs, refus = _nettoyer({k: v for k, v in c.items() if v})
        if refus or not champs.get("nom"):
            n["ignorees"] += 1
            continue
        nums = {numero_normal(x) for x in champs.get("numeros", []) if len(numero_normal(x)) >= 6}
        mails = {e.lower() for e in champs.get("emails", [])}
        meme = next((k for k, f in fiches.items()
                     if nums & {numero_normal(x) for x in f.get("numeros", [])} or mails & {e.lower() for e in f.get("emails", [])}),
                    None)
        if meme:
            fiches[meme] = fusion({**fiches, "_carte": {**champs}}, meme, ["_carte"])
            n["completees"] += 1
        elif len(fiches) < FICHES_MAX:
            k = _nouvel_id(fiches)
            fiches[k] = {"id": k, "surnoms": [], "numeros": [], "emails": [], "groupe": "", "notes": "", **champs,
                         "cree": time.strftime("%Y-%m-%d")}
            n["ajoutees"] += 1
        else:
            n["ignorees"] += 1
    return n


def _nouvel_id(fiches: dict[str, Any]) -> str:
    while True:
        k = secrets.token_hex(4)
        if k not in fiches:
            return k


# ── rendu (masqué en tournage) ──────────────────────────────────────────────────────────────────────────────────────
def _tournage() -> bool:
    try:
        from jarvis_core.socle.securite.privacy import confidential

        return confidential()
    except Exception:  # noqa: BLE001
        return False


def _vue(f: dict[str, Any], masque: bool) -> dict[str, Any]:
    from jarvis_core.socle.securite.privacy import scrub_data

    v = {k: f.get(k) for k in ("id", *CHAMPS) if f.get(k)}
    if masque:
        if v.get("numeros"):
            v["numeros"] = ["•• •• •• " + re.sub(r"\D", "", n)[-2:] for n in v["numeros"]]
        if v.get("emails"):
            v["emails"] = ["•••@" + e.split("@")[-1] for e in v["emails"]]
        v.pop("notes", None)
    return scrub_data(v, hide_family=masque)


def _afficher(titre: str, fiches: list[dict[str, Any]], masque: bool) -> None:
    from jarvis_core.socle.util import ui_hook

    rows = []
    for f in fiches[:40]:
        v = _vue(f, masque)
        rows.append([v.get("nom", ""), ", ".join(v.get("surnoms", [])), ", ".join(v.get("numeros", [])),
                     ", ".join(v.get("emails", [])), v.get("groupe", "")])
    ui_hook.show("display", title=titre, mode="replace",
                 panels=[{"type": "table", "title": titre, "columns": ["Nom", "Surnoms", "Numéros", "E-mails", "Groupe"],
                          "rows": rows}])


def _vcf_chemin(fichier: str) -> tuple[Path | None, str]:
    from jarvis_core.modules.bureau.bureautique.fichiers_tools import resoudre as resoudre_fichier

    brut = str(fichier or "").strip()
    if brut and "/" not in brut:
        brut = f"~/Downloads/{brut}"
    p, refus = resoudre_fichier(brut)
    if p is None:
        return None, refus
    if p.suffix.lower() not in (".vcf", ".vcard"):
        return None, "il faut un fichier vCard (.vcf)"
    if p.stat().st_size > VCF_MAX:
        return None, "fichier vCard trop gros (5 Mo au plus)"
    return p, ""


ECRITURES = ("ajouter", "modifier", "supprimer", "fusionner", "importer", "exporter")
ACTIONS = ("liste", "chercher", "fiche", "resoudre", "doublons", *ECRITURES)


def executer(a: dict[str, Any]) -> tuple[str, bool]:
    """(texte rendu à Jarvis, erreur ?). Synchrone ; ne lève pas pour une demande invalide."""
    from jarvis_core.socle.securite import owner_gate

    action = str(a.get("action") or "")
    if action not in ACTIONS:
        return "action inconnue : " + ", ".join(ACTIONS), True
    if action in ECRITURES and _child():
        return "c'est un enfant qui parle : le carnet de contacts ne se modifie qu'avec papa ou maman.", True
    masque = _tournage()
    fiches = charger()
    logger.info("contacts · %s (%d fiches)", action, len(fiches))
    if action == "liste":
        groupe = _plier(a.get("groupe") or "")
        choix = [f for f in fiches.values() if not groupe or _plier(f.get("groupe", "")) == groupe]
        choix.sort(key=lambda f: _plier(f["nom"]))
        _afficher(f"Contacts{' · ' + str(a.get('groupe')) if groupe else ''}", choix, masque)
        groupes: dict[str, int] = {}
        for f in fiches.values():
            groupes[f.get("groupe") or "sans groupe"] = groupes.get(f.get("groupe") or "sans groupe", 0) + 1
        return json.dumps({"fiches": len(choix), "groupes": groupes,
                           "noms": [_vue(f, masque)["nom"] for f in choix[:100]]}, ensure_ascii=False), False
    if action in ("chercher", "resoudre"):
        q = str(a.get("requete") or "").strip()
        if not q:
            return "requete manquante (un nom, un surnom, « maman », un numéro…)", True
        if action == "chercher":
            hits = chercher(q, fiches)
            _afficher(f"Contacts · {q}", [fiches[k] for _, k in hits], masque)
            return json.dumps([{"score": s, **_vue(fiches[k], masque)} for s, k in hits], ensure_ascii=False) if hits \
                else f"personne ne correspond à « {q} »", False
        f, cands, raison = resoudre(q, str(a.get("canal") or ""))
        if f is None:
            return json.dumps({"retenue": None, "raison": raison, "candidats": [_vue(c, masque) for c in cands]},
                              ensure_ascii=False), True
        retenue = {k: f.get(k) for k in ("id", "nom", "numeros", "emails") if f.get(k)}
        note = (" Mode tournage : ne prononce ni le numéro ni l'adresse, et ne les affiche pas." if masque else "")
        return json.dumps({"retenue": retenue, "whatsapp": f["nom"], "mail": (f.get("emails") or [None])[0]},
                          ensure_ascii=False) + note, False
    if action == "fiche":
        f = fiches.get(str(a.get("id") or ""))
        if f is None:
            return "fiche introuvable (chercher d'abord : son id)", True
        _afficher(f["nom"], [f], masque)
        return json.dumps(_vue(f, masque), ensure_ascii=False), False
    if action == "doublons":
        groupes = doublons(fiches)
        return json.dumps({"groupes": [[_vue(fiches[k], masque) for k in g] for g in groupes]}, ensure_ascii=False) \
            if groupes else "aucun doublon dans le carnet", False
    if action == "ajouter":
        champs, refus = _nettoyer({k: a.get(k) for k in CHAMPS})
        if refus or not champs.get("nom"):
            return refus or "nom manquant", True
        if len(fiches) >= FICHES_MAX:
            return "carnet plein", True
        k = _nouvel_id(fiches)
        fiches[k] = {"id": k, "surnoms": [], "numeros": [], "emails": [], "groupe": "", "notes": "", **champs,
                     "cree": time.strftime("%Y-%m-%d")}
        garder(fiches)
        semblables = [g for g in doublons(fiches) if k in g]
        return f"fiche ajoutée (id {k})" + (" ; elle ressemble à une fiche existante : contacts doublons" if semblables else ""), False
    if action == "modifier":
        k = str(a.get("id") or "")
        if k not in fiches:
            return "fiche introuvable (chercher d'abord : son id)", True
        champs, refus = _nettoyer({c: a.get(c) for c in CHAMPS if c in a})
        if refus:
            return refus, True
        fiches[k] = {**fiches[k], **champs, "modifie": time.strftime("%Y-%m-%d")}
        garder(fiches)
        return f"fiche {k} modifiée ({', '.join(champs) or 'rien'})", False
    if action == "supprimer":
        k = str(a.get("id") or "")
        if k not in fiches:
            return "fiche introuvable", True
        if refus := owner_gate.require("contacts_supprimer", k, what=f"la suppression de la fiche « {fiches[k]['nom']} »"):
            return refus, True
        del fiches[k]
        garder(fiches)
        return "fiche supprimée", False
    if action == "fusionner":
        k = str(a.get("id") or "")
        autres = [x for x in _liste(a.get("avec")) if x != k]
        if k not in fiches or not autres or any(x not in fiches for x in autres):
            return "id (la fiche gardée) et avec (les fiches à y fondre) : des id existants (contacts doublons)", True
        if refus := owner_gate.require("contacts_fusion", k, *sorted(autres),
                                       what=f"la fusion de {len(autres) + 1} fiches en « {fiches[k]['nom']} »"):
            return refus, True
        fiches[k] = fusion(fiches, k, autres)
        for x in autres:
            del fiches[x]
        garder(fiches)
        return f"{len(autres) + 1} fiches fusionnées en une (id {k})", False
    if action == "importer":
        p, refus = _vcf_chemin(str(a.get("fichier") or ""))
        if p is None:
            return refus, True
        try:
            cartes = lire_vcf(p.read_text(encoding="utf-8", errors="replace"))
        except OSError as exc:
            return f"lecture impossible : {type(exc).__name__}", True
        n = importer(cartes, fiches)
        garder(fiches)
        logger.info("contacts · import : %d ajoutées, %d complétées, %d ignorées", n["ajoutees"], n["completees"], n["ignorees"])
        return (f"{len(cartes)} cartes lues : {n['ajoutees']} fiches ajoutées, {n['completees']} complétées (même numéro ou "
                f"e-mail), {n['ignorees']} ignorées. Le carnet a {len(fiches)} fiches.") + (
            " Des doublons possibles : contacts doublons." if doublons(fiches) else ""), False
    # exporter
    dest = Path.home() / "Downloads" / f"contacts-jarvis-{time.strftime('%Y%m%d')}.vcf"
    dest.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(dest, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        f.write(ecrire_vcf(fiches))
    return f"{len(fiches)} fiches exportées dans ~/Downloads/{dest.name} (lisible par toi seul)", False


@tool(
    "contacts",
    "Le carnet de contacts : qui joindre et comment (numéros, e-mails). Fiche = nom, surnoms (« maman »), numeros, "
    "emails, groupe (famille, école, travail…), notes courtes, proche (le nom d'un proche de people quand la personne "
    "y est : âge, relation et souvenirs restent dans people, jamais ici). action : liste (`groupe` facultatif) ; "
    "chercher `requete` (nom approximatif, surnom, numéro) ; fiche `id` ; resoudre `requete` + `canal` (whatsapp, mail, "
    "telephone) pour « écris à maman » : rend LA fiche si elle est sûre, sinon les candidats — demande alors laquelle, "
    "n'en choisis jamais une au hasard (gmail et whatsapp s'en servent déjà seuls quand le nom n'est pas une adresse ou "
    "n'est pas trouvé) ; ajouter (nom + champs) ; modifier `id` + champs à remplacer ; doublons ; fusionner `id` (gardée) "
    "+ `avec` (ids à y fondre) et supprimer `id` : avec l'accord du propriétaire dit à voix haute (rappelle avec les "
    "mêmes paramètres après son « oui ») ; importer `fichier` (.vcf de ~/Downloads, un export du téléphone) ; exporter "
    "(vers ~/Downloads). Données personnelles : ne lis jamais un numéro ou une adresse à voix haute sans qu'on te le "
    "demande ; un enfant ne modifie pas le carnet.",
    {"type": "object", "properties": {
        "action": {"type": "string", "enum": list(ACTIONS)},
        "requete": {"type": "string"}, "canal": {"type": "string", "enum": ["whatsapp", "mail", "telephone"]},
        "id": {"type": "string"}, "avec": {"type": "array", "items": {"type": "string"}},
        "nom": {"type": "string"}, "surnoms": {"type": "array", "items": {"type": "string"}},
        "numeros": {"type": "array", "items": {"type": "string"}}, "emails": {"type": "array", "items": {"type": "string"}},
        "groupe": {"type": "string"}, "notes": {"type": "string", "maxLength": NOTES_MAX}, "proche": {"type": "string"},
        "fichier": {"type": "string"}},
     "required": ["action"], "additionalProperties": False},
)
async def contacts(a: dict[str, Any]) -> dict[str, Any]:
    import asyncio

    texte, erreur = await asyncio.to_thread(executer, a)
    return _text(texte, error=erreur)


CONTACTS_TOOLS = [contacts]

__all__ = ["CONTACTS_TOOLS", "adresse_pour", "chemin", "chercher", "doublons", "lire_vcf", "noms_whatsapp", "resoudre"]
