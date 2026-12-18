"""Le bot Discord (messageries/discord.py) contre une FAUSSE passerelle WebSocket et une fausse API REST : messages
privés du propriétaire seuls, inconnus et salons ignorés, action critique refusée à distance, boutons (composants)
reliés à la file d'accords, décision prise ailleurs reflétée, clic tardif sans effet, reprise de session après coupure
(Resume), connexion morte détectée (battement sans accusé), jeton refusé (4004), découpage à 2000 caractères,
dédoublonnage, journal sans contenu, test du jeton (GET /users/@me).

Aucun appel réseau réel : tout écoute sur 127.0.0.1 (JARVIS_DISCORD_API, JARVIS_DISCORD_GATEWAY), HOME et
JARVIS_CONFIG factices, le cerveau est remplacé par un faux tour.

    cd core && .venv/bin/python -m jarvis_core._smoke_discord
"""
from __future__ import annotations

import asyncio
import io
import itertools
import json
import logging
import os
import re
import sys
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

TMP = Path(tempfile.mkdtemp(prefix="jarvis-discord-"))
os.environ["HOME"] = str(TMP)
os.environ["JARVIS_CONFIG"] = str(TMP / "cfg/jarvis.toml")
os.environ["JARVIS_SECRETS_FICHIER"] = "1"
for k in [k for k in os.environ if k.startswith("JARVIS_") and k not in ("JARVIS_CONFIG", "JARVIS_SECRETS_FICHIER")]:
    del os.environ[k]
os.environ["JARVIS_CRITIQUE_VISAGE"] = "0"

FAILS: list[str] = []
JOURNAL = io.StringIO()
logging.getLogger().addHandler(logging.StreamHandler(JOURNAL))
logging.getLogger().setLevel(logging.DEBUG)
logging.getLogger("websockets").setLevel(logging.WARNING)
JOURNAL_BOTS = io.StringIO()
logging.getLogger("jarvis.messageries").addHandler(logging.StreamHandler(JOURNAL_BOTS))

JETON = "MTIz.DISCORD-TOKEN-SECRET.bbbb"
PROPRIO = "301234567890123456"
INCONNU = "409876543210987654"
MOI = "999999999999999999"
DM = "700000000000000001"
MARQUEUR = "MOT-SECRET-QUI-NE-DOIT-PAS-ETRE-JOURNALISE"


def check(label: str, ok: bool, detail: str = "") -> None:
    print(("  OK  " if ok else "  ÉCHEC ") + label + (f" ({detail})" if detail and not ok else ""))
    if not ok:
        FAILS.append(label)


# ── la fausse API REST ──
class Rest:
    def __init__(self) -> None:
        self.appels: list[tuple[str, str, dict]] = []
        self.ids = itertools.count(800000000000000000)

    def de(self, methode: str, motif: str) -> list[dict]:
        return [d for m, c, d in self.appels if m == methode and re.search(motif, c)]


REST = Rest()


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *a) -> None:
        pass

    def _rep(self, code: int, corps: dict | None) -> None:
        b = json.dumps(corps).encode() if corps is not None else b""
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(b)))
        self.end_headers()
        self.wfile.write(b)

    def _traiter(self, methode: str) -> None:
        n = int(self.headers.get("Content-Length") or 0)
        d = json.loads(self.rfile.read(n) or b"{}") if n else {}
        if self.headers.get("Authorization") != f"Bot {JETON}":
            return self._rep(401, {"message": "401: Unauthorized", "code": 0})
        REST.appels.append((methode, self.path, d))
        if self.path == "/users/@me":
            return self._rep(200, {"id": MOI, "bot": True})
        if methode == "POST" and self.path.endswith("/messages"):
            return self._rep(200, {"id": str(next(REST.ids))})
        if methode == "PATCH" or self.path.endswith("/callback") or self.path.endswith("/typing"):
            return self._rep(204, None)
        return self._rep(404, {"message": "inconnu"})

    def do_GET(self) -> None:
        self._traiter("GET")

    def do_POST(self) -> None:
        self._traiter("POST")

    def do_PATCH(self) -> None:
        self._traiter("PATCH")


