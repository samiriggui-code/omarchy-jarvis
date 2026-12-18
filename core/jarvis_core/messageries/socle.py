"""Le socle commun des bots de messagerie (Telegram, Discord ; repris de Cindy, `lizi-im` : BaseIM, connectionRetry).

Un canal de messagerie est une porte DISTANTE vers Jarvis, ouverte au seul propriétaire :

  - il ne répond qu'à l'identifiant réglé (chat id Telegram, user id Discord), en conversation privée ; tout autre
    expéditeur est ignoré sans réponse, compté (`etrangers`) et noté une fois par fenêtre sur le bus des évènements ;
  - rien n'est actif sans le jeton du bot (secret, trousseau) ET l'identifiant du propriétaire (réglage) ;
  - un message reçu est une demande du propriétaire, traitée comme une demande distante : `critique.signaler_distant`,
    puis le tour du téléphone (`DesktopAgent.tour_telephone`, branché par desktop_core) : même cerveau, même mémoire,
    réponse en texte sur le même canal, rien n'est dit ni affiché à la maison, aucune action critique ;
  - les accords : une demande ouverte pendant ce tour (owner_gate → `brain/accords.py`) est présentée avec deux
    boutons Oui / Non liés à CETTE demande ; le premier canal qui répond tranche ; décidée ailleurs (voix, WhatsApp,
    ntfy, l'autre bot), le message est mis à jour (« réglé, accordée de vive voix ») et ses boutons disparaissent.
    Une action critique n'a jamais de boutons. Comme dans Cindy (règle `im-permission-confirmation`) : la demande est
    inscrite comme présentée AVANT l'envoi de la carte ; tranchée pendant l'envoi, la carte est mise à jour dès
    qu'elle existe ; un clic tardif ne change rien et montre la décision ;
  - la connexion reprend seule après une coupure, avec une attente exponentielle bornée et un peu de hasard vers le bas
    (`Reprise`, comme `ConnectionBackoff`) ;
  - les longs messages sont découpés (`decouper`, blocs de code refermés et rouverts), chaque service a son
    échappement (HTML pour Telegram, Markdown et mentions pour Discord) ;
  - un message reçu deux fois (reprise de session, double livraison) n'est traité qu'une fois (`Dedoublonneur`) ;
  - le journal ne contient JAMAIS le texte échangé, ni l'identifiant du propriétaire ou d'un inconnu, ni le jeton :
    seulement le canal, le genre d'évènement, des longueurs et les identifiants des demandes d'accord.

Ce qui part vers Telegram ou Discord (des serveurs tiers) passe d'abord par `fil.nettoyer` (garde mémoire, jetons,
IP et MAC masqués) et le masquage du mode tournage (`privacy.scrub_text`).

Ce module est léger : ni le SDK de Claude, ni websockets (chargé par la passerelle Discord à sa connexion).
"""
from __future__ import annotations

import asyncio
import logging
import os
import random
import re
import time
from collections import OrderedDict
from dataclasses import asdict, dataclass
from typing import Any, Awaitable, Callable

logger = logging.getLogger("jarvis.messageries")

Tour = Callable[[str], Awaitable[str]]
MAX_MORCEAUX = 8                    # au-delà, la réponse est tronquée (un bot ne déverse pas un roman)
SUITE_COUPEE = "… (suite coupée : demande-moi la suite)"
_VERROU_TOUR: asyncio.Lock | None = None    # un tour distant à la fois, tous canaux confondus


# ── Reprise de connexion (connectionRetry.ts) ───────────────────────────────────────────────────────────────────────


class Reprise:
    """Attente avant de se reconnecter : base × 2^n, plafonnée, hasard vers le bas (le plafond reste un vrai plafond)."""

    def __init__(self, base: float = 1.0, maxi: float = 30.0, hasard_min: float = 0.8,
                 hasard: Callable[[], float] = random.random) -> None:
        self.base, self.maxi, self.hasard_min, self.hasard = base, maxi, hasard_min, hasard
        self.essai = 0

    def delai(self, minimum: float = 0.0) -> float:
        plafond = min(self.maxi, self.base * 2 ** self.essai)
        self.essai += 1
        return max(minimum, plafond * (self.hasard_min + self.hasard() * (1 - self.hasard_min)))

    def reset(self) -> None:
        self.essai = 0


