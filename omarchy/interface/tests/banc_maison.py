"""Banc de la Maison et des Paramètres en orbite (Orbitale.tsx, MaisonScene.tsx, ParametresScene.tsx).

    cd omarchy/interface && npx next build && /usr/bin/python3 tests/banc_maison.py <dossier de sortie> [tablette]

Tout est d'exemple (`foyer`, `config`). JARVIS_BANC_PHOTOS=<dossier> : les photos détourées des appareils (elles vivent hors du dépôt). JARVIS_BANC_DONNEES=<dossier> : des réponses relevées en local, jamais dans le dépôt.
"""
from __future__ import annotations

import functools
import http.server
import json
import os
import sys
import threading
import time
from pathlib import Path

ICI = Path(__file__).resolve().parent
sys.path.insert(0, str(ICI))
from banc import OUT, FauxCore  # noqa: E402
from banc_mondes import espion  # noqa: E402
from banc_orbe import Chromium, capture  # noqa: E402

CATEGORIES = [("multimedia", "Multimédia"), ("securite", "Sécurité"), ("eclairage", "Éclairage et prises"), ("climat", "Climat"), ("ouvrants", "Ouvrants"), ("electromenager", "Électroménager"), ("energie", "Énergie"), ("reseau", "Réseau"),
              ("informatique", "Informatique"), ("mobiles", "Mobiles"), ("capteurs", "Capteurs")]


PHOTOS = {"radiateur": "sauter_syrtis_1000", "tv": "sony_kdl40ex521", "box": "box_freebox", "lave_linge": "lave_linge_samsung_8kg", "aspirateur": "tineco_floor_one", "routeur": "routeur_freebox", "repeteur": "repeteur_freebox", "serveur": "microserver_gen8", "tablette": "ipad_10",
          "telephone": "iphone_13_pro_max", "camera": "ezviz_h6c_2k"}


class Service(http.server.SimpleHTTPRequestHandler):
    """La page, et les photos des appareils sous /__photos/."""

    def log_message(self, *a: object) -> None:
        pass

    def translate_path(self, path: str) -> str:
        d = os.environ.get("JARVIS_BANC_PHOTOS")
        return str(Path(d) / Path(path).name) if d and path.startswith("/__photos/") else super().translate_path(path)


def _c(ident: str, nom: str, domaine: str, etat: str, **k: object) -> dict:
    return {"id": ident, "nom": nom, "domaine": domaine, "etat": etat, "classe": "", "pilotable": True, "critique": False, **k}


def _fiche(nom: str, famille: str, *actions: tuple) -> dict:
    return {"id": famille, "nom": nom, "fabricant": "Exemple", "famille": famille, "generique": True, "resume": "", "niveau": "pilotable", "voies": ["Home Assistant"], "note": "Appareil d'exemple.", "raccorder": "", "parametres": [], "caracteristiques": {"Classe": "A"},
            "actions": [{"cle": f"{g}{i}", "libelle": n, "groupe": g, "voie": "ha", "disponible": ok, "entite": "x.y", "service": "z", "raison": "" if ok else "sur l'appareil"} for i, (g, n, ok) in enumerate(actions)]}


