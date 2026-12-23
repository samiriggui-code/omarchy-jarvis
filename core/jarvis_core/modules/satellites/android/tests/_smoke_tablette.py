"""Test : la tablette murale (tablette.py, 4/11), par ses vrais points d'entrée.

Un vrai serveur TLS (page + WebSocket) sur un port libre de 127.0.0.1, un vrai client qui ne fait confiance qu'à
l'autorité de Jarvis ; un faux Home Assistant derrière le tunnel ; les modèles de réveil et de fin de phrase sont
remplacés (pas d'onnx dans le test). Dossier de la tablette dans un répertoire temporaire. Sans réseau extérieur.

    cd core && .venv/bin/python -m jarvis_core.tests tablette
"""
from __future__ import annotations

import asyncio
import base64
import io
import json
import os
import ssl
import sys
import tempfile
import time
import wave
from pathlib import Path

TMP = Path(tempfile.mkdtemp(prefix="jarvis-tablette-"))
os.environ["JARVIS_TABLETTE_DIR"] = str(TMP / "tablette")
ECHECS: list[str] = []


def check(nom: str, ok: bool, detail: str = "") -> None:
    print(("  OK  " if ok else "  ÉCHEC  ") + nom + (f" — {detail}" if detail and not ok else ""))
    if not ok:
        ECHECS.append(nom)


class FauxRegistre:
    def __init__(self) -> None:
        self.inscrits: dict[str, dict] = {}

    def register(self, device_id: str, **k: object) -> None:
        self.inscrits[device_id] = {"meta": k, "caps": []}

    def update_capabilities(self, device_id: str, caps: list) -> None:
        self.inscrits[device_id]["caps"] = [c["name"] for c in caps]

    def heartbeat(self, device_id: str) -> None:
        self.inscrits[device_id]["vu"] = time.time()


class FauxReveil:
    def __init__(self) -> None:
        self.n = 0

    def predict(self, x: object) -> dict:
        self.n += 1
        return {"hey_jarvis": 0.9 if self.n == 2 else 0.0}

    def reset(self) -> None:
        pass


class FauxFin:
    """La phrase finit au 6e bloc après le réveil."""

    def __init__(self, *a: object, **k: object) -> None:
        self.n = 0

    def feed(self, x: object, rms: float, **k: object) -> bool:
        self.n += 1
        return self.n >= 6


async def _http(port: int, chemin: str, ctx: ssl.SSLContext, cookie: str = "", methode: str = "GET",
                corps: bytes = b"") -> tuple[int, bytes]:
    r, w = await asyncio.open_connection("127.0.0.1", port, ssl=ctx, server_hostname="localhost")
    tete = f"{methode} {chemin} HTTP/1.1\r\nHost: localhost:{port}\r\nConnection: close\r\n"
    if cookie:
        tete += f"Cookie: {cookie}\r\n"
    if corps:
        tete += f"Content-Type: application/json\r\nContent-Length: {len(corps)}\r\n"
    w.write((tete + "\r\n").encode() + corps)
    await w.drain()
    brut = await r.read()
    w.close()
    tete, _, corps = brut.partition(b"\r\n\r\n")
    if tete.lower().count(b"content-length:") > 1:       # Chrome refuse une réponse qui en a deux
        return -1, b""
    if b"transfer-encoding: chunked" in tete.lower():
        brut2, corps = corps, b""
        while brut2:
            n, _, reste = brut2.partition(b"\r\n")
            k = int(n, 16)
            if k == 0:
                break
            corps, brut2 = corps + reste[:k], reste[k + 2:]
    return int(tete.split()[1]), corps


