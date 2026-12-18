"""Conscience de soi : Jarvis décrit le système qui le fait tourner, en direct.

Machine (NUC), Omarchy/Hyprland, services, chaîne vocale (réveil → écoute →
cerveau → voix), outils, et ce qui est branché autour (Home Assistant, Plex,
ProLiant, réseau, ciel). L'interface en dessine le diagramme vivant.
"""
from __future__ import annotations

import asyncio
import json
import os
import platform
import re
import shutil
import subprocess
import time
from pathlib import Path
from typing import Any

import psutil
from claude_agent_sdk import tool

from jarvis_core.socle.util._proc import _text


# ── Voyants honnêtes (Open Loop, « green lights ») : vert = TESTÉ À L'INSTANT et réussi ; orange = testé, échec ;
# gris (ok None) = configuré mais pas testable d'ici. Une clé présente ne vaut jamais un voyant vert.
def _probe_elevenlabs() -> bool | None:
    key = os.environ.get("JARVIS_ELEVENLABS_API_KEY") or os.environ.get("ELEVENLABS_API_KEY")
    if not key:
        return False
    from jarvis_core.surfaces import uifeed

    return uifeed._ok("https://api.elevenlabs.io/v1/user", {"xi-api-key": key.strip()})   # lecture du compte, aucun crédit


def _probe_gmail() -> bool:
    import imaplib

    u, p = os.environ.get("JARVIS_GMAIL_USER", ""), os.environ.get("JARVIS_GMAIL_APP_PASSWORD", "").replace(" ", "")
    if not (u and p):
        return False
    try:
        m = imaplib.IMAP4_SSL("imap.gmail.com", timeout=6)
        m.login(u, p)
        m.logout()
        return True
    except Exception:  # noqa: BLE001
        return False


def _probe_hostinger() -> bool:
    tok = os.environ.get("HOSTINGER_API_TOKEN", "").strip()
    if not tok:
        return False
    from jarvis_core.surfaces import uifeed

    return uifeed._ok("https://developers.hostinger.com/api/vps/v1/virtual-machines",
                      {"Authorization": f"Bearer {tok}", "Accept": "application/json", "User-Agent": "jarvis-os"})


def _probe_vps() -> bool | None:
    host = os.environ.get("JARVIS_VPS_SSH_HOST", "").strip()
    if not host:
        return False
    import socket

    try:                                     # le port SSH répond : la machine est joignable (pas de connexion ouverte)
        with socket.create_connection((host.split("@")[-1], int(os.environ.get("JARVIS_VPS_SSH_PORT") or 22)), timeout=4):
            return True
    except OSError:
        return False


def _probe_camera() -> bool:
    from jarvis_core.desktop import gestures_cam

    return time.monotonic() - gestures_cam.last_read[0] < 10      # la boucle des gestes a lu une image il y a < 10 s


def _sh(*cmd: str) -> str:
    try:
        return subprocess.run(cmd, capture_output=True, text=True, timeout=4).stdout.strip()
    except Exception:  # noqa: BLE001
        return ""


def _machine() -> dict[str, Any]:
    cpu = next((l.split(":", 1)[1].strip() for l in Path("/proc/cpuinfo").read_text().splitlines()
                if l.startswith("model name")), platform.processor())
    model = (Path("/sys/class/dmi/id/product_name").read_text().strip()
             if Path("/sys/class/dmi/id/product_name").exists() else "")
    try:
        from jarvis_core.connexions.omarchy import hypr as _hypr

        hypr = json.loads(_hypr.commande_sync("j/version", timeout=4).strip() or "{}").get("version", "")
    except ValueError:
        hypr = ""
    gpu = next((l.split(": ", 1)[1] for l in _sh("lspci").splitlines() if "VGA" in l), "")
    return {
        "hote": platform.node(), "modele": model, "cpu": cpu, "coeurs": psutil.cpu_count(),
        "ram_go": round(psutil.virtual_memory().total / 2**30, 1), "gpu": gpu.split("[", 1)[1].split("]", 1)[0] if "[" in gpu else gpu,
        "os": "Omarchy " + _sh("omarchy-version"), "noyau": platform.release(), "hyprland": hypr,
        "allume_depuis_h": round((time.time() - psutil.boot_time()) / 3600, 1),
        "cpu_pct": psutil.cpu_percent(interval=0.3), "ram_pct": psutil.virtual_memory().percent,
    }


