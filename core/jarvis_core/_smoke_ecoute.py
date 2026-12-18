"""Smoke test — l'écoute en machine à états (boucle/ecoute.py) et la coupure de parole (boucle/coupure.py).

Cas portés des tests de Cindy (listenMachine.test.ts, jarvisListen.test.ts) et un cas par défaut de la passation du
2/11 (§3 : 1, 5, 7, 10, 11, 17, 20, 21). Ni micro, ni Silero, ni son : des évènements, des blocs numpy synthétiques
et de faux détecteurs. L'agent est essayé à part (`agent_cases`), sans fil du micro.

    cd core && .venv/bin/python -m jarvis_core._smoke_ecoute
"""
from __future__ import annotations

import asyncio
import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

_TMP = tempfile.mkdtemp(prefix="jarvis-ecoute-")
os.environ["JARVIS_VOIX_LOG"] = "1"
os.environ["JARVIS_VOIX_LOG_PATH"] = str(Path(_TMP) / "voix.jsonl")

import numpy as np  # noqa: E402

from jarvis_core.boucle import ecoute as E  # noqa: E402
from jarvis_core.boucle import journal_voix as voixlog  # noqa: E402
from jarvis_core.boucle.coupure import BargeDetector, VerifCoupure, plan_parole  # noqa: E402

FAILS: list[str] = []
PHRASE = "Il fera beau demain à Paris avec vingt degrés."


def check(nom: str, ok: bool, detail: str = "") -> None:
    print(f"  {'OK ' if ok else 'ÉCHEC'} {nom}{' · ' + detail if detail and not ok else ''}")
    if not ok:
        FAILS.append(nom)


def run(evs: list, depuis: E.Etat = E.Etat()) -> tuple[E.Etat, list[E.Effet]]:
    e, tout = depuis, []
    for ev in evs:
        e, eff = E.reduire(e, ev)
        tout.extend(eff)
    return e, tout


def noms(eff: list[E.Effet]) -> list[str]:
    return [x.nom for x in eff if x.nom != "journal"]


def verdicts(eff: list[E.Effet]) -> list[str]:
    return [x.verdict for x in eff if x.nom == "journal"]


def envoye(eff: list[E.Effet]) -> list[str]:
    return [x.texte for x in eff if x.nom == "envoyer"]


def entendu(e: E.Etat, texte: str, now: float = 2.0, **kw) -> tuple[E.Etat, list[E.Effet]]:
    """Une capture qui a entendu quelque chose, puis sa transcription."""
    return run([E.CaptureDebut(now - 1), E.CaptureFin(now - 0.1, parle=True), E.Entendu(texte, now, **kw)], e)


def parlant(texte: str = PHRASE) -> E.Etat:
    return run([E.TourDebut(0), E.VoixDebut(0.1, texte)])[0]


# ── règles de texte ────────────────────────────────────────────────────────────────────────────────────────────
def texte_cases() -> None:
    print("règles de texte (Cindy : classifyHeard, stripWakeWord)")
    attendus = [("Merci Jarvis.", "sortie"), ("merci, c'est tout", "sortie"), ("Non merci !", "sortie"),
                ("Ça ira", "sortie"), ("Tais-toi", "pause"), ("stop jarvis", "pause"), ("Attends, une seconde", "pause"),
                ("chut !", "pause"), ("Arrête-toi", "pause"), ("attends s'il te plaît", "pause"),
                ("Merci de m'avoir rappelé le rendez-vous", "parole"), ("Rien de neuf sur le serveur ?", "parole"),
                ("Allume la lumière du salon", "parole"), ("attends, parle-moi de la météo", "parole"),
                ("(rires) [musique]", "bruit"), ("euh... hum", "bruit"), ("  ", "bruit")]
    faux = [(t, E.classer(t), g) for t, g in attendus if E.classer(t) != g]
    check("mots de sortie, de pause, bruit et parole", not faux, str(faux))
    cas = [("Hey Jarvis, quelle heure est-il ?", ("Quelle heure est-il ?", True)),
           ("Hé Jarvis. Allume le salon", ("Allume le salon", True)), ("Jarvis", ("", True)),
           ("Djarvis, la météo", ("La météo", True)), ("Quelle heure est-il ?", ("Quelle heure est-il ?", False)),
           ("Je parlais de Jarvis hier", ("Je parlais de Jarvis hier", False))]
    faux = [(t, E.retirer_reveil(t), a) for t, a in cas if E.retirer_reveil(t) != a]
    check("mot de réveil retiré du début de la phrase (seulement du début)", not faux, str(faux))
    check("après un réveil : ce qui précède « Jarvis » dans le pré-tampon est jeté",
          E.apres_reveil("tu vois bien. Hey Jarvis, allume la lumière") == "Allume la lumière")
    check("variantes du nom reconnues, phrase sans nom refusée",
          all(E.contient_nom(t) for t in ("Hé Jarvis", "djarvis la météo", "OK Jarvi"))
          and not E.contient_nom("et puis il est parti"))
    check("« ce qui a été entendu » au format de Cindy : PRÉPARÉ, DÉSACTIVÉ (texte lu par le modèle)",
          not E.NOTE_ENTENDU_ACTIVE and E.avec_note_entendu("Et après ?", "Il fera beau") == "Et après ?"
          and E.avec_note_entendu("Et après ?", "Il fera beau", actif=True).startswith("[Note : je t'ai coupé"))