def foyer() -> dict:
    ap: list[dict] = []

    def aj(nom: str, piece: str, typ: str, cat: str, etat: str, marche: bool, composants: list | None = None, fiche: dict | None = None, reseau: bool | None = None, mesure: str = "") -> None:
        ap.append({"id": f"d{len(ap)}", "nom": nom, "piece": piece, "etage": "", "type": typ, "categorie": cat, "modele": "", "fabricant": "Exemple", "etat": etat, "mesure": mesure, "en_marche": marche, "critique": False, "composants": composants or [], "fiche": fiche, "photo": PHOTOS.get(typ, "") if os.environ.get("JARVIS_BANC_PHOTOS") else "",
                   **({} if reseau is None else {"reseau": {"nom": nom, "type": typ, "fabricant": "Exemple", "en_ligne": reseau, "ip": "192.0.2.10", "mac": "00:00:5E:00:53:01", "connexion": "wifi", "bande": "5g", "signal": -54, "debit_rx": 120000, "debit_tx": 8000, "vu": time.time() - 7200}})})
    for nom, t, v in (("Radiateur du salon", 18.2, 19), ("Radiateur de la chambre", 17.1, 15.5), ("Radiateur du bureau", 17.6, 19)):
        n = nom.replace(" ", "_")
        aj(nom, nom.split(" du ")[-1].split(" de la ")[-1].capitalize(), "radiateur", "climat", "heat", True, [_c(f"climate.{n}", nom, "climate", "heat", actuelle=t, consigne=v, mini=7, maxi=30), *[_c(f"switch.{n}{i}", x, "switch", e) for i, (x, e) in enumerate((("Verrou enfant", "off"), ("Fenêtre ouverte", "on"), ("Anticipation", "on")))]],
           _fiche("Radiateur", "radiateur", ("Mode", "Confort", True), ("Mode", "Éco", True), ("Mode", "Hors gel", True), ("Réglages", "Étalonner", False)))
    tele = _fiche("Télévision", "tv", ("Télécommande", "Accueil", True), ("Télécommande", "Retour", True), ("Applications", "Plex", True), ("Applications", "Netflix", True), ("Applications", "YouTube", True), ("Réglages", "Mode image", False))
    aj("Télé du salon", "Salon", "tv", "multimedia", "playing", True, [_c("media_player.tv", "Télé du salon", "media_player", "playing", titre="Le grand bleu", appli="Plex", volume=32), _c("switch.tv", "Alimentation", "switch", "on")], tele, True)
    aj("Télé de la chambre", "Chambre", "tv", "multimedia", "off", False, [_c("switch.tv2", "Alimentation", "switch", "off")], tele, False)
    aj("Box du salon", "Salon", "box", "multimedia", "idle", True, [], tele, True)
    aj("Lave-linge", "Cuisine", "lave_linge", "electromenager", "run", True, [_c("sensor.l", "État de la machine", "sensor", "run", pilotable=False)], mesure="fini à 15 h 20")
    aj("Aspirateur", "Salon", "aspirateur", "electromenager", "docked", False, [], _fiche("Aspirateur", "aspirateur", ("Ménage", "Lancer", True), ("Ménage", "Rentrer", True)), True)
    aj("Box internet", "Salon", "routeur", "reseau", "on", True, [], None, True)
    aj("Répéteur", "Chambre", "repeteur", "reseau", "on", True, [], None, True)
    for nom, on in (("Ordinateur du bureau", True), ("Serveur de films", True), ("Portable", False), ("Stockage", False)):
        aj(nom, "Bureau", "serveur", "informatique", "en ligne" if on else "déconnecté", on, [], None, on)
    for nom, typ, on in (("Tablette du salon", "tablette", True), ("Tablette des enfants", "tablette", True), ("Téléphone", "telephone", False)):
        aj(nom, "Salon", typ, "mobiles", "en ligne" if on else "déconnecté", on, [], None, on)
    aj("Caméra", "Salon", "camera", "securite", "absent en ce moment", False, [], _fiche("Caméra", "camera", ("Caméra", "Que vois-tu ?", True)))
    aj("Électricité", "Entrée", "capteur", "capteurs", "240", True, [_c("sensor.w", "Puissance", "sensor", "240", classe="power", unite="W", pilotable=False)], mesure="240 W")
    return {"appareils": ap, "categories": [{"cle": c, "nom": n} for c, n in CATEGORIES], "synthese": {"en_ligne": 9, "reseau": 9, "en_marche": sum(a["en_marche"] for a in ap), "appareils": len(ap), "internet": True}, "decouverts": [],
            "equipements": [{"cle": c, "nom": n, "categorie": g, "nombre": 0} for c, n, g in (("alarme", "Alarme", "securite"), ("cameras", "Caméras", "securite"), ("serrure", "Serrures", "securite"), ("volets", "Volets roulants", "ouvrants"))],
            "bibliotheque": [{"id": "tv", "nom": "Télévision", "fabricant": "Exemple", "famille": "tv", "categorie": "multimedia", "generique": True, "niveau": "pilotable", "photo": "", "resume": "", "detecte": 2}]}


