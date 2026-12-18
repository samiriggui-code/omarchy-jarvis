"""Smoke — accord du propriétaire (`owner_gate`) : le Core vérifie la parole, plus un booléen écrit par le modèle.

Sans réseau, sans Claude, sans navigateur : les effets de bord (SMTP, WhatsApp Web, iLO, ssh, hyprctl) sont remplacés.

    python -m jarvis_core._smoke_owner_gate
"""
from __future__ import annotations

import asyncio
import os
import sys

for _stream in (sys.stdout, sys.stderr):
    if hasattr(_stream, "reconfigure"):
        _stream.reconfigure(encoding="utf-8", errors="replace")


def _txt(res: dict) -> str:
    return res["content"][0]["text"]


def test_a_gate() -> None:
    from jarvis_core.socle.securite import owner_gate as g

    g.reset()
    assert g.require("x", 1, what="a") is not None                       # 1er appel : refus + jeton
    assert g.require("x", 1, what="a") is not None                       # rappel sans parole : refus
    g.heard("oui")
    assert g.require("x", 2, what="b") is not None                       # autres paramètres : pas le même jeton
    assert g.require("x", 1, what="a") is None, "oui après la demande : doit passer"
    assert g.require("x", 1, what="a") is not None, "usage unique"
    g.heard("oui")                                                        # un « oui » ancien ne sert pas à un nouveau jeton
    assert g.require("x", 3, what="c") is not None and g.require("x", 3, what="c") is not None
    print("  ✓ jeton : parole après la demande, mêmes paramètres, une seule fois")


def test_b_last_phrase_and_negation() -> None:
    from jarvis_core.socle.securite import owner_gate as g

    for said in ("non", "oui mais attends", "je n'envoie pas", "ne l'envoie surtout pas", "ok pas maintenant",
                 "annule", "no", "wait yes", "bonjour Jarvis", "", "oui " + "blabla " * 20):
        g.reset()
        g.require("x", 1, what="a")
        g.heard(said)
        assert g.require("x", 1, what="a") is not None, f"« {said} » ne doit pas valoir accord"
    for said in ("oui", "Oui, vas-y", "D'accord", "j'envoie", "je confirme", "OK", "yes", "go"):
        g.reset()
        g.require("x", 1, what="a")
        g.heard(said)
        assert g.require("x", 1, what="a") is None, f"« {said} » doit valoir accord"
    g.reset()                                                              # seule la DERNIÈRE phrase compte
    g.require("x", 1, what="a")
    g.heard("oui")
    g.heard("non, attends")
    assert g.require("x", 1, what="a") is not None
    print("  ✓ dernière phrase seulement ; négation, hésitation, bavardage = refus")


def test_c_expiry() -> None:
    from jarvis_core.socle.securite import owner_gate as g

    g.reset()
    g.require("x", 1, what="a")
    g.heard("oui")
    for k, (rank, t) in list(g._pending.items()):
        g._pending[k] = (rank, t - g.TTL_S - 1)
    assert g.require("x", 1, what="a") is not None, "jeton expiré"
    print("  ✓ jeton expiré après 2 minutes")


def test_d_no_confirmed_in_schemas() -> None:
    from jarvis_core.brain import omarchy_tools
    from jarvis_core.modules.bureau.mains import browser_tools
    from jarvis_core.modules.bureau.omarchy import computer_tools
    from jarvis_core.modules.dev.projets import dev_tools
    from jarvis_core.modules.communication.messages import mail_tools
    from jarvis_core.modules.maison.cinema import server_tools
    from jarvis_core.modules.bureau.mains import desktop_plus_tools
    from jarvis_core.modules.communication.messages import social_tools
    from jarvis_core.modules.communication.messages import whatsapp_tools

    mods = (browser_tools, mail_tools, omarchy_tools, whatsapp_tools, social_tools, server_tools, dev_tools, desktop_plus_tools)
    tools = [t for m in mods for t in vars(m).values() if hasattr(t, "input_schema") and hasattr(t, "handler")]
    tools.append(computer_tools.omarchy_run)
    assert len(tools) >= 9
    for t in tools:
        assert "confirmed" not in str(t.input_schema), f"{t.name} : « confirmed » existe encore dans le schéma"
    print(f"  ✓ {len(tools)} outils : plus aucun champ « confirmed » dans les schémas")


