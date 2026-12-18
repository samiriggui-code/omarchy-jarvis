"""L'écoute de Jarvis en UNE machine à états (2/11, portée de Cindy : listenMachine.ts, followupGate.ts, wakeGate.ts).

Avant, une vingtaine d'indicateurs croisés dans `agent.py` (`_capturing`, `_barge_pending`, `_coupure_finale`,
`_media_playing`, `_speaking_until`, `_followup_until`…) disaient ensemble ce que faisait l'écoute ; leurs combinaisons
oubliées faisaient les défauts 11, 17 et 21 de la passation. Ici, la PHASE dit tout :

  idle ──clic / geste / réveil──▶ listening ──phrase valide──▶ thinking ──voix──▶ speaking
   ▲  ◀── mot de sortie / délai / 2e clic ──┘                    │                  │ candidat Silero
   │                                     fin du tour sans voix ──┘     fin de voix ┘  ▼
   │                                                                 interrupting (voix en pause, vérif 0,5 s)
   └──── délai / mot de sortie / micro muet ──── followup ──voix confirmée──▶ listening
  call : appel WhatsApp — seul le mot de réveil est écouté (ni suite, ni coupure) ; on y revient après chaque tour.

`reduire(etat, evenement)` est PUR : aucune E/S, aucune horloge (l'heure arrive dans l'évènement), aucun fil. Il rend
le nouvel état et une liste d'`Effet` que l'agent exécute (micro, voix, cerveau, minuteries, journal). C'est ce qui
le rend testable sans micro (`_smoke_ecoute.py`).

Particularités de Jarvis Linux (par rapport à Cindy) :
  - un seul flux micro toujours ouvert : « ouvrir le micro » devient l'effet `ecouter` (le fil du micro lance une
    capture), et `listening` a une étape (`capture` : attente, en_cours, transcription) car Scribe est appelé par lot ;
  - la fenêtre de suite après une coupure est la phase `followup` (Cindy reste en `listening`) ;
  - pendant un brief, une coupure de parole reste PROVISOIRE (`interrupting`, `provisoire`) : la transcription dit si
    c'était une conversation de la pièce (la phrase reprend) ou une demande (comportement du 17/10 conservé).

Les règles de texte (mots de sortie, mots de pause, mot de réveil, écho) sont ici aussi, sans E/S.
"""
from __future__ import annotations

import math
import re
from collections import deque
from dataclasses import dataclass, replace
from typing import Any, Callable

from .gardes import says_name
from jarvis_core.socle.util.texte import plier
from jarvis_core.socle.util.env import lire_float as _env_float

PHASES = ("idle", "listening", "thinking", "speaking", "interrupting", "followup", "call")
VOIX = ("speaking", "interrupting")

DELAI_DIRECT_S = 10.0       # écoute demandée (clic, geste) : sans capture dans ce délai, retour au repos
QUEUE_VOIX_S = 0.6          # après sa voix, la queue d'écho est encore dans le micro
APPEL_MAX_S = 2 * 3600.0    # un appel se termine de lui-même au bout de ce délai (défaut 17)


GARDE_NOM_S = _env_float("JARVIS_NAME_DEAF_S", 1.5)   # sourd au réveil après une phrase où il dit son nom


# ── l'état ─────────────────────────────────────────────────────────────────────────────────────────────────────
@dataclass(frozen=True)
class Etat:
    phase: str = "idle"
    declencheur: str | None = None    # ce qui a ouvert l'écoute : ptt, geste, dictee, reveil, reveil_coupe,
    #                                   reveil_seul, suite, barge
    capture: str = ""                 # listening / interrupting : "attente", "en_cours", "transcription"
    debut: float | None = None       # ouverture de l'écoute en cours (durée du journal)
    echeance: float | None = None     # fin de la fenêtre de suite, ou de l'attente d'une capture
    message: str | None = None        # "micro_muet" : signalé une fois
    suite_bloquee: bool = False       # micro muet : pas de fenêtre de suite avant le prochain geste
    dit: str = ""                     # la phrase que Jarvis lit (speaking / interrupting)
    dit_nom: bool = False             # …et elle contient son nom : ni réveil ni coupure par « Jarvis »
    narration: bool = False           # la voix en cours est un commentaire pendant la réflexion
    fin_voix: float = -1e9            # fin de sa dernière phrase (queue d'écho)
    garde_nom_jusqu: float = 0.0      # pas de réveil avant (il vient de dire son nom)
    verif_reveil: bool = False        # première phrase après un réveil : elle doit contenir « Jarvis »
    provisoire: bool = False          # interrupting : coupure tenue, la transcription tranche (brief)
    appel_jusqu: float | None = None  # appel en cours jusqu'à cette heure (délai maximal)
    media: bool = False               # vidéo de l'interface en lecture : seul « Hey Jarvis » est écouté
    aec: bool = False                 # le micro lit une source « sans écho » (revérifié à chaque changement)


