"""Parler dès la première phrase (4/11, repris de Cindy) : la réponse se dit PHRASE PAR PHRASE pendant qu'elle s'écrit.

Avant, la voix attendait la fin du tour du cerveau : toute la génération du texte s'ajoutait à l'attente. Ici, le
cerveau (socle/moteur/agent_sdk.py) livre son texte au fil de l'eau ; chaque phrase complète part à la synthèse.

  - `Decoupeur` : le texte qui arrive par morceaux → des phrases complètes (fin de phrase, fin de ligne, ou 500
    caractères au plus), sans le code entre ```, sans le bloc « Sources : » de la recherche web, nettoyées pour l'oral
    (même nettoyage que la réponse entière) ;
  - `ParoleAnticipee` : les phrases d'un tour, dites dans l'ordre par `dire` (une à la fois), en gardant TOUJOURS la
    dernière en réserve. La fin de la réponse passe donc par le chemin habituel (fin de voix, suite de la
    conversation, orbe) : `reste(texte_final)` rend ce qui n'a pas encore été dit.

Le bureau (desktop/agent.py) n'active la parole anticipée que pour la sortie du PC, sans persona, en français ; la
tablette, le Pi, le téléphone et les personnages gardent le chemin habituel. Réglage : voix.phrase_par_phrase.
"""
from __future__ import annotations

import asyncio
import logging
import re
import unicodedata
from contextvars import ContextVar
from typing import Any, Awaitable, Callable

logger = logging.getLogger("jarvis.voice.phrases")

MAX_PHRASE = 500
_FIN = re.compile(r"(?<=[.!?…])[»\")\]]*\s+|\n+")
_SOURCES = re.compile(r"(?:\n|(?<=[.!?…])\s+)\s*\**\s*sources?\s*\**\s*:", re.I)   # en début de ligne ou de phrase


def _nettoyer(t: str) -> str:
    from jarvis_core.socle.moteur.agent_sdk import _strip_for_speech

    return _strip_for_speech(t)


def _plier(t: str) -> str:
    t = unicodedata.normalize("NFKD", t.lower())
    return "".join(ch for ch in t if ch.isalnum())


class Decoupeur:
    """Le texte d'UN bloc de réponse, reçu par morceaux, rendu en phrases complètes."""

    def __init__(self) -> None:
        self.tampon = ""
        self.dans_code = False
        self.fini = False                       # « Sources : » vu : plus rien ne se dit de ce bloc

    def ajouter(self, morceau: str) -> list[str]:
        if self.fini:
            return []
        self.tampon += morceau
        return self._phrases(final=False)

    def fin(self) -> list[str]:
        return self._phrases(final=True)

    def _phrases(self, *, final: bool) -> list[str]:
        sortie: list[str] = []
        if self.fini:
            return []
        if (m := _SOURCES.search(self.tampon)) is not None:      # la suite n'est jamais dite : le reste se vide
            self.tampon, final, coupe = self.tampon[:m.start()], True, True
        else:
            coupe = False
        while True:
            if "```" in self.tampon:
                avant, _, apres = self.tampon.partition("```")
                if self.dans_code:                     # fin du code : on reprend après lui
                    self.dans_code, self.tampon = False, apres
                    continue
                sortie += self._decouper(avant, final=True)
                self.dans_code, self.tampon = True, apres
                continue
            if self.dans_code:
                if final:
                    self.tampon = ""
                break
            sortie += self._decouper(self.tampon, final=final, garder=True)
            break
        self.fini = coupe
        return [p for p in (_nettoyer(x) for x in sortie) if p]

    def _decouper(self, texte: str, *, final: bool, garder: bool = False) -> list[str]:
        """Les phrases complètes de `texte` ; le morceau inachevé reste au tampon (garder) ou sort (final)."""
        phrases, debut = [], 0
        for m in _FIN.finditer(texte):
            phrases.append(texte[debut:m.end()])
            debut = m.end()
        queue = texte[debut:]
        while len(queue) > MAX_PHRASE:                 # une phrase sans fin : coupée à une virgule ou un espace
            coupe = max(queue.rfind(", ", 0, MAX_PHRASE), queue.rfind(" ", 0, MAX_PHRASE))
            coupe = coupe + 1 if coupe > 0 else MAX_PHRASE
            phrases.append(queue[:coupe])
            queue = queue[coupe:]
        if final or not garder:
            if queue.strip():
                phrases.append(queue)
            queue = ""
        if garder:
            self.tampon = queue
        return [p for p in phrases if p.strip()]


