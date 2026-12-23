"""Les applications d'Omarchy, toutes pilotées par Jarvis et affichables DANS l'interface (12/10).

Un seul outil, `appli`, connaît chaque application installée (CATALOGUE) : ce qu'elle fait, comment l'ouvrir avec un
fichier, un dossier ou un lien, et comment la reconnaître à l'écran.

  ouvrir     lance l'appli (avec sa cible) et, par défaut, pose SA VRAIE FENÊTRE dans un panneau de l'interface
             (scène « appli » : un cadre transparent ; la surcouche y place la fenêtre et y laisse passer les clics).
             Jarvis la pilote ensuite à l'écran (screen_look + computer), guidé par la fiche de l'appli.
  bureau     sort l'appli de l'interface : elle retourne sur le bureau, elle n'est pas fermée.
  fermer     ferme l'appli.
  etat       les applis ouvertes et celles posées dans l'interface.
  liste      le catalogue, affiché dans l'interface.

Et les vraies commandes, quand l'appli en a : convertir (LibreOffice, Xournal++), couper_video (Omacut), pdf (qpdf :
fusionner, garder ou retirer des pages), image (ImageMagick : taille, format, noir et blanc, WhatsApp), extraire_son
(ffmpeg), annoter
(Tensaku), theme (Aether / thèmes Omarchy), disque (dua), services / service (uuctl), jeu (Moonlight), enregistrer
et capture (captures d'Omarchy).

Garde-fous : un enfant ne change ni thème, ni service, ni enregistrement ; un service se démarre, s'arrête ou redémarre
avec l'accord dit à voix haute (owner_gate) ; Jarvis ne restaure JAMAIS un instantané du système (Limine-snapper) : il
ouvre l'outil, le propriétaire décide.
"""
from __future__ import annotations

import asyncio
import json
import re
import shutil
import time
from pathlib import Path
from typing import Any

from claude_agent_sdk import tool

from jarvis_core.socle.securite import owner_gate
from jarvis_core.socle.util._proc import _child, _run, _spawn, _text

HOME = Path.home()

# Familles (couleur du panneau dans l'interface).
FAMILLES = {
    "bureautique": ("Bureautique et écriture", "#59ebff"),
    "medias": ("Images, vidéo, son", "#c13fe0"),
    "internet": ("Internet et partage", "#4a7bff"),
    "systeme": ("Système", "#34d399"),
    "web": ("Applications web", "#ff941f"),
    "creation": ("Code et 3D", "#7a2eeb"),
}

