"""Le bot Discord de Jarvis (passerelle WebSocket, messages privés seulement ; repris de Cindy, `lizi-im/src/discord/`).

Le propriétaire écrit au bot en message privé ; Jarvis répond dans la même conversation. Les salons des serveurs,
les autres personnes et les autres bots sont ignorés (comptés). Le socle (`socle.py`) porte les règles : demande
distante, accords par boutons (composants), reprise, découpage, journal sans contenu.

Réglages (`[messages]` de jarvis.toml, page Paramètres) :
  discord                JARVIS_DISCORD                 activé (actif seulement avec le jeton ET le propriétaire)
  discord_proprietaire   JARVIS_DISCORD_PROPRIETAIRE    identifiant Discord du propriétaire (mode développeur → copier)
Secret (trousseau) :
  JARVIS_DISCORD_TOKEN   jeton du bot (portail des développeurs ; testé par GET /users/@me)

La passerelle : Hello → Identify (intention DIRECT_MESSAGES seule : le contenu d'un message privé arrive sans
l'intention privilégiée MESSAGE_CONTENT) ou Resume après une coupure (même session, rien de perdu) ; battements de
cœur à l'intervalle donné, un battement sans accusé = connexion morte, on se reconnecte ; op 7 (reconnecte-toi) et
op 9 (session invalide) suivis. Fermeture 4004 : jeton refusé. Les boutons sont des composants ; un clic arrive en
INTERACTION_CREATE et la réponse « UPDATE_MESSAGE » met la carte à jour et retire ses boutons.

`JARVIS_DISCORD_API` et `JARVIS_DISCORD_GATEWAY` (techniques, tests) remplacent https://discord.com/api/v10 et
l'adresse donnée par GET /gateway/bot. websockets n'est importé qu'à la connexion.
"""
from __future__ import annotations

import asyncio
import json
import logging
import os
import random
import re
from typing import Any
from urllib import error, request

from .socle import Canal, JetonRefuse, boutons_de, lire_bouton

logger = logging.getLogger("jarvis.messageries")

API = "https://discord.com/api/v10"
LIMITE = 1900                         # 2000 au plus par message ; marge pour refermer un bloc de code
INTENT_DIRECT_MESSAGES = 1 << 12
FERMETURES_FATALES = {4004: "jeton refusé", 4010: "shard invalide", 4011: "shard requis", 4012: "version d'API",
                      4013: "intentions invalides", 4014: "intentions non autorisées"}
_MARKDOWN = re.compile(r"([\\*_~`|>\[\]()#-])")


class ErreurDiscord(Exception):
    def __init__(self, code: int) -> None:
        super().__init__(f"discord {code}")
        self.code = code


class Reconnecter(Exception):
    """La passerelle demande de se reconnecter (op 7, op 9, battement sans accusé)."""


def sans_mentions(texte: str) -> str:
    """@everyone / @here neutralisés (allowed_mentions bloque déjà toute mention ; ceinture et bretelles)."""
    return re.sub(r"@(everyone|here)", "@​\\1", texte)