# ── Découpage et dédoublonnage ──────────────────────────────────────────────────────────────────────────────────────


def decouper(texte: str, limite: int, *, max_morceaux: int = MAX_MORCEAUX) -> list[str]:
    """Coupe un long texte en morceaux d'au plus `limite` caractères : aux paragraphes, sinon aux lignes, sinon aux
    espaces, sinon net. Un bloc de code coupé est refermé puis rouvert (même langage) dans le morceau suivant."""
    texte = (texte or "").strip()
    if not texte:
        return []
    if limite < 40:
        raise ValueError("limite trop petite")
    budget = limite - 8                                 # place pour refermer un bloc de code (« \n``` »)
    morceaux: list[str] = []
    while len(texte) > limite:
        coupe = texte.rfind("\n\n", 0, budget)
        if coupe < budget // 2:
            coupe = texte.rfind("\n", 0, budget)
        if coupe < budget // 2:
            coupe = texte.rfind(" ", 0, budget)
        if coupe < budget // 2:
            coupe = budget
        morceau, reste = texte[:coupe].rstrip(), texte[coupe:].lstrip(" \n") if coupe < len(texte) else ""
        ouvertures = re.findall(r"```([\w+-]*)", morceau)
        if len(ouvertures) % 2 == 1:                    # un bloc de code reste ouvert : refermé ici, rouvert ensuite
            morceau += "\n```"
            reste = f"```{ouvertures[-1]}\n{reste}"
        morceaux.append(morceau)
        texte = reste
        if len(morceaux) >= max_morceaux:
            break
    if texte and len(morceaux) < max_morceaux:
        morceaux.append(texte)
    elif texte:
        dernier = morceaux[-1]
        morceaux[-1] = dernier[: max(0, limite - len(SUITE_COUPEE) - 2)].rstrip() + "\n" + SUITE_COUPEE
        if morceaux[-1].count("```") % 2 == 1:
            morceaux[-1] = morceaux[-1].replace("\n" + SUITE_COUPEE, "\n```\n" + SUITE_COUPEE)
    return morceaux


class Dedoublonneur:
    """Les derniers identifiants reçus (bornés) : `nouveau(cle)` est vrai la première fois seulement."""

    def __init__(self, taille: int = 500) -> None:
        self.taille = taille
        self._vus: OrderedDict[str, None] = OrderedDict()

    def nouveau(self, cle: str) -> bool:
        cle = str(cle)
        if cle in self._vus:
            return False
        self._vus[cle] = None
        while len(self._vus) > self.taille:
            self._vus.popitem(last=False)
        return True


def nettoyer_sortant(texte: str) -> str:
    """Ce qui part vers un serveur tiers : garde mémoire, jetons, IP et MAC masqués, masquage du mode tournage."""
    texte = str(texte or "")
    try:
        from ..brain.fil import nettoyer

        texte = nettoyer(texte, "messageries")
    except Exception:  # noqa: BLE001
        pass
    try:
        from jarvis_core.socle.securite.privacy import scrub_text

        texte = scrub_text(texte) or texte
    except Exception:  # noqa: BLE001
        pass
    return texte.strip()


def _vrai(env: str, defaut: bool) -> bool:
    brut = os.environ.get(env, "").strip().lower()
    if not brut:
        return defaut
    return brut not in ("0", "false", "no", "non", "off", "faux")


def accords_par_boutons() -> bool:
    return _vrai("JARVIS_MESSAGERIES_ACCORDS", True)


# ── Le canal ────────────────────────────────────────────────────────────────────────────────────────────────────────


@dataclass
class Etat:
    canal: str
    actif: bool = False             # jeton ET propriétaire posés, canal activé
    connecte: bool = False
    depuis: float = 0.0             # connecté depuis
    dernier_echange: float = 0.0    # dernier message du propriétaire ou de Jarvis
    recus: int = 0
    envoyes: int = 0
    etrangers: int = 0              # expéditeurs autres que le propriétaire, ignorés
    reprises: int = 0               # reconnexions après coupure
    doublons: int = 0
    erreur: str = ""                # dernière erreur, courte, sans contenu (« jeton refusé », « injoignable »)