# id → fiche. lancer : argv ({cible} remplacé par la cible, ou retiré s'il n'y en a pas). terminal : appli en mode
# texte, ouverte dans un terminal Foot reconnaissable (classe jarvis-appli-<id>). classes : morceaux du nom de fenêtre.
# cible : ce que l'appli accepte (fichier, dossier, url). fiche : les gestes utiles pour la piloter à l'écran.
CATALOGUE: dict[str, dict[str, Any]] = {
    # ── Bureautique et écriture ──
    "obsidian": {"nom": "Obsidian", "famille": "bureautique", "lancer": ["obsidian"], "classes": ["obsidian"],
                 "quoi": "notes en Markdown liées entre elles (le coffre de Samir) ; pour lire et écrire une note, préfère note_read / note_write",
                 "fiche": "Ctrl+O ouvrir une note par son nom, Ctrl+N nouvelle note, Ctrl+P palette de commandes, Ctrl+E lecture/édition"},
    "omawrite": {"nom": "Omawrite", "famille": "bureautique", "lancer": ["omawrite", "{cible}"], "classes": ["omawrite"],
                 "cible": "fichier", "quoi": "éditeur Markdown ultra-simple, sans distraction",
                 "fiche": "on tape directement ; Ctrl+S enregistrer"},
    "writer": {"nom": "LibreOffice Writer", "famille": "bureautique", "lancer": ["libreoffice", "--writer", "{cible}"],
               "classes": ["libreoffice", "soffice"], "cible": "fichier", "quoi": "traitement de texte (équivalent de Word)",
               "fiche": "Ctrl+S enregistrer, Ctrl+Maj+S enregistrer sous, Ctrl+B gras, Ctrl+P imprimer ; pour créer un document, préfère l'outil document"},
    "calc": {"nom": "LibreOffice Calc", "famille": "bureautique", "lancer": ["libreoffice", "--calc", "{cible}"],
             "classes": ["libreoffice", "soffice"], "cible": "fichier", "quoi": "tableur (équivalent d'Excel)",
             "fiche": "Ctrl+S enregistrer, flèches pour changer de cellule, Entrée valide ; pour créer un tableau, préfère l'outil spreadsheet"},
    "impress": {"nom": "LibreOffice Impress", "famille": "bureautique", "lancer": ["libreoffice", "--impress", "{cible}"],
                "classes": ["libreoffice", "soffice"], "cible": "fichier", "quoi": "présentations (équivalent de PowerPoint)",
                "fiche": "F5 lancer le diaporama depuis le début, Échap le quitter, flèches pour changer de diapositive"},
    "draw": {"nom": "LibreOffice Draw", "famille": "bureautique", "lancer": ["libreoffice", "--draw", "{cible}"],
             "classes": ["libreoffice", "soffice"], "cible": "fichier", "quoi": "dessin et schémas, ouvre aussi les PDF pour les modifier",
             "fiche": "Ctrl+S enregistrer, Suppr efface la sélection"},
    "math": {"nom": "LibreOffice Math", "famille": "bureautique", "lancer": ["libreoffice", "--math", "{cible}"],
             "classes": ["libreoffice", "soffice"], "cible": "fichier", "quoi": "formules mathématiques"},
    "base": {"nom": "LibreOffice Base", "famille": "bureautique", "lancer": ["libreoffice", "--base", "{cible}"],
             "classes": ["libreoffice", "soffice"], "cible": "fichier", "quoi": "petites bases de données"},
    "omacalc": {"nom": "Omacalc", "famille": "bureautique", "lancer": ["omacalc"], "classes": ["omacalc"],
                "quoi": "calculatrice toute simple (pour un calcul, Jarvis peut aussi répondre lui-même)",
                "fiche": "taper le calcul au clavier, Entrée pour le résultat"},
    "xournal": {"nom": "Xournal++", "famille": "bureautique", "lancer": ["xournalpp", "{cible}"], "classes": ["xournal"],
                "cible": "fichier", "quoi": "notes manuscrites et annotation de PDF au stylet ou à la souris",
                "fiche": "Ctrl+Maj+P stylo, Ctrl+Maj+E gomme, Ctrl+Maj+T texte, Ctrl+S enregistrer ; exporter en PDF : appli convertir"},
    "evince": {"nom": "Document Viewer", "famille": "bureautique", "lancer": ["papers", "{cible}"], "secours": [["evince", "{cible}"]], "classes": ["evince", "papers"],
               "cible": "fichier", "quoi": "lecteur de PDF",
               "fiche": "Page suiv./préc. pour tourner les pages, Ctrl+F chercher, Ctrl+L aller à une page, Ctrl+plus / moins zoom"},
    # ── Images, vidéo, son ──
    "pinta": {"nom": "Pinta", "famille": "medias", "lancer": ["pinta", "{cible}"], "classes": ["pinta"], "cible": "fichier",
              "quoi": "retouche d'image simple (genre Paint.NET)",
              "fiche": "Ctrl+S enregistrer, Ctrl+Maj+X recadrer à la sélection, Ctrl+R redimensionner l'image, S sélection rectangle"},
    "tensaku": {"nom": "Tensaku", "famille": "medias", "lancer": ["tensaku", "{cible}"], "secours": [["pinta", "{cible}"]], "classes": ["tensaku", "pinta"], "cible": "fichier",
                "quoi": "annotation de captures d'écran (flèches, cadres, texte) ; la dernière capture : appli annoter"},
    "imv": {"nom": "Images", "famille": "medias", "lancer": ["omaview", "open", "{cible}"], "secours": [["imv", "{cible}"]], "classes": ["omaview", "imv"], "cible": "fichier",
            "quoi": "visionneuse d'images très légère", "fiche": "flèches gauche/droite image suivante, + / - zoom, q quitter"},
    "mpv": {"nom": "mpv", "famille": "medias", "lancer": ["mpv", "--force-window=yes", "--idle=yes", "{cible}"], "classes": ["mpv"],
            "cible": "fichier", "quoi": "lecteur vidéo et audio minimaliste",
            "fiche": "Espace pause, flèches ±5 s, f plein écran, 9 / 0 volume, q quitter"},
    "vlc": {"nom": "VLC", "famille": "medias", "lancer": ["vlc", "{cible}"], "classes": ["vlc"], "cible": "fichier",
            "quoi": "lecteur vidéo", "fiche": "Espace pause, f plein écran, Ctrl+flèches volume"},
    "omacut": {"nom": "Omacut", "famille": "medias", "lancer": ["omacut", "{cible}"], "classes": ["omacut"], "cible": "fichier",
               "quoi": "raccourcir une vidéo (début et fin) ; à la voix, appli couper_video le fait sans fenêtre"},
    "kdenlive": {"nom": "Kdenlive", "famille": "medias", "lancer": ["kdenlive", "{cible}"], "classes": ["kdenlive"], "cible": "fichier",
                 "quoi": "montage vidéo complet",
                 "fiche": "Espace lecture/pause, Ctrl+S enregistrer le projet, Maj+R couper au curseur, Ctrl+Entrée rendu (export)"},
    "obs": {"nom": "OBS Studio", "famille": "medias", "lancer": ["obs"], "classes": ["obs"],
            "quoi": "enregistrement d'écran et diffusion en direct ; un enregistrement simple : appli enregistrer"},
    "cliamp": {"nom": "cliamp", "famille": "medias", "lancer": ["cliamp", "{cible}"], "terminal": True, "cible": "dossier",
               "quoi": "lecteur de musique dans le terminal, façon Winamp", "fiche": "Espace pause, n / p morceau suivant / précédent, q quitter"},
    # ── Internet et partage ──
    "chromium": {"nom": "Chromium", "famille": "internet", "lancer": ["chromium", "--new-window", "{cible}"], "classes": ["chromium"],
                 "cible": "url", "quoi": "le navigateur web ; pour lire une page, préfère browser / search_open"},
    "localsend": {"nom": "LocalSend", "famille": "internet", "lancer": ["localsend"], "classes": ["localsend"],
                  "quoi": "envoyer des fichiers entre les appareils de la maison (comme AirDrop), sans Internet",
                  "fiche": "onglet Envoyer → Fichier → choisir, puis cliquer l'appareil destinataire ; l'autre appareil doit accepter"},
    "moonlight": {"nom": "Moonlight", "famille": "internet", "lancer": ["moonlight"], "classes": ["moonlight"],
                  "quoi": "jouer ici à un jeu qui tourne sur un autre PC (Sunshine / GeForce Experience) ; lancer un jeu : appli jeu"},
    # ── Système ──
    "aether": {"nom": "Aether", "famille": "systeme", "lancer": ["aether"], "classes": ["aether"],
               "quoi": "crée un thème complet du bureau à partir d'une image ; à la voix : appli theme"},
    "fichiers": {"nom": "Fichiers", "famille": "systeme", "lancer": ["folio", "{cible}"], "secours": [["nautilus", "--new-window", "{cible}"]], "classes": ["folio", "nautilus"],
                 "cible": "dossier", "quoi": "gestionnaire de fichiers",
                 "fiche": "Ctrl+L taper un chemin, Ctrl+H fichiers cachés, F2 renommer, Ctrl+Maj+N nouveau dossier"},
    "disques": {"nom": "Disques", "famille": "systeme", "lancer": ["gnome-disks"], "classes": ["disk"],
                "quoi": "disques : santé, partitions, formatage (formater efface tout : jamais sans l'accord de Samir)"},
    "dua": {"nom": "Utilisation du disque", "famille": "systeme", "lancer": ["dua", "i", "{cible}"], "terminal": True, "cible": "dossier",
            "quoi": "ce qui prend de la place sur le disque ; un relevé à la voix : appli disque",
            "fiche": "flèches pour naviguer, Entrée entrer dans un dossier, q quitter (d marque pour suppression : jamais sans accord)"},
    "btop": {"nom": "btop", "famille": "systeme", "lancer": ["btop"], "terminal": True,
             "quoi": "moniteur système (processeur, mémoire, réseau, processus) ; un relevé : system_monitor", "fiche": "q quitter, f filtrer"},
    "tmog": {"nom": "Task Manager TMOG", "famille": "systeme", "lancer": [str(HOME / "Applications/TaskManagerOG.AppImage")],
             "classes": ["com.tmog.taskmanager"],
             "quoi": "le gestionnaire des tâches de Dave Plummer (l'auteur de celui de Windows), en natif : processus, "
                     "performances (processeur, mémoire, disque, réseau en graphiques) ; un relevé à la voix : system_monitor",
             "fiche": "onglets en haut (Processus, Performance…) ; clic sur un en-tête de colonne pour trier (processeur, "
                      "mémoire) ; regarde l'écran (screen_look) avant de cliquer. « Fin de tâche » tue un processus : "
                      "JAMAIS sans l'accord dit à voix haute de Samir, et jamais sur jarvis, Hyprland ou le serveur graphique"},
    "lazydocker": {"nom": "lazydocker", "famille": "systeme", "lancer": ["lazydocker"], "terminal": True,
                   "quoi": "conteneurs Docker ; un relevé : docker_view", "fiche": "flèches, Entrée détails, r redémarrer un conteneur, q quitter"},
    "lazygit": {"nom": "lazygit", "famille": "creation", "lancer": ["lazygit"], "terminal": True, "cible": "dossier",
                "quoi": "Git dans le terminal (branches, commits, différences)",
                "fiche": "Espace ajouter un fichier, c commit, P pousser (jamais sans accord), q quitter"},
    "services": {"nom": "uuctl", "famille": "systeme", "lancer": ["uuctl"], "terminal": True,
                 "quoi": "les services de l'utilisateur ; à la voix : appli services / service"},
    "instantanes": {"nom": "Restauration du système", "famille": "systeme", "lancer": ["limine-snapper-restore"], "terminal": True,
                    "quoi": "remettre le système dans l'état d'un instantané (demande le mot de passe et redémarre) : "
                            "Jarvis ne fait JAMAIS le choix, Samir décide dans la fenêtre"},
    "voxtype": {"nom": "Voxtype", "famille": "systeme", "lancer": ["voxtype", "configure"], "terminal": True,
                "quoi": "réglages de la dictée vocale (moteur, raccourci, micro)"},
    "terminal": {"nom": "Terminal", "famille": "systeme", "lancer": ["bash"], "terminal": True, "cible": "dossier",
                 "quoi": "un terminal ; une commande se lance avec l'outil terminal (mot de passe du propriétaire)"},
    # ── Code et 3D ──
    "vscode": {"nom": "Visual Studio Code", "famille": "creation", "lancer": ["code", "--new-window", "{cible}"], "classes": ["code"],
               "cible": "dossier", "quoi": "l'éditeur de code",
               "fiche": "Ctrl+P ouvrir un fichier, Ctrl+Maj+P commandes, Ctrl+S enregistrer, Ctrl+` terminal"},
    "hermes": {"nom": "Hermes", "famille": "creation", "lancer": [str(Path.home() / ".local/bin/hermes")], "terminal": True,
               "quoi": "l'agent Hermes dans le terminal, pour s'en servir soi-même ; pour lui confier une tâche, préfère hermes tache",
               "fiche": "écrire la demande puis Entrée, /help les commandes, Ctrl+C interrompre, /exit quitter"},
    "neovim": {"nom": "Neovim", "famille": "creation", "lancer": ["nvim", "{cible}"], "terminal": True, "cible": "fichier",
               "quoi": "éditeur de texte du terminal", "fiche": "i écrire, Échap puis :w enregistrer, :q quitter"},
}

