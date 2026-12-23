"""Espaces de travail (Lot 3, 19/12) : enregistrer la disposition des applis sous un nom, puis la rappeler.

Un fichier par espace dans ~/.local/share/jarvis/espaces/. Seulement : classe de l'appli, bureau, écran, place, état
(flottante, plein écran). Jamais de titre, d'adresse web ni de contenu.

- `relever(clients, ecrans)` : la disposition actuelle.
- `commandes(fenetres, clients, ecrans, bureaux)` : ce qu'il faut dire à Hyprland pour la retrouver. Les applis fermées
  sont signalées, jamais lancées ; une fenêtre déjà en place ne reçoit rien.
- Les fenêtres en mosaïque retrouvent leur bureau ; leur place dans la mosaïque, c'est Hyprland qui la calcule.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import unicodedata
from pathlib import Path
from typing import Any

DOSSIER = Path.home() / ".local/share/jarvis/espaces"
MAX_ESPACES, MAX_NOM, MAX_FENETRES = 12, 32, 60
_ID = re.compile(r"[a-z0-9-]{1,40}-[0-9a-f]{8}")


def classe(c: dict) -> str:
    """La classe de l'appli. Pour une appli web, le site seulement : « chrome-site__chemin-Profil » contient le chemin."""
    cls = str(c.get("class") or c.get("initialClass") or "").strip()
    return cls.split("__", 1)[0] if re.match(r"(chrome|chromium|brave|msedge)-", cls, re.I) else cls


def _bureau(c: dict) -> int:
    return int((c.get("workspace") or {}).get("id") or 0)


def _visibles(clients: list[dict], ignorer: set[str]) -> list[dict]:
    """Les applis des bureaux 1 à 10 ; ni l'interface, ni les bureaux cachés, ni les fenêtres épinglées ou groupées."""
    return [c for c in clients if isinstance(c, dict) and c.get("address") and c["address"] not in ignorer
            and 1 <= _bureau(c) <= 10 and c.get("mapped", True) and not c.get("hidden") and not c.get("pinned")
            and not c.get("grouped") and classe(c)]


def relever(clients: list[dict], ecrans: list[dict], ignorer: set[str] = frozenset(), pleins: dict[str, int] | None = None) -> list[dict]:
    """`pleins` : plein écran que l'interface a pris à une fenêtre le temps de s'afficher (adresse → mode)."""
    out = []
    for c in _visibles(clients, ignorer):
        e = next((e for e in ecrans if e["id"] == c.get("monitor")), None)
        (x, y), (l, h) = c["at"], c["size"]
        out.append({"classe": classe(c), "bureau": _bureau(c), "ecran": e["nom"] if e else "",
                    "x": x - (e["x"] if e else 0), "y": y - (e["y"] if e else 0), "l": l, "h": h,
                    "flottante": bool(c.get("floating")), "plein": int((pleins or {}).get(c["address"], c.get("fullscreen") or 0))})
    return sorted(out, key=lambda f: (f["bureau"], f["x"], f["y"]))[:MAX_FENETRES]


def _associer(fenetres: list[dict], clients: list[dict]) -> list[tuple[dict, dict | None]]:
    """Chaque place → une fenêtre ouverte de la même appli : d'abord celles déjà sur le bon bureau, puis la plus proche."""
    libres, choix = list(clients), {}
    for meme_bureau in (True, False):
        for i, f in enumerate(fenetres):
            if i in choix:
                continue
            possibles = [c for c in libres if classe(c) == f["classe"] and (not meme_bureau or _bureau(c) == f["bureau"])]
            if possibles:
                choix[i] = min(possibles, key=lambda c: abs(c["at"][0] - f["x"]) + abs(c["at"][1] - f["y"]))
                libres.remove(choix[i])
    return [(f, choix.get(i)) for i, f in enumerate(fenetres)]


def ouvertes(fenetres: list[dict], clients: list[dict], ignorer: set[str] = frozenset()) -> list[tuple[dict, bool]]:
    """Chaque place enregistrée, et si une fenêtre de cette appli est ouverte pour la prendre."""
    return [(f, c is not None) for f, c in _associer(fenetres, _visibles(clients, ignorer))]


def _dans(f: dict, e: dict) -> tuple[int, int, int, int]:
    """La place voulue, ramenée entière dans l'écran `e` (barres exclues), en coordonnées globales."""
    g, ht, d, b = e["reserve"]
    l, h = min(f["l"], e["l"] - g - d), min(f["h"], e["h"] - ht - b)
    x, y = min(max(f["x"], g), e["l"] - d - l), min(max(f["y"], ht), e["h"] - b - h)
    return e["x"] + x, e["y"] + y, l, h


