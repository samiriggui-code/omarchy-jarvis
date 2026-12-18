"""Découverte (cahier des charges §5.2, dernier point) : un nouveau logiciel ou un nouvel appareil est signalé, Jarvis
cherche le module qui le couvre déjà, sinon il propose d'en forger un (du TEXTE : aucun code n'est écrit tout seul).

D'où viennent les évènements (une ligne JSON par évènement, {type, nom, quand, source, …}) :
  - nouveau logiciel : le hook pacman `omarchy/hooks/jarvis-decouverte.hook` (root, après une installation) appelle
    `omarchy/bin/jarvis-decouverte-paquet`, qui écrit dans le dépôt système `/var/lib/jarvis/decouverte/` ; le hook
    Omarchy `post-update` (sans root) appelle le même script en mode utilisateur ;
  - nouvel appareil sur le réseau : le veilleur (`desktop/proactive.py`, `_check_network`) appelle `noter("appareil", …)`.
Les dépôts : `JARVIS_DECOUVERTE_DIR` (utilisateur, défaut ~/.local/state/jarvis/decouverte) et
`JARVIS_DECOUVERTE_SYSTEME` (défaut /var/lib/jarvis/decouverte) — fichier `evenements.jsonl` dans chacun.
"""
from __future__ import annotations

import json
import os
import re
import time
from pathlib import Path
from typing import Any
from jarvis_core.socle.util.texte import ascii_puis_minuscules

FICHIER = "evenements.jsonl"
LOGICIEL, APPAREIL = "logiciel", "appareil"

# Ce qui est déjà couvert : mot-clé (dans le nom, la description ou le fabricant) → module du registre (socle/registre/modules.py).
CONNUS: dict[str, str] = {
    "plex": "cinema", "freebox": "cinema", "infuse": "cinema", "netflix": "cinema", "androidtv": "cinema",
    "chromecast": "cinema", "docker": "systeme", "btop": "systeme",
    "spotify": "son", "vlc": "son", "mpv": "son", "pipewire": "son", "bluetooth": "son", "sonos": "son",
    "obsidian": "memoire", "mempalace": "memoire", "whatsapp": "messages", "thunderbird": "messages",
    "chromium": "mains", "firefox": "mains", "brave": "mains", "libreoffice": "bureautique", "onlyoffice": "bureautique",
    "homeassistant": "home_assistant", "hue": "home_assistant", "zigbee": "home_assistant", "shelly": "home_assistant",
    "tasmota": "home_assistant", "raspberry": "satellite_salon", "proliant": "cinema", "hewlett": "cinema",
    "github": "projets", "vscode": "projets", "code": "projets", "cursor": "sessions", "claude": "sessions",
    "hyprland": "omarchy", "omarchy": "omarchy",
}
# Ce qui n'a pas de module à attendre : bibliothèques, polices, téléphones.
SANS_MODULE = re.compile(r"^(lib|python-|perl-|ruby-|lua-|haskell-|rust-|go-|nodejs-|ttf-|otf-|noto-|xorg-|gst-|qt\d|gtk\d|"
                         r"kf\d|linux-firmware)|(-docs|-headers|-debug|-devel)$")
TELEPHONE = ("téléphone", "telephone", "tablette", "(randomised)", "apple", "samsung", "xiaomi", "oneplus", "pixel")
# Familles d'appareils ou de logiciels qui appellent une destination de Mark 1 (§5.2).
FAMILLES: list[tuple[tuple[str, ...], str, str]] = [
    (("bambu", "prusa", "creality", "octoprint", "klipper", "moonraker", "elegoo", "anycubic", "voron"), "atelier",
     "imprimante 3D"),
    (("hikvision", "reolink", "frigate", "dahua", "unifi protect", "ezviz", "camera", "caméra"), "securite", "caméra"),
    (("tesla", "renault", "peugeot", "obd", "mavlink", "dji", "drone"), "vehicules", "véhicule"),
    (("tp-link", "tplink", "netgear", "ubiquiti", "unifi", "mikrotik", "repeteur", "répéteur", "routeur", "deco"), "reseau",
     "équipement réseau"),
]


# ── Les dépôts d'évènements ──────────────────────────────────────────────────────────────────────────────────────────
def dossier_utilisateur() -> Path:
    return Path(os.environ.get("JARVIS_DECOUVERTE_DIR") or Path.home() / ".local/state/jarvis/decouverte")


def dossier_systeme() -> Path:
    return Path(os.environ.get("JARVIS_DECOUVERTE_SYSTEME") or "/var/lib/jarvis/decouverte")


def noter(type_: str, nom: str, *, source: str = "jarvis", **details: Any) -> dict[str, Any]:
    """Écrit un évènement « nouveau logiciel » / « nouvel appareil » dans le dépôt utilisateur."""
    evt = {"type": type_, "nom": str(nom)[:120], "quand": time.strftime("%Y-%m-%dT%H:%M:%S"), "source": source,
           **{k: str(v)[:200] for k, v in details.items() if v not in (None, "")}}
    d = dossier_utilisateur()
    d.mkdir(parents=True, exist_ok=True)
    with (d / FICHIER).open("a", encoding="utf-8") as f:
        f.write(json.dumps(evt, ensure_ascii=False) + "\n")
    return evt


def _lire(f: Path) -> list[dict[str, Any]]:
    try:
        lignes = f.read_text(encoding="utf-8").splitlines()
    except OSError:
        return []
    out = []
    for l in lignes[-500:]:
        try:
            e = json.loads(l)
        except ValueError:
            continue
        if isinstance(e, dict) and e.get("nom"):
            out.append(e)
    return out