# Applications web (Chromium en fenêtre d'application, comme Omarchy).
WEBAPPS = {
    "hey": ("HEY", "https://app.hey.com", "e-mail HEY"),
    "basecamp": ("Basecamp", "https://launchpad.37signals.com", "gestion de projets Basecamp"),
    "contacts": ("Google Contacts", "https://contacts.google.com/", "les contacts Google"),
    "maps": ("Google Maps", "https://maps.google.com/", "cartes et itinéraires"),
    "messages": ("Google Messages", "https://messages.google.com/web/conversations", "les SMS du téléphone, depuis le PC"),
    "photos": ("Google Photos", "https://photos.google.com/", "les photos Google"),
    "youtube": ("YouTube", "https://www.youtube.com/", "YouTube (une vidéo dans l'interface : youtube_play)"),
    "x": ("X", "https://x.com/", "le réseau X (Twitter)"),
    "discord": ("Discord", "https://discord.com/channels/@me", "Discord"),
    "zoom": ("Zoom", "https://app.zoom.us/wc/home", "visioconférence Zoom"),
    "homeassistant": ("Home Assistant", "http://localhost:8123/", "l'administration de Home Assistant"),
    "facebook": ("Facebook", "https://www.facebook.com/", "Facebook"),
}
for _id, (_nom, _url, _quoi) in WEBAPPS.items():
    CATALOGUE[_id] = {"nom": _nom, "famille": "web", "lancer": ["omarchy-launch-webapp", _url],
                      "classes": ["chrome-" + re.sub(r"^https?://", "", _url).split("/")[0].split(":")[0]], "quoi": _quoi}

ALIAS = {"gestionnaire des tâches": "tmog", "gestionnaire de tâches": "tmog", "task manager": "tmog", "dave plummer": "tmog",
         "libreoffice": "writer", "word": "writer", "excel": "calc", "tableur": "calc", "powerpoint": "impress",
         "pdf": "evince", "document viewer": "evince", "lecteur pdf": "evince", "paint": "pinta", "calculatrice": "omacalc",
         "nautilus": "fichiers", "folio": "fichiers", "omaview": "imv", "visionneuse": "imv", "images": "imv", "papers": "evince", "files": "fichiers", "explorateur": "fichiers", "code": "vscode", "vs code": "vscode",
         "visual studio code": "vscode", "nvim": "neovim", "vim": "neovim", "docker": "lazydocker", "git": "lazygit",
         "uuctl": "services", "limine": "instantanes", "snapper": "instantanes", "obs studio": "obs",
         "disk usage": "dua", "gnome-disks": "disques", "xournal++": "xournal", "xournalpp": "xournal", "foot": "terminal",
         "google maps": "maps", "home assistant": "homeassistant", "twitter": "x"}

_ouvertes: dict[str, str] = {}      # id → adresse de la fenêtre posée dans l'interface


def trouver(nom: str) -> str | None:
    """id du catalogue à partir d'un nom dit à la voix (« LibreOffice Calc », « le lecteur PDF »…)."""
    n = re.sub(r"\s+", " ", (nom or "").strip().lower())
    if not n:
        return None
    if n in CATALOGUE:
        return n
    if n in ALIAS:
        return ALIAS[n]
    for i, f in CATALOGUE.items():
        if n == f["nom"].lower():
            return i
    mots = set(re.findall(r"[\w+.-]+", n))

    def contient(nom: str) -> bool:      # un nom court (« X », « imv ») doit être un mot entier, pas un bout de mot
        nom = nom.lower()
        return nom in mots if len(nom) <= 3 else (nom in n or n in nom)

    for i, f in CATALOGUE.items():
        if contient(f["nom"]):
            return i
    return next((ALIAS[a] for a in ALIAS if contient(a)), None)


def argv(i: str, cible: str = "") -> list[str]:
    """La commande de lancement, cible comprise (ou retirée s'il n'y en a pas)."""
    f = CATALOGUE[i]
    # Omarchy change parfois d'application (22/12 : Fichiers, PDF, images) : la première installée ; sinon la commande d'origine.
    lancer = next((c for c in [f["lancer"], *f.get("secours", [])] if shutil.which(c[0])), f["lancer"])
    cmd = [c.replace("{cible}", cible) if "{cible}" in c else c for c in lancer if cible or "{cible}" not in c]
    if f.get("terminal"):
        # Police réduite : le panneau de l'interface est petit et btop & co exigent au moins 80 × 24 caractères.
        avant = ["foot", f"--app-id=jarvis-appli-{i}", "--title", f["nom"], "--font=monospace:size=6.5"]
        if f.get("cible") == "dossier" and cible:
            avant.append(f"--working-directory={cible}")
            cmd = [c for c in cmd if c != cible] if i == "terminal" else cmd
        return [*avant, "-e", *cmd]
    return cmd


