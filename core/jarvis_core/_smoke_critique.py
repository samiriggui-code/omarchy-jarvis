"""Smoke — actions critiques (`socle/securite/critique.py`, cahier des charges §5.3) : voix ET visage, jamais à distance.

Sans caméra, sans réseau, sans appareil : l'iLO, le Pi, Home Assistant, la Freebox et le moteur de visages sont
remplacés par des doublures. Rien n'est écrit hors d'un dossier temporaire.

    cd core && python -m jarvis_core._smoke_critique
"""
from __future__ import annotations

import asyncio
import logging
import os
import sys
import tempfile
import time
from pathlib import Path

for _stream in (sys.stdout, sys.stderr):
    if hasattr(_stream, "reconfigure"):
        _stream.reconfigure(encoding="utf-8", errors="replace")

FAILS: list[str] = []
TMP = Path(tempfile.mkdtemp(prefix="jarvis-critique-"))


def check(label: str, ok: bool, detail: str = "") -> None:
    print(("  OK  " if ok else "  ÉCHEC ") + label + (f" ({detail[:200]})" if detail and not ok else ""))
    if not ok:
        FAILS.append(label)


def _txt(res: dict) -> str:
    return res["content"][0]["text"]


def _prepare() -> None:
    """Le propriétaire s'appelle Samir et a un visage enregistré ; aucune variable de réglage."""
    from jarvis_core.socle.config import foyer
    from jarvis_core.socle.securite import command_impact
    from jarvis_core.socle.securite import critique

    foyer.owner = lambda: "Samir"
    critique.visage_enregistre = lambda: True
    command_impact.LOG = TMP / "commandes.jsonl"
    for k in ("JARVIS_CRITIQUE_VISAGE", "JARVIS_CRITIQUE_VISAGE_S"):
        os.environ.pop(k, None)


def _neuf() -> None:
    from jarvis_core.socle.securite import critique
    from jarvis_core.socle.securite import owner_gate

    owner_gate.reset()
    critique.reset()


def test_mecanisme() -> None:
    from jarvis_core.socle.securite import critique as c
    from jarvis_core.socle.securite import owner_gate as g

    print("1. Le mécanisme : visage récent, puis accord")
    _neuf()
    r = c.exiger("x", 1, what="l'essai")
    check("sans visage : refus qui dit « regardez la caméra et dites qui suis-je »", bool(r) and "qui suis-je" in r, r or "")
    check("…et aucun jeton d'accord posé (l'accord viendra après le visage)", not g._pending)
    g.heard("oui")
    check("accord seul, sans visage : refusé", c.exiger("x", 1, what="l'essai") is not None)

    _neuf()
    c.visage_vu("Samir")
    r = c.exiger("x", 1, what="l'essai")
    check("visage récent, pas encore d'accord : l'accord est demandé (même message qu'owner_gate)",
          bool(r) and r.startswith("RIEN N'EST FAIT") and "accord du propriétaire" in r, r or "")
    g.heard("non")
    check("visage récent + « non » : refusé", c.exiger("x", 1, what="l'essai") is not None)
    g.heard("oui")
    check("visage récent + « oui » : accepté", c.exiger("x", 1, what="l'essai") is None)
    check("jeton à usage unique", c.exiger("x", 1, what="l'essai") is not None)

    _neuf()
    c.visage_vu("samir")                                   # casse et accents : c'est bien lui
    c.exiger("x", 2, what="l'essai")
    g.heard("oui")
    c._visage = (time.monotonic() - 61, "Samir")           # reconnu il y a 61 s
    r = c.exiger("x", 2, what="l'essai")
    check("visage trop ancien (61 s) : refusé, consigne « qui suis-je »", bool(r) and "qui suis-je" in r, r or "")
    os.environ["JARVIS_CRITIQUE_VISAGE_S"] = "120"
    check("fenêtre réglable (JARVIS_CRITIQUE_VISAGE_S=120) : le même visage suffit", c.exiger("x", 2, what="l'essai") is None)
    os.environ.pop("JARVIS_CRITIQUE_VISAGE_S")

    _neuf()
    c.visage_vu("Samir")
    c.visage_vu("Ingrid")
    check("un autre visage reconnu devant la caméra referme la fenêtre", not c.visage_recent())
    c.visage_vu("Samir")
    c.visage_vu(None, visage_trouve=True)
    check("un visage inconnu la referme aussi", not c.visage_recent())
    c.visage_vu("Samir")
    c.visage_vu(None, visage_trouve=False)
    check("personne devant la caméra : la fenêtre reste ouverte", c.visage_recent())
    c.reset()
    c.proprietaire_vu("Ingrid")
    check("vérification d'un proche (face_enroll) : n'ouvre rien", not c.visage_recent())
    c.proprietaire_vu("Samir")
    check("…mais le propriétaire reconnu par elle ouvre la fenêtre", c.visage_recent())

    _neuf()
    os.environ["JARVIS_CRITIQUE_VISAGE"] = "0"
    r = c.exiger("x", 3, what="l'essai")
    check("JARVIS_CRITIQUE_VISAGE=0 : pas de visage demandé, l'accord est demandé", bool(r) and "qui suis-je" not in r, r or "")
    g.heard("oui")
    check("JARVIS_CRITIQUE_VISAGE=0 : l'accord vocal seul suffit (retour)", c.exiger("x", 3, what="l'essai") is None)
    os.environ.pop("JARVIS_CRITIQUE_VISAGE")

    _neuf()
    c.visage_enregistre = lambda: False
    r = c.exiger("x", 4, what="l'essai")
    check("aucun visage du propriétaire enregistré : refus qui propose face_enroll", bool(r) and "face_enroll" in r, r or "")
    c.visage_enregistre = lambda: True