def recents(n: int = 10) -> list[dict[str, Any]]:
    """Les n derniers évènements des deux dépôts, du plus ancien au plus récent."""
    tous = _lire(dossier_utilisateur() / FICHIER) + _lire(dossier_systeme() / FICHIER)
    return sorted(tous, key=lambda e: str(e.get("quand", "")))[-n:]


# ── La suggestion ────────────────────────────────────────────────────────────────────────────────────────────────────
def _plier(s: str) -> str:
    return ascii_puis_minuscules(s or "")


def _ident(s: str) -> str:
    s = re.sub(r"[^a-z0-9]+", "_", _plier(s)).strip("_")
    s = s if s[:1].isalpha() else f"m_{s}"
    return s[:32].rstrip("_") or "nouveau"


def _mots(texte: str) -> set[str]:
    return set(re.findall(r"[a-z0-9]+", _plier(texte)))


def _forges() -> list[tuple[str, set[str]]]:
    """Modules forgés (proposés ou signés) : (nom, mots de leur nom, titre et outils)."""
    try:
        from . import forge
    except Exception:  # noqa: BLE001
        return []
    out = []
    for nom in forge.modules_forges():
        e = forge.lire_etat(nom) or {}
        if e.get("statut") == "retire":
            continue
        man = e.get("manifeste") or {}
        out.append((nom, _mots(" ".join([nom, str(man.get("titre") or ""), str(man.get("module") or ""),
                                         *[o["nom"] for o in forge._outils_manifeste(man)]]))))
    return out


def suggerer(evt: dict[str, Any]) -> dict[str, Any]:
    """{couvert, module, texte, a_forger} : le module du registre (ou de la forge) qui couvre déjà ce logiciel ou cet
    appareil, sinon l'ébauche d'un module à forger (nom, destination, outil en lecture). Rien n'est écrit."""
    from jarvis_core.socle.registre.modules import modules

    type_ = str(evt.get("type") or LOGICIEL)
    nom = str(evt.get("nom") or "").strip()
    texte_evt = " ".join(str(evt.get(k) or "") for k in ("nom", "description", "fabricant", "vendor"))
    mots = _mots(texte_evt)
    quoi = "le logiciel" if type_ == LOGICIEL else "l'appareil"
    base = {"evenement": evt, "couvert": False, "module": None, "a_forger": None}

    if type_ not in (LOGICIEL, APPAREIL):
        return {**base, "texte": f"{nom} : {evt.get('description') or 'évènement noté'}, rien à proposer un par un."}
    if type_ == LOGICIEL and SANS_MODULE.search(_plier(nom)):
        return {**base, "texte": f"{nom} est une bibliothèque ou un composant du système : pas de module à prévoir."}
    if type_ == APPAREIL and any(t in _plier(texte_evt) for t in TELEPHONE):
        return {**base, "texte": f"{nom} ressemble à un téléphone ou une tablette : rien à piloter, je le note seulement."}

    # 1. Déjà couvert par un module du registre : table des mots connus, puis identifiants de modules et d'outils.
    par_id = {m.module: m for m in modules()}
    for mot, mod in CONNUS.items():
        if mot in mots and mod in par_id:
            m = par_id[mod]
            return {**base, "couvert": True, "module": m.module,
                    "texte": f"{quoi.capitalize()} {nom} est déjà couvert par le module {m.nom} ({', '.join(o.nom for o in m.outils[:4])})."}
    for mot in sorted(mots):                  # identifiants de modules seulement : les noms d'outils (« studio »…) trompent
        m = par_id.get(mot)
        if m is not None and len(mot) >= 4:
            return {**base, "couvert": True, "module": m.module,
                    "texte": f"{quoi.capitalize()} {nom} est déjà couvert par le module {m.nom}."}
    # 2. Déjà en forge.
    for fnom, fmots in _forges():
        if {x for x in mots if len(x) >= 4} & fmots:
            return {**base, "couvert": True, "module": f"forge:{fnom}",
                    "texte": f"Un module forgé, « {fnom} », couvre déjà {quoi} {nom} (voir forge etat)."}
    # 3. Sinon : l'ébauche d'un module à forger, en lecture seule.
    destination, famille = ("bureau", "logiciel") if type_ == LOGICIEL else ("maison", "appareil")
    plie = _plier(texte_evt)
    for cles, dest, fam in FAMILLES:
        if any((c in plie) if (" " in c or "-" in c) else (_plier(c) in mots) for c in cles):
            destination, famille = dest, fam
            break
    ident = _ident(nom.split("(")[0])
    ebauche = {"nom": ident, "destination": destination, "risque": "lecture",
               "outils": [{"nom": f"{ident}_etat", "risque": "lecture",
                           "role": f"lire l'état de {nom} et le montrer, sans rien y changer"}]}
    return {**base, "a_forger": ebauche,
            "texte": (f"Aucun module ne couvre encore {quoi} {nom} ({famille}). Je peux en forger un, en lecture seule : "
                      f"module « {ident} », destination {destination}, un outil « {ident}_etat » qui lit son état sans "
                      "rien changer. Je l'écris, je le teste dans le bac à sable, puis je vous le présente : il ne sera "
                      "chargé qu'après votre signature, de vive voix et face à la caméra.")}


__all__ = ["noter", "recents", "suggerer", "dossier_utilisateur", "dossier_systeme", "LOGICIEL", "APPAREIL"]
