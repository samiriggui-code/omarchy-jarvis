"""L'annulation d'écho (17/11) : le script `omarchy/bin/jarvis-echo-cancel` et le réglage `ecoute.micro_source`.

- le script, dans un dossier temporaire : à blanc rien n'est écrit, `--poser` copie la configuration du dépôt (micro
  gardé ou choisi, ancienne copie mise de côté), `--retirer` la met de côté ; rien n'est jamais supprimé ni redémarré ;
- la configuration : le module et le moteur décrits par `man libpipewire-module-echo-cancel` (PipeWire 1.6) ;
- le réglage déclaré au schéma, lu par la voix classique et par la voix Pipecat : `boucle/micro.py` ne déplace que les
  flux de capture du processus lui-même (sortie de `pactl` simulée).
Aucun micro, aucun PipeWire réel.
"""

from __future__ import annotations

import asyncio
import os
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

CORE = Path(__file__).resolve().parents[2]
DEPOT = CORE.parent
sys.path.insert(0, str(CORE))

from jarvis_core.boucle import micro  # noqa: E402
from jarvis_core.socle.config import config as C  # noqa: E402

SCRIPT = DEPOT / "omarchy" / "bin" / "jarvis-echo-cancel"
MODELE = DEPOT / "omarchy" / "dotfiles" / "pipewire" / "60-jarvis-echo-cancel.conf"
WEBCAM = "alsa_input.usb-Essai_Camera-02.analog-stereo"


def _script(dossier: Path, *args: str, tmp_path: Path) -> subprocess.CompletedProcess[str]:
    """Le script, avec de faux systemctl et pactl en tête du PATH : ils laissent une trace s'ils sont lancés."""
    faux = tmp_path / "faux-bin"
    faux.mkdir(exist_ok=True)
    for nom in ("systemctl", "pactl", "pw-cli"):
        f = faux / nom
        f.write_text(f'#!/bin/sh\necho {nom} >> "{tmp_path}/lances"\n', encoding="utf-8")
        f.chmod(0o755)
    env = {**os.environ, "PATH": f"{faux}:{os.environ.get('PATH', '')}"}
    return subprocess.run(
        [sys.executable, str(SCRIPT), *args, "--dossier", str(dossier)],
        capture_output=True,
        text=True,
        env=env,
        timeout=30,
        check=False,
    )


def _fichiers(dossier: Path) -> list[str]:
    return sorted(p.name for p in dossier.iterdir()) if dossier.is_dir() else []


def test_la_configuration_suit_le_module_echo_cancel_de_pipewire() -> None:
    texte = MODELE.read_text(encoding="utf-8")
    assert "name = libpipewire-module-echo-cancel" in texte
    assert "library.name = aec/libspa-aec-webrtc" in texte  # le moteur webrtc, libre
    for cle in ("source.props", "sink.props", "capture.props", "playback.props", "aec.args"):
        assert cle in texte
    # la voix classique reconnaît une source « sans écho » à « aec » dans son nom (desktop/agent.py, _verifier_aec)
    assert 'node.name = "jarvis_aec_source"' in texte and 'node.name = "jarvis_aec_sink"' in texte


def test_a_blanc_rien_n_est_ecrit(tmp_path: Path) -> None:
    dossier = tmp_path / "pipewire.conf.d"
    r = _script(dossier, tmp_path=tmp_path)
    assert r.returncode == 0, r.stderr
    assert "À blanc" in r.stdout and not dossier.exists() and not (tmp_path / "lances").exists()


