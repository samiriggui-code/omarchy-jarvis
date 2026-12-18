"""La découverte du réseau local de la maison (module Réseau) : ce qui est connecté MAINTENANT.

  machines() → une entrée par MACHINE (ses cartes réunies : un serveur à deux cartes + iLO = une machine), avec ses
               adresses, ce qu'elle annonce en mDNS (modèle exact, identifiants) et le nom que lui donne la box.
  baux()     → {IP: adresse matérielle} des machines ABSENTES (historique de la box), pour relier un capteur de
               présence d'un appareil éteint à sa fiche.

Comment : ping de tout le sous-réseau (ramené à un /24 au plus) puis la table ARP du noyau — un appareil qui ignore le
ping répond quand même à l'ARP. La Freebox ne sert qu'à NOMMER : son historique DHCP garde des appareils partis
depuis des semaines. Le balayage se refait en arrière-plan toutes les 45 s ; aucun envoi hors du réseau local.
"""
from __future__ import annotations

import asyncio
import logging
import re
import socket
import time
from pathlib import Path
from typing import Any
from urllib.request import urlopen

logger = logging.getLogger("jarvis.reseau.decouverte")


# Le réseau local tel qu'il EST : un balayage réel (ping de tout le sous-réseau, puis la table ARP du noyau). La
# Freebox ne sert qu'à NOMMER ce qui répond (son historique DHCP garde des appareils partis depuis des semaines).
TYPES_RESEAU = {"smartphone": "telephone", "tablet": "tablette", "workstation": "serveur", "laptop": "serveur",
                "television": "tv", "multimedia_device": "box", "freebox_player": "box", "printer": "imprimante",
                "networking_device": "routeur", "repeater": "routeur", "ip_camera": "camera", "nas": "serveur",
                "car": "capteur", "watch": "telephone", "other": "capteur"}
_RESEAU: dict[str, Any] = {"quand": -1e9, "hotes": [], "en_cours": False, "baux": {}}
FRAICHEUR_RESEAU = 45.0                                   # secondes entre deux balayages


def _plier(t: str) -> str:
    from jarvis_core.socle.util.texte import cle_alnum

    return cle_alnum(t)


def _interface() -> tuple[str, str, int, str]:
    """(interface, adresse, préfixe, adresse matérielle) de la route par défaut."""
    import json
    import subprocess

    route = json.loads(subprocess.run(["ip", "-4", "-j", "route", "show", "default"], capture_output=True, text=True,
                                      timeout=3).stdout or "[]")
    dev = route[0]["dev"] if route else ""
    adr = json.loads(subprocess.run(["ip", "-4", "-j", "addr", "show", "dev", dev], capture_output=True, text=True,
                                    timeout=3).stdout or "[]") if dev else []
    info = next((i for a in adr for i in a.get("addr_info", []) if i.get("family") == "inet"), {})
    try:
        mac = Path(f"/sys/class/net/{dev}/address").read_text().strip() if dev else ""
    except OSError:
        mac = ""
    return dev, str(info.get("local", "")), int(info.get("prefixlen", 24)), mac


def _passerelle() -> str:
    import json
    import subprocess

    route = json.loads(subprocess.run(["ip", "-4", "-j", "route", "show", "default"], capture_output=True, text=True,
                                      timeout=3).stdout or "[]")
    return str(route[0].get("gateway", "")) if route else ""


async def _balayer(dev: str, ip: str, prefixe: int) -> dict[str, str]:
    """{ip: adresse matérielle} des machines qui répondent MAINTENANT (au ping, ou à l'ARP pour celles qui ignorent le
    ping). Sous-réseau ramené à un /24 au plus : jamais un balayage large."""
    import ipaddress
    import json
    import socket

    reseau = ipaddress.ip_network(f"{ip}/{max(prefixe, 24)}", strict=False)
    cibles = [str(h) for h in reseau.hosts() if str(h) != ip]
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as so:     # un datagramme vide : force la résolution ARP
        for c in cibles:
            try:
                so.sendto(b"", (c, 9))
            except OSError:
                pass

    async def ping(c: str) -> tuple[str, bool]:
        p = await asyncio.create_subprocess_exec("ping", "-c1", "-W2", "-q", c, stdout=asyncio.subprocess.DEVNULL,
                                                 stderr=asyncio.subprocess.DEVNULL)
        return c, await p.wait() == 0

    repond = dict(await asyncio.gather(*(ping(c) for c in cibles)))
    p = await asyncio.create_subprocess_exec("ip", "-4", "-j", "neigh", "show", "dev", dev, stdout=asyncio.subprocess.PIPE,
                                             stderr=asyncio.subprocess.DEVNULL)
    voisins = json.loads((await p.communicate())[0] or b"[]")
    vivants = {}
    for v in voisins:
        mac, etat = str(v.get("lladdr") or "").upper(), v.get("state") or []
        if mac and (repond.get(v.get("dst", "")) or "REACHABLE" in etat):
            vivants[v["dst"]] = mac
    return vivants


