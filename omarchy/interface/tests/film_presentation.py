"""Jarvis présente ses capacités (22/12) : la vraie interface, des données d'exemple, sa vraie voix. Chaque plan suit une réplique ; l'orbe
reçoit le niveau réel de la voix, et la bande-son est celle que la page a demandée.

    /usr/bin/python3 tests/film_presentation.py <dossier des répliques 0.mp3…9.mp3> <sortie.mp4>
"""
from __future__ import annotations

import array
import base64
import functools
import http.server
import json
import subprocess
import sys
import threading
import time
from pathlib import Path

ICI = Path(__file__).resolve().parent
sys.path.insert(0, str(ICI))
from banc import OUT, FauxCore  # noqa: E402
from banc_controle import CHEMIN, SYSTEMES, constat  # noqa: E402
from banc_mondes import MAISON, RECHERCHE, apercus, espion  # noqa: E402
from banc_orbe import Chromium  # noqa: E402
from film_controle import HORLOGE  # noqa: E402
from film_traitement import MINUTEURS  # noqa: E402

_src = (ICI / "e2e_graphe.py").read_text()
_g: dict = {}
exec(_src[_src.index("def carte("):_src.index("CADRES = ")], _g)   # noqa: S102 — les cartes d'exemple du test du graphe, sans charger son harnais

IPS = 30
TEXTES = ["Bonjour. Je suis Jarvis, l'assistant de cette maison. J'écoute, je réfléchis, je réponds. Et désormais, je me montre.",
          "Voici ma constellation. Seize familles de capacités gravitent autour de moi. Il suffit d'en toucher une.",
          "La maison, par exemple. Elle prend ma place, et tend ses fils vers les vrais appareils.",
          "Une question ? La maison se dissout, et la même matière devient une planète.",
          "Mes personnages ont enfin un visage. Chacun a sa voix, et ses manies.",
          "Le graphe relie ce que je sais. Rien n'y est inventé, tout y est relié.",
          "Et le check. Ce qui va bien se tait. Ce qui cloche passe devant.",
          "Un clic, et la panne se déplie : sa cause, son chemin, et la réparation.",
          "La veille, enfin, garde un œil sur les menaces du moment.",
          "Samir voulait un assistant. Il a obtenu un majordome qui se fait livrer une constellation."]
PERSONAS = [("historien", "Charles, l'historien", "L'Histoire racontée comme un récit vivant."), ("conteur", "Marie, la conteuse", "Des contes doux, drôles et merveilleux."), ("prof", "Ingrid, la maîtresse", "Elle guide, sans donner la réponse."), ("coach", "Victoria, la coach", "Le sport et le bien-être."),
            ("scientifique", "Philippe, le scientifique", "Le pourquoi des choses."), ("chef", "Gaston, le chef", "Des recettes, étape par étape."), ("mathematicien", "Hugo, le mathématicien", "Les nombres et les énigmes."), ("espace", "Stella, l'astronaute", "Planètes, étoiles, constellations.")]
GENS = [{"cle": c, "genre": "personne", "nom": n, "texte": t, "image": f"/personas/{c}.png"} for c, n, t in PERSONAS]