# ── les évènements ─────────────────────────────────────────────────────────────────────────────────────────────
@dataclass(frozen=True)
class Activer:              # clic sur l'orbe (« listen »), geste ✌️, dictée : écoute directe
    declencheur: str
    now: float


@dataclass(frozen=True)
class Annuler:              # clic « stop » / orbe pendant qu'il travaille : tout s'arrête
    now: float


@dataclass(frozen=True)
class Reveil:               # « Hey Jarvis » au-dessus du seuil (le fil du micro a déjà comparé le score)
    now: float
    pendant_voix: bool = False
    verifier: bool = True


@dataclass(frozen=True)
class VoixConfirmee:        # fenêtre de suite : Silero a confirmé une voix (PorteSuite)
    now: float


@dataclass(frozen=True)
class CaptureDebut:
    now: float


@dataclass(frozen=True)
class CaptureFin:
    now: float
    parle: bool
    annulee: bool = False


@dataclass(frozen=True)
class Entendu:              # la transcription
    texte: str
    now: float
    echo: bool = False      # l'agent a reconnu sa propre phrase (seulement après une coupure)
    brut: bool = False      # dialogue avec une autre IA : envoyé tel quel, sans règles de texte


@dataclass(frozen=True)
class Ecarte:               # l'agent écarte la capture (voix inconnue, ambiance du brief, dictée écrite…)
    now: float
    verdict: str
    car: int = 0


@dataclass(frozen=True)
class TourDebut:
    now: float


@dataclass(frozen=True)
class TourFin:
    now: float


@dataclass(frozen=True)
class VoixDebut:
    now: float
    texte: str = ""
    narration: bool = False


@dataclass(frozen=True)
class VoixFin:
    now: float
    narration: bool = False
    tour_en_cours: bool = False


@dataclass(frozen=True)
class OuvrirSuite:
    now: float
    duree_s: float


@dataclass(frozen=True)
class FermerSuite:
    now: float


@dataclass(frozen=True)
class Echeance:
    now: float


@dataclass(frozen=True)
class CoupureCandidat:
    now: float


@dataclass(frozen=True)
class CoupureReprise:
    now: float


@dataclass(frozen=True)
class CoupureConfirmee:
    now: float
    definitive: bool = True


@dataclass(frozen=True)
class MicroMuet:
    now: float


@dataclass(frozen=True)
class MicroVivant:
    now: float


@dataclass(frozen=True)
class Peripherique:         # source par défaut ou liste des micros changée : « sans écho » revérifié
    now: float
    aec: bool


@dataclass(frozen=True)
class Media:
    on: bool
    now: float = 0.0


@dataclass(frozen=True)
class AppelDebut:
    now: float
    max_s: float = APPEL_MAX_S


@dataclass(frozen=True)
class AppelFin:
    now: float
    delai: bool = False     # minuterie du délai maximal (périmée si l'appel a été prolongé ou fini)


# ── les effets ─────────────────────────────────────────────────────────────────────────────────────────────────
@dataclass(frozen=True)
class Effet:
    """Ce que l'agent doit faire. Noms :
    journal (declencheur, verdict, duree_ms, car, phase) · ecouter (lancer une capture) · annuler_capture ·
    raz_reveil (vider le tampon d'openWakeWord) · armer_echeance (at) · armer_appel (at) · arreter_voix ·
    pause_voix · reprendre_voix · noter_entendu · interrompre (le cerveau) · faire_taire (brief en pause) ·
    ouvrir_suite · reveille (l'interface montre le réveil) · envoyer (texte) · accuser_reveil (« Oui ? »)."""
    nom: str
    texte: str = ""
    at: float = 0.0
    verdict: str = ""
    declencheur: str = ""
    duree_ms: int = 0
    car: int = 0
    phase: str = ""