class Discord(Canal):
    nom = "discord"
    libelle = "Discord"
    env_actif = "JARVIS_DISCORD"
    env_jeton = "JARVIS_DISCORD_TOKEN"
    env_proprietaire = "JARVIS_DISCORD_PROPRIETAIRE"
    limite = LIMITE

    def __init__(self, *a: Any, **k: Any) -> None:
        super().__init__(*a, **k)
        self.session: str = ""
        self.sequence: int | None = None
        self.reprise_url: str = ""
        self.moi: str = ""
        self._ws: Any = None
        self._accuse = True

    # ── formats ──
    def echapper(self, texte: str) -> str:
        return sans_mentions(_MARKDOWN.sub(r"\\\1", texte))

    def rendre(self, texte: str) -> str:
        return sans_mentions(texte)

    # ── REST ──
    def _rest_sync(self, methode: str, chemin: str, donnees: dict[str, Any] | None, delai: float) -> Any:
        base = (os.environ.get("JARVIS_DISCORD_API", "").strip() or API).rstrip("/")
        corps = json.dumps(donnees).encode() if donnees is not None else None
        req = request.Request(f"{base}{chemin}", data=corps, method=methode, headers={
            "Authorization": f"Bot {self.jeton()}", "Content-Type": "application/json",
            "User-Agent": "DiscordBot (https://github.com/samiriggui-code, 1.0) jarvis-os"})
        try:
            with request.urlopen(req, timeout=delai) as r:
                brut = r.read().decode()
                return json.loads(brut) if brut else {}
        except error.HTTPError as exc:
            if exc.code == 401:
                raise JetonRefuse() from None
            if exc.code == 429:
                try:
                    attente = float(json.loads(exc.read().decode() or "{}").get("retry_after") or 1)
                except ValueError:
                    attente = 1.0
                raise _Limite(attente) from None
            raise ErreurDiscord(exc.code) from None

    async def _rest(self, methode: str, chemin: str, donnees: dict[str, Any] | None = None, delai: float = 15.0) -> Any:
        try:
            return await asyncio.to_thread(self._rest_sync, methode, chemin, donnees, delai)
        except _Limite as exc:                       # limite de débit : une seconde chance
            await asyncio.sleep(min(exc.attente, 60))
            return await asyncio.to_thread(self._rest_sync, methode, chemin, donnees, delai)

    # ── passerelle ──
    async def _adresse(self) -> str:
        url = os.environ.get("JARVIS_DISCORD_GATEWAY", "").strip()
        if not url:
            url = str((await self._rest("GET", "/gateway/bot")).get("url") or "wss://gateway.discord.gg")
        return url.rstrip("/") + "/?v=10&encoding=json"

    async def _envoyer_ws(self, op: int, d: Any) -> None:
        await self._ws.send(json.dumps({"op": op, "d": d}))

    async def _boucle(self) -> None:
        try:
            from websockets.asyncio.client import connect
        except ImportError:  # websockets < 13
            from websockets import connect  # type: ignore[no-redef]

        url = self.reprise_url if (self.session and self.reprise_url) else await self._adresse()
        if self.session and self.reprise_url and "?" not in url:
            url = url.rstrip("/") + "/?v=10&encoding=json"
        async with connect(url, max_size=2 ** 22, open_timeout=15) as ws:
            self._ws = ws
            battement: asyncio.Task | None = None
            try:
                bonjour = json.loads(await asyncio.wait_for(ws.recv(), 20))
                if bonjour.get("op") != 10:
                    raise Reconnecter()
                intervalle = float(bonjour["d"]["heartbeat_interval"]) / 1000.0
                self._accuse = True
                battement = asyncio.ensure_future(self._battre(intervalle))
                if self.session and self.sequence is not None:
                    await self._envoyer_ws(6, {"token": self.jeton(), "session_id": self.session, "seq": self.sequence})
                else:
                    await self._identifier()
                async for brut in ws:
                    await self._paquet(json.loads(brut))
                    if not self.configure():
                        return
                    if battement.done():                       # battement sans accusé : connexion morte
                        raise Reconnecter()
            except Exception as exc:
                code = getattr(getattr(exc, "rcvd", None), "code", None) or getattr(ws, "close_code", None)
                if code in FERMETURES_FATALES:
                    self._oublier_session()
                    if code == 4004:
                        raise JetonRefuse() from None
                    self.etat.erreur = FERMETURES_FATALES[code]
                raise
            finally:
                if battement is not None:
                    battement.cancel()
                self._ws = None
            code = getattr(ws, "close_code", None)
            if code in FERMETURES_FATALES:
                self._oublier_session()
                if code == 4004:
                    raise JetonRefuse()
                self.etat.erreur = FERMETURES_FATALES[code]

    def _oublier_session(self) -> None:
        self.session, self.sequence, self.reprise_url = "", None, ""

    async def _identifier(self) -> None:
        await self._envoyer_ws(2, {"token": self.jeton(), "intents": INTENT_DIRECT_MESSAGES,
                                   "properties": {"os": "linux", "browser": "jarvis-os", "device": "jarvis-os"}})

    async def _battre(self, intervalle: float) -> None:
        await asyncio.sleep(intervalle * random.random())
        while True:
            if not self._accuse:
                logger.info("discord · battement sans accusé : reconnexion")
                try:
                    await self._ws.close(code=4000)
                except Exception:  # noqa: BLE001
                    pass
                return
            self._accuse = False
            await self._envoyer_ws(1, self.sequence)
            await asyncio.sleep(intervalle)

    async def _paquet(self, p: dict[str, Any]) -> None:
        op = p.get("op")
        if p.get("s") is not None:
            self.sequence = p["s"]
        if op == 11:
            self._accuse = True
        elif op == 1:
            await self._envoyer_ws(1, self.sequence)
        elif op == 7:
            raise Reconnecter()
        elif op == 9:
            if not p.get("d"):
                self._oublier_session()
            await asyncio.sleep(1 + random.random() * 2)
            raise Reconnecter()
        elif op == 0:
            await self._evenement(str(p.get("t") or ""), p.get("d") or {})

    async def _evenement(self, t: str, d: dict[str, Any]) -> None:
        if t == "READY":
            self.session = str(d.get("session_id") or "")
            self.reprise_url = str(d.get("resume_gateway_url") or "")
            self.moi = str((d.get("user") or {}).get("id") or "")
            self.connecte()
        elif t == "RESUMED":
            self.connecte()
            logger.info("discord · session reprise")
        elif t == "MESSAGE_CREATE":
            asyncio.ensure_future(self._sans_lever(self._message(d)))
        elif t == "INTERACTION_CREATE":
            asyncio.ensure_future(self._sans_lever(self._interaction(d)))
        await self.balayer()

    async def _sans_lever(self, coro: Any) -> None:
        try:
            await coro
        except Exception as exc:  # noqa: BLE001
            logger.warning("discord · évènement non traité (%s)", type(exc).__name__)

    async def _message(self, d: dict[str, Any]) -> None:
        auteur = d.get("author") or {}
        if auteur.get("bot") or (self.moi and str(auteur.get("id")) == self.moi):
            return                                              # ses propres messages, les autres bots
        if d.get("guild_id") or not self.est_proprietaire(auteur.get("id")):
            self.etranger("message")
            return
        if self.doublon(f"m{d.get('id')}"):
            return
        await self.recevoir_texte(d.get("channel_id"), d.get("content") or "")

    async def _interaction(self, d: dict[str, Any]) -> None:
        if d.get("type") != 3:                                  # 3 = composant (bouton)
            return
        qui = (d.get("user") or (d.get("member") or {}).get("user") or {}).get("id")
        if d.get("guild_id") or not self.est_proprietaire(qui):
            self.etranger("bouton")
            return
        if self.doublon(f"i{d.get('id')}"):
            return
        lu = lire_bouton((d.get("data") or {}).get("custom_id") or "")
        chemin = f"/interactions/{d.get('id')}/{d.get('token')}/callback"
        if lu is None:
            await self._rest("POST", chemin, {"type": 6})       # accusé sans changement
            return
        ident, oui = lu
        texte, tranche = await self.bouton(ident, oui)
        await self._rest("POST", chemin, {"type": 7, "data": {"content": texte[:2000], "components": [],
                                                              "allowed_mentions": {"parse": []}}})
        if tranche:
            await self.suite_bouton(d.get("channel_id"), oui)

    # ── envoi ──
    async def _envoyer(self, conv: Any, texte: str, demande: str | None) -> Any:
        donnees: dict[str, Any] = {"content": texte[:2000], "allowed_mentions": {"parse": []}}
        if demande:
            oui, non = boutons_de(demande)
            donnees["components"] = [{"type": 1, "components": [
                {"type": 2, "style": 3, "label": "Oui", "custom_id": oui},
                {"type": 2, "style": 4, "label": "Non", "custom_id": non}]}]
        r = await self._rest("POST", f"/channels/{conv}/messages", donnees)
        return conv, (r or {}).get("id")

    async def _modifier(self, ref: Any, texte: str) -> None:
        canal, message = ref
        await self._rest("PATCH", f"/channels/{canal}/messages/{message}",
                         {"content": texte[:2000], "components": [], "allowed_mentions": {"parse": []}})

    async def _ecrit(self, conv: Any) -> None:
        await self._rest("POST", f"/channels/{conv}/typing", None, 8.0)


class _Limite(Exception):
    def __init__(self, attente: float) -> None:
        super().__init__("429")
        self.attente = attente


__all__ = ["Discord", "sans_mentions"]
