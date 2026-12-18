"""Jarvis sur le téléphone (14/10) : qui entre, ce que rend la page, le tour en texte, les boutons ntfy.

Aucun appel réseau : `tailscale` est remplacé par une doublure, le cerveau par un faux tour, ntfy par un faux serveur.

    cd core && .venv/bin/python -m jarvis_core._smoke_telephone
"""
from __future__ import annotations

import asyncio
import json
import os
import threading
from email.header import decode_header
from http.server import BaseHTTPRequestHandler, HTTPServer

FAILS: list[str] = []
RECU: list[dict] = []


def check(label: str, ok: bool, detail: str = "") -> None:
    print(("  OK  " if ok else "  ÉCHEC ") + label + (f" ({detail})" if detail and not ok else ""))
    if not ok:
        FAILS.append(label)


def _decode(v: str) -> str:
    return "".join(b.decode(c or "utf-8") if isinstance(b, bytes) else b for b, c in decode_header(v))


class FauxNtfy(BaseHTTPRequestHandler):
    def do_POST(self) -> None:  # noqa: N802
        n = int(self.headers.get("Content-Length") or 0)
        RECU.append({"entetes": dict(self.headers), "corps": self.rfile.read(n), "chemin": self.path})
        self.send_response(200)
        self.end_headers()
        self.wfile.write(b'{"id":"x"}')

    def log_message(self, *_a) -> None:
        pass


WHOIS = {
    "100.64.0.1": {"Node": {"Name": "iphone-samir.tailnet.jarvis.", "ComputedName": "iphone-samir"}},
    "100.64.0.9": {"Node": {"Name": "portable-invite.tailnet.jarvis.", "ComputedName": "portable-invite"}},
}


def faux_tailscale(*args: str) -> str:
    if args[:2] == ("whois", "--json"):
        return json.dumps(WHOIS.get(args[2], {}))
    if args[:2] == ("ip", "-4"):
        return "100.64.0.3\n"
    return ""