# ── la machine ─────────────────────────────────────────────────────────────────────────────────────────────────
def machine_cases() -> None:
    print("machine à états (Cindy : reduceListen)")
    e, eff = run([E.Activer("ptt", 0)])
    check("clic → écoute directe, une capture demandée", e.phase == "listening" and e.capture == "attente"
          and noms(eff) == ["ecouter", "armer_echeance"], str(eff))
    e, eff = entendu(e, "Allume la lumière", 2.0)
    check("une phrase est envoyée, l'écoute se ferme en réflexion",
          e.phase == "thinking" and envoye(eff) == ["Allume la lumière"]
          and [x for x in eff if x.nom == "journal"][-1].car == 17, str(eff))
    e, eff = entendu(run([E.Activer("ptt", 0)])[0], "Merci beaucoup")
    check("mot de sortie : fermé sans envoi", e.phase == "idle" and not envoye(eff) and verdicts(eff) == ["sortie"])
    e, eff = entendu(run([E.Activer("ptt", 0)])[0], "(toux)")
    check("bruit : rien n'est envoyé, retour au repos", e.phase == "idle" and not envoye(eff) and verdicts(eff) == ["vide"])
    e, eff = entendu(run([E.Activer("ptt", 0)])[0], "Chut")
    check("mot de pause : il se tait, aucun tour", e.phase == "idle" and not envoye(eff) and "faire_taire" in noms(eff)
          and verdicts(eff) == ["pause"])

    # Clic pendant qu'il parle : sa voix s'arrête, il écoute ; un 2e clic annule ; la fin de sa voix ne rouvre rien.
    e, eff = run([E.Activer("ptt", 1)], parlant())
    check("clic pendant sa voix : ce qui a été entendu est noté, voix et cerveau coupés, écoute",
          e.phase == "listening" and noms(eff)[:3] == ["noter_entendu", "arreter_voix", "interrompre"], str(eff))
    e2, eff = run([E.VoixFin(1.1), E.Activer("ptt", 1.2)], e)
    check("défaut 21 : 2e clic → annulé, AUCUNE nouvelle capture", e2.phase == "idle" and "ecouter" not in noms(eff)
          and verdicts(eff) == ["annule"], str(eff))
    e3, eff = run([E.CaptureDebut(2), E.Activer("ptt", 3)], run([E.Activer("ptt", 0)])[0])
    check("défaut 21 : clic pendant une capture → la capture s'arrête, rien ne repart",
          e3.phase == "idle" and noms(eff) == ["annuler_capture"], str(eff))
    e4, eff = run([E.Entendu("Allume", 4)], e3)
    check("défaut 21 : une transcription arrivée après l'annulation n'est pas envoyée", e4.phase == "idle" and not eff)
    e5, eff = run([E.Echeance(E.DELAI_DIRECT_S + 1)], run([E.Activer("ptt", 0)])[0])
    check("aucune capture dans le délai (micro absent) : retour au repos", e5.phase == "idle" and verdicts(eff) == ["vide"])

    # Fenêtre de suite
    e, eff = run([E.TourDebut(0), E.VoixDebut(1, PHRASE), E.VoixFin(5), E.OuvrirSuite(5, 20)])
    check("après la réponse, la fenêtre de suite s'ouvre", e.phase == "followup" and e.echeance == 25
          and noms(eff)[-1] == "armer_echeance", str(e))
    e2, eff = run([E.Echeance(25)], e)
    check("…et se ferme à son échéance", e2.phase == "idle" and verdicts(eff) == ["vide"])
    e2, eff = run([E.OuvrirSuite(10, 20), E.Echeance(25)], e)
    check("une minuterie périmée (fenêtre prolongée) ne ferme rien", e2.phase == "followup" and not verdicts(eff))
    e2, eff = run([E.VoixConfirmee(6)], e)
    check("voix confirmée dans la suite → capture avec pré-tampon", e2.phase == "listening" and e2.declencheur == "suite"
          and noms(eff) == ["ecouter"], str(eff))
    e2, _ = run([E.VoixConfirmee(6)], run([E.Media(True)], e)[0])
    check("vidéo en lecture : la suite est fermée, rien ne la rouvre", e2.phase == "idle")
    e2, eff = run([E.TourDebut(6)], e)
    check("une demande d'ailleurs (clavier) pendant la suite : la suite s'efface", e2.phase == "thinking"
          and verdicts(eff) == ["annule"])
    e2, _ = run([E.TourDebut(0), E.TourFin(1)])
    check("fin d'un tour sans voix : repos", e2.phase == "idle")

    # Défaut 5 : micro muet
    e, eff = run([E.TourDebut(0), E.VoixDebut(0.5), E.VoixFin(1), E.OuvrirSuite(1, 20), E.MicroMuet(3),
                  E.MicroMuet(7), E.MicroMuet(11), E.TourDebut(12), E.VoixDebut(12.5), E.VoixFin(13),
                  E.OuvrirSuite(13, 20)])
    check("défaut 5 : micro muet signalé UNE fois", verdicts(eff) == ["micro_muet"], str(verdicts(eff)))
    check("défaut 5 : la suite reste bloquée, aucune réouverture", e.phase == "idle" and e.suite_bloquee)
    e2, eff = run([E.MicroVivant(14), E.OuvrirSuite(15, 20)], e)
    check("défaut 5 : le signal revient, la suite attend toujours un geste", e2.phase == "idle" and e2.suite_bloquee)
    e3, _ = run([E.Activer("geste", 16)], e2)
    check("défaut 5 : le prochain geste débloque", e3.phase == "listening" and not e3.suite_bloquee and e3.message is None)
    e4, eff = run([E.Peripherique(17, aec=True), E.MicroMuet(18)], e)
    check("défaut 5 : après un changement de périphérique, un nouveau silence est de nouveau signalé (une fois)",
          verdicts(eff) == ["micro_muet"])
    e, eff = run([E.CoupureCandidat(1), E.MicroMuet(1.2)], parlant())
    check("micro muet pendant la vérification d'une coupure : la voix reprend", e.phase == "speaking"
          and "reprendre_voix" in noms(eff))

    # Défaut 20 : « sans écho » suivi à chaque changement
    e, _ = run([E.Peripherique(0, aec=True)])
    check("défaut 20 : micro sans écho → « Jarvis » coupe sa voix", E.ecoute_reveil(run([E.VoixDebut(1)], e)[0], 1) == "coupe")
    e, _ = run([E.Peripherique(2, aec=False)], e)
    check("défaut 20 : changement à chaud vers une source normale → plus de coupure par le nom",
          E.ecoute_reveil(run([E.VoixDebut(3)], e)[0], 3) == "")


