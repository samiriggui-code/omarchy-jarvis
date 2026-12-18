"""La tablette murale, satellite de Jarvis (4/11) : une page légère servie par le Core, tout le traitement sur le ProDesk.

La tablette (Samsung SM-T550, Android 7.1.1, Chrome 119) ouvre en plein écran (`omarchy/bin/jarvis-tablette-kiosque`)
https://<ProDesk>:8774/. C'est L'INTERFACE DE JARVIS ELLE-MÊME (l'export de omarchy/interface : démarrage, orbe,
chat, fenêtres, scènes), relayée par le Core (flux du pont, relais HTTP, Paramètres) ; `tablette_satellite.js`, injecté
en tête de chaque page, ajoute l'appairage, le micro et la voix. La tablette n'a aucune intelligence :

  tablette ──PCM 16 kHz (micro)────────────► Core : « Hey Jarvis » (openWakeWord), fin de phrase (Silero), puis le
           ◄─WAV (voix de Jarvis), états──      même chemin que le Pi du salon (handle_salon_utterance : transcription,
                                                commandes instantanées, cerveau) ; la réponse revient à la tablette.

Pourquoi HTTPS : Chrome ne donne le micro et la caméra qu'à une page sûre. Le Core tient sa propre petite autorité
(`~/.config/jarvis/tablette/ca.pem`, à installer une fois sur la tablette : https://<ProDesk>:8774/ca.crt) et signe le
certificat du serveur pour les adresses de la machine. Home Assistant passe par un tunnel TLS (port 8775 → 8123) pour
s'afficher dans la page sans contenu mixte ; sa connexion reste celle de Home Assistant.

Qui peut s'en servir :
  - une tablette APPAIRÉE : la page demande un code, le Core affiche 4 chiffres sur l'écran du PC (2 minutes, 5
    essais), la tablette les tape et reçoit son jeton (gardé haché dans appareils.json, révocable) ;
  - le jeton passe dans le premier message du WebSocket, jamais dans une adresse ; les images (caméras, affiches) ont
    une clé de session, valable tant que la tablette est connectée ;
  - une phrase dite à la tablette est une demande À DISTANCE (critique.signaler_distant) : aucune action critique ;
    et elle ne vaut jamais accord (owner_gate n'écoute que le bureau, comme pour le Pi) ;
  - les relais HTTP (/relais → pont 8767, /reglages → Paramètres 8772) ne passent que des LECTURES d'une liste blanche
    (`relais_admis`, `reglages_admis`) : ni écriture, ni jeton de session, ni secrets, ni playground (17/11).
Jamais un jeton, un code ni une adresse dans le journal.
"""
from __future__ import annotations

import asyncio
import base64
import datetime as _dt
import hashlib
import hmac
import io
import ipaddress
import json
import logging
import os
import re
import secrets
import socket
import ssl
import time
import wave
from pathlib import Path
from typing import Any, Awaitable, Callable
from jarvis_core.socle.util.env import lire_entier as _entier

logger = logging.getLogger("jarvis.tablette")

DOSSIER = Path(os.environ.get("JARVIS_TABLETTE_DIR", str(Path.home() / ".config/jarvis/tablette"))).expanduser()
TAUX = 16000
BLOC = 1280                               # 80 ms : ce qu'attend openWakeWord
CODE_S = 120
ESSAIS = 5
PHRASE_MAX_S = 20.0
# Les répliques de la banque vocale que la tablette peut demander pour ses écrans de démarrage et de retour (comme le
# PC dit les siennes) : une liste fermée, rien d'autre.
REPLIQUES = frozenset({"boot_hermes", "boot_voice", "boot_complete", "boot_degraded", "device_connected",
                       "device_restarted", "network_lost", "network_restored"})
_ENREGISTRER = os.environ.get("JARVIS_TABLETTE_ENREGISTRER", "").strip()

_CONNEXIONS: dict[str, "Tablette"] = {}   # device_id → connexion en cours
_DEMANDES: dict[str, dict[str, Any]] = {}  # appairages en attente
_ETAT: dict[str, Any] = {"serveur": None, "tunnel": None, "annoncer": None, "phrase": None, "texte": None, "devices": None}


def _reglage(id_: str, defaut: Any) -> Any:
    try:
        from jarvis_core.socle.config import config

        v = config.get(id_)
        return defaut if v in (None, "") else v
    except Exception:  # noqa: BLE001
        return defaut


def port() -> int:
    return _entier("JARVIS_TABLETTE_PORT", 8774)           # réglage appareils.tablette_port


def port_ha() -> int:
    return _entier("JARVIS_TABLETTE_PORT_HA", 8775)        # réglage appareils.tablette_port_ha ; 0 = pas de tunnel


# ── Certificats ──────────────────────────────────────────────────────────────────────────────────────────────────────
def _adresses() -> tuple[list[str], list[str]]:
    """(noms, adresses IP) de la machine, pour le certificat du serveur."""
    nom = socket.gethostname()
    noms = sorted({nom, f"{nom}.local", "localhost"})
    ips = {"127.0.0.1"}
    try:
        import subprocess

        r = subprocess.run(["ip", "-o", "addr", "show"], capture_output=True, text=True, timeout=3)
        for ligne in r.stdout.splitlines():
            c = ligne.split()
            if len(c) > 3 and c[2] in ("inet", "inet6"):
                ip = c[3].split("/")[0]
                a = ipaddress.ip_address(ip)
                if not (a.is_link_local or (a.is_loopback and a.version == 6)):
                    ips.add(ip)
    except Exception:  # noqa: BLE001
        pass
    return noms, sorted(ips)


