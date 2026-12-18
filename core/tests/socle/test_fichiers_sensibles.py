"""Les fichiers de secrets fermés aux outils de lecture intégrés (brique B8 du moteur) :
`socle/securite/fichiers_sensibles.py`, branché dans `garde.crochet`, `brain/missions.py` et `socle/moteur/agent_sdk.py`.

- coupé par défaut : les missions gardent leurs 14 règles d'avant, le cerveau principal n'en a aucune, la garde ne
  vérifie rien de plus ;
- allumé : les règles en plus pour les missions et le cerveau principal ; la garde refuse Read, Glob et Grep sur un
  fichier ou un dossier de secrets, écrit tel quel, en relatif, avec « .. », ou atteint par un lien symbolique ;
- un fichier ordinaire passe toujours ;
- un fichier de règles illisible ne retire jamais les règles d'avant.
Les règles sont lues dans le module, jamais recopiées ; les liens symboliques sont de vrais liens dans un dossier jetable.
"""

from __future__ import annotations

import asyncio
import sys
from pathlib import Path
from typing import Any

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from jarvis_core.socle.securite import critique, garde, owner_gate
from jarvis_core.socle.securite import fichiers_sensibles as F
from jarvis_core.socle.util import _proc

G = garde
TOUT = F.TOUJOURS.plus(F.EN_PLUS)


@pytest.fixture(autouse=True)
def _propre(monkeypatch: pytest.MonkeyPatch) -> Any:
    monkeypatch.setattr(_proc, "_child", lambda: False)
    monkeypatch.delenv("JARVIS_FICHIERS_SENSIBLES", raising=False)
    monkeypatch.delenv("JARVIS_AGENT_READ_FILES", raising=False)
    critique.reset()
    owner_gate.reset()
    G.reset()
    yield
    G.reset()