# ── la fausse passerelle ──
class Passerelle:
    def __init__(self) -> None:
        self.ws = None
        self.seq = 0
        self.identifies = 0
        self.reprises: list[dict] = []
        self.battements = 0
        self.sans_accuse = False
        self.fermer_avec: int | None = None
        self.url = ""

    async def __call__(self, ws) -> None:
        self.ws = ws
        await ws.send(json.dumps({"op": 10, "d": {"heartbeat_interval": 250}}))
        try:
            async for brut in ws:
                p = json.loads(brut)
                if p["op"] == 1:
                    self.battements += 1
                    if not self.sans_accuse:
                        await ws.send(json.dumps({"op": 11}))
                elif p["op"] == 2:
                    if p["d"]["token"] != JETON or self.fermer_avec:
                        await ws.close(self.fermer_avec or 4004)
                        return
                    self.identifies += 1
                    check_intents.append(p["d"]["intents"])
                    await self.dispatch("READY", {"session_id": "sess-1", "resume_gateway_url": self.url,
                                                  "user": {"id": MOI}})
                elif p["op"] == 6:
                    self.reprises.append(p["d"])
                    await self.dispatch("RESUMED", {})
        except Exception:  # noqa: BLE001
            pass

    async def dispatch(self, t: str, d: dict) -> None:
        self.seq += 1
        await self.ws.send(json.dumps({"op": 0, "t": t, "s": self.seq, "d": d}))


check_intents: list[int] = []
GW = Passerelle()
TOURS: list[str] = []
ACCORDE: list[bool] = []
_ids = itertools.count(1)


async def faux_tour(texte: str) -> str:
    from jarvis_core.brain import accords
    from jarvis_core.socle.securite import critique
    from jarvis_core.socle.securite import owner_gate

    TOURS.append(texte)
    await asyncio.sleep(0.05)
    if texte == "bonjour":
        return f"Bonjour **samir** @everyone. {MARQUEUR}"
    if texte == "long":
        return "Rapport.\n\n" + "Une phrase assez longue pour remplir le message. " * 100 + "\nFin du rapport."
    if texte.startswith("envoie"):
        owner_gate.ask("gmail", owner_gate.fingerprint(texte), f"l'envoi du mail « {texte} » à *Bob*")
        return "Je t'attends pour l'envoyer."
    if texte == "critique":
        return critique.exiger("omarchy", "reboot", what="le redémarrage du PC") or "fait (NE DEVRAIT PAS)"
    if texte in ("oui", "non"):
        ACCORDE.append(any(owner_gate.authorized("gmail", owner_gate.fingerprint(f"envoie{s}")) for s in ("", "2")))
        return "C'est envoyé." if texte == "oui" else "Rien n'est fait."
    return "D'accord."


async def message(texte: str, *, de: str = PROPRIO, guild: str | None = None, mid: str | None = None,
                  bot: bool = False) -> None:
    d = {"id": mid or str(next(_ids)), "channel_id": DM, "author": {"id": de, "bot": bot}, "content": texte}
    if guild:
        d["guild_id"] = guild
    await GW.dispatch("MESSAGE_CREATE", d)


async def clic(custom: str, *, de: str = PROPRIO) -> str:
    ident = str(next(_ids))
    await GW.dispatch("INTERACTION_CREATE", {"id": ident, "token": f"tok{ident}", "type": 3, "channel_id": DM,
                                             "user": {"id": de}, "data": {"custom_id": custom}})
    return ident


async def attendre(cond, delai: float = 5.0) -> bool:
    fin = time.monotonic() + delai
    while time.monotonic() < fin:
        if cond():
            return True
        await asyncio.sleep(0.02)
    return bool(cond())


def postes() -> list[dict]:
    return REST.de("POST", rf"^/channels/{DM}/messages$")


def carte_de(ident: str) -> dict | None:
    return next((d for d in postes() if f"acc:{ident}:o" in json.dumps(d.get("components") or [])), None)