def cible_valide(i: str, cible: str) -> tuple[str, str]:
    """(cible normalisée, erreur). Fichiers et dossiers : chemins existants ; liens : http(s) seulement."""
    if not cible:
        return "", ""
    genre = CATALOGUE[i].get("cible")
    if not genre:
        return "", f"{CATALOGUE[i]['nom']} ne s'ouvre pas sur un fichier : ouvre-la sans cible"
    if genre == "url":
        return (cible, "") if cible.startswith(("http://", "https://")) else ("", "seuls les liens http(s) sont permis")
    p = Path(cible).expanduser()
    if not p.is_absolute():
        p = HOME / p
    if not p.exists():
        return "", f"introuvable : {cible}"
    if genre == "dossier" and not p.is_dir():
        p = p.parent
    return str(p), ""


async def _clients() -> list[dict[str, Any]]:
    from jarvis_core.connexions.omarchy import hypr

    return await hypr.json("j/clients", defaut=[])


def _correspond(c: dict[str, Any], i: str) -> bool:
    f = CATALOGUE[i]
    classe = f"{c.get('class', '')} {c.get('initialClass', '')}".lower()
    if f.get("terminal"):
        return f"jarvis-appli-{i}" in classe
    return any(k.lower() in classe for k in f.get("classes", []))


async def fenetre_de(i: str) -> dict[str, Any] | None:
    adr = _ouvertes.get(i)
    clients = await _clients()
    if adr:
        for c in clients:
            if c.get("address") == adr:
                return c
    return next((c for c in clients if _correspond(c, i)), None)


async def _attendre_fenetre(i: str, avant: set[str], delai: float = 20.0) -> dict[str, Any] | None:
    """La fenêtre de l'appli qui vient d'être lancée (nouvelle de préférence ; sinon celle qui existait déjà)."""
    fin = time.monotonic() + delai
    while time.monotonic() < fin:
        clients = await _clients()
        neuves = [c for c in clients if c.get("address") not in avant and c.get("mapped", True)]
        bonne = next((c for c in neuves if _correspond(c, i)), None)
        if bonne:
            return bonne
        await asyncio.sleep(0.4)
    clients = await _clients()
    return next((c for c in clients if _correspond(c, i)), None)


async def _hypr(cmd: str) -> None:
    from jarvis_core.connexions.omarchy import hypr

    await hypr.dispatch(cmd)


def _show(kind: str, **data: Any) -> None:
    from jarvis_core.socle.util import ui_hook

    ui_hook.show(kind, **data)


def _ouvrir_interface() -> None:
    from jarvis_core.socle.util import ui_hook

    if ui_hook.emit is not None:
        ui_hook.emit({"t": "ui_cmd", "cmd": "open"})


async def poser(i: str, w: dict[str, Any], detail: str = "") -> None:
    """Pose la fenêtre dans un panneau de l'interface (hors de l'écran le temps que le panneau s'ouvre)."""
    a = w["address"]
    if not w.get("floating"):
        await _hypr(f'hl.dsp.window.float({{ window = "address:{a}", action = "enable" }})')
    await _hypr(f'hl.dsp.window.move({{ window = "address:{a}", x = -6000, y = 0, exact = true }})')
    _ouvertes[i] = a
    f = CATALOGUE[i]
    terminal = bool(f.get("terminal"))
    _ouvrir_interface()
    _show("appli", id=i, nom=f["nom"], adresse=a, detail=detail or f["quoi"].split(" ; ")[0],
          couleur=FAMILLES[f["famille"]][1], largeur=820 if terminal else 960, format="4 / 3" if terminal else "16 / 10")


def _panneau_fermer(i: str) -> None:
    _show("ui_layout", op="fermer", id=f"md-appli-{i}")
    _ouvertes.pop(i, None)


# ── actions propres aux applis ──────────────────────────────────────────────────
def _sortie(src: Path, suffixe: str, ext: str) -> Path:
    out = src.with_name(f"{src.stem}{suffixe}{ext}")
    n = 2
    while out.exists():
        out = src.with_name(f"{src.stem}{suffixe}-{n}{ext}")
        n += 1
    return out


async def convertir(fichier: str, fmt: str) -> dict[str, Any]:
    p = Path(fichier).expanduser()
    if not p.is_file():
        return _text(f"introuvable : {fichier}", error=True)
    fmt = (fmt or "pdf").lower().lstrip(".")
    if not re.fullmatch(r"[a-z0-9]{2,5}", fmt):
        return _text("format invalide (pdf, docx, odt, xlsx, ods, csv, pptx, png…)", error=True)
    if p.suffix.lower() == ".xopp":
        if fmt != "pdf":
            return _text("Xournal++ n'exporte qu'en PDF ici", error=True)
        out = _sortie(p, "", ".pdf")
        code, msg = await _run("xournalpp", "-p", str(out), str(p), timeout=120)
    else:
        out = p.with_suffix("." + fmt)
        if out.exists():
            return _text(f"{out.name} existe déjà : renomme-le ou choisis un autre format", error=True)
        code, msg = await _run("soffice", "--headless", "--convert-to", fmt, "--outdir", str(p.parent), str(p), timeout=180)
    if code != 0 or not out.exists():
        return _text(f"conversion impossible : {msg.strip()[-300:]}", error=True)
    return _text(f"converti : {out}")


def _secondes(t: str) -> float | None:
    t = str(t or "").strip().replace(",", ".")
    if not t:
        return None
    try:
        parts = [float(x) for x in t.split(":")]
    except ValueError:
        return None
    s = 0.0
    for x in parts:
        s = s * 60 + x
    return s


async def couper_video(fichier: str, debut: str, fin: str) -> dict[str, Any]:
    p = Path(fichier).expanduser()
    if not p.is_file():
        return _text(f"introuvable : {fichier}", error=True)
    d, f = _secondes(debut) or 0.0, _secondes(fin)
    if f is not None and f <= d:
        return _text("la fin doit être après le début", error=True)
    out = _sortie(p, "-coupee", p.suffix or ".mp4")
    args = ["ffmpeg", "-hide_banner", "-loglevel", "error", "-ss", f"{d:.3f}", "-i", str(p)]
    if f is not None:
        args += ["-t", f"{f - d:.3f}"]
    args += ["-c", "copy", "-avoid_negative_ts", "make_zero", str(out)]
    code, msg = await _run(*args, timeout=600)
    if code != 0 or not out.exists():
        return _text(f"découpe impossible : {msg.strip()[-300:]}", error=True)
    return _text(f"vidéo coupée ({d:.0f} s → {'fin' if f is None else f'{f:.0f} s'}) : {out} — l'original n'a pas été touché")


async def _pages_pdf(p: Path) -> int | None:
    code, out = await _run("qpdf", "--show-npages", str(p), timeout=60)
    return int(out.strip()) if code in (0, 3) and out.strip().isdigit() else None


def _liste_pages(pages: str, total: int) -> list[int] | None:
    """« 1-3,5 » → [1, 2, 3, 5] (bornes vérifiées) ; « z » = la dernière page. None si la liste est invalide."""
    vus: list[int] = []
    for morceau in re.sub(r"\s+", "", pages or "").split(","):
        m = re.fullmatch(r"(\d+|z)(?:-(\d+|z))?", morceau)
        if not m:
            return None
        a = total if m.group(1) == "z" else int(m.group(1))
        b = a if m.group(2) is None else (total if m.group(2) == "z" else int(m.group(2)))
        if not (1 <= a <= total and 1 <= b <= total) or b < a:
            return None
        vus += [n for n in range(a, b + 1) if n not in vus]
    return vus or None