def _journal(e: Etat, now: float, verdict: str, car: int = 0, declencheur: str | None = None) -> Effet:
    return Effet("journal", verdict=verdict, declencheur=declencheur or e.declencheur or "?",
                 duree_ms=max(0, int(round((now - e.debut) * 1000))) if e.debut is not None else 0, car=car, phase=e.phase)


Resultat = tuple[Etat, list[Effet]]


def _fermer(e: Etat, now: float, phase: str, verdict: str, car: int = 0, extra: list[Effet] | None = None,
            **patch: Any) -> Resultat:
    """Ferme l'écoute en cours (listening / followup / interrupting), journalise et passe à `phase`."""
    j = _journal(e, now, verdict, car)
    e2 = replace(e, phase=phase, declencheur=None, capture="", echeance=None, verif_reveil=False, provisoire=False,
                 **patch)
    return e2, [j, *(extra or [])]


def _ouvrir(e: Etat, declencheur: str, now: float, avant: list[Effet], **patch: Any) -> Resultat:
    at = now + DELAI_DIRECT_S
    e2 = replace(e, phase="listening", declencheur=declencheur, capture="attente", debut=now, echeance=at,
                 verif_reveil=False, provisoire=False, **patch)
    return e2, [*avant, Effet("ecouter", declencheur=declencheur), Effet("armer_echeance", at=at)]


def _arreter(e: Etat, interrompre: bool = True) -> list[Effet]:
    """Couper ce qui se dit : ce qui a été entendu est noté, la voix et (sauf dictée) le cerveau s'arrêtent."""
    out = [Effet("noter_entendu"), Effet("arreter_voix")]
    return out + ([Effet("interrompre")] if interrompre else [])


def reduire(e: Etat, ev: Any) -> Resultat:
    """(état, évènement) → (nouvel état, effets). Au repos pendant un appel, la phase est `call`."""
    e2, effets = _coeur(e, ev)
    if e2.phase == "idle" and e2.appel_jusqu is not None:
        e2 = replace(e2, phase="call")
    return e2, effets