def test_poser_puis_reposer_puis_retirer(tmp_path: Path) -> None:
    dossier = tmp_path / "pipewire.conf.d"
    r = _script(dossier, "--poser", tmp_path=tmp_path)
    assert r.returncode == 0, r.stderr
    pose = dossier / MODELE.name
    assert pose.read_text(encoding="utf-8") == MODELE.read_text(encoding="utf-8")
    assert "systemctl --user restart pipewire" in r.stdout  # la commande est affichée…
    assert not (tmp_path / "lances").exists()  # … jamais lancée

    r = _script(dossier, "--poser", "--micro", WEBCAM, tmp_path=tmp_path)  # la webcam à la place de la carte mère
    assert r.returncode == 0, r.stderr
    assert f'target.object = "{WEBCAM}"' in pose.read_text(encoding="utf-8")
    assert len([n for n in _fichiers(dossier) if ".conf.avant-" in n]) == 1  # l'ancienne copie est gardée

    r = _script(dossier, "--poser", tmp_path=tmp_path)  # sans --micro : le micro déjà posé est gardé
    assert "identique" in r.stdout and f'"{WEBCAM}"' in pose.read_text(encoding="utf-8")

    r = _script(dossier, "--retirer", tmp_path=tmp_path)
    assert r.returncode == 0, r.stderr
    noms = _fichiers(dossier)
    assert MODELE.name not in noms  # PipeWire ne la lit plus…
    assert any(".conf.retire-" in n for n in noms) and any(".conf.avant-" in n for n in noms)  # … rien de supprimé
    assert not (tmp_path / "lances").exists()


# ── le réglage et la source lue ──────────────────────────────────────────────────────────────────────────────────────
def test_reglage_micro_source_declare_au_schema() -> None:
    r = C.reglage("JARVIS_MIC_SOURCE")
    assert r is not None and r.id == "ecoute.micro_source" and r.type == C.TEXTE
    assert r.defaut is None and r.redemarrage  # vide : la source par défaut, comme avant


def test_source_choisie(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("JARVIS_MIC_SOURCE", raising=False)
    assert micro.source_choisie() == ""
    monkeypatch.setenv("JARVIS_MIC_SOURCE", " jarvis_aec_source ")
    assert micro.source_choisie() == "jarvis_aec_source"


PACTL = """Source Output #36
\tDriver: PipeWire
\tSource: 64
\tProperties:
\t\tapplication.name = "PipeWire ALSA [python3.12]"
\t\tapplication.process.id = "4242"
Source Output #37
\tSource: 64
\tProperties:
\t\tapplication.name = "Firefox"
\t\tapplication.process.id = "999"
Source Output #40
\tSource: 70
\tProperties:
\t\tapplication.process.id = "4242"
"""


def test_diriger_ne_deplace_que_les_flux_du_processus() -> None:
    lances: list[list[str]] = []

    def lancer(argv: list[str]) -> subprocess.CompletedProcess[str]:
        lances.append(argv)
        return subprocess.CompletedProcess(argv, 0, stdout=PACTL if argv[1] == "list" else "", stderr="")

    assert micro.flux_du_processus(PACTL, 4242) == [36, 40]
    assert micro.diriger("jarvis_aec_source", pid=4242, lancer=lancer) == 2
    assert lances[1:] == [
        ["pactl", "move-source-output", "36", "jarvis_aec_source"],
        ["pactl", "move-source-output", "40", "jarvis_aec_source"],
    ]
    lances.clear()
    assert micro.diriger("", pid=4242, lancer=lancer) == 0 and lances == []  # réglage vide : rien n'est lancé


def test_diriger_sans_pipewire_rend_zero() -> None:
    def lancer(argv: list[str]) -> subprocess.CompletedProcess[str]:
        raise FileNotFoundError("pactl")

    assert micro.diriger("jarvis_aec_source", pid=1, lancer=lancer) == 0


def test_la_voix_pipecat_dirige_son_micro(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    from jarvis_core.boucle.pipecat import service

    monkeypatch.setenv("JARVIS_VOIX_LOG_PATH", str(tmp_path / "voix.jsonl"))
    essais: list[str] = []

    def diriger(source: str, *_a: Any, **_k: Any) -> int:
        essais.append(source)
        return 1 if len(essais) >= 3 else 0  # le flux du micro s'ouvre au troisième essai

    monkeypatch.setattr(micro, "diriger", diriger)
    monkeypatch.delenv("JARVIS_MIC_SOURCE", raising=False)
    assert asyncio.run(service.diriger_micro(pause_s=0)) == 0 and essais == []  # défaut : rien ne change
    monkeypatch.setenv("JARVIS_MIC_SOURCE", "jarvis_aec_source")
    assert asyncio.run(service.diriger_micro(pause_s=0)) == 1 and essais == ["jarvis_aec_source"] * 3