async def main_async() -> None:
    from jarvis_core.modules.satellites.android import telephone as T

    T._tailscale = faux_tailscale
    appareil_vrai = T.appareil
    os.environ.pop("JARVIS_TELEPHONE", None)
    os.environ.pop("JARVIS_TELEPHONE_APPAREILS", None)
    os.environ.pop("JARVIS_TELEPHONE_URL", None)

    print("1. Qui entre")
    check("l'iPhone du propriétaire est reconnu", T.appareil("100.64.0.1") == "iphone-samir")
    check("un autre appareil du réseau privé est refusé", T.appareil("100.64.0.9") is None)
    check("une adresse du réseau local est refusée sans même demander", T.appareil("192.168.1.20") is None)
    check("une adresse inconnue de Tailscale est refusée", T.appareil("100.64.0.42") is None)
    os.environ["JARVIS_TELEPHONE_APPAREILS"] = "iphone-samir, portable-invite"
    T._whois.clear()
    check("la liste des appareils se règle", T.appareil("100.64.0.9") == "portable-invite")
    os.environ.pop("JARVIS_TELEPHONE_APPAREILS")
    T._whois.clear()

    JSON_ = {"Content-Type": "application/json", "Host": "100.64.0.3:8766", "Origin": "http://100.64.0.3:8766",
             "Sec-Fetch-Site": "same-origin"}

    print("2. La page et le tour")
    recus: list[str] = []

    async def tour(texte: str) -> str:
        recus.append(texte)
        return "Il fait 18 degrés."

    code, _, corps = await T.traiter("GET", "/v1/telephone", "192.168.1.20", {}, tour)
    check("réseau local : 403", code == 403)
    code, ctype, corps = await T.traiter("GET", "/v1/telephone/", "100.64.0.1", {}, tour)
    check("l'iPhone reçoit la page", code == 200 and ctype.startswith("text/html") and b"Jarvis" in corps)
    code, _, corps = await T.traiter("POST", "/v1/telephone/dire", "100.64.0.1", {"texte": "  quel temps   fait-il ? "}, tour,
                                  entetes=JSON_)
    d = json.loads(corps)
    check("un message part au cerveau, la réponse revient en texte",
          code == 200 and d.get("reponse") == "Il fait 18 degrés." and recus == ["quel temps fait-il ?"])
    code, _, _ = await T.traiter("POST", "/v1/telephone/dire", "100.64.0.9", {"texte": "ouvre la porte"}, tour, entetes=JSON_)
    check("un appareil non autorisé ne parle pas au cerveau", code == 403 and len(recus) == 1)
    code, _, _ = await T.traiter("POST", "/v1/telephone/dire", "100.64.0.1", {"texte": ""}, tour, entetes=JSON_)
    check("message vide refusé", code == 422)
    code, _, _ = await T.traiter("POST", "/v1/telephone/dire", "100.64.0.1", {"texte": "salut"}, None, entetes=JSON_)
    check("Core pas prêt : 503", code == 503)

    print("3. Requêtes d'un autre site")
    n = len(recus)
    code, _, _ = await T.traiter("POST", "/v1/telephone/dire", "100.64.0.1", {"texte": "salut"}, tour,
                                 entetes={**JSON_, "Content-Type": "text/plain"})
    check("Content-Type autre que JSON : 415", code == 415)
    code, _, _ = await T.traiter("POST", "/v1/telephone/dire", "100.64.0.1", {"texte": "salut"}, tour,
                                 entetes={k: v for k, v in JSON_.items() if k != "Content-Type"})
    check("sans Content-Type : 415", code == 415)
    code, _, _ = await T.traiter("POST", "/v1/telephone/dire", "100.64.0.1", {"texte": "salut"}, tour,
                                 entetes={**JSON_, "Origin": "https://site-piege.example"})
    check("Origin d'un autre site : 403", code == 403)
    code, _, _ = await T.traiter("POST", "/v1/telephone/dire", "100.64.0.1", {"texte": "salut"}, tour,
                                 entetes={**JSON_, "Sec-Fetch-Site": "cross-site"})
    check("Sec-Fetch-Site cross-site : 403", code == 403)
    code, _, _ = await T.traiter("POST", "/v1/telephone/dire", "100.64.0.1", {"texte": "salut"}, tour,
                                 entetes={**JSON_, "Sec-Fetch-Site": "same-site"})
    check("Sec-Fetch-Site same-site (autre port, autre sous-domaine) : 403", code == 403)
    check("aucune de ces requêtes n'a atteint le cerveau", len(recus) == n)
    code, _, _ = await T.traiter("POST", "/v1/telephone/dire", "100.64.0.1", {"texte": "salut"}, tour,
                                 entetes={"Content-Type": "application/json; charset=utf-8", "Host": "100.64.0.3:8766"})
    check("la page elle-même (JSON, sans Origin) passe", code == 200 and len(recus) == n + 1)

    print("4. ?dire : oui ou non, avec un jeton à usage unique")
    try:
        T.lien_page("ouvre la porte")
        check("un bouton ne peut pas porter une autre phrase", False)
    except ValueError:
        check("un bouton ne peut pas porter une autre phrase", True)
    lien = T.lien_page("oui")
    from urllib.parse import parse_qs, urlsplit

    q = parse_qs(urlsplit(lien).query)
    check("le lien porte oui et un jeton", q.get("dire") == ["oui"] and len(q.get("j", [""])[0]) >= 20, lien)
    jeton = q["j"][0]
    code, _, corps = await T.traiter("GET", "/v1/telephone", "100.64.0.1", {}, tour, requete=urlsplit(lien).query)
    check("la page reçoit la réponse à envoyer et son jeton", code == 200 and jeton.encode() in corps and b'"texte": "oui"' in corps)
    for faux in ("dire=oui&j=invente", "dire=oui", "dire=ouvre%20la%20porte&j=" + jeton, "dire=non&j=" + jeton):
        _, _, corps = await T.traiter("GET", "/v1/telephone", "100.64.0.1", {}, tour, requete=faux)
        check(f"lien non valide ({faux.split('&')[0]}) : rien d'automatique", b'"erreur"' in corps and b'"texte"' not in corps)
    n = len(recus)
    code, _, _ = await T.traiter("POST", "/v1/telephone/dire", "100.64.0.1", {"texte": "non", "jeton": jeton}, tour, entetes=JSON_)
    check("le jeton du « oui » ne sert pas pour « non »", code == 403 and len(recus) == n)
    code, _, _ = await T.traiter("POST", "/v1/telephone/dire", "100.64.0.1", {"texte": "oui", "jeton": jeton}, tour, entetes=JSON_)
    check("le bon jeton passe une fois", code == 200 and recus[-1] == "oui")
    code, _, _ = await T.traiter("POST", "/v1/telephone/dire", "100.64.0.1", {"texte": "oui", "jeton": jeton}, tour, entetes=JSON_)
    check("puis plus jamais (usage unique)", code == 403 and len(recus) == n + 1)
    _, _, corps = await T.traiter("GET", "/v1/telephone", "100.64.0.1", {}, tour, requete=urlsplit(lien).query)
    check("le lien déjà servi n'envoie plus rien", b'"erreur"' in corps)
    lien = T.lien_page("non")
    T._jetons[parse_qs(urlsplit(lien).query)["j"][0]] = ("non", 0.0)
    _, _, corps = await T.traiter("GET", "/v1/telephone", "100.64.0.1", {}, tour, requete=urlsplit(lien).query)
    check("un jeton expiré ne vaut rien", b'"erreur"' in corps)
    _, _, corps = await T.traiter("GET", "/v1/telephone", "100.64.0.1", {}, tour,
                                  requete="dire=oui&j=%3C%2Fscript%3E%3Cscript%3Ealert(1)%3C%2Fscript%3E")
    check("rien d'injecté dans la page", b"</script><script>alert" not in corps)

    print("5. De bout en bout par le serveur HTTP (en-têtes transmis)")
    from urllib import request as R
    from urllib.error import HTTPError

    from jarvis_core.modules.satellites.satellite_salon import salon_ingest

    T.appareil = lambda ip: "iphone-samir"                  # 127.0.0.1 joue l'iPhone
    srv = salon_ingest.start_salon_ingest(asyncio.get_running_loop(), tour, telephone=tour, host="127.0.0.1", port=0)
    base = f"http://127.0.0.1:{srv.server_address[1]}"

    def post(entetes: dict) -> int:
        req = R.Request(base + "/v1/telephone/dire", data=b'{"texte": "salut"}', method="POST", headers=entetes)
        try:
            with R.urlopen(req, timeout=10) as r:
                return r.status
        except HTTPError as e:
            return e.code

    n = len(recus)
    code_ok = await asyncio.to_thread(post, {"Content-Type": "application/json"})
    code_type = await asyncio.to_thread(post, {"Content-Type": "text/plain"})
    code_site = await asyncio.to_thread(post, {"Content-Type": "application/json", "sec-fetch-site": "cross-site"})
    code_orig = await asyncio.to_thread(post, {"Content-Type": "application/json", "origin": "http://piege.example"})
    check("par le serveur : JSON de la page → 200", code_ok == 200, str(code_ok))
    check("par le serveur : text/plain → 415", code_type == 415, str(code_type))
    check("par le serveur : sec-fetch-site cross-site (minuscules) → 403", code_site == 403, str(code_site))
    check("par le serveur : origin d'un autre site → 403", code_orig == 403, str(code_orig))
    check("par le serveur : une seule requête a atteint le cerveau", len(recus) == n + 1)
    srv.shutdown()
    T.appareil = appareil_vrai

    print("5 bis. L'onglet Maison (lecture seule)")
    from jarvis_core.socle.securite import privacy
    from jarvis_core.modules.satellites.android import telephone_maison as Mai

    async def faux_etat():
        return {"cameras": [{"id": "pi-salon", "nom": "Salon"}], "heure": "12:00:00"}

    demandees: list[str] = []

    async def fausse_camera(ident):
        demandees.append(ident)
        return b"\xff\xd8jpeg" if ident == "pi-salon" else None

    vrai = (Mai.etat, Mai.camera)
    Mai.etat, Mai.camera = faux_etat, fausse_camera
    code, ctype, corps = await T.traiter("GET", "/v1/telephone/maison.json", "100.64.0.1", {}, tour)
    check("l'iPhone lit l'état de la maison", code == 200 and json.loads(corps).get("cameras"))
    code, _, _ = await T.traiter("GET", "/v1/telephone/maison.json", "192.168.1.20", {}, tour)
    check("le réseau local ne lit pas la maison", code == 403)
    code, _, _ = await T.traiter("GET", "/v1/telephone/maison.json", "100.64.0.1", {}, tour,
                                 entetes={"Sec-Fetch-Site": "cross-site"})
    check("une autre page ne lit pas la maison", code == 403)
    code, ctype, corps = await T.traiter("GET", "/v1/telephone/camera/pi-salon.jpg", "100.64.0.1", {}, tour,
                                         entetes={"Sec-Fetch-Site": "same-origin"})
    check("l'image de la caméra arrive en JPEG", code == 200 and ctype == "image/jpeg" and corps.startswith(b"\xff\xd8"))
    code, _, _ = await T.traiter("POST", "/v1/telephone/camera/pi-salon.jpg", "100.64.0.1", {}, tour)
    check("rien d'autre que GET sur une caméra", code == 405)
    code, _, _ = await T.traiter("GET", "/v1/telephone/camera/inconnue.jpg", "100.64.0.1", {}, tour)
    check("caméra inconnue : 404", code == 404)
    Mai.etat, Mai.camera = vrai
    masque = privacy.camera_masked
    privacy.camera_masked = lambda: True
    check("caméra masquée (mode tournage) : aucune image", await Mai.camera("pi-salon") is None)
    privacy.camera_masked = masque
    check("un identifiant de caméra fabriqué est refusé sans appel", await Mai.camera("../../etc/passwd") is None
          and await Mai.camera("camera.x/../../api") is None)
    check("une affiche n'accepte qu'un numéro", await Mai.affiche("12/../x") is None)

    os.environ["JARVIS_TELEPHONE"] = "0"
    code, _, _ = await T.traiter("GET", "/v1/telephone", "100.64.0.1", {}, tour)
    check("JARVIS_TELEPHONE=0 coupe l'accès", code == 403 and T.lien_page() == "")
    os.environ.pop("JARVIS_TELEPHONE")

    print("6. Le tour du téléphone dans l'agent")
    from jarvis_core.socle.securite import critique
    from jarvis_core.socle.securite import owner_gate
    from jarvis_core.desktop.agent import DesktopAgent

    class Orch:
        _texte_seul = False

    class Pont:
        emis: list = []

        def emit(self, x):
            self.emis.append(x)

        def state(self, x):
            self.emis.append(("state", x))

        def tool(self, *x):
            self.emis.append(("tool", x))

    a = DesktopAgent.__new__(DesktopAgent)
    a.orch, a.bridge, a._telephone, a._turn_t0, a._player = Orch(), Pont(), None, 0.0, None   # écoute : au repos
    a._turn, a._outils_tour, a._protected, a._lents_en_cours = None, [], set(), set()
    lances: list[tuple[str, str]] = []
    tjrs_muet: list[bool] = []

    def start_turn(text: str, silent: bool = False, hint: str = "") -> None:
        lances.append((text, hint))
        a._turn_t0 = 1.0
        asyncio.get_running_loop().call_later(0.05, lambda: asyncio.ensure_future(fin()))

    async def fin() -> None:
        a._on_tool("mcp__maison__weather", {})                     # un outil : rien ne s'ouvre à la maison
        await a.on_core_message({"command": "set_orb_state", "state": "thinking"})
        await a.on_core_message({"type": "chat_reply", "text": "Oui, c'est fait."})
        tjrs_muet.append(a.orch._texte_seul and a._telephone is not None)   # la synthèse du Core vient APRÈS
        await a.on_core_message({"type": "tts_audio", "audio_b64": "x", "text": "Oui, c'est fait."})
        a._turn_t0 = 0.0
        a._fin_telephone(a._last_reply)                            # fin du tour (_chat, finally)

    a._start_turn = start_turn
    critique.reset()
    rep = await a.tour_telephone("oui")
    check("la réponse revient au téléphone", rep == "Oui, c'est fait.")
    check("le cerveau sait que ça vient du téléphone", "téléphone" in lances[0][1] and lances[0][0] == "oui")
    await asyncio.sleep(0.1)
    check("la voix reste coupée après la réponse, jusqu'à la fin du tour", tjrs_muet == [True])
    check("rien n'est dit ni montré à la maison pendant le tour", Pont.emis == [])
    check("la maison retrouve sa voix après", a._telephone is None and a.orch._texte_seul is False)
    check("le « oui » tapé compte comme parole (accord possible)", owner_gate.last_phrase() == "oui")
    check("mais aucune action critique ensuite (geste distant)", critique.distant() == "téléphone")
    a._turn_t0 = 1.0
    rep = await a.tour_telephone("salut")
    check("Jarvis occupé à la maison : le téléphone attend son tour", "occupé" in rep and len(lances) == 1)
    a._turn_t0 = 0.0
    critique.reset()

    print("7. Les boutons ntfy")
    serveur = HTTPServer(("127.0.0.1", 0), FauxNtfy)
    threading.Thread(target=serveur.serve_forever, daemon=True).start()
    os.environ["JARVIS_NTFY_URL"] = f"http://127.0.0.1:{serveur.server_port}/jarvis"
    os.environ["JARVIS_NTFY_TOKEN"] = "tk_test"
    from jarvis_core.modules.communication.messages import ntfy_tools as N

    N._DERNIERS.clear()
    ok, _ = N.envoyer("Accord", "Je redémarre le Core ?", question=True)
    e = RECU[-1]["entetes"] if RECU else {}
    actions = _decode(e.get("Actions", ""))
    check("une question porte Oui / Non / Répondre", ok and "view, Oui, http://100.64.0.3:8766/v1/telephone?dire=oui&j=" in actions
          and "dire=non&j=" in actions and "Répondre, http://100.64.0.3:8766/v1/telephone" in actions, actions)
    check("toucher la notification ouvre Jarvis", e.get("Click") == "http://100.64.0.3:8766/v1/telephone")
    check("la notification est gardée pour la réponse du téléphone",
          any(ti == "Accord" and "redémarre" in m for _, ti, m in N.recents()))
    N.envoyer("Info", "Mission finie.", lien="https://exemple.fr")
    e = RECU[-1]["entetes"]
    check("un lien donné reste le lien", e.get("Click") == "https://exemple.fr" and "Actions" not in e)

    print("8. Les volets : un fil par catégorie sur le téléphone")
    N.envoyer("Alerte", "Le ProDesk chauffe.", volet="alertes")
    check("une alerte part sur le sujet jarvis-alertes", RECU[-1]["chemin"] == "/jarvis-alertes", RECU[-1]["chemin"])
    N.envoyer("Famille", "iPad au-delà de 5 h.", volet="famille")
    check("la famille sur jarvis-famille, avec son émoji", RECU[-1]["chemin"] == "/jarvis-famille"
          and "girl" in RECU[-1]["entetes"].get("Tags", ""))
    N.envoyer("Jarvis", "Un message.")
    check("sans volet : le sujet de base (tes messages)", RECU[-1]["chemin"] == "/jarvis")
    N.envoyer("X", "volet inconnu", volet="nimporte")
    check("volet inconnu : le sujet de base", RECU[-1]["chemin"] == "/jarvis")
    os.environ["JARVIS_NTFY_VOLETS"] = "0"
    N.envoyer("Alerte", "tout dans un fil", volet="alertes")
    check("JARVIS_NTFY_VOLETS=0 : un seul fil", RECU[-1]["chemin"] == "/jarvis")
    os.environ.pop("JARVIS_NTFY_VOLETS")
    check("chaque source d'évènement a son volet", N.VOLET_DE_SOURCE["prodesk"] == "alertes"
          and N.VOLET_DE_SOURCE["tablettes"] == "famille" and N.VOLET_DE_SOURCE["reseau"] == "maison")
    check("titre accentué lisible (RFC 2047)", _decode(N._ascii_entete("Réponse")) == "Réponse"
          and N._ascii_entete("Jarvis") == "Jarvis")
    os.environ.pop("JARVIS_NTFY_URL")
    os.environ.pop("JARVIS_NTFY_TOKEN")
    serveur.shutdown()


def main() -> int:
    asyncio.run(main_async())
    print(f"\n{'ÉCHECS : ' + ', '.join(FAILS) if FAILS else 'Tout est bon.'}")
    return 1 if FAILS else 0


if __name__ == "__main__":
    raise SystemExit(main())