async def test_e_gmail() -> None:
    from jarvis_core.socle.securite import owner_gate as g
    from jarvis_core.modules.communication.messages import mail_tools as mt

    os.environ.update({"JARVIS_GMAIL_USER": "a@b.c", "JARVIS_GMAIL_APP_PASSWORD": "x"})
    sent: list[tuple] = []
    mt._send = lambda *args, **kw: sent.append(args)
    mt._child = lambda: False
    g.reset()
    a = {"action": "send", "to": "x@y.z", "subject": "s", "body": "texte"}
    assert "RIEN N'EST FAIT" in _txt(await mt.gmail.handler(a)) and not sent
    g.heard("oui")
    assert _txt(await mt.gmail.handler({**a, "body": "autre texte"})).startswith("RIEN")      # texte modifié : autre jeton
    assert _txt(await mt.gmail.handler(a)) == "envoyé" and len(sent) == 1
    assert _txt(await mt.gmail.handler(a)).startswith("RIEN") and len(sent) == 1               # usage unique
    print("  ✓ gmail : rien ne part sans parole ; texte modifié = nouvel accord ; une seule fois")


async def test_f_whatsapp() -> None:
    from jarvis_core.socle.securite import owner_gate as g
    from jarvis_core.modules.communication.messages import whatsapp_tools as wt

    pressed: list[str] = []

    class Loc:
        first = property(lambda self: self)

        async def count(self): return 1
        async def inner_text(self): return "salut"
        async def click(self, *a, **k): pass
        async def press(self, key, *a, **k): pressed.append(key)
        async def type(self, *a, **k): pass

    class Wa:
        def locator(self, *a, **k): return Loc()

        # Depuis l'automne, l'outil attend le ✓ de WhatsApp avant de dire « envoyé » : les messages sortants,
        # vides avant Entrée, puis le nouveau message accepté (msg-check).
        async def evaluate(self, *a, **k):
            return [{"id": "m1", "text": "salut", "icon": "msg-check"}] if "Enter" in pressed else []

    async def fake_wa(*a, **k): return Wa()
    async def fake_ready(*a, **k): return "ok"
    async def fake_open(*a, **k): return "Bob"

    wt._wa, wt._ready, wt._open_chat, wt._show_browser, wt._child = fake_wa, fake_ready, fake_open, lambda: None, lambda: False
    g.reset()
    a = {"action": "message", "contact": "Bob", "text": "salut"}
    assert "PAS envoyé" in _txt(await wt.whatsapp.handler(a)) and "Enter" not in pressed
    g.heard("non")
    assert "PAS envoyé" in _txt(await wt.whatsapp.handler(a)) and "Enter" not in pressed
    g.heard("oui, envoie")
    assert "Bob : message envoyé" in _txt(await wt.whatsapp.handler(a)) and pressed.count("Enter") == 1
    assert "PAS envoyé" in _txt(await wt.whatsapp.handler(a)) and pressed.count("Enter") == 1
    print("  ✓ whatsapp : « non » refuse, « oui, envoie » envoie une fois")


async def test_g_browser_social() -> None:
    from jarvis_core.socle.securite import owner_gate as g
    from jarvis_core.modules.bureau.mains import browser_tools as bt

    clicks: list[int] = []

    class El:
        async def count(self): return 1
        async def evaluate(self, *a, **k): return {"type": "submit", "name": "n", "id": "i", "label": "Publier", "autocomplete": ""}
        async def click(self, *a, **k): clicks.append(1)

    class Page:
        url = "https://exemple.test/form"

        def locator(self, *a, **k): return El()
        async def wait_for_timeout(self, *a): pass

    async def fake_page(): return Page()
    async def fake_snap(page): return {"ok": True}

    bt._page, bt._snapshot, bt._child = fake_page, fake_snap, lambda: False
    g.reset()
    a = {"action": "click", "ref": 3}
    assert _txt(await bt.browser.handler(a)).startswith("RIEN") and not clicks
    g.heard("je ne veux pas")
    assert _txt(await bt.browser.handler(a)).startswith("RIEN") and not clicks
    g.heard("oui, publie")
    await bt.browser.handler(a)
    assert len(clicks) == 1
    await bt.browser.handler(a)
    assert len(clicks) == 1, "usage unique"
    print("  ✓ navigateur / réseaux sociaux : bouton d'envoi bloqué sans parole, une fois avec")


