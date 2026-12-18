"""La commande `jarvis` (chantier « Jarvis structuré », étape 11) : `jarvis_core/cli.py`.

- `etat` lit systemd (sortie de `systemctl show` simulée), les ports (table simulée) et les fichiers ; rien ne démarre ;
- `verifier` enchaîne make verifier et phase0, même après un échec, et le bilan le dit ;
- `config valider` repère clés inconnues, valeurs hors bornes, modules inconnus ou essentiels coupés, serveurs MCP mal
  écrits ; `config get/set` passent par le schéma (un réglage verrouillé est refusé) ;
- `init` est à blanc par défaut et ne touche jamais un dossier existant ;
- `run` refuse quand le service jarvis-core tourne (le Core n'est jamais démarré ici : le démarreur est simulé).
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path
from typing import Any

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from jarvis_core import cli
from jarvis_core.socle.config import config
from jarvis_core.socle.registre import modules as M
from jarvis_core.socle.registre import modules_sante as S

CORE = Path(__file__).resolve().parents[1]
DEPOT = CORE.parent


def _show(**etats: tuple[str, str, str]) -> str:
    """Une fausse sortie de `systemctl --user show` : {unité: (LoadState, ActiveState, UnitFileState)}."""
    return (
        "\n\n".join(f"Id={u}\nLoadState={c}\nActiveState={a}\nUnitFileState={f}" for u, (c, a, f) in etats.items())
        + "\n"
    )


@pytest.fixture
def isole(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Un jarvis.toml et des automatisations à part ; aucun secret lu ; la config de la machine n'est pas chargée."""
    monkeypatch.setenv("JARVIS_CONFIG", str(tmp_path / "jarvis.toml"))
    monkeypatch.setenv("JARVIS_AUTOMATISATIONS_DIR", str(tmp_path / "automatisations"))
    for r in config.SCHEMA:  # `config set` pose la variable : elle sera remise comme avant le test
        monkeypatch.setenv(r.env, os.environ.get(r.env, ""))
    monkeypatch.setattr(S, "besoins", lambda _c: {"manquants": [], "liste": [], "options_manquantes": []})
    monkeypatch.setattr(cli, "preparer_config", lambda env_fichier=None: None)
    return tmp_path


def test_unites_attendues_lues_dans_le_depot() -> None:
    unites = cli.unites_attendues()
    assert "jarvis-core.service" in unites
    assert all((DEPOT / "omarchy/systemd" / u).is_file() for u in unites)


def test_etat_services_simule() -> None:
    sortie = _show(
        **{
            "jarvis-core.service": ("loaded", "active", "enabled"),
            "jarvis-voix-pipecat.service": ("not-found", "inactive", ""),
        }
    )
    lignes = cli.etat_services(
        ["jarvis-core.service", "jarvis-voix-pipecat.service", "jarvis-x.service"], lambda args: sortie
    )
    par = {x["unite"]: x for x in lignes}
    assert par["jarvis-core.service"] == {
        "unite": "jarvis-core.service",
        "installee": "oui",
        "actif": "active",
        "au_demarrage": "enabled",
    }
    assert par["jarvis-voix-pipecat.service"]["installee"] == "non"
    assert par["jarvis-x.service"]["actif"] == "inconnu"


def test_etat_complet_sans_rien_demarrer(isole: Path) -> None:
    appels: list[list[str]] = []

    def systemctl(args: Any) -> str:
        appels.append(list(args))
        return _show(**{u: ("loaded", "inactive", "disabled") for u in cli.unites_attendues()})

    e = cli.collecter(systemctl, ecoute={8768})
    assert all(a[0] == "show" for a in appels)  # seulement lire
    assert not any("erreur" in v for v in e.values() if isinstance(v, dict)), e
    ports = {p["port"]: p["ouvert"] for p in e["ports"]}
    assert ports[8768] is True and ports[8767] is False
    assert e["reglages"]["existe"] is False
    assert e["reglages"]["cles"]["voix.moteur"] == {"valeur": "classique", "source": "defaut"}
    assert e["experts"]["allumes"] is False and e["experts"]["experts"]
    assert e["automatisations"] == {
        "allumees": False,
        "fichier": str(isole / "automatisations"),
        "total": 0,
        "actives": 0,
    }
    assert e["modules"]["total"] == len(M.modules())
    texte = cli.afficher(e)
    for titre in ("Services", "Ports", "Réglages", "Modules", "Connexions", "Experts", "Automatisations"):
        assert titre in texte
    assert not (isole / "jarvis.toml").exists()


