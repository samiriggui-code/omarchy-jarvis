"""Banc du 22/12 au soir : constellation à la demande, rangement avant d'afficher, timeline sans fin, sons du check, barre du haut.

    cd omarchy/interface && npx next build && /usr/bin/python3 tests/banc_interface.py <dossier de sortie>
"""
from __future__ import annotations

import functools
import http.server
import json
import sys
import threading
import time
from pathlib import Path

ICI = Path(__file__).resolve().parent
sys.path.insert(0, str(ICI))
from banc import OUT, FauxCore  # noqa: E402
from banc_constellation import AGENDA, BOITES, MAILS  # noqa: E402
from banc_controle import SYSTEMES, constat  # noqa: E402
from banc_mondes import espion  # noqa: E402
from banc_orbe import Chromium, capture  # noqa: E402

TOTAL = 60          # jours de mémoire du faux Core
# À midi : tard le soir, un jour disparaissait au changement d'heure du 25 octobre.
BASE = time.mktime((*time.localtime()[:3], 12, 0, 0, 0, 0, -1)) if time.localtime().tm_hour >= 13 else time.time() - 600


def paquet(avant: str) -> dict:
    """Comme mondes.fil_avant : des jours entiers, du plus récent au plus ancien, dix à la fois."""
    jours = []
    for j in range(TOTAL):
        t = BASE - j * 86400
        cle = time.strftime("%Y-%m-%d", time.localtime(t))
        if avant and cle >= avant:
            continue
        jours.append({"jour": cle, "moments": [{"t": round((t - 60 * (5 - k)) * 1000), "qui": "", "dit": f"Demande {j}-{k}", "rep": "Réponse. " * 30} for k in range(5)]})
        if len(jours) == 10:
            return {"avant": avant, "jours": jours, "suite": cle if j + 1 < TOTAL else ""}
    return {"avant": avant, "jours": jours, "suite": ""}