def reveil_cases() -> None:
    print("mot de réveil (défauts 1 et 7)")
    e, eff = run([E.Reveil(1)])
    check("réveil au repos → écoute, double vérification armée", e.phase == "listening" and e.verif_reveil
          and e.declencheur == "reveil" and "reveille" in noms(eff) and "raz_reveil" in noms(eff))
    e2, eff = entendu(e, "Hey Jarvis, quelle heure est-il ?")
    check("la demande dite d'une traite part sans le mot de réveil", envoye(eff) == ["Quelle heure est-il ?"])
    e2, eff = entendu(e, "et puis il est parti")
    check("double vérification : sans « Jarvis », réveil annulé sans bruit, noté faux réveil",
          e2.phase == "idle" and not envoye(eff) and verdicts(eff) == ["faux_reveil"] and e2.message is None)
    e2, eff = entendu(e, "Hey Jarvis.")
    check("« Hey Jarvis » seul : l'écoute reste ouverte (« Oui ? » puis nouvelle capture)",
          e2.phase == "listening" and e2.capture == "attente" and "accuser_reveil" in noms(eff) and not envoye(eff))
    e3, eff = entendu(e2, "Allume le salon", 5)
    check("…la demande suit, sans le nom : ce n'est pas un faux réveil", envoye(eff) == ["Allume le salon"])
    e2, eff = entendu(e, "")
    check("transcription vide après un réveil : vide (pas un faux réveil)", verdicts(eff) == ["vide"])

    # Garde du nom
    e = run([E.TourDebut(0), E.VoixDebut(0.5, "Bonjour, je suis Jarvis.")])[0]
    check("il dit son nom : pas de coupure par « Jarvis » pendant cette phrase", E.ecoute_reveil(replace_aec(e), 1) == "")
    e2, eff = run([E.Reveil(1, pendant_voix=True)], replace_aec(e))
    check("…et un réveil reçu quand même est refusé (détecteur vidé)", e2.phase == "speaking"
          and verdicts(eff) == ["reveil_refuse_nom"] and "raz_reveil" in noms(eff))
    e3, eff = run([E.VoixFin(3), E.Reveil(4)], e)
    check("garde du nom : refusé 1 s après la phrase", e3.phase == "idle" and verdicts(eff) == ["reveil_refuse_nom"])
    check("remise à zéro du détecteur après chaque phrase", "raz_reveil" in noms(run([E.VoixFin(3)], e)[1]))
    e4, _ = run([E.VoixFin(3), E.Reveil(4.6)], e)
    check("…accepté 1,6 s après", e4.phase == "listening")
    e = run([E.Peripherique(0, aec=True), E.TourDebut(0), E.VoixDebut(0.5, PHRASE)])[0]
    e2, eff = run([E.Reveil(1, pendant_voix=True)], e)
    check("micro sans écho : « Jarvis » pendant sa voix (au seuil normal, 25/10) la coupe et écoute",
          e2.phase == "listening" and e2.declencheur == "reveil_coupe"
          and {"noter_entendu", "arreter_voix", "interrompre", "ecouter"} <= set(noms(eff)))
    e2, _ = run([E.Reveil(1, pendant_voix=False)], e)
    check("sans le drapeau « pendant sa voix », sa propre voix ne le réveille pas", e2.phase == "speaking")

    js = E.JournalScore(plancher=0.12, intervalle_s=1.5)
    notes = [js.noter(s, t) for s, t in [(0.10, 0.0), (0.3, 0.1), (0.4, 0.5), (0.4, 1.5), (0.5, 1.7)]]
    check("score journalisé au-delà du plancher, une fois par 1,5 s au plus", notes == [False, True, False, False, True],
          str(notes))


