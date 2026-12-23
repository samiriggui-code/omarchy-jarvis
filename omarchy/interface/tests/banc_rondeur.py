"""Test de rondeur de l'orbe (22/12, docs/claude/handoff/2026-12-21-veille-orbe/SPEC-ORBE.md §7) : au repos, une sphère
exacte, et elle y revient toujours.

La VRAIE page compilée (out/) est ouverte dans un Chromium à part, sans écran (banc_orbe.Chromium), devant un faux Core
(banc.FauxCore) qui joue les états de Jarvis. À chaque mesure, tout le HUD est masqué sauf le canevas de l'orbe, sur fond
noir ; on capture ce canevas, puis on mesure, dans la page, le rayon du contour par secteurs de 10° autour du centre.
L'écart entre le plus grand et le plus petit rayon doit rester sous 1 % au repos : au démarrage, après la réflexion et
après la parole (et après l'écoute), pour l'orbe de Jarvis et pour la vue Veille (et après une alerte). Pendant la voix de samir, la réflexion
et la voix de Jarvis, la même mesure doit voir l'orbe déformée : c'est l'autre moitié de la règle.

    cd omarchy/interface && npx next build && /usr/bin/python3 tests/banc_rondeur.py <dossier de sortie>
"""
from __future__ import annotations

import base64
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
from banc_orbe import Chromium, attendre  # noqa: E402

SEUIL_REPOS = 1.0      # % : l'écart de rayon permis au repos (§7)
SEUIL_DEFORME = 2.0    # % : l'écart que la voix et la réflexion doivent au moins produire
SECTEURS = 36          # secteurs de 10°
RETOUR = 4.0           # s : la forme revient à 0 en ~2,6 s (lissage 2,2/s jusqu'à 0,003), les ondes en < 1 s
RETOUR_ALERTE = 10.0   # s : l'énergie d'une alerte retombe plus lentement (0,9/s jusqu'à 0,003), puis la forme

# Masque tout sauf le canevas visé, sur fond noir, et rend son cadre (coordonnées de la page).
MASQUER = """((sel) => {
const c = document.querySelector(sel);
if (!c) return null;
c.setAttribute('data-rondeur', '');
let s = document.getElementById('__rondeur');
if (!s) { s = document.createElement('style'); s.id = '__rondeur'; document.head.appendChild(s); }
s.textContent = 'html,body{background:#000!important} body *{visibility:hidden!important} canvas[data-rondeur]{visibility:visible!important}';
const r = c.getBoundingClientRect();
return [r.left, r.top, r.width, r.height]; })"""
DEMASQUER = """(() => { document.getElementById('__rondeur')?.remove();
document.querySelectorAll('[data-rondeur]').forEach(c => c.removeAttribute('data-rondeur')); return true; })()"""

# Le rayon du contour par secteur : pixels plus lumineux que le seuil, centre = milieu de leur cadre, rayon d'un secteur =
# le plus loin de ses pixels. Rend l'écart (max − min) / moyenne, en %.
MESURER = """(async (png, n) => {
const img = new Image(); img.src = 'data:image/png;base64,' + png; await img.decode();
const W = img.width, H = img.height, cv = document.createElement('canvas'); cv.width = W; cv.height = H;
const g = cv.getContext('2d'); g.drawImage(img, 0, 0);
const d = g.getImageData(0, 0, W, H).data, lum = new Float32Array(W * H);
let max = 0;
for (let i = 0; i < W * H; i++) { lum[i] = 0.2126 * d[4*i] + 0.7152 * d[4*i+1] + 0.0722 * d[4*i+2]; if (lum[i] > max) max = lum[i]; }
const seuil = Math.max(12, max * 0.12);
let x0 = W, y0 = H, x1 = -1, y1 = -1;
for (let y = 0; y < H; y++) for (let x = 0; x < W; x++) if (lum[y*W + x] > seuil) {
  if (x < x0) x0 = x; if (x > x1) x1 = x; if (y < y0) y0 = y; if (y > y1) y1 = y; }
if (x1 < 0) return null;
const cx = (x0 + x1) / 2, cy = (y0 + y1) / 2, r = new Float32Array(n);
for (let y = y0; y <= y1; y++) for (let x = x0; x <= x1; x++) if (lum[y*W + x] > seuil) {
  const dx = x - cx, dy = y - cy, k = Math.min(n - 1, Math.floor(((Math.atan2(dy, dx) + Math.PI) / (2 * Math.PI)) * n));
  const q = Math.hypot(dx, dy); if (q > r[k]) r[k] = q; }
const rs = [...r], lo = Math.min(...rs), hi = Math.max(...rs), moy = rs.reduce((a, b) => a + b, 0) / n;
return {ecart_pct: Math.round(10000 * (hi - lo) / moy) / 100, r_min: Math.round(lo * 10) / 10, r_max: Math.round(hi * 10) / 10,
  r_moyen: Math.round(moy * 10) / 10, centre: [cx, cy], seuil: Math.round(seuil)}; })"""