def certificats() -> tuple[Path, Path, Path]:
    """(ca.pem, serveur.pem, serveur.key) : l'autorité est créée une fois ; le certificat du serveur est refait quand
    les adresses de la machine changent ou qu'il approche de sa fin."""
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import ec
    from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID

    DOSSIER.mkdir(parents=True, exist_ok=True, mode=0o700)
    ca_pem, ca_key = DOSSIER / "ca.pem", DOSSIER / "ca.key"
    srv_pem, srv_key = DOSSIER / "serveur.pem", DOSSIER / "serveur.key"
    maintenant = _dt.datetime.now(_dt.timezone.utc)

    def ecrire_cle(p: Path, cle: Any) -> None:
        p.write_bytes(cle.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                        serialization.NoEncryption()))
        p.chmod(0o600)

    if not (ca_pem.exists() and ca_key.exists()):
        cle = ec.generate_private_key(ec.SECP256R1())
        nom = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "Jarvis · autorité de la maison")])
        ca = (x509.CertificateBuilder().subject_name(nom).issuer_name(nom).public_key(cle.public_key())
              .serial_number(x509.random_serial_number()).not_valid_before(maintenant - _dt.timedelta(days=1))
              .not_valid_after(maintenant + _dt.timedelta(days=3650))
              .add_extension(x509.BasicConstraints(ca=True, path_length=0), critical=True)
              .add_extension(x509.KeyUsage(digital_signature=True, key_cert_sign=True, crl_sign=True, content_commitment=False,
                                           key_encipherment=False, data_encipherment=False, key_agreement=False,
                                           encipher_only=False, decipher_only=False), critical=True)
              .sign(cle, hashes.SHA256()))
        ecrire_cle(ca_key, cle)
        ca_pem.write_bytes(ca.public_bytes(serialization.Encoding.PEM))
    ca = x509.load_pem_x509_certificate(ca_pem.read_bytes())
    ca_cle = serialization.load_pem_private_key(ca_key.read_bytes(), None)

    noms, ips = _adresses()
    voulu = sorted(noms) + sorted(ips)
    if srv_pem.exists() and srv_key.exists():
        actuel = x509.load_pem_x509_certificate(srv_pem.read_bytes())
        try:
            san = actuel.extensions.get_extension_for_class(x509.SubjectAlternativeName).value
            deja = sorted(san.get_values_for_type(x509.DNSName)) + sorted(str(i) for i in san.get_values_for_type(x509.IPAddress))
        except x509.ExtensionNotFound:
            deja = []
        if deja == voulu and actuel.not_valid_after_utc - maintenant > _dt.timedelta(days=30):
            return ca_pem, srv_pem, srv_key
    cle = ec.generate_private_key(ec.SECP256R1())
    srv = (x509.CertificateBuilder().subject_name(x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, noms[0])]))
           .issuer_name(ca.subject).public_key(cle.public_key()).serial_number(x509.random_serial_number())
           .not_valid_before(maintenant - _dt.timedelta(days=1)).not_valid_after(maintenant + _dt.timedelta(days=397))
           .add_extension(x509.SubjectAlternativeName([x509.DNSName(n) for n in noms] +
                                                      [x509.IPAddress(ipaddress.ip_address(i)) for i in ips]), critical=False)
           .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
           .add_extension(x509.ExtendedKeyUsage([ExtendedKeyUsageOID.SERVER_AUTH]), critical=False)
           .sign(ca_cle, hashes.SHA256()))
    ecrire_cle(srv_key, cle)
    srv_pem.write_bytes(srv.public_bytes(serialization.Encoding.PEM) + ca_pem.read_bytes())
    logger.info("tablette : certificat du serveur refait (%d noms, %d adresses)", len(noms), len(ips))
    return ca_pem, srv_pem, srv_key


def contexte_tls() -> ssl.SSLContext:
    _, pem, cle = certificats()
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    ctx.minimum_version = ssl.TLSVersion.TLSv1_2
    ctx.load_cert_chain(pem, cle)
    return ctx


# ── Appairage ────────────────────────────────────────────────────────────────────────────────────────────────────────
def _hache(jeton: str) -> str:
    return hashlib.sha256(jeton.encode()).hexdigest()


GENRES = {"téléphone": "phone", "tablette": "tablet"}
PREFIXES = {"téléphone": "telephone", "tablette": "tablette"}


def fiche_propre(brut: Any) -> dict[str, Any]:
    """La fiche envoyée par l'interface, réduite à ce qu'on attend (textes courts, jamais autre chose)."""
    if not isinstance(brut, dict):
        return {}
    f = {k: str(brut.get(k) or "").strip()[:40] for k in ("genre", "modele", "systeme", "ecran", "langue")}
    if f["genre"] not in GENRES:
        f["genre"] = "tablette"
    try:
        f["ratio"] = round(float(brut.get("ratio") or 1), 2)
    except (TypeError, ValueError):
        f["ratio"] = 1.0
    return {k: v for k, v in f.items() if v not in ("", None)}


def regler_appareil(device_id: str, *, nom: str | None = None, piece: str | None = None) -> str:
    """Le nom et la pièce d'UN appareil appairé (Paramètres › Appareils), gardés dans appareils.json. Une pièce vide :
    celle que la page annonce reprend la main. → « » si c'est fait, sinon la raison."""
    def propre(t: str, n: int) -> str:
        return " ".join(str(t).split())[:n]

    liste = appareils()
    a = next((x for x in liste if x.get("id") == device_id), None)
    if a is None:
        return "appareil inconnu"
    if nom is not None:
        if not propre(nom, 40):
            return "il lui faut un nom"
        a["nom"] = propre(nom, 40)
    if piece is not None:
        if propre(piece, 30):
            a["piece"] = propre(piece, 30)
        else:
            a.pop("piece", None)
    _ecrire_appareils(liste)
    t = _CONNEXIONS.get(device_id)
    if t is not None:                                # connecté : il change tout de suite, sans se reconnecter
        t.nom = a["nom"]
        t.piece = str(a.get("piece") or t.piece_annoncee)
        _annoncer_appareil(t, t.piece)
    return ""


# Ce que la page annonce d'elle-même → les capacités du registre. Rien d'autre n'est accepté.
CAPACITES_PAGE = {"micro": "audio.input", "son": "audio.output", "ecran": "display", "camera": "camera.capture",
                  "batterie": "battery.level", "applis": "apps.launch"}


def _capacites_annoncees(t: "Tablette", brut: Any) -> None:
    """Remplace la supposition du départ par ce que l'appareil dit avoir vraiment."""
    devices = _ETAT["devices"]
    if devices is None or not isinstance(brut, dict):
        return
    caps = [{"name": c, "capability_id": c, "value": brut[k]} for k, c in CAPACITES_PAGE.items() if isinstance(brut.get(k), bool)]
    if caps:
        try:
            devices.update_capabilities(t.id, caps)
        except Exception:  # noqa: BLE001
            logger.debug("tablette : capacités", exc_info=True)


def _garder_fiche(device_id: str, fiche: dict[str, Any]) -> None:
    """La dernière fiche connue, dans appareils.json : un appareil éteint reste décrit."""
    if not fiche:
        return
    liste = appareils()
    for a in liste:
        if a.get("id") == device_id and a.get("fiche") != fiche:
            a["fiche"] = fiche
            _ecrire_appareils(liste)
            return


def appareils() -> list[dict[str, Any]]:
    try:
        return list(json.loads((DOSSIER / "appareils.json").read_text(encoding="utf-8")).get("appareils", []))
    except (OSError, ValueError):
        return []


def _ecrire_appareils(liste: list[dict[str, Any]]) -> None:
    DOSSIER.mkdir(parents=True, exist_ok=True, mode=0o700)
    p = DOSSIER / "appareils.json"
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps({"appareils": liste}, ensure_ascii=False, indent=1), encoding="utf-8")
    tmp.chmod(0o600)
    tmp.replace(p)


def demander_appairage(nom: str, genre: str = "tablette") -> tuple[str, str]:
    """(identifiant de la demande, code à 4 chiffres). Le code s'affiche sur le PC, jamais sur la tablette."""
    for k in [k for k, d in _DEMANDES.items() if d["expire"] < time.time()]:
        _DEMANDES.pop(k, None)
    ident = secrets.token_urlsafe(12)
    code = f"{secrets.randbelow(10000):04d}"
    _DEMANDES[ident] = {"code": code, "nom": (nom or "tablette")[:40], "expire": time.time() + CODE_S, "essais": 0,
                        "genre": genre if genre in GENRES else "tablette"}
    return ident, code