def main() -> None:
    sortie = Path(sys.argv[1])
    sortie.mkdir(parents=True, exist_ok=True)
    core, erreurs = FauxCore(), []
    h = functools.partial(type("Muet", (http.server.SimpleHTTPRequestHandler,), {"log_message": lambda *a: None}), directory=str(OUT))
    web = http.server.ThreadingHTTPServer(("127.0.0.1", 0), h)
    threading.Thread(target=web.serve_forever, daemon=True).start()
    c = Chromium()
    servis = 0

    def verifier(cond: object, msg: str, detail: object = "") -> None:
        print("  OK   " if cond else "  ÉCHEC", msg, "" if cond else detail, flush=True)
        if not cond:
            erreurs.append(msg)

    def servir() -> None:
        nonlocal servis
        dits = [d for d in c.js("window.__dits") or [] if d.startswith("graphe:monde fil")]
        for d in dits[servis:]:
            core.send({"t": "media", "kind": "fil_etat", **paquet(d.removeprefix("graphe:monde fil").strip())})
        servis = len(dits)

    def souris(genre: str, x: float, y: float, **plus: object) -> None:
        c.appel("Input.dispatchMouseEvent", {"type": genre, "x": x, "y": y, **plus})

    def cliquer(sel: str) -> None:
        p = c.js(f"(() => {{ const r = document.querySelector({json.dumps(sel)}).getBoundingClientRect(); return [r.x + r.width / 2, r.y + r.height / 2]; }})()")
        for g in ("mousePressed", "mouseReleased"):
            souris(g, *p, button="left", clickCount=1)

    def dire(texte: str) -> None:
        core.send({"t": "text", "role": "user", "text": texte})
        time.sleep(0.6)

    visibles = lambda: [b[0] for b in c.js(BOITES)]  # noqa: E731
    enmonde = "document.querySelector('[data-explorer]').getAttribute('aria-pressed') === 'true'"
    try:
        c.appel("Page.enable")
        espion(c)
        c.appel("Page.navigate", {"url": f"http://127.0.0.1:{web.server_address[1]}/?ws={core.port}&scene=vivante"})
        t = time.time()
        while (not core.client or not c.js("!!document.querySelector('[data-orbe] canvas')")) and time.time() - t < 20:
            time.sleep(0.2)
        time.sleep(2)
        capture(c, None, sortie / "0-repos.png")
        barre = c.js("[...document.querySelectorAll('button')].map(b => b.innerText.trim()).filter(Boolean)")
        verifier(any("CONSTELLATION" in b for b in barre) and not any("EXPLORER" in b for b in barre), "la barre du haut dit CONSTELLATION", barre)

        core.send({"t": "media", "kind": "constellation", "montrer": True})
        time.sleep(4)
        verifier(c.js(enmonde) and c.js("document.querySelectorAll('.dp-mots').length") >= 16, "« affiche ta constellation » : les familles autour de l'orbe")
        capture(c, None, sortie / "1-constellation.png")
        core.send({"t": "media", "kind": "constellation", "montrer": False})
        time.sleep(2)
        verifier(not c.js(enmonde), "« ferme la constellation »")

        # Rangement avant d'afficher
        cliquer("[aria-label='Écrire à Jarvis / stop']")
        time.sleep(0.8)
        verifier(c.js("!!document.querySelector('[data-chat]')"), "le chat s'ouvre d'un clic sur l'orbe")
        sons = c.js("(window.__jarvisSons || []).map(s => s.son)") or []
        verifier("clic" in sons, "un clic s'entend", sons)
        dire("Montre mes mails.")
        core.send({"t": "media", **MAILS})
        time.sleep(3)
        mails = visibles()
        verifier(mails and not c.js("!!document.querySelector('[data-chat]')"), "une fenêtre s'affiche : le chat se ferme de lui-même", mails)
        dire("Et mon agenda ?")
        core.send({"t": "media", **AGENDA})
        time.sleep(3)
        apres = visibles()
        verifier(apres and not set(mails) & set(apres), "la demande suivante range les fenêtres d'avant", (mails, apres))
        capture(c, None, sortie / "2-range.png")
        core.send({"t": "media", **MAILS})
        time.sleep(3)
        verifier(set(apres) <= set(visibles()) and len(visibles()) == 2, "deux fenêtres de la même demande restent ensemble", visibles())
        core.send({"t": "media", "kind": "constellation", "montrer": True})
        time.sleep(3)
        verifier(c.js(enmonde) and not visibles(), "la constellation range tout avant de s'ouvrir", visibles())
        dire("Mes mails.")
        core.send({"t": "media", **MAILS})
        time.sleep(3)
        verifier(not c.js(enmonde) and visibles(), "une fenêtre demandée referme la constellation", visibles())
        cliquer("[aria-label='Écrire à Jarvis / stop']")
        time.sleep(0.6)
        c.js("(() => { const e = document.querySelector('[data-chat] textarea'); Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype, 'value').set.call(e, 'je suis en train'); e.dispatchEvent(new Event('input', { bubbles: true })); })()")
        dire("Mon agenda.")
        core.send({"t": "media", **AGENDA})
        time.sleep(2)
        verifier(c.js("document.querySelector('[data-chat] textarea')?.value") == "je suis en train", "une phrase en cours d'écriture n'est pas perdue")
        c.js("document.querySelector('[data-chat] button[title^=Fermer]').click()")

        icones = c.js("[...document.querySelectorAll('button')].map(b => b.innerText.trim()).filter(t => /^Mails|^Rendez/.test(t))") or []
        verifier(len(icones) == len(set(icones)), "un sujet redemandé n'a qu'une icône en bas", icones)

        # La timeline : large, elle défile, et remonte jusqu'au début
        servir()
        cliquer(".tl-bord")
        time.sleep(0.6)
        servir()
        time.sleep(1)
        capture(c, None, sortie / "3-timeline.png")
        r = c.js("(() => { const r = document.querySelector('.tl-panneau').getBoundingClientRect(), l = document.querySelector('.tl-liste'); return [r.width, l.scrollTop + l.clientHeight >= l.scrollHeight - 4, l.scrollHeight > l.clientHeight]; })()")
        verifier(r[0] >= 450 and r[1] and r[2], "ouverte : large, sur maintenant, et elle défile", r)
        p = c.js("(() => { const r = document.querySelector('.tl-liste').getBoundingClientRect(); return [r.x + 200, r.y + 200]; })()")
        for _ in range(140):
            souris("mouseWheel", *p, deltaX=0, deltaY=-900)
            time.sleep(0.12)
            servir()
            if "début" in (c.js("document.querySelector('.tl-fin').innerText") or "") and c.js("document.querySelector('.tl-liste').scrollTop") < 5:
                break
        jours = c.js("document.querySelectorAll('.tl-liste [data-jour]').length")
        verifier(jours >= TOTAL, f"à la molette, on remonte les {TOTAL} jours jusqu'au premier", jours)
        verifier(c.js("[...document.querySelectorAll('.tl-liste [data-jour]')].every((e, i, l) => !i || l[i - 1].dataset.jour < e.dataset.jour)"), "les jours sont dans l'ordre, sans doublon")
        capture(c, None, sortie / "4-timeline-debut.png")
        c.js("document.querySelector('[data-echange]').click()")
        time.sleep(0.4)
        verifier(c.js("document.querySelectorAll('[data-echange][aria-expanded=true]').length") == 1, "un échange se déplie d'un clic")
        cliquer(".tl-bas")
        time.sleep(1.5)
        verifier(c.js("(() => { const l = document.querySelector('.tl-liste'); return l.scrollTop + l.clientHeight >= l.scrollHeight - 60; })()"), "« Revenir à maintenant »")
        souris("mousePressed", 1500, 900, button="left", clickCount=1)
        souris("mouseReleased", 1500, 900, button="left", clickCount=1)
        time.sleep(0.5)
        verifier(not c.js("!!document.querySelector('.tl-panneau')"), "un clic ailleurs la referme")

        # Le check s'entend, même quand Jarvis écoute
        c.js("window.__jarvisSons = []")
        core.send({"t": "state", "state": "listening"})
        core.send({"t": "media", "kind": "controle_etat", "phase": "debut", "ouvrir": True, "quand": time.time(), "systemes": SYSTEMES})
        for s in SYSTEMES:
            for q in s["p"]:
                core.send({"t": "media", "kind": "controle_etat", "phase": "points", "points": [constat(q["code"], q["n"])]})
        time.sleep(16)
        capture(c, None, sortie / "5-check.png")
        sons = c.js("(window.__jarvisSons || []).map(s => s.son)") or []
        verifier(sons.count("carte") > 8 and "familles" in sons, "le check s'entend : le départ, puis chaque point", {k: sons.count(k) for k in set(sons)})
    finally:
        c.fermer() if hasattr(c, "fermer") else None
        web.shutdown()
    print("ÉCHECS :" if erreurs else "tout est vert", erreurs or "")
    sys.exit(bool(erreurs))


if __name__ == "__main__":
    main()
