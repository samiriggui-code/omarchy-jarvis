"""Le bot Telegram de Jarvis (API Bot, long polling `getUpdates` ; repris de Cindy, `lizi-im/src/telegram/`).

Le propriétaire écrit au bot en conversation privée ; Jarvis répond dans la même conversation. Tout le reste (groupes,
autres personnes, boutons touchés par un autre) est ignoré et compté. Le socle (`socle.py`) porte les règles : demande
distante, accords par boutons, reprise, découpage, journal sans contenu.

Réglages (`[messages]` de jarvis.toml, page Paramètres) :
  telegram               JARVIS_TELEGRAM                activé (actif seulement avec le jeton ET le propriétaire)
  telegram_proprietaire  JARVIS_TELEGRAM_PROPRIETAIRE   chat id du propriétaire (un nombre ; @userinfobot le donne)
Secret (trousseau) :
  JARVIS_TELEGRAM_TOKEN  jeton donné par @BotFather (testé par getMe)

Format : les réponses partent en HTML de Telegram (gras, code, liens), échappé ; un texte refusé par Telegram repart
en texte brut. Découpage à 3000 caractères source (4096 au plus une fois rendu, comme Cindy).
Un message reçu pendant que le Core était arrêté et vieux de plus de 15 minutes n'est pas traité.

`JARVIS_TELEGRAM_API` (technique, tests) remplace https://api.telegram.org. L'adresse d'appel contient le jeton : elle
n'est jamais journalisée.
"""
from __future__ import annotations

import asyncio
import html
import json
import logging
import os
import re
import time
from typing import Any
from urllib import error, request

from .socle import Canal, JetonRefuse, boutons_de, lire_bouton

logger = logging.getLogger("jarvis.messageries")

API = "https://api.telegram.org"
LIMITE_SOURCE = 3000
VIEUX_S = 15 * 60


class ErreurTelegram(Exception):
    def __init__(self, code: int, description: str = "", retry_after: float = 0.0) -> None:
        super().__init__(f"telegram {code}")
        self.code, self.description, self.retry_after = code, description, retry_after


_MOTIF = re.compile(r"```([\w+-]*)\n?(.*?)```|`([^`\n]+)`|\*\*(.+?)\*\*|\[([^\]\n]+)\]\((https?://[^)\s]+)\)", re.S)


def en_html(source: str) -> str:
    """Markdown léger → HTML de Telegram : blocs et bouts de code, gras, liens ; tout le reste échappé."""
    out, pos = [], 0
    for m in _MOTIF.finditer(source):
        out.append(html.escape(source[pos:m.start()], quote=False))
        if m.group(2) is not None:
            langue = m.group(1)
            code = html.escape(m.group(2).rstrip("\n"), quote=False)
            out.append(f'<pre><code class="language-{langue}">{code}</code></pre>' if langue else f"<pre>{code}</pre>")
        elif m.group(3) is not None:
            out.append(f"<code>{html.escape(m.group(3), quote=False)}</code>")
        elif m.group(4) is not None:
            out.append(f"<b>{html.escape(m.group(4), quote=False)}</b>")
        else:
            out.append(f'<a href="{html.escape(m.group(6), quote=True)}">{html.escape(m.group(5), quote=False)}</a>')
        pos = m.end()
    out.append(html.escape(source[pos:], quote=False))
    return "".join(out)


def en_brut(texte_html: str) -> str:
    return html.unescape(re.sub(r"<[^>]+>", "", texte_html))