def mesurer(c: Chromium, selecteur: str, sortie: Path, nom: str) -> dict:
    cadre = c.js(f"{MASQUER}({json.dumps(selecteur)})")
    if not cadre:
        return {"erreur": f"canevas introuvable : {selecteur}"}
    time.sleep(0.15)   # une image sans le reste du HUD
    m = 8
    clip = {"x": max(0, cadre[0] - m), "y": max(0, cadre[1] - m), "width": cadre[2] + 2 * m, "height": cadre[3] + 2 * m, "scale": 1}
    png = c.appel("Page.captureScreenshot", {"format": "png", "clip": clip}).get("data")
    c.js(DEMASQUER)
    if not png:
        return {"erreur": "capture vide"}
    (sortie / f"{nom}.png").write_bytes(base64.b64decode(png))
    r = c.js(f"{MESURER}({json.dumps(png)}, {SECTEURS})") or {"erreur": "aucun pixel allumé"}
    r["capture"] = f"{nom}.png"
    return r


def cliquer(c: Chromium, texte: str) -> bool:
    return bool(c.js(f"(() => {{ const b = [...document.querySelectorAll('button')].find(b => b.textContent.includes({json.dumps(texte)})); "
                     "if (b) b.click(); return !!b; })()"))


def parler(core: FauxCore, secondes: float) -> None:
    """Samir parle : Jarvis écoute et le niveau du micro arrive, comme celui de la parole."""
    attendre(core, "speaking", secondes)   # « speaking » ne fait qu'envoyer un niveau de voix ; l'état reste l'écoute


