"""La fiche de chaque appareil de Jarvis (Paramètres › Appareils, GET /appareils) : qui il est, s'il est là, ce qu'il
annonce savoir faire, ce que Jarvis peut en faire EN CE MOMENT, et ses réglages.

Les sources restent celles du reste de Jarvis, rien n'est recopié :
  - le registre (`devices.py`) et les appareils appairés (`tablette.py`) disent qui existe et ce qu'il annonce ;
  - `POUVOIRS` relie chaque possibilité à l'outil et à l'action qui l'exécutent (le test vérifie qu'ils existent) ; son
    niveau de risque vient du manifeste du module, et une possibilité indisponible dit pourquoi ;
  - la bibliothèque de la maison (`bibliotheque.py`) donne la fiche technique, par lien exact : le modèle que
    l'appareil annonce lui-même, jamais une ressemblance de noms.

Lecture seule, sans sonde vers les satellites (seulement `adb devices` sur ce PC). Jamais d'adresse ni de jeton.
"""
from __future__ import annotations

import asyncio
import logging
import time
from pathlib import Path
from typing import Any
from jarvis_core.socle.util.texte import cle_alnum

logger = logging.getLogger("jarvis.fiches_appareils")

FAMILLES = {"tablet": "Tablette", "phone": "Téléphone", "raspberry_pi": "Satellite", "nuc": "PC de Jarvis",
            "pc_client": "PC", "browser": "Navigateur", "vps": "Serveur distant"}
CAPACITES = {"audio.input": "Micro", "microphone.input": "Micro", "audio.output": "Haut-parleur",
             "speaker.output": "Haut-parleur", "display": "Écran", "screen.display": "Écran", "camera.capture": "Caméra",
             "battery.level": "Batterie", "apps.launch": "Ouvrir ses applications", "gpu.compute": "Carte graphique",
             "freebox.player": "Lecteur Freebox", "gateway.mcp": "Passerelle des sessions Claude"}
FICHE_PI_SALON = "raspberry_pi_3"       # le Pi du salon : le lien est déclaré, le Pi n'annonce pas son modèle
DMI = Path("/sys/class/dmi/id/product_name")


def _p(groupe: str, libelle: str, detail: str = "", **k: Any) -> dict[str, Any]:
    return {"groupe": groupe, "libelle": libelle, "detail": detail, **k}


_APPLICATION = (
    _p("Conversation", "L'écouter et lui répondre", "« Hey Jarvis », le bouton ou le texte : la réponse sort sur cet appareil.",
       module="android", niveau="action", exige=("audio.input", "audio.output")),
    _p("Écran", "Afficher l'orbe et l'interface", module="android", niveau="lecture", exige=("display",)),
    _p("Écran", "Afficher le cockpit Maison", "Les appareils de la maison et leurs commandes, sur son écran.",
       module="android", niveau="action", exige=("display",)),
    _p("Caméra", "Voir par sa caméra", exige=("camera.capture",), module="android", niveau="lecture",
       prevu="Pas encore : la page de l'appareil n'ouvre que le micro."),
    _p("Application Jarvis", "Lire son état", "Connexion, batterie, micro, version de l'application.",
       outil="tablette", action="etat", niveau="lecture", connexion=False),
    _p("Application Jarvis", "Lister ses applications", outil="tablette", action="applis", niveau="lecture",
       exige=("apps.launch",)),
    _p("Application Jarvis", "Ouvrir une de ses applications", "Seulement une appli déjà installée.",
       outil="tablette", action="ouvrir", exige=("apps.launch",)),
    _p("Application Jarvis", "Y ouvrir un film ou une série Plex", outil="tablette", action="plex", exige=("apps.launch",)),
    _p("Application Jarvis", "Relancer l'application Jarvis", "Android n'est pas redémarré.", outil="tablette", action="recharger"),
    _p("Par ADB", "Lire son état détaillé et ses paquets", outil="android", action="etat", niveau="lecture", adb=True),
    _p("Par ADB", "Prendre une capture d'écran", outil="android", action="capture", niveau="lecture", adb=True),
    _p("Par ADB", "Lancer une application", outil="android", action="lancer", adb=True),
    _p("Par ADB", "Toucher, glisser, taper, touches", "Jamais d'installation ni de commande libre.",
       outil="android", action="toucher", adb=True),
)
_LIMITES_APPLICATION = ("Rien n'est installé ni désinstallé, aucun réglage d'Android n'est touché.",
                        "Une action critique ne part jamais d'ici : au PC, avec ta voix et ton visage.")