def valider_appairage(ident: str, code: str) -> tuple[str, dict[str, Any]] | None:
    """(jeton, appareil) si le code est le bon ; None sinon (la demande tombe après 5 essais ou 2 minutes)."""
    d = _DEMANDES.get(ident)
    if d is None or d["expire"] < time.time():
        _DEMANDES.pop(ident, None)
        return None
    d["essais"] += 1
    if not hmac.compare_digest(str(code).strip(), d["code"]):
        if d["essais"] >= ESSAIS:
            _DEMANDES.pop(ident, None)
        return None
    _DEMANDES.pop(ident, None)
    jeton = secrets.token_urlsafe(32)
    liste = appareils()
    # Un téléphone n'est pas une tablette : telephone-1, telephone-2… à part des tablette-1, tablette-2…
    prefixe = PREFIXES[d.get("genre", "tablette")]
    n = 1 + max([int(a["id"].rsplit("-", 1)[-1]) for a in liste
                 if a.get("id", "").startswith(prefixe + "-") and a["id"].rsplit("-", 1)[-1].isdigit()] or [0])
    app = {"id": f"{prefixe}-{n}", "nom": d["nom"], "empreinte": _hache(jeton), "cree": int(time.time()), "vu": 0}
    _ecrire_appareils(liste + [app])
    logger.info("appairage : %s appairé", app["id"])
    return jeton, app


def reconnaitre(jeton: str) -> dict[str, Any] | None:
    if not jeton:
        return None
    h = _hache(jeton)
    return next((a for a in appareils() if hmac.compare_digest(a.get("empreinte", ""), h)), None)


def revoquer(device_id: str) -> bool:
    liste = appareils()
    reste = [a for a in liste if a.get("id") != device_id]
    if len(reste) == len(liste):
        return False
    _ecrire_appareils(reste)
    t = _CONNEXIONS.get(device_id)
    if t is not None:
        asyncio.ensure_future(t.ws.close(4001, "révoquée"))
    return True