async def test_h_omarchy_plex_vps_windows_deploy() -> None:
    from jarvis_core.brain import omarchy_tools as om
    from jarvis_core.socle.securite import owner_gate as g
    from jarvis_core.modules.bureau.mains import desktop_plus_tools as dp
    from jarvis_core.modules.dev.projets import dev_tools as dv
    from jarvis_core.socle.securite import project_policy as pp
    from jarvis_core.modules.maison.cinema import server_tools as sv

    ran: list[tuple] = []

    async def fake_run(*argv, **kw):
        ran.append(argv)
        return 0, "ok"

    om._run = dp._run = dv._run = fake_run
    om._child = dp._child = dv._child = lambda: False
    # vps, plex et deploy sont critiques (socle/securite/critique.py) : le visage du propriétaire vient d'être reconnu ; seul
    # l'accord vocal est éprouvé ici (le visage et la distance : _smoke_critique).
    from jarvis_core.socle.config import foyer
    from jarvis_core.socle.securite import critique

    foyer.owner = lambda: "Samir"
    critique.visage_enregistre = lambda: True
    critique.visage_vu("Samir")

    # omarchy system reboot
    g.reset()
    import tempfile
    from pathlib import Path

    from jarvis_core.socle.securite import command_impact
    from jarvis_core.modules.bureau.omarchy import computer_tools as ct

    ct._run, ct._child = fake_run, (lambda: False)
    command_impact.LOG = Path(tempfile.mkdtemp(prefix="jarvis-gate-")) / "commandes.jsonl"   # pas le vrai journal
    assert _txt(await ct.omarchy_run.handler({"command": "system reboot"})).startswith("RIEN") and not ran
    g.heard("oui")
    await ct.omarchy_run.handler({"command": "system reboot"})
    assert ran and ran[-1][:3] == ("omarchy", "system", "reboot")
    ran.clear()

    # fenêtres : close_all
    g.reset()
    assert _txt(await dp.window.handler({"action": "close_all"})).startswith("RIEN") and not ran
    g.heard("vas-y")
    await dp.window.handler({"action": "close_all"})
    assert ran == [("omarchy-hyprland-window-close-all",)]
    ran.clear()

    # vps restart
    os.environ["JARVIS_VPS_SSH_HOST"] = "vps.test"
    g.reset()
    assert _txt(await dv.vps.handler({"action": "restart", "service": "api"})).startswith("RIEN") and not ran
    g.heard("oui")
    await dv.vps.handler({"action": "restart", "service": "web"})              # autre service : toujours refusé
    assert not ran
    await dv.vps.handler({"action": "restart", "service": "api"})
    assert ran and "docker restart api" in ran[-1][-1]
    ran.clear()

    # plex off / restart
    posts: list[tuple] = []

    async def fake_redfish(method, path, body=None):
        if method == "POST":
            posts.append((path, body))
        return {"PowerState": "On"}

    sv._redfish = fake_redfish
    sv._child = lambda: False
    g.reset()
    assert _txt(await sv.plex_server.handler({"action": "off"})).startswith("RIEN") and not posts
    g.heard("non")
    await sv.plex_server.handler({"action": "off"})
    assert not posts
    g.heard("oui")
    await sv.plex_server.handler({"action": "off"})
    assert len(posts) == 1
    g.reset()
    assert _txt(await sv.plex_server.handler({"action": "restart"})).startswith("RIEN")
    print("  ✓ omarchy, fenêtres, vps, plex : refus sans parole, exécution après un oui")

    # déploiement d'un projet protégé : une négation ne suffit plus
    pp.heard("je confirme le déploiement d'IchiVol")
    pp.ask_deploy("ichivol", "abc")
    pp.heard("je ne confirme pas le déploiement d'IchiVol")
    assert not pp.confirmed_by_owner("ichivol", "abc"), "négation acceptée"
    pp.heard("oui je confirme le déploiement d'IchiVol")
    assert pp.confirmed_by_owner("ichivol", "abc")
    # déploiement d'un projet non protégé : le même verrou de parole
    dv._deploying.clear()
    pp.is_protected = lambda name: False
    started: list[str] = []

    async def fake_stream(project, commit): started.append(project)

    dv._deploy_stream = fake_stream
    g.reset()
    assert _txt(await dv.deploy.handler({"project": "ichivol"})).startswith("RIEN") and not started
    g.heard("oui")
    assert "lancé" in _txt(await dv.deploy.handler({"project": "ichivol"}))
    await asyncio.sleep(0)
    assert started == ["ichivol"]
    print("  ✓ déploiement : négation refusée ; projet non protégé soumis à la parole")


def main() -> None:
    print("owner_gate — accord du propriétaire")
    test_a_gate()
    test_b_last_phrase_and_negation()
    test_c_expiry()
    test_d_no_confirmed_in_schemas()
    for t in (test_e_gmail, test_f_whatsapp, test_g_browser_social, test_h_omarchy_plex_vps_windows_deploy):
        asyncio.run(t())
    print("OK")


if __name__ == "__main__":
    main()