def _plages(pages: list[int]) -> str:
    """[1, 2, 3, 5] → « 1-3,5 » (la syntaxe de qpdf)."""
    out, i = [], 0
    while i < len(pages):
        j = i
        while j + 1 < len(pages) and pages[j + 1] == pages[j] + 1:
            j += 1
        out.append(str(pages[i]) if i == j else f"{pages[i]}-{pages[j]}")
        i = j + 1
    return ",".join(out)


async def pdf(op: str, fichiers: list[str], cible: str, pages: str) -> dict[str, Any]:
    """fusionner (`fichiers`, dans l'ordre) ; garder / retirer des pages de `cible`. L'original n'est jamais touché."""
    op = (op or "").strip().lower()
    if op == "fusionner":
        ps = [Path(f).expanduser() for f in fichiers or []]
        if len(ps) < 2:
            return _text("pour fusionner, il faut au moins deux PDF (`fichiers`)", error=True)
        for p in ps:
            if not p.is_file() or p.suffix.lower() != ".pdf":
                return _text(f"pas un PDF trouvé : {p}", error=True)
        out = _sortie(ps[0], "-fusion", ".pdf")
        code, msg = await _run("qpdf", "--empty", "--pages", *map(str, ps), "--", str(out), timeout=180)
        quoi = f"{len(ps)} PDF fusionnés"
    elif op in ("garder", "retirer"):
        p = Path(cible).expanduser()
        if not p.is_file() or p.suffix.lower() != ".pdf":
            return _text(f"PDF introuvable : {cible}", error=True)
        total = await _pages_pdf(p)
        if not total:
            return _text("ce PDF est illisible (abîmé ou protégé par un mot de passe)", error=True)
        choisies = _liste_pages(pages, total)
        if choisies is None:
            return _text(f"pages invalides : « {pages} » (le PDF en a {total} ; ex. 1-3,5 ou 2-z)", error=True)
        gardees = choisies if op == "garder" else [n for n in range(1, total + 1) if n not in choisies]
        if not gardees:
            return _text("il ne resterait aucune page", error=True)
        out = _sortie(p, "-extrait" if op == "garder" else "-sans-pages", ".pdf")
        code, msg = await _run("qpdf", str(p), "--pages", str(p), _plages(gardees), "--", str(out), timeout=180)
        quoi = f"pages {_plages(gardees)} gardées sur {total}"
    else:
        return _text("op : fusionner, garder ou retirer", error=True)
    if code not in (0, 3) or not out.exists():          # 3 : qpdf a réussi avec des avertissements
        return _text(f"PDF impossible à écrire : {msg.strip()[-300:]}", error=True)
    n = await _pages_pdf(out)
    return _text(f"{quoi} : {out} ({n} page(s)) — l'original n'a pas été touché")


FORMATS_IMAGE = ("jpg", "png", "webp")
_IMAGES_LUES = {".jpg", ".jpeg", ".png", ".webp", ".gif", ".tif", ".tiff", ".bmp"}
WHATSAPP_LARGEUR = 1600                  # côté le plus long d'une photo envoyée : nette sur un téléphone, légère


def _taille(o: int) -> str:
    return f"{o / 1e6:.1f} Mo" if o >= 1e6 else f"{o / 1e3:.0f} Ko"


async def image(cible: str, largeur: int | None, fmt: str, noir_et_blanc: bool, whatsapp: bool) -> dict[str, Any]:
    """Redimensionner (jamais agrandir), changer de format, noir et blanc, compresser pour WhatsApp (métadonnées, dont
    la position GPS, retirées). Une copie à côté de l'original."""
    p = Path(cible).expanduser()
    if not p.is_file():
        return _text(f"image introuvable : {cible}", error=True)
    if p.suffix.lower() not in _IMAGES_LUES:
        return _text(f"format non lu ici : {p.suffix or 'sans extension'} (jpg, png, webp, gif, tiff, bmp ; pas le HEIC)",
                     error=True)
    fmt = (fmt or "").lower().lstrip(".").replace("jpeg", "jpg")
    if fmt and fmt not in FORMATS_IMAGE:
        return _text(f"format de sortie : {', '.join(FORMATS_IMAGE)}", error=True)
    source = p.suffix.lower().lstrip(".").replace("jpeg", "jpg")
    if whatsapp:
        largeur, fmt = largeur or WHATSAPP_LARGEUR, fmt or "jpg"
    fmt = fmt or (source if source in FORMATS_IMAGE else "png")
    if not (largeur or noir_et_blanc or whatsapp or fmt != source):
        return _text("dis ce qu'il faut changer : largeur, format, noir_et_blanc ou whatsapp", error=True)
    args = ["magick", f"{p}[0]", "-auto-orient"]
    if largeur:
        args += ["-resize", f"{int(largeur)}x{int(largeur)}>"]          # côté le plus long, sans jamais agrandir
    if noir_et_blanc:
        args += ["-colorspace", "Gray"]
    if fmt in ("jpg", "webp"):
        args += ["-quality", "82"]
    if fmt == "jpg":
        args += ["-background", "white", "-flatten"]                   # pas de transparence en JPEG : fond blanc
    if whatsapp:
        args += ["-strip"]
    suffixe = "-whatsapp" if whatsapp else "-nb" if noir_et_blanc and not largeur else f"-{largeur}px" if largeur else ""
    out = _sortie(p, suffixe, "." + fmt)
    code, msg = await _run(*args, str(out), timeout=120)
    if code != 0 or not out.exists():
        return _text(f"image impossible à écrire : {msg.strip()[-300:]}", error=True)
    _, dims = await _run("magick", "identify", "-format", "%wx%h", str(out), timeout=30)
    return _text(f"image prête : {out} ({dims.strip()}, {_taille(out.stat().st_size)} au lieu de "
                 f"{_taille(p.stat().st_size)}) — l'original n'a pas été touché")


async def extraire_son(cible: str) -> dict[str, Any]:
    p = Path(cible).expanduser()
    if not p.is_file():
        return _text(f"vidéo introuvable : {cible}", error=True)
    out = _sortie(p, "", ".mp3")
    code, msg = await _run("ffmpeg", "-hide_banner", "-loglevel", "error", "-i", str(p), "-vn", "-c:a", "libmp3lame",
                           "-q:a", "2", str(out), timeout=900)
    if code != 0 or not out.exists():
        out.unlink(missing_ok=True)
        if "does not contain any stream" in msg or "matches no streams" in msg:
            return _text("cette vidéo n'a pas de son", error=True)
        return _text(f"son impossible à extraire : {msg.strip()[-300:]}", error=True)
    return _text(f"son extrait : {out} ({_taille(out.stat().st_size)}) — la vidéo n'a pas été touchée")


def derniere_capture() -> Path | None:
    dossier = HOME / "Pictures"
    caps = sorted(dossier.glob("screenshot-*.png"), key=lambda f: f.stat().st_mtime)
    return caps[-1] if caps else None