def replace_aec(e: E.Etat) -> E.Etat:
    from dataclasses import replace
    return replace(e, aec=True)


def appel_cases() -> None:
    print("appel WhatsApp (défaut 17)")
    e, eff = run([E.AppelDebut(0, 60)])
    check("entrée en appel : phase call, délai maximal armé", e.phase == "call" and noms(eff) == ["armer_appel"]
          and eff[0].at == 60)
    e2, eff = run([E.Reveil(1), E.CaptureDebut(1.1), E.CaptureFin(2, parle=True),
                   E.Entendu("Jarvis, raccroche dans cinq minutes", 2.2), E.VoixDebut(3, "D'accord."), E.VoixFin(4),
                   E.OuvrirSuite(4, 20)], e)
    check("en appel : seul le réveil, pas de fenêtre de suite, retour en appel après le tour", e2.phase == "call",
          e2.phase)
    check("en appel : jamais de coupure de parole", not E.coupure_armee(run([E.VoixDebut(5)], e2)[0]))
    e3, _ = run([E.AppelFin(30, delai=True)], e2)
    check("une minuterie de délai périmée ne termine pas l'appel", e3.phase == "call")
    e3, _ = run([E.AppelFin(60, delai=True)], e2)
    check("délai maximal : l'appel se termine de lui-même", e3.phase == "idle" and e3.appel_jusqu is None)
    e4, _ = run([E.TourDebut(0), E.AppelDebut(1, 60), E.VoixDebut(2), E.VoixFin(3), E.AppelFin(10)])
    check("appel lancé pendant un tour (outil whatsapp) : en appel après la voix, puis repos", e4.phase == "idle")


