"""Adaptateur Plex — côté Core, sans LLM.

Le cahier des charges §11 nomme Plex explicitement dans la liste de ce qui doit
survivre au « Mode 3 — sans LLM : le Core continue (HA, **Plex**, Holomat…) ».
`media.video` était pourtant déclarée `Owner.DEVICE`, avec la note « relève d'un
agent d'appareil » : une capacité annoncée à l'utilisateur, jamais câblée.

Ce module la câble, et suit le même patron que `homeassistant.py` — `urllib` +
`asyncio.to_thread`, listes fermées, aucune inférence. Pour la même raison : on
ne demande pas à un modèle 8B quel épisode reprendre.

Le chemin, mesuré le 2026-08-05 sur *Farscape* S01E03 :

    Core → API Plex (/search, /library/onDeck) → lien plex:// → lecteur

Trois faits l'ont dicté, tous vérifiés plutôt que supposés :

  * **AirPlay vidéo ne marche pas.** `pyatv` pousse un flux par l'AirPlay v1
    (`/play` puis `/playback-info`) ; tvOS 26 répond 500 sur le second. Le
    transcodage HLS démarrait côté serveur puis restait à 0 % — personne ne
    venait chercher le flux.
  * **Le lien `plex://` marche.** Ce n'est pas un flux à décoder, c'est un schéma
    d'URL que le système remet à l'application Plex. Elle lit alors le fichier en
    direct depuis le serveur : le Pi n'est jamais sur le chemin vidéo.
  * **L'état se lit chez Plex, pas chez Home Assistant.** Faute de MRP appairé,
    les attributs `app` et `media_title` de HA restent vides. `/status/sessions`,
    lui, donne titre, saison, épisode, position et état de lecture.

Le point de reprise vient de `/library/onDeck` — c'est Plex qui tient le
marque-page, pas nous. « Reprends Farscape » a redémarré à 40:52 sans qu'on ait
eu à mémoriser quoi que ce soit.
"""

from __future__ import annotations

import dataclasses

import re

import asyncio
import json
import logging
import os
import time
from dataclasses import dataclass
from typing import Any
from urllib import error, parse, request
from jarvis_core.socle.util.texte import plier_nfd

logger = logging.getLogger("jarvis.plex")

DEFAULT_URL = ""  # JARVIS_PLEX_URL dans .env

# Le ProLiant s'annonce sur deux cartes réseau (<IP locale> et .57). On vise
# .44 explicitement : laisser Plex choisir ferait dépendre le chemin vidéo de
# l'ordre de découverte, qui change au redémarrage.

# Le catalogue bouge à l'échelle de la semaine, pas de la commande vocale. Cinq
# minutes : un film ajouté apparaît vite, et « lance Farscape » ne relit pas
# 230 fiches à chaque fois.
CATALOG_TTL_S = 300.0

# Ce qu'on accepte de lancer. Liste fermée : `/library/metadata/{id}` accepte
# aussi des identifiants de saison ou de collection, qui ne « se lisent » pas.
PLAYABLE = {"movie", "episode"}


class PlexUnavailable(RuntimeError):
    """Plex n'est pas joignable ou pas configuré. Jamais silencieux."""


class PlexAmbiguous(RuntimeError):
    """Plusieurs titres correspondent — on ne devine pas lequel lancer."""


@dataclass(frozen=True)
class Item:
    """Une chose lisible, avec son marque-page s'il existe."""

    rating_key: str
    kind: str
    title: str
    show: str | None = None
    season: int | None = None
    episode: int | None = None
    offset_ms: int = 0
    duration_ms: int = 0

    @property
    def label(self) -> str:
        """Ce qu'on dit à voix haute — jamais un identifiant."""
        if self.show and self.season and self.episode:
            return f"{self.show} saison {self.season} épisode {self.episode}"
        return self.title

    @property
    def resumes_at(self) -> str:
        total = self.offset_ms // 1000
        return f"{total // 60}:{total % 60:02d}"