def _coeur(e: Etat, ev: Any) -> Resultat:  # noqa: C901 — un aiguillage par évènement, lisible d'un bloc
    rien: Resultat = (e, [])
    p = e.phase

    if isinstance(ev, Activer):
        geste = replace(e, suite_bloquee=False, message=None if e.message == "micro_muet" else e.message)
        dictee = ev.declencheur == "dictee"
        if p in ("idle", "call"):
            return _ouvrir(geste, ev.declencheur, ev.now, [])
        if p in VOIX:
            return _ouvrir(geste, ev.declencheur, ev.now, _arreter(e, interrompre=not dictee))
        if p == "thinking":
            return _ouvrir(geste, ev.declencheur, ev.now, [] if dictee else [Effet("interrompre")])
        if p == "followup":
            ferme, eff = _fermer(geste, ev.now, "idle", "annule")
            return _ouvrir(ferme, ev.declencheur, ev.now, eff)
        if p == "listening" and not dictee:
            # Deuxième clic pendant l'écoute : on annule, et AUCUNE nouvelle capture ne part (défaut 21).
            return _fermer(e, ev.now, "idle", "annule", extra=[Effet("annuler_capture")] if e.capture else [])
        return rien

    if isinstance(ev, Annuler):
        if p in ("listening", "interrupting", "followup"):
            extra = [Effet("annuler_capture")] if e.capture else []
            return _fermer(e, ev.now, "idle", "annule", extra=extra)
        if p in ("speaking", "thinking"):
            return replace(e, phase="idle", dit="", dit_nom=False, narration=False), []
        return rien

    if isinstance(ev, Reveil):
        if p == "listening":
            return rien
        voix = p in VOIX
        if ev.now < e.garde_nom_jusqu or (voix and e.dit_nom):
            # Garde du nom : il vient de dire « Jarvis » (ou le dit en ce moment). Refusé, et le détecteur est vidé.
            return e, [_journal(e, ev.now, "reveil_refuse_nom", declencheur="reveil"), Effet("raz_reveil")]
        if ev.pendant_voix:
            if not voix or e.media or e.appel_jusqu is not None:
                return rien
            e2, eff = _ouvrir(e, "reveil_coupe", ev.now,
                              [Effet("reveille"), *_arreter(e), _journal(e, ev.now, "reveil", declencheur="reveil_coupe")])
            return replace(e2, verif_reveil=ev.verifier, suite_bloquee=False), [*eff, Effet("raz_reveil")]
        if voix:
            return rien                          # sans micro sans écho, sa propre voix le réveillerait
        avant = [Effet("reveille"), _journal(e, ev.now, "reveil", declencheur="reveil")]
        base = e
        if p == "followup":
            base, ferme = _fermer(e, ev.now, "idle", "annule")
            avant = ferme + avant
        elif p == "thinking":
            avant.append(Effet("interrompre"))
        e2, eff = _ouvrir(base, "reveil", ev.now, avant)
        return replace(e2, verif_reveil=ev.verifier, suite_bloquee=False,
                       message=None if e.message == "micro_muet" else e.message), [*eff, Effet("raz_reveil")]

    if isinstance(ev, VoixConfirmee):
        if p != "followup" or e.media:
            return rien
        e2, eff = _ouvrir(e, "suite", ev.now, [])
        return replace(e2, echeance=None), [x for x in eff if x.nom != "armer_echeance"]

    if isinstance(ev, CaptureDebut):
        if p in ("listening", "interrupting") and e.capture == "attente":
            return replace(e, capture="en_cours", echeance=None), []
        return rien

    if isinstance(ev, CaptureFin):
        if e.capture != "en_cours":
            return rien
        if p == "interrupting":                  # coupure provisoire : rien de plus n'a été dit → la phrase reprend
            if ev.parle and not ev.annulee:
                return replace(e, capture="transcription"), []
            return (replace(e, phase="speaking", capture="", provisoire=False),
                    [_journal(e, ev.now, "reprise", declencheur="barge"), Effet("reprendre_voix")])
        if ev.annulee:
            return _fermer(e, ev.now, "idle", "annule")
        if not ev.parle:
            suite = [Effet("ouvrir_suite")] if e.declencheur == "barge" else []
            return _fermer(e, ev.now, "idle", "vide", extra=suite)
        return replace(e, capture="transcription"), []

    if isinstance(ev, Ecarte):
        if p == "interrupting":
            return (replace(e, phase="speaking", capture="", provisoire=False),
                    [_journal(e, ev.now, ev.verdict, ev.car, declencheur="barge"), Effet("reprendre_voix")])
        if p == "listening":
            suite = [Effet("ouvrir_suite")] if e.declencheur == "barge" else []
            return _fermer(e, ev.now, "idle", ev.verdict, ev.car, extra=suite)
        return rien

    if isinstance(ev, Entendu):
        if not (p == "listening" and e.capture == "transcription"):
            return rien                          # écoute déjà fermée (clic, délai) : une transcription en retard ne part pas
        return _entendu(e, ev)

    if isinstance(ev, TourDebut):
        if p in ("idle", "call"):
            return replace(e, phase="thinking"), []
        if p in ("followup", "listening"):
            extra = [Effet("annuler_capture")] if e.capture else []
            return _fermer(e, ev.now, "thinking", "annule", extra=extra)
        return rien

    if isinstance(ev, TourFin):
        return (replace(e, phase="idle"), []) if p == "thinking" else rien

    if isinstance(ev, VoixDebut):
        if p == "listening":
            return e, [Effet("arreter_voix")]   # on l'écoute : rien ne parle par-dessus
        if p == "interrupting":
            return rien
        dit = (ev.texte or "").strip()
        base = e
        if p == "followup":
            base = replace(e, declencheur=None, echeance=None)
        return replace(base, phase="speaking", dit=dit, dit_nom=says_name(dit), narration=ev.narration), []

    if isinstance(ev, VoixFin):
        garde = ev.now + GARDE_NOM_S if e.dit_nom else e.garde_nom_jusqu
        apres = replace(e, dit="", dit_nom=False, narration=False, fin_voix=ev.now, garde_nom_jusqu=garde)
        if p == "speaking":
            phase = "thinking" if (e.narration and ev.tour_en_cours) else "idle"
            return replace(apres, phase=phase), [Effet("raz_reveil")]
        if p == "interrupting":
            if e.capture:                        # la voix s'est arrêtée pendant la vérification : la coupure tient
                return replace(apres, phase="listening", declencheur="barge", provisoire=False), [Effet("raz_reveil")]
            return replace(apres, phase="idle", capture="", provisoire=False), [Effet("raz_reveil")]
        return apres, [Effet("raz_reveil")]

    if isinstance(ev, OuvrirSuite):
        if ev.duree_s <= 0 or e.suite_bloquee or e.appel_jusqu is not None or e.media:
            return rien
        at = ev.now + ev.duree_s
        if p in ("idle", "thinking"):
            return (replace(e, phase="followup", declencheur="suite", capture="", debut=ev.now, echeance=at),
                    [Effet("armer_echeance", at=at)])
        if p == "followup":
            return replace(e, echeance=max(e.echeance or 0.0, at)), [Effet("armer_echeance", at=at)]
        return rien

    if isinstance(ev, FermerSuite):
        return _fermer(e, ev.now, "idle", "annule") if p == "followup" else rien

    if isinstance(ev, Echeance):
        if e.echeance is None or ev.now < e.echeance - 1e-3:
            return rien                          # minuterie périmée (fenêtre prolongée ou déjà fermée)
        if p == "followup" or (p == "listening" and e.capture == "attente"):
            return _fermer(e, ev.now, "idle", "vide")
        return rien

    if isinstance(ev, CoupureCandidat):
        if p != "speaking":
            return rien
        return (replace(e, phase="interrupting", declencheur="barge", capture="", provisoire=False, debut=ev.now),
                [Effet("pause_voix")])

    if isinstance(ev, CoupureReprise):
        if p != "interrupting":
            return rien
        return (replace(e, phase="speaking", declencheur=None, capture="", provisoire=False),
                [_journal(e, ev.now, "reprise", declencheur="barge"), Effet("reprendre_voix")])

    if isinstance(ev, CoupureConfirmee):
        if p != "interrupting":
            return rien
        capture = e.capture or "attente"
        ecouter = [Effet("ecouter", declencheur="barge")] if capture == "attente" else []
        if ev.definitive:
            return (replace(e, phase="listening", declencheur="barge", capture=capture, provisoire=False, echeance=None),
                    [*_arreter(e), _journal(e, ev.now, "coupure", declencheur="barge"), *ecouter])
        return replace(e, capture=capture, provisoire=True), ecouter

    if isinstance(ev, MicroMuet):
        if e.message == "micro_muet":
            return rien                          # signalé UNE fois (défaut 5)
        muet = dict(message="micro_muet", suite_bloquee=True)
        if p == "interrupting":
            return (replace(e, phase="speaking", capture="", provisoire=False, **muet),
                    [_journal(e, ev.now, "micro_muet"), Effet("reprendre_voix")])
        if p in ("listening", "followup"):
            return _fermer(e, ev.now, "idle", "micro_muet", **muet)
        return replace(e, **muet), [_journal(e, ev.now, "micro_muet", declencheur="micro")]

    if isinstance(ev, MicroVivant):
        return (replace(e, message=None), []) if e.message == "micro_muet" else rien

    if isinstance(ev, Peripherique):
        return replace(e, aec=ev.aec, message=None if e.message == "micro_muet" else e.message), []

    if isinstance(ev, Media):
        e2 = replace(e, media=ev.on)
        if ev.on and p == "followup":
            return _fermer(e2, ev.now, "idle", "annule")
        return e2, []

    if isinstance(ev, AppelDebut):
        at = ev.now + max(1.0, min(ev.max_s, APPEL_MAX_S))
        e2 = replace(e, appel_jusqu=at)
        eff = [Effet("armer_appel", at=at)]
        if p == "followup":
            e2, ferme = _fermer(e2, ev.now, "idle", "annule")
            eff = ferme + eff
        return e2, eff

    if isinstance(ev, AppelFin):
        if e.appel_jusqu is None or (ev.delai and ev.now < e.appel_jusqu - 0.5):
            return rien
        e2 = replace(e, appel_jusqu=None)
        return (replace(e2, phase="idle") if p == "call" else e2), []

    return rien