def coupure_cases() -> None:
    print("coupure de parole (Cindy : lot 2)")
    e = parlant()
    check("pendant sa voix, la coupure écoute", E.coupure_armee(e))
    e2, eff = run([E.CoupureCandidat(1)], e)
    check("candidat → voix en pause, vérification", e2.phase == "interrupting" and noms(eff) == ["pause_voix"])
    e3, eff = run([E.CoupureReprise(1.5)], e2)
    check("plus de voix → reprise", e3.phase == "speaking" and noms(eff) == ["reprendre_voix"])
    e3, eff = run([E.CoupureConfirmee(1.5)], e2)
    check("voix confirmée → coupure définitive, entendu noté, écoute (pré-tampon)",
          e3.phase == "listening" and e3.declencheur == "barge"
          and noms(eff) == ["noter_entendu", "arreter_voix", "interrompre", "ecouter"], str(eff))
    e4, eff = entendu(e3, "Et après-demain ?")
    check("la phrase suivante est envoyée", envoye(eff) == ["Et après-demain ?"])
    e4, eff = entendu(e3, "Attends")
    check("mot de pause : muet, rien envoyé, il écoute la suite", not envoye(eff) and verdicts(eff)[-1] == "pause"
          and "ouvrir_suite" in noms(eff))
    e4, eff = entendu(e3, "beau demain à Paris avec vingt", echo=True)
    check("son propre écho : jamais envoyé", not envoye(eff) and verdicts(eff)[-1] == "echo")
    e4, eff = entendu(e3, "Attends", echo=True)
    check("un mot de pause n'est jamais classé écho", verdicts(eff)[-1] == "pause")
    e3, eff = run([E.CoupureConfirmee(1.5, definitive=False)], e2)
    check("pendant un brief : coupure provisoire, la voix reste en pause, capture", e3.phase == "interrupting"
          and e3.provisoire and noms(eff) == ["ecouter"])
    e4, eff = run([E.CaptureDebut(1.6), E.CaptureFin(2.0, parle=False)], e3)
    check("…rien de plus n'a été dit : la phrase reprend", e4.phase == "speaking" and "reprendre_voix" in noms(eff))
    e4, eff = run([E.CaptureDebut(1.6), E.CaptureFin(2.0, parle=True), E.Ecarte(3, "ambiance")], e3)
    check("…conversation de la pièce : la phrase reprend", e4.phase == "speaking" and "reprendre_voix" in noms(eff))
    e4, eff = run([E.TourDebut(0), E.VoixDebut(0.5), E.VoixFin(1), E.OuvrirSuite(1, 20)])
    check("fin de sa voix : plus de coupure, la suite s'ouvre", e4.phase == "followup" and not E.coupure_armee(e4))
    check("vidéo en lecture : pas de coupure", not E.coupure_armee(run([E.Media(True)], parlant())[0]))


# ── la porte de suite et la coupure (signaux synthétiques) ────────────────────────────────────────────────────
class FauxVad:
    def __init__(self, f) -> None:
        self.f, self.resets = f, 0

    def __call__(self, x) -> float:
        return self.f(float(np.abs(x).mean()))

    def reset(self) -> None:
        self.resets += 1


def bloc(a: int) -> np.ndarray:
    x = np.full(1280, a, dtype=np.int16)
    x[::2] = -a
    return x