def test_distance() -> None:
    from jarvis_core.modules.satellites.satellite_salon import salon_gateway as G
    from jarvis_core.socle.securite import critique as c
    from jarvis_core.socle.securite import owner_gate as g

    print("2. Jamais à distance")
    _neuf()
    c.visage_vu("Samir")
    c.exiger("x", 5, what="l'essai")
    g.heard("oui")
    c.signaler_distant("session Claude portable")
    r = c.exiger("x", 5, what="l'essai")
    check("session distante : « impossible à distance », même avec visage et accord", bool(r) and "IMPOSSIBLE À DISTANCE" in r, r or "")
    os.environ["JARVIS_CRITIQUE_VISAGE"] = "0"
    check("…y compris en accord vocal seul", "IMPOSSIBLE À DISTANCE" in (c.exiger("x", 5, what="l'essai") or ""))
    os.environ.pop("JARVIS_CRITIQUE_VISAGE")
    g.heard("je suis là")
    check("une phrase dite sur place rend la main (tour local)", c.distant() is None)

    _neuf()

    async def rien(*_a, **_k):
        return None

    G.reset()
    code, _ = asyncio.run(G.traiter("POST", "/v1/gateway/notifier", "portable", {"titre": "t", "message": "m"},
                                    speak=rien, notify=rien))
    check("un geste de la passerelle des sessions Claude marque la demande comme distante",
          code == 200 and "portable" in (c.distant() or ""), str(c.distant()))
    code, _ = asyncio.run(G.traiter("GET", "/v1/gateway/etat", "portable", {}, speak=rien, notify=rien))
    check("…et la passerelle marche toujours", code == 200)
    G.reset()


def test_who_is_there() -> None:
    from jarvis_core.modules.famille.personas import personas
    from jarvis_core.socle.securite import critique as c
    from jarvis_core.socle.util import ui_hook
    from jarvis_core.modules.corps.vision import camera_tools as ct
    from jarvis_core.desktop import gestures_cam

    print("3. D'où vient le visage : who_is_there (moteur simulé, caméra jamais ouverte)")
    _neuf()
    gestures_cam.LIVE.clear()
    verdict = {"ev": {"type": "FACE_SUCCESS", "username": "Samir", "confidence": 0.91, "face_found": True}, "img": None}
    ct._who = lambda: verdict
    ct._profiles = lambda: ["Samir"]
    personas.set_speaker = lambda name: None
    ui_hook.show = lambda *a, **k: None
    r = _txt(asyncio.run(ct.who_is_there.handler({})))
    check("« qui suis-je » → Samir reconnu → fenêtre critique ouverte", "Samir" in r and c.visage_recent(), r)
    verdict["ev"] = {"type": "FACE_FAIL", "face_found": True, "confidence": 0.2}
    asyncio.run(ct.who_is_there.handler({}))
    check("visage non reconnu ensuite → fenêtre refermée", not c.visage_recent())