def commandes(fenetres: list[dict], clients: list[dict], ecrans: list[dict], bureaux: dict[int, int],
              ignorer: set[str] = frozenset()) -> tuple[list[str], int, list[str]]:
    """→ (commandes Hyprland, applis retrouvées, classes absentes). `bureaux` : bureau → id de l'écran où il est."""
    cmds: list[str] = []
    n, absentes = 0, []
    for f, c in _associer(fenetres, _visibles(clients, ignorer)):
        if c is None:
            absentes.append(f["classe"])
            continue
        n += 1
        w, plein = f'window = "address:{c["address"]}"', int(c.get("fullscreen") or 0)
        if plein and plein != f["plein"]:
            cmds.append(f'hl.dsp.window.fullscreen({{ mode = "{"fullscreen" if plein >= 2 else "maximized"}", action = "unset", {w} }})')
        if _bureau(c) != f["bureau"]:
            cmds.append(f'hl.dsp.window.move({{ workspace = "{f["bureau"]}", follow = false, {w} }})')
        if bool(c.get("floating")) != f["flottante"]:
            cmds.append(f'hl.dsp.window.float({{ {w}, action = "{"enable" if f["flottante"] else "disable"}" }})')
        # L'écran où est le bureau aujourd'hui ; un bureau pas encore ouvert : l'écran enregistré, sinon l'écran actif.
        e = (next((e for e in ecrans if e["id"] == bureaux.get(f["bureau"])), None) or next((e for e in ecrans if e["nom"] == f["ecran"]), None)
             or next((e for e in ecrans if e.get("actif")), None) or (ecrans[0] if ecrans else None))
        if f["flottante"] and not f["plein"] and e:
            x, y, l, h = _dans(f, e)
            if list(c["size"]) != [l, h]:
                cmds.append(f'hl.dsp.window.resize({{ {w}, x = {l}, y = {h}, exact = true }})')
            if list(c["at"]) != [x, y] or list(c["size"]) != [l, h] or _bureau(c) != f["bureau"] or not c.get("floating"):
                cmds.append(f'hl.dsp.window.move({{ {w}, x = {x}, y = {y}, exact = true }})')
        if f["plein"] and plein != f["plein"]:
            cmds.append(f'hl.dsp.window.fullscreen({{ mode = "{"fullscreen" if f["plein"] >= 2 else "maximized"}", action = "set", {w} }})')
    return cmds, n, absentes


def _valide(d: Any) -> bool:
    return (isinstance(d, dict) and isinstance(d.get("nom"), str) and isinstance(d.get("fenetres"), list)
            and all(isinstance(f, dict) and isinstance(f.get("classe"), str) and isinstance(f.get("ecran"), str)
                    and isinstance(f.get("flottante"), bool) and all(type(f.get(k)) is int for k in ("bureau", "x", "y", "l", "h", "plein"))
                    and 1 <= f["bureau"] <= 10 and f["l"] > 0 and f["h"] > 0 for f in d["fenetres"]))


class Magasin:
    def __init__(self, dossier: Path = DOSSIER) -> None:
        self.dossier = dossier

    @staticmethod
    def _id(nom: str) -> str:
        cle = nom.casefold()
        lisible = unicodedata.normalize("NFKD", cle).encode("ascii", "ignore").decode()
        return (re.sub(r"[^a-z0-9]+", "-", lisible).strip("-") or "espace") + "-" + hashlib.sha256(cle.encode()).hexdigest()[:8]

    def lire(self, id_: str) -> dict | None:
        if not _ID.fullmatch(id_):
            return None
        try:
            d = json.loads((self.dossier / f"{id_}.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None
        return d if _valide(d) else None

    def liste(self) -> list[dict]:
        """[{id, nom, fenetres}], par nom ; un fichier abîmé est ignoré."""
        if not self.dossier.is_dir():
            return []
        tous = [{"id": p.stem, **d} for p in self.dossier.glob("*.json") if (d := self.lire(p.stem))]
        return sorted(tous, key=lambda d: d["nom"].casefold())

    def enregistrer(self, nom: str, fenetres: list[dict]) -> str:
        """Crée ou remplace l'espace `nom` ; ValueError (message pour l'écran) si ce n'est pas possible."""
        nom = " ".join("".join(ch if ch.isprintable() else " " for ch in nom).split())[:MAX_NOM].strip()
        if not nom:
            raise ValueError("Donne un nom à cet espace")
        if not fenetres:
            raise ValueError("Aucune appli ouverte à enregistrer")
        id_ = self._id(nom)
        if self.lire(id_) is None and len(self.liste()) >= MAX_ESPACES:
            raise ValueError(f"Déjà {MAX_ESPACES} espaces : supprimes-en un")
        self.dossier.mkdir(parents=True, exist_ok=True)
        tmp = self.dossier / f".{id_}.tmp"
        with open(os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w", encoding="utf-8") as fich:
            json.dump({"nom": nom, "fenetres": fenetres}, fich, ensure_ascii=False, indent=1)
        tmp.replace(self.dossier / f"{id_}.json")
        return id_

    def supprimer(self, id_: str) -> bool:
        if not _ID.fullmatch(id_):
            return False
        try:
            (self.dossier / f"{id_}.json").unlink()
            return True
        except OSError:
            return False
