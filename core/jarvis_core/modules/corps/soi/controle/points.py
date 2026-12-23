"""Les points du check système : ce que Jarvis vérifie de lui-même, du ProDesk, du réseau de la maison et des satellites.

Chaque contrôle LIT, sans rien changer ni rien dépenser, et rend un `Constat`. Il ne devine jamais : ce qu'il n'a pas pu
lire est « rien » (non vérifié), jamais « ok ». Les projets du propriétaire n'en font pas partie.

  v : ok (bon) · warn (à surveiller) · crit (critique) · rien (non vérifié)
"""
from __future__ import annotations

import json
import os
import shutil
import socket
import struct
import subprocess
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from . import etat

DONNEES = Path.home() / ".local/share/jarvis"
DEPOT = Path(__file__).resolve().parents[6]
PORTS_LOCAUX = {8767: "pont", 8771: "accès MCP", 8772: "réglages"}
PORTS_SENSIBLES = {2375: "Docker", 3306: "MySQL", 5432: "PostgreSQL", 6379: "Redis", 9200: "OpenSearch", 11434: "Ollama", 27017: "MongoDB"}


@dataclass
class Constat:
    v: str
    d: str                                             # le constat, en une ligne
    w: str = ""                                        # ce que ça veut dire
    etapes: tuple[str, ...] = ()                       # pour corriger soi-même
    q: str = ""                                        # la demande proposée à Jarvis
    risque: str = ""
    serie: dict[str, Any] | None = None                # {t, d, u, s, b, l} : le graphique
    appareils: list[dict[str, str]] = field(default_factory=list)


@dataclass(frozen=True)
class Point:
    code: str
    nom: str
    lire: Callable[[], Constat]


@dataclass(frozen=True)
class Systeme:
    code: str
    nom: str
    role: str                                          # critique · redondant · support
    quoi: str
    points: tuple[Point, ...]


# ── lectures communes ────────────────────────────────────────────────────────────────────────────────────────────────
def _cmd(*argv: str, delai: float = 6.0) -> tuple[int, str]:
    try:
        r = subprocess.run(argv, capture_output=True, text=True, timeout=delai)
        return r.returncode, r.stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return 127, ""


def _tcp(hote: str, port: int, delai: float = 2.5) -> bool:
    try:
        with socket.create_connection((hote, port), delai):
            return True
    except OSError:
        return False


def _service(nom: str, quoi: str, *, v: str = "crit") -> Constat:
    from jarvis_core.brain import sante

    actif = sante.service_actif(nom, utilisateur=True)
    if actif is None:
        return Constat("rien", "Service illisible")
    return Constat("ok", "En marche") if actif else Constat(
        v, "Arrêté", f"{quoi} ne tourne plus sur le ProDesk.", ("Relancer le service", "Refaire ce contrôle"),
        f"{quoi} est arrêté. Regarde pourquoi dans le journal, et demande-moi avant de le relancer.")


def _ecoutes() -> list[tuple[str, int]] | None:
    code, sortie = _cmd("ss", "-ltnH")
    if code:
        return None
    out = []
    for ligne in sortie.splitlines():
        champs = ligne.split()
        if len(champs) > 3 and champs[3].rpartition(":")[2].isdigit():
            hote, _, port = champs[3].rpartition(":")
            out.append((hote.strip("[]"), int(port)))
    return out


def _local(hote: str) -> bool:
    return hote.startswith("127.") or hote == "::1"


def _diag(domaine: str, nom: str) -> dict[str, Any] | None:
    from jarvis_core.desktop import diagnostic

    d = diagnostic.diagnostiquer(domaine)["domaines"]
    return next((c for c in d[0]["controles"] if c["nom"] == nom), None) if d else None


def _du_diag(domaine: str, nom: str, bon: str, w: str, *, v: str = "crit") -> Constat:
    c = _diag(domaine, nom)
    if c is None or c["ok"] is None:
        return Constat("rien", "Pas pu vérifier")
    return Constat("ok", bon) if c["ok"] else Constat(v, str(c["detail"])[:60].capitalize(), w, q=f"{nom} : {w} Trouve la cause et propose-moi une solution.")