def parcours(c: Chromium, core: FauxCore, sortie: Path) -> tuple[dict, list[str]]:
    bilan: dict = {}
    erreurs: list[str] = []

    def etape(nom: str, selecteur: str, repos: bool) -> None:
        r = mesurer(c, selecteur, sortie, nom)
        bilan[nom] = r
        e = r.get("ecart_pct")
        print(nom, json.dumps(r, ensure_ascii=False), flush=True)
        if e is None:
            erreurs.append(f"{nom} : {r.get('erreur')}")
        elif repos and e >= SEUIL_REPOS:
            erreurs.append(f"{nom} : écart de rayon {e} % (au repos, moins de {SEUIL_REPOS} %)")
        elif not repos and e < SEUIL_DEFORME:
            erreurs.append(f"{nom} : écart {e} %, la mesure ne voit pas la houle (au moins {SEUIL_DEFORME} % attendus)")

    jarvis = '[data-orbe="nouvelle"] canvas'
    core.send({"t": "state", "state": "idle"})
    attendre(core, "idle", RETOUR)
    etape("jarvis-1-demarrage", jarvis, True)

    core.send({"t": "state", "state": "listening"})
    parler(core, 4.0)
    etape("jarvis-1a-pendant-voix-de-samir", jarvis, False)
    core.send({"t": "state", "state": "idle"})
    attendre(core, "idle", RETOUR)
    etape("jarvis-1b-apres-ecoute", jarvis, True)

    core.send({"t": "state", "state": "thinking"})
    attendre(core, "thinking", 4.0)
    etape("jarvis-2-pendant-reflexion", jarvis, False)
    core.send({"t": "state", "state": "idle"})
    attendre(core, "idle", RETOUR)
    etape("jarvis-3-apres-reflexion", jarvis, True)

    core.send({"t": "state", "state": "speaking"})
    attendre(core, "speaking", 5.0)
    etape("jarvis-4-pendant-parole", jarvis, False)
    core.send({"t": "state", "state": "idle"})
    attendre(core, "idle", RETOUR)
    etape("jarvis-5-apres-parole", jarvis, True)

    # La vue Veille, sans données : rien que le nuage (les faisceaux des menaces ne sont pas de la sphère).
    if not (cliquer(c, "OBSERVATOIRE") and cliquer(c, "Veille")):
        erreurs.append("Observatoire ou onglet Veille absent")
        return bilan, erreurs
    veille = "[data-vue-veille] canvas"
    attendre(core, "idle", 3.0 + RETOUR)
    etape("veille-1-demarrage", veille, True)
    core.send({"t": "state", "state": "listening"})
    parler(core, 4.0)
    etape("veille-1a-pendant-voix-de-samir", veille, False)
    core.send({"t": "state", "state": "idle"})
    attendre(core, "idle", RETOUR)
    etape("veille-1b-apres-ecoute", veille, True)
    core.send({"t": "state", "state": "thinking"})
    attendre(core, "thinking", 4.0)
    core.send({"t": "state", "state": "idle"})
    attendre(core, "idle", RETOUR)
    etape("veille-2-apres-reflexion", veille, True)
    core.send({"t": "state", "state": "speaking"})
    attendre(core, "speaking", 5.0)
    etape("veille-3-pendant-parole", veille, False)
    core.send({"t": "state", "state": "idle"})
    attendre(core, "idle", RETOUR)
    etape("veille-4-apres-parole", veille, True)

    # Après une alerte et une plongée (menace simulée du mode démo), puis sans menaces : elle redevient une sphère.
    for bouton in ("MODE DÉMO", "SIMULER"):
        if not cliquer(c, bouton):
            erreurs.append(f"bouton {bouton} absent")
        attendre(core, "idle", 2.0)
    etape("veille-5-pendant-alerte", veille, False)
    attendre(core, "idle", 3.0)
    c.appel("Input.dispatchKeyEvent", {"type": "keyDown", "key": "Escape", "code": "Escape", "windowsVirtualKeyCode": 27})
    attendre(core, "idle", 0.5)
    if not cliquer(c, "QUITTER LA DÉMO"):
        erreurs.append("bouton QUITTER LA DÉMO absent")
    attendre(core, "idle", RETOUR_ALERTE)
    etape("veille-6-apres-alerte", veille, True)
    return bilan, erreurs


def main() -> None:
    sortie = Path(sys.argv[1])
    sortie.mkdir(parents=True, exist_ok=True)
    core = FauxCore()
    h = functools.partial(type("Muet", (http.server.SimpleHTTPRequestHandler,), {"log_message": lambda *a: None}), directory=str(OUT))
    web = http.server.ThreadingHTTPServer(("127.0.0.1", 0), h)
    threading.Thread(target=web.serve_forever, daemon=True).start()
    c = Chromium()
    try:
        c.appel("Page.navigate", {"url": f"http://127.0.0.1:{web.server_address[1]}/?ws={core.port}&orbe=nouvelle"})
        t = time.time()
        while (not core.client or not c.js("!!document.querySelector('[data-orbe] canvas')")) and time.time() - t < 20:
            time.sleep(0.2)
        bilan, erreurs = parcours(c, core, sortie)
    finally:
        c.fermer()
        web.shutdown()
    bilan["erreurs"] = erreurs
    (sortie / "rondeur.json").write_text(json.dumps(bilan, ensure_ascii=False, indent=1), encoding="utf-8")
    print("OK" if not erreurs else f"{len(erreurs)} ÉCHEC(S)", flush=True)
    sys.exit(1 if erreurs else 0)


if __name__ == "__main__":
    main()