@dataclass(frozen=True)
class Player:
    """Un lecteur, et par quel chemin on lui parle.

    `kind` décide du back-end. Deux existent, et ils ne se valent pas :

      * `appletv` — lien `plex://` remis par Home Assistant à tvOS, qui le confie
        à l'application Plex. Elle lit alors le fichier en direct : rien ne
        transcode. **Vérifié** le 2026-08-05 (*Farscape* S01E03, reprise à 40:52).
      * `cast`    — flux HLS du transcodeur Plex, diffusé par Home Assistant vers
        un appareil Google Cast. **Vérifié** le même soir sur le player Free
        (*Ad Astra*, position qui avance, transcodage réellement tiré).

    Les deux ne se valent pas, et le choix n'est pas cosmétique : le premier ne
    coûte rien au serveur, le second lui fait transcoder en direct. On préfère
    donc `appletv` partout où il existe.

    Une troisième voie a été essayée et **abandonnée** : ADB sur le player Free.
    L'autorisation obtenue, l'application s'ouvre et le lien arrive entier — mais
    le client Plex Android ne déclenche pas la lecture, sous aucune des trois
    formes d'URL essayées, et ne s'enregistre pas non plus comme client Companion.
    Le Cast rend le sujet sans objet.
    """

    room: str
    kind: str
    target: str


# 12/10 : par les APPLIS INSTALLÉES, plus de Cast (demande du propriétaire). La nouvelle appli Plex ignore les liens
# `plex://` sur la box comme sur l'Apple TV (mesuré) :
#   - salon : l'appli Plex du Freebox Player, pilotée écran par écran par ADB (plex_android.py) ; Plex voit la lecture ;
#   - chambre : Infuse sur l'Apple TV, qui lit le fichier par un lien `infuse://x-callback-url/play` ; Plex ne la voit
#     pas, l'état vient de l'Apple TV (Home Assistant).
PLAYERS: dict[str, Player] = {
    "chambre": Player(room="chambre", kind="infuse", target="media_player.chambre_chambre"),
    "salon": Player(room="salon", kind="android_ui", target=os.environ.get("JARVIS_SALON_ADB_ENTITY") or "media_player.android_tv_192_168_1_49"),
}

# Le player Free n'était plus joignable par Cast : le conteneur HA ne résolvait
# pas son nom mDNS (`Name does not resolve`), et l'entité restait `unavailable`.
# `known_hosts: ["<IP locale>"]` sur l'intégration Cast l'a rendue vivante. Ce
# réglage vit dans le `.storage` de HA, PAS dans `omarchy/homeassistant/` — il
# n'est pas exprimable en YAML, et disparaîtra avec la carte SD.

# Paramètres du transcodeur « universal ». Ce jeu précis a produit un manifeste
# valide (1920×808, H.264) ; en changer trois d'un coup a valu un HTTP 400.
_TRANSCODE = {
    "protocol": "hls",
    "fastSeek": "1",
    "directPlay": "0",
    "directStream": "1",
    "subtitleSize": "100",
    "audioBoost": "100",
    "location": "lan",
    "maxVideoBitrate": "20000",
    "videoQuality": "100",
    "videoResolution": "1920x1080",
    "X-Plex-Platform": "iOS",
}

# La chambre est le seul point où JARVIS entend ET parle ET voit (cf. topologie :
# le NUC y est, le Pi du salon n'a aucun micro). Une demande sans pièce nommée
# vient donc presque toujours de là.
DEFAULT_ROOM = "chambre"


# Ce qui, dans une demande, dit « une série » (et pas un film) : saison, épisode, le mot série lui-même.
_MOTS_SERIE = re.compile(r"\b(?:series?|saisons?|episodes?)\b")
_MOT_FILM = re.compile(r"\bfilms?\b")
_ANNEE = re.compile(r"\b(19\d{2}|20\d{2})\b")
# Verbes d'ordre en tête de phrase (« lance Stargate ») : ils ne font pas partie du titre.
_VERBES = re.compile(r"^(?:(?:lance|lancer|lances|mets|mettre|met|joue|jouer|regarde|regarder|passe|reprends|reprendre)"
                     r"(?:\s*-?\s*moi)?\s+)?(?:(?:le|un)\s+film\s+)?", re.I)