def _jours(s: float) -> str:
    return f"{int(s // 86400)} jours" if s >= 172800 else f"{max(1, int(s // 3600))} h"


# ── Vital ────────────────────────────────────────────────────────────────────────────────────────────────────────────
def coeur() -> Constat:
    from jarvis_core.socle.registre import modules

    return Constat("ok", f"En marche, {len(modules._MODULES)} modules")  # noqa: SLF001 — lecture du registre


def pont() -> Constat:
    ecoutes = _ecoutes()
    if ecoutes is None:
        return Constat("rien", "Ports illisibles")
    ouverts = sorted({PORTS_LOCAUX[p] for h, p in ecoutes if p in PORTS_LOCAUX and not _local(h)})
    if ouverts:
        return Constat("crit", "Ouvert au réseau", f"Réservé au ProDesk, mais joignable depuis la maison : {', '.join(ouverts)}.",
                       ("Remettre l'écoute sur 127.0.0.1",), "Un port interne de Jarvis est ouvert au réseau. Referme-le.", "Élevé")
    absents = [n for p, n in PORTS_LOCAUX.items() if p not in {q for _, q in ecoutes}]
    return Constat("warn", f"Muet : {', '.join(absents)}") if absents else Constat("ok", "Répond, fermé au réseau")


def cerveau() -> Constat:
    from jarvis_core.desktop import diagnostic

    ko = [c for c in diagnostic.cerveau() if c["ok"] is False]
    return Constat("ok", "Prêt, aucun appel fait") if not ko else Constat("warn", str(ko[0]["detail"])[:60].capitalize(),
                   "Le cerveau principal n'est pas prêt. La relève peut répondre à sa place.", q="Le cerveau principal n'est pas prêt. Dis-moi ce qui manque.")


def memoire() -> Constat:
    base = DONNEES / "memoire"
    if not base.is_dir():
        return Constat("crit", "Dossier introuvable", "La mémoire de Jarvis n'est pas à sa place.", risque="Élevé")
    taille = sum(f.stat().st_size for f in base.rglob("*") if f.is_file())
    return Constat("ok", f"{taille / 1e6:.0f} Mo sur le disque") if os.access(base, os.W_OK) else Constat("crit", "Lecture seule")


# ── Sens ─────────────────────────────────────────────────────────────────────────────────────────────────────────────
def camera() -> Constat:
    return Constat("ok", "Détectée") if list(Path("/dev").glob("video*")) else Constat(
        "warn", "Aucune caméra", "Jarvis ne peut pas reconnaître les visages : les actions critiques resteront refusées.",
        ("Rebrancher la caméra",), risque="Faible")


# ── Protection ───────────────────────────────────────────────────────────────────────────────────────────────────────
def pare_feu() -> Constat:
    noms = ("ufw", "firewalld", "nftables")
    etats = [_cmd("systemctl", "is-active", n)[1] for n in noms]
    if "active" in etats:
        return Constat("ok", "Actif")
    return Constat("rien", "Pas pu vérifier") if not any(etats) else Constat(
        "crit", "Arrêté", "Rien ne filtre ce qui arrive sur le ProDesk.", ("Rallumer le pare-feu",),
        "Le pare-feu est arrêté. Propose-moi la commande pour le rallumer.", "Élevé")


def secrets() -> Constat:
    chemins = [p for p in (DEPOT / "core/.env", Path.home() / ".config/jarvis/jarvis.toml") if p.exists()]
    if not chemins:
        return Constat("rien", "Aucun fichier trouvé")
    ouverts = [p.name for p in chemins if p.stat().st_mode & 0o077]
    return Constat("ok", "Lisibles par vous seul") if not ouverts else Constat(
        "crit", f"Lisible par d'autres : {', '.join(ouverts)}", "Un autre compte de la machine pourrait lire vos clés.",
        ("Remettre les droits à 600",), "Remets les droits de mes fichiers de réglages à 600.", "Élevé")