def main() -> None:
    voix, sortie = Path(sys.argv[1]), Path(sys.argv[2])
    niveaux, durees = [], []
    for i in range(len(TEXTES)):
        a = array.array("h", subprocess.run(["ffmpeg", "-v", "error", "-i", str(voix / f"{i}.mp3"), "-f", "s16le", "-ar", "24000", "-ac", "1", "-"], capture_output=True, check=True).stdout)
        n = 24000 // IPS
        niveaux.append([min(1.0, (sum(x * x for x in a[k:k + n]) / n) ** 0.5 / 32768 * 5.5) for k in range(0, len(a) - n, n)])
        durees.append(len(a) / 24000)
    core = FauxCore()
    h = functools.partial(type("Muet", (http.server.SimpleHTTPRequestHandler,), {"log_message": lambda *a: None}), directory=str(OUT))
    web = http.server.ThreadingHTTPServer(("127.0.0.1", 0), h)
    threading.Thread(target=web.serve_forever, daemon=True).start()
    c = Chromium()
    muet = sortie.with_suffix(".muet.mp4")
    ff = subprocess.Popen(["ffmpeg", "-v", "error", "-y", "-f", "image2pipe", "-framerate", str(IPS), "-c:v", "mjpeg", "-i", "-", "-vf", "scale=1600:-2", "-c:v", "libx264", "-crf", "27", "-g", "30", "-pix_fmt", "yuv420p", "-movflags", "+faststart", str(muet)], stdin=subprocess.PIPE)
    images, debuts, main_, geste = [0], {}, [1700.0, 880.0], []

    def dit(m: dict) -> None:
        core.send(m)
        time.sleep(0.05)

    def souris(genre: str, bas: bool) -> None:
        x, y = main_
        c.appel("Input.dispatchMouseEvent", {"type": genre, "x": x, "y": y, "button": "left" if genre != "mouseMoved" or bas else "none", "buttons": int(bas), "clickCount": 1})
        c.js(f"window.__main({x},{y},{str(bas).lower()})")

    def viser(cible, secondes: float = 0.7, clic: bool = True, apres=None) -> None:
        """La main part vers une cible (sélecteur ou point), clique, puis `apres` s'exécute. Elle avance avec les images."""
        geste[:] = [{"c": cible, "n": max(1, round(secondes * IPS)), "i": 0, "de": list(main_), "clic": clic, "apres": apres}]

    def bouger() -> None:
        if not geste:
            return
        g = geste[0]
        if g["i"] >= g["n"]:
            geste.clear()
            if g["clic"]:
                souris("mousePressed", True)
                souris("mouseReleased", False)
            if g["apres"]:
                g["apres"]()
            return
        if isinstance(g["c"], str):
            p = c.js(f"(() => {{ const e = {g['c']}; if (!e) return null; const r = e.getBoundingClientRect(); return [r.x + r.width / 2, r.y + r.height / 2]; }})()")
            if not p:
                return
        else:
            p = g["c"]
        g["i"] += 1
        k = g["i"] / g["n"]
        k = k * k * (3 - 2 * k)
        main_[:] = [g["de"][0] + (p[0] - g["de"][0]) * k, g["de"][1] + (p[1] - g["de"][1]) * k]
        souris("mouseMoved", False)

    def image() -> None:
        bouger()
        c.js(f"window.__pas({1000 / IPS})")
        ff.stdin.write(base64.b64decode(c.appel("Page.captureScreenshot", {"format": "jpeg", "quality": 91}).get("data") or ""))   # type: ignore[union-attr]
        images[0] += 1

    def silence(secondes: float) -> None:
        for _ in range(round(secondes * IPS)):
            image()

    def parler(i: int, actions: list | None = None, montre: bool = True) -> None:
        debuts[i] = images[0] / IPS
        print(i, f"{debuts[i]:.1f} s", flush=True)
        actions = sorted(actions or [], key=lambda a: a[0])
        if montre:
            dit({"t": "text", "role": "jarvis", "text": TEXTES[i]})
        dit({"t": "state", "state": "speaking"})
        for k, v in enumerate(niveaux[i]):
            core.send({"t": "level", "v": round(v, 3)})
            while actions and k / IPS >= actions[0][0]:
                actions.pop(0)[1]()
            image()
        for _, f in actions:
            f()
        core.send({"t": "level", "v": 0})
        dit({"t": "state", "state": "idle"})

    def bouton(t: str) -> str:
        return f"[...document.querySelectorAll('button')].find(b => b.textContent.trim().toUpperCase().includes({json.dumps(t)}))"

    def sel(s: str) -> str:
        return f"document.querySelector({json.dumps(s)})"

    def monde(source: str, objets: list) -> None:
        core.send({"t": "media", "kind": "monde_etat", "source": source, "objets": objets})

    def controle(phase: str, **d: object) -> None:
        dit({"t": "media", "kind": "controle_etat", "phase": phase, **d})

    def graphe() -> None:
        dit({"t": "media", "kind": "graphe_etat", "ouvrir": True, "noeuds": _g["MAILS"], "liens": _g["LIENS"], "total": len(_g["MAILS"])})

    def check() -> None:
        controle("debut", quand=time.time(), systemes=SYSTEMES)
        controle("points", points=[constat(p["code"], p["n"]) for s in SYSTEMES for p in s["p"]])
        controle("fin", erreurs=[8, 5, 33, 7, 5, 3, 1, 3, 2, 2, 3, 6, 7, 15, 8, 7, 2, 2, 2, 2, 2, 3, 2, 4], duree=8.0)

    try:
        c.appel("Page.enable")
        c.appel("Page.addScriptToEvaluateOnNewDocument", {"source": HORLOGE + ";" + MINUTEURS})
        espion(c)
        c.appel("Page.navigate", {"url": f"http://127.0.0.1:{web.server_address[1]}/?ws={core.port}&scene=vivante"})
        t = time.time()
        while (not core.client or not c.js("!!document.querySelector('[data-orbe] canvas')")) and time.time() - t < 20:
            time.sleep(0.2)
        time.sleep(2)
        c.js("window.__tenir()")
        for _ in range(20):
            c.js("window.__pas(33)")
        t0 = c.js("performance.now()")
        c.js("window.__jarvisSons = []")
        silence(1.2)
        parler(0)
        silence(0.3)
        parler(1, [(0.2, lambda: viser(sel("[data-explorer]"), 0.8)), (3.5, lambda: viser((1500, 210), 0.8, False))])
        silence(1.6)
        parler(2, [(0.1, lambda: viser(sel('[data-corps="maison"] .dp-prise'), 0.8, True, lambda: monde("maison", MAISON)))])
        silence(1.4)

        def chercher() -> None:
            dit({"t": "text", "role": "user", "text": "Qu'est-ce qui change en janvier ?", "who": ""})
            dit({"t": "tool", "name": "WebSearch", "detail": "ce qui change en janvier"})

        def trouver() -> None:
            dit({"t": "result", "name": "WebSearch", "text": RECHERCHE})
            time.sleep(0.15)
            apercus(core)

        parler(3, [(0.1, chercher), (3.6, trouver)], montre=False)
        silence(2.4)
        viser(sel("[data-explorer]"), 0.6, True, lambda: c.js("setTimeout(() => document.querySelector('[data-explorer]').click(), 90)"))
        silence(3.6)
        parler(4, [(0.1, lambda: viser(sel('[data-corps="personas"] .dp-prise'), 0.8, True, lambda: monde("personas", GENS)))])
        silence(1.8)
        parler(5, [(0.1, lambda: viser(bouton("OBSERVATOIRE"), 0.8, True, graphe)), (4.6, lambda: viser(sel('[data-carte="email:1"]'), 0.8))])
        silence(1.4)
        parler(6, [(0.1, lambda: viser("[...document.querySelectorAll('button')].find(b => b.textContent.trim() === 'Check')", 0.7, True, check))])
        silence(2.0)
        controle("ordre", ordre="resultat")
        silence(3.2)
        parler(7, [(0.1, lambda: viser((1360, 580), 0.6, True, lambda: dit({"t": "media", "kind": "controle_chemin", "code": "MAC-1", **CHEMIN})))])
        silence(1.6)
        parler(8, [(0.1, lambda: viser("[...document.querySelectorAll('button')].find(b => b.textContent.trim() === 'Veille')", 0.7)), (1.4, lambda: viser(bouton("MODE DÉMO"), 0.6))])
        silence(1.8)
        # On quitte l'observatoire, le monde ouvert se range, et la constellation revient sur le dernier mot.
        parler(9, [(0.1, lambda: viser(bouton("JARVIS"), 0.6)), (1.0, lambda: viser(sel("[data-explorer]"), 0.4)), (3.6, lambda: viser(sel("[data-explorer]"), 0.3)),
                   (5.0, lambda: viser((1700, 880), 0.8, False))])
        silence(3.0)
        ff.stdin.close()   # type: ignore[union-attr]
        ff.wait()
        duree = images[0] / IPS
        c.js(f"""(() => {{ const s = (window.__jarvisSons || []).map((x) => ({{ ...x, t: (x.t - {t0}) / 1000 }})); window.__son = null; window.__bandeSon(s, {duree}).then(([g, d]) => {{ const p = new Int16Array(g.length * 2); for (let i = 0; i < g.length; i++) {{ p[2 * i] = Math.max(-1, Math.min(1, g[i])) * 32767; p[2 * i + 1] = Math.max(-1, Math.min(1, d[i])) * 32767; }} window.__o = new Uint8Array(p.buffer); window.__son = window.__o.length; }}); }})()""")
        t = time.time()
        while not c.js("!!window.__son") and time.time() - t < 60:
            time.sleep(0.3)
        brut = sortie.with_suffix(".pcm")
        with brut.open("wb") as f:
            for a in range(0, c.js("window.__son"), 3_000_000):
                f.write(base64.b64decode(c.js(f"(() => {{ let t = ''; const o = window.__o.subarray({a}, {a + 3_000_000}); for (let i = 0; i < o.length; i += 32768) t += String.fromCharCode(...o.subarray(i, i + 32768)); return btoa(t); }})()")))
        entrees = [x for i in range(len(TEXTES)) for x in ("-i", str(voix / f"{i}.mp3"))]
        filtre = ";".join(f"[{i + 2}:a]aresample=44100,pan=stereo|c0=c0|c1=c0,adelay={round(debuts[i] * 1000)}:all=1[v{i}]" for i in range(len(TEXTES)))
        filtre += ";[1:a]volume=1.1[s];[s]" + "".join(f"[v{i}]" for i in range(len(TEXTES))) + f"amix=inputs={len(TEXTES) + 1}:normalize=0,loudnorm=I=-16:TP=-1.5,afade=t=out:st={duree - 1.2:.2f}:d=1.2[a]"
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(muet), "-f", "s16le", "-ar", "44100", "-ac", "2", "-i", str(brut), *entrees, "-filter_complex", filtre, "-map", "0:v", "-map", "[a]", "-c:v", "copy", "-c:a", "aac", "-ar", "48000", "-b:a", "160k", "-t", f"{duree:.2f}", "-movflags", "+faststart", str(sortie)], check=True)
        print("FINI", round(duree, 1), "s", flush=True)
    finally:
        c.fermer()
        web.shutdown()


if __name__ == "__main__":
    main()