# Les champs TXT mDNS qui disent le MODÈLE exact d'un appareil, et ceux qui portent son identifiant matériel.
_TXT_MODELE = ("model", "am", "rpmd", "md", "ty", "product", "device_type", "box_model", "name", "usb_mdl")
_TXT_ID = ("deviceid", "wama")
_MAC = re.compile(r"([0-9A-Fa-f]{2}(?::[0-9A-Fa-f]{2}){5})")


def _mdns() -> dict[str, dict[str, set[str]]]:
    """{ip: {"services", "modeles", "ids"}} de ce que les machines ANNONCENT (avahi, 5 s). {} sans avahi."""
    import subprocess

    try:
        sortie = subprocess.run(["avahi-browse", "-aprt"], capture_output=True, text=True, timeout=8).stdout
    except (OSError, subprocess.TimeoutExpired) as exc:
        sortie = exc.stdout.decode() if isinstance(getattr(exc, "stdout", None), bytes) else (getattr(exc, "stdout", "") or "")
    vus: dict[str, dict[str, set[str]]] = {}
    for ligne in sortie.splitlines():
        c = ligne.split(";")
        if len(c) < 10 or c[0] != "=" or c[2] != "IPv4":
            continue
        v = vus.setdefault(c[7], {"services": set(), "modeles": set(), "ids": set()})
        v["services"].add(c[4])
        for paire in re.findall(r'"([^"]*)"', ";".join(c[9:])):
            cle, _, val = paire.partition("=")
            cle = cle.lower()
            if cle in _TXT_MODELE and val:
                v["modeles"].add(val.strip())
            if cle in _TXT_ID or cle == "sys":
                v["ids"].update(m.upper() for m in _MAC.findall(val))
    return vus


def _noms_freebox() -> dict[str, dict[str, Any]]:
    """{adresse matérielle: fiche Freebox} — seulement pour nommer. {} si la box ne répond pas."""
    try:
        from jarvis_core.connexions.freebox import client as F

        brut = F._api("/lan/browser/pub/")                       # noqa: SLF001
    except Exception:  # noqa: BLE001
        return {}
    return {str((h.get("l2ident") or {}).get("id") or "").upper(): h for h in brut if isinstance(h, dict)} \
        if isinstance(brut, list) else {}


def meme_machine(mac: str) -> str:
    """Les cartes d'une même machine (serveur à deux cartes + iLO) ne diffèrent que du dernier octet : on les réunit.
    Les adresses aléatoires des téléphones (bit « locale ») restent chacune la leur."""
    try:
        locale = int(mac[1], 16) & 2
    except (ValueError, IndexError):
        return mac
    return mac if locale else mac[:14]


# ── le modèle exact, demandé à l'appareil ─────────────────────────────────────────────────────────────────────────
# Certains appareils ne l'annoncent ni en mDNS ni à la box. Questions en lecture seule, gardées tant que l'appareil est là.
PORT_DMR_SONY = 52323
PORT_MDC = 1515
_MODELES: dict[str, str] = {}
_MODELE_VALIDE = re.compile(r"^[A-Z0-9][A-Z0-9-]{2,29}$")


def _modele_sony(ip: str) -> str:
    """La description UPnP d'un téléviseur Sony : <modelName>."""
    with urlopen(f"http://{ip}:{PORT_DMR_SONY}/dmr.xml", timeout=1.5) as r:
        m = re.search(r"<modelName>([^<]+)</modelName>", r.read(30000).decode("utf-8", "ignore"))
    return m.group(1).strip() if m else ""


def _modele_mdc(ip: str) -> str:
    """Un écran professionnel Samsung : le nom du modèle par le protocole MDC (commande 0x8A, une lecture)."""
    trame = bytes([0xAA, 0x8A, 0x00, 0x00, 0x8A])
    with socket.create_connection((ip, PORT_MDC), timeout=1.5) as s:
        s.sendall(trame)
        rep = s.recv(200)
    if len(rep) < 8 or rep[:2] != b"\xaa\xff" or rep[4:6] != b"A\x8a":
        return ""
    return rep[6:6 + rep[3] - 2].decode("ascii", "ignore").strip()


def modele_materiel(ip: str, fabricant: str) -> str:
    """Le modèle dit par l'appareil lui-même, ou « » (pas de ce genre, éteint, muet). Ne lève jamais."""
    f = fabricant.lower()
    lire = _modele_sony if "sony" in f else _modele_mdc if "samsung" in f else None
    if lire is None:
        return ""
    try:
        m = lire(ip)
    except (OSError, ValueError):
        return ""
    return m if _MODELE_VALIDE.match(m) else ""


