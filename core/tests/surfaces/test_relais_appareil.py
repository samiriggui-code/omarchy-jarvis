"""Failles du 17/11 : ce qu'un appareil appairé (tablette, téléphone) atteint par le relais du Core, le jeton de l'ingest
du salon (8766) et le flux de la caméra du Pi.

- le VRAI relais de la tablette (`tablette._route_reglages`, `_route_relais`) devant le VRAI serveur des Paramètres
  (`reglages_http.demarrer(0)`) : une écriture relayée (config, secrets, modules, playground) → 403, le jeton de session
  → 403, une lecture de la liste blanche → 200 ;
- défense en profondeur : même avec le jeton de session et l'origine du PC, les Paramètres refusent toute écriture
  marquée « relayée depuis un appareil » ;
- l'ingest 8766 refuse sans jeton réglé, et un mauvais jeton ;
- la caméra du Pi (`omarchy/pi-salon/jarvis_cam.py`) vérifie le jeton signé du Core avec la même clé.
Aucun service démarré à part ces serveurs locaux sur des ports libres de 127.0.0.1, aucun réseau extérieur.
"""

from __future__ import annotations

import asyncio
import http.client
import importlib.util
import json
import sys
from collections.abc import Iterator
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from jarvis_core.modules.corps.vision import camera_access
from jarvis_core.modules.satellites.android import tablette as T
from jarvis_core.modules.satellites.satellite_salon import salon_ingest as I
from jarvis_core.surfaces import reglages_http as H
from jarvis_core.surfaces.uiproxy import UI_ORIGINS

PI_CAM = Path(__file__).resolve().parents[3] / "omarchy/pi-salon/jarvis_cam.py"