def portes() -> Constat:
    ecoutes = _ecoutes()
    if ecoutes is None:
        return Constat("rien", "Ports illisibles")
    noms = sorted({PORTS_SENSIBLES[p] for h, p in ecoutes if p in PORTS_SENSIBLES and not _local(h)})
    return Constat("ok", "Aucun service sensible ouvert") if not noms else Constat(
        "warn", f"Ouvert à la maison : {', '.join(noms)}"[:60], "Un appareil du réseau pourrait essayer de s'y connecter.",
        ("Vérifier qui s'en sert", "Le limiter au ProDesk, ou l'arrêter"),
        f"{', '.join(noms)} : ouvert sur le réseau de la maison. Dis-moi à quoi ça sert et propose de le limiter au ProDesk.", "Moyen")


def journal_gardes() -> Constat:
    from jarvis_core.socle.securite import journal

    b = journal.verifier()
    if not b.intacte:
        return Constat("crit", "Une ligne a été modifiée", f"Le journal n'est plus intact : {b.raison}.", risque="Élevé",
                       q="Le journal des gardes n'est plus intact. Montre-moi où, sans rien réécrire.")
    return Constat("ok", f"Intact, {b.lignes} lignes") if b.lignes else Constat(
        "rien", "Encore vide", "Le journal existe, mais il n'y a rien à contrôler.", ("Faire une action protégée", "Refaire ce contrôle"),
        "Vérifie que les gardes écrivent bien dans leur journal.")


# ── Réseau ───────────────────────────────────────────────────────────────────────────────────────────────────────────
def _machines() -> list[dict[str, Any]]:
    from jarvis_core.modules.maison.reseau import decouverte

    fin = time.monotonic() + 25
    while not (m := decouverte.machines()) and time.monotonic() < fin:   # premier balayage en cours ailleurs
        time.sleep(0.5)
    return m


def appareils() -> Constat:
    m = _machines()
    return Constat("ok", f"{len(m)} allumés à la maison") if m else Constat("rien", "Balayage impossible")


def _sans_nom(h: dict[str, Any]) -> bool:
    nom = str(h.get("nom") or "").lower()
    return not nom or "inconnu" in nom or nom.startswith(("android_", "android-", "esp_", "esp-", "ga-", "localhost"))


def inconnus() -> Constat:
    m = _machines()
    if not m:
        return Constat("rien", "Balayage impossible")
    connus = set(etat.lire()["reconnus"])
    vus = [{"cle": etat.empreinte(str(h.get("mac") or h.get("nom"))), "nom": str(h.get("nom") or "Sans nom"),
            "marque": str(h.get("fabricant") or "marque cachée")} for h in m if _sans_nom(h)]
    vus = [x for x in vus if x["cle"] not in connus]
    return Constat("ok", "Tous reconnus") if not vus else Constat(
        "warn", f"{len(vus)} à reconnaître", "Ils sont connectés sans nom clair. Ils sont peut-être à vous, Jarvis ne peut pas le deviner.",
        (), "Aide-moi à reconnaître les appareils inconnus du réseau. Ne bloque rien sans mon accord.", "À évaluer", appareils=vus[:6])


def internet() -> Constat:
    return Constat("ok", "Répond") if _tcp("1.1.1.1", 443) or _tcp("9.9.9.9", 443) else Constat(
        "crit", "Coupé", "Sans Internet, Jarvis n'a plus ni son cerveau principal ni sa voix en ligne.", ("Regarder la box",), risque="Élevé")


def _pi() -> str:
    """L'adresse du Pi du salon sur le réseau de la maison, d'après le balayage ; vide s'il n'y est pas."""
    return next((str(h.get("ip") or "") for h in _machines() if str(h.get("nom") or "").lower().startswith("jarvis-salon")), "")


def filtre() -> Constat:
    ip = _pi()
    if not ip:
        return Constat("rien", "Pi absent du réseau")
    q = struct.pack(">HHHHHH", 7, 256, 1, 0, 0, 0) + b"\x07example\x03com\x00" + struct.pack(">HH", 1, 1)
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.settimeout(3)
            s.sendto(q, (ip, 53))
            r = s.recv(512)
        return Constat("ok", "Répond") if r[3] & 15 == 0 else Constat("warn", "Répond avec une erreur")
    except OSError:
        return Constat("warn", "Ne répond pas", "Le filtre de publicités du Pi ne répond plus. La maison garde Internet tant qu'elle ne passe pas par lui.",
                       q="Le filtre Pi-hole du Pi ne répond plus. Regarde pourquoi, en lecture seule.", risque="Faible")


