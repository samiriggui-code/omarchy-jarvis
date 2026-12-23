"""Ce qui est réellement affiché (12/10) : état tenu par l'interface, fenêtres disparues, lecteur sans lecture, et
réorganisation limitée aux fenêtres de Jarvis. Sans interface ni Hyprland : états simulés.

    cd core && .venv/bin/python -m jarvis_core.tests affichage
"""
from __future__ import annotations

import asyncio
import json

from jarvis_core.modules.corps.interface import affichage_tools as A
from jarvis_core.socle.util import ui_hook
from jarvis_core.socle.util import workspaces
from jarvis_core.modules.bureau.systeme import apps_tools

FAILS: list[str] = []


def check(label: str, ok: bool, detail: str = "") -> None:
    print(("  OK  " if ok else "  ÉCHEC ") + label + (f" ({detail})" if detail and not ok else ""))
    if not ok:
        FAILS.append(label)


def txt(r: dict) -> str:
    return r["content"][0]["text"]


def main() -> int:
    montre: list[tuple] = []
    real_show, real_snap, real_close = ui_hook.show, workspaces.snapshot, workspaces.close_windows
    ui_hook.show = lambda kind, **d: montre.append((kind, d)) or True
    try:
        ui_hook.etat_interface, ui_hook.fermetures[:] = {}, []
        ui_hook.interface_visible = True
        video = {"id": "md-youtube", "type": "youtube", "titre": "YouTube", "zone": "R", "lecture": None, "age_s": 10}
        ui_hook.maj_etat({"fenetres": [video, {"id": "res-3", "type": "résultat", "titre": "Météo", "zone": "L", "age_s": 4}]})
        parties = ui_hook.maj_etat({"fenetres": [{"id": "res-3", "type": "résultat", "titre": "Météo", "zone": "L", "age_s": 30}]})
        check("une fenêtre qui disparaît est notée (la vidéo du 12/10)", parties and parties[0]["id"] == "md-youtube"
              and ui_hook.fermetures[-1]["type"] == "youtube")
        e = A.resume_interface()
        check("l'état décrit ce qui est à l'écran, place restante et disparues", e["nombre"] == 1 and e["place_restante"] == 3
              and e["disparues_recemment"][0]["type"] == "youtube", json.dumps(e, ensure_ascii=False)[:200])

        # Lecteur
        r = asyncio.run(apps_tools.player.handler({"action": "resume"}))
        check("player resume sans lecteur à l'écran → erreur « aucune lecture en cours »", r.get("is_error") and "aucune lecture" in txt(r), txt(r))
        ui_hook.maj_etat({"fenetres": [{"id": "dp-0-player-Videos", "type": "player", "titre": "Lecteur", "zone": "R", "lecture": False, "age_s": 3}]})
        n = len(montre)
        r = asyncio.run(apps_tools.player.handler({"action": "resume"}))
        check("player resume avec un lecteur à l'écran → commande envoyée", not r.get("is_error") and montre[n:] and montre[n][0] == "player_cmd")
        ui_hook.maj_etat({"fenetres": [{"id": "md-youtube", "type": "youtube", "titre": "YouTube", "zone": "R", "lecture": True, "age_s": 3}]})
        n = len(montre)
        r = asyncio.run(apps_tools.player.handler({"action": "pause"}))
        check("YouTube qui joue (état donné par son API) → pause envoyée, sans clic", not r.get("is_error") and montre[n:] and montre[n][1] == {"cmd": "pause"}, txt(r))
        ui_hook.maj_etat({"fenetres": [{"id": "md-youtube", "type": "youtube", "titre": "YouTube", "zone": "R", "lecture": None, "age_s": 1}]})
        r = asyncio.run(apps_tools.player.handler({"action": "resume"}))
        check("YouTube encore en chargement → attendre, jamais cliquer", r.get("is_error") and "ne clique jamais" in txt(r), txt(r))
        ui_hook.interface_visible = False
        r = asyncio.run(apps_tools.player.handler({"action": "pause"}))
        check("interface cachée → aucune lecture visible, erreur claire", r.get("is_error"))
        ui_hook.interface_visible = True
        ui_hook.maj_etat({"fenetres": [{"id": "dp-0-player-Videos", "type": "player", "titre": "Lecteur", "zone": "R", "lecture": False, "age_s": 3}]})

        # Rangement d'un panneau de l'interface
        r = asyncio.run(A.affichage.handler({"action": "ranger", "id": "dp-0-player-Videos"}))
        check("ranger un panneau affiché → commande à l'interface", not r.get("is_error") and montre[-1] == ("ui_layout", {"op": "ranger", "id": "dp-0-player-Videos"}))
        for op in ("agrandir", "reduire"):
            r = asyncio.run(A.affichage.handler({"action": op, "id": "dp-0-player-Videos"}))
            check(f"{op} un panneau → commande à l'interface (sans clic)", not r.get("is_error") and montre[-1] == ("ui_layout", {"op": op, "id": "dp-0-player-Videos"}))
        ui_hook.maj_etat({"fenetres": [{"id": "lib-all", "type": "lib", "titre": "Toute la bibliothèque", "zone": "L", "age_s": 2,
                                        "defilement": {"pct": 0, "en_haut": True, "en_bas": False}},
                                       {"id": "rec-1", "type": "rec", "titre": "Affiche", "zone": "R", "age_s": 2}]})
        r = asyncio.run(A.affichage.handler({"action": "defiler", "id": "lib-all", "sens": "page_bas", "fois": 3}))
        check("« fais défiler la bibliothèque » → ordre à l'interface, sans souris", not r.get("is_error")
              and montre[-1] == ("ui_layout", {"op": "defiler", "id": "lib-all", "sens": "page_bas", "fois": 3}), txt(r))
        r = asyncio.run(A.affichage.handler({"action": "defiler", "id": "rec-1", "sens": "bas"}))
        check("fenêtre sans rien à faire défiler → dit tel quel", r.get("is_error") and "rien à faire défiler" in txt(r))
        ui_hook.maj_etat({"fenetres": [{"id": "dp-0-player-Videos", "type": "player", "titre": "Lecteur", "zone": "R", "lecture": False, "age_s": 3}]})
        r = asyncio.run(A.affichage.handler({"action": "fermer", "id": "inexistant"}))
        check("panneau absent → refus clair", r.get("is_error"))

        # Une fiche devant, derrière, repliée, posée ; « reviens sur » une fiche rangée ou cachée (22/12)
        ui_hook.maj_etat({"fenetres": [{"id": "ag-1", "type": "ag", "titre": "Rendez-vous", "zone": "R", "visible": False}],
                          "rangees": [{"cle": "mail-1", "titre": "Mails", "fenetres": 1, "ids": ["mail-1"]}]})
        for op in ("devant", "derriere", "replier", "deplier"):
            r = asyncio.run(A.affichage.handler({"action": op, "id": "ag-1"}))
            check(f"{op} une fiche → ordre à l'interface", not r.get("is_error") and montre[-1] == ("ui_layout", {"op": op, "id": "ag-1"}), txt(r))
        r = asyncio.run(A.affichage.handler({"action": "poser", "id": "ag-1", "ou": "en haut à gauche"}))
        check("poser « en haut à gauche »", not r.get("is_error") and montre[-1] == ("ui_layout", {"op": "poser", "id": "ag-1", "ou": "gauche haut"}), txt(r))
        n = len(montre)
        r = asyncio.run(A.affichage.handler({"action": "poser", "id": "ag-1", "ou": "quelque part"}))
        check("poser sans endroit connu → il demande où, rien ne bouge", r.get("is_error") and len(montre) == n)
        r = asyncio.run(A.affichage.handler({"action": "devant", "id": "mail-1"}))
        check("« reviens sur les mails » alors qu'ils sont rangés → ils reviennent", not r.get("is_error") and montre[-1] == ("ui_layout", {"op": "devant", "id": "mail-1"}), txt(r))
        r = asyncio.run(A.affichage.handler({"action": "rouvrir", "id": "ag-1"}))
        check("rouvrir une fiche déjà là → on y revient au lieu d'un refus", not r.get("is_error") and montre[-1] == ("ui_layout", {"op": "devant", "id": "ag-1"}), txt(r))
        n = len(montre)
        r = asyncio.run(A.affichage.handler({"action": "replier", "id": "mail-1"}))
        check("replier une fiche déjà rangée → dit qu'elle est rangée", r.get("is_error") and "rangée" in txt(r) and len(montre) == n, txt(r))

        # Fenêtres des bureaux : jamais celles du propriétaire
        sienne = workspaces.Win("0xa", "com.microsoft.VSCode", "main.py - IchiVol", 2, 1, "inconnu")
        mienne = workspaces.Win("0xb", "chromium", "Jarvis · recherche", 4, 2, "jarvis")

        async def snap(now=None):
            return [workspaces.Desk(2, [sienne], focused=True), workspaces.Desk(4, [mienne])]

        fermees: list = []

        async def close(ws):
            fermees.extend(ws)
            return len(ws)

        workspaces.snapshot, workspaces.close_windows = snap, close

        # Barre du haut : icônes de l'interface, bureaux, fenêtres du PC, retour de l'interface
        emis: list = []
        hypr: list = []
        real_emit, real_hypr = ui_hook.emit, workspaces._hypr
        ui_hook.emit = emis.append

        async def fake_hypr(cmd):
            hypr.append(cmd)
            return "ok"

        workspaces._hypr = fake_hypr
        try:
            ui_hook.maj_etat({"fenetres": [], "rangees": [{"cle": "dp-0-web-Home Assistant", "titre": "Home Assistant", "fenetres": 1}]})
            r = asyncio.run(A.affichage.handler({"action": "rouvrir", "id": "dp-0-web-Home Assistant"}))
            check("« rouvre Home Assistant » → l'icône revient à l'écran", not r.get("is_error") and montre[-1] == ("ui_layout", {"op": "rouvrir", "id": "dp-0-web-Home Assistant"}), txt(r))
            r = asyncio.run(A.affichage.handler({"action": "rouvrir", "id": "inconnue"}))
            check("icône inconnue → refus clair", r.get("is_error"))
            r = asyncio.run(A.affichage.handler({"action": "fermer", "id": "dp-0-web-Home Assistant"}))
            check("« ferme l'icône » → icône fermée", not r.get("is_error") and montre[-1] == ("ui_layout", {"op": "fermer", "id": "dp-0-web-Home Assistant"}), txt(r))
            r = asyncio.run(A.affichage.handler({"action": "bureau", "bureau": 3}))
            check("« va sur le bureau 3 » → interface effacée, bureau 3", not r.get("is_error") and emis[-1] == {"t": "ui_cmd", "cmd": "close"}
                  and 'workspace = "3"' in hypr[-1])
            r = asyncio.run(A.affichage.handler({"action": "montrer_fenetre", "address": "0xa"}))
            check("« montre VS Code » → sa fenêtre au premier plan (rien n'est fermé)", not r.get("is_error") and "address:0xa" in hypr[-1]
                  and not fermees, txt(r))
            r = asyncio.run(A.affichage.handler({"action": "interface"}))
            check("« range VS Code / reviens » → l'interface revient", not r.get("is_error") and emis[-1] == {"t": "ui_cmd", "cmd": "open"})
        finally:
            ui_hook.emit, workspaces._hypr = real_emit, real_hypr
        r = asyncio.run(A.affichage.handler({"action": "fermer_fenetre", "address": "0xa"}))
        check("fermer une fenêtre du propriétaire (VS Code) → refusé", r.get("is_error") and not fermees, txt(r))
        r = asyncio.run(A.affichage.handler({"action": "fermer_fenetre", "address": "0xb"}))
        check("fermer une fenêtre de Jarvis → fait", not r.get("is_error") and fermees == [mienne], txt(r))
        r = asyncio.run(A.affichage.handler({"action": "etat"}))
        d = json.loads(txt(r))
        check("état : interface ET bureaux (à qui est chaque fenêtre, où il est)", d["bureaux"][0]["il_y_est"]
              and d["bureaux"][0]["fenetres"][0]["a"] == "inconnu" and "interface" in d)
    finally:
        ui_hook.show, workspaces.snapshot, workspaces.close_windows = real_show, real_snap, real_close
        ui_hook.etat_interface, ui_hook.fermetures[:] = {}, []

    print("tout est vert" if not FAILS else f"{len(FAILS)} échec(s)")
    return 1 if FAILS else 0


if __name__ == "__main__":
    raise SystemExit(main())