async def disque(dossier: str) -> dict[str, Any]:
    p = Path(dossier or str(HOME)).expanduser()
    if not p.is_dir():
        return _text(f"dossier introuvable : {dossier}", error=True)
    enfants = [str(c) for c in p.iterdir() if not c.is_symlink()][:400]
    if not enfants:
        return _text("dossier vide")
    if shutil.which("dua"):
        code, out = await _run("dua", "--format", "bytes", "aggregate", *enfants, timeout=120, limit=200_000)
    else:                                       # dua n'est pas installé sur toutes les machines : du est toujours là
        code, out = await _run("du", "-sxB1", "--", *enfants, timeout=120, limit=200_000)
    lignes = []
    for l in out.splitlines():
        m = re.match(r"\s*(\d+)\s*b?\s+(.+)$", l.strip())
        if m and not m.group(2).strip().startswith("total"):
            lignes.append((int(m.group(1)), m.group(2).strip()))
    lignes.sort(reverse=True)

    def lisible(n: int) -> str:
        for u in ("o", "Ko", "Mo", "Go", "To"):
            if n < 1024:
                return f"{n:.0f} {u}" if u == "o" else f"{n:.1f} {u}"
            n /= 1024
        return f"{n:.1f} Po"

    top = lignes[:15]
    rows = [[Path(c).name, lisible(t)] for t, c in top]
    from jarvis_core.modules.bureau.systeme.apps_tools import _show as afficher

    afficher(f"Place prise · {p}", [{"type": "table", "title": "Les plus gros", "zone": "R", "columns": ["Élément", "Taille"],
                                     "rows": rows}], subtitle="place réellement prise")
    total = sum(t for t, _ in lignes)
    return _text(f"{p} : {lisible(total)} au total. Les plus gros : " + ", ".join(f"{r[0]} ({r[1]})" for r in rows[:8]))


async def services_liste() -> dict[str, Any]:
    code, out = await _run("systemctl", "--user", "list-units", "--type=service", "--all", "--no-pager", "--plain",
                           "--no-legend", limit=100_000)
    rows = []
    for l in out.splitlines():
        parts = l.split(None, 4)
        if len(parts) >= 4 and parts[0].endswith(".service"):
            rows.append([parts[0].removesuffix(".service"), parts[2], parts[3], (parts[4] if len(parts) > 4 else "")[:60]])
    from jarvis_core.modules.bureau.systeme.apps_tools import _show as afficher

    afficher("Services de l'utilisateur", [{"type": "table", "title": "Services", "zone": "R",
                                            "columns": ["Service", "État", "Détail", "Description"], "rows": rows[:60]}])
    actifs = [r[0] for r in rows if r[2] == "running"]
    return _text(f"{len(rows)} services, {len(actifs)} en marche : " + ", ".join(actifs[:30]))


async def service(unite: str, op: str) -> dict[str, Any]:
    unite = re.sub(r"\.service$", "", (unite or "").strip())
    if not re.fullmatch(r"[\w@.-]{1,80}", unite):
        return _text("nom de service invalide", error=True)
    if op not in ("start", "stop", "restart"):
        return _text("opération : start, stop ou restart", error=True)
    if unite == "jarvis-core":
        return _text("je ne redémarre pas mon propre cœur depuis une conversation : demande-le au terminal", error=True)
    verbe = {"start": "le démarrage", "stop": "l'arrêt", "restart": "le redémarrage"}[op]
    if refus := owner_gate.require("service_user", unite, op, what=f"{verbe} du service {unite}"):
        return _text(refus)
    code, out = await _run("systemctl", "--user", op, f"{unite}.service", timeout=60)
    _, etat = await _run("systemctl", "--user", "is-active", f"{unite}.service")
    return _text(f"{unite} : {etat.strip()}" + (f" ({out.strip()[-200:]})" if code else ""), error=code != 0)


# ── impression (CUPS, imprimante IPP sans pilote) ───────────────────────────────
IMPRIMANTE = "HP_OfficeJet_Pro_8120e"


async def _file_impression() -> str:
    """La file CUPS à utiliser : la HP si elle est déclarée, sinon l'imprimante par défaut. « » si aucune."""
    code, out = await _run("lpstat", "-v")
    if code == 0 and IMPRIMANTE in out:
        return IMPRIMANTE
    code, out = await _run("lpstat", "-d")
    m = re.search(r":\s*(\S+)\s*$", out.strip())
    return m.group(1) if code == 0 and m and "no system default" not in out else ""


async def imprimer(fichier: str, texte: str, copies: int = 1, recto_verso: bool = False, noir: bool = False) -> dict[str, Any]:
    file_ = await _file_impression()
    if not file_:
        return _text("aucune imprimante n'est déclarée sur le PC (CUPS) : il faut d'abord l'ajouter", error=True)
    if texte.strip():
        import tempfile

        tmp = Path(tempfile.mkdtemp(prefix="jarvis-impression-")) / "texte.txt"
        tmp.write_text(texte.strip() + "\n", encoding="utf-8")
        cible, quoi = tmp, "le texte"
    else:
        p = Path(fichier).expanduser()
        if not p.is_absolute():
            p = HOME / p
        if not p.is_file():
            return _text(f"rien à imprimer : donne un fichier existant (cible) ou un texte ({fichier or 'aucun fichier'})", error=True)
        cible, quoi = p, p.name
    copies = max(1, min(int(copies or 1), 20))
    args = ["lp", "-d", file_, "-n", str(copies), "-t", f"Jarvis · {quoi}"[:60]]
    if recto_verso:
        args += ["-o", "sides=two-sided-long-edge"]
    if noir:
        args += ["-o", "print-color-mode=monochrome"]
    code, out = await _run(*args, str(cible), timeout=60)
    if code != 0:
        return _text(f"impression refusée : {out.strip()[-300:]}", error=True)
    tache = re.search(r"(\S+-\d+)", out)
    return _text(f"envoyé à l'imprimante ({quoi}, {copies} exemplaire{'s' if copies > 1 else ''}"
                 f"{', recto-verso' if recto_verso else ''}{', noir et blanc' if noir else ''})"
                 + (f" — tâche {tache.group(1)}" if tache else "") + ". Vérifie avec appli imprimante.")


def _encres() -> dict[str, int]:
    """Niveaux d'encre lus dans Home Assistant (intégration IPP) : {couleur: %}. {} si indisponible."""
    import os
    from urllib import request as rq

    url = (os.environ.get("JARVIS_HASS_URL") or "http://127.0.0.1:8123").rstrip("/")
    jeton = (os.environ.get("JARVIS_HASS_TOKEN") or "").strip()
    if not jeton:
        return {}
    try:
        with rq.urlopen(rq.Request(f"{url}/api/states", headers={"Authorization": f"Bearer {jeton}"}), timeout=8) as r:
            etats = json.loads(r.read().decode())
    except Exception:  # noqa: BLE001
        return {}
    noms = {"black": "noir", "cyan": "cyan", "magenta": "magenta", "yellow": "jaune"}
    out = {}
    for e in etats:
        m = re.match(r"sensor\.hp_officejet_pro_8120e_series_(\w+)_cartridge$", e.get("entity_id", ""))
        if m and str(e.get("state", "")).isdigit():
            out[noms.get(m.group(1), m.group(1))] = int(e["state"])
    return out