def alarme() -> Constat:
    ip = etat.lire()["alarme"]
    if not ip:
        return Constat("rien", "Adresse non donnée à Jarvis")
    if any(ip in (h.get("ips") or []) for h in _machines()) or _tcp(ip, 443) or _tcp(ip, 80):
        return Constat("ok", "Présente sur le réseau")
    return Constat("warn", "Muette à son adresse", "Elle a pu changer d'adresse ou être débranchée. Ça ne dit pas si l'alarme protège encore la maison.",
                   ("Vérifier l'alarme dans son application", "Regarder si la centrale est allumée"),
                   "Retrouve la centrale d'alarme sur le réseau, en lecture seule, et dis-moi si elle est joignable.", "Élevé si elle est éteinte")


# ── Satellites (un point par appareil enregistré) ────────────────────────────────────────────────────────────────────
def satellite(ident: str) -> Constat:
    from jarvis_core.modules.satellites.registre import routage

    reg = routage.registre()
    dev = reg.get_device(ident) if reg is not None else None
    if dev is None:
        return Constat("rien", "Registre illisible")
    if dev.online:
        return Constat("ok", "Connecté à Jarvis")
    depuis = _jours(time.time() - dev.last_seen) if dev.last_seen else ""
    absent = f"Absent depuis {depuis}" if depuis else "Jamais vu"
    if dev.type == "raspberry_pi":
        ip = _pi()
        if ip:
            repond = _tcp(ip, 8770)
            return Constat("warn", "Allumé, mais Jarvis ne le voit pas",
                           ("Son logiciel répond sur le réseau de la maison, mais il ne se signale plus à Jarvis" if repond else
                            "Il est sur le réseau, mais son logiciel ne répond pas") + (f" depuis {depuis}." if depuis else "."),
                           ("Vérifier l'adresse du Pi dans les réglages de Jarvis", "Refaire ce contrôle"),
                           "Le Pi du salon est allumé mais Jarvis ne le voit pas. Compare l'adresse réglée et celle du réseau de la maison, "
                           "puis propose la correction. Demande-moi avant de redémarrer.", "Faible")
        return Constat("warn", absent, "Il n'est pas sur le réseau : éteint, débranché ou sans Wi-Fi.", ("Vérifier qu'il est branché",),
                       "Préviens-moi quand le Pi du salon revient sur le réseau.", "Faible")
    return Constat("warn", absent, "Son application Jarvis n'est pas connectée. L'appareil est peut-être éteint.",
                   ("Allumer l'appareil", "Ouvrir l'application Jarvis", "Refaire ce contrôle"), "Préviens-moi dès que cet appareil se reconnecte.", "Faible")


def _satellites() -> tuple[Point, ...]:
    from jarvis_core.modules.satellites.registre import routage

    reg = routage.registre()
    devs = [d for d in (reg.get_device(x["device_id"]) for x in reg.list_devices()) if d is not None] if reg is not None else []
    noms = {"raspberry_pi": "Pi", "tablet": "Tablette", "phone": "Téléphone", "nuc": "ProDesk"}
    out, vus = [], set()
    for i, d in enumerate(devs[:8], 1):
        nom = noms.get(d.type) or d.label or d.type
        if d.type == "raspberry_pi" and routage.piece(d):
            nom = f"Pi, {routage.piece(d)}"
        nom = nom if nom not in vus else f"{nom} {i}"
        vus.add(nom)
        out.append(Point(f"SAT-{i}", nom, lambda ident=d.device_id: satellite(ident)))
    return tuple(out)


# ── Relève ───────────────────────────────────────────────────────────────────────────────────────────────────────────
def piper() -> Constat:
    n = len(list((DONNEES.parent / "piper").rglob("*.onnx")))
    return Constat("ok", f"Piper, {n} voix") if n else Constat("warn", "Aucune voix locale", "Sans Internet, Jarvis serait muet.", risque="Faible")