@pytest.fixture
def reglages(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[int]:
    toml = tmp_path / "jarvis.toml"
    toml.write_text("", encoding="utf-8")
    monkeypatch.setenv("JARVIS_CONFIG", str(toml))
    srv = H.demarrer(0)
    yield srv.server_address[1]
    srv.shutdown()
    srv.server_close()


def appel(port: int, methode: str, chemin: str, entetes: dict[str, str] | None = None, corps: Any = None) -> int:
    c = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
    h = {"Host": f"127.0.0.1:{port}", "Origin": UI_ORIGINS[0], **(entetes or {})}
    brut = None
    if corps is not None:
        brut = json.dumps(corps).encode()
        h["Content-Type"] = "application/json"
    c.request(methode, chemin, body=brut, headers=h)
    r = c.getresponse()
    r.read()
    return r.status


# ── Le relais de l'appareil, de bout en bout ─────────────────────────────────────────────────────────────────────────
ECRITURES = (
    "/config/maison",
    "/secrets/JARVIS_SALON_TOKEN",
    "/secrets/JARVIS_SALON_TOKEN/tester",
    "/modules/meteo",
    "/modules/tester",
    "/playground",
    "/experts/dev",
    "/personas/prof",
    "/appareils/tablette-1",
    "/diagnostic",
)


def _par_le_relais(port_reglages: int, monkeypatch: pytest.MonkeyPatch, requetes: list[tuple[str, str]]) -> list[int]:
    """Monte les routes /reglages et /relais de tablette.py (appareil appairé simulé) devant les Paramètres réels."""
    from aiohttp import ClientSession, web

    monkeypatch.setattr(T, "_autorise", lambda req: True)
    monkeypatch.setattr(T, "reconnaitre", lambda jeton: {"id": "tablette-1"})
    monkeypatch.setattr(T, "REGLAGES_LOCAL", f"http://127.0.0.1:{port_reglages}")
    monkeypatch.setattr(T, "RELAIS_LOCAL", f"http://127.0.0.1:{port_reglages}")

    async def scenario() -> list[int]:
        app = web.Application()
        app.router.add_route("*", "/relais/{chemin:.*}", T._route_relais)
        app.router.add_route("*", "/reglages/{chemin:.*}", T._route_reglages)
        coureur = web.AppRunner(app, access_log=None)
        await coureur.setup()
        site = web.TCPSite(coureur, "127.0.0.1", 0)
        await site.start()
        port = site._server.sockets[0].getsockname()[1]  # type: ignore[union-attr]
        codes = []
        try:
            async with ClientSession() as s:
                for methode, chemin in requetes:
                    # L'appareil tente même de se faire passer pour le PC : jeton et marque à lui.
                    h = {"X-Jarvis-Jeton": H.jeton(), "X-Jarvis-Tablette": "", "Content-Type": "application/json"}
                    async with s.request(methode, f"http://127.0.0.1:{port}{chemin}", headers=h, data=b"{}") as r:
                        codes.append(r.status)
        finally:
            await coureur.cleanup()
        return codes

    return asyncio.run(scenario())


def test_ecriture_relayee_refusee(reglages: int, monkeypatch: pytest.MonkeyPatch) -> None:
    codes = _par_le_relais(reglages, monkeypatch, [("POST", f"/reglages{c}") for c in ECRITURES])
    assert codes == [403] * len(ECRITURES)


def test_lectures_relayees(reglages: int, monkeypatch: pytest.MonkeyPatch) -> None:
    codes = _par_le_relais(
        reglages,
        monkeypatch,
        [
            ("GET", "/reglages/foyer"),
            ("GET", "/reglages/experts"),
            ("GET", "/reglages/personas"),
            ("GET", "/reglages/personas/prof"),
            ("GET", "/reglages/config/jeton"),
            ("GET", "/reglages/micros"),
            ("PUT", "/reglages/config"),
            ("DELETE", "/reglages/foyer"),
            ("GET", "/reglages/experts/../config/jeton"),
            ("POST", "/relais/lang"),
            ("GET", "/relais/autre"),
        ],
    )
    assert codes == [200, 200, 200, 200, 403, 403, 403, 403, 403, 403, 403]


def test_listes_blanches() -> None:
    assert T.reglages_admis("GET", "/config") and T.reglages_admis("GET", "/experts/dev/avatar.png")
    assert T.reglages_admis("GET", "/personas") and T.reglages_admis("GET", "/personas/prof")
    assert not T.reglages_admis("POST", "/personas/prof") and not T.reglages_admis("GET", "/personas/../config/jeton")
    assert not T.reglages_admis("GET", "/config/jeton") and not T.reglages_admis("POST", "/config")
    assert not any(T.reglages_admis("GET", c) for c in ("/secrets/X", "/playground", "/maison/etats", "/micros"))
    assert T.relais_admis("GET", "/meteo/maison.json") and T.relais_admis("GET", "/shot/cam-1.png")
    assert not T.relais_admis("POST", "/meteo/maison.json") and not T.relais_admis("GET", "/../config/jeton")


# ── Défense en profondeur dans les Paramètres ────────────────────────────────────────────────────────────────────────
@pytest.mark.parametrize("chemin", ECRITURES)
def test_parametres_refusent_toute_ecriture_marquee(reglages: int, chemin: str) -> None:
    marque = {H.ENTETE_APPAREIL: "tablette-1", "X-Jarvis-Jeton": H.jeton()}
    assert appel(reglages, "POST", chemin, marque, {"actif": False}) == 403


def test_parametres_lecture_marquee(reglages: int) -> None:
    assert appel(reglages, "GET", "/config/jeton", {H.ENTETE_APPAREIL: "tablette-1"}) == 403
    assert appel(reglages, "GET", "/foyer", {H.ENTETE_APPAREIL: "tablette-1"}) == 200
    assert appel(reglages, "GET", "/config/jeton") == 200  # le PC, lui, lit toujours son jeton


# ── L'ingest du salon (8766) ─────────────────────────────────────────────────────────────────────────────────────────
@pytest.fixture
def ingest(monkeypatch: pytest.MonkeyPatch) -> Iterator[int]:
    boucle = asyncio.new_event_loop()
    srv = I.start_salon_ingest(boucle, lambda d: asyncio.sleep(0, {"ok": True}), host="127.0.0.1", port=0)
    yield srv.server_address[1]
    srv.shutdown()
    srv.server_close()
    boucle.close()


def test_ingest_sans_jeton_regle_refuse(ingest: int, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("JARVIS_SALON_TOKEN", raising=False)
    assert not I.jeton_valide("Bearer ", "")
    assert appel(ingest, "GET", "/v1/devices") == 403
    assert appel(ingest, "POST", "/v1/salon/utterance.json", corps={}) == 403
    assert appel(ingest, "GET", "/health") == 200


def test_ingest_mauvais_jeton_refuse(ingest: int, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("JARVIS_SALON_TOKEN", "jeton-de-test-salon")
    assert appel(ingest, "GET", "/v1/devices", {"Authorization": "Bearer faux"}) == 401
    assert appel(ingest, "GET", "/v1/devices", {"X-Jarvis-Salon-Token": "faux"}) == 401
    assert appel(ingest, "GET", "/v1/devices", {"Authorization": "Bearer jeton-de-test-salon"}) == 503  # admis
    assert appel(ingest, "GET", "/v1/devices", {"X-Jarvis-Salon-Token": "jeton-de-test-salon"}) == 503


# ── La caméra du Pi ──────────────────────────────────────────────────────────────────────────────────────────────────
def _pi_cam(monkeypatch: pytest.MonkeyPatch, jeton_salon: str) -> ModuleType:
    monkeypatch.delenv("JARVIS_CAMERA_TOKEN_SECRET", raising=False)
    monkeypatch.setenv("JARVIS_SALON_TOKEN", jeton_salon)
    spec = importlib.util.spec_from_file_location("jarvis_cam_pi", PI_CAM)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_camera_du_pi_verifie_le_jeton_signe_du_core(monkeypatch: pytest.MonkeyPatch) -> None:
    cam = _pi_cam(monkeypatch, "jeton-de-test-salon")
    jeton = camera_access.mint_camera_token(cam.DEVICE_ID, ttl_s=60)
    assert cam.jeton_signe_valide(cam.DEVICE_ID, jeton)
    assert not cam.jeton_signe_valide("autre-appareil", camera_access.mint_camera_token("autre-appareil"))
    assert not cam.jeton_signe_valide(cam.DEVICE_ID, jeton[:-1] + ("0" if jeton[-1] != "0" else "1"))
    assert not cam.jeton_signe_valide(cam.DEVICE_ID, "1.abc")  # expiré
    assert cam.jeton_salon_valide("Bearer jeton-de-test-salon") and not cam.jeton_salon_valide("Bearer faux")


def test_camera_du_pi_sans_jeton_refuse_tout(monkeypatch: pytest.MonkeyPatch) -> None:
    cam = _pi_cam(monkeypatch, "")
    assert not cam.jeton_salon_valide("Bearer ") and not cam.jeton_salon_valide("", "")
    jeton = camera_access.mint_camera_token(cam.DEVICE_ID, ttl_s=60)  # repli de développement du Core
    assert not cam.jeton_signe_valide(cam.DEVICE_ID, jeton)