def test_plex_on() -> None:
    from jarvis_core.socle.securite import critique as c
    from jarvis_core.socle.securite import owner_gate as g
    from jarvis_core.modules.maison.cinema import server_tools as sv

    print("4. Trou 1 : plex_server on (iLO simulé)")
    posts: list[tuple] = []

    async def redfish(method, path, body=None):
        if method == "POST":
            posts.append((path, body))
        return {"PowerState": "Off"}

    sv._redfish = redfish
    sv._child = lambda: False
    _neuf()
    r = _txt(asyncio.run(sv.plex_server.handler({"action": "on"})))
    check("on sans visage : refusé, rien envoyé à l'iLO", "qui suis-je" in r and not posts, r)
    g.heard("oui")
    asyncio.run(sv.plex_server.handler({"action": "on"}))
    check("on avec un « oui » mais sans visage : toujours rien", not posts)
    c.visage_vu("Samir")
    r = _txt(asyncio.run(sv.plex_server.handler({"action": "on"})))
    check("visage reconnu : l'accord est demandé", r.startswith("RIEN") and not posts, r)
    g.heard("oui, allume-le")
    asyncio.run(sv.plex_server.handler({"action": "on"}))
    check("visage + accord : allumé une fois", len(posts) == 1 and posts[0][1] == {"ResetType": "On"}, str(posts))
    st = _txt(asyncio.run(sv.plex_server.handler({"action": "status"})))
    check("status reste libre", len(posts) == 1 and "alimentation" in st, st)


def test_pi() -> None:
    from jarvis_core.socle.securite import critique as c
    from jarvis_core.socle.securite import owner_gate as g
    from jarvis_core.modules.satellites.satellite_salon import pi_tools as P

    print("5. Trou 2 : pi commande (ssh simulé)")
    lancees: list[str] = []

    async def run(*argv, **kw):
        lancees.append(argv[-1])
        return 0, "ok"

    os.environ.update({"JARVIS_PI_SSH_HOST": "pi.test", "JARVIS_PI_SSH_USER": "pi"})
    P._run, P._child, P.CLE = run, (lambda: False), Path(__file__)
    _neuf()
    r = asyncio.run(P.pi.handler({"action": "commande", "command": "uptime && df -h"}))
    check("lecture évidente (uptime, df) : passe sans accord", not r.get("is_error") and lancees == ["uptime && df -h"], _txt(r))
    for cmd in ("sudo reboot", "rm -rf ~/satellite", "systemctl --user restart satellite", "echo x > ~/.bashrc"):
        r = _txt(asyncio.run(P.pi.handler({"action": "commande", "command": cmd})))
        check(f"« {cmd} » sans visage ni accord : refusé, rien lancé", cmd not in lancees and "RIEN" in r, r)
    c.visage_vu("Samir")
    asyncio.run(P.pi.handler({"action": "commande", "command": "sudo reboot"}))
    g.heard("oui")
    asyncio.run(P.pi.handler({"action": "commande", "command": "sudo reboot"}))
    check("visage + accord : lancée une fois", lancees.count("sudo reboot") == 1, str(lancees))
    check("commande journalisée par command_impact (dossier temporaire)", (TMP / "commandes.jsonl").is_file())