def _entendu(e: Etat, ev: Entendu) -> Resultat:
    raw = (ev.texte or "").strip()
    barge = e.declencheur == "barge"
    if ev.brut:
        return _fermer(e, ev.now, "thinking", "envoye", len(raw), extra=[Effet("envoyer", texte=raw)])
    if not mots(raw):
        # Rien de dit (ou des balises de sons) : ni réveil à vérifier, ni demande.
        return _fermer(e, ev.now, "idle", "vide", extra=[Effet("ouvrir_suite")] if barge else [])
    if e.verif_reveil:
        # Double vérification : la première phrase après un réveil doit contenir « Jarvis » (le pré-tampon contient
        # le mot de réveil). Sinon le réveil est annulé SANS BRUIT et noté comme faux réveil (défauts 1 et 7).
        if not contient_nom(raw):
            return _fermer(e, ev.now, "idle", "faux_reveil", extra=[Effet("raz_reveil")])
        texte, eu = apres_reveil(raw), True
    else:
        texte, eu = retirer_reveil(raw)
    if eu and not texte:
        # Rien que « Hey Jarvis » : l'écoute reste ouverte (« Oui ? », puis une nouvelle capture).
        at = ev.now + DELAI_DIRECT_S
        return (replace(e, declencheur="reveil_seul", capture="attente", verif_reveil=False, echeance=at),
                [_journal(e, ev.now, "reveil_seul"), Effet("accuser_reveil"), Effet("armer_echeance", at=at)])
    genre = classer(texte)
    if genre == "bruit":
        return _fermer(e, ev.now, "idle", "vide", len(texte), extra=[Effet("ouvrir_suite")] if barge else [])
    if genre == "pause":
        # « Attends », « chut » : il se tait (sa voix est déjà coupée à l'entrée de l'écoute), le brief se met en
        # pause, AUCUN tour n'est envoyé. Jamais de l'écho : jugé avant.
        extra = [Effet("faire_taire")] + ([Effet("ouvrir_suite")] if barge else [])
        return _fermer(e, ev.now, "idle", "pause", len(texte), extra=extra)
    if ev.echo:
        return _fermer(e, ev.now, "idle", "echo", len(texte), extra=[Effet("ouvrir_suite")])
    if genre == "sortie":
        return _fermer(e, ev.now, "idle", "sortie", len(texte))
    return _fermer(e, ev.now, "thinking", "envoye", len(texte), extra=[Effet("envoyer", texte=texte)])