def test_etat_partie_illisible(isole: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    def casse() -> None:
        raise RuntimeError("boum")

    monkeypatch.setattr(cli, "etat_experts", casse)
    e = cli.collecter(lambda a: "", ecoute=False)
    assert e["experts"] == {"erreur": "RuntimeError : boum"}
    assert all(p["ouvert"] is None for p in e["ports"])
    assert "Experts : illisible" in cli.afficher(e)


def test_main_etat_json(isole: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    monkeypatch.setattr(cli, "collecter", lambda: {"modules": {"total": 1}})
    assert cli.main(["etat", "--json"]) == 0
    assert json.loads(capsys.readouterr().out) == {"modules": {"total": 1}}


def test_verifier_enchaine_et_bilan(capsys: pytest.CaptureFixture[str]) -> None:
    lances: list[tuple[list[str], Path | None]] = []

    def lancer(argv: Any, cwd: Path | None) -> int:
        lances.append((list(argv), cwd))
        return 1 if argv[0] == "make" else 0

    assert cli.verifier(lies=True, lancer=lancer) == 1
    assert [a[-1] for a, _ in lances] == ["verifier", "phase0", "--lies"]
    assert all(cwd == cli.CORE for _, cwd in lances)
    assert "ROUGE  make verifier" in capsys.readouterr().out
    assert cli.verifier(lancer=lambda a, c: 0) == 0


def test_config_valider(tmp_path: Path) -> None:
    essentiel = next(iter(M.ESSENTIELS))
    autre = next(m.module for m in M.modules() if m.module not in M.ESSENTIELS)
    f = tmp_path / "jarvis.toml"
    f.write_text(
        f'[voix]\nmoteur = "pipecat"\n[modules]\n{autre} = false\n',
        encoding="utf-8",
    )
    assert cli.valider_fichier(f) == []
    f.write_text(
        '[voix]\nmoteur = "turbo"\ninconnue = 1\n[nulle_part]\nx = 1\n'
        f'[modules]\n{essentiel} = false\nfantome = true\n{autre} = "oui"\n'
        '[[mcp.serveur]]\nnom = "x"\n',
        encoding="utf-8",
    )
    erreurs = cli.valider_fichier(f)
    attendus = (
        "voix.moteur",
        "voix.inconnue",
        "[nulle_part]",
        f"modules.{essentiel}",
        "modules.fantome",
        f"modules.{autre}",
        "mcp :",
    )
    for debut in attendus:
        assert any(e.startswith(debut) for e in erreurs), (debut, erreurs)
    assert cli.valider_fichier(tmp_path / "absent.toml")[0].endswith(
        "absent (les défauts et l'environnement s'appliquent)"
    )


def test_config_get_set(isole: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert cli.main(["config", "get", "voix.moteur"]) == 0
    assert "classique" in capsys.readouterr().out
    assert cli.main(["config", "set", "voix.moteur", "pipecat"]) == 0
    assert "prochain démarrage" in capsys.readouterr().out
    assert 'moteur = "pipecat"' in (isole / "jarvis.toml").read_text(encoding="utf-8")
    assert cli.main(["config", "set", "voix.moteur", "turbo"]) == 1
    verrou = next(r for r in config.SCHEMA if r.verrou)
    assert cli.main(["config", "set", verrou.id, "1"]) == 1
    assert "verrouillé" in capsys.readouterr().err
    assert cli.main(["config", "get", "pas.un_reglage"]) == 2
    assert cli.main(["config", "valider"]) == 0


def test_init_a_blanc_puis_creer(tmp_path: Path) -> None:
    (tmp_path / ".config/jarvis").mkdir(parents=True, mode=0o755)
    sortie = cli.init(tmp_path)
    assert dict((d.relative_to(tmp_path).as_posix(), s) for d, s in sortie)[".config/jarvis"] == "existe"
    assert sum(1 for _, s in sortie if s == "à créer") == len(cli.DOSSIERS) - 1
    assert not (tmp_path / ".local").exists()
    cli.init(tmp_path, creer=True)
    for rel, _ in cli.DOSSIERS:
        assert (tmp_path / rel).is_dir()
    assert (tmp_path / ".local/state/jarvis").stat().st_mode & 0o777 == 0o700
    assert (tmp_path / ".config/jarvis").stat().st_mode & 0o777 == 0o755  # l'existant n'est pas touché
    assert all(s == "existe" for _, s in cli.init(tmp_path))


def test_run_refuse_si_le_service_tourne(capsys: pytest.CaptureFixture[str]) -> None:
    demarre: list[bool] = []
    actif = lambda a: _show(**{cli.SERVICE_CORE: ("loaded", "active", "enabled")})  # noqa: E731
    arrete = lambda a: _show(**{cli.SERVICE_CORE: ("loaded", "inactive", "enabled")})  # noqa: E731
    assert cli.lancer_core(systemctl=actif, demarrer=lambda: demarre.append(True)) == 1
    assert not demarre and "tourne déjà" in capsys.readouterr().err
    assert cli.lancer_core(systemctl=arrete, demarrer=lambda: demarre.append(True)) == 0
    assert cli.lancer_core(force=True, systemctl=actif, demarrer=lambda: demarre.append(True)) == 0
    assert demarre == [True, True]


def test_run_passe_par_lancer_core(monkeypatch: pytest.MonkeyPatch) -> None:
    vus: list[bool] = []

    def lancer(force: bool = False) -> int:
        vus.append(force)
        return 0

    monkeypatch.setattr(cli, "lancer_core", lancer)
    assert cli.main(["run", "--force"]) == 0
    assert vus == [True]


def test_installer_par_la_commande(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert cli.main(["installer", "--cible", str(tmp_path)]) == 0
    assert "à blanc" in capsys.readouterr().out
    assert list(tmp_path.iterdir()) == []


def test_lanceur_bash_connait_les_commandes() -> None:
    texte = (DEPOT / "omarchy/bin/jarvis").read_text(encoding="utf-8")
    assert "-m jarvis_core.cli" in texte
    for cmd in ("etat", "verifier", "config", "init", "installer", "run"):
        assert cmd in texte