def test_maison() -> None:
    from jarvis_core.socle.securite import critique as c
    from jarvis_core.socle.securite import owner_gate as g
    from jarvis_core.modules.maison.home_assistant import house_tools as H
    from jarvis_core.modules.maison.home_assistant.homeassistant import Entity, HomeAssistantAdapter

    print("6. Trou 3 : house_command / house_service scindés par domaine (Home Assistant simulé)")
    ents = [Entity("light.salon", "Lumière salon", "off", "salon"), Entity("cover.portail", "Portail", "closed", "jardin"),
            Entity("lock.porte_entree", "Porte d'entrée", "locked", "entrée"), Entity("script.depart", "Départ", "off", None),
            Entity("climate.salon", "Chauffage salon", "heat", "salon")]
    posts: list[tuple] = []
    ha = HomeAssistantAdapter.__new__(HomeAssistantAdapter)
    ha._inventory = None

    async def inventory(**_k):
        return ents

    async def post(domain, service, payload):
        posts.append((domain, service, payload["entity_id"]))
        return []

    ha.inventory, ha._post_service = inventory, post
    H._hass = ha
    _neuf()
    asyncio.run(H.house_command.handler({"phrase": "allume la lumière du salon"}))
    check("lumière : action sans accord, comme avant", posts == [("light", "turn_on", "light.salon")], str(posts))
    r = _txt(asyncio.run(H.house_command.handler({"phrase": "ouvre le portail"})))
    check("« ouvre le portail » sans visage : refusé, rien envoyé", len(posts) == 1 and "qui suis-je" in r, r)
    c.visage_vu("Samir")
    asyncio.run(H.house_command.handler({"phrase": "ouvre le portail"}))
    g.heard("oui")
    asyncio.run(H.house_command.handler({"phrase": "ouvre le portail"}))
    check("portail : visage + accord → ouvert une fois", posts[-1] == ("cover", "open_cover", "cover.portail"), str(posts))
    n = len(posts)
    asyncio.run(H.house_command.handler({"phrase": "ouvre le portail"}))
    check("…et pas une deuxième fois sans nouvel accord", len(posts) == n)

    _neuf()
    posts.clear()
    asyncio.run(H.house_service.handler({"entity_id": "climate.salon", "service": "set_temperature", "data": {"temperature": 20}}))
    check("climat par house_service : sans accord", posts == [("climate", "set_temperature", "climate.salon")], str(posts))
    for eid, svc in (("lock.porte_entree", "unlock"), ("script.depart", "turn_on"), ("cover.portail", "open_cover"),
                     ("alarm_control_panel.maison", "alarm_disarm")):
        r = _txt(asyncio.run(H.house_service.handler({"entity_id": eid, "service": svc})))
        check(f"house_service {eid}.{svc} sans visage : refusé", eid not in [p[2] for p in posts] and "RIEN" in r, r)
    c.visage_vu("Samir")
    asyncio.run(H.house_service.handler({"entity_id": "lock.porte_entree", "service": "unlock"}))
    g.heard("oui")
    asyncio.run(H.house_service.handler({"entity_id": "lock.porte_entree", "service": "unlock", "data": {"code": "x"}}))
    check("paramètres changés après la demande : autre jeton, rien envoyé", "lock.porte_entree" not in [p[2] for p in posts])
    asyncio.run(H.house_service.handler({"entity_id": "lock.porte_entree", "service": "unlock"}))
    check("serrure : visage + accord sur les mêmes paramètres → envoyé", posts[-1] == ("lock", "unlock", "lock.porte_entree"),
          str(posts))


def test_freebox() -> None:
    from jarvis_core.socle.securite import owner_gate as g
    from jarvis_core.modules.maison.cinema import freebox_tools as F

    print("7. Trou 4 : freebox telecharger (API simulée)")
    appels: list[tuple] = []

    def api(chemin, data=None, methode=None):
        appels.append((chemin, data))
        return {"id": 7}

    F._api, F._child = api, (lambda: False)
    _neuf()
    url = "https://exemple.fr/film.mkv"
    r = asyncio.run(F.freebox.handler({"action": "telecharger", "url": url, "confirme": True}))
    check("« confirme » posé par le modèle : ne vaut plus rien, rien envoyé", r.get("is_error") and not appels, _txt(r))
    check("le champ « confirme » a quitté le schéma", "confirme" not in str(F.freebox.input_schema))
    g.heard("oui")
    asyncio.run(F.freebox.handler({"action": "telecharger", "url": url}))
    check("accord vérifié par le Core (parole après la demande) → lancé une fois", appels == [("/downloads/add", {"download_url": url})],
          str(appels))


def test_registre() -> None:
    from jarvis_core.socle.registre import modules as M

    print("8. Le registre")
    check("verifier() ne trouve rien", not M.verifier(), "; ".join(M.verifier()[:3]))
    for nom in ("plex_server", "pi", "house_command", "house_service", "vps", "deploy", "omarchy_run"):
        check(f"{nom} : voix et visage", M.voix_et_visage(nom) == (True, True), str(M.voix_et_visage(nom)))
    check("freebox : accord vérifié par le Core (plus de « confirme_modele »)",
          {g.id for g in M.fiche("freebox").garde_fous} >= {"owner_gate"} and
          "confirme_modele" not in {g.id for g in M.fiche("freebox").garde_fous})


def main() -> int:
    logging.disable(logging.CRITICAL)
    print("critique — voix ET visage du propriétaire, jamais à distance")
    _prepare()
    for t in (test_mecanisme, test_distance, test_who_is_there, test_plex_on, test_pi, test_maison, test_freebox, test_registre):
        try:
            t()
        except Exception as exc:  # noqa: BLE001
            import traceback

            traceback.print_exc()
            check(f"{t.__name__} s'exécute", False, repr(exc))
    print(f"\n{'ÉCHECS : ' + ', '.join(FAILS) if FAILS else 'Tout est bon.'}")
    return 1 if FAILS else 0


if __name__ == "__main__":
    raise SystemExit(main())