def config() -> dict:
    def r(cle: str, typ: str, valeur: object, libelle: str, **k: object) -> dict:
        return {"cle": cle, "type": typ, "valeur": valeur, "defaut": valeur, "libelle": libelle, "aide": "Ce que ce réglage change, en une phrase.", "source": "defaut", "verrou": False, "masque": False, "redemarrage": False, "a_redemarrer": False, "choix": [], "min": None, "max": None, "variable": "", **k}
    regs = [r("actif", "bool", True, "Actif"), r("vitesse", "float", 1.0, "Vitesse", min=0.5, max=2.0), r("mode", "choix", "calme", "Mode", choix=["calme", "vif", "auto"]), r("nom", "texte", "Jarvis", "Nom")]
    sec = [("voix", "Voix", "jarvis"), ("ecoute", "Écoute", "jarvis"), ("coupure", "Coupure de parole", "jarvis"), ("reveil", "Mot de réveil", "jarvis"), ("cerveau", "Cerveau", "jarvis"), ("memoire", "Mémoire", "jarvis"), ("connaissances", "Connaissances", "jarvis"), ("veilleur", "Veilleur", "jarvis"),
           ("interface", "Interface", "jarvis"), ("maison", "Maison", "maison"), ("appareils", "Appareils", "maison"), ("messages", "Messages", "maison"), ("famille", "Famille", "maison"), ("projets", "Projets", "travail"), ("serveurs", "Serveurs", "travail"), ("bureau", "Bureau", "travail"), ("securite", "Sécurité", "avance"), ("veille", "Veille", "avance")]
    return {"groupes": [{"id": g, "titre": t} for g, t in (("jarvis", "Jarvis"), ("maison", "Maison"), ("travail", "Travail"), ("avance", "Avancé"))], "sections": [{"id": i, "titre": t, "groupe": g, "aide": "Ce que règle cette rubrique.", "reglages": regs} for i, t, g in sec], "secrets": []}


def reponses() -> dict[str, dict]:
    vrai = os.environ.get("JARVIS_BANC_DONNEES")
    if vrai:
        out = {"/config/jeton": {"jeton": "x"}}
        for f in Path(vrai).glob("*.json"):
            try:
                out["/" + f.stem.replace("maison_", "maison/")] = json.loads(f.read_text())
            except ValueError:
                pass
        return out
    return {"/maison/etats": foyer(), "/config": config(), "/config/jeton": {"jeton": "x"}, "/modules": {"destinations": []}, "/experts": {"experts": []}, "/personas": {"personas": []}, "/appareils": {"appareils": []}}


def simuler(c, rep: dict) -> None:
    """Les Paramètres et la maison répondent depuis la page ; ce qui serait commandé est noté dans `__commandes`, rien ne part."""
    c.appel("Page.addScriptToEvaluateOnNewDocument", {"source": "window.__commandes = []; { const R = " + json.dumps(rep) + """, vrai = window.fetch; window.fetch = (u, o = {}) => {
      const url = String(u), m = url.match(/:8772(\\/[^?]*)|^(\\/maison\\/[^?]*)/); if (!m) return vrai(u, o); const ch = m[1] || m[2];
      if (o.method && o.method !== "GET") { window.__commandes.push([ch, o.body]); return Promise.resolve(new Response("{}", { status: 200 })); }
      if (ch.startsWith("/maison/photo/")) return vrai("/__photos/" + ch.split("/").pop()); const d = R[ch]; return Promise.resolve(new Response(JSON.stringify(d || {}), { status: d ? 200 : 404 })); }; }"""})


ASTRES = "[...document.querySelectorAll('.or-mots:not([data-part])')].map(e => { const m = new DOMMatrix(getComputedStyle(e).transform); return { cle: e.dataset.astre, role: e.dataset.role, o: +e.style.opacity, x: m.e, y: m.f, prise: e.dataset.prise }; })"