@dataclass
class Carte:
    """Le message qui présente une demande d'accord sur ce canal."""
    demande: str
    ref: Any = None                 # référence du message chez le service (None : envoi pas encore fini)
    finale: bool = False            # déjà mise à jour avec la décision


class Canal:
    """Un bot de messagerie. Les sous-classes fournissent le transport : `_boucle()` (connexion, réception),
    `_envoyer(conv, texte, demande)` (texte déjà au format du service ; `demande` : boutons Oui / Non de cette demande),
    `_modifier(ref, texte)` (retire les boutons), `_ecrit(conv)`, et les formats `echapper` (texte brut) et `rendre`
    (réponse en Markdown léger)."""

    nom = "canal"                   # identifiant (canal de la file d'accords : telegram, discord)
    libelle = "Canal"
    env_actif = ""                  # JARVIS_TELEGRAM…
    env_jeton = ""                  # secret : JARVIS_TELEGRAM_TOKEN…
    env_proprietaire = ""           # JARVIS_TELEGRAM_PROPRIETAIRE…
    limite = 2000                   # taille d'un morceau de texte source
    attente_inactif_s = 20.0        # sans jeton ou sans propriétaire : on revérifie de temps en temps

    def __init__(self, tour: Tour | None = None) -> None:
        self.tour = tour
        self.etat = Etat(self.nom)
        self.reprise = Reprise()
        self.vus = Dedoublonneur()
        self.cartes: dict[str, Carte] = {}
        self._boucle_ev: asyncio.AbstractEventLoop | None = None
        self._tache: asyncio.Task | None = None
        self._abonne = False
        self._etrangers_signales = 0.0

    # ── configuration ──
    def jeton(self) -> str:
        return os.environ.get(self.env_jeton, "").strip()

    def proprietaire(self) -> str:
        return os.environ.get(self.env_proprietaire, "").strip()

    def configure(self) -> bool:
        return _vrai(self.env_actif, True) and bool(self.jeton()) and bool(self.proprietaire())

    def manque(self) -> str:
        if not _vrai(self.env_actif, True):
            return "désactivé dans les réglages"
        manques = [m for m, ok in (("le jeton du bot", self.jeton()), ("l'identifiant du propriétaire", self.proprietaire()))
                   if not ok]
        return ("il manque " + " et ".join(manques)) if manques else ""

    def est_proprietaire(self, ident: Any) -> bool:
        attendu = self.proprietaire()
        return bool(attendu) and str(ident or "").strip() == attendu

    # ── cycle de vie ──
    def demarrer(self) -> asyncio.Task:
        self._boucle_ev = asyncio.get_running_loop()
        if not self._abonne:
            from ..brain import accords

            accords.abonner(self.nom, self._sur_decision)
            self._abonne = True
        self._tache = asyncio.ensure_future(self._superviser())
        return self._tache

    async def arreter(self) -> None:
        if self._tache is not None:
            self._tache.cancel()
            try:
                await self._tache
            except (asyncio.CancelledError, Exception):  # noqa: BLE001
                pass
        if self._abonne:
            from ..brain import accords

            accords.desabonner(self.nom, self._sur_decision)
            self._abonne = False
        self.etat.connecte = False

    async def _superviser(self) -> None:
        """Tant que le Core tourne : attend d'être configuré, se connecte, reprend après chaque coupure."""
        while True:
            self.etat.actif = self.configure()
            if not self.etat.actif:
                self.etat.connecte = False
                await asyncio.sleep(self.attente_inactif_s)
                continue
            try:
                await self._boucle()
                attente = self.reprise.delai()
            except asyncio.CancelledError:
                raise
            except JetonRefuse:
                self.etat.erreur = "jeton refusé par le service"
                logger.warning("%s · jeton refusé : nouvel essai dans 5 minutes", self.nom)
                attente = 300.0
            except Exception as exc:  # noqa: BLE001 — une panne du service ne fait jamais tomber le Core
                self.etat.erreur = f"coupure ({type(exc).__name__})"
                attente = self.reprise.delai()
                logger.info("%s · coupure (%s) : reprise dans %.1f s", self.nom, type(exc).__name__, attente)
            self.etat.connecte = False
            self.etat.reprises += 1
            await asyncio.sleep(attente)

    def connecte(self) -> None:
        if not self.etat.connecte:
            logger.info("%s · connecté", self.nom)
        self.etat.connecte, self.etat.depuis, self.etat.erreur = True, time.time(), ""
        self.reprise.reset()

    # ── réception (appelé par le transport, après dédoublonnage et contrôle du propriétaire) ──
    def etranger(self, genre: str = "message") -> None:
        """Un expéditeur autre que le propriétaire : ignoré, sans réponse. Compté ; un évènement discret par fenêtre."""
        self.etat.etrangers += 1
        logger.info("%s · %s d'un expéditeur inconnu ignoré (%d en tout)", self.nom, genre, self.etat.etrangers)
        try:
            from ..brain import evenements

            evenements.publier("securite", "messagerie_inconnu",
                               f"Quelqu'un d'autre que toi a écrit au bot {self.libelle} de Jarvis : ignoré.",
                               priorite=1, cle=f"messagerie_inconnu|{self.nom}")
        except Exception:  # noqa: BLE001
            pass

    def doublon(self, cle: str) -> bool:
        if self.vus.nouveau(f"{self.nom}:{cle}"):
            return False
        self.etat.doublons += 1
        return True

    async def recevoir_texte(self, conv: Any, texte: str) -> None:
        """Un message du propriétaire : une demande distante. La réponse repart sur la même conversation."""
        texte = " ".join(str(texte or "").split())[:2000]
        self.etat.recus += 1
        self.etat.dernier_echange = time.time()
        logger.info("%s · message du propriétaire reçu · %d caractères", self.nom, len(texte))
        if not texte:
            await self.repondre(conv, "Je ne lis que le texte pour l'instant.")
            return
        self._raccourci_accord(texte)
        reponse, nouvelles = await self._tour(conv, texte)
        await self.repondre(conv, reponse)
        for d in nouvelles:
            await self.presenter(conv, d)

    def _raccourci_accord(self, texte: str) -> None:
        """« oui » ou « non » tapé sous une carte encore ouverte : tranche CETTE demande, sur ce canal (le tour qui suit
        reçoit la phrase comme toujours ; une action critique reste refusée par la file)."""
        from ..brain import accords
        from jarvis_core.socle.securite import owner_gate

        oui = owner_gate.is_agreement(texte)
        non = not oui and len(owner_gate._words(texte)) <= 4 and owner_gate.has_negation(texte)
        if not (oui or non):
            return
        ouvertes = [accords.trouver(i) for i, c in self.cartes.items() if not c.finale]
        ouvertes = [d for d in ouvertes if d is not None and d.ouverte()]
        if len(ouvertes) == 1:
            ok, _ = accords.trancher(ouvertes[0].id, oui, self.nom)
            logger.info("%s · « %s » tapé · %s %s", self.nom, "oui" if oui else "non", ouvertes[0].id,
                        "tranchée" if ok else "non tranchée")
            if ok:
                self._planifier(self._finaliser(ouvertes[0].id))

    async def _tour(self, conv: Any, texte: str) -> tuple[str, list[Any]]:
        """Le cerveau, en demande distante. Un seul tour distant à la fois ; « en train d'écrire » pendant qu'il pense.
        → (réponse, demandes d'accord ouvertes pendant ce tour, à présenter après la réponse)."""
        global _VERROU_TOUR
        if self.tour is None:
            return "Je démarre, réessaie dans un instant.", []
        if _VERROU_TOUR is None:
            _VERROU_TOUR = asyncio.Lock()
        from ..brain import accords
        from jarvis_core import canaux

        ecrit = asyncio.ensure_future(self._ecrit_en_boucle(conv))
        try:
            async with _VERROU_TOUR:
                debut = time.time()
                # Chaîne unique des canaux (étape 8c) : origine DISTANT et distance signalée à l'entrée, hors du
                # rattrapage d'erreur comme avant ; puis identité → cerveau.
                message = canaux.adaptateurs.messagerie(self.nom, self.libelle, texte)
                canaux.entrer(message)
                try:
                    reponse = (await canaux.recevoir(message, self.tour, entree=False)).texte
                except Exception as exc:  # noqa: BLE001
                    logger.warning("%s · tour en échec (%s)", self.nom, type(exc).__name__)
                    reponse = "Un souci de mon côté, réessaie dans un instant."
                nouvelles = [d for d in accords.en_attente() if d.cree >= debut - 0.5 and d.id not in self.cartes]
        finally:
            ecrit.cancel()
        return reponse, nouvelles

    async def _ecrit_en_boucle(self, conv: Any) -> None:
        try:
            while True:
                try:
                    await self._ecrit(conv)
                except Exception:  # noqa: BLE001
                    pass
                await asyncio.sleep(4.5)
        except asyncio.CancelledError:
            return

    # ── envoi ──
    async def repondre(self, conv: Any, texte: str) -> None:
        texte = nettoyer_sortant(texte) or "C'est fait."
        morceaux = decouper(texte, self.limite)
        for m in morceaux:
            await self._envoyer(conv, self.rendre(m), None)
            self.etat.envoyes += 1
        self.etat.dernier_echange = time.time()
        logger.info("%s · réponse envoyée · %d caractères en %d message(s)", self.nom, len(texte), len(morceaux))

    # ── accords ──
    def texte_carte(self, d: Any, *, ailleurs: bool = False) -> str:
        from ..brain import accords

        quoi = self.echapper(nettoyer_sortant(d.quoi) or d.kind)
        if d.ouverte():
            if d.critique:
                return (f"« {quoi} » est une action critique : elle ne s'accorde que devant Jarvis, de vive voix et face "
                        "à la caméra. Rien n'est fait d'ici.")
            if accords_par_boutons():
                return f"Accord demandé : {quoi}.\nRéponds avec les boutons, ou « oui » / « non »."
            return f"Accord demandé : {quoi}.\nRéponds « oui » ou « non »."
        return f"« {quoi} » : {'réglé, ' if ailleurs else ''}{self.echapper(accords.phrase_decision(d))}."

    async def presenter(self, conv: Any, d: Any) -> None:
        """Montre une demande d'accord. Inscrite comme présentée AVANT l'envoi : une décision prise pendant l'envoi
        est rattrapée dès que la carte existe."""
        from ..brain import accords

        boutons = (not d.critique) and accords_par_boutons()
        self.cartes[d.id] = carte = Carte(d.id)
        if boutons:
            accords.presenter(d.id, self.nom)
        try:
            carte.ref = await self._envoyer(conv, self.texte_carte(d), d.id if boutons else None)
        except Exception as exc:  # noqa: BLE001 — l'envoi raté ne change pas la décision, rien n'est renvoyé
            logger.info("%s · carte %s non envoyée (%s)", self.nom, d.id, type(exc).__name__)
            return
        self.etat.envoyes += 1
        logger.info("%s · accord %s présenté%s", self.nom, d.id, "" if boutons else " (sans boutons)")
        if not boutons:
            carte.finale = True
        if not d.ouverte():
            await self._finaliser(d.id, ailleurs=d.canal != self.nom)

    async def bouton(self, ident: str, oui: bool) -> tuple[str, bool]:
        """Le propriétaire a touché Oui ou Non. → (texte final de la carte, décision prise ici ?). Si la décision est
        prise, un tour « oui » / « non » suit (comme le bouton d'une notification), pour que le cerveau continue."""
        from ..brain import accords

        ok, explication = accords.trancher(ident, oui, self.nom)
        logger.info("%s · bouton « %s » · %s · %s", self.nom, "oui" if oui else "non", ident,
                    "tranchée" if ok else "sans effet")
        self.etat.dernier_echange = time.time()
        d = accords.trouver(ident)
        carte = self.cartes.get(ident)
        if d is None:
            if carte is not None:
                carte.finale = True
            return self.echapper(explication[:1].upper() + explication[1:] + "."), False
        if d.ouverte():                           # critique : la demande reste ouverte, la carte le dit
            return self.echapper(explication), False
        if carte is not None:
            carte.finale = True
        return self.texte_carte(d, ailleurs=d.canal != self.nom), ok

    async def suite_bouton(self, conv: Any, oui: bool) -> None:
        reponse, nouvelles = await self._tour(conv, "oui" if oui else "non")
        await self.repondre(conv, reponse)
        for d in nouvelles:
            await self.presenter(conv, d)

    def _sur_decision(self, d: Any) -> None:
        """Abonné de la file : une demande montrée ici a été tranchée sur un AUTRE canal. Peut venir de n'importe
        quel fil : la mise à jour est planifiée dans la boucle du bot."""
        if d.id not in self.cartes:
            return
        self._planifier(self._finaliser(d.id, ailleurs=True))

    def _planifier(self, coro: Awaitable[Any]) -> None:
        boucle = self._boucle_ev
        if boucle is None or boucle.is_closed():
            coro.close()  # type: ignore[union-attr]
            return
        try:
            if asyncio.get_running_loop() is boucle:
                asyncio.ensure_future(coro)
                return
        except RuntimeError:
            pass
        asyncio.run_coroutine_threadsafe(coro, boucle)  # type: ignore[arg-type]

    async def _finaliser(self, ident: str, *, ailleurs: bool = False) -> None:
        from ..brain import accords

        carte, d = self.cartes.get(ident), accords.trouver(ident)
        if carte is None or carte.finale or carte.ref is None or d is None or d.ouverte():
            return
        carte.finale = True
        try:
            await self._modifier(carte.ref, self.texte_carte(d, ailleurs=ailleurs))
            logger.info("%s · carte %s mise à jour (%s)", self.nom, ident, d.etat)
        except Exception as exc:  # noqa: BLE001
            logger.info("%s · carte %s non mise à jour (%s)", self.nom, ident, type(exc).__name__)

    async def balayer(self) -> None:
        """Les cartes dont la demande a expiré ou a été annulée sans abonné prévenu : mises à jour."""
        from ..brain import accords

        for ident, carte in list(self.cartes.items()):
            d = accords.trouver(ident)
            if d is None:
                self.cartes.pop(ident, None)
            elif not carte.finale and not d.ouverte():
                await self._finaliser(ident, ailleurs=d.canal != self.nom)
        if len(self.cartes) > 100:
            for ident in [i for i, c in self.cartes.items() if c.finale][: len(self.cartes) - 100]:
                self.cartes.pop(ident, None)

    # ── à fournir par le transport ──
    def echapper(self, texte: str) -> str:
        """Un texte brut (une demande, une décision) rendu inerte dans le format du service."""
        return texte

    def rendre(self, texte: str) -> str:
        """Un morceau de réponse de Jarvis (Markdown léger) dans le format du service."""
        return texte

    async def _boucle(self) -> None:
        raise NotImplementedError

    async def _envoyer(self, conv: Any, texte: str, demande: str | None) -> Any:
        raise NotImplementedError

    async def _modifier(self, ref: Any, texte: str) -> None:
        raise NotImplementedError

    async def _ecrit(self, conv: Any) -> None:
        return None

    def resume(self) -> dict[str, Any]:
        e = asdict(self.etat)
        e["actif"] = self.configure()
        e["manque"] = self.manque()
        return e


class JetonRefuse(Exception):
    """Le service refuse le jeton du bot (401, fermeture 4004) : inutile de réessayer vite."""


def boutons_de(demande: str) -> tuple[str, str]:
    """Les identifiants des deux boutons d'une carte (≤ 64 octets pour Telegram)."""
    return f"acc:{demande}:o", f"acc:{demande}:n"


def lire_bouton(donnee: str) -> tuple[str, bool] | None:
    """« acc:<id>:o » → (id, oui). Toute autre donnée : None."""
    m = re.fullmatch(r"acc:(acc-\d{1,8}-[0-9a-f]{1,8}):([on])", str(donnee or ""))
    return (m.group(1), m.group(2) == "o") if m else None


__all__ = ["Canal", "Carte", "Etat", "Reprise", "Dedoublonneur", "JetonRefuse", "decouper", "nettoyer_sortant",
           "boutons_de", "lire_bouton", "accords_par_boutons"]