def _services() -> list[dict[str, Any]]:
    out = []
    for unit, role in (("jarvis-core", "cerveau, voix et outils"), ("jarvis-interface", "interface plein écran")):
        out.append({"nom": unit, "role": role, "actif": _sh("systemctl", "--user", "is-active", unit) == "active"})
    if shutil.which("docker"):
        for line in _sh("docker", "ps", "--format", "{{.Names}}|{{.Status}}").splitlines():
            name, _, status = line.partition("|")
            out.append({"nom": name, "role": "conteneur Docker", "actif": status.startswith("Up")})
    out.append({"nom": "quickshell", "role": "barre Omarchy + orbe", "actif": bool(_sh("pgrep", "-x", "qs") or _sh("pgrep", "-x", "quickshell"))})
    return out


def _savoir(nom: str) -> dict[str, Any]:
    """Une fiche de connaissance (data/knowledge), le foyer rempli."""
    from jarvis_core.socle.config.foyer import fill

    return json.loads(fill((Path(__file__).resolve().parents[4] / "data/knowledge" / f"{nom}.json").read_text(encoding="utf-8")))


def tableau(nom: str) -> str:
    """Pose un tableau fixe de la présentation à l'écran. → ce qu'il montre, en mots, pour que la voix dise la même chose."""
    from jarvis_core.socle.util import ui_hook

    if nom == "socle":
        om = _savoir("omarchy")
        try:
            legendes = json.loads((Path.home() / ".local/share/jarvis/shots/captions.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            legendes = {}
        ui_hook.show("tableau_socle", omarchy=om, legendes=legendes)
        return (f"À gauche : le bureau Omarchy, et dessous un de ses thèmes. À droite : {om['slogan']} — {' '.join(om['but'][:2])} "
                f"{om['communaute']['github_etoiles']} étoiles sur GitHub, {om['communaute']['contributeurs']} contributeurs.")
    if nom == "suite":
        jv = _savoir("jarvis")
        ui_hook.show("tableau_suite", depuis=jv["nouveautes_depuis"], nouveautes=jv["nouveautes"], en_developpement=jv["en_developpement"])
        dire = lambda xs: " ; ".join(f"{x['nom']} : {x['quoi']}" for x in xs)  # noqa: E731
        return f"À gauche, « Nouveau » : {dire(jv['nouveautes'])}. À droite, « En préparation » : {dire(jv['en_developpement'])}."
    if nom == "capacites":
        fams = _familles()
        ui_hook.show("capabilities", familles=fams)
        return "Les familles, dans l'ordre où elles s'éclairent : " + " ; ".join(f"{f['famille']} ({', '.join(f['courts'])})" for f in fams) + "."
    raise ValueError(nom)


async def _gather() -> dict[str, Any]:
    from jarvis_core.surfaces import uifeed
    from jarvis_core.brain import omarchy_tools

    hass = os.environ.get("JARVIS_HASS_URL", "http://127.0.0.1:8123").rstrip("/")
    plex = os.environ.get("JARVIS_PLEX_URL", "").rstrip("/")
    tok = os.environ.get("JARVIS_HASS_TOKEN", "")
    machine, services, ha_ok, plex_ok, server, planes = await asyncio.gather(
        asyncio.to_thread(_machine), asyncio.to_thread(_services),
        asyncio.to_thread(uifeed._ok, hass + "/api/", {"Authorization": f"Bearer {tok}"}),
        asyncio.to_thread(uifeed._ok, plex + "/identity"), uifeed._server(), uifeed._planes(),
    )
    try:
        devices = len(json.loads(uifeed._KNOWN.read_text()))
    except Exception:  # noqa: BLE001
        devices = 0
    try:
        from jarvis_core.modules.famille.personas import personas

        act = personas.active_persona()
        persona = act[1].get("name") if act else "Jarvis"
    except Exception:  # noqa: BLE001
        persona = "Jarvis"
    shots_dir = Path.home() / ".local/share/jarvis/shots"
    try:
        captions = json.loads((shots_dir / "captions.json").read_text())
    except Exception:  # noqa: BLE001
        captions = {}
    shots = [{"nom": f.stem, "legende": captions.get(f.stem, "")} for f in sorted(shots_dir.glob("*.png"))]
    names = [t.name for t in omarchy_tools.TOOLS]
    groups = {
        "Bureau Omarchy": ["omarchy_run", "appli", "open_app", "list_apps", "window", "sound", "clipboard",
                           "movie_mode", "shell_plugin", "notify", "notifications_read", "system_monitor"],
        "Voir et chercher": ["screen_look", "camera_live", "camera_look", "who_is_there", "face_enroll", "voice_enroll", "search_open", "open_url", "WebSearch"],
        "Maison": ["house_devices", "house_command", "house_service", "home_overview", "satellite"],
        "Cinéma": ["tv_app", "plex_library", "plex_search", "plex_play", "plex_server", "youtube_play"],
        "Réseau et ciel": ["network_scan", "flight_map", "weather"],
        "Travail": ["studio", "orchestrateur", "jarvis_updates", "project_brief", "project_diagram", "github_status", "open_project", "vps", "vps_lire", "vps_health", "deploy", "ichivol", "projets_brief", "ai_usage"],
        "Famille et école": ["persona", "people", "revision", "quiz", "documentary", "ambiance"],
        "Mémoire": ["note_write", "note_read", "note_search", "claude_prompt", "presentation", "brief", "journee", "diagnostic"],
    }
    # Brief : l'état de chaque système et outil, vérifié maintenant.
    home = Path.home()
    try:
        from jarvis_core.modules.memoire.memoire.notes_tools import _vault

        vault = _vault()
    except Exception:  # noqa: BLE001
        vault = None
    diagrams = len(list((home / ".local/share/jarvis/diagrams").glob("*.html")))
    gh_ok = await asyncio.to_thread(uifeed._ok, "https://api.github.com/zen")
    from jarvis_core.modules.satellites.satellite_salon import satellite as _sat

    eleven_ok, mail_ok, host_ok, vps_ok, sat = await asyncio.gather(
        asyncio.to_thread(_probe_elevenlabs), asyncio.to_thread(_probe_gmail),
        asyncio.to_thread(_probe_hostinger), asyncio.to_thread(_probe_vps), asyncio.to_thread(_sat.lire, journal=1))
    cam_ok = _probe_camera()
    teste = time.strftime("%H:%M")
    etat = [
        {"nom": "Home Assistant", "ok": ha_ok, "detail": "télés, lave-linge, Freebox"},
        {"nom": "Satellite du salon", "ok": sat["en_ligne"],
         "detail": f"répond à l'instant ({sat['logiciel'] or '?'}) : micro {(sat['micro'] or {}).get('etat') or '?'}, "
                   f"caméra {(sat['camera'] or {}).get('etat') or '?'}" if sat["en_ligne"] else "hors ligne : " + sat["raison"]},
        {"nom": "Plex", "ok": plex_ok, "detail": "bibliothèque sur le ProLiant"},
        {"nom": "Serveur ProLiant", "ok": (server or {}).get("power") == "On", "detail": f"iLO · {(server or {}).get('temp') or '?'} °C"},
        {"nom": "Réseau", "ok": devices > 0, "detail": f"{devices} appareils connus"},
        {"nom": "Ciel · Flightline", "ok": planes is not None, "detail": f"{planes if planes is not None else '?'} avions"},
        {"nom": "Voix ElevenLabs", "ok": eleven_ok, "detail": "compte joint à l'instant" if eleven_ok else "compte injoignable ou clé refusée"},
        {"nom": "GitHub", "ok": gh_ok, "detail": f"{diagrams} diagrammes d'architecture"},
        {"nom": "Caméra (yeux de Jarvis)", "ok": cam_ok, "detail": _faces_detail() if cam_ok else "aucune image lue ces 10 dernières secondes"},
        {"nom": "Gestes de la main", "ok": cam_ok and (Path(__file__).resolve().parents[3] / "vision/data/gesture_recognizer.task").exists() and os.environ.get("JARVIS_GESTURES", "1") != "0", "detail": "✋/✌️ réveil · ✋ pause · ✊ reprise · ☝️ interface · 👍 oui"},
        {"nom": "Mails et agenda", "ok": mail_ok, "detail": "Gmail : connexion réussie à l'instant" if mail_ok else "Gmail : connexion refusée ou non configurée"},
        {"nom": "Santé VPS (Hostinger)", "ok": host_ok, "detail": "API jointe à l'instant" if host_ok else "API injoignable ou jeton absent"},
        {"nom": "VPS production", "ok": vps_ok, "detail": "port SSH joignable à l'instant" if vps_ok else "injoignable ou non configuré"},
        {"nom": "Notes Obsidian", "ok": vault is not None, "detail": "coffre" if vault else "coffre introuvable"},
    ]
    from jarvis_core.socle.moteur.moteur import cerveau_actif as _cerveau_actif
    _c = _cerveau_actif()
    return {
        "etat": etat, "teste_a": teste,          # chaque voyant vient d'un test fait à cette heure-là
        "machine": machine, "services": services, "captures": shots,
        "archify": (Path.home() / ".local/share/jarvis/diagrams/jarvis-os-linux.html").is_file(),
        "omarchy": json.loads((Path(__file__).resolve().parents[4] / "data/knowledge/omarchy.json").read_text(encoding="utf-8")),
        "jarvis": json.loads(__import__("jarvis_core.socle.config.foyer", fromlist=["fill"]).fill(
            (Path(__file__).resolve().parents[4] / "data/knowledge/jarvis.json").read_text(encoding="utf-8"))),
        "voix": {"reveil": "« Jarvis », reconnu sur ce PC", "ecoute": "ElevenLabs Scribe",
                 "cerveau": _c["libelle"],
                 "voix": f"ElevenLabs {os.environ.get('JARVIS_ELEVENLABS_LIVE_MODEL', 'flash')}", "persona": persona},
        "outils": {"total": len(names), "groupes": {g: [n for n in l if n in names or n == "WebSearch"] for g, l in groups.items()}},
        "autour": {"home_assistant": ha_ok, "plex": plex_ok, "proliant": (server or {}).get("power"),
                   "proliant_temp": (server or {}).get("temp"), "appareils_reseau": devices, "avions": planes},
    }


@tool(
    "self_overview",
    "Qui tu es et sur quoi tu tournes, EN DIRECT : la machine (NUC), Omarchy/Hyprland, tes "
    "services, ta chaîne vocale (réveil, écoute, cerveau, voix), tes outils et ce qui est branché "
    "autour (Home Assistant, Plex, serveur ProLiant, réseau, avions). Affiche le diagramme vivant "
    "du système dans l'interface. Pour « présente-toi », « qui es-tu », « sur quoi tu tournes ».",
    {"type": "object", "properties": {}, "additionalProperties": False},
)
async def self_overview(a: dict[str, Any]) -> dict[str, Any]:
    from jarvis_core.socle.util import ui_hook

    from jarvis_core.modules.corps.soi import presentation

    data = await _gather()
    ui_hook.show("self", **data)
    if not presentation._state.get("active"):
        presentation.start()   # la présentation ouvre le brief (sans effacer les notes d'un brief déjà en cours)
    return _text(json.dumps(data, ensure_ascii=False))


def _faces_detail() -> str:
    try:
        from jarvis_core.modules.corps.vision.camera_tools import _profiles

        n = _profiles()
        return f"{len(n)} visage(s) connu(s) : {', '.join(n)}" if n else "aucun visage enregistré"
    except Exception:  # noqa: BLE001
        return "reconnaissance des visages indisponible"


def _familles() -> list[dict[str, Any]]:
    """Les familles de capacités ; `courts` : deux phrases sans leur parenthèse, pour la tuile à l'écran."""
    return [{"famille": f, "couleur": c, "exemples": ex, "courts": [re.sub(r"\s*\(.*", "", e) for e in ex[:2]]} for f, c, ex in CAPABILITIES]


# Ce qu'on peut demander à Jarvis, par famille (exemples réels de phrases ; les DEUX premiers sont sur la tuile à l'écran,
# donc publics : rien de la vie privée du foyer).
CAPABILITIES = [
    ("Bureau Omarchy", "#59ebff", ["« Ouvre VS Code »", "« Mets le son à 30 % »", "« Thème Tokyo Night »", "« Ferme cette fenêtre »"]),
    ("Les applications du bureau", "#34d399", ["« Ouvre ce PDF dans l'interface »", "« Convertis ce document en PDF »",
                                                "« Coupe les 10 premières secondes de cette vidéo »", "« Fais-moi un thème avec cette image »",
                                                "« Qu'est-ce qui prend de la place sur le disque ? »", "« Redémarre le service WhatsApp »",
                                                "« Ouvre Kdenlive avec ce projet » (toutes les applis d'Omarchy, dans ma fenêtre)",
                                                "« Imprime ce document en recto-verso »", "« Il reste de l'encre ? »"]),
    ("Voir et chercher", "#6b8cff", ["« Qu'est-ce qu'il y a sur mon écran ? »", "« Cherche le prix d'un vol pour Tunis »", "« Ouvre la météo marine »"]),
    ("La maison", "#ff941f", ["« Éteins la télé du salon »", "« Où en est la machine à laver ? »", "« Jarvis » depuis le salon (le satellite écoute et répond sur ses enceintes)", "« Montre-moi le satellite » (micro, enceintes, caméra et sessions Claude branchées, en direct)","Je reconnais les voix du foyer (empreinte vocale, sur la machine) : la télé ou une autre IA ne me donnent pas d'ordre"]),
    ("Cinéma", "#c13fe0", ["« Mets Netflix sur la télé du salon »", "« Qu'est-ce qu'il y a ce soir à la télé ? » (programme de la Freebox, en tableau)", "« Mets Netflix ici, en petit » (Netflix, Prime, Disney+, HBO Max dans ma fenêtre, pause et agrandir à la voix)", "« Lance Farscape saison 1 épisode 1 »", "« Montre-moi mes films »", "« Une vidéo sur l'Everest »"]),
    ("Réseau, météo et ciel", "#34d399", ["« Qui est connecté ? »", "« Quel temps demain ? »", "« Montre-moi les avions au-dessus de la maison »"]),
    ("Travail", "#7a2eeb", ["« Fais le point sur mes projets »", "« Analyse 304 » (chaque lundi : rapport chiffré et propositions, « valide P2 » ouvre le chantier sur une branche, jamais de déploiement)", "« Suis le déploiement de ce projet »", "« Comment va mon VPS ? »"]),
    ("Mes yeux (caméra)", "#59ebff", ["« Scanne la table » (chaque objet encadré, annoncé et mémorisé)", "« Allume la caméra, je vais te montrer des objets »", "« C'est quoi cet objet ? »", "« Tu me reconnais ? »", "« Apprends mon visage »", "✋ ou ✌️ pour m'appeler · ✋ pendant que je parle : stop · ✊ reprise · 👍 oui"]),
    ("Le bureau à la voix", "#6b8cff", ["« Écris une lettre de résiliation à mon assureur »", "« Lis le README de ce projet et dis-moi ce qu'il fait »", "« Crée un tableau de mes dépenses du mois »", "« Remplis le formulaire de la CAF avec moi »",
                                        "« Résume ce PDF » (et les tableurs, les .docx ; un scan sans texte, je le dis)", "« Fais-moi une présentation sur le système solaire » (PowerPoint, ouverte dans Impress)"]),
    ("Mails et agenda", "#ea4335", ["« Mes derniers mails »", "« Cherche le mail de l'école »", "« Réponds-lui que c'est d'accord »", "« Qu'est-ce que j'ai demain ? »",
                                    "« Écris à maman que j'arrive » (le carnet de contacts trouve la bonne personne, WhatsApp ou mail)", "« Importe les contacts de mon téléphone » (un .vcf)",
                                    "Écris-moi sur Telegram ou Discord : je ne réponds qu'à toi, et tes accords y ont des boutons Oui / Non (« mon bot Telegram est connecté ? »)"]),
    ("La tablette murale", "#ff941f", ["« Montre-moi l'écran de la tablette »", "« Ouvre Chrome sur la tablette »", "« Comment va la tablette ? » (écran, batterie, appli ouverte)"]),
    ("Mission Dev · l'atelier", "#34d399", ["« Mission Control : j'ai une idée d'appli »", "« Cherche un projet similaire sur GitHub »", "« Étudie cette page pour mon projet »", "« Teste-le dans le bac à sable »", "Je te préviens si une modif contredit une de tes décisions, et je rappelle celles à revoir", "« Comment va mon VPS ? »", "« Ouvre un terminal »"]),
    ("Réseaux sociaux", "#4a7bff", ["« Mes notifications LinkedIn et Facebook »", "« Poste cette photo sur Facebook »", "« Publie la démo sur LinkedIn »", "« Écris un post sur mon nouveau projet »"]),
    ("Famille et école", "#ff6fb5", ["« Je veux réviser mes volcans » (Ève)", "« Passe-moi l'historien » (chaque personnage a sa voix ; « reviens Jarvis » pour me retrouver)", "Je reviens sur ce qui a coincé au dernier quiz", "« Fais-moi un quiz »"]),
    ("Missions et réflexes", "#ff941f", ["« Prépare-moi une synthèse sur les assistants vocaux » (une mission travaille en fond pendant qu'on parle, puis m'annonce sa fin)",
                                         "« Lance 12 minutes pour les pâtes » (plusieurs minuteurs à la fois)", "« Victoria, une séance de sport » (la coach mène la séance à l'écran)",
                                         "« Envoie-moi la liste de courses sur mon téléphone »", "« Qu'est-ce qui s'est passé pendant mon absence ? » (je préviens de moi-même : nouvel appareil, serveur tombé…)", "Sur ton téléphone : les alertes (ProDesk qui chauffe, service tombé, iPads au-delà de 5 h), et tu me parles par le réseau privé ; l'onglet Maison montre caméras, télé et Freebox", "« Le brief de la journée » (le rapport du soir, en fenêtres)", "Les actions sensibles (éteindre, supprimer…) demandent ta voix et ton visage",
                                         "« Fabrique-toi un module pour l'imprimante 3D » (je l'écris, le bac à sable le teste, tu le signes)",
                                         "Un nouveau logiciel ou appareil arrive : je te propose le module qui va avec",
                                         "« Tous les lundis à 8 h, fais-moi le point sur mes projets » (routines programmées : je les fais seul, je te dis le résultat ou je te l'envoie)",
                                         "Un « oui » sur WhatsApp, sur ton téléphone ou à voix haute : une seule décision, le premier qui répond tranche",
                                         "Limite d'usage atteinte : je te dis quand je reprends, et je reprends seul ta demande"]),
    ("Mémoire", "#f5c542", ["« Note que je veux revoir ce devis »", "« Qu'est-ce que j'ai noté sur ce projet ? »", "« Cherche dans mes documents, en citant la source »", "« Prépare-moi un prompt pour Claude Code »", "« Fais-moi le brief » (le matin pour démarrer, le soir à ton retour)", "« Fais ton diagnostic » (mes anomalies et les décisions à prendre)", "« Fais ta présentation » (publique, tout masqué)"]),
]


@tool(
    "capabilities",
    "Affiche dans l'interface tout ce qu'on peut te demander : une tuile par famille, avec des exemples de phrases, sur deux "
    "tableaux fixes ; les tuiles s'éclairent l'une après l'autre. Pour « que sais-tu faire ? », « tes capacités ». Présente les "
    "familles dans l'ordre rendu, en cinq à sept phrases, sans tout réciter.",
    {"type": "object", "properties": {}, "additionalProperties": False},
)
async def capabilities(_: dict[str, Any]) -> dict[str, Any]:
    return _text(tableau("capacites"))


SELF_TOOLS = [self_overview, capabilities]

__all__ = ["SELF_TOOLS", "tableau"]