# ── aides pour le fil du micro (pures) ─────────────────────────────────────────────────────────────────────────
def parle(e: Etat, now: float) -> bool:
    """Sa voix est dans le micro : il parle, ou sa phrase vient de finir (queue d'écho)."""
    return e.phase in VOIX or now < e.fin_voix + QUEUE_VOIX_S


def ecoute_reveil(e: Etat, now: float) -> str:
    """Quel réveil écouter maintenant : "normal", "coupe" (« Jarvis » pendant sa voix, micro sans écho) ou ""."""
    if e.phase == "listening":
        return ""
    if e.phase in VOIX:
        return "coupe" if (e.aec and not e.media and e.appel_jusqu is None and not e.dit_nom) else ""
    if parle(e, now):
        return ""
    return "normal"


def coupure_armee(e: Etat) -> bool:
    """La coupure de parole (Silero) écoute-t-elle ? Jamais en appel, pendant une vidéo, ni micro muet."""
    return e.phase == "speaking" and not e.media and e.appel_jusqu is None and not e.suite_bloquee


def suite_active(e: Etat, now: float) -> bool:
    """La porte de la fenêtre de suite écoute-t-elle ?"""
    return e.phase == "followup" and not e.media and not parle(e, now)


def verdict_reveil(e: Etat, now: float, score: float, seuil: float, mode: str) -> str:
    """Le verdict d'un score de réveil, pour le journal (sans audio ni texte)."""
    if score < seuil:
        return "sous_seuil"
    if e.phase in VOIX and e.dit_nom:
        return "il dit son nom"
    if now < e.garde_nom_jusqu:
        return "vient de dire son nom"
    if not mode:
        return "il parle" if parle(e, now) else "écoute en cours"
    return "ok (coupé)" if mode == "coupe" else "ok"