def main() -> None:
    sortie, tablette = Path(sys.argv[1]), "tablette" in sys.argv[2:]
    sortie.mkdir(parents=True, exist_ok=True)
    core, erreurs = FauxCore(), []
    h = functools.partial(Service, directory=str(OUT))
    web = http.server.ThreadingHTTPServer(("127.0.0.1", 0), h)
    threading.Thread(target=web.serve_forever, daemon=True).start()
    c = Chromium()

    def verifier(cond: object, msg: str, detail: object = "") -> None:
        print("  OK   " if cond else "  ÉCHEC", msg, "" if cond else detail, flush=True)
        if not cond:
            erreurs.append(msg)

    def astres() -> dict[str, dict]:
        return {a["cle"]: a for a in c.js(ASTRES) or []}   # type: ignore[union-attr]

    def voir(nom: str) -> None:
        capture(c, None, sortie / f"{nom}{'-tablette' if tablette else ''}.png")

    def toucher(sel: str) -> bool:
        """Un vrai toucher (ou clic) au milieu de l'élément : ce qui le couvre le reçoit à sa place."""
        p = c.js(f"(() => {{ const e = document.querySelector({json.dumps(sel)}); if (!e) return null; if (e.closest('.or-colonne')) e.scrollIntoView({{ block: 'center' }}); const r = e.getBoundingClientRect(); return [r.x + r.width / 2, r.y + r.height / 2]; }})()")
        if not p:
            return False
        if tablette:
            c.appel("Input.dispatchTouchEvent", {"type": "touchStart", "touchPoints": [{"x": p[0], "y": p[1]}]})   # type: ignore[index]
            c.appel("Input.dispatchTouchEvent", {"type": "touchEnd", "touchPoints": []})
        else:
            for t, b in (("mouseMoved", 0), ("mousePressed", 1), ("mouseReleased", 0)):
                c.appel("Input.dispatchMouseEvent", {"type": t, "x": p[0], "y": p[1], "button": "left" if t != "mouseMoved" else "none", "buttons": b, "clickCount": 1})   # type: ignore[index]
        return True

    def astre(cle: str) -> bool:
        return toucher(f'[data-astre="{cle}"] .or-prise')

    def debit() -> float:
        return float(c.js("new Promise((ok) => { let n = 0; const t = performance.now(), f = () => { n++; if (performance.now() - t > 2000) ok(n / 2); else requestAnimationFrame(f); }; requestAnimationFrame(f); })") or 0)   # type: ignore[arg-type]

    try:
        c.appel("Page.enable")
        c.appel("Runtime.enable")
        c.appel("Page.addScriptToEvaluateOnNewDocument", {"source": "window.__erreurs = []; addEventListener('error', e => __erreurs.push(String(e.message)));"})
        espion(c)
        simuler(c, reponses())
        if tablette:
            c.appel("Emulation.setDeviceMetricsOverride", {"width": 1280, "height": 800, "deviceScaleFactor": 1.5, "mobile": True})
            c.appel("Emulation.setTouchEmulationEnabled", {"enabled": True, "maxTouchPoints": 5})
        c.appel("Page.navigate", {"url": f"http://127.0.0.1:{web.server_address[1]}/?ws={core.port}&scene=vivante&vue=maison"})
        # L'accueil : la maison aux rayons X. Une pièce s'ouvre, un appareil mène à ses commandes, la villa ramène au plan.
        t = time.time()
        while time.time() - t < 12 and c.js("document.querySelector('.fv')?.dataset.pret") != "1":
            time.sleep(0.2)
        verifier(c.js("document.querySelector('.fv')?.dataset.pret") == "1", "la maison s'ouvre sur son plan aux rayons X")
        time.sleep(1.5)
        capture(c, None, sortie / "0-plan.png")
        toucher('.fv [data-mot="p0"]')
        time.sleep(1.8)
        capture(c, None, sortie / "0-plan-piece.png")
        verifier(c.js("+(document.querySelector('.fv [data-mot=\"l0\"]')?.style.opacity || 0) > .5"), "toucher une pièce montre ses appareils")
        toucher('.fv [data-mot="l0"]')
        time.sleep(2.2)
        capture(c, None, sortie / "0-plan-appareil.png")
        verifier(c.js("!!document.querySelector('[data-role=sujet]') && !document.querySelector('.fv')"), "toucher un appareil l'ouvre avec ses commandes, le plan est rentré dans la villa")
        toucher('[data-astre="maison"] .or-prise')
        time.sleep(3)
        verifier(c.js("!!document.querySelector('.fv')"), "la villa ramène au plan")
        toucher('[data-groupe="categorie"]')
        t = time.time()
        while (not core.client or not c.js("document.querySelectorAll('.or-mots').length > 3")) and time.time() - t < 20:
            time.sleep(0.1)
        time.sleep(0.9)
        voir("m0-naissance")
        time.sleep(4)
        a = astres()
        verifier(a.get("maison", {}).get("role") == "centre" and sum(x["role"] == "ronde" for x in a.values()) == 11, "la villa au centre, ses onze familles en orbite", a)
        verifier(not c.js("!!document.querySelector('[data-explorer], [data-observatoire-ouvrir], [aria-label=\"Ouvrir les paramètres\"]')"), "rien que la maison : ni Explorer, ni Paramètres, ni Observatoire")
        avant = {k: v["x"] for k, v in a.items() if v["role"] == "ronde"}
        time.sleep(1.5)
        verifier(max(abs(v["x"] - avant[k]) for k, v in astres().items() if k in avant) > 25, "les familles gravitent sans cesse")
        voir("m1-familles")
        print("        images par seconde :", debit())
        for _ in range(60):   # sa famille passe devant
            if (astres().get("f:categorie:climat") or {}).get("o", 0) > 0.85:
                break
            c.js("document.querySelector('.or-roue') && document.querySelector('.or-roue').dispatchEvent(new WheelEvent('wheel', { deltaY: 1, bubbles: true }))")
            time.sleep(0.5)
        astre("f:categorie:climat")
        time.sleep(0.75)
        voir("m2-passage")
        time.sleep(3.4)
        a = astres()
        verifier(a.get("f:categorie:climat", {}).get("role") == "centre" and a["maison"]["role"] == "chemin" and any(x["role"] == "ronde" for x in a.values()), "Climat prend le centre, la villa se range, ses appareils sortent", a)
        voir("m3-climat")
        radiateur = next(k for k, v in a.items() if v["role"] == "ronde")
        astre(radiateur)
        time.sleep(0.6)
        voir("m4-passage")
        time.sleep(3)
        a = astres()
        verifier(a.get(radiateur, {}).get("role") == "sujet" and c.js("!!document.querySelector('.or-colonne .or-cadran')"), "un radiateur vient devant, avec son cadran", a)
        voir("m5-radiateur")
        v0 = c.js("+document.querySelector('.or-cadran').getAttribute('aria-valuenow')")
        toucher('.or-colonne [aria-label="Plus chaud"]')
        time.sleep(1.2)
        cmd = c.js("window.__commandes") or []
        verifier(cmd and json.loads(cmd[-1][1])["action"] == "consigne" and json.loads(cmd[-1][1])["valeur"] == v0 + 0.5, "« plus chaud » règle la consigne d'un demi-degré, une seule fois", cmd)   # type: ignore[index]
        n = len(cmd)   # type: ignore[arg-type]
        if toucher('.or-colonne .or-inter[role="switch"]'):
            time.sleep(0.5)
            verifier(c.js("!!document.querySelector('.or-accord')") and len(c.js("window.__commandes")) == n, "allumer ou éteindre demande d'abord l'accord")   # type: ignore[arg-type]
            voir("m6-accord")
            toucher(".or-accord .or-b[data-on]")
            time.sleep(0.4)
            verifier(len(c.js("window.__commandes")) == n + 1 and not c.js("!!document.querySelector('.or-accord')"), "confirmer envoie la commande")   # type: ignore[arg-type]
        toucher('[data-onglet="reseau"]')
        time.sleep(1)
        verifier(c.js("document.querySelector('.or-colonne').innerText.includes('Réseau')"), "réseau et mesures")
        astre("maison")
        time.sleep(3.6)
        verifier(astres()["maison"]["role"] == "centre", "toucher la petite villa ramène à la maison", astres())
        voir("m7-retour")
        core.send({"t": "media", "kind": "maison_cmd", "op": "categorie", "cle": "multimedia"})
        time.sleep(3.6)
        verifier(astres().get("f:categorie:multimedia", {}).get("role") == "centre", "Jarvis ouvre une famille", astres())
        voir("m8-multimedia")
        tele = next((k for k, v in astres().items() if v["role"] == "ronde"), "")
        astre(tele)
        time.sleep(3)
        voir("m9-tele")
        core.send({"t": "media", "kind": "maison_cmd", "op": "categorie", "cle": "ouvrants"})
        time.sleep(3.2)
        voir("m10-vide")
        core.send({"t": "media", "kind": "maison_cmd", "op": "retour"})
        time.sleep(1.5)
        toucher('[data-groupe="piece"]')
        time.sleep(4)
        voir("m11-pieces")
        toucher(".or-orbe")
        time.sleep(1.5)
        verifier(not c.js("!!document.querySelector('.or')") and not c.js("!!document.querySelector('[data-chat]')"), "l'orbe ramène à Jarvis, sans ouvrir le chat")

        toucher('[aria-label="Ouvrir les paramètres"]')
        time.sleep(5)
        a = astres()
        verifier(a.get("parametres", {}).get("role") == "centre" and sum(x["role"] == "ronde" for x in a.values()) == 11, "les Paramètres en orbite", a)
        voir("p1-roue")
        toucher('.or-choix [data-groupe="jarvis"]')
        time.sleep(4)
        voir("p2-jarvis")
        window = {"detail": {"op": "section", "section": "voix"}}
        c.js(f"window.dispatchEvent(new CustomEvent('jarvis-parametres-cmd', {json.dumps(window)}))")
        time.sleep(3.4)
        a = astres()
        verifier(a.get("s:voix", {}).get("role") == "sujet" and c.js("document.querySelectorAll('.or-colonne .rg').length") >= 3, "Jarvis ouvre la voix, ses réglages en sortent", a)   # type: ignore[operator]
        if not os.environ.get("JARVIS_BANC_DONNEES"):
            n = len(c.js("window.__commandes"))   # type: ignore[arg-type]
            verifier(not c.js("!!document.querySelector('.rg-pied .or-b')"), "rien à enregistrer tant que rien n'a changé")
            toucher(".rg-choix button:nth-child(2)")
            time.sleep(0.4)
            verifier(len(c.js("window.__commandes")) == n and c.js("!!document.querySelector('.rg-pied .or-b[data-on]')"), "choisir n'enregistre pas : le bouton apparaît")   # type: ignore[arg-type]
            toucher(".rg-pied .or-b[data-on]")
            time.sleep(0.6)
            cmd = c.js("window.__commandes") or []
            verifier(len(cmd) == n + 1 and cmd[-1][0] == "/config/voix" and "vif" in cmd[-1][1], "« Enregistrer » envoie ce réglage, et lui seul", cmd)   # type: ignore[arg-type, index]
        voir("p3-voix")
        astre("parametres")
        time.sleep(3)
        astre("parametres")
        time.sleep(3)
        voir("p4-tableau")
        toucher(".or-orbe")
        time.sleep(1.2)
        verifier(not c.js("!!document.querySelector('[data-parametres-scene]')"), "l'orbe referme les Paramètres")
        verifier(not c.js("window.__erreurs"), "aucune erreur dans la page", c.js("window.__erreurs"))
    finally:
        c.fermer()
        web.shutdown()
    print("ÉCHECS :", erreurs) if erreurs else print("tout est bon")
    sys.exit(bool(erreurs))


if __name__ == "__main__":
    main()