POUVOIRS: dict[str, tuple[dict[str, Any], ...]] = {
    "tablet": _APPLICATION,
    "phone": _APPLICATION,
    "raspberry_pi": (
        _p("État", "Lire son état réel", outil="satellite", action="status", connexion=False),
        _p("État", "Relire son journal et ses sessions", outil="satellite", action="journal", connexion=False),
        _p("Caméra", "Montrer sa caméra en direct", outil="satellite", action="camera"),
        _p("Son", "Dire une phrase dans sa pièce", outil="pieces", action="dire", exige=("audio.output",)),
        _p("Machine", "Lancer une commande", "Lecture libre ; tout le reste demande ta voix et ton visage.",
           outil="pi", action="commande"),
    ),
    "nuc": (
        _p("Conversation", "Écouter et parler au bureau", niveau="action", exige=("microphone.input", "speaker.output")),
        _p("Écran", "Afficher l'interface", niveau="lecture", exige=("screen.display",)),
        _p("Machine", "Faire tourner tous les modules", "C'est ici que vivent le cerveau, la mémoire et les outils.",
           niveau="action"),
        _p("Machine", "Autoriser les actions critiques", "Seulement ici, avec ta voix et ton visage.", niveau="critique"),
    ),
}
LIMITES = {"tablet": _LIMITES_APPLICATION, "phone": _LIMITES_APPLICATION,
           "raspberry_pi": ("On ne touche au Pi du salon qu'avec ton accord : rien ne le modifie depuis cette page.",)}
# Les réglages de la section « appareils » de config.py, rangés par appareil ; le test vérifie qu'aucun n'est oublié.
_SERVEUR_APPLICATION = ("tablette", "tablette_port", "tablette_port_ha", "tablette_hote")
REGLAGES = {"tablet": _SERVEUR_APPLICATION,
            "phone": _SERVEUR_APPLICATION + ("telephone", "telephone_appareils", "telephone_url"),
            "raspberry_pi": ("satellite_url", "salon_oreille_url", "salon_camera_url", "camera_source"),
            "nuc": ("camera", "camera_source", "visages")}
REGLAGES_PARTAGES = {"tablet": "Communs à toutes les tablettes et à tous les téléphones : un seul serveur les accueille.",
                     "phone": "Le serveur est commun à toutes les tablettes et à tous les téléphones."}


def _plier(t: str) -> str:
    return cle_alnum(str(t))


def _modele_adb() -> set[str]:
    """Les modèles branchés en ce moment par ADB (une erreur ou pas d'adb : aucun)."""
    from jarvis_core.modules.satellites.android import android_tools as A

    try:
        liste = asyncio.run(asyncio.wait_for(A.appareils(), 4))
    except Exception:  # noqa: BLE001
        logger.debug("adb illisible", exc_info=True)
        return set()
    return {_plier(d.get("modele", "")) for d in liste if d.get("etat") == "device" and d.get("modele")}


def _pouvoir(p: dict[str, Any], *, caps: set[str], en_ligne: bool, adb: bool) -> dict[str, Any]:
    from jarvis_core.socle.registre import modules

    outil, mod = p.get("outil", ""), p.get("module", "")
    m = modules.module_de(outil) if outil else modules.module(mod)
    niveau = p.get("niveau") or (modules.risque(outil) if outil else "") or "action"
    manque = [CAPACITES.get(c, c) for c in p.get("exige", ()) if c not in caps]
    raison = ""
    if m is not None and not modules.actif(m.module):
        raison = f"Le module « {m.nom} » est coupé."
    elif p.get("prevu"):
        raison = p["prevu"]
    elif p.get("adb") and not adb:
        raison = "Il n'est pas branché en ADB."
    elif p.get("connexion", True) and not en_ligne:
        raison = "Il est hors ligne : possible dès qu'il revient."
    elif manque:
        raison = "L'appareil n'annonce pas : " + ", ".join(manque) + "."
    return {"groupe": p["groupe"], "libelle": p["libelle"], "detail": p["detail"], "niveau": niveau, "outil": outil,
            "disponible": not raison, "raison": raison}


def _fiche_technique(dev_type: str, piece: str, modele: str) -> dict[str, Any] | None:
    """La fiche de la bibliothèque, par lien exact ; sinon celle de sa famille, dite comme telle."""
    from jarvis_core.modules.maison.appareils import bibliotheque as B

    trouvee: dict[str, Any] | None = None
    if dev_type == "raspberry_pi":
        if piece == "salon" and B.fiches().get(FICHE_PI_SALON):
            trouvee = {"fiche": B.fiches()[FICHE_PI_SALON], "certitude": "declaree", "preuves": ["le satellite du salon"]}
    else:
        famille = {"tablet": "tablette", "phone": "telephone", "nuc": "ordinateur"}.get(dev_type, "")
        if famille:
            trouvee = B.identifier({"mdns_modeles": [modele] if modele else []}, famille)
            if trouvee and trouvee["certitude"] == "exacte":
                trouvee["preuves"] = ["le modèle annoncé par l'appareil"]
    if trouvee is None:
        return None
    d = B.detail(trouvee["fiche"]["id"]) or {}
    return {k: d.get(k) for k in ("id", "nom", "fabricant", "annee", "generique", "resume", "voies", "note", "raccorder",
                                  "parametres", "caracteristiques")} | {
        "certitude": trouvee["certitude"], "preuves": trouvee.get("preuves", [])}