class JournalScore:
    """Un score de réveil n'est noté qu'au-delà d'un plancher, une fois par `intervalle_s` au plus (calibrage par
    micro, sans audio ni texte)."""

    def __init__(self, plancher: float = 0.12, intervalle_s: float = 1.5) -> None:
        self.plancher, self.intervalle_s = plancher, intervalle_s
        self._t = -1e9

    def noter(self, score: float, now: float) -> bool:
        if score <= self.plancher or now - self._t < self.intervalle_s:
            return False
        self._t = now
        return True


class PorteSuite:
    """Porte de la fenêtre de suite (défaut 11 ; Cindy : followupGate.ts). La suite ne s'ouvre que sur une voix
    CONFIRMÉE par Silero pendant ~350 ms (5 blocs de 80 ms = 400 ms), jamais au volume seul ; le pré-tampon (≈ 1 s)
    part avec la capture pour ne pas perdre le début. Sans Silero (absent, ou en erreur), repli sur l'énergie."""

    def __init__(self, vad: Callable[[Any], float] | None, *, prob: float = 0.6, plancher: float = 140.0,
                 confirm_ms: float = 350.0, preroll_ms: float = 1000.0, block_s: float = 0.08) -> None:
        self.vad = vad
        self.prob, self.plancher = prob, plancher
        self.need = max(1, math.ceil(confirm_ms / (block_s * 1000.0)))
        self._pre: deque[Any] = deque(maxlen=max(1, math.ceil(preroll_ms / (block_s * 1000.0))))
        self._run = 0
        self.echec = False

    @property
    def mode(self) -> str:
        return "silero" if self.vad is not None else "energie"

    def reset(self) -> None:
        self._run = 0
        self._pre.clear()
        reset = getattr(self.vad, "reset", None)
        if reset is not None:
            try:
                reset()
            except Exception:  # noqa: BLE001
                pass

    def pousser(self, x: Any, rms: float, seuil_energie: float) -> bool:
        """Un bloc. True (une fois) = voix confirmée : la suite ouvre une capture avec `pretampon()`."""
        self._pre.append(x)
        voix = False
        if self.vad is not None:
            try:
                voix = float(self.vad(x)) >= self.prob and rms >= self.plancher
            except Exception:  # noqa: BLE001 — Silero tombé : énergie pour la suite
                self.vad, self.echec, self._run = None, True, 0
                voix = rms > seuil_energie
        else:
            voix = rms > seuil_energie
        self._run = self._run + 1 if voix else 0
        if self._run >= self.need:
            self._run = 0
            return True
        return False

    def pretampon(self) -> list[Any]:
        out = list(self._pre)
        self._pre.clear()
        return out


# ── règles de texte ────────────────────────────────────────────────────────────────────────────────────────────
# « Hey Jarvis » et ce que Scribe en fait en français (« Hé Jarvis », « Eh Jarvis », « Djarvis »…).
_NOM = r"(?:d?jarvi[sc]e?s?|jarviss?|jarvi|jervis|jarves)"
_PREFIXE = r"(?:(?:hey|hé|hè|he|hei|eh|et|ok|okay|dis|oui|salut|bonjour)[\s,.!-]+)?"
_REVEIL_DEBUT = re.compile(r"^\s*" + _PREFIXE + _NOM + r"\b[\s,.!?:;…-]*", re.I)
_REVEIL_PARTOUT = re.compile(r"\b" + _PREFIXE + _NOM + r"\b[\s,.!?:;…-]*", re.I)
_NOM_PARTOUT = re.compile(r"\b" + _NOM + r"\b", re.I)