def porte_cases() -> None:
    print("porte de la fenêtre de suite (défaut 11 ; Cindy : FollowupVoiceGate)")

    def pousser(p: E.PorteSuite, a: int, n: int) -> int:
        return sum(p.pousser(bloc(a), float(a), 750.0) for _ in range(n))

    p = E.PorteSuite(FauxVad(lambda v: 0.95 if v > 1500 else 0.05))
    pousser(p, 100, 5)
    check("une rafale courte de voix (240 ms) n'ouvre pas", pousser(p, 8000, 3) == 0)
    pousser(p, 100, 3)
    n = pousser(p, 8000, 5)
    pre = p.pretampon()
    check("voix confirmée 400 ms : ouverte une fois", n == 1 and p.mode == "silero")
    check("pré-tampon ≈ 1 s (≥ 400 ms, ≤ 1,04 s)", 5 <= len(pre) <= 13, f"{len(pre)} blocs")
    p = E.PorteSuite(FauxVad(lambda v: 0.05))
    check("bruit fort que Silero ne juge pas être une voix (télé, musique) : fermée", pousser(p, 12000, 40) == 0)
    p = E.PorteSuite(None)
    check("sans Silero : repli sur l'énergie", p.mode == "energie" and pousser(p, 50, 5) == 0 and pousser(p, 8000, 10) >= 1)

    def casse(_):
        raise RuntimeError("Silero tombé")
    p = E.PorteSuite(casse)
    n = pousser(p, 8000, 10)
    check("Silero en erreur : repli sur l'énergie, sans planter", p.echec and p.mode == "energie" and n >= 1)


def barge_cases() -> None:
    print("détecteur de coupure (Cindy : BargeDetector, BargeVerifier)")
    FRAME = 0.08

    def plan(env, grace=()):
        return [env(i / 30) for i in range(30 * 8)], (list(grace), [])

    syll = lambda t: 0.6 + 0.4 * np.sin(2 * np.pi * 4 * t)   # noqa: E731

    def jouer(det, envl, pl, de, a, trame):
        out = []
        t = de
        while t < a:
            rms, voix = trame(t)
            det._vad = (lambda _x, v=voix: 0.95 if v else 0.05)
            det.set_output(envl, t, pl)
            if det.feed(bloc(1), rms):
                out.append(t)
            t += FRAME
        return out

    def neuf(**kw):
        return BargeDetector(lambda _x: 0.0, prob=0.6, sustain_ms=400, echo_ratio=1.5, min_rms=350, floor=1.4,
                             corr=0.70, grace_ms=800, **kw)

    env = lambda t: 0.2 if t < 2 else 0.85 + 0.15 * np.sin(2 * np.pi * 4 * t)   # noqa: E731
    envl, pl = plan(env)
    coupes = jouer(neuf(), envl, pl, 0, 6, lambda t: (3000 * env(max(0, t - 0.2)), True))
    check("un écho résiduel qui suit sa voix lue (même fort, même « parole » pour Silero) : écarté", not coupes, str(coupes))

    user = lambda t: 4000 * (0.6 + 0.4 * np.sin(2 * np.pi * 2.7 * t)) if t >= 3 else 0.0   # noqa: E731
    envl, pl = plan(syll)
    coupes = jouer(neuf(), envl, pl, 0, 4, lambda t: (600 * syll(t - 0.2) + user(t), True))
    check("une vraie voix par-dessus l'écho coupe après ~400 ms", bool(coupes) and 3.3 <= coupes[0] < 3.6, str(coupes))
    coupes = jouer(neuf(), envl, pl, 0, 4, lambda t: (600 * syll(t - 0.2) + user(t), False))
    check("jamais au volume seul (Silero dit « pas de voix »)", not coupes)

    envl, pl = plan(syll, [(0, 0.8), (3, 3.8)])
    coupes = jouer(neuf(), envl, pl, 0, 4.6, lambda t: (600 * syll(t - 0.2) + (4000 if t >= 3 else 0), True))
    check("jamais dans les 800 premières ms d'une phrase", bool(coupes) and coupes[0] >= 3.8 + 0.3, str(coupes))
    det = neuf()
    jouer(det, envl, pl, 0, 2.9, lambda t: (600 * syll(t - 0.2), True))
    echo = det.echo
    jouer(det, envl, pl, 3.0, 3.7, lambda t: (4000.0, True))
    check("le détecteur n'apprend pas l'écho d'une voix tenue pendant la grâce", abs(det.echo - echo) < 1.0,
          f"{echo:.0f} → {det.echo:.0f}")
    det = neuf()
    envl, pl = plan(syll)
    jouer(det, envl, pl, 0, 2.0, lambda t: (600 * syll(t - 0.2), True))
    det.resumed()
    coupes = jouer(det, envl, pl, 2.0, 3.5, lambda t: (4000.0 + 300 * syll(t), True))
    check("jamais dans les 800 ms qui suivent une reprise", bool(coupes) and coupes[0] >= 2.0 + 0.8 + 0.3, str(coupes))
    grace, garde = plan_parole("Bonjour, je suis Jarvis. Et voilà.", 3.0)
    check("plan de parole : une grâce par phrase, garde du nom jusqu'à 1,5 s après la phrase",
          len(grace) == 2 and len(garde) == 1 and garde[0][1] > 3.0)

    def verif(v: VerifCoupure, voix) -> str | None:
        for i in range(20):
            d = v.feed(voix(i))
            if d:
                return d
        return None
    check("vérification : la voix continue après la pause → coupure gardée",
          verif(VerifCoupure(1200, 600), lambda i: True) == "garder")
    check("vérification : seules les 120 premières ms ont de la voix (enceintes qui se vident) → reprise",
          verif(VerifCoupure(1200, 600), lambda i: i < 2) == "reprendre")
    check("vérification : un mot bref nettement plus fort (« stop ») déjà dit → coupure gardée",
          verif(VerifCoupure(5000, 600), lambda i: False) == "garder")