def _cle(text: str) -> str:
    """Un titre réduit à ses mots : « Stargate : La porte des étoiles » → « stargate la porte des etoiles »."""
    return re.sub(r"[^a-z0-9]+", " ", _fold(text)).strip()


def _titre_principal(title: str) -> str:
    """Le titre avant son sous-titre : « Stargate : Continuum » → « Stargate » (« Stargate SG-1 » reste entier)."""
    return re.split(r"\s*:\s*|\s+[-–]\s+", str(title or ""), maxsplit=1)[0]


def _titre_demande(phrase: str) -> tuple[str, int | None]:
    """Le titre cherché et l'année précisée, sans verbe d'ordre ni « (film, 1994) » : c'est ce qu'on envoie à la
    recherche de Plex. L'année n'est lue qu'en annotation — entre parenthèses ou en fin (« , 1994 », « de 1994 ») —
    pour ne pas amputer « 1917 » ou « Blade Runner 2049 »."""
    t = _VERBES.sub("", str(phrase or "").strip(), count=1)
    notes = " ".join(re.findall(r"\(([^)]*)\)", t))
    t = re.sub(r"\([^)]*\)", " ", t)
    if fin := re.search(r"(?:,|\s(?:de|en|sorti en))\s*((?:19|20)\d{2})\s*$", t):
        notes, t = f"{notes} {fin.group(1)}", t[:fin.start()]
    t = re.sub(r"(?i)^\s*(?:le\s+)?films?\s+|\s+\(?films?\)?\s*$", " ", t)
    annee = int(a.group(1)) if (a := _ANNEE.search(notes)) else None
    return re.sub(r"\s+", " ", t).strip(" ,;-"), annee


def _fold(text: str) -> str:
    """Minuscule sans accent — « Séries » et « series » doivent se rencontrer.

    Même raison que dans `homeassistant.py` : la transcription vocale ne restitue
    pas les accents de façon fiable. C'est ce défaut précis qui avait fait rater
    « lumiere » au routeur d'intentions.
    """
    return plier_nfd(str(text or ""))