def _majuscule(t: str) -> str:
    t = t.strip()
    return t[:1].upper() + t[1:] if t else ""


def retirer_reveil(texte: str) -> tuple[str, bool]:
    """Retire le mot de réveil du DÉBUT de la phrase. Rend (texte, il_y_était)."""
    m = _REVEIL_DEBUT.match(texte or "")
    if not m:
        return (texte or "").strip(), False
    return _majuscule(texte[m.end():]), True


def apres_reveil(texte: str) -> str:
    """Après un réveil, le pré-tampon peut contenir un bout de phrase d'avant : on garde ce qui suit « Jarvis »."""
    m = _REVEIL_PARTOUT.search(texte or "")
    return _majuscule(texte[m.end():]) if m else (texte or "").strip()


def contient_nom(texte: str) -> bool:
    return bool(_NOM_PARTOUT.search(texte or ""))


_SORTIE = [p.split() for p in (
    "merci", "merci jarvis", "merci beaucoup", "c est tout", "c est bon", "stop", "tais toi", "laisse tomber", "rien",
    "non merci", "ca ira", "fin")]
_PAUSE = [p.split() for p in (
    "attends", "attendez", "une seconde", "chut", "pause", "stop", "arrete", "arrete toi", "tais toi", "silence")]
_REMPLISSAGE = [p.split() for p in ("jarvis", "s il te plait", "s il vous plait", "stp")]
_BRUIT = {"euh", "heu", "hum", "hmm", "mmh", "mh", "ah", "oh", "bah", "ben", "hein"}
for _l in (_SORTIE, _PAUSE, _REMPLISSAGE):
    _l.sort(key=len, reverse=True)


def mots(texte: str) -> list[str]:
    t = plier(texte or "")
    t = re.sub(r"\([^)]*\)|\[[^\]]*\]|\*[^*]*\*", " ", t)      # balises de Scribe : (rires), [musique], *toux*
    return [w for w in re.split(r"[^\w]+|_", t) if w]


def _seulement(tokens: list[str], phrases: list[list[str]]) -> bool:
    i, vu = 0, False
    while i < len(tokens):
        rem = next((r for r in _REMPLISSAGE if tokens[i:i + len(r)] == r), None)
        if rem:
            i += len(rem)
            continue
        ph = next((ph for ph in phrases if tokens[i:i + len(ph)] == ph), None)
        if ph is None:
            return False
        i += len(ph)
        vu = True
    return vu


def classer(texte: str) -> str:
    """"pause" (uniquement des mots de pause ; prioritaire : « stop » est les deux), "sortie", "bruit" (vide, balises,
    hésitations) ou "parole"."""
    t = mots(texte)
    if not t or all(w in _BRUIT for w in t):
        return "bruit"
    if _seulement(t, _PAUSE):
        return "pause"
    return "sortie" if _seulement(t, _SORTIE) else "parole"


# ── « Ce qui a été entendu » au format de Cindy (heardContext.ts) : PRÉPARÉ, DÉSACTIVÉ ───────────────────────────
# Texte lu par le modèle : il faut l'accord de samir. Jarvis Linux a déjà, depuis le 17/10, sa propre consigne
# (agent._noter_coupure / _consigne_coupure), inchangée ici. Ce format-ci ne remplace rien tant que le drapeau est faux.
NOTE_ENTENDU_ACTIVE = False
_ENTENDU_MAX = 600


def note_entendu(entendu: str) -> str:
    e = (entendu or "").strip()[-_ENTENDU_MAX:]
    return (f"[Note : je t'ai coupé pendant ta réponse précédente ; je n'en ai entendu que : « {e} »]" if e
            else "[Note : je t'ai coupé dès le début de ta réponse précédente ; je n'en ai rien entendu]")


def avec_note_entendu(texte: str, entendu: str | None, actif: bool = NOTE_ENTENDU_ACTIVE) -> str:
    if not actif or entendu is None:
        return texte
    return f"{note_entendu(entendu)}\n\n{texte}"