class ParoleAnticipee:
    """Les phrases d'un tour, dites dans l'ordre pendant que le cerveau écrit ; la dernière reste en réserve."""

    def __init__(self, dire: Callable[[str], Awaitable[Any]]) -> None:
        self._dire = dire
        self._blocs: dict[Any, Decoupeur] = {}
        self._reserve: tuple[Any, str] | None = None   # (bloc, phrase) : la dernière, jamais dite d'avance
        self._file: asyncio.Queue[tuple[Any, str] | None] = asyncio.Queue()
        self.dites: list[tuple[Any, str]] = []         # ce qui a VRAIMENT été envoyé à la voix
        self.dernier_bloc: Any = None
        self.arretee = False
        self._tache: asyncio.Task | None = None

    @property
    def a_parle(self) -> bool:
        return bool(self.dites)

    # ── ce que le cerveau livre ──
    def texte(self, bloc: Any, morceau: str) -> None:
        if self.arretee:
            return
        self.dernier_bloc = bloc
        for p in self._blocs.setdefault(bloc, Decoupeur()).ajouter(morceau):
            self._pousser(bloc, p)

    def fin_bloc(self, bloc: Any) -> None:
        d = self._blocs.get(bloc)
        if d is None or self.arretee:
            return
        for p in d.fin():
            self._pousser(bloc, p)

    def _pousser(self, bloc: Any, phrase: str) -> None:
        if self._reserve is not None:                  # la précédente peut partir : il en existe une après elle
            self._file.put_nowait(self._reserve)
            if self._tache is None:
                self._tache = asyncio.ensure_future(self._lire())
        self._reserve = (bloc, phrase)

    async def _lire(self) -> None:
        while (item := await self._file.get()) is not None:
            if self.arretee:
                continue
            self.dites.append(item)
            try:
                await self._dire(item[1])
            except Exception:  # noqa: BLE001 — une phrase ratée ne casse pas le tour
                logger.debug("parole anticipée : phrase non dite", exc_info=True)

    # ── la fin du tour ──
    def arreter(self) -> None:
        """Coupure (on lui parle, tour annulé) : plus rien ne se dit d'avance."""
        self.arretee = True
        while not self._file.empty():
            self._file.get_nowait()

    async def terminer(self, texte_final: str) -> str:
        """Attend que les phrases parties soient dites, puis rend CE QUI RESTE à dire du texte final (la réserve et
        la suite). Si le texte final ne commence pas par ce qui a été dit de son bloc, il est rendu entier."""
        self._file.put_nowait(None)
        if self._tache is not None:
            await self._tache
        if self.arretee and self.a_parle:
            return ""                                  # on l'a coupé : la fin de la réponse ne se dit pas non plus
        dites = [p for b, p in self.dites if b == self.dernier_bloc]
        if not dites:
            return texte_final
        final, dit = _plier(texte_final), _plier("".join(dites))
        if not final.startswith(dit):
            logger.info("parole anticipée : le texte final ne suit pas ce qui a été dit, il est dit entier")
            return texte_final
        # la même longueur de texte « plié », retrouvée dans le texte d'origine
        compte, i = 0, len(texte_final)
        for j, ch in enumerate(texte_final):
            if compte >= len(dit):
                i = j
                break
            compte += len(_plier(ch))
        return texte_final[i:].lstrip(" ,;:.!?…»\")]\n")       # la ponctuation de la dernière phrase dite


# La parole anticipée du tour en cours (posée par desktop/agent.py, lue par socle/moteur/agent_sdk.py et ws/handlers/chat.py).
courante: ParoleAnticipee | None = None
# Deux tours peuvent se croiser (une phrase dite pendant que le brief se prépare) : chacun garde SA parole, le texte de l'un n'est jamais
# dit au milieu de l'autre (22/12). False : ce tour n'a rien déclaré, on lit `courante`.
_du_tour: ContextVar[ParoleAnticipee | None | bool] = ContextVar("parole_du_tour", default=False)


def poser(p: ParoleAnticipee | None) -> None:
    """La parole de CE tour ; None : ce tour ne dit rien d'avance."""
    global courante
    _du_tour.set(p)
    if p is not None:
        courante = p


def retirer(p: ParoleAnticipee | None) -> None:
    global courante
    if p is not None and courante is p:
        courante = None


def du_tour() -> ParoleAnticipee | None:
    v = _du_tour.get()
    return courante if isinstance(v, bool) else v