async def scenario() -> None:
    from websockets.asyncio.client import connect

    from jarvis_core.modules.satellites.android import tablette as T
    from jarvis_core.socle.securite import critique
    from jarvis_core.boucle import fin_de_parole as endpoint

    codes: list[str] = []
    phrases: list[dict] = []
    textes: list[tuple[str, str]] = []
    registre = FauxRegistre()

    annonces: list[str] = []

    async def annoncer(message: str) -> None:
        annonces.append(message)
        codes.append(message.rsplit(" ", 1)[-1])

    async def phrase(d: dict) -> dict:
        phrases.append(d)
        return {"ok": True, "text": "quelle heure est-il"}

    async def texte(p: str, dev: str) -> None:
        textes.append((p, dev))

    # Faux Home Assistant derrière le tunnel.
    async def faux_ha(r: asyncio.StreamReader, w: asyncio.StreamWriter) -> None:
        await r.readuntil(b"\r\n\r\n")
        w.write(b"HTTP/1.1 200 OK\r\nContent-Length: 13\r\nConnection: close\r\n\r\nhome-assistant")
        await w.drain()
        w.close()

    ha = await asyncio.start_server(faux_ha, "127.0.0.1", 0)
    os.environ["JARVIS_TABLETTE_HA_CIBLE"] = f"127.0.0.1:{ha.sockets[0].getsockname()[1]}"

    print("1. Certificats")
    ca, pem, cle = T.certificats()
    check("autorité, certificat et clé créés", ca.exists() and pem.exists() and cle.exists())
    check("les clés ne sont lisibles que par Jarvis", oct(cle.stat().st_mode)[-3:] == "600" and oct((TMP / "tablette" / "ca.key").stat().st_mode)[-3:] == "600")
    avant = pem.read_bytes()
    T.certificats()
    check("pas refait sans raison", pem.read_bytes() == avant)

    # Un faux pont (WebSocket + relais HTTP) et de faux Paramètres, à la place de 8767 et 8772.
    from aiohttp import web

    vus_pont: list[str] = []

    async def faux_pont(req):
        if req.headers.get("Upgrade", "").lower() == "websocket":
            ws_ = web.WebSocketResponse()
            await ws_.prepare(req)
            vus_pont.append(req.headers.get("Origin", ""))
            vus_pont.append(req.headers.get("X-Jarvis-Tablette", ""))
            await ws_.send_str(json.dumps({"t": "media", "src": "http://127.0.0.1:8767/media/42"}))
            async for m in ws_:
                vus_pont.append(m.data)
            return ws_
        return web.json_response({"chemin": req.path, "origine": req.headers.get("Origin"),
                                  "img": "http://127.0.0.1:8767/poster/1"})

    async def faux_reglages(req):
        return web.json_response({"methode": req.method, "corps": (await req.text())[:40]})

    faux = web.Application()
    faux.router.add_route("*", "/{x:.*}", faux_pont)
    fr = web.Application()
    fr.router.add_route("*", "/{x:.*}", faux_reglages)
    c1, c2 = web.AppRunner(faux), web.AppRunner(fr)
    await c1.setup(); await c2.setup()
    s1, s2 = web.TCPSite(c1, "127.0.0.1", 0), web.TCPSite(c2, "127.0.0.1", 0)
    await s1.start(); await s2.start()
    p1, p2 = s1._server.sockets[0].getsockname()[1], s2._server.sockets[0].getsockname()[1]
    T.PONT_LOCAL, T.RELAIS_LOCAL, T.REGLAGES_LOCAL = f"ws://127.0.0.1:{p1}", f"http://127.0.0.1:{p1}", f"http://127.0.0.1:{p2}"
    commandes: list[str] = []

    async def commande(c: str) -> None:
        commandes.append(c)

    await T.demarrer(phrase, devices=registre, annoncer=annoncer, texte=texte, commande=commande, hote="127.0.0.1",
                     port_=0, port_ha_=0)
    port = T._ETAT["port"]
    tunnel = await asyncio.start_server(T._tunnel, "127.0.0.1", 0, ssl=T.contexte_tls())
    port_ha = tunnel.sockets[0].getsockname()[1]
    cli = ssl.create_default_context(cafile=str(ca))         # ne fait confiance qu'à l'autorité de Jarvis

    print("2. La page")
    code, corps = await _http(port, "/", cli)
    check("l'interface de Jarvis elle-même est servie en https, le satellite injecté en tête",
          code == 200 and b'<head><script src="/satellite.js"></script>' in corps and b"_next" in corps)
    code, corps = await _http(port, "/satellite.js", cli)
    check("le satellite est servi", code == 200 and b"messageHandlers" in corps)
    code, _ = await _http(port, "/../../etc/passwd", cli)
    check("rien hors de l'interface", code == 404)
    code, corps = await _http(port, "/ca.crt", cli)
    check("l'autorité à installer est servie", code == 200 and b"BEGIN CERTIFICATE" in corps)
    code, _ = await _http(port, "/maison.json", cli)
    check("les données exigent la clé de session", code == 403)
    code, corps = await _http(port_ha, "/jarvis-maison/maison", cli)
    check("le tunnel mène à Home Assistant, chiffré", code == 200 and corps.startswith(b"home-assistant"))

    print("3. Appairage")
    url = f"wss://localhost:{port}/ws"
    async with connect(url, ssl=cli) as ws:
        await ws.send(json.dumps({"t": "bonjour", "jeton": "faux"}))
        check("un jeton inconnu est refusé", json.loads(await ws.recv())["t"] == "inconnue")
        await ws.send(json.dumps({"t": "appairage", "nom": "Tablette murale"}))
        m = json.loads(await ws.recv())
        check("le code est demandé, affiché sur le PC seulement", m["t"] == "code_demande" and len(codes) == 1 and
              codes[0].isdigit() and codes[0] not in json.dumps(m))
        faux = "0000" if codes[0] != "0000" else "1111"
        await ws.send(json.dumps({"t": "code", "code": faux}))
        check("un code faux est refusé", json.loads(await ws.recv())["t"] == "code_faux")
        await ws.send(json.dumps({"t": "code", "code": codes[0]}))
        m = json.loads(await ws.recv())
        jeton = m.get("jeton", "")
        check("le bon code donne un jeton", m["t"] == "jeton" and len(jeton) > 30)
    contenu = (TMP / "tablette" / "appareils.json").read_text()
    check("le jeton est gardé haché, jamais en clair", jeton not in contenu and T._hache(jeton) in contenu)
    # un téléphone n'est pas une tablette : son propre identifiant, sa propre numérotation, et le code le dit
    async with connect(url, ssl=cli) as ws:
        await ws.send(json.dumps({"t": "appairage", "nom": "Téléphone", "genre": "téléphone"}))
        await ws.recv()
        check("le code annoncé nomme le téléphone", "du téléphone" in annonces[-1], str(annonces[-1:]))
        await ws.send(json.dumps({"t": "code", "code": codes[-1]}))
        m = json.loads(await ws.recv())
        check("un téléphone appairé s'appelle telephone-1, pas tablette-2", m.get("id") == "telephone-1", str(m))
    ident, code = T.demander_appairage("Tablette", "tablette")
    check("la tablette suivante garde sa numérotation", T.valider_appairage(ident, code)[1]["id"] == "tablette-2")
    T.revoquer("telephone-1")
    T.revoquer("tablette-2")

    print("4. Une tablette connectée")
    reveil = FauxReveil()
    from jarvis_core.boucle import transcription as stt

    entendus: list[bytes] = []

    async def fausse_transcription(wav: bytes, langue: str) -> str:
        entendus.append(wav)
        return "quelle heure est-il"

    stt.transcribe = fausse_transcription
    T.Tablette._modeles = lambda self: (reveil, None)
    endpoint.Endpointer = FauxFin                      # remplacé là où tablette l'importe
    async with connect(url, ssl=cli) as ws:
        await ws.send(json.dumps({"t": "bonjour", "jeton": jeton, "piece": "salon", "sat": T.version_satellite(), "appareil": {
            "genre": "téléphone", "modele": "SM-N981B", "systeme": "Android 13", "ecran": "412×915", "ratio": 2.625,
            "intrus": "x" * 500}}))
        m = json.loads(await ws.recv())
        check("bienvenue, avec une clé d'images", m["t"] == "bienvenue" and m["id"] == "tablette-1" and len(m["cle"]) > 10)
        dev = m["id"]
        check("inscrite au registre comme un satellite", registre.inscrits[dev]["caps"] == ["audio.input", "audio.output", "display", "camera.capture"]
              and registre.inscrits[dev]["meta"]["metadata"]["piece"] == "salon")
        meta = registre.inscrits[dev]["meta"]
        check("la fiche de l'appareil : un téléphone, son modèle, son système, son écran",
              meta["type"] == "phone" and meta["metadata"]["role"] == "téléphone" and meta["metadata"]["modele"] == "SM-N981B"
              and meta["metadata"]["systeme"] == "Android 13" and "intrus" not in meta["metadata"], str(meta))
    async with connect(url, ssl=cli) as ws2:          # une page d'avant la dernière mise à jour du Core
        await ws2.send(json.dumps({"t": "bonjour", "jeton": jeton, "piece": "salon", "sat": "ancienne"}))
        vus2 = [json.loads(await asyncio.wait_for(ws2.recv(), 2))["t"] for _ in range(2)]
        check("une page ancienne est priée de se recharger", vus2 == ["bienvenue", "recharger"], str(vus2))
    async with connect(url, ssl=cli) as ws:
        await ws.send(json.dumps({"t": "bonjour", "jeton": jeton, "piece": "salon", "sat": T.version_satellite()}))
        m = json.loads(await ws.recv())
        check("une page à jour n'est pas rechargée", m["t"] == "bienvenue")
        try:
            autre = json.loads(await asyncio.wait_for(ws.recv(), 0.3))["t"]
        except asyncio.TimeoutError:
            autre = ""
        check("… et rien d'autre ne suit", autre != "recharger", autre)
        await ws.send(json.dumps({"t": "battement"}))
        r = json.loads(await asyncio.wait_for(ws.recv(), 2))
        check("le Core renvoie le battement : la page sait que la liaison vit", r.get("t") == "battement", str(r))
        await ws.send(json.dumps({"t": "batterie", "niveau": 64, "en_charge": True}))
        await asyncio.sleep(0.1)
        e = next(x for x in T.etat_tablettes() if x["tablette"] == dev)
        check("son état dit le genre, le modèle et la batterie", e["genre"] == "téléphone" and e["modele"] == "SM-N981B"
              and e["batterie"] == "64 % (en charge)" and e["piece"] == "salon", str(e))
        check("la fiche est gardée pour quand il sera éteint",
              next(a for a in T.appareils() if a["id"] == dev).get("fiche", {}).get("modele") == "SM-N981B")
        T._maison = lambda: asyncio.sleep(0, result={"cameras": [], "prodesk": {"temperature": 41}})
        code, corps = await _http(port, f"/maison.json?c={m['cle']}", cli)
        check("avec la clé, les données de la maison", code == 200 and json.loads(corps)["prodesk"]["temperature"] == 41)
        code, _ = await _http(port, "/relais/meteo/maison.json", cli)
        check("le relais exige la tablette appairée", code == 403)
        code, corps = await _http(port, "/relais/meteo/maison.json", cli, cookie=f"jarvis_jeton={jeton}")
        d = json.loads(corps) if code == 200 else {}
        check("relais vers le pont, comme depuis le PC", d.get("chemin") == "/meteo/maison.json" and
              d.get("origine") == "http://127.0.0.1:8768")
        check("les adresses locales des réponses passent par la tablette", d.get("img", "").startswith(f"https://localhost:{port}/relais/"))
        code, corps = await _http(port, "/reglages/config/section", cli, cookie=f"jarvis_jeton={jeton}", methode="POST", corps=b'{"a":1}')
        check("une écriture des Paramètres depuis l'appareil est refusée (17/11)", code == 403)
        code, corps = await _http(port, "/reglages/infos", cli, cookie=f"jarvis_jeton={jeton}")
        check("une lecture de la liste blanche des Paramètres est relayée", code == 200 and json.loads(corps)["methode"] == "GET")
        code, _ = await _http(port, "/reglages/config/jeton", cli, cookie=f"jarvis_jeton={jeton}")
        check("le jeton de session des Paramètres n'est jamais relayé", code == 403)
        async with connect(f"wss://localhost:{port}/pont", ssl=cli, additional_headers={"Cookie": f"jarvis_jeton={jeton}"}) as pont:
            m2 = json.loads(await asyncio.wait_for(pont.recv(), 2))
            await pont.send("bonjour")
            await asyncio.sleep(0.2)
        check("le flux en direct de l'interface arrive, adresses réécrites", m2["src"] == f"https://localhost:{port}/relais/media/42")
        check("le pont voit l'origine de l'interface du PC, l'écran (cette tablette) et ce qu'envoie la page",
              vus_pont[:3] == ["http://127.0.0.1:8768", dev, "bonjour"])
        from jarvis_core.modules.satellites.android import tablette_maison as TM

        r = await TM.commande("cover.portail", "basculer")
        check("vue Maison : un volet ou un portail ne se commande jamais depuis la tablette", "critique" in r.get("erreur", ""))
        r = await TM.commande("lock.entree", "basculer")
        check("ni une serrure", "critique" in r.get("erreur", ""))
        r = await TM.commande("light.salon", "supprimer")
        check("seulement les actions d'une liste fermée", "n'est pas permis" in r.get("erreur", ""))
        code, _ = await _http(port, "/maison/etats", cli)
        check("la vue Maison exige la tablette appairée", code == 403)
        await ws.send(json.dumps({"t": "page", "m": "ask:quelle est la météo"}))
        await asyncio.sleep(0.2)
        check("une demande écrite dans l'interface (ask:) va au vrai Jarvis, pour la tablette",
              ("quelle est la météo", dev) in textes)
        await ws.send(json.dumps({"t": "page", "m": "pw:x secret"}))
        await ws.send(json.dumps({"t": "page", "m": "tvretry:abc"}))
        await asyncio.sleep(0.2)
        check("un mot de passe n'est jamais accepté depuis la tablette ; les autres commandes passent", commandes == ["tvretry abc"])

        n0 = len(textes)
        pcm = (b"\x10\x00" * 1280)
        for _ in range(10):
            await ws.send(pcm)
        vus = []
        fin = time.monotonic() + 3
        while time.monotonic() < fin and len(textes) == n0:
            try:
                vus.append(json.loads(await asyncio.wait_for(ws.recv(), 0.5)))
            except asyncio.TimeoutError:
                pass
        check("« Hey Jarvis » entendu par le Core : l'orbe écoute", any(v.get("etat") == "ecoute" for v in vus))
        check("le même « Hey Jarvis » ne réveille pas aussi le PC", T.ailleurs())
        T.noter_pc()
        check("le PC qui l'a entendu juste avant écarte sa capture : la demande était pour la tablette", T.pour_une_tablette())
        check("la phrase est transcrite puis remise au vrai Jarvis, pour cette tablette",
              textes[n0:] == [("quelle heure est-il", dev)] and not phrases)
        w = wave.open(io.BytesIO(entendus[0]))
        check("en WAV 16 kHz mono", w.getframerate() == 16000 and w.getnchannels() == 1)
        check("une phrase de la tablette est une demande à distance (aucune action critique)", critique.distant() == "tablette")

        from jarvis_core.modules.satellites.satellite_salon import salon_speaker

        ok = await salon_speaker.push_tts_to_salon({"type": "tts_audio", "audio_b64": "UklGRg==", "text": "Il est midi."}, dev)
        m = None
        fin = time.monotonic() + 2
        while time.monotonic() < fin:
            m = json.loads(await asyncio.wait_for(ws.recv(), 1))
            if m["t"] == "voix":
                break
        check("la voix de Jarvis revient à la tablette (pas au Pi)", ok and m and m["t"] == "voix" and m["texte"] == "Il est midi.")
        n = len(phrases)
        await ws.send(pcm * 3)
        await asyncio.sleep(0.3)
        check("pendant qu'elle parle, son micro est ignoré (anti-écho)", T._CONNEXIONS[dev].en_lecture and not T._CONNEXIONS[dev].tampon)
        await ws.send(json.dumps({"t": "lecture_finie"}))
        await ws.send(json.dumps({"t": "texte", "texte": "allume le salon"}))
        await asyncio.sleep(0.3)
        check("une phrase tapée va au cerveau, pour cette tablette", textes[-1] == ("allume le salon", dev) and len(phrases) == n)
        # Chaque écran voit SES réponses : le pont aiguille selon l'écran de la demande en cours.
        from jarvis_core.surfaces.bridge import OrbBridge

        class Ecran:
            def __init__(self) -> None:
                self.recu: list[str] = []

            async def send(self, d: str) -> None:
                self.recu.append(json.loads(d)["t"])

        pont = OrbBridge.__new__(OrbBridge)
        pont.last, pont.mic_ok, pont._writers, pont._en_attente = {}, False, set(), {}
        pc, tab = Ecran(), Ecran()
        pont._ws, pont._ecran, pont.cible = {pc, tab}, {pc: "", tab: dev}, ""
        pont.emit({"t": "media", "kind": "display"}); pont.emit({"t": "sys", "cpu": 1})
        pont.cible = dev
        pont.emit({"t": "text", "role": "jarvis", "text": "Bonjour"}); pont.emit({"t": "env"})
        await asyncio.sleep(0.1)
        check("une fenêtre demandée au PC ne s'affiche pas sur la tablette", "media" in pc.recu and "media" not in tab.recu)
        check("une réponse à la tablette ne s'affiche pas sur le PC", "text" in tab.recu and "text" not in pc.recu)
        check("les métriques vont aux deux écrans", pc.recu.count("sys") == tab.recu.count("sys") == 1 and
              "env" in pc.recu and "env" in tab.recu)
        await ws.send(json.dumps({"t": "applis", "liste": [{"nom": "YouTube", "paquet": "com.google.android.youtube"},
                                                            {"nom": "Netflix", "paquet": "com.netflix.mediaclient"}]}))
        await asyncio.sleep(0.2)
        from jarvis_core.modules.satellites.android.tablettes_tools import tablette as outil

        res = await outil.handler({"action": "applis"})
        check("Jarvis connaît les applications de la tablette qui parle", "YouTube" in res["content"][0]["text"])
        res = await outil.handler({"action": "ouvrir", "appli": "youtube"})
        m = None
        fin = time.monotonic() + 2
        while time.monotonic() < fin:
            m = json.loads(await asyncio.wait_for(ws.recv(), 1))
            if m["t"] == "ouvrir":
                break
        check("« ouvre YouTube » : la tablette reçoit l'ordre d'ouvrir son appli", not res.get("is_error") and m and
              m == {"t": "ouvrir", "paquet": "com.google.android.youtube"})
        import jarvis_core.modules.maison.cinema.plex as P

        class FauxPlex:
            async def search(self, phrase):
                return [P.Item(rating_key="4242", kind="episode", title="Les Enfants des dieux", show="Stargate SG-1",
                               season=1, episode=1)] if "stargate" in phrase.lower() else []

            async def server_id(self):
                return "serveur-essai"

        P.PlexAdapter = FauxPlex
        await ws.send(json.dumps({"t": "applis", "liste": [{"nom": "Plex", "paquet": "com.plexapp.android"}]}))
        await asyncio.sleep(0.2)
        res = await outil.handler({"action": "plex", "titre": "Stargate"})
        m = None
        fin = time.monotonic() + 2
        while time.monotonic() < fin:
            m = json.loads(await asyncio.wait_for(ws.recv(), 1))
            if m["t"] == "ouvrir_url":
                break
        check("« lance Stargate » : la fiche s'ouvre dans l'appli Plex de la tablette", not res.get("is_error") and m and
              m["paquet"] == "com.plexapp.android" and "server/serveur-essai/details?key=%2Flibrary%2Fmetadata%2F4242" in m["url"])
        res = await outil.handler({"action": "plex", "titre": "Inconnu"})
        check("un titre absent de Plex est dit", bool(res.get("is_error")))
        res = await outil.handler({"action": "ouvrir", "appli": "Fortnite"})
        check("une appli absente est refusée avec la liste", res.get("is_error") and "Plex" in res["content"][0]["text"])
        res = await outil.handler({"action": "etat"})
        e = next((x for x in json.loads(res["content"][0]["text"])["tablettes"] if x["tablette"] == dev), {})
        check("diagnostic : la tablette appairée est dite connectée, avec son dernier signe de vie et ses applis",
              not res.get("is_error") and e.get("connectee") and e.get("dernier_signe_de_vie_s", 99) < 5 and e.get("applications") == 1,
              str(e))
        res = await outil.handler({"action": "recharger"})
        m = None
        fin = time.monotonic() + 2
        while time.monotonic() < fin:
            m = json.loads(await asyncio.wait_for(ws.recv(), 1))
            if m["t"] == "recharger":
                break
        check("« relance la tablette » : son application reçoit l'ordre de se relancer", not res.get("is_error") and m == {"t": "recharger"})
        js = (Path(T.__file__).parent / "tablette_satellite.js").read_text(encoding="utf-8")
        envoi, premier = js.find('envoyer({ t: "applis"'), js.find("if (!retour) {")
        check("à CHAQUE connexion (aussi après un redémarrage du Core), la tablette renvoie ses applications",
              0 < envoi < premier, f"envoi {envoi}, premier démarrage {premier}")
        check("révoquer la tablette la déconnecte", T.revoquer(dev) and T.reconnaitre(jeton) is None)
        await asyncio.sleep(0.3)
    check("plus de connexion après révocation", dev not in T._CONNEXIONS)
    await T._ETAT["serveur"].cleanup()
    tunnel.close()
    ha.close()


def main() -> int:
    t0 = time.monotonic()
    asyncio.run(scenario())
    duree = time.monotonic() - t0
    check("moins de 5 s", duree < 5, f"{duree:.1f} s")
    print("\nTout est bon." if not ECHECS else f"\n{len(ECHECS)} échec(s) : {', '.join(ECHECS)}")
    return 1 if ECHECS else 0


if __name__ == "__main__":
    sys.exit(main())