def journal_case() -> None:
    print("journal voix.jsonl")
    from jarvis_core.desktop import agent as A

    a = A.DesktopAgent.__new__(A.DesktopAgent)
    a.loop = None
    a._ecoute(E.Activer("ptt", 0.0))
    a._ecoute(E.CaptureDebut(0.5))
    a._ecoute(E.CaptureFin(1.5, parle=True))
    a._ecoute(E.Entendu("Allume la lumière du salon", 2.0))
    rows = [r for r in voixlog.read() if r["ev"] == "ecoute"]
    r = rows[-1] if rows else {}
    check("une ligne par écoute : déclencheur, durée, caractères, verdict, état",
          r.get("declencheur") == "ptt" and r.get("ms") == 2000 and r.get("car") == 26 and r.get("verdict") == "envoye"
          and r.get("phase") == "listening", str(r))
    check("jamais le texte", "lumière" not in Path(os.environ["JARVIS_VOIX_LOG_PATH"]).read_text(encoding="utf-8"))


async def agent_cases() -> None:
    print("l'agent branché sur la machine (sans micro, sans son)")
    import base64
    import concurrent.futures

    from jarvis_core import _smoke_barge_in as base
    from jarvis_core.brain import voix
    from jarvis_core.desktop import agent as A
    from jarvis_core.boucle import transcription as stt

    A._tour_on = lambda: False
    stt_texte = {"v": ""}

    async def faux_stt(wav, lang="fr"):
        if stt_texte["v"] == "!":
            raise TimeoutError("Scribe trop lent")
        return stt_texte["v"]

    stt.transcribe = faux_stt

    class Rig(base.Rig):
        def __init__(self) -> None:
            super().__init__(base.FakeOrch())
            self.etats: list[str] = []
            self.bridge.state = lambda st: self.etats.append(st)
            self.bridge.emit = lambda m: None

    rig = Rig()
    rig._etat = E.Etat(phase="listening", declencheur="reveil", capture="transcription", verif_reveil=True)
    stt_texte["v"] = "et puis il est parti"
    await rig._transcribe_and_chat(b"x")
    check("faux réveil : rien n'est envoyé, retour au repos sans bruit", not any(x.startswith("turn:") for x in rig.log)
          and rig._etat.phase == "idle", str(rig.log))
    rig._etat = E.Etat(phase="listening", declencheur="reveil", capture="transcription", verif_reveil=True)
    stt_texte["v"] = "Hey Jarvis, allume la lumière du salon"
    await rig._transcribe_and_chat(b"x")
    check("réveil confirmé : la demande part sans le mot de réveil", rig.log[-1] == "turn:Allume la lumière du salon",
          str(rig.log))

    # Défaut 21 : clic, clic → annulé, et aucune capture ne repart ; une transcription en retard ne part pas.
    rig = Rig()
    await rig.on_command("listen")
    check("clic « listen » → écoute, une capture demandée", rig._etat.phase == "listening" and rig._ptt.is_set())
    rig._ptt.clear()
    await rig.on_command("listen")
    check("2e clic → annulé, aucune nouvelle capture demandée", rig._etat.phase == "idle" and not rig._ptt.is_set())
    stt_texte["v"] = "Quelle heure est-il ?"
    await rig._transcribe_and_chat(b"x")
    check("transcription en retard après l'annulation : rien n'est envoyé", not any(x.startswith("turn:") for x in rig.log))

    # Défaut 17 : appel WhatsApp, délai maximal.
    rig = Rig()
    os.environ["JARVIS_CALL_MAX_S"] = "1"
    rig._set_call_mode(True)
    check("appel : phase call, vidéo/appel → pas d'écoute de suite", rig._etat.phase == "call" and rig._media_playing)
    await asyncio.sleep(1.2)
    check("appel jamais refermé : terminé de lui-même au délai maximal", rig._etat.phase == "idle"
          and not rig._media_playing)
    os.environ.pop("JARVIS_CALL_MAX_S")
    rig._set_call_mode(True)
    rig._set_call_mode(False)
    check("fin d'appel : retour au repos", rig._etat.phase == "idle")

    # Défaut 10 : phrase longue transcrite par morceaux ; si la fin échoue, la partie transcrite part quand même.
    f1, f2 = concurrent.futures.Future(), concurrent.futures.Future()
    f1.set_result("Je voudrais que tu prépares")
    f2.set_result("un résumé de la réunion")
    stt_texte["v"] = "!"
    texte, err = await rig._transcrire(b"x", [f1, f2], b"fin")
    check("défaut 10 : fin de phrase non transcrite → la partie transcrite est rendue",
          texte == "Je voudrais que tu prépares un résumé de la réunion" and err == "TimeoutError", texte)
    check("défaut 10 : plus de plafond dur à 15 s (60 s par défaut)", A._capture_max_s() == 60.0)

    # Banque vocale : la voix principale coupe la réplique en cours au lieu d'attendre sa fin (« deux Jarvis »).
    rig = Rig()
    joues: list[str] = []

    async def jouer(path, env):
        joues.append("wav")
    rig._jouer_wav = jouer
    wav = "UklGRiQAAABXQVZFZm10IBAAAAABAAEAgD4AAAB9AAACABAAZGF0YQAAAAA="
    voix.REGLES.commence({"text": "Je regarde ça."})
    try:
        await rig._play({"audio_b64": wav, "text": "Il fait beau.", "source": "elevenlabs"})
    finally:
        voix.REGLES.finie()
    check("la voix principale coupe la réplique qui joue", rig.log[:1] == ["stop"] and joues == ["wav"], str(rig.log))
    rig.log.clear()
    voix.REGLES.commence({"text": "Je regarde ça."})
    try:
        await rig._play({"audio_b64": wav, "text": "Deux secondes.", "source": "cache"})
    finally:
        voix.REGLES.finie()
    check("une autre réplique du cache ne la coupe pas", "stop" not in rig.log)
    check("fin de sa voix : la machine revient au repos et la suite est demandée",
          rig._etat.phase == "idle" and "listen" in rig.log, f"{rig._etat.phase} {rig.log}")


def main() -> None:
    texte_cases()
    machine_cases()
    reveil_cases()
    appel_cases()
    coupure_cases()
    porte_cases()
    barge_cases()
    journal_case()
    asyncio.run(agent_cases())
    if FAILS:
        print(f"ÉCHEC · {len(FAILS)} : {', '.join(FAILS)}")
        sys.exit(1)
    print("écoute : tout passe")


if __name__ == "__main__":
    main()