async def imprimante() -> dict[str, Any]:
    file_ = await _file_impression()
    _, etat = await _run("lpstat", "-p", file_) if file_ else (1, "")
    _, attente = await _run("lpstat", "-o", file_) if file_ else (1, "")
    taches = [l.split()[0] for l in attente.splitlines() if l.strip()]
    encres = await asyncio.to_thread(_encres)
    from jarvis_core.modules.bureau.systeme.apps_tools import _show as afficher

    panels: list[dict[str, Any]] = []
    if encres:
        panels.append({"type": "stats", "title": "Encre", "zone": "R",
                       "items": [{"label": c.capitalize(), "value": v, "unit": "%"} for c, v in encres.items()]})
    panels.append({"type": "table", "title": "File d'attente", "zone": "L", "columns": ["Tâche"],
                   "rows": [[t] for t in taches] or [["vide"]]})
    afficher("Imprimante · HP OfficeJet Pro 8120e", panels, subtitle=("prête" if "inactive" in etat or "idle" in etat
                                                                       else etat.strip()[:60] or "non déclarée sur le PC"))
    basses = [c for c, v in encres.items() if v <= 15]
    return _text(f"imprimante : {'déclarée (' + file_ + ')' if file_ else 'pas encore déclarée sur le PC'} ; "
                 f"{etat.strip()[:120] or 'état inconnu'} ; {len(taches)} tâche(s) en attente ; encre : "
                 + (", ".join(f"{c} {v} %" for c, v in encres.items()) or "inconnue")
                 + (f" — presque vide : {', '.join(basses)}" if basses else ""))


# ── l'outil ─────────────────────────────────────────────────────────────────────
ACTIONS = ["liste", "ouvrir", "bureau", "fermer", "etat", "convertir", "couper_video", "annoter", "theme", "disque",
           "services", "service", "jeu", "enregistrer", "capture", "imprimer", "imprimante", "pdf", "image", "extraire_son"]


@tool(
    "appli",
    "TOUTES les applications d'Omarchy (Obsidian, Omawrite, LibreOffice, Omacalc, Xournal++, lecteur PDF, Pinta, Tensaku, "
    "imv, mpv, VLC, Omacut, Kdenlive, OBS, cliamp, Chromium, LocalSend, Moonlight, Aether, Fichiers, Disques, dua, btop, "
    "lazydocker, lazygit, uuctl, Voxtype, VS Code, Neovim, terminal, et les applis web HEY, Basecamp, "
    "Google Contacts / Maps / Messages / Photos, YouTube, X, Discord, Zoom, Home Assistant, Facebook). "
    "action ouvrir : `nom` (+ `cible` fichier, dossier ou lien) ; la VRAIE fenêtre de l'appli s'affiche DANS l'interface "
    "(`interface` false = sur le bureau). Ensuite tu la pilotes à l'écran (screen_look puis computer), guidé par la fiche "
    "renvoyée ; agrandir / réduire : affichage avec l'id md-appli-<id>. bureau : la sort de l'interface (elle reste "
    "ouverte) ; fermer ; etat ; liste (le catalogue, affiché). Commandes directes : convertir (`cible` fichier, `format` "
    "pdf, docx, xlsx… ; .xopp → PDF), couper_video (`cible`, `debut`, `fin` en s ou mm:ss), pdf (`op` fusionner : `fichiers` ; "
    "garder / retirer : `cible` + `pages` ex. 1-3,5), image (`cible` ; `largeur`, `format` jpg/png/webp, `noir_et_blanc`, "
    "`whatsapp` true = compressée pour l'envoi), extraire_son (`cible` vidéo → MP3), annoter (`cible` image, sinon "
    "la dernière capture, dans Tensaku), theme (`cible` image → thème Aether, ou `theme` nom d'un thème Omarchy), disque "
    "(`cible` dossier : ce qui prend de la place), services (liste) / service (`service` + `op` start, stop, restart : "
    "accord du propriétaire), jeu (`hote` + `jeu` Moonlight ; sans `jeu` : la liste), enregistrer (`op` start / stop : "
    "enregistrement de l'écran), capture (capture d'écran enregistrée). IMPRESSION (HP OfficeJet Pro 8120e) : imprimer "
    "(`cible` fichier, ou `texte` dicté ; `copies`, `recto_verso`, `noir_et_blanc`) ; imprimante (état, file d'attente, "
    "niveaux d'encre, affichés). Restaurer le système (instantanes) : tu OUVRES l'outil, tu ne choisis jamais toi-même.",
    {"type": "object", "properties": {
        "action": {"type": "string", "enum": ACTIONS}, "nom": {"type": "string"}, "cible": {"type": "string"},
        "interface": {"type": "boolean"}, "format": {"type": "string"}, "debut": {"type": "string"}, "fin": {"type": "string"},
        "theme": {"type": "string"}, "service": {"type": "string"}, "op": {"type": "string"}, "hote": {"type": "string"},
        "jeu": {"type": "string"}, "texte": {"type": "string"}, "copies": {"type": "integer", "minimum": 1, "maximum": 20},
        "recto_verso": {"type": "boolean"}, "noir_et_blanc": {"type": "boolean"},
        "fichiers": {"type": "array", "items": {"type": "string"}, "maxItems": 30}, "pages": {"type": "string"},
        "largeur": {"type": "integer", "minimum": 16, "maximum": 8000}, "whatsapp": {"type": "boolean"}},
     "required": ["action"], "additionalProperties": False},
)
async def appli(a: dict[str, Any]) -> dict[str, Any]:
    action = a["action"]
    if action == "liste":
        return _liste()
    if action == "etat":
        return await _etat()
    if action == "convertir":
        return await convertir(str(a.get("cible") or ""), str(a.get("format") or "pdf"))
    if action == "couper_video":
        return await couper_video(str(a.get("cible") or ""), str(a.get("debut") or ""), str(a.get("fin") or ""))
    if action == "pdf":
        return await pdf(str(a.get("op") or ""), [str(f) for f in a.get("fichiers") or []], str(a.get("cible") or ""),
                         str(a.get("pages") or ""))
    if action == "image":
        return await image(str(a.get("cible") or ""), a.get("largeur"), str(a.get("format") or ""),
                           bool(a.get("noir_et_blanc")), bool(a.get("whatsapp")))
    if action == "extraire_son":
        return await extraire_son(str(a.get("cible") or ""))
    if action == "disque":
        return await disque(str(a.get("cible") or ""))
    if action == "services":
        return await services_liste()
    if action in ("service", "theme", "enregistrer") and _child():
        return _text("c'est un enfant qui parle : ça attendra une grande personne.", error=True)
    if action == "service":
        return await service(str(a.get("service") or ""), str(a.get("op") or ""))
    if action == "theme":
        return await _theme(str(a.get("cible") or ""), str(a.get("theme") or ""))
    if action == "jeu":
        return await _jeu(str(a.get("hote") or ""), str(a.get("jeu") or ""))
    if action == "enregistrer":
        return await _enregistrer(str(a.get("op") or "start"))
    if action == "imprimer":
        return await imprimer(str(a.get("cible") or ""), str(a.get("texte") or ""), int(a.get("copies") or 1),
                              bool(a.get("recto_verso")), bool(a.get("noir_et_blanc")))
    if action == "imprimante":
        return await imprimante()
    if action == "capture":
        code, out = await _run("omarchy", "capture", "screenshot", "fullscreen", "save", timeout=30)
        cap = derniere_capture()
        return _text(f"capture enregistrée : {cap}" if code == 0 and cap else f"capture impossible : {out.strip()[-200:]}",
                     error=code != 0)
    if action == "annoter":
        cible = str(a.get("cible") or "") or str(derniere_capture() or "")
        if not cible:
            return _text("aucune capture d'écran trouvée dans ~/Pictures", error=True)
        return await _ouvrir("tensaku", cible, a.get("interface", True) is not False)
    i = trouver(str(a.get("nom") or ""))
    if not i:
        return _text(f"application inconnue : « {a.get('nom')} ». Appelle appli liste.", error=True)
    if action == "ouvrir":
        return await _ouvrir(i, str(a.get("cible") or ""), a.get("interface", True) is not False)
    if action == "bureau":
        _panneau_fermer(i)
        return _text(f"{CATALOGUE[i]['nom']} est sortie de l'interface : elle reste ouverte sur le bureau.")
    if action == "fermer":
        w = await fenetre_de(i)
        _panneau_fermer(i)
        if not w:
            return _text(f"{CATALOGUE[i]['nom']} n'est pas ouverte")
        await _hypr(f'hl.dsp.window.close({{ window = "address:{w["address"]}" }})')
        return _text(f"{CATALOGUE[i]['nom']} fermée")
    return _text(f"action inconnue : {action}", error=True)