class PlexAdapter:
    """Seule voie du Core vers Plex.

    Aucun LLM, aucune dépendance HTTP supplémentaire.
    """

    def __init__(self, url: str | None = None, token: str | None = None,
                 timeout: float = 8.0) -> None:
        self.url = (url or os.environ.get("JARVIS_PLEX_URL") or DEFAULT_URL).rstrip("/")
        self.token = token or os.environ.get("JARVIS_PLEX_TOKEN") or ""
        self.timeout = timeout
        self._server_id: str | None = None
        self._on_deck: tuple[float, list[Item]] | None = None

    @property
    def configured(self) -> bool:
        return bool(self.token)

    # ── Lecture ──────────────────────────────────────────────────────────────

    def _get(self, path: str, **params: str) -> Any:
        if not self.configured:
            raise PlexUnavailable("JARVIS_PLEX_TOKEN absente — Plex n'est pas raccordé.")

        query = parse.urlencode(params)
        url = f"{self.url}{path}" + (f"?{query}" if query else "")
        req = request.Request(
            url,
            method="GET",
            # Le jeton passe par l'en-tête, pas par l'URL : une URL finit dans les
            # journaux d'accès, un en-tête beaucoup moins.
            headers={"X-Plex-Token": self.token, "Accept": "application/json"},
        )
        with request.urlopen(req, timeout=self.timeout) as resp:
            return json.loads(resp.read().decode("utf-8") or "{}")

    async def _fetch(self, path: str, **params: str) -> dict[str, Any]:
        try:
            payload = await asyncio.to_thread(self._get, path, **params)
        except PlexUnavailable:
            raise
        except error.HTTPError as exc:
            raise PlexUnavailable(f"HTTP {exc.code} depuis Plex sur {path}") from exc
        except Exception as exc:  # noqa: BLE001
            raise PlexUnavailable(f"Plex injoignable : {exc}") from exc

        container = payload.get("MediaContainer")
        return container if isinstance(container, dict) else {}

    async def server_name(self) -> str:
        """Le nom du serveur tel que les applis l'affichent (« DESKTOP-… ») : il distingue SA bibliothèque du catalogue
        en ligne de Plex dans les résultats de recherche."""
        if not getattr(self, "_server_name", None):
            self._server_name = str((await self._fetch("/")).get("friendlyName") or "")
        return self._server_name

    async def metadata(self, rating_key: str) -> dict[str, Any]:
        meta = (await self._fetch(f"/library/metadata/{parse.quote(rating_key)}")).get("Metadata") or [{}]
        return meta[0] if isinstance(meta[0], dict) else {}

    async def infuse_link(self, item: Item) -> str:
        """Le lien qui fait lire le FICHIER à Infuse (Apple TV) : l'adresse directe de la partie, avec le jeton (il ne
        quitte pas le réseau local : serveur → Apple TV). Une position de reprise n'est ajoutée que si elle existe — un
        `position=0` explicite a laissé Infuse bloqué à 0:00 le 12/10."""
        raw = await self.metadata(item.rating_key)
        part = ((raw.get("Media") or [{}])[0].get("Part") or [{}])[0]
        if not part.get("key"):
            raise PlexUnavailable("fichier introuvable pour ce titre")
        # Un nom que Infuse sait lire (« Série - S01E02 - Titre », « Film (2011) ») : il en tire l'affiche et le titre
        # affiché (« Farscape - S1 ∙ E2 - … »), que la vérification relit. Espaces en %20 : « + » n'est pas décodé.
        ext = part.get("container") or "mkv"
        if item.show and item.season and item.episode:
            nom = f"{item.show} - S{item.season:02d}E{item.episode:02d} - {raw.get('title') or item.title}.{ext}"
        else:
            nom = f"{item.title} ({raw['year']}).{ext}" if raw.get("year") else f"{item.title}.{ext}"
        q = {"url": f"{self.url}{part['key']}?X-Plex-Token={self.token}", "filename": nom}
        if item.offset_ms > 0:
            q["position"] = str(item.offset_ms // 1000)
        return "infuse://x-callback-url/play?" + parse.urlencode(q, quote_via=parse.quote)

    async def health(self) -> bool:
        if not self.configured:
            return False
        try:
            return bool(await self.server_id())
        except Exception:
            return False

    async def server_id(self) -> str:
        """`machineIdentifier` — la moitié serveur du lien `plex://`.

        Lu une fois puis gardé : il ne change qu'à la réinstallation du serveur.
        """
        if self._server_id:
            return self._server_id

        identity = await self._fetch("/identity")
        machine = str(identity.get("machineIdentifier") or "")
        if not machine:
            raise PlexUnavailable("le serveur Plex ne donne pas son identifiant")

        self._server_id = machine
        return machine

    @staticmethod
    def _item(raw: dict[str, Any]) -> Item | None:
        kind = str(raw.get("type") or "")
        key = str(raw.get("ratingKey") or "")
        if not key or kind not in PLAYABLE:
            return None

        def _int(name: str) -> int | None:
            value = raw.get(name)
            return int(value) if isinstance(value, (int, float)) else None

        return Item(
            rating_key=key,
            kind=kind,
            title=str(raw.get("title") or ""),
            show=str(raw.get("grandparentTitle")) if raw.get("grandparentTitle") else None,
            season=_int("parentIndex"),
            episode=_int("index"),
            offset_ms=int(raw.get("viewOffset") or 0),
            duration_ms=int(raw.get("duration") or 0),
        )

    async def on_deck(self, *, force: bool = False) -> list[Item]:
        """Ce qui est commencé et pas fini — le marque-page tenu par Plex."""
        now = time.monotonic()
        if not force and self._on_deck and now - self._on_deck[0] < CATALOG_TTL_S:
            return self._on_deck[1]

        container = await self._fetch("/library/onDeck")
        items = [i for raw in container.get("Metadata", []) if (i := self._item(raw))]
        self._on_deck = (now, items)
        return items

    async def search(self, phrase: str) -> list[Item]:
        """Recherche déterministe — l'index de Plex, pas une similarité inventée.

        Une série remonte comme `show`, qui n'est pas lisible tel quel : on
        redescend alors sur SON `onDeck`, c'est-à-dire l'épisode où l'utilisateur
        s'est arrêté. « Lance Farscape » ne veut jamais dire « épisode 1 ».
        """
        container = await self._fetch("/search", query=phrase)
        raw_items = [r for r in container.get("Metadata", []) if isinstance(r, dict)]

        out: list[Item] = []
        for raw in raw_items:
            if item := self._item(raw):
                out.append(item)
                continue
            if str(raw.get("type")) == "show" and (key := raw.get("ratingKey")):
                out.extend(await self._show_on_deck(str(key)))
        return out

    async def episode(self, show: str, season: int, number: int) -> Item | None:
        """L'épisode exact d'une série (« saison 1 épisode 1 »)."""
        if not show:
            return None
        container = await self._fetch("/search", query=show)
        for raw in container.get("Metadata", []):
            if not isinstance(raw, dict) or str(raw.get("type")) != "show" or not raw.get("ratingKey"):
                continue
            leaves = await self._fetch(f"/library/metadata/{parse.quote(str(raw['ratingKey']))}/allLeaves")
            for ep in leaves.get("Metadata", []):
                if isinstance(ep, dict) and ep.get("parentIndex") == season and ep.get("index") == number:
                    item = self._item(ep)
                    if item:
                        return dataclasses.replace(item, offset_ms=0) if hasattr(item, "offset_ms") else item
        return None

    async def _show_on_deck(self, show_key: str) -> list[Item]:
        """L'épisode en cours d'une série ; pas commencée → premier épisode non vu.

        Plex répond 404 sur `onDeck` quand la série n'a jamais été lancée.
        """
        key = parse.quote(show_key)
        try:
            container = await self._fetch(f"/library/metadata/{key}/onDeck")
            items = [i for raw in container.get("Metadata", []) if (i := self._item(raw))]
        except PlexUnavailable:
            items = []
        if items:
            return items
        leaves = (await self._fetch(f"/library/metadata/{key}/allLeaves")).get("Metadata", [])
        unwatched = [r for r in leaves if not r.get("viewCount")] or leaves
        return [i for raw in unwatched[:1] if (i := self._item(raw))]

    async def resolve(self, phrase: str) -> list[Item]:
        """Que désigne cette phrase ?

        L'ordre compte. On regarde d'abord ce qui est **déjà commencé** : « reprends
        Farscape » et « lance Farscape » désignent la même chose pour un humain, et
        repartir du début d'une série de 88 épisodes serait le pire des échecs
        silencieux. À défaut seulement, on cherche dans le catalogue.
        """
        folded = _fold(phrase)
        # « Farscape saison 1 épisode 1 », « S01E01 » : un épisode précis, pas la reprise.
        m = re.search(r"\bs(?:aison)?\s*0*(\d{1,2})\s*(?:,|et)?\s*e(?:pisode)?\s*0*(\d{1,3})\b", folded)
        if m:
            show = folded[:m.start()].strip(" ,-")
            exact = await self.episode(show, int(m.group(1)), int(m.group(2)))
            if exact:
                return [exact]
            folded = show
        # 13/10 : « Stargate » (le film de 1994) lançait Stargate SG-1 S02E09. La cause : le marque-page ci-dessous
        # passait en premier et acceptait N'IMPORTE QUEL mot commun (« stargate ») ; la série, entamée, gagnait toujours,
        # même pour « Stargate : La porte des étoiles (film, 1994) ». Désormais, tant que la demande ne parle ni de
        # série, ni de saison, ni d'épisode, un FILM de la bibliothèque dont c'est le titre passe d'abord.
        if not (m or _MOTS_SERIE.search(folded)):
            film_demande = bool(_MOT_FILM.search(folded))
            films = await self._films(phrase, film_demande=film_demande)
            if films or film_demande:
                return films                           # « film » dit et aucun ne correspond : surtout pas un épisode
        words = [w for w in folded.split() if len(w) > 3]
        if not words:
            return []

        started = [
            item for item in await self.on_deck()
            if any(w in _fold(f"{item.show or ''} {item.title}") for w in words)
        ]
        if started:
            return started

        return await self.search(phrase)

    async def _films(self, phrase: str, *, film_demande: bool) -> list[Item]:
        """Les films de la bibliothèque que cette phrase NOMME — le type vient du serveur (`type: movie`).

        Un film l'emporte sur une série entamée quand son titre (ou son titre original, « Stargate » pour « Stargate :
        La porte des étoiles ») est exactement celui demandé ; ou quand le titre principal (avant le sous-titre) l'est
        et qu'aucune série ne porte exactement ce nom (« Farscape » reste la série, pas « Farscape : The Peacekeeper
        Wars »). Si la phrase dit « film », un film qui contient tous les mots demandés suffit. Plusieurs films à égalité :
        on les rend tous, `execute` refuse de choisir (PlexAmbiguous). Plex injoignable : rien ici, le chemin habituel
        dira l'erreur.
        """
        titre, annee = _titre_demande(phrase)
        cle = _cle(titre)
        if not cle:
            return []
        try:
            raws = await self._recherche_brute(titre)
            if not any(r.get("type") == "movie" for r in raws) and " " in cle:
                # la recherche de Plex peut ne rien rendre pour « Stargate Continuum » (sans « : ») : on cherche le
                # premier mot, et c'est NOTRE comparaison ci-dessous qui trie.
                mot = next((w for w in cle.split() if len(w) > 3), "")
                raws += await self._recherche_brute(mot) if mot else []
        except PlexUnavailable as exc:
            logger.info("Plex · recherche de film impossible (%s)", exc)
            return []

        films = list({str(r["ratingKey"]): r for r in raws if r.get("type") == "movie" and r.get("ratingKey")}.values())
        if annee:
            films = [f for f in films if f.get("year") == annee]
        serie_exacte = any(cle in (_cle(r.get("title")), _cle(r.get("originalTitle"))) for r in raws if r.get("type") == "show")

        def note(r: dict[str, Any]) -> int:
            noms = {_cle(r.get("title")), _cle(r.get("originalTitle"))} - {""}
            if cle in noms:
                return 3
            if cle == _cle(_titre_principal(str(r.get("title") or ""))):
                return 2
            mots = set(" ".join(noms).split())
            return 1 if all(w in mots for w in cle.split()) else 0

        notes = {str(r["ratingKey"]): note(r) for r in films}
        if notes and max(notes.values()) == 2:
            # À égalité sur le titre principal (« Stargate : … » ×3) : le titre original, que /search ne rend pas
            # toujours, départage — on le lit sur la fiche du film.
            for i, r in enumerate(films):
                if notes[str(r["ratingKey"])] == 2 and not r.get("originalTitle"):
                    try:
                        films[i] = r = {**r, "originalTitle": (await self.metadata(str(r["ratingKey"]))).get("originalTitle")}
                    except PlexUnavailable:
                        continue
                    notes[str(r["ratingKey"])] = note(r)
        meilleure = max(notes.values(), default=0)
        if meilleure == 3 or (meilleure == 2 and not serie_exacte) or (film_demande and meilleure >= 1):
            return [i for r in films if notes[str(r["ratingKey"])] == meilleure and (i := self._item(r))]
        return []

    async def _recherche_brute(self, phrase: str) -> list[dict[str, Any]]:
        """Les fiches telles que `/search` les rend (films, séries, épisodes), avec leur type."""
        return [r for r in (await self._fetch("/search", query=phrase)).get("Metadata", []) if isinstance(r, dict)]

    async def sessions(self) -> list[dict[str, Any]]:
        """Ce qui joue en ce moment — la source de vérité, HA étant aveugle ici."""
        container = await self._fetch("/status/sessions")
        out: list[dict[str, Any]] = []
        for raw in container.get("Metadata", []):
            if not isinstance(raw, dict):
                continue
            player = raw.get("Player") or {}
            item = self._item(raw)
            out.append({
                "title": item.label if item else str(raw.get("title") or ""),
                "state": str(player.get("state") or ""),
                "player": str(player.get("title") or ""),
                "address": str(player.get("address") or ""),
                "position": item.resumes_at if item else "",
                # pour la vérification de lecture (tv_verif) : quel titre, où en est-il, sur quelle durée
                "rating_key": item.rating_key if item else str(raw.get("ratingKey") or ""),
                "offset_ms": item.offset_ms if item else int(raw.get("viewOffset") or 0),
                "duration_ms": item.duration_ms if item else int(raw.get("duration") or 0),
            })
        return out

    # ── Action ───────────────────────────────────────────────────────────────

    async def link_for(self, item: Item) -> str:
        """Le lien profond. `plex://play` + la clé de métadonnée + le serveur."""
        metadata_key = parse.quote(f"/library/metadata/{item.rating_key}", safe="")
        return f"plex://play/?metadataKey={metadata_key}&server={await self.server_id()}"

    async def play(self, item: Item, player: Player) -> dict[str, Any]:
        """Envoie le lien au lecteur. Le back-end dépend de `player.kind`."""
        if item.kind not in PLAYABLE:
            raise PlexUnavailable(f"« {item.kind} » ne se lit pas directement")

        if player.kind == "android_ui":
            await self._jouer_box(item, player)
        elif player.kind == "infuse":
            await self._ha_play_media(player.target, "url", await self.infuse_link(item))
        elif player.kind == "appletv":
            await self._ha_play_media(player.target, "url", await self.link_for(item))
        elif player.kind == "cast":
            await self._ha_play_media(player.target, "video", await self.hls_for(item))
        else:
            raise PlexUnavailable(f"lecteur « {player.kind} » inconnu de l'adaptateur")

        logger.info("Plex · %s → %s (%s)", item.label, player.room, player.kind)
        return {
            "ok": True,
            "action": "play",
            "title": item.label,
            "rating_key": item.rating_key,      # la vérification réelle (tv_verif) cherche CE titre dans les sessions Plex
            "show": item.show, "season": item.season, "episode": item.episode, "kind": player.kind,
            "room": player.room,
            "resumes_at": item.resumes_at if item.offset_ms else None,
        }

    async def _jouer_box(self, item: Item, player: Player) -> None:
        """Salon : l'appli Plex de la box, écran par écran (plex_android). Une demande d'épisode précis (`offset` remis à
        0 par `episode()`) part du début ; une reprise (« reprends Farscape ») reprend là où il en était."""
        from jarvis_core.modules.maison.cinema.plex_android import PlexAndroid, PlexAndroidEchec, adb_par_home_assistant

        pilote = PlexAndroid(adb_par_home_assistant(player.target), await self.server_name())
        depuis_debut = item.offset_ms == 0
        try:
            if item.kind == "episode" and item.show and item.season and item.episode:
                await pilote.lancer_episode(item.show, item.season, item.episode, depuis_debut=depuis_debut)
            else:
                annee = (await self.metadata(item.rating_key)).get("year")
                await pilote.lancer_film(item.title, int(annee) if annee else None, depuis_debut=depuis_debut)
        except PlexAndroidEchec as exc:
            raise PlexUnavailable(f"appli Plex de la box : {exc}") from exc

    async def hls_for(self, item: Item) -> str:
        """Le flux HLS du transcodeur — ce qu'un Chromecast sait lire.

        Le récepteur par défaut du Cast ne connaît ni Plex ni MKV, mais il lit du
        HLS. Le transcodeur « universal » en fabrique, et il honore au passage le
        marque-page : la lecture d'*Ad Astra* est repartie à 1:55 sans qu'on
        passe d'`offset`.

        Le jeton voyage dans cette URL — le récepteur ne sait pas envoyer
        d'en-tête. C'est le prix du Cast, et la raison de plus de préférer
        `appletv` : là-bas, le jeton reste chez Plex.
        """
        params = {
            "path": f"/library/metadata/{item.rating_key}",
            "mediaIndex": "0",
            "partIndex": "0",
            "session": f"jarvis-{item.rating_key}-{int(time.time())}",
            "X-Plex-Client-Identifier": os.environ.get("JARVIS_PLEX_CLIENT_ID") or "jarvis-os",
            "X-Plex-Token": self.token,
            **_TRANSCODE,
        }
        return f"{self.url}/video/:/transcode/universal/start.m3u8?{parse.urlencode(params)}"

    async def _ha_play_media(self, entity_id: str, content_type: str, content_id: str) -> None:
        """Remet un média à un lecteur, par Home Assistant.

        Ça ne passe pas par `HomeAssistantAdapter.call()` : sa table `SERVICES` ne
        connaît que des services sans corps (`turn_on`, `toggle`…), et l'élargir
        pour un cas média ouvrirait une porte que cette table existe pour fermer.

        Une réserve côté Apple TV, connue et non contournable depuis le réseau :
        la **première** remise d'un lien après un démarrage à froid de
        l'application fait afficher une confirmation par tvOS, qu'il faut
        accepter à la télécommande. Les suivantes passent seules.
        """
        url = (os.environ.get("JARVIS_HASS_URL") or "").strip().rstrip("/")
        if not url:
            from jarvis_core.gateway import hass_default_url

            url = hass_default_url()
        token = os.environ.get("JARVIS_HASS_TOKEN") or ""
        if not token:
            raise PlexUnavailable("JARVIS_HASS_TOKEN absente — les lecteurs passent par HA.")

        body = json.dumps({
            "entity_id": entity_id,
            "media_content_type": content_type,
            "media_content_id": content_id,
        }).encode("utf-8")

        def _post() -> None:
            req = request.Request(
                f"{url}/api/services/media_player/play_media",
                data=body,
                method="POST",
                headers={"Authorization": f"Bearer {token}",
                         "Content-Type": "application/json"},
            )
            with request.urlopen(req, timeout=self.timeout) as resp:
                resp.read()

        try:
            await asyncio.to_thread(_post)
        except error.HTTPError as exc:
            raise PlexUnavailable(f"HTTP {exc.code} en poussant le média vers {entity_id}") from exc
        except Exception as exc:  # noqa: BLE001
            raise PlexUnavailable(f"Home Assistant injoignable : {exc}") from exc

    async def execute(self, phrase: str, *, room: str | None = None) -> dict[str, Any]:
        """Chemin complet d'une demande vidéo — sans LLM.

        Rend un résultat structuré ; c'est le Core qui parle, jamais cet
        adaptateur — même règle que pour Home Assistant.
        """
        player = PLAYERS.get(room or _room_of(_fold(phrase)) or DEFAULT_ROOM)
        if player is None:
            raise PlexUnavailable(f"aucun lecteur connu pour « {room} »")

        if _wants_status(_fold(phrase)):
            return {"ok": True, "action": "read", "sessions": await self.sessions()}

        targets = await self.resolve(phrase)
        if not targets:
            return {"ok": False, "reason": "aucun titre ne correspond", "phrase": phrase}

        if len(targets) > 1:
            # Comme pour deux lampes : on ne choisit pas à la place de
            # l'utilisateur. Lancer le mauvais épisode marque le bon comme vu.
            raise PlexAmbiguous(
                "plusieurs titres correspondent : "
                + ", ".join(t.label for t in targets[:5])
            )

        return await self.play(targets[0], player)


def _room_of(folded: str) -> str | None:
    """La phrase nomme-t-elle une pièce ?"""
    for words, room in (
        (("salon", "sejour", "canape"), "salon"),
        (("chambre", "lit", "apple tv", "appletv"), "chambre"),
    ):
        if any(w in folded for w in words):
            return room
    return None


def _wants_status(folded: str) -> bool:
    """Question d'état plutôt qu'ordre de lecture ?"""
    return any(w in folded for w in (
        "qu est ce qui joue", "qu est-ce qui joue", "ca joue quoi",
        "en cours de lecture", "qu est ce que je regarde",
    ))