def _reglages_presents() -> list[str]:
    from jarvis_core.socle.config import config

    return [r.cle for r in config.reglages("appareils")]


def vue(*, reg: Any = None) -> dict[str, Any]:
    """Toutes les fiches : celles du registre, puis un appareil appairé qui ne s'y est pas encore inscrit."""
    from jarvis_core.modules.satellites.android import tablette as T
    from jarvis_core.modules.satellites.registre import routage as R

    reg = reg if reg is not None else R.registre()
    devs = [d for d in (reg.get_device(x["device_id"]) for x in reg.list_devices()) if d is not None] if reg is not None else []
    appaires = {str(a.get("id")): a for a in T.appareils()}
    etats = {e["tablette"]: e for e in T.etat_tablettes()}
    vus = {d.device_id for d in devs}
    adb = _modele_adb()
    fiches = []
    maintenant = time.time()

    def construire(ident: str, dev_type: str, *, nom: str, piece: str, en_ligne: bool, vu: float, caps: set[str],
                   modele: str, systeme: str, ecran: str, etat: dict[str, Any]) -> dict[str, Any]:
        techn = _fiche_technique(dev_type, piece, modele)
        cartes = sorted(c for c in caps if not c.startswith("app.software.") and c != "system.inventory")
        return {
            "id": ident, "nom": nom, "type": dev_type, "famille": FAMILLES.get(dev_type, dev_type), "piece": piece,
            "en_ligne": en_ligne, "vu_il_y_a_s": round(maintenant - vu) if vu else None, "modele": modele,
            "systeme": systeme, "ecran": ecran, "batterie": etat.get("batterie", ""), "micro": etat.get("micro", ""),
            "applications": etat.get("applications"), "version_appli": etat.get("version_appli", ""),
            "capacites": [{"id": c, "libelle": CAPACITES.get(c, c)} for c in cartes],
            "pouvoirs": [_pouvoir(p, caps=caps, en_ligne=en_ligne, adb=bool(modele) and _plier(modele) in adb)
                         for p in POUVOIRS.get(dev_type, ())],
            "limites": list(LIMITES.get(dev_type, ())),
            "reglages": list(REGLAGES.get(dev_type, ())), "reglages_aide": REGLAGES_PARTAGES.get(dev_type, ""),
            "modifiable": ident in appaires, "fiche": techn}

    for d in devs:
        a = appaires.get(d.device_id) or {}
        f = {**(a.get("fiche") or {}), **{k: v for k, v in (etats.get(d.device_id) or {}).items() if k in ("modele", "systeme", "ecran")}}
        meta = d.metadata or {}
        caps = set(R.capacites(d))
        modele = str(f.get("modele") or meta.get("modele") or "")
        if d.device_id == R.CORE:
            try:
                modele = DMI.read_text(encoding="utf-8").strip()
            except OSError:
                modele = ""
            from jarvis_core.socle.config import config

            if Path(str(config.get("appareils.camera") or "/dev/video0")).exists():
                caps.add("camera.capture")      # le registre ne compte pas la webcam du PC (routage : caméra des pièces)
        e = etats.get(d.device_id) or {}
        fiches.append(construire(
            d.device_id, d.type, nom=str(a.get("nom") or meta.get("label") or FAMILLES.get(d.type) or d.device_id),
            piece=str(a.get("piece") or e.get("piece") or R.piece(d)), en_ligne=bool(d.online or e.get("connectee")),
            vu=float(d.last_seen or 0), caps=caps, modele=modele, systeme=str(f.get("systeme") or meta.get("systeme") or ""),
            ecran=str(f.get("ecran") or meta.get("ecran") or ""), etat=e))
    for ident, a in appaires.items():
        if ident in vus:
            continue
        f = a.get("fiche") or {}
        e = etats.get(ident) or {}
        fiches.append(construire(
            ident, T.GENRES.get(str(f.get("genre") or "tablette"), "tablet"), nom=str(a.get("nom") or ident),
            piece=str(a.get("piece") or e.get("piece") or "inconnue"), en_ligne=bool(e.get("connectee")),
            vu=float(a.get("vu") or 0), caps=set(), modele=str(f.get("modele") or ""), systeme=str(f.get("systeme") or ""),
            ecran=str(f.get("ecran") or ""), etat=e))
    ordre = ("tablet", "phone", "raspberry_pi", "nuc")
    fiches.sort(key=lambda x: (ordre.index(x["type"]) if x["type"] in ordre else len(ordre), x["nom"]))
    rattaches = {c for f in fiches for c in f["reglages"]}
    return {"appareils": fiches, "sans_appareil": [c for c in _reglages_presents() if c not in rattaches]}


__all__ = ["CAPACITES", "FAMILLES", "LIMITES", "POUVOIRS", "REGLAGES", "vue"]