async def _ouvrir(i: str, cible: str, dans_interface: bool) -> dict[str, Any]:
    f = CATALOGUE[i]
    if i == "tensaku" and not cible:          # sans image, Tensaku ouvre un sélecteur de fichiers : la dernière capture
        cible = str(derniere_capture() or "")
    cible, err = cible_valide(i, cible)
    if err:
        return _text(err, error=True)
    avant, cmd = {c.get("address") for c in await _clients()}, argv(i, cible)
    prog = cmd[cmd.index("-e") + 1] if f.get("terminal") and "-e" in cmd else cmd[0]
    if not shutil.which(prog):
        return _text(f"{f['nom']} n'est pas installée sur ce PC : dis-le, sans chercher d'autre chemin.", error=True)
    _spawn(*cmd)
    w = await _attendre_fenetre(i, avant)
    if not w:
        return _text(f"{f['nom']} a été lancée mais sa fenêtre n'est pas apparue (lente à démarrer ?) : réessaie appli etat.",
                     error=True)
    detail = Path(cible).name if cible and not cible.startswith("http") else ""
    if dans_interface:
        await poser(i, w, detail)
        ou = "dans l'interface"
    else:
        await _hypr(f'hl.dsp.focus({{ window = "address:{w["address"]}" }})')
        ou = "sur le bureau"
    fiche = f" Pour la piloter : {f['fiche']}." if f.get("fiche") else ""
    return _text(f"{f['nom']} ouverte {ou}{' sur ' + detail if detail else ''} ({f['quoi']}). Panneau md-appli-{i}.{fiche} "
                 "Regarde l'écran (screen_look) avant de cliquer.")


def _liste() -> dict[str, Any]:
    from jarvis_core.modules.bureau.systeme.apps_tools import _show as afficher

    panels = []
    for fam, (titre, couleur) in FAMILLES.items():
        rows = [[f["nom"], f["quoi"].split(" ; ")[0]] for f in CATALOGUE.values() if f["famille"] == fam]
        if rows:
            panels.append({"type": "table", "title": titre, "zone": "R" if len(panels) % 2 else "L",
                           "columns": ["Application", "Ce qu'elle fait"], "rows": rows})
    afficher("Les applications que je pilote", panels, subtitle=f"{len(CATALOGUE)} applications d'Omarchy")
    texte = "; ".join(f"{i} = {f['nom']} ({f['quoi'].split(' ; ')[0]})" for i, f in CATALOGUE.items())
    return _text(f"{len(CATALOGUE)} applications : {texte}")


async def _etat() -> dict[str, Any]:
    clients = await _clients()
    ouvertes = []
    for i, f in CATALOGUE.items():
        if any(_correspond(c, i) for c in clients):
            ouvertes.append(f["nom"] + (" (dans l'interface)" if i in _ouvertes else ""))
    return _text("ouvertes : " + (", ".join(sorted(set(ouvertes))) or "aucune des applis du catalogue"))


async def _theme(image: str, nom: str) -> dict[str, Any]:
    if nom:
        code, out = await _run("omarchy", "theme", "set", nom, timeout=60)
        return _text(f"thème « {nom} » appliqué" if code == 0 else f"thème impossible : {out.strip()[-200:]}", error=code != 0)
    p = Path(image).expanduser()
    if not p.is_file():
        return _text("donne une image (cible) pour créer un thème, ou le nom d'un thème (theme)", error=True)
    code, out = await _run("aether", "--generate", str(p), timeout=180)
    return _text(f"thème créé par Aether à partir de {p.name} et appliqué" if code == 0
                 else f"Aether n'a pas pu créer le thème : {out.strip()[-200:]}", error=code != 0)


async def _jeu(hote: str, jeu: str) -> dict[str, Any]:
    if not re.fullmatch(r"[\w.-]{1,64}", hote or ""):
        return _text("donne le PC où tourne le jeu (hote : nom ou adresse du PC équipé de Sunshine)", error=True)
    if not jeu:
        code, out = await _run("moonlight", "list", hote, timeout=40)
        return _text(f"jeux disponibles sur {hote} : {out.strip()[-1500:]}" if code == 0
                     else f"Moonlight ne joint pas {hote} (appairé ? allumé ?) : {out.strip()[-200:]}", error=code != 0)
    avant = {c.get("address") for c in await _clients()}
    _spawn("moonlight", "stream", hote, jeu)
    w = await _attendre_fenetre("moonlight", avant, 30)
    return _text(f"« {jeu} » lancé depuis {hote}" if w else f"Moonlight a été lancé mais la partie n'est pas apparue",
                 error=not w)


async def _enregistrer(op: str) -> dict[str, Any]:
    if op == "stop":
        code, out = await _run("omarchy", "capture", "screenrecording", "--stop-recording", timeout=30)
        return _text("enregistrement arrêté (dans ~/Videos)" if code == 0 else out.strip()[-200:], error=code != 0)
    _spawn("omarchy", "capture", "screenrecording", "--fullscreen", "--with-desktop-audio")
    return _text("enregistrement de l'écran lancé (son du bureau compris) ; appli enregistrer op stop pour l'arrêter")


APPLIS_TOOLS = [appli]

__all__ = ["APPLIS_TOOLS", "CATALOGUE", "argv", "cible_valide", "trouver"]