def local() -> Constat:
    from urllib.request import urlopen

    try:
        with urlopen("http://127.0.0.1:11434/api/tags", timeout=3) as r:  # noqa: S310 — adresse locale fixe
            n = len(json.load(r).get("models") or [])
    except (OSError, ValueError):
        return Constat("warn", "Ollama ne répond pas", "Le modèle local ne pourrait pas prendre la relève.", risque="Faible",
                       q="Ollama ne répond plus. Regarde son service et propose-moi quoi faire.")
    return Constat("ok", f"{n} modèle{'s' if n > 1 else ''} prêt{'s' if n > 1 else ''}") if n else Constat("warn", "Aucun modèle installé")


def releve() -> Constat:
    chemins = (Path.home() / ".local/bin", Path.home() / ".local/share/mise/shims", Path.home() / ".local/state/omarchy/agent-accounts/bin")
    la = [n for n in ("grok", "codex", "opencode") if shutil.which(n) or any((c / n).exists() for c in chemins)]
    return Constat("ok", f"Installé : {', '.join(la)}") if la else Constat("warn", "Aucun autre cerveau", "Si le cerveau principal tombe, il ne reste que le modèle local.", risque="Faible")


def sauvegarde() -> Constat:
    dossiers = [p for p in (DONNEES / "sauvegardes").glob("20*") if p.is_dir()]
    if not dossiers:
        return Constat("warn", "Aucune sauvegarde", "Une panne du disque ferait perdre la mémoire de Jarvis.", q="Fais une sauvegarde de ta mémoire.", risque="Moyen")
    age = time.time() - max(p.stat().st_mtime for p in dossiers)
    return Constat("ok", f"Il y a {_jours(age)}") if age < 7 * 86400 else Constat(
        "warn", f"Vieille de {_jours(age)}", "Ce qui s'est passé depuis serait perdu en cas de panne.", ("Lancer une sauvegarde",), "Fais une sauvegarde de ta mémoire.", "Moyen")


