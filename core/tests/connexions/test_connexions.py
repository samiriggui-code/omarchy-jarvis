"""Le registre des connexions (étape 7 du chantier « Jarvis structuré ») : `socle/registre/connexions.py`.

- chaque dossier de `connexions/` a son manifeste, cohérent (secrets, réglages, sondes, modules cités existent) ;
- une connexion n'importe jamais un module (zéro métier, zéro outil du cerveau) ;
- `etat_connexions()` (page Paramètres) les liste toutes, sans valeur de secret, et l'API `/connexions` la rend ;
- un manifeste mal écrit est signalé sans faire tomber le registre ;
- les clients déplacés s'importent à leur nouvelle place, et les anciennes places n'existent plus (aucun renvoi).
"""

from __future__ import annotations

import ast
import importlib
import sys
from pathlib import Path
from typing import Any

import pytest

CORE = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(CORE))

from jarvis_core.socle.config import secrets  # noqa: E402
from jarvis_core.socle.registre import connexions as C  # noqa: E402
from jarvis_core.socle.registre import modules as M  # noqa: E402

RACINE = C.RACINE


class _CoffreVide:
    nom = "coffre de test"

    def lire(self, _nom: str) -> None:
        return None


@pytest.fixture(autouse=True)
def _sans_trousseau(monkeypatch: pytest.MonkeyPatch) -> None:
    """Aucun test ne lit le vrai trousseau ni les secrets de l'environnement."""
    monkeypatch.setattr(secrets, "coffre", lambda: _CoffreVide())
    for nom in secrets.NOMS:
        monkeypatch.delenv(nom, raising=False)


def test_chaque_dossier_a_son_manifeste_coherent() -> None:
    dossiers = sorted(p.name for p in RACINE.iterdir() if p.is_dir() and not p.name.startswith(("_", ".")))
    assert dossiers == sorted(c.id for c in C.connexions())
    assert C.verifier() == []
    assert "mcp" in dossiers