class Telegram(Canal):
    nom = "telegram"
    libelle = "Telegram"
    env_actif = "JARVIS_TELEGRAM"
    env_jeton = "JARVIS_TELEGRAM_TOKEN"
    env_proprietaire = "JARVIS_TELEGRAM_PROPRIETAIRE"
    limite = LIMITE_SOURCE
    attente_poll = 25                   # secondes du long polling
    attente_conflit_s = 30.0            # un autre programme lit ce bot (409) : on patiente sans insister

    def __init__(self, *a: Any, **k: Any) -> None:
        super().__init__(*a, **k)
        self.offset = 0

    # ── formats ──
    def echapper(self, texte: str) -> str:
        return html.escape(texte, quote=False)

    def rendre(self, texte: str) -> str:
        return en_html(texte)

    # ── HTTP ──
    def _api_sync(self, methode: str, donnees: dict[str, Any], delai: float) -> Any:
        base = (os.environ.get("JARVIS_TELEGRAM_API", "").strip() or API).rstrip("/")
        req = request.Request(f"{base}/bot{self.jeton()}/{methode}", data=json.dumps(donnees).encode(), method="POST",
                              headers={"Content-Type": "application/json", "User-Agent": "jarvis-os"})
        try:
            with request.urlopen(req, timeout=delai) as r:
                corps = json.loads(r.read().decode() or "{}")
        except error.HTTPError as exc:
            try:
                corps = json.loads(exc.read().decode() or "{}")
            except ValueError:
                corps = {}
            corps.setdefault("error_code", exc.code)
        if corps.get("ok"):
            return corps.get("result")
        code = int(corps.get("error_code") or 0)
        if code in (401, 404) and methode == "getMe":
            raise JetonRefuse()
        if code == 401:
            raise JetonRefuse()
        raise ErreurTelegram(code, str(corps.get("description") or "")[:120],
                             float((corps.get("parameters") or {}).get("retry_after") or 0))

    async def _appel(self, methode: str, donnees: dict[str, Any], delai: float = 15.0) -> Any:
        try:
            return await asyncio.to_thread(self._api_sync, methode, donnees, delai)
        except ErreurTelegram as exc:
            if exc.code != 429 or not exc.retry_after:
                raise
            await asyncio.sleep(min(exc.retry_after, 60))                # limite de débit : une seconde chance
            return await asyncio.to_thread(self._api_sync, methode, donnees, delai)

    # ── réception ──
    async def _boucle(self) -> None:
        await self._appel("getMe", {})
        self.connecte()
        while self.configure():
            try:
                majs = await self._appel("getUpdates", {"offset": self.offset, "timeout": self.attente_poll,
                                                        "allowed_updates": ["message", "callback_query"]},
                                         self.attente_poll + 10)
            except ErreurTelegram as exc:
                if exc.code != 409:
                    raise
                self.etat.erreur = "un autre programme lit ce bot"
                logger.info("telegram · conflit (un autre programme lit ce bot) : attente %.0f s", self.attente_conflit_s)
                await asyncio.sleep(self.attente_conflit_s)
                continue
            self.connecte()
            for maj in majs or []:
                try:
                    self.offset = max(self.offset, int(maj.get("update_id", 0)) + 1)
                except (TypeError, ValueError):
                    continue
                asyncio.ensure_future(self._traiter_sans_lever(maj))
            await self.balayer()

    async def _traiter_sans_lever(self, maj: dict[str, Any]) -> None:
        try:
            await self.traiter(maj)
        except Exception as exc:  # noqa: BLE001
            logger.warning("telegram · mise à jour non traitée (%s)", type(exc).__name__)

    async def traiter(self, maj: dict[str, Any]) -> None:
        if "callback_query" in maj:
            await self._bouton(maj["callback_query"])
            return
        m = maj.get("message")
        if not isinstance(m, dict):
            return
        chat = m.get("chat") or {}
        expediteur = (m.get("from") or {}).get("id")
        if chat.get("type") != "private" or not self.est_proprietaire(expediteur) or not self.est_proprietaire(chat.get("id")):
            self.etranger("message")
            return
        if self.doublon(f"m{chat.get('id')}:{m.get('message_id')}"):
            return
        if time.time() - float(m.get("date") or time.time()) > VIEUX_S:
            logger.info("telegram · ancien message ignoré (reçu pendant l'arrêt)")
            return
        await self.recevoir_texte(chat["id"], m.get("text") or m.get("caption") or "")

    async def _bouton(self, cq: dict[str, Any]) -> None:
        msg = cq.get("message") or {}
        chat = msg.get("chat") or {}
        if not self.est_proprietaire((cq.get("from") or {}).get("id")) or chat.get("type") != "private":
            self.etranger("bouton")
            return
        if self.doublon(f"c{cq.get('id')}"):
            return
        lu = lire_bouton(cq.get("data") or "")
        if lu is None:
            await self._appel("answerCallbackQuery", {"callback_query_id": cq.get("id")})
            return
        ident, oui = lu
        texte, tranche = await self.bouton(ident, oui)
        await self._appel("answerCallbackQuery", {"callback_query_id": cq.get("id"),
                                                  "text": "C'est noté." if tranche else "Rien n'a changé."})
        if msg.get("message_id") is not None:
            await self._modifier((chat.get("id"), msg.get("message_id")), texte)
        if tranche:
            await self.suite_bouton(chat.get("id"), oui)

    # ── envoi ──
    async def _envoyer(self, conv: Any, texte: str, demande: str | None) -> Any:
        donnees: dict[str, Any] = {"chat_id": conv, "text": texte, "parse_mode": "HTML", "disable_web_page_preview": True}
        if demande:
            oui, non = boutons_de(demande)
            donnees["reply_markup"] = {"inline_keyboard": [[{"text": "Oui", "callback_data": oui},
                                                            {"text": "Non", "callback_data": non}]]}
        try:
            r = await self._appel("sendMessage", donnees)
        except ErreurTelegram as exc:
            if exc.code != 400:
                raise
            donnees.pop("parse_mode")                     # HTML refusé : le même texte, brut
            donnees["text"] = en_brut(texte)
            r = await self._appel("sendMessage", donnees)
        return conv, (r or {}).get("message_id")

    async def _modifier(self, ref: Any, texte: str) -> None:
        chat, message = ref
        try:
            await self._appel("editMessageText", {"chat_id": chat, "message_id": message, "text": texte,
                                                  "parse_mode": "HTML", "reply_markup": {"inline_keyboard": []}})
        except ErreurTelegram as exc:
            if exc.code != 400 or "not modified" not in exc.description:
                raise

    async def _ecrit(self, conv: Any) -> None:
        await self._appel("sendChatAction", {"chat_id": conv, "action": "typing"}, 8.0)


__all__ = ["Telegram", "en_html", "en_brut"]