# ── Machine ──────────────────────────────────────────────────────────────────────────────────────────────────────────
def _par_heure(lignes: list[tuple[int, float]], reunir: Callable[[list[float]], float]) -> list[float]:
    """24 valeurs, de la plus ancienne à maintenant : ce que `reunir` fait des relevés de chaque heure (0 si aucun)."""
    ici = int(time.time() // 3600)
    seaux: list[list[float]] = [[] for _ in range(24)]
    for quand, v in lignes:
        i = 23 - (ici - quand // 3600)
        if 0 <= i < 24:
            seaux[i].append(v)
    return [round(reunir(s), 1) if s else 0 for s in seaux]


def temperature() -> Constat:
    from jarvis_core.brain import sante

    t = sante.temperature()
    if t is None:
        return Constat("rien", "Capteur illisible")
    seuil = float(os.environ.get("JARVIS_ALERTE_TEMP") or 90)
    _, sortie = _cmd("journalctl", "--user", "-u", "jarvis-temp-log", "--since", "-24 h", "-o", "short-unix", "--no-pager")
    lignes = []
    for ligne in sortie.splitlines():
        if "paquet=" in ligne:
            try:
                lignes.append((int(float(ligne.split()[0])), float(ligne.split("paquet=")[1].split("°")[0])))
            except (ValueError, IndexError):
                continue
    h = _par_heure(lignes, max)
    haut = max([t, *h])
    serie = {"t": f"Maximum par heure, seuil à {seuil:.0f} °C", "d": h, "u": " °C", "s": seuil, "b": 50} if lignes else None
    if t >= seuil or haut >= seuil:
        chaudes = sum(1 for x in h if x >= seuil)
        return Constat("crit" if t >= seuil + 5 else "warn", f"{haut:.0f} °C au plus haut, {t:.0f} °C ici",
                       f"Le processeur a atteint {seuil:.0f} °C pendant {chaudes} des 24 dernières heures.",
                       ("Nettoyer le ventilateur", "Passer le profil d'énergie sur « équilibré »", "Refaire ce contrôle demain"),
                       "Le processeur chauffe trop. Trouve ce qui le charge le plus et propose-moi un réglage plus frais.", "Moyen", serie)
    return Constat("ok", f"{t:.0f} °C, {haut:.0f} °C au plus haut", serie=serie)


def vive() -> Constat:
    from jarvis_core.brain import sante

    m = sante.memoire_disponible_pct()
    return Constat("rien", "Illisible") if m is None else Constat("ok" if m >= 15 else "warn" if m >= 5 else "crit", f"{m:.0f} % libre",
                   "" if m >= 15 else "Le ProDesk risque de ralentir.", q="" if m >= 15 else "La mémoire vive est presque pleine. Dis-moi ce qui la remplit.")


def disque() -> Constat:
    from jarvis_core.brain import sante

    d = sante.disques()
    if not d:
        return Constat("rien", "Illisible")
    p = max(d.values())
    return Constat("ok" if p < 85 else "warn" if p < 95 else "crit", f"{p:.0f} % utilisé", "" if p < 85 else "Le disque se remplit.",
                   q="" if p < 85 else "Le disque se remplit. Montre-moi ce qui prend le plus de place, sans rien supprimer.")


def services() -> Constat:
    noms, lus = [], False
    for portee in ((), ("--user",)):
        code, s = _cmd("systemctl", *portee, "--failed", "--no-legend", "--plain")
        lus = lus or code == 0
        noms += [ligne.split()[0] for ligne in s.splitlines() if ligne.strip()]
    if not lus:
        return Constat("rien", "Illisible")
    return Constat("ok", "Aucun en échec") if not noms else Constat("warn", f"{len(noms)} en échec", ", ".join(noms[:4]) + ".",
                   ("Lire le journal du service", "Le relancer"), f"Ces services sont en échec : {', '.join(noms[:4])}. Trouve pourquoi.", "Moyen")


def noyau() -> Constat:
    return Constat("ok", "À jour") if Path(f"/usr/lib/modules/{os.uname().release}").is_dir() else Constat(
        "warn", "Redémarrage en attente", "Une mise à jour a remplacé le noyau. Le PC doit redémarrer pour s'en servir.", ("Redémarrer le PC",),
        "Un redémarrage du PC est en attente. Propose-moi un bon moment.", "Faible")


# ── Liens ────────────────────────────────────────────────────────────────────────────────────────────────────────────
def alertes() -> Constat:
    from urllib.parse import urlsplit

    u = urlsplit(os.environ.get("JARVIS_NTFY_URL", "").strip())
    if not u.hostname:
        return Constat("rien", "Pas réglées")
    return Constat("ok", "Le serveur répond") if _tcp(u.hostname, u.port or (443 if u.scheme == "https" else 80), 4) else Constat(
        "crit", "Le serveur ne répond plus", "Les alertes de Jarvis n'arrivent plus sur votre téléphone.",
        ("Vérifier que le serveur d'alertes est allumé", "Refaire ce contrôle"),
        "Mes alertes n'arrivent plus sur mon téléphone. Trouve une solution gratuite et montre-la-moi avant de l'installer.", "Moyen")


def maison() -> Constat:
    return Constat("ok", "Home Assistant répond") if _tcp("127.0.0.1", 8123) else Constat(
        "warn", "Home Assistant muet", "Jarvis ne peut plus piloter les lumières ni le chauffage.", ("Relancer Home Assistant",),
        "Home Assistant ne répond plus. Regarde pourquoi et demande-moi avant de le relancer.", "Moyen")


# ── Atelier ──────────────────────────────────────────────────────────────────────────────────────────────────────────
def travail() -> Constat:
    code, s = _cmd("git", "-C", str(DEPOT), "status", "--porcelain")
    if code:
        return Constat("rien", "Dépôt illisible")
    n = len(s.splitlines())
    return Constat("ok", "Tout est enregistré") if not n else Constat(
        "warn", f"{n} fichier{'s' if n > 1 else ''} pas enregistré{'s' if n > 1 else ''}", "Ce travail n'existe que sur ce disque.",
        ("Relire les fichiers", "Les ranger sur leur branche", "Pousser la branche"),
        "Montre-moi le travail pas encore enregistré dans ton code, et propose où le ranger. Demande-moi avant de pousser.", "Faible")


def pousse() -> Constat:
    code, s = _cmd("git", "-C", str(DEPOT), "log", "--branches", "--not", "--remotes", "--oneline")
    if code:
        return Constat("rien", "Dépôt illisible")
    n = len(s.splitlines())
    return Constat("ok", "Tout est sur GitHub") if not n else Constat("warn", f"{n} commit{'s' if n > 1 else ''} à pousser", "Ces commits n'ont pas de copie ailleurs.",
                   q="Montre-moi les commits qui ne sont pas encore sur GitHub.", risque="Faible")


def systemes() -> tuple[Systeme, ...]:
    """Les systèmes et leurs points, dans l'ordre de la roue. Les satellites viennent du registre : un point par appareil."""
    P = Point
    tous = (
        Systeme("VIT", "Vital", "critique", "Sans lui, Jarvis s'arrête.", (
            P("VIT-1", "Cœur", coeur), P("VIT-2", "Interface", lambda: _service("jarvis-interface", "L'interface")),
            P("VIT-3", "Pont local", pont), P("VIT-4", "Cerveau", cerveau), P("VIT-5", "Mémoire", memoire))),
        Systeme("SEN", "Sens", "critique", "Entendre, parler et voir.", (
            P("SEN-1", "Micro", lambda: _du_diag("ecoute", "Micro", "Ouvert", "Jarvis n'entend plus rien.")),
            P("SEN-2", "Anti-écho", lambda: _du_diag("ecoute", "Anti-écho", "Branché", "Jarvis peut s'entendre lui-même.", v="warn")),
            P("SEN-3", "Voix en ligne", lambda: _du_diag("voix", "Clé ElevenLabs", "Clé acceptée", "Jarvis ne peut plus parler avec sa voix.")),
            P("SEN-4", "Son", lambda: _du_diag("voix", "Sortie du son", "Branché", "Vous n'entendrez pas Jarvis.", v="warn")),
            P("SEN-5", "Caméra", camera))),
        Systeme("PRO", "Protection", "critique", "Garder la maison et les secrets.", (
            P("PRO-1", "Pare-feu", pare_feu), P("PRO-2", "Secrets", secrets), P("PRO-3", "Portes ouvertes", portes),
            P("PRO-4", "Journal des gardes", journal_gardes))),
        Systeme("RES", "Réseau", "critique", "Savoir qui est connecté à la maison.", (
            P("RES-1", "Appareils connectés", appareils), P("RES-2", "Appareils inconnus", inconnus), P("RES-3", "Internet", internet),
            P("RES-4", "Filtre Pi-hole", filtre), P("RES-5", "Centrale d'alarme", alarme))),
        Systeme("SAT", "Satellites", "support", "Les yeux et les oreilles de Jarvis ailleurs.", _satellites()),
        Systeme("REL", "Relève", "redondant", "Prendre le relais en cas de panne.", (
            P("REL-1", "Voix de secours", piper), P("REL-2", "Modèle local", local), P("REL-3", "Autre cerveau", releve), P("REL-4", "Sauvegarde", sauvegarde))),
        Systeme("MAC", "Machine", "support", "Le ProDesk et Omarchy.", (
            P("MAC-1", "Température", temperature), P("MAC-2", "Mémoire vive", vive), P("MAC-3", "Disque", disque),
            P("MAC-4", "Services", services), P("MAC-5", "Noyau", noyau))),
        Systeme("LIE", "Liens", "support", "Relier Jarvis au reste du monde.", (
            P("LIE-1", "Alertes téléphone", alertes), P("LIE-2", "WhatsApp", lambda: _service("jarvis-whatsapp", "WhatsApp", v="warn")),
            P("LIE-3", "Maison", maison), P("LIE-4", "Accès à distance", lambda: _service("tailscaled", "L'accès à distance", v="warn")))),
        Systeme("ATE", "Atelier", "support", "Le code de Jarvis.", (P("ATE-1", "Travail en cours", travail), P("ATE-2", "Copie sur GitHub", pousse))),
    )
    return tuple(s for s in tous if s.points)


def erreurs() -> list[float]:
    """Les erreurs du journal de Jarvis, heure par heure sur 24 heures : la frise de droite."""
    _, s = _cmd("journalctl", "--user", "-u", "jarvis-core", "-u", "jarvis-voix-pipecat", "--since", "-24 h", "-o", "short-unix", "--no-pager",
                "-g", "ERROR|Traceback|impossible|échec", delai=12)
    lignes = [(int(float(x.split()[0])), 1.0) for x in s.splitlines() if x[:1].isdigit()]
    return _par_heure(lignes, sum)