def test_le_registre_des_modules_verifie_aussi_les_connexions(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(C, "verifier", lambda: ["connexion x : faute"])
    assert "connexion x : faute" in M.verifier()


def _imports(fichier: Path) -> list[str]:
    arbre = ast.parse(fichier.read_text(encoding="utf-8"))
    vus: list[str] = []
    for n in ast.walk(arbre):
        if isinstance(n, ast.ImportFrom) and n.module:
            vus.append(n.module)
        elif isinstance(n, ast.Import):
            vus += [a.name for a in n.names]
    return vus


def test_une_connexion_n_importe_aucun_module_ni_outil() -> None:
    fautes = [
        f"{f.relative_to(CORE)} : {i}"
        for f in RACINE.rglob("*.py")
        if "tests" not in f.parts
        for i in _imports(f)
        if i.startswith("jarvis_core.modules") or i == "claude_agent_sdk"
    ]
    assert fautes == []


@pytest.mark.parametrize(
    ("nouveau", "ancien"),
    [
        ("jarvis_core.connexions.omarchy.hypr", "jarvis_core.modules.bureau.omarchy.hypr"),
        ("jarvis_core.connexions.elevenlabs.client", "jarvis_core.voice.elevenlabs"),
        ("jarvis_core.connexions.cursor.client", "jarvis_core.modules.dev.sessions.cursor_agents"),
        ("jarvis_core.connexions.mail.client", ""),
        ("jarvis_core.connexions.agenda.client", ""),
        ("jarvis_core.connexions.freebox.client", ""),
        ("jarvis_core.connexions.adb.client", ""),
        ("jarvis_core.connexions.mcp.client", ""),
    ],
)
def test_clients_a_leur_place_sans_renvoi(nouveau: str, ancien: str) -> None:
    importlib.import_module(nouveau)
    if ancien:
        with pytest.raises(ModuleNotFoundError):
            importlib.import_module(ancien)


def test_les_outils_utilisent_le_client_de_la_connexion() -> None:
    """Le code déplacé n'existe qu'une fois : l'outil appelle la fonction du client (même objet)."""
    from jarvis_core.connexions.adb import client as adb
    from jarvis_core.connexions.agenda import client as agenda
    from jarvis_core.connexions.freebox import client as freebox
    from jarvis_core.connexions.mail import client as mail
    from jarvis_core.modules.communication.messages import mail_tools
    from jarvis_core.modules.maison.cinema import freebox_tools
    from jarvis_core.modules.satellites.android import android_tools

    assert mail_tools._imap is mail._imap and mail_tools._send is mail._send and mail_tools._events is agenda._events
    assert freebox_tools._api is freebox._api and freebox_tools.FreeboxErreur is freebox.FreeboxErreur
    assert android_tools._adb is adb._adb
    assert not hasattr(freebox_tools, "_jeton") and not hasattr(android_tools, "adb_bin")


def test_etat_connexions_pour_parametres(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    (tmp_path / "jarvis.toml").write_text("", encoding="utf-8")
    monkeypatch.setenv("JARVIS_CONFIG", str(tmp_path / "jarvis.toml"))  # pas le jarvis.toml de la machine
    etats = {c["connexion"]: c for c in C.etat_connexions()}
    assert set(etats) == {c.id for c in C.connexions()}
    el = etats["elevenlabs"]
    assert el["secrets"] == ["ELEVENLABS_API_KEY"]
    assert el["sante"]["etat"] == "non configuré"  # aucun secret dans ce test
    assert {m["module"] for m in etats["freebox"]["modules"]} == {"cinema", "reseau"}
    assert etats["mcp"]["details"] == {"serveurs": [], "erreurs": []}  # aucun serveur par défaut
    for c in etats.values():
        for b in c["sante"]["besoins"]["liste"]:
            assert set(b) == {"genre", "nom", "libelle", "ok", "requis"}  # jamais une valeur


def test_tester_une_connexion_sonde_sans_lever(monkeypatch: pytest.MonkeyPatch) -> None:
    import asyncio

    from jarvis_core.socle.registre import modules_sante as S

    vues: list[str] = []

    def sonde(s: str) -> dict[str, Any]:
        vues.append(s)
        return {"sonde": s, "ok": False, "detail": "absent", "ms": 0}

    monkeypatch.setattr(S, "_sonder", sonde)
    r = asyncio.run(C.tester("omarchy"))
    assert vues == list(C.connexion("omarchy").sondes) and r["etat"] == "en panne"  # type: ignore[union-attr]
    assert C.etat("omarchy")["etat"] == "en panne"
    with pytest.raises(KeyError):
        C.etat("inconnue")


def test_manifeste_mal_ecrit_signale(tmp_path: Path) -> None:
    (tmp_path / "bonne").mkdir()
    (tmp_path / "bonne" / "connexion.toml").write_text(
        '[connexion]\nid = "bonne"\nnom = "Bonne"\ndescription = "Une connexion."\n', encoding="utf-8"
    )
    (tmp_path / "sans").mkdir()
    (tmp_path / "autre").mkdir()
    (tmp_path / "autre" / "connexion.toml").write_text(
        '[connexion]\nid = "pas_autre"\nnom = "X"\ndescription = "X"\n', encoding="utf-8"
    )
    (tmp_path / "cle").mkdir()
    (tmp_path / "cle" / "connexion.toml").write_text(
        '[connexion]\nid = "cle"\nnom = "X"\ndescription = "X"\nouille = 1\n[besoins]\nmodules = ["memoire"]\n',
        encoding="utf-8",
    )
    lues, erreurs = C.charger(tmp_path)
    assert [c.id for c in lues] == ["bonne", "cle"]
    texte = " | ".join(erreurs)
    assert "sans : connexion.toml absent" in texte
    assert "déclare l'id « pas_autre »" in texte
    assert "clés inconnues [connexion] ouille" in texte
    assert "ne dépend d'aucun module" in texte


def test_api_parametres_rend_les_connexions() -> None:
    import json
    import threading
    import urllib.request

    from jarvis_core.surfaces import reglages_http

    serveur = reglages_http._Serveur(("127.0.0.1", 0), reglages_http._Gestion)  # sans jeton ni état du Core
    fil = threading.Thread(target=serveur.serve_forever, daemon=True)
    fil.start()
    try:
        port = serveur.server_address[1]
        req = urllib.request.Request(
            f"http://127.0.0.1:{port}/connexions",
            headers={"Host": f"127.0.0.1:{port}", "Origin": reglages_http.UI_ORIGINS[0]},
        )
        with urllib.request.urlopen(req, timeout=10) as r:
            data = json.loads(r.read())
    finally:
        serveur.shutdown()
    assert {c["connexion"] for c in data["connexions"]} == {c.id for c in C.connexions()}