def _inventorier() -> list[dict[str, Any]]:
    dev, ip, prefixe, ma_mac = _interface()
    if not dev or not ip:
        return []
    vivants = asyncio.run(_balayer(dev, ip, prefixe))
    vivants[ip] = ma_mac.upper()                            # le ProDesk lui-même
    fiches = _noms_freebox()
    annonces = _mdns()
    machines: dict[str, dict[str, Any]] = {}
    for adr, mac in sorted(vivants.items(), key=lambda x: tuple(int(o) for o in x[0].split("."))):
        h = fiches.get(mac, {})
        ap = h.get("access_point") or {}
        wifi = ap.get("wifi_information") or {}
        cle = meme_machine(mac)
        if cle in machines:                                # une carte de plus pour une machine déjà vue
            m = machines[cle]
            m["ips"].append(adr)
            m["macs"].append(mac)
            mm = annonces.get(adr, {})
            m["mdns_services"] |= mm.get("services", set())
            m["mdns_modeles"] |= mm.get("modeles", set())
            m["mdns_ids"] |= mm.get("ids", set())
            if not m["nom"] and h.get("primary_name"):
                m["nom"] = str(h["primary_name"])
            continue
        machines[cle] = {
            "nom": str(h.get("primary_name") or ""), "type": TYPES_RESEAU.get(str(h.get("host_type") or "other"), "capteur"),
            "fabricant": str(h.get("vendor_name") or ""), "en_ligne": True, "ip": adr, "ips": [adr], "mac": mac, "macs": [mac],
            "connexion": str(ap.get("connectivity_type") or ""), "bande": str(wifi.get("band") or ""),
            "signal": wifi.get("signal"), "debit_rx": ap.get("rx_rate"), "debit_tx": ap.get("tx_rate"),
            "vu": int(time.time()), "type_box": str(h.get("host_type") or ""),
            "mdns_services": set(annonces.get(adr, {}).get("services", set())),
            "mdns_modeles": set(annonces.get(adr, {}).get("modeles", set())),
            "mdns_ids": set(annonces.get(adr, {}).get("ids", set()))}
    hotes = list(machines.values())
    # l'historique de la box sert à une chose : retrouver l'adresse matérielle d'une IP ÉTEINTE (un capteur de présence
    # par ping d'un appareil absent rejoint ainsi la fiche Home Assistant de ce même appareil)
    # — seulement pour une machine absente : la box garde TOUTES les IP qu'une machine a eues, périmées si elle répond ailleurs
    presentes = {m for h in hotes for m in h["macs"]}
    _RESEAU["baux"] = {c.get("addr"): mac for mac, h in fiches.items() if mac not in presentes
                       for c in h.get("l3connectivities") or [] if c.get("af") == "ipv4" and c.get("addr")}
    passerelle = _passerelle()
    for h in hotes:
        if not h["nom"] and passerelle in h["ips"]:
            h.update(nom="Freebox (passerelle)", type="routeur", fabricant=h["fabricant"] or "Freebox")
        elif ip in h["ips"]:                               # la machine de Jarvis : son modèle exact, lu dans le système
            h.update(nom=h["nom"] or socket.gethostname(), type="serveur")
            for champ, cle in (("product_name", "mdns_modeles"),):
                try:
                    h[cle].add(Path(f"/sys/class/dmi/id/{champ}").read_text().strip())
                except OSError:
                    pass
            try:
                h["fabricant"] = h["fabricant"] or Path("/sys/class/dmi/id/sys_vendor").read_text().strip()
            except OSError:
                pass
        h["nom"] = h["nom"] or (f"{h['fabricant']} inconnu" if h["fabricant"] else "Appareil inconnu")
        modele = _MODELES.get(h["mac"]) or modele_materiel(h["ip"], h["fabricant"])
        if modele:
            _MODELES[h["mac"]] = modele
            h["mdns_modeles"].add(modele)
    return hotes


def _rafraichir() -> None:
    try:
        hotes = _inventorier()
        _RESEAU.update(quand=time.monotonic(), hotes=hotes)
    except Exception:  # noqa: BLE001
        logger.exception("balayage du réseau local")
        _RESEAU["quand"] = time.monotonic()
    finally:
        _RESEAU["en_cours"] = False


def machines() -> list[dict[str, Any]]:
    """Les machines RÉELLEMENT connectées, une par machine. Le premier appel balaie (≈ 5 s) ; ensuite le balayage se
    refait en arrière-plan toutes les 45 s et l'écran lit le dernier."""
    import threading

    if time.monotonic() - _RESEAU["quand"] < FRAICHEUR_RESEAU or _RESEAU["en_cours"]:
        return _RESEAU["hotes"]
    _RESEAU["en_cours"] = True
    if _RESEAU["quand"] < 0:
        _rafraichir()
    else:
        threading.Thread(target=_rafraichir, name="balayage-reseau", daemon=True).start()
    return _RESEAU["hotes"]



def baux() -> dict[str, str]:
    return dict(_RESEAU.get("baux") or {})