async def scenarios(api: str) -> None:
    from websockets.asyncio.server import serve

    from jarvis_core import messageries as M
    from jarvis_core.brain import accords
    from jarvis_core.socle.securite import owner_gate
    from jarvis_core.messageries.discord import Discord
    from jarvis_core.messageries.socle import Reprise

    async with serve(GW, "127.0.0.1", 0) as srv:
        port = srv.sockets[0].getsockname()[1]
        GW.url = f"ws://127.0.0.1:{port}"
        os.environ["JARVIS_DISCORD_API"] = api
        os.environ["JARVIS_DISCORD_GATEWAY"] = GW.url

        print("1. Rien n'est actif sans jeton ET propriétaire")
        d0 = Discord(faux_tour)
        check("sans rien : inactif", not d0.configure())
        os.environ["JARVIS_DISCORD_TOKEN"] = JETON
        check("jeton seul : inactif", not d0.configure())
        os.environ["JARVIS_DISCORD_PROPRIETAIRE"] = PROPRIO
        check("jeton + propriétaire : actif", d0.configure())

        print("2. Passerelle : Identify, intention DIRECT_MESSAGES seule, battements")
        M.demarrer(faux_tour)
        dc = M.canal("discord")
        assert isinstance(dc, Discord)
        dc.reprise = Reprise(base=0.05, maxi=0.2)
        check("connecté (READY)", await attendre(lambda: dc.etat.connecte), dc.etat.erreur)
        check("intentions : DIRECT_MESSAGES seulement (rien de privilégié)", check_intents == [1 << 12], str(check_intents))
        check("battements de cœur envoyés", await attendre(lambda: GW.battements >= 2))

        print("3. Le propriétaire écrit en privé : réponse dans la même conversation")
        await message("bonjour")
        check("réponse envoyée", await attendre(lambda: any(MARQUEUR in p["content"] for p in postes())))
        rep = next(p for p in postes() if MARQUEUR in p["content"])
        check("aucune mention possible", rep.get("allowed_mentions") == {"parse": []} and "@everyone" not in rep["content"])
        check("Markdown de Discord conservé", "**samir**" in rep["content"])
        check("« en train d'écrire »", bool(REST.de("POST", rf"^/channels/{DM}/typing$")))
        check("le tour a reçu le texte", TOURS == ["bonjour"], str(TOURS))

        print("4. Seul le propriétaire, en privé : le reste est ignoré")
        n_tours, n_post = len(TOURS), len(postes())
        await message(f"salut {MARQUEUR}", de=INCONNU)
        await message("bonjour", guild="123456789012345678")
        await message("écho de moi-même", de=MOI, bot=True)
        await attendre(lambda: dc.etat.etrangers >= 2)
        await asyncio.sleep(0.3)
        check("inconnu et salon de serveur comptés (2), son propre message ignoré", dc.etat.etrangers == 2, str(dc.etat.etrangers))
        check("aucun tour, aucune réponse", len(TOURS) == n_tours and len(postes()) == n_post)

        print("5. Dédoublonnage")
        await message("bis", mid="55")
        await message("bis", mid="55")
        await attendre(lambda: "bis" in TOURS)
        await asyncio.sleep(0.3)
        check("un seul tour", TOURS.count("bis") == 1)

        print("6. Découpage à 2000 caractères")
        avant = len(postes())
        await message("long")
        await attendre(lambda: any("Fin du rapport" in p["content"] for p in postes()))
        morceaux = postes()[avant:]
        check("plusieurs messages, chacun ≤ 2000", len(morceaux) >= 3 and all(len(p["content"]) <= 2000 for p in morceaux),
              str([len(p["content"]) for p in morceaux]))

        print("7. Accords : composants Oui / Non liés à la demande")
        await message("envoie")
        await attendre(lambda: bool(accords.en_attente()) and carte_de(accords.en_attente()[-1].id) is not None)
        d1 = accords.en_attente()[-1]
        carte = carte_de(d1.id)
        check("carte avec deux boutons", carte is not None and len(carte["components"][0]["components"]) == 2)
        check("le texte de la demande est échappé (Markdown inerte)", carte is not None and r"\*Bob\*" in carte["content"])
        check("présentée sur Discord", "discord" in d1.canaux)
        n_tours = len(TOURS)
        inter = await clic(f"acc:{d1.id}:o")
        check("le clic tranche, sur Discord", await attendre(lambda: d1.etat == accords.ACCORDEE) and d1.canal == "discord")
        cb = REST.de("POST", rf"^/interactions/{inter}/tok{inter}/callback$")
        check("la carte est mise à jour (UPDATE_MESSAGE), boutons retirés", await attendre(lambda: bool(
            REST.de("POST", rf"^/interactions/{inter}/"))) and REST.de("POST", rf"^/interactions/{inter}/")[0]["type"] == 7
              and REST.de("POST", rf"^/interactions/{inter}/")[0]["data"]["components"] == []
              and "accordée sur Discord" in REST.de("POST", rf"^/interactions/{inter}/")[0]["data"]["content"], str(cb))
        check("un tour « oui » suit, l'outil voit l'accord", await attendre(lambda: TOURS[n_tours:] == ["oui"])
              and await attendre(lambda: ACCORDE[-1:] == [True]))
        n_tours = len(TOURS)
        tard = await clic(f"acc:{d1.id}:n")
        await attendre(lambda: bool(REST.de("POST", rf"^/interactions/{tard}/")))
        await asyncio.sleep(0.2)
        check("clic tardif : rien ne change, la carte montre la décision", d1.etat == accords.ACCORDEE and len(TOURS) == n_tours
              and "accordée sur Discord" in REST.de("POST", rf"^/interactions/{tard}/")[0]["data"]["content"])
        await clic(f"acc:{d1.id}:o", de=INCONNU)
        check("bouton touché par un inconnu : ignoré, compté", await attendre(lambda: dc.etat.etrangers == 3))

        print("8. Décidée ailleurs (de vive voix) : la carte le dit")
        await message("envoie2")
        await attendre(lambda: any("envoie2" in d.quoi for d in accords.en_attente()))
        d2 = next(d for d in accords.en_attente() if "envoie2" in d.quoi)
        await attendre(lambda: carte_de(d2.id) is not None)
        threading.Thread(target=accords.trancher, args=(d2.id, True, "voix")).start()
        check("message modifié : « réglé, accordée de vive voix », sans boutons", await attendre(lambda: any(
            "réglé, accordée de vive voix" in p["content"] and p["components"] == [] for p in REST.de("PATCH", "/messages/"))))

        print("9. Action critique : impossible à distance")
        await message("critique")
        check("« impossible à distance »", await attendre(lambda: any("IMPOSSIBLE À DISTANCE" in p["content"] for p in postes())))

        print("10. Coupure : la session reprend (Resume), rien n'est perdu")
        rep0 = dc.etat.reprises
        seq_avant = GW.seq
        await GW.ws.close(1001)
        check("reconnexion par Resume, avec la session et la séquence", await attendre(lambda: bool(GW.reprises))
              and GW.reprises[-1]["session_id"] == "sess-1" and GW.reprises[-1]["seq"] == seq_avant, str(GW.reprises))
        check("pas de nouvel Identify", GW.identifies == 1)
        check("connecté de nouveau", await attendre(lambda: dc.etat.connecte and dc.etat.reprises > rep0))
        await message("après coupure")
        check("puis le message passe", await attendre(lambda: "après coupure" in TOURS))

        print("11. Connexion morte : battement sans accusé → reconnexion")
        n_rep = len(GW.reprises)
        GW.sans_accuse = True
        check("le bot ferme et reprend la session", await attendre(lambda: len(GW.reprises) > n_rep, 5))
        GW.sans_accuse = False

        print("12. Jeton refusé (fermeture 4004)")
        await M.arreter()
        os.environ["JARVIS_DISCORD_TOKEN"] = "MAUVAIS.DISCORD-TOKEN-SECRET.cccc"
        mauvais = Discord(faux_tour)
        mauvais.demarrer()
        check("« jeton refusé », pas connecté", await attendre(lambda: "jeton refusé" in mauvais.etat.erreur)
              and not mauvais.etat.connecte, mauvais.etat.erreur)
        await mauvais.arreter()
        os.environ["JARVIS_DISCORD_TOKEN"] = JETON

        print("13. Le jeton se teste par GET /users/@me (page Paramètres)")
        from jarvis_core.socle.config import secrets as S

        check("bon jeton : ok", await asyncio.to_thread(S.tester, "JARVIS_DISCORD_TOKEN", JETON) == S.OK)
        check("mauvais jeton : refusée", await asyncio.to_thread(S.tester, "JARVIS_DISCORD_TOKEN", "x.SECRET.y") == S.REFUSEE)
    owner_gate.reset()


def main() -> int:
    serveur = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=serveur.serve_forever, daemon=True).start()
    try:
        asyncio.run(scenarios(f"http://127.0.0.1:{serveur.server_address[1]}"))
    finally:
        serveur.shutdown()
    print("14. Le journal ne contient rien de ce qui a été échangé")
    j, jb = JOURNAL.getvalue(), JOURNAL_BOTS.getvalue()
    check("journal des bots non vide", "discord · message du propriétaire reçu" in jb)
    check("aucun texte de réponse dans tout le journal", MARQUEUR not in j)
    check("aucun texte de message ni de demande dans le journal des bots",
          not any(m in jb.lower() for m in ("bonjour", "envoie", "bob", "après coupure", "salut")))
    check("aucun identifiant de compte", PROPRIO not in j and INCONNU not in j)
    check("aucun jeton", "TOKEN-SECRET" not in j)
    print(f"\n{'ÉCHECS : ' + ', '.join(FAILS) if FAILS else 'Tout est bon.'}")
    return 1 if FAILS else 0


if __name__ == "__main__":
    raise SystemExit(main())