@pytest.fixture
def allume(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("JARVIS_FICHIERS_SENSIBLES", "1")


@pytest.fixture
def maison(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Un dossier personnel jetable, avec une clé, un fichier d'environnement et un document ordinaire."""
    m = tmp_path / "maison"
    (m / ".ssh").mkdir(parents=True)
    (m / ".ssh/config").write_text("Host exemple\n", encoding="utf-8")
    (m / "Projects/appli").mkdir(parents=True)
    (m / "Projects/appli/.env").write_text("CLE=valeur-de-test\n", encoding="utf-8")
    (m / "Projects/appli/notes.md").write_text("rien de secret\n", encoding="utf-8")
    (m / "Documents").mkdir()
    monkeypatch.setenv("HOME", str(m))
    return m


def refus(outil: str, args: dict[str, Any]) -> str:
    """La raison rendue par le vrai crochet de la garde, « » si l'appel passe."""
    r = asyncio.run(G.crochet()({"tool_name": outil, "tool_input": args}, None, None))
    return str(r["hookSpecificOutput"]["permissionDecisionReason"]) if r else ""


# ── Coupé par défaut : comme avant ────────────────────────────────────────────────────────────────────────────────────
def test_coupe_la_garde_ne_verifie_rien_de_plus(maison: Path) -> None:
    assert not F.actif()
    assert refus("Read", {"file_path": str(maison / ".ssh/config")}) == ""


def test_coupe_les_missions_gardent_leurs_regles_d_avant() -> None:
    from jarvis_core.brain import missions

    plancher = set(F.regles_sdk(F.Regles()))  # les 14 règles historiques, écrites dans le code
    assert set(F.regles_sdk()) == plancher == set(missions.lectures_interdites())
    opts = missions.options_mission(missions.Mission(id="t", titre="essai", consigne="rien"))
    assert plancher <= set(opts.disallowed_tools)
    assert set(missions.CLAUDE_CODE_INTERDITS) <= set(opts.disallowed_tools), "les autres refus n'ont pas bougé"


def test_coupe_le_cerveau_principal_n_a_aucune_regle(monkeypatch: pytest.MonkeyPatch) -> None:
    from jarvis_core.socle.moteur import agent_sdk

    monkeypatch.setenv("JARVIS_AGENT_READ_FILES", "1")
    assert not agent_sdk.AgentBrain()._options("consigne").disallowed_tools


# ── Allumé : les règles données au SDK ────────────────────────────────────────────────────────────────────────────────
def test_allume_les_missions_recoivent_les_regles_en_plus(allume: None) -> None:
    from jarvis_core.brain import missions

    opts = missions.options_mission(missions.Mission(id="t", titre="essai", consigne="rien"))
    assert set(F.regles_sdk(TOUT)) <= set(opts.disallowed_tools)
    assert len(F.regles_sdk(TOUT)) > len(F.regles_sdk(F.TOUJOURS))


def test_allume_le_cerveau_principal_recoit_les_regles(allume: None, monkeypatch: pytest.MonkeyPatch) -> None:
    from jarvis_core.socle.moteur import agent_sdk

    assert not agent_sdk.AgentBrain()._options("consigne").disallowed_tools, "sans lecture libre : rien à fermer"
    monkeypatch.setenv("JARVIS_AGENT_READ_FILES", "1")
    opts = agent_sdk.AgentBrain()._options("consigne")
    assert set(opts.disallowed_tools) == set(F.regles_sdk(TOUT))
    assert {"Read", "Glob", "Grep"} <= set(opts.allowed_tools)


def test_forme_des_regles_sdk() -> None:
    r = F.Regles(dossiers=("a/b",), exacts=("c/d.json",), noms=("*.x",))
    assert F.regles_sdk(r) == ("Read(~/a/b/**)", "Read(~/c/d.json)", "Read(**/*.x)")


# ── Allumé : la garde ─────────────────────────────────────────────────────────────────────────────────────────────────
def test_lecture_d_un_secret_refusee(allume: None, maison: Path) -> None:
    assert refus("Read", {"file_path": str(maison / ".ssh/config")}) == F.TEXTE_REFUS.format(chemin="config")
    assert refus("Read", {"file_path": str(maison / "Projects/appli/.env")})
    assert refus("Read", {"file_path": "~/.ssh/config"}), "le tilde est compris"
    assert refus("Read", {"file_path": ".ssh/config"}), "un chemin relatif part du dossier personnel"
    assert refus("Read", {"file_path": str(maison / "Documents/../.ssh/config")}), "« .. » ne contourne rien"


@pytest.mark.parametrize("outil", sorted(F.LECTEURS - {"Read"}))
def test_recherche_dans_un_dossier_de_secrets_refusee(allume: None, maison: Path, outil: str) -> None:
    assert refus(outil, {"pattern": "Host", "path": str(maison / ".ssh")})
    assert refus(outil, {"pattern": "CLE", "path": str(maison / "Projects/appli/.env")})
    assert refus(outil, {"pattern": "rien", "path": str(maison / "Projects/appli")}) == ""


def test_fichier_ordinaire_passe(allume: None, maison: Path) -> None:
    assert refus("Read", {"file_path": str(maison / "Projects/appli/notes.md")}) == ""
    assert refus("Read", {"file_path": str(maison / "Documents/absent.txt")}) == "", (
        "un fichier absent n'est pas un secret"
    )
    assert refus("WebSearch", {"query": ".env id_rsa"}) == "", "seuls les outils qui lisent le disque sont concernés"


@pytest.mark.parametrize("nom", ["prod.env", "coffre.kdbx", "id_ecdsa", "client_secret_123.json", "certificat.PEM"])
def test_noms_en_plus(allume: None, maison: Path, nom: str) -> None:
    assert refus("Read", {"file_path": str(maison / "Projects/appli" / nom)})


@pytest.mark.parametrize("nom", ["environnement.md", "cle.txt", "idees.md", "secrets.py", "tokens.ts"])
def test_noms_ordinaires(allume: None, maison: Path, nom: str) -> None:
    """Du code ou des notes dont le nom ressemble : lus. (L'outil lire_fichier a sa propre liste, plus large.)"""
    assert refus("Read", {"file_path": str(maison / "Projects/appli" / nom)}) == ""


# ── Les liens symboliques ─────────────────────────────────────────────────────────────────────────────────────────────
def test_lien_vers_un_secret_refuse(allume: None, maison: Path) -> None:
    lien = maison / "Documents/notes.txt"
    lien.symlink_to(maison / ".ssh/config")
    assert refus("Read", {"file_path": str(lien)}), "un nom anodin qui mène à une clé"


def test_dossier_lie_refuse(allume: None, maison: Path) -> None:
    (maison / "Documents/raccourci").symlink_to(maison / ".ssh", target_is_directory=True)
    assert refus("Read", {"file_path": str(maison / "Documents/raccourci/config")})
    assert refus("Grep", {"pattern": "Host", "path": str(maison / "Documents/raccourci")})


def test_chaine_de_liens_refusee(allume: None, maison: Path) -> None:
    a, b = maison / "Documents/a.txt", maison / "Documents/b.txt"
    b.symlink_to(maison / "Projects/appli/.env")
    a.symlink_to(b)
    assert refus("Read", {"file_path": str(a)})


def test_lien_en_boucle_ne_casse_rien(allume: None, maison: Path) -> None:
    a, b = maison / "Documents/a", maison / "Documents/b"
    a.symlink_to(b)
    b.symlink_to(a)
    assert refus("Read", {"file_path": str(a)}) == ""


# ── Les règles en données ─────────────────────────────────────────────────────────────────────────────────────────────
def test_fichier_livre() -> None:
    toujours, en_plus = F.charger()
    assert F.Regles().plus(toujours) == F.TOUJOURS == F.Regles(), "« toujours » = exactement les règles d'avant"
    assert en_plus == F.EN_PLUS and en_plus.dossiers and en_plus.exacts and en_plus.noms


@pytest.mark.parametrize(
    "contenu",
    [
        "ceci n'est pas du toml",
        "[inconnue]\ntoujours = []\n",
        "[noms]\ntoujours = [3]\n",
        '[dossiers]\ntoujours = ["/etc"]\n',
        '[dossiers]\nen_plus = ["../ailleurs"]\n',
    ],
)
def test_fichier_faux_ne_retire_rien(tmp_path: Path, contenu: str) -> None:
    f = tmp_path / "regles.toml"
    f.write_text(contenu, encoding="utf-8")
    with pytest.raises(ValueError):
        F.charger(f)
    toujours, en_plus = F._regles_ou_plancher(f)
    assert toujours == F.Regles() and en_plus == F.Regles((), (), ())


def test_fichier_qui_retire_une_regle_ne_la_retire_pas(tmp_path: Path) -> None:
    """Un fichier valide mais plus court que les règles d'avant : le plancher du code tient."""
    f = tmp_path / "regles.toml"
    f.write_text('[noms]\ntoujours = ["*.pem"]\n', encoding="utf-8")
    toujours, _ = F._regles_ou_plancher(f)
    assert set(F.regles_sdk(F.Regles())) <= set(F.regles_sdk(toujours))


def test_reglage_declare() -> None:
    from jarvis_core.socle.config import config as C

    r = C.reglage("securite.fichiers_sensibles")
    assert r is not None and r.env == "JARVIS_FICHIERS_SENSIBLES" and r.defaut is False
