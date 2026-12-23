"""Cas de la voix Pipecat qui demandent Pipecat : lancés dans l'environnement de la voix (protocole.environnement_voix())
par tests/boucle/test_boucle.py, ou à la main :

    cd core && ~/.local/share/jarvis/venv-voix/bin/python -m pytest tests/boucle/voix_pipecat_cas.py

La vraie chaîne (chaine.Voix) et la vraie prise (prise.PriseVoix), avec des services simulés (banc.py) : aucun micro,
aucune enceinte, aucun appel extérieur, aucun modèle téléchargé (VAD à l'énergie).
"""

from __future__ import annotations

import asyncio
import json
import sys
import time
from array import array
from pathlib import Path
from typing import Any

import pytest

pytest.importorskip("pipecat")
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from jarvis_core.boucle.pipecat import banc, chaine, protocole
from jarvis_core.voice import speaker_id


@pytest.fixture(autouse=True)
def _journal(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("JARVIS_VOIX_LOG_PATH", str(tmp_path / "voix.jsonl"))
    monkeypatch.setenv("XDG_RUNTIME_DIR", str(tmp_path))


def _scenario(**kw: Any) -> banc.Scenario:
    sons = (banc.parole_synthetique(0.5, 1), banc.parole_synthetique(0.6, 2), banc.parole_synthetique(0.4, 3))
    return banc.Scenario(*sons, pause_s=0.4, attente_coupure_s=0.3, **kw)


def _mesurer(tmp_path: Path, scenario: banc.Scenario, **kw: Any) -> dict[str, Any]:
    chemin = tmp_path / f"prise-{time.time_ns()}.sock"
    return asyncio.run(banc.mesurer(scenario, vad=banc._vad("energie"), chemin_prise=chemin, **kw))


class _Identifiant:
    """Un identifiant de locuteur simulé : toujours le même verdict (aucun modèle chargé)."""

    def __init__(self, verdict: Any) -> None:
        self.verdict, self.sons = verdict, 0

    def identify(self, pcm: Any) -> Any:
        self.sons += len(pcm)
        return self.verdict


def test_la_chaine_est_construite_dans_l_ordre_avec_des_services_simules(tmp_path: Path) -> None:
    params = banc.TransportParams(audio_in_enabled=True, audio_out_enabled=True)
    sc = _scenario()
    stt, tts = banc.SttSimule([]), banc.TtsSimule()

    async def rien() -> None:
        return None

    entree, sortie = banc.EntreeFichiers(params, sc, rien), banc.SortieFichier(params, sc)
    voix = chaine.Voix(entree, sortie, stt=stt, tts=tts, vad=banc.VadEnergie(), chemin_prise=tmp_path / "p.sock")
    maillons = list(voix.pipeline.processors)
    noms = [type(m).__name__ for m in maillons]
    assert maillons.index(entree) < maillons.index(voix.porte) < maillons.index(stt) < maillons.index(voix.cerveau)
    assert maillons.index(voix.cerveau) < maillons.index(tts) < maillons.index(sortie)
    assert "Oreille" not in noms  # qui parle : coupé tant que l'identifiant n'est pas chargé
    avec = chaine.Voix(entree, sortie, stt=stt, tts=tts, vad=banc.VadEnergie(), identifiant=_Identifiant(None))
    assert "Oreille" in [type(m).__name__ for m in avec.pipeline.processors]


def test_latence_et_coupure_mesurees_a_travers_la_prise(tmp_path: Path) -> None:
    r = _mesurer(tmp_path, _scenario())
    assert r["phrases"] == banc.TRANSCRIPTIONS
    assert r["recues_par_le_cerveau"] == banc.TRANSCRIPTIONS  # chaque phrase passe par la prise de jarvis-core
    assert all(loc is None for _, loc in r["entrees"])  # qui parle : coupé, aucun verdict ne voyage
    assert len(r["fin_parole_premier_son_s"]) >= 2 and all(0 < x < 3 for x in r["fin_parole_premier_son_s"])
    assert r["phrase_premier_mot_s"] and all(0 < x < 3 for x in r["phrase_premier_mot_s"])
    assert r["coupures"] >= 1  # « stop » pendant sa réponse longue : la voix s'arrête net…
    assert r["annulee_au_cerveau"]  # … et la réponse en cours est annulée dans jarvis-core
    assert r["voix_jarvis_s"] > 0


def test_le_verdict_du_locuteur_voyage_avec_la_phrase(tmp_path: Path) -> None:
    ident = _Identifiant(speaker_id.Verdict("connu", "Samir", 0.81, owner=True, adult=True, scores={"samir": 0.81}))
    r = _mesurer(tmp_path, _scenario(), identifiant=ident)
    assert ident.sons > 0  # le son de l'énoncé est bien passé par l'oreille
    locs = [loc for _, loc in r["entrees"]]
    assert locs and all(
        loc == {"status": "connu", "name": "Samir", "score": 0.81, "owner": True, "adult": True} for loc in locs
    )
    assert all("scores" not in loc and "embedding" not in loc for loc in locs if loc)  # jamais l'empreinte


def test_sa_propre_voix_n_atteint_pas_le_cerveau(tmp_path: Path) -> None:
    r = _mesurer(
        tmp_path, _scenario(attente_max_s=0.6), identifiant=_Identifiant(speaker_id.Verdict("jarvis", "Jarvis", 0.9))
    )
    assert r["recues_par_le_cerveau"] == [] and r["entrees"] == []


def test_la_tele_n_a_pas_de_reponse(tmp_path: Path) -> None:
    ident = _Identifiant(speaker_id.Verdict("inconnu", score=0.08))
    r = _mesurer(tmp_path, _scenario(attente_max_s=0.6), identifiant=ident)
    assert len(r["recues_par_le_cerveau"]) <= 1  # au plus la phrase qui suit l'appel ; rien ensuite


def test_une_voix_du_foyer_mal_reconnue_a_toujours_sa_reponse(tmp_path: Path) -> None:
    r = _mesurer(tmp_path, _scenario(), identifiant=_Identifiant(speaker_id.Verdict("inconnu", score=0.42)))
    assert r["recues_par_le_cerveau"] == banc.TRANSCRIPTIONS


def test_qui_est_ecoute_sans_dire_son_nom() -> None:
    sans = {"attr": None}
    params = banc.TransportParams(audio_in_enabled=True, audio_out_enabled=True)
    sc = _scenario()

    async def rien() -> None:
        return sans["attr"]

    async def cas() -> None:
        voix = chaine.Voix(
            banc.EntreeFichiers(params, sc, rien), banc.SortieFichier(params, sc),
            stt=banc.SttSimule([]), tts=banc.TtsSimule(), vad=banc.VadEnergie(),
        )
        tele, moi = {"status": "inconnu", "score": 0.1}, {"status": "inconnu", "score": 0.4}
        court = {"status": "trop_court", "score": 0.0}
        assert not voix.pas_pour_lui(court, False)  # « oui », personne d'étranger avant
        assert voix.pas_pour_lui(tele, False) and voix.pas_pour_lui(court, False)
        assert not voix.pas_pour_lui(tele, True)  # un invité dit « Jarvis »
        assert not voix.pas_pour_lui(moi, False) and not voix.pas_pour_lui(court, False)
        voix.convier()  # « Jarvis » seul, l'orbe ou le raccourci : la phrase qui suit passe, une seule
        assert not voix.pas_pour_lui(tele, False) and voix.pas_pour_lui(tele, False)
        voix.dialogue_jusqua = time.monotonic() + 60
        assert not voix.pas_pour_lui(tele, False)
        voix.porte.jusqua, voix.porte.avant_parole = 500.0, 100.0
        voix.porte.oublier_parole()
        assert voix.porte.jusqua == 100.0  # la télé n'a pas prolongé l'écoute

    asyncio.run(cas())


def test_le_paquet_du_locuteur_ne_garde_que_les_champs_connus() -> None:
    v = speaker_id.Verdict("ambigu", "A/B", 0.5123, scores={"a": 0.5})
    assert protocole.locuteur_en_paquet(v) == {
        "status": "ambigu",
        "name": "A/B",
        "score": 0.512,
        "owner": False,
        "adult": False,
    }


def test_detections_du_mot_de_reveil() -> None:
    pas = banc.TRAME / banc.TAUX
    scores = [0.0] * 10 + [0.9, 0.95] + [0.0] * 40 + [0.6]  # deux réveils séparés de plus de 2 s
    assert banc.detections(scores, 0.5, pas_s=pas) == 2
    assert banc.detections(scores, 0.7, pas_s=pas) == 1
    assert banc.detections([0.9] * 20, 0.5, pas_s=pas) == 1  # rapprochés : un seul


def test_son_nom_ouvre_la_porte_et_le_debut_de_la_phrase_n_est_pas_perdu() -> None:
    from pipecat.frames.frames import InputAudioRawFrame
    from pipecat.processors.frame_processor import FrameDirection

    class _Reveil:
        def entendre(self, pcm: bytes) -> bool:
            return pcm[0] == 9

        def raz(self) -> None:
            return None

    class _VoixMuette:
        dialogue_jusqua = 0.0
        reveil = _Reveil()
        reveils: list[str] = []

        async def ecouter(self, par: str) -> None:
            self.reveils.append(par)
            porte.eveiller()

    voix = _VoixMuette()
    porte = chaine.Porte(voix)  # type: ignore[arg-type]
    sortis: list[int] = []

    async def pousser(frame: Any, _sens: Any) -> None:
        sortis.append(frame.audio[0])

    porte.push_frame = pousser

    async def jouer() -> None:
        for n in (1, 2, 3, 4, 9):  # cinq morceaux d'une demi-seconde, son nom dans le dernier
            son = InputAudioRawFrame(audio=bytes([n]) * 16000, sample_rate=16000, num_channels=1)
            if n == 9:
                assert sortis == []  # il dort : rien n'est parti
            await porte._guetter(son, FrameDirection.DOWNSTREAM)

    asyncio.run(jouer())
    assert voix.reveils == ["nom"] and sortis == [2, 3, 4, 9]  # les deux dernières secondes, dans l'ordre


def test_chaque_phrase_prend_la_voix_du_persona_et_off_rend_celle_de_jarvis(tmp_path: Path) -> None:
    """Le changement arrive au milieu d'une réponse : la première phrase garde l'ancienne voix, la suivante a la nouvelle."""
    dites: list[tuple[str, str, str]] = []

    class _Tts(banc.TtsSimule):
        async def run_tts(self, text: str, context_id: str) -> Any:
            dites.append((text.strip(), str(self._settings.voice), str(self._settings.language)))
            async for f in super().run_tts(text, context_id):
                yield f

    from pipecat.frames.frames import EndFrame, LLMFullResponseEndFrame, LLMFullResponseStartFrame, LLMTextFrame
    from pipecat.pipeline.pipeline import Pipeline
    from pipecat.pipeline.runner import PipelineRunner
    from pipecat.pipeline.task import PipelineTask

    def choix(qui: str, voix: str, langue: str = "fr") -> Any:
        return chaine.ChoixTimbre(timbre={"qui": qui, "voix": voix, "langue": langue})

    async def jouer() -> None:
        tache = PipelineTask(Pipeline([chaine.Timbre("VJARVIS"), _Tts()]))
        await tache.queue_frames(
            [
                LLMFullResponseStartFrame(),
                choix("jarvis", ""),
                LLMTextFrame("Je vous passe Friday. "),
                choix("friday", "VFRIDAY", "en"),
                LLMTextFrame("Hello sir. "),
                LLMFullResponseEndFrame(),
                choix("eve", "VEVE"),
                chaine.TTSSpeakFrame("Coucou, c'est Ève."),
                LLMFullResponseStartFrame(),
                choix("jarvis", ""),
                LLMTextFrame("Je suis de retour. "),
                LLMFullResponseEndFrame(),
                EndFrame(),
            ]
        )
        await asyncio.wait_for(PipelineRunner(handle_sigint=False).run(tache), 30)

    asyncio.run(jouer())
    assert [(t, v) for t, v, _ in dites] == [
        ("Je vous passe Friday.", "None"),  # la voix de départ du service, inchangée
        ("Hello sir.", "VFRIDAY"),
        ("Coucou, c'est Ève.", "VEVE"),
        ("Je suis de retour.", "VJARVIS"),
    ]
    journal = (tmp_path / "voix.jsonl").read_text(encoding="utf-8")
    assert [q for q in ("friday", "eve", "jarvis") if f'"qui": "{q}"' in journal] == ["friday", "eve", "jarvis"]


def test_timbre_illisible_rend_la_voix_de_jarvis() -> None:
    defaut = {"qui": "jarvis", "voix": "", "langue": "fr"}
    assert protocole.timbre_du_paquet(None) == protocole.timbre_du_paquet({"voix": "../x"}) == defaut


# ── 13/12 : ce qui se dit autour de lui ne coupe plus sa réponse ─────────────────────────────────────────────────────
@pytest.mark.parametrize(
    ("texte", "dit", "attendu"),
    [
        ("Jarvis, quelle heure est-il ?", "", "nom"),
        ("Hé, Jarvis !", "", "nom"),
        ("Stop, ça suffit.", "", "stop"),
        ("Tais-toi.", "", "stop"),
        ("Arrête.", "", "stop"),
        ("Arrête de courir dans le salon", "", ""),
        ("Je suis obligé de faire la queue, quoi.", "", ""),
        ("Je suis Jarvis", "Bonjour, je suis Jarvis, votre assistant.", ""),  # son propre écho
        ("", "", ""),
    ],
)
def test_seuls_son_nom_et_stop_le_coupent(texte: str, dit: str, attendu: str) -> None:
    from jarvis_core.boucle.pipecat.coupure import ordre_de_couper

    assert ordre_de_couper(texte, dit) == attendu


def test_il_se_tait_des_qu_on_intervient_pendant_qu_il_parle(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(banc, "TRANSCRIPTIONS", [*banc.TRANSCRIPTIONS[:2], "Non, parle-moi plutôt de Lyon."])
    # le banc intervient parfois dans sa 1re seconde, que la garde d'écho ignore exprès (test_garde_contre_son_propre_echo)
    monkeypatch.setattr(chaine, "GARDE_ECHO_S", 0.0)
    r = _mesurer(tmp_path, _scenario())
    assert r["coupures"] >= 1
    assert r["recues_par_le_cerveau"] == banc.TRANSCRIPTIONS  # et ce qu'on lui a dit devient la nouvelle demande


def test_son_nom_seul_fait_dire_oui(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """« Jarvis » → « Oui ? », puis la demande passe même si elle commence pendant le « Oui ? »."""
    dits: list[str] = []
    vrai = banc.TtsSimule.run_tts

    async def run_tts(self: Any, text: str, context_id: str) -> Any:
        dits.append(text.strip())
        async for f in vrai(self, text, context_id):
            yield f

    monkeypatch.setattr(banc.TtsSimule, "run_tts", run_tts)
    monkeypatch.setattr(banc, "TRANSCRIPTIONS", ["Jarvis !", "Quelle heure est-il ?", "Stop."])
    r = _mesurer(tmp_path, _scenario(attente_max_s=2.0))
    assert dits[0] == "Oui ?"
    assert r["recues_par_le_cerveau"][0] == "Quelle heure est-il ?"


def test_les_durees_d_ecoute_sont_celles_du_13_12() -> None:
    """Le 14/12 elles avaient été allongées partout : 30 s après le réveil, 20 s après une réponse, pas plus."""
    assert (chaine.EVEIL_S, chaine.SUITE_S) == (30.0, 20.0)


def test_le_dialogue_a_son_ecoute_et_la_rend_apres(tmp_path: Path) -> None:
    """Face à une autre IA : vrai silence avant de répondre ; sa suite s'ajoute au début ; puis retour à la normale."""
    params = banc.TransportParams(audio_in_enabled=True, audio_out_enabled=True)
    sc = _scenario()

    async def rien() -> None:
        return None

    voix = chaine.Voix(
        banc.EntreeFichiers(params, sc, rien),
        banc.SortieFichier(params, sc),
        stt=banc.SttSimule([]),
        tts=banc.TtsSimule(),
        vad=banc._vad("energie"),
        chemin_prise=tmp_path / "p.sock",
    )
    voix.vad.set_sample_rate(16000)
    normal = voix.vad.params.stop_secs
    voix.sans_reponse = "So you think"
    assert not voix.reprend()  # hors dialogue, il réfléchit : ce qui se dit autour ne l'annule pas
    voix.porte.parle = True
    assert voix.reprend()  # il parle : il se tait dès qu'on intervient
    voix.porte.parle = False
    voix.regler_dialogue({"silence": 2.0, "suite": 90.0, "repos": 150.0})
    assert voix.vad.params.stop_secs == 0.6 and voix.suite_s == 90.0 and voix.reprend()
    voix.sans_reponse = ""
    assert not voix.reprend()
    voix.porte.parle = True  # il parle : l'autre IA peut le couper…
    assert voix.reprend()
    voix.recherche = True  # … sauf pendant qu'un outil cherche la réponse
    assert not voix.reprend()
    voix.porte.parle = voix.recherche = False
    voix.porte.eveiller(90.0)
    voix.regler_dialogue(None)
    assert voix.vad.params.stop_secs == normal and voix.suite_s == 20.0 and not voix.reprend()
    assert voix.porte.jusqua - time.monotonic() <= 20.0
    voix.porte.endormir()
    assert not voix.porte.eveille
    voix.porte.parole_jusqua = time.monotonic() + 5  # quelqu'un parle encore : la porte ne se ferme pas sur lui
    assert voix.porte.eveille


def test_l_autre_ia_qui_reprend_est_ecoutee_jusqu_au_bout() -> None:
    from pipecat.frames.frames import TranscriptionFrame, VADUserStartedSpeakingFrame

    async def jouer(reprend: bool, texte: str) -> int:
        debuts = 0
        d = chaine.DebutDeTour(lambda: True, lambda: "Name one thing you can do on this screen.", reprend=lambda: reprend)

        async def debut() -> None:
            nonlocal debuts
            debuts += 1

        async def rien() -> None:
            return None

        d.report_user_turn_started = debut
        d.trigger_reset_aggregation = rien
        await d.process_frame(VADUserStartedSpeakingFrame())
        await d.process_frame(TranscriptionFrame(text=texte, user_id="", timestamp=""))
        return debuts

    assert asyncio.run(jouer(True, "and another thing, orb")) == 1
    assert asyncio.run(jouer(True, "hm")) == 0
    assert asyncio.run(jouer(False, "and another thing, orb")) == 0
    assert asyncio.run(jouer(True, "one thing you can do")) == 0  # son propre écho


def test_un_mm_hmm_dans_une_pause_de_l_autre_ia_et_seulement_la(tmp_path: Path) -> None:
    from types import SimpleNamespace

    from pipecat.frames.frames import TTSSpeakFrame, VADUserStartedSpeakingFrame, VADUserStoppedSpeakingFrame

    def voix(parle_s: float = 6.0, *, inachevee: bool = True, dialogue: bool = True) -> Any:
        v = SimpleNamespace(
            dialogue_jusqua=time.monotonic() + 60 if dialogue else 0.0,
            parle_depuis=time.monotonic() - parle_s,
            _mmh_le=0.0,
            _fin_dialogue_s=1.5,
            en_tour=False,
            acquiesce=False,
            porte=SimpleNamespace(parle=False),
            fin_de_tour=SimpleNamespace(speech_triggered=inachevee, _stop_ms=1500.0),
        )
        for nom in ("peut_approuver", "approuve", "fin_approbation"):
            setattr(v, nom, getattr(chaine.Voix, nom).__get__(v))
        return v

    async def jouer(v: Any, *, reprend: bool = False) -> list[str]:
        dits: list[str] = []
        m = chaine.Instruments(v)

        async def pousser(frame: Any, *_a: Any) -> None:
            if isinstance(frame, TTSSpeakFrame):
                dits.append(frame.text)

        m.push_frame = pousser
        m.create_task = lambda c, *_a: asyncio.ensure_future(c)

        async def annuler(tache: Any, *_a: Any) -> None:
            tache.cancel()

        m.cancel_task = annuler
        sens = chaine.FrameDirection.DOWNSTREAM
        await m.process_frame(VADUserStoppedSpeakingFrame(), sens)
        if reprend:
            await m.process_frame(VADUserStartedSpeakingFrame(), sens)
        await asyncio.sleep(chaine.MMH_ATTENTE_S + 0.1)
        return dits

    v = voix()
    assert asyncio.run(jouer(v)) == ["Mm-hmm."]
    assert v.acquiesce and v.fin_de_tour._stop_ms == 3000  # elle a le temps de reprendre
    assert asyncio.run(jouer(v)) == []  # pas deux coup sur coup
    v.fin_approbation()
    assert v.fin_de_tour._stop_ms == 1500
    assert asyncio.run(jouer(voix(1.0))) == []  # elle commence à peine
    assert asyncio.run(jouer(voix(inachevee=False))) == []  # phrase finie : il répond
    assert asyncio.run(jouer(voix(dialogue=False))) == []  # jamais avec samir
    assert asyncio.run(jouer(voix(), reprend=True)) == []  # elle a déjà repris


def test_silence_de_fin_de_parole_reglable(monkeypatch: pytest.MonkeyPatch) -> None:
    """19/12 : 0,2 s (défaut Pipecat) coupait la phrase sur une respiration ; 0,5 s par défaut, réglable, borné."""
    from jarvis_core.boucle.pipecat import service

    monkeypatch.delenv("JARVIS_PIPECAT_FIN_SILENCE_S", raising=False)
    assert service._vad().params.stop_secs == 0.5
    monkeypatch.setenv("JARVIS_PIPECAT_FIN_SILENCE_S", "0.8")
    assert service._vad().params.stop_secs == 0.8
    monkeypatch.setenv("JARVIS_PIPECAT_FIN_SILENCE_S", "pas un nombre")
    assert service._vad().params.stop_secs == 0.5
    monkeypatch.setenv("JARVIS_PIPECAT_FIN_SILENCE_S", "9")
    assert service._vad().params.stop_secs == 3.0


def test_garde_contre_son_propre_echo(tmp_path: Path) -> None:
    """19/12 : 13 reprises moins d'une seconde après le début de sa réponse, signature de son écho. Pendant sa
    1re seconde, deux mots ne le coupent plus ; ensuite oui. Son nom et « stop » ne passent pas par là."""
    params = banc.TransportParams(audio_in_enabled=True, audio_out_enabled=True)
    sc = _scenario()

    async def rien() -> None:
        return None

    voix = chaine.Voix(
        banc.EntreeFichiers(params, sc, rien),
        banc.SortieFichier(params, sc),
        stt=banc.SttSimule([]),
        tts=banc.TtsSimule(),
        vad=banc._vad("energie"),
        chemin_prise=tmp_path / "p.sock",
    )
    voix.porte.parle = True
    voix.porte.parle_debut = time.monotonic()
    assert not voix.reprend()  # sa 1re seconde : son écho
    voix.porte.parle_debut = time.monotonic() - chaine.GARDE_ECHO_S - 0.1
    assert voix.reprend()  # ensuite, on peut lui couper la parole


def test_releve_du_micro_par_minute_sans_le_son() -> None:
    """19/12 : de quoi trancher le micro (trous dans le flux, niveau, saturation) avec des nombres seulement."""
    t = [0.0]
    releve = chaine.ReleveMicro(horloge=lambda: t[0])
    calme = array("h", [1000, -1000] * 160).tobytes()  # 20 ms à 16 kHz
    fort = array("h", [32767, -32768] * 160).tobytes()
    for _ in range(40):
        assert releve.ajouter(calme, 16000) is None
    assert releve.ajouter(fort, 16000) is None
    t[0] = chaine.RELEVE_S + 0.5
    r = releve.ajouter(calme, 16000)
    assert r is not None
    assert set(r) == {"audio_s", "mur_s", "rms", "pic", "sature"}
    assert r["audio_s"] == 0.8 and r["mur_s"] == 60.5  # 42 morceaux de 20 ms pour une minute : des trous
    assert r["pic"] == 1.0 and r["sature"] == 1
    assert 0.03 < r["rms"] < 0.3
    t[0] += 1.0
    assert releve.ajouter(calme, 16000) is None  # nouvelle minute, compteurs remis à zéro


def test_quasi_reveils_comptes() -> None:
    """Son nom entrevu puis perdu : compté (un « Jarvis » raté ou une fausse alerte), sans réveiller."""
    from jarvis_core.boucle.pipecat import reveil as rv

    class Rec:
        def __init__(self, suite: list[str]) -> None:
            self.suite = suite

        def AcceptWaveform(self, _b: bytes) -> bool:
            return False

        def PartialResult(self) -> str:
            return json.dumps({"partial": self.suite.pop(0)})

        def Reset(self) -> None:
            pass

    mot = rv.MotDeReveil(Rec(["bonjour", "jarvis", "rien", "jarvis", "jarvis"]))
    bloc = b"\0" * rv.BLOC
    assert not mot.entendre(bloc * 3)
    assert mot.quasi == 1
    assert mot.entendre(bloc * 2)  # confirmé sur deux blocs : réveil, pas un quasi
    assert mot.quasi == 1


def test_part_d_echo_chiffree() -> None:
    from jarvis_core.boucle.pipecat import coupure

    assert coupure.part_echo("il fait beau", "Il fait beau aujourd'hui.") == 1.0
    assert coupure.part_echo("quelle heure", "Il fait beau.") == 0.0
    assert coupure.part_echo("", "x") == 0.0
    assert coupure.est_echo("il fait froid", "Il fait beau.")  # 2 mots sur 3


def test_l_orbe_suit_la_voix_au_moment_ou_elle_sort(tmp_path: Path) -> None:
    """Avant le 22/12, le niveau était lu à la synthèse (toute la phrase en une demi-seconde) : l'orbe ne bougeait pas."""
    voix = chaine.Voix.__init__.__globals__["Niveaux"]
    params = banc.TransportParams(audio_in_enabled=True, audio_out_enabled=True)
    sc = _scenario()

    async def rien() -> None:
        return None

    v = chaine.Voix(banc.EntreeFichiers(params, sc, rien), s := banc.SortieFichier(params, sc), stt=banc.SttSimule([]), tts=banc.TtsSimule(), vad=banc.VadEnergie(), chemin_prise=tmp_path / "p.sock")
    m = list(v.pipeline.processors)
    assert m.index(s) < max(i for i, x in enumerate(m) if isinstance(x, voix))