# ── Une tablette connectée ───────────────────────────────────────────────────────────────────────────────────────────
def _wav(pcm: bytes) -> bytes:
    b = io.BytesIO()
    with wave.open(b, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(TAUX)
        w.writeframes(pcm)
    return b.getvalue()


class Tablette:
    """Une connexion : son oreille (réveil, fin de phrase) et sa bouche (la voix renvoyée par le Core)."""

    def __init__(self, ws: Any, app: dict[str, Any]) -> None:
        self.ws = ws
        self.id = app["id"]
        self.nom = app.get("nom") or app["id"]
        self.cle_images = secrets.token_urlsafe(18)
        self.tampon = bytearray()
        self.capture: bytearray | None = None
        self.ep: Any = None
        self.en_lecture = False
        self.fin_lecture = asyncio.Event()
        self.applis: list[dict[str, str]] = []      # envoyées par l'application de la tablette (nom, paquet)
        self.occupe = False
        self._mods: Any = None
        self._recu = 0
        self._gain = 4.0                     # gain du micro de la tablette (Android ne relève pas le volume)
        from concurrent.futures import ThreadPoolExecutor

        self._fil = ThreadPoolExecutor(1, thread_name_prefix=f"oreille-{self.id}")   # pas la réserve commune du Core
        self._score_max = 0.0
        self._t_journal = time.monotonic()
        self.depuis = time.time()            # connectée depuis (diagnostic : outil tablette, action etat)
        self.vu = time.time()                # dernier signe de vie (un message ou un morceau de micro)
        self.t_micro = 0.0                   # dernier morceau de micro reçu
        self.version = ""                    # version de l'application, si elle la donne
        self.fiche: dict[str, Any] = {}      # ce que l'appareil dit de lui-même (genre, modèle, système, écran)
        self.batterie: dict[str, Any] = {}   # niveau (%) et en charge, à chaque changement
        self.piece = "salon"
        self.piece_annoncee = "salon"        # celle que la page dit ; `piece` peut venir des Paramètres

    async def envoyer(self, msg: dict[str, Any]) -> None:
        try:
            await self.ws.send(json.dumps(msg, ensure_ascii=False))
        except Exception:  # noqa: BLE001 — tablette partie : rien ne plante
            pass

    def _modeles(self) -> Any:
        if self._mods is None:
            from jarvis_core.modules.corps.son.oww_leger import preparer

            preparer()
            from openwakeword.model import Model

            from jarvis_core.boucle.fin_de_parole import load_vad

            self._mods = (Model(wakeword_models=["hey_jarvis"], inference_framework="onnx"), load_vad())
        return self._mods

    def _seuil_reveil(self) -> float:
        return float(_reglage("reveil.seuil", 0.5))

    async def audio(self, pcm: bytes) -> None:
        """Un morceau de micro (PCM 16 bits, 16 kHz, mono). Ignoré pendant que la tablette parle (anti-écho)."""
        if not self._recu:
            logger.info("%s : le micro arrive au Core", self.id)
        self._recu += len(pcm)
        self.t_micro = time.time()
        if self.en_lecture or self.occupe:
            self.tampon.clear()
            return
        self.tampon += pcm
        import numpy as np

        while len(self.tampon) >= BLOC * 2:
            bloc = bytes(self.tampon[:BLOC * 2])
            del self.tampon[:BLOC * 2]
            x = self._amplifier(np.frombuffer(bloc, dtype=np.int16))
            bloc = x.tobytes()
            if _ENREGISTRER:                          # diagnostic : ce que le Core reçoit, en WAV (JARVIS_TABLETTE_ENREGISTRER)
                self._enreg = (getattr(self, "_enreg", b"") + bloc)[-TAUX * 2 * 12:]
                if time.monotonic() - getattr(self, "_t_enreg", 0) > 10:
                    self._t_enreg = time.monotonic()
                    Path(_ENREGISTRER).mkdir(parents=True, exist_ok=True)
                    (Path(_ENREGISTRER) / f"{self.id}.wav").write_bytes(_wav(self._enreg))
            rms = float(np.sqrt(np.mean(x.astype(np.float32) ** 2)))
            await self.envoyer({"t": "niveau", "v": round(min(1.0, rms / 6000.0), 3)})
            boucle = asyncio.get_running_loop()
            reveil, vad = await boucle.run_in_executor(self._fil, self._modeles)
            if self.capture is None:
                score = float((await boucle.run_in_executor(self._fil, reveil.predict, x)).get("hey_jarvis", 0.0))
                self._score_max = max(self._score_max, score)
                if time.monotonic() - self._t_journal > 30:
                    logger.info("%s : réveil max %.2f sur 30 s (seuil %.2f), volume %d, gain %.1f", self.id,
                                self._score_max, self._seuil_reveil(), int(rms), self._gain)
                    self._score_max, self._t_journal = 0.0, time.monotonic()
                if score >= self._seuil_reveil():         # la tablette ne cède jamais : c'est à elle qu'on parle
                    _ETAT["t_reveil_tablette"] = time.monotonic()
                    logger.info("%s : « Hey Jarvis » (%.2f)", self.id, score)
                    reveil.reset()
                    self.ecouter()
                continue
            self.capture += bloc
            fini = await boucle.run_in_executor(self._fil, self.ep.feed, x, rms)
            if fini or len(self.capture) >= int(PHRASE_MAX_S * TAUX * 2):
                await self.phrase(bytes(self.capture))

    def _amplifier(self, x: Any) -> Any:
        """Gain automatique : le micro d'une tablette arrive 10 à 20 fois plus bas que celui du bureau (le réveil et la
        fin de phrase sont réglés sur lui). La voix est amenée vers ~3000 de crête efficace, gain de 1 à 24, sans
        écrêter ; le gain baisse vite quand ça crie, remonte lentement dans le silence."""
        import numpy as np

        f = x.astype(np.float32)
        crete = float(np.sqrt(np.mean(f ** 2))) or 1.0
        if crete * self._gain > 3000:
            self._gain = max(1.0, 3000 / crete)
        elif crete > 40:                       # au-dessus du bruit de fond seulement
            self._gain = min(24.0, self._gain * 1.02)
        return np.clip(f * self._gain, -32768, 32767).astype(np.int16)

    def ecouter(self) -> None:
        """Réveillée (« Hey Jarvis » ou le bouton) : on écoute jusqu'à la fin de la phrase."""
        from jarvis_core.boucle.fin_de_parole import Endpointer, wake_prob

        _, vad = self._modeles()
        self.capture = bytearray()
        self.ep = Endpointer(vad, float(_reglage("ecoute.voix_min_rms", 600)), prob=wake_prob())
        asyncio.ensure_future(self.envoyer({"t": "etat", "etat": "ecoute"}))
        ecran = _ETAT.get("ecran")
        if ecran is not None:                     # l'interface de CETTE tablette passe en écoute (orbe, vue Maison)
            ecran(self.id, "listening")

    def _repos(self) -> None:
        """Rien à faire (rien de dit, rien de compris) : l'interface de la tablette revient au repos."""
        ecran = _ETAT.get("ecran")
        if ecran is not None:
            ecran(self.id, "idle")

    async def phrase(self, pcm: bytes) -> None:
        self.capture, self.ep = None, None
        if len(pcm) < TAUX * 2 * 0.4:                    # moins de 0,4 s : rien de dit
            await self.envoyer({"t": "etat", "etat": "repos"})
            self._repos()
            return
        if _ETAT["texte"] is None:                       # sans le vrai Jarvis : le chemin du Pi
            await self.tour({"audio_b64": base64.b64encode(_wav(pcm)).decode("ascii"), "filename": "tablette.wav"})
            return
        await self.envoyer({"t": "etat", "etat": "reflexion"})
        try:
            from jarvis_core.boucle.transcription import transcribe

            texte = (await transcribe(_wav(pcm), "fr") or "").strip()
        except Exception:  # noqa: BLE001
            logger.warning("tablette : transcription impossible", exc_info=True)
            texte = ""
        if not texte:
            await self.envoyer({"t": "etat", "etat": "repos"})
            self._repos()
            return
        logger.info("%s · « %s »", self.id, texte[:80])
        await self.envoyer({"t": "entendu", "texte": texte})
        await self.tour_texte(texte)

    async def tour_texte(self, texte: str) -> None:
        """Une phrase TAPÉE sur la tablette : même cerveau, la voix revient ici. Ne vaut pas accord non plus."""
        dire = _ETAT["texte"]
        if dire is None:
            return
        from jarvis_core import canaux

        self.occupe = True
        _ETAT["derniere"] = self.id
        await self.envoyer({"t": "etat", "etat": "reflexion"})
        try:
            canaux.entrer(canaux.adaptateurs.tablette(texte))   # garde unique (6B), chaîne des canaux (8c)
            await dire(texte, self.id)
        except Exception:  # noqa: BLE001
            logger.warning("tablette : tour tapé en échec", exc_info=True)
        finally:
            self.occupe = False                          # l'orbe suit ensuite les états du pont (relayer)

    async def tour(self, donnees: dict[str, Any]) -> None:
        """Le même chemin que le Pi du salon ; la voix revient ici (salon_speaker → envoyer_voix)."""
        phrase = _ETAT["phrase"]
        if phrase is None:
            await self.envoyer({"t": "erreur", "texte": "Jarvis n'est pas prêt."})
            return
        from jarvis_core import canaux

        self.occupe = True
        await self.envoyer({"t": "etat", "etat": "reflexion"})
        try:
            canaux.entrer(canaux.adaptateurs.tablette())   # jamais d'action critique depuis la tablette (6B, 8c)
            res = await phrase({**donnees, "woken": True, "language": "fr", "device_id": self.id, "source": "tablette"})
            if res.get("text"):
                await self.envoyer({"t": "entendu", "texte": res["text"]})
        except Exception:  # noqa: BLE001
            logger.warning("tablette : tour en échec", exc_info=True)
            await self.envoyer({"t": "erreur", "texte": "Je n'ai pas pu répondre."})
        finally:
            self.occupe = False
            if not self.en_lecture:
                await self.envoyer({"t": "etat", "etat": "repos"})


async def attendre_lecture(device_id: str, delai: float) -> None:
    """Jusqu'à ce que la tablette dise qu'elle a fini de parler (ou le délai)."""
    t = _CONNEXIONS.get(device_id)
    if t is None:
        return
    try:
        await asyncio.wait_for(t.fin_lecture.wait(), delai)
    except asyncio.TimeoutError:
        t.en_lecture = False


# Un même « Hey Jarvis » est entendu par le micro du PC ET par une tablette de la même pièce : le premier réveillé
# prend la demande, l'autre ignore son réveil pendant ARBITRAGE_S (sinon le PC répondait, et affichait, à sa place).
ARBITRAGE_S = 8.0


def ailleurs() -> bool:
    """Pour le micro du PC : une tablette vient d'être réveillée."""
    return time.monotonic() - float(_ETAT.get("t_reveil_tablette") or 0) < ARBITRAGE_S


def noter_pc() -> None:
    _ETAT["t_reveil_pc"] = time.monotonic()


def pour_une_tablette() -> bool:
    """Pour le PC, avant de traiter sa capture : une tablette s'est réveillée dans les ARBITRAGE_S autour du réveil du
    PC (avant ou après : le son de la tablette arrive par le réseau, souvent après celui du micro du PC)."""
    t_pc, t_tab = float(_ETAT.get("t_reveil_pc") or 0), float(_ETAT.get("t_reveil_tablette") or 0)
    return bool(t_pc and t_tab) and abs(t_tab - t_pc) < ARBITRAGE_S and time.monotonic() - t_tab < 30


def choisir(device_id: str = "") -> str | None:
    """La tablette visée : celle demandée, sinon celle qui vient de parler, sinon la seule connectée."""
    if device_id:
        return device_id if device_id in _CONNEXIONS else None
    d = _ETAT.get("derniere")
    if d in _CONNEXIONS:
        return d
    return next(iter(_CONNEXIONS)) if len(_CONNEXIONS) == 1 else None


def etat_tablettes() -> list[dict[str, Any]]:
    """Le diagnostic de chaque tablette APPAIRÉE (outil tablette, action etat) : connectée ou non, depuis quand, son
    dernier signe de vie, son micro, ses applications. Une tablette appairée mais absente est dite « non connectée »."""
    maintenant = time.time()
    sortie = []
    for a in appareils():
        t = _CONNEXIONS.get(str(a.get("id") or ""))
        fiche = (t.fiche if t is not None and t.fiche else a.get("fiche")) or {}
        e: dict[str, Any] = {"tablette": a.get("id"), "nom": a.get("nom") or a.get("id"), "connectee": t is not None,
                             "genre": fiche.get("genre", "tablette"), **{k: v for k, v in fiche.items() if k != "genre"}}
        if t is not None:
            e["piece"] = t.piece
            if t.batterie:
                e["batterie"] = f"{t.batterie['niveau']} %" + (" (en charge)" if t.batterie.get("en_charge") else "")
            e.update(connectee_depuis_s=round(maintenant - t.depuis), dernier_signe_de_vie_s=round(maintenant - t.vu),
                     micro=("reçu il y a %d s" % round(maintenant - t.t_micro)) if t.t_micro else "aucun son reçu",
                     applications=len(t.applis), version_appli=t.version or "inconnue", occupee=t.occupe or t.en_lecture)
        sortie.append(e)
    return sortie


async def recharger(device_id: str) -> bool:
    """Relance l'application de la tablette (sa page : elle se reconnecte, rejoue son écran de démarrage, renvoie ses
    applications). Ne redémarre pas Android et ne touche à aucun réglage de la tablette."""
    t = _CONNEXIONS.get(device_id)
    if t is None:
        return False
    await t.envoyer({"t": "recharger"})
    logger.info("%s : relance de l'application demandée", device_id)
    return True


def applis(device_id: str) -> list[dict[str, str]]:
    t = _CONNEXIONS.get(device_id)
    return list(t.applis) if t is not None else []


def trouver_appli(device_id: str, nom: str) -> dict[str, str] | None:
    """Par son paquet exact, sinon par son nom (sans accents ni casse), sinon par un nom qui le contient."""
    import unicodedata

    plier = lambda x: unicodedata.normalize("NFD", x).encode("ascii", "ignore").decode().lower().strip()  # noqa: E731
    liste = applis(device_id)
    cible = plier(nom)
    return (next((a for a in liste if a["paquet"] == nom), None)
            or next((a for a in liste if plier(a["nom"]) == cible), None)
            or next((a for a in liste if cible and cible in plier(a["nom"])), None))


async def ouvrir_appli(device_id: str, paquet: str) -> bool:
    t = _CONNEXIONS.get(device_id)
    if t is None:
        return False
    await t.envoyer({"t": "ouvrir", "paquet": paquet})
    return True


async def ouvrir_url(device_id: str, url: str, paquet: str = "") -> bool:
    """Une adresse ouverte sur la tablette (https seulement), dans l'appli `paquet` si elle la prend."""
    t = _CONNEXIONS.get(device_id)
    if t is None or not url.startswith("https://"):
        return False
    await t.envoyer({"t": "ouvrir_url", "url": url, "paquet": paquet})
    return True


def connectee(device_id: str | None) -> bool:
    return bool(device_id) and device_id in _CONNEXIONS


async def envoyer_voix(device_id: str, payload: dict[str, Any]) -> bool:
    """La voix d'une réponse, pour la tablette qui a parlé (appelé par salon_speaker.push_tts_to_salon)."""
    t = _CONNEXIONS.get(device_id)
    if t is None or not payload.get("audio_b64"):
        return False
    t.en_lecture = True
    t.fin_lecture.clear()
    await t.envoyer({"t": "voix", "audio_b64": payload["audio_b64"], "format": payload.get("format") or "wav",
                     "texte": payload.get("text") or ""})
    return True


# ── Les données et le serveur (aiohttp : page, WebSocket, relais vers le pont, les Paramètres et le Core) ─────────
OUT = Path(os.environ.get("JARVIS_TABLETTE_INTERFACE",
                          str(Path(__file__).resolve().parents[5] / "omarchy/interface/out")))
SATELLITE_JS = Path(__file__).with_name("tablette_satellite.js")


_RECHARGEES: dict[str, float] = {}


def version_satellite() -> str:
    """L'empreinte du code de la page des tablettes et téléphones : une page plus ancienne se recharge d'elle-même à sa
    connexion (sinon, après une mise à jour du Core, elle gardait l'ancien code jusqu'à ce qu'on rouvre l'appli)."""
    try:
        return hashlib.sha256(SATELLITE_JS.read_bytes()).hexdigest()[:12]
    except OSError:
        return ""
PONT_LOCAL = "ws://127.0.0.1:8767"           # le pont de l'interface (surfaces/bridge.py)
RELAIS_LOCAL = "http://127.0.0.1:8767"       # son relais HTTP (surfaces/uiproxy.py)
REGLAGES_LOCAL = "http://127.0.0.1:8772"     # les Paramètres (surfaces/reglages_http.py)
ORIGINE_LOCALE = "http://127.0.0.1:8768"     # l'origine que le pont et les Paramètres admettent (l'interface du PC)
_SAUTS = {"connection", "keep-alive", "proxy-authenticate", "proxy-authorization", "te", "trailers",
          "transfer-encoding", "upgrade", "content-length", "content-encoding", "access-control-allow-origin",
          "access-control-allow-methods", "access-control-allow-headers", "vary", "host", "origin", "referer",
          "cookie", "sec-fetch-site", "sec-fetch-mode", "sec-fetch-dest"}


async def _maison() -> dict[str, Any]:
    from jarvis_core.modules.satellites.android import telephone_maison

    d = await telephone_maison.etat()
    d["ha"] = {"port": port_ha(), "tableau": "/jarvis-maison/maison"}
    return d


def _par_cle(cle: str) -> "Tablette | None":
    return next((t for t in _CONNEXIONS.values() if cle and hmac.compare_digest(t.cle_images, cle)), None)


def _autorise(req: Any) -> bool:
    """Une tablette appairée : son jeton dans le cookie (posé par tablette_satellite.js), ou la clé d'une session."""
    if reconnaitre(req.cookies.get("jarvis_jeton", "")) is not None:
        return True
    return _par_cle(req.query.get("c", "")) is not None


def _reecrire(texte: str, hote: str) -> str:
    """Les adresses locales que le Core met dans ses messages (images, médias) : par la tablette."""
    return texte.replace("http://127.0.0.1:8767", f"https://{hote}/relais").replace("http://127.0.0.1:8123", f"https://{hote.split(':')[0]}:{port_ha()}")


class _WS:
    """Un WebSocket aiohttp avec l'interface qu'attend Tablette (send, close, itération)."""

    def __init__(self, ws: Any) -> None:
        self.ws = ws

    async def send(self, data: str) -> None:
        await self.ws.send_str(data)

    async def close(self, code: int = 1000, raison: str = "") -> None:
        await self.ws.close(code=code, message=raison.encode())

    def fin(self) -> str:
        """Pourquoi la liaison s'est fermée (journal) : le code de fermeture, ou l'erreur."""
        exc = self.ws.exception()
        if exc is not None:
            return f"erreur {type(exc).__name__}"
        return f"code {self.ws.close_code}" if self.ws.close_code is not None else "sans fermeture"

    def __aiter__(self) -> Any:
        return self._lire()

    async def _lire(self) -> Any:
        from aiohttp import WSMsgType

        async for m in self.ws:
            if m.type == WSMsgType.TEXT:
                yield m.data
            elif m.type == WSMsgType.BINARY:
                yield m.data
            elif m.type in (WSMsgType.ERROR, WSMsgType.CLOSE):
                break


async def _route_ws(req: Any) -> Any:
    from aiohttp import web

    # 30 s : une tablette en Wi-Fi peut répondre au ping avec retard (économie d'énergie) sans être partie
    ws = web.WebSocketResponse(max_msg_size=2 * 1024 * 1024, heartbeat=30)
    await ws.prepare(req)
    await _session(_WS(ws))
    return ws


async def _route_pont(req: Any) -> Any:
    """Le flux en direct de l'interface (états, orbe, textes, fenêtres) : relais du pont, dans les deux sens."""
    from aiohttp import ClientSession, WSMsgType, web

    if not _autorise(req):
        return web.Response(status=403)
    ws = web.WebSocketResponse(max_msg_size=16 * 1024 * 1024, heartbeat=20)
    await ws.prepare(req)
    hote = req.host
    try:
        app = reconnaitre(req.cookies.get("jarvis_jeton", "")) or {}
        entetes = {"Origin": ORIGINE_LOCALE, "X-Jarvis-Tablette": str(app.get("id") or "tablette")}
        async with ClientSession() as s, s.ws_connect(PONT_LOCAL, headers=entetes, max_msg_size=0) as amont:
            async def descendre() -> None:
                async for m in amont:
                    if m.type == WSMsgType.TEXT:
                        await ws.send_str(_reecrire(m.data, hote))
                    elif m.type == WSMsgType.BINARY:
                        await ws.send_bytes(m.data)

            async def monter() -> None:
                async for m in ws:
                    if m.type == WSMsgType.TEXT:
                        await amont.send_str(m.data)

            taches = [asyncio.ensure_future(descendre()), asyncio.ensure_future(monter())]
            await asyncio.wait(taches, return_when=asyncio.FIRST_COMPLETED)
            for t in taches:
                t.cancel()
    except Exception:  # noqa: BLE001 — pont fermé (Core qui redémarre) : l'interface se reconnecte d'elle-même
        pass
    await ws.close()
    return ws


# Ce que l'appareil n'envoie jamais plus loin : la marque du relais (posée ici seulement) et le jeton de session.
_RETIRES = {"x-jarvis-tablette", "x-jarvis-jeton", "authorization"}


async def _relayer_http(req: Any, base: str, chemin: str, *, admis: Callable[[str, str], bool]) -> Any:
    """Une LECTURE de l'interface de l'appareil vers le relais du pont ou les Paramètres (17/11 : liste blanche, plus
    aucune écriture). La requête porte l'origine de l'interface du PC ET la marque de l'appareil (`X-Jarvis-Tablette`) :
    les Paramètres refusent d'eux-mêmes toute écriture marquée (défense en profondeur)."""
    from aiohttp import ClientSession, ClientTimeout, web

    if not _autorise(req):
        return web.Response(status=403)
    if not admis(req.method, "/" + chemin):
        logger.warning("tablette : %s refusé hors de la liste de lecture", req.method)
        return web.Response(status=403)
    from jarvis_core.surfaces.reglages_http import ENTETE_APPAREIL

    app = reconnaitre(req.cookies.get("jarvis_jeton", "")) or {}
    entetes = {k: v for k, v in req.headers.items() if k.lower() not in _SAUTS and k.lower() not in _RETIRES}
    entetes["Origin"] = ORIGINE_LOCALE
    entetes[ENTETE_APPAREIL] = str(app.get("id") or "appareil")[:40]
    corps = await req.read() if req.can_read_body else None
    url = f"{base}/{chemin}" + (f"?{req.query_string}" if req.query_string else "")
    try:
        async with ClientSession(timeout=ClientTimeout(total=None, sock_connect=5, sock_read=120)) as s, \
                s.request(req.method, url, headers=entetes, data=corps, allow_redirects=False) as r:
            rep = web.StreamResponse(status=r.status)
            for k, v in r.headers.items():
                if k.lower() not in _SAUTS:
                    rep.headers[k] = v
            await rep.prepare(req)
            texte = r.headers.get("Content-Type", "").startswith(("application/json", "text/"))
            if texte:
                await rep.write(_reecrire((await r.read()).decode("utf-8", "replace"), req.host).encode())
            else:
                async for morceau in r.content.iter_chunked(65536):
                    await rep.write(morceau)
            await rep.write_eof()
            return rep
    except Exception:  # noqa: BLE001
        return web.Response(status=502)


def relais_admis(methode: str, chemin: str) -> bool:
    """Le relais du pont (8767) : ses seules routes, en lecture (images, médias, météo, langue, satellite…)."""
    from jarvis_core.surfaces.uiproxy import route_lecture

    return methode in ("GET", "HEAD") and route_lecture(chemin)


def reglages_admis(methode: str, chemin: str) -> bool:
    """Les Paramètres (8772) : GET d'une lecture de la liste blanche ; jamais /config/jeton, /secrets, /playground,
    ni aucune écriture (config, modules, experts, appareils, tests)."""
    from jarvis_core.surfaces.reglages_http import lecture_appareil

    return methode == "GET" and lecture_appareil(chemin)


async def _route_relais(req: Any) -> Any:
    return await _relayer_http(req, RELAIS_LOCAL, req.match_info["chemin"], admis=relais_admis)


async def _route_reglages(req: Any) -> Any:
    return await _relayer_http(req, REGLAGES_LOCAL, req.match_info["chemin"], admis=reglages_admis)


async def _route_donnees(req: Any) -> Any:
    from aiohttp import web

    if not _autorise(req):
        return web.Response(status=403)
    chemin = req.path
    if chemin == "/maison.json":
        return web.json_response(await _maison(), dumps=lambda d: json.dumps(d, ensure_ascii=False))
    from jarvis_core.modules.satellites.android import telephone_maison as M

    ident = chemin.rsplit("/", 1)[-1][:-4]
    img = await (M.camera(ident) if chemin.startswith("/camera/") else M.affiche(ident))
    return web.Response(body=img, content_type="image/jpeg") if img else web.Response(status=404)


async def _route_maison(req: Any) -> Any:
    """La vue Maison de la tablette : les composants de Home Assistant (lecture) et leurs commandes (tablette_maison)."""
    from aiohttp import web

    from jarvis_core.modules.satellites.android import tablette_maison

    if not _autorise(req):
        return web.Response(status=403)
    dumps = lambda d: json.dumps(d, ensure_ascii=False)  # noqa: E731
    if req.method == "GET":
        return web.json_response(await tablette_maison.etats(), dumps=dumps)
    try:
        corps = await req.json()
    except ValueError:
        return web.json_response({"erreur": "JSON attendu"}, status=400)
    if req.path.endswith("/demande"):                    # un bouton « par Jarvis » : la phrase, comme tapée sur la tablette
        texte = str(corps.get("texte") or "").strip()[:300]
        qui = reconnaitre(req.cookies.get("jarvis_jeton", "")) or {}
        t = _CONNEXIONS.get(str(qui.get("id") or ""))
        if not texte or t is None:
            return web.json_response({"erreur": "tablette non connectée"}, status=400, dumps=dumps)
        asyncio.get_running_loop().create_task(t.tour_texte(texte))
        return web.json_response({"ok": True}, dumps=dumps)
    donnees = corps.get("donnees") if isinstance(corps.get("donnees"), dict) else None
    res = await tablette_maison.commande(str(corps.get("entite") or ""), str(corps.get("action") or ""), corps.get("valeur"),
                                         str(corps.get("service") or ""), donnees)
    return web.json_response(res, status=200 if res.get("ok") else 400, dumps=dumps)


async def _route_bibliotheque(req: Any) -> Any:
    """La bibliothèque des fiches : GET /maison/bibliotheque (le sommaire), /maison/fiche/{id} (une fiche entière)."""
    from aiohttp import web

    from jarvis_core.modules.maison.appareils import bibliotheque as B

    if not _autorise(req):
        return web.Response(status=403)
    dumps = lambda d: json.dumps(d, ensure_ascii=False)  # noqa: E731
    ident = req.match_info.get("ident")
    if ident is None:
        return web.json_response(B.sommaire(), dumps=dumps)
    f = B.detail(ident)
    return web.json_response(f, dumps=dumps) if f else web.Response(status=404)


async def _route_photo(req: Any) -> Any:
    """La vraie photo d'un appareil (vue Maison), rangée hors du dépôt dans DOSSIER/appareils."""
    from aiohttp import web

    if not _autorise(req):
        return web.Response(status=403)
    cle = req.match_info["cle"]
    p = DOSSIER / "appareils" / f"{cle}.png"
    if not re.match(r"^[a-z0-9_]{1,40}$", cle) or not p.is_file():
        return web.Response(status=404)
    return web.FileResponse(p, headers={"Content-Type": "image/png", "Cache-Control": "max-age=86400"})


async def _route_statique(req: Any) -> Any:
    """L'interface de Jarvis elle-même (l'export de omarchy/interface), avec le satellite injecté dans chaque page."""
    from aiohttp import web

    rel = req.path.lstrip("/")
    if rel == "ca.crt":
        ca, _, _ = certificats()
        return web.Response(body=ca.read_bytes(), content_type="application/x-x509-ca-cert")
    if rel == "satellite.js":
        return web.Response(body=f'window.__JV_SAT="{version_satellite()}";\n'.encode() + SATELLITE_JS.read_bytes(),
                            content_type="application/javascript", headers={"Cache-Control": "no-store"})
    racine = OUT.resolve()
    p = (racine / rel).resolve()
    if racine != p and racine not in p.parents:
        return web.Response(status=404)
    if p.is_dir():
        p = p / "index.html"
    elif not p.exists() and (racine / f"{rel}.html").exists():
        p = racine / f"{rel}.html"
    if not p.is_file():
        return web.Response(status=404)
    if p.suffix == ".html":
        html = p.read_text(encoding="utf-8")
        html = html.replace("<head>", '<head><script src="/satellite.js"></script>', 1)
        return web.Response(text=html, content_type="text/html", headers={"Cache-Control": "no-store"})
    import mimetypes

    type_ = mimetypes.guess_type(p.name)[0] or "application/octet-stream"
    cache = "public, max-age=31536000, immutable" if "/_next/static/" in f"/{rel}" else "no-cache"
    return web.FileResponse(p, headers={"Content-Type": type_, "Cache-Control": cache})


async def _page(t: "Tablette", msg: str) -> None:
    """Un message de l'interface (ce qu'elle confie à window.webkit sur le PC), venu de la tablette."""
    msg = str(msg or "")
    if msg.startswith(("say:", "ask:")):
        texte = " ".join(msg[4:].split())[:4000]
        if texte and not t.occupe:
            await t.tour_texte(texte)
    elif msg == "orb":
        commande = _ETAT.get("commande")
        if t.capture is None and not t.en_lecture:
            t.ecouter()                                  # toucher l'orbe de la tablette : on l'écoute
        elif commande is not None:
            await commande("orb")
    elif msg.startswith("tvretry:"):
        commande = _ETAT.get("commande")
        if commande is not None:
            await commande("tvretry " + "".join(ch for ch in msg[8:] if ch.isalnum())[:20])
    # pw: (mot de passe), kbd:, ws:, trou:, hold/release, etat:, close : propres au PC, jamais depuis la tablette.


async def _session(ws: Any) -> None:
    """Le WebSocket du satellite : appairage, ou bonjour + jeton ; puis micro (binaire) et messages (JSON)."""
    t: Tablette | None = None
    demande = ""
    try:
        async for brut in ws:
            if t is not None:
                t.vu = time.time()
            if isinstance(brut, (bytes, bytearray)):
                if t is not None:
                    await t.audio(bytes(brut))
                continue
            try:
                m = json.loads(brut)
            except ValueError:
                continue
            genre = m.get("t")
            if t is None:
                if genre == "appairage":
                    g = str(m.get("genre") or "tablette")
                    demande, code = demander_appairage(str(m.get("nom") or "tablette"), g)
                    annoncer = _ETAT["annoncer"]
                    if annoncer is not None:
                        await annoncer(f"Code d'appairage {'du téléphone' if g == 'téléphone' else 'de la tablette'} : {code}")
                    await ws.send(json.dumps({"t": "code_demande", "secondes": CODE_S}))
                elif genre == "code" and demande:
                    res = valider_appairage(demande, str(m.get("code") or ""))
                    await ws.send(json.dumps({"t": "jeton", "jeton": res[0], "id": res[1]["id"]} if res
                                             else {"t": "code_faux"}))
                elif genre == "bonjour":
                    app = reconnaitre(str(m.get("jeton") or ""))
                    if app is None:
                        await ws.send(json.dumps({"t": "inconnue"}))
                        continue
                    t = Tablette(ws, app)
                    t.version = str(m.get("version") or "")[:20]
                    t.fiche = fiche_propre(m.get("appareil"))
                    t.piece_annoncee = str(m.get("piece") or "salon")[:30]
                    t.piece = str(app.get("piece") or t.piece_annoncee)     # la pièce réglée dans Paramètres d'abord
                    ancienne = _CONNEXIONS.get(t.id)
                    if ancienne is not None:
                        await ancienne.ws.close(4000, "remplacée")
                    _CONNEXIONS[t.id] = t
                    _annoncer_appareil(t, t.piece)
                    await t.envoyer({"t": "bienvenue", "id": t.id, "cle": t.cle_images, "port_ha": port_ha()})
                    sat = str(m.get("sat") or "")
                    if sat != version_satellite() and time.time() - _RECHARGEES.get(t.id, 0) > 60:
                        _RECHARGEES[t.id] = time.time()          # une fois par minute au plus : jamais de boucle
                        logger.info("%s : page ancienne (%s), rechargée", t.id, sat or "sans version")
                        await t.envoyer({"t": "recharger"})
                continue
            if genre == "parle":                           # le bouton : on écoute sans « Hey Jarvis »
                if not t.occupe and not t.en_lecture:
                    t.ecouter()
            elif genre == "texte":
                texte = str(m.get("texte") or "").strip()[:500]
                if texte and not t.occupe:
                    await t.tour_texte(texte)
            elif genre == "page":
                await _page(t, str(m.get("m") or ""))
            elif genre == "lecture_finie":
                t.en_lecture = False
                t.fin_lecture.set()
            elif genre == "niveau":                      # la voix jouée ici anime l'orbe, comme au bureau
                niveau = _ETAT.get("niveau")
                if niveau is not None:
                    try:
                        niveau(max(0.0, min(1.0, float(m.get("v") or 0))))
                    except (TypeError, ValueError):
                        pass
            elif genre == "replique":
                await _replique(t, str(m.get("event") or ""))
            elif genre == "applis" and isinstance(m.get("liste"), list):
                t.applis = [{"nom": str(x.get("nom") or "")[:60], "paquet": str(x.get("paquet") or "")[:120]}
                            for x in m["liste"][:400] if isinstance(x, dict) and x.get("paquet")]
                logger.info("%s : %d applications", t.id, len(t.applis))
            elif genre == "capacites":
                _capacites_annoncees(t, m.get("caps"))
            elif genre == "battement":
                _battement(t)
                await t.envoyer({"t": "battement"})             # la page sait ainsi que la liaison vit
            elif genre == "batterie":
                try:
                    t.batterie = {"niveau": max(0, min(100, int(m.get("niveau")))), "en_charge": m.get("en_charge") is True,
                                  "quand": time.time()}
                except (TypeError, ValueError):
                    pass
    except Exception:  # noqa: BLE001 — une erreur à voir (une connexion coupée finit la boucle sans exception)
        logger.warning("tablette : session interrompue", exc_info=True)
    finally:
        if t is not None and _CONNEXIONS.get(t.id) is t:
            _CONNEXIONS.pop(t.id, None)
            t._fil.shutdown(wait=False)
        if t is not None:
            fin = ws.fin() if hasattr(ws, "fin") else ""
            logger.info("%s : déconnectée (%s, silence de %d s)", t.id, fin or "?", round(time.time() - t.vu))


async def _replique(t: "Tablette", event: str) -> None:
    """Une réplique préenregistrée (banque vocale), jouée par la tablette : ses écrans système parlent, comme au PC."""
    jouer = _ETAT.get("replique")
    if event not in REPLIQUES or jouer is None:
        return
    ev = jouer(event)
    if ev and ev.get("audio_b64"):
        t.en_lecture = True
        t.fin_lecture.clear()
        await t.envoyer({"t": "voix", "audio_b64": ev["audio_b64"], "format": "wav", "texte": "", "replique": event})


def _annoncer_appareil(t: Tablette, piece: str) -> None:
    """La tablette s'inscrit au registre des appareils comme le Pi : sa pièce et ses capacités (routage par pièce)."""
    devices = _ETAT["devices"]
    if devices is None:
        return
    try:
        genre = t.fiche.get("genre", "tablette")
        devices.register(t.id, type=GENRES.get(genre, "tablet"), runtime_kind="navigateur", label=t.nom,
                         metadata={"piece": piece[:30], "role": "téléphone" if genre == "téléphone" else "tablette murale",
                                   **{k: v for k, v in t.fiche.items() if k != "genre"}})
        devices.update_capabilities(t.id, [{"name": c, "capability_id": c, "value": True}
                                           for c in ("audio.input", "audio.output", "display", "camera.capture")])
        devices.heartbeat(t.id)
    except Exception:  # noqa: BLE001
        logger.debug("tablette : registre des appareils", exc_info=True)
    try:
        _garder_fiche(t.id, t.fiche)
    except OSError:
        logger.debug("tablette : fiche non gardée", exc_info=True)


def _battement(t: Tablette) -> None:
    devices = _ETAT["devices"]
    if devices is not None:
        try:
            devices.heartbeat(t.id)
        except Exception:  # noqa: BLE001
            pass


# ── Le tunnel de Home Assistant ──────────────────────────────────────────────────────────────────────────────────────
async def _tunnel(lecteur: asyncio.StreamReader, ecrivain: asyncio.StreamWriter) -> None:
    """TLS → 127.0.0.1:8123, octet pour octet (WebSocket de HA compris). La connexion de HA reste exigée."""
    try:
        hote, _, p = os.environ.get("JARVIS_TABLETTE_HA_CIBLE", "127.0.0.1:8123").rpartition(":")
        r2, w2 = await asyncio.wait_for(asyncio.open_connection(hote or "127.0.0.1", int(p)), 5)
    except Exception:  # noqa: BLE001
        ecrivain.close()
        return

    async def copier(a: asyncio.StreamReader, b: asyncio.StreamWriter) -> None:
        try:
            while (d := await a.read(65536)):
                b.write(d)
                await b.drain()
        except Exception:  # noqa: BLE001
            pass
        finally:
            b.close()

    await asyncio.gather(copier(lecteur, w2), copier(r2, ecrivain))


# ── Démarrage ────────────────────────────────────────────────────────────────────────────────────────────────────────
async def demarrer(phrase: Callable[[dict[str, Any]], Awaitable[dict[str, Any]]], *, devices: Any = None,
                   annoncer: Callable[[str], Awaitable[None]] | None = None,
                   texte: Callable[[str, str], Awaitable[None]] | None = None,
                   commande: Callable[[str], Awaitable[None]] | None = None,
                   niveau: Callable[[float], None] | None = None,
                   ecran: Callable[[str, str], None] | None = None,
                   replique: Callable[[str], dict[str, Any] | None] | None = None,
                   hote: str | None = None, port_: int | None = None, port_ha_: int | None = None) -> None:
    """Le serveur de la tablette (l'interface de Jarvis, son WebSocket et ses relais, en TLS) et le tunnel de Home
    Assistant. Réglage appareils.tablette."""
    from aiohttp import web

    _ETAT.update(phrase=phrase, devices=devices, annoncer=annoncer, texte=texte, commande=commande, niveau=niveau, ecran=ecran, replique=replique)
    try:
        ctx = contexte_tls()
    except Exception:  # noqa: BLE001
        logger.warning("tablette murale : certificats impossibles", exc_info=True)
        return
    hote = hote or os.environ.get("JARVIS_TABLETTE_HOTE", "").strip() or "0.0.0.0"   # réglage appareils.tablette_hote
    app = web.Application(client_max_size=4 * 1024 * 1024)
    app.router.add_get("/ws", _route_ws)
    app.router.add_get("/pont", _route_pont)
    app.router.add_route("*", "/relais/{chemin:.*}", _route_relais)
    app.router.add_route("*", "/reglages/{chemin:.*}", _route_reglages)
    app.router.add_get("/maison.json", _route_donnees)
    app.router.add_get("/maison/etats", _route_maison)
    app.router.add_get(r"/maison/photo/{cle}.png", _route_photo)
    app.router.add_post("/maison/commande", _route_maison)
    app.router.add_post("/maison/demande", _route_maison)
    app.router.add_get("/maison/bibliotheque", _route_bibliotheque)
    app.router.add_get(r"/maison/fiche/{ident}", _route_bibliotheque)
    app.router.add_get(r"/camera/{x:[^/]+\.jpg}", _route_donnees)
    app.router.add_get(r"/affiche/{x:[^/]+\.jpg}", _route_donnees)
    app.router.add_get("/{chemin:.*}", _route_statique)
    coureur = web.AppRunner(app, access_log=None)
    await coureur.setup()
    site = web.TCPSite(coureur, hote, port() if port_ is None else port_, ssl_context=ctx)
    try:
        await site.start()
    except OSError as exc:
        logger.warning("tablette murale non démarrée : %s", exc)
        return
    _ETAT["serveur"] = coureur
    p_ha = port_ha() if port_ha_ is None else port_ha_
    if p_ha:
        try:
            _ETAT["tunnel"] = await asyncio.start_server(_tunnel, hote, p_ha, ssl=ctx)
        except OSError as exc:
            logger.warning("tablette : tunnel de Home Assistant non démarré : %s", exc)
    soc = site._server.sockets if getattr(site, "_server", None) else []     # noqa: SLF001 — le port réel (tests)
    _ETAT["port"] = soc[0].getsockname()[1] if soc else 0
    logger.info("tablette murale · https sur le port %d (Home Assistant : %d)", _ETAT["port"], p_ha)
