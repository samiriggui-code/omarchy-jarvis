"""Le bot Telegram (messageries/telegram.py) contre un FAUX serveur de l'API Bot : propriétaire seul, inconnus ignorés
et comptés, action critique refusée à distance, boutons Oui / Non reliés à la file d'accords, décision prise ailleurs
reflétée sur la carte, clic tardif sans effet, reprise après coupure, découpage des longs messages, dédoublonnage,
journal sans contenu, test du jeton (getMe), outil `messageries`.

Aucun appel réseau réel : le faux serveur écoute sur 127.0.0.1 (JARVIS_TELEGRAM_API), HOME et JARVIS_CONFIG factices,
le cerveau est remplacé par un faux tour.

    cd core && .venv/bin/python -m jarvis_core.tests telegram
"""
from __future__ import annotations

import asyncio
import io
import json
import logging
import os
import sys
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parents[5]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

TMP = Path(tempfile.mkdtemp(prefix="jarvis-telegram-"))
os.environ["HOME"] = str(TMP)
os.environ["JARVIS_CONFIG"] = str(TMP / "cfg/jarvis.toml")
os.environ["JARVIS_SECRETS_FICHIER"] = "1"
for k in [k for k in os.environ if k.startswith("JARVIS_") and k not in ("JARVIS_CONFIG", "JARVIS_SECRETS_FICHIER")]:
    del os.environ[k]
os.environ["JARVIS_CRITIQUE_VISAGE"] = "0"

FAILS: list[str] = []
JOURNAL = io.StringIO()
_h = logging.StreamHandler(JOURNAL)
logging.getLogger().addHandler(_h)
logging.getLogger().setLevel(logging.DEBUG)
JOURNAL_BOTS = io.StringIO()                  # le journal des bots seuls (la file d'accords journalise ce qu'elle demande)
logging.getLogger("jarvis.messageries").addHandler(logging.StreamHandler(JOURNAL_BOTS))

JETON = "4242:TOKEN-SECRET-tg-aaaa"
PROPRIO = 7301234567
INCONNU = 5559876543
MARQUEUR = "MOT-SECRET-QUI-NE-DOIT-PAS-ETRE-JOURNALISE"


def check(label: str, ok: bool, detail: str = "") -> None:
    print(("  OK  " if ok else "  ÉCHEC ") + label + (f" ({detail})" if detail and not ok else ""))
    if not ok:
        FAILS.append(label)


class Faux:
    """L'état du faux serveur Telegram."""

    def __init__(self) -> None:
        self.maj: list[dict] = []
        self.seq = 0
        self.msg = 100
        self.appels: list[tuple[str, dict]] = []
        self.coupures = 0
        self.verrou = threading.Lock()

    def pousser(self, contenu: dict) -> None:
        with self.verrou:
            self.seq += 1
            self.maj.append({"update_id": self.seq, **contenu})

    def de(self, methode: str) -> list[dict]:
        return [d for m, d in self.appels if m == methode]


FAUX = Faux()


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *a) -> None:  # noqa: D401 — silence
        pass

    def _repondre(self, code: int, corps: dict) -> None:
        b = json.dumps(corps).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(b)))
        self.end_headers()
        self.wfile.write(b)

    def do_GET(self) -> None:
        self._traiter({})

    def do_POST(self) -> None:
        n = int(self.headers.get("Content-Length") or 0)
        self._traiter(json.loads(self.rfile.read(n) or b"{}"))

    def _traiter(self, d: dict) -> None:
        parts = self.path.strip("/").split("/")
        if len(parts) != 2 or parts[0] != f"bot{JETON}":
            return self._repondre(401, {"ok": False, "error_code": 401, "description": "Unauthorized"})
        m = parts[1]
        FAUX.appels.append((m, d))
        if m == "getMe":
            return self._repondre(200, {"ok": True, "result": {"id": 4242, "is_bot": True}})
        if m == "getUpdates":
            if FAUX.coupures > 0:
                FAUX.coupures -= 1
                return self._repondre(502, {"ok": False, "error_code": 502, "description": "Bad Gateway"})
            fin = time.time() + min(0.3, float(d.get("timeout") or 0))
            while True:
                with FAUX.verrou:
                    res = [u for u in FAUX.maj if u["update_id"] >= int(d.get("offset") or 0)]
                if res or time.time() >= fin:
                    return self._repondre(200, {"ok": True, "result": res})
                time.sleep(0.02)
        if m == "sendMessage":
            with FAUX.verrou:
                FAUX.msg += 1
                n = FAUX.msg
            return self._repondre(200, {"ok": True, "result": {"message_id": n}})
        return self._repondre(200, {"ok": True, "result": True})


TOURS: list[str] = []
ACCORDE: list[bool] = []


async def faux_tour(texte: str) -> str:
    """Le cerveau, simulé : ce que ferait l'agent pour quelques phrases."""
    from jarvis_core.brain import accords
    from jarvis_core.socle.securite import critique
    from jarvis_core.socle.securite import owner_gate

    TOURS.append(texte)
    await asyncio.sleep(0.05)
    if texte == "bonjour":
        return f"Bonjour **samir**, tout va bien. {MARQUEUR}"
    if texte == "long":
        return ("Voici le rapport.\n\n" + "Une phrase assez longue pour remplir le message. " * 120
                + "\n```python\n" + "x = 1  # une ligne de code\n" * 150 + "```\nFin du rapport.")
    if texte.startswith("envoie"):
        owner_gate.ask("gmail", owner_gate.fingerprint(texte), f"l'envoi du mail « {texte} » à Bob <bob@x>")
        return "Je t'attends pour l'envoyer."
    if texte == "critique":
        return critique.exiger("omarchy", "reboot", what="le redémarrage du PC") or "fait (NE DEVRAIT PAS)"
    if texte == "critique2":
        accords.ouvrir("porte", "fp-porte", "l'ouverture de la porte", critique=True)
        return "C'est une action critique."
    if texte in ("oui", "non"):
        ACCORDE.append(any(owner_gate.authorized("gmail", owner_gate.fingerprint(f"envoie{s}")) for s in ("", "2", "3")))
        return "C'est envoyé." if texte == "oui" else "Rien n'est fait."
    return "D'accord."


def msg(texte: str, *, de: int = PROPRIO, chat: int | None = None, type_: str = "private", mid: int | None = None) -> dict:
    FAUX.msg += 1
    return {"message": {"message_id": mid or FAUX.msg, "date": int(time.time()), "text": texte,
                        "from": {"id": de}, "chat": {"id": chat or de, "type": type_}}}


def clic(message_id: int, donnee: str, *, de: int = PROPRIO) -> dict:
    return {"callback_query": {"id": f"cb{time.time_ns()}", "from": {"id": de}, "data": donnee,
                               "message": {"message_id": message_id, "chat": {"id": de, "type": "private"}}}}


async def attendre(cond, delai: float = 5.0) -> bool:
    fin = time.monotonic() + delai
    while time.monotonic() < fin:
        if cond():
            return True
        await asyncio.sleep(0.02)
    return bool(cond())


def envoyes_a(chat: int) -> list[dict]:
    return [d for d in FAUX.de("sendMessage") if d.get("chat_id") == chat]


def carte_de(ident: str) -> dict | None:
    for d in FAUX.de("sendMessage"):
        rm = json.dumps(d.get("reply_markup") or {})
        if f"acc:{ident}:o" in rm:
            return d
    return None


async def scenarios(url: str) -> None:
    from jarvis_core import messageries as M
    from jarvis_core.brain import accords
    from jarvis_core.socle.securite import owner_gate
    from jarvis_core.messageries.socle import Reprise
    from jarvis_core.messageries.telegram import Telegram

    os.environ["JARVIS_TELEGRAM_API"] = url

    print("1. Rien n'est actif sans jeton ET propriétaire")
    t0 = Telegram(faux_tour)
    check("sans rien : inactif", not t0.configure())
    os.environ["JARVIS_TELEGRAM_TOKEN"] = JETON
    check("jeton seul : inactif", not t0.configure() and "propriétaire" in t0.manque())
    del os.environ["JARVIS_TELEGRAM_TOKEN"]
    os.environ["JARVIS_TELEGRAM_PROPRIETAIRE"] = str(PROPRIO)
    check("propriétaire seul : inactif", not t0.configure() and "jeton" in t0.manque())
    t0.attente_inactif_s = 0.05
    t0.demarrer()
    await asyncio.sleep(0.3)
    check("inactif : aucun appel au serveur", not FAUX.appels, str(FAUX.appels[:2]))
    await t0.arreter()
    os.environ["JARVIS_TELEGRAM_TOKEN"] = JETON
    os.environ["JARVIS_TELEGRAM"] = "0"
    check("désactivé dans les réglages : inactif", not t0.configure() and "désactivé" in t0.manque())
    del os.environ["JARVIS_TELEGRAM"]
    check("jeton + propriétaire : actif", t0.configure())

    print("2. Le propriétaire écrit : demande distante, réponse sur le même chat")
    bots = M.demarrer(faux_tour)
    tg = M.canal("telegram")
    assert isinstance(tg, Telegram)
    tg.attente_poll = 1
    tg.reprise = Reprise(base=0.05, maxi=0.2)
    check("Discord, non configuré, attend sans rien faire", not M.canal("discord").configure())
    check("connecté (getMe)", await attendre(lambda: tg.etat.connecte), tg.etat.erreur)
    FAUX.pousser(msg("bonjour"))
    check("réponse envoyée au propriétaire", await attendre(lambda: any(MARQUEUR in d["text"] for d in envoyes_a(PROPRIO))))
    rep = next(d for d in envoyes_a(PROPRIO) if MARQUEUR in d["text"])
    check("en HTML de Telegram (gras rendu)", rep.get("parse_mode") == "HTML" and "<b>samir</b>" in rep["text"], rep["text"][:60])
    check("« en train d'écrire » pendant le tour", any(d.get("action") == "typing" for d in FAUX.de("sendChatAction")))
    check("le tour a reçu le texte", TOURS == ["bonjour"], str(TOURS))

    print("3. Seul le propriétaire : les autres sont ignorés et comptés")
    n_tours, n_env = len(TOURS), len(FAUX.de("sendMessage"))
    FAUX.pousser(msg(f"salut {MARQUEUR}", de=INCONNU))
    FAUX.pousser(msg("bonjour", de=PROPRIO, chat=-100123, type_="group"))
    FAUX.pousser(msg("bonjour", de=INCONNU, chat=PROPRIO))
    await attendre(lambda: tg.etat.etrangers >= 3, 3)
    await asyncio.sleep(0.2)
    check("trois messages étrangers comptés", tg.etat.etrangers == 3, str(tg.etat.etrangers))
    check("aucun tour, aucune réponse", len(TOURS) == n_tours and len(FAUX.de("sendMessage")) == n_env)
    check("rien envoyé à l'inconnu ni au groupe", not envoyes_a(INCONNU) and not envoyes_a(-100123))
    from jarvis_core.brain import evenements

    check("une seule note sur le bus des évènements (priorité 1)",
          len([e for e in evenements.historique(50) if e.type == "messagerie_inconnu"]) == 1)

    print("4. Dédoublonnage")
    FAUX.pousser(msg("bis", mid=9001))
    FAUX.pousser(msg("bis", mid=9001))
    await attendre(lambda: "bis" in TOURS)
    await asyncio.sleep(0.4)
    check("le même message livré deux fois : un seul tour", TOURS.count("bis") == 1, str(TOURS))
    check("doublon compté", tg.etat.doublons >= 1)

    print("5. Les longs messages sont découpés")
    avant = len(envoyes_a(PROPRIO))
    FAUX.pousser(msg("long"))
    await attendre(lambda: any("Fin du rapport" in d["text"] for d in envoyes_a(PROPRIO)))
    morceaux = envoyes_a(PROPRIO)[avant:]
    check("plusieurs messages", len(morceaux) >= 3, str(len(morceaux)))
    check("chacun sous 4096 caractères", all(len(d["text"]) <= 4096 for d in morceaux), str([len(d["text"]) for d in morceaux]))
    check("blocs de code refermés dans chaque morceau", all(d["text"].count("<pre>") == d["text"].count("</pre>") for d in morceaux))

    print("6. Accords : boutons Oui / Non reliés à LA demande de la file")
    FAUX.pousser(msg("envoie"))
    await attendre(lambda: bool(accords.en_attente()) and carte_de(accords.en_attente()[-1].id) is not None)
    d1 = accords.en_attente()[-1]
    carte = carte_de(d1.id)
    check("une carte avec Oui / Non", carte is not None and "Accord demandé" in carte["text"])
    check("la demande est marquée présentée sur Telegram", "telegram" in d1.canaux)
    check("l'adresse de Bob est échappée (HTML inerte)", carte is not None and "&lt;bob@x&gt;" in carte["text"])
    mid = FAUX.msg
    n_tours = len(TOURS)
    FAUX.pousser(clic(mid, f"acc:{d1.id}:o"))
    check("le clic tranche la demande, sur Telegram", await attendre(lambda: d1.etat == accords.ACCORDEE) and d1.canal == "telegram")
    check("la carte est mise à jour sans boutons", await attendre(lambda: any(
        "accordée sur Telegram" in e["text"] and e["reply_markup"] == {"inline_keyboard": []} for e in FAUX.de("editMessageText"))))
    check("le clic est acquitté", any(a.get("text") == "C'est noté." for a in FAUX.de("answerCallbackQuery")))
    check("un tour « oui » suit, et l'outil voit l'accord", await attendre(lambda: len(TOURS) > n_tours and TOURS[-1] == "oui")
          and await attendre(lambda: ACCORDE[-1:] == [True]), str(TOURS[-2:]))

    print("7. Clic tardif : rien ne change")
    n_tours, n_edit = len(TOURS), len(FAUX.de("editMessageText"))
    FAUX.pousser(clic(mid, f"acc:{d1.id}:n"))
    await attendre(lambda: len(FAUX.de("editMessageText")) > n_edit)
    await asyncio.sleep(0.2)
    check("la demande reste accordée", d1.etat == accords.ACCORDEE)
    check("la carte montre la décision", "accordée sur Telegram" in FAUX.de("editMessageText")[-1]["text"])
    check("aucun tour", len(TOURS) == n_tours)
    check("clic tardif acquitté « Rien n'a changé »", FAUX.de("answerCallbackQuery")[-1].get("text") == "Rien n'a changé.")
    FAUX.pousser(clic(mid, f"acc:{d1.id}:o", de=INCONNU))
    await attendre(lambda: tg.etat.etrangers == 4)
    check("bouton touché par un inconnu : ignoré, compté", tg.etat.etrangers == 4)

    print("8. Décidée ailleurs : la carte le dit")
    FAUX.pousser(msg("envoie2"))
    await attendre(lambda: any(d.quoi.startswith("l'envoi du mail « envoie2") for d in accords.en_attente()))
    d2 = next(d for d in accords.en_attente() if "envoie2" in d.quoi)
    await attendre(lambda: carte_de(d2.id) is not None)
    threading.Thread(target=accords.trancher, args=(d2.id, False, "whatsapp")).start()
    check("carte mise à jour : « réglé, refusée sur WhatsApp »", await attendre(lambda: any(
        "réglé, refusée sur WhatsApp" in e["text"] for e in FAUX.de("editMessageText"))))

    print("9. Action critique : impossible à distance, jamais de boutons")
    FAUX.pousser(msg("critique"))
    check("le cerveau répond « impossible à distance »", await attendre(lambda: any(
        "IMPOSSIBLE À DISTANCE" in d["text"] for d in envoyes_a(PROPRIO))))
    FAUX.pousser(msg("critique2"))
    await attendre(lambda: any(d.critique for d in accords.en_attente()))
    dc = next(d for d in accords.en_attente() if d.critique)
    check("carte critique sans boutons", await attendre(lambda: any(
        "action critique" in d["text"] and "reply_markup" not in d for d in envoyes_a(PROPRIO))))
    check("pas présentée comme tranchable sur Telegram", "telegram" not in dc.canaux)
    FAUX.pousser(clic(FAUX.msg, f"acc:{dc.id}:o"))
    await asyncio.sleep(0.5)
    check("un « oui » forgé ne l'accorde pas", dc.ouverte())

    print("10. « oui » tapé sous une carte ouverte")
    FAUX.pousser(msg("envoie3"))
    await attendre(lambda: any("envoie3" in d.quoi for d in accords.en_attente()))
    d3 = next(d for d in accords.en_attente() if "envoie3" in d.quoi)
    await attendre(lambda: carte_de(d3.id) is not None)
    accords.annuler(dc.id)                               # la critique n'est plus ouverte : une seule carte ouverte
    await tg.balayer()
    FAUX.pousser(msg("oui"))
    check("tranchée sur Telegram", await attendre(lambda: d3.etat == accords.ACCORDEE) and d3.canal == "telegram")
    check("la carte est mise à jour", await attendre(lambda: any("envoie3" in e["text"] and "accordée sur Telegram" in e["text"]
                                                                 for e in FAUX.de("editMessageText"))))

    print("11. Reprise après coupure")
    rep0 = tg.etat.reprises
    FAUX.coupures = 3
    check("trois coupures : reconnexions", await attendre(lambda: tg.etat.reprises >= rep0 + 3, 8), str(tg.etat.reprises))
    FAUX.pousser(msg("après coupure"))
    check("puis le message passe", await attendre(lambda: "après coupure" in TOURS, 8))
    check("connecté de nouveau", tg.etat.connecte)

    print("12. Jeton refusé")
    os.environ["JARVIS_TELEGRAM_TOKEN"] = "9999:MAUVAIS-TOKEN-SECRET"
    mauvais = Telegram(faux_tour)
    mauvais.demarrer()
    check("« jeton refusé », pas de connexion", await attendre(lambda: "jeton refusé" in mauvais.etat.erreur)
          and not mauvais.etat.connecte)
    await mauvais.arreter()
    os.environ["JARVIS_TELEGRAM_TOKEN"] = JETON

    print("13. Le jeton se teste par getMe (page Paramètres)")
    from jarvis_core.socle.config import secrets as S

    check("bon jeton : ok", await asyncio.to_thread(S.tester, "JARVIS_TELEGRAM_TOKEN", JETON) == S.OK)
    check("mauvais jeton : refusée", await asyncio.to_thread(S.tester, "JARVIS_TELEGRAM_TOKEN", "1:SECRET-faux") == S.REFUSEE)

    print("14. L'outil messageries")
    from jarvis_core.modules.communication.messages.messageries_tools import messageries

    sortie = (await messageries.handler({}))["content"][0]["text"]
    check("Telegram connecté, dernier échange", "Telegram · connecté · dernier échange" in sortie, sortie)
    check("inconnus ignorés comptés", "message(s) d'inconnus ignoré(s)" in sortie, sortie)
    check("Discord inactif, et pourquoi", "Discord · inactif (il manque" in sortie, sortie)
    check("ni identifiant ni jeton", str(PROPRIO) not in sortie and "SECRET" not in sortie)

    await M.arreter()
    owner_gate.reset()


def main() -> int:
    serveur = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=serveur.serve_forever, daemon=True).start()
    try:
        asyncio.run(scenarios(f"http://127.0.0.1:{serveur.server_address[1]}"))
    finally:
        serveur.shutdown()
    print("15. Le journal ne contient rien de ce qui a été échangé")
    j, jb = JOURNAL.getvalue(), JOURNAL_BOTS.getvalue()
    check("journal des bots non vide", "telegram · message du propriétaire reçu" in jb)
    check("aucun texte de réponse dans tout le journal", MARQUEUR not in j)
    check("aucun texte de message ni de demande dans le journal des bots",
          not any(m in jb.lower() for m in ("bonjour", "envoie", "bob", "porte", "après coupure", "long")),
          next((l for l in jb.splitlines() if any(m in l.lower() for m in ("bonjour", "envoie", "bob"))), ""))
    check("aucun identifiant de compte", str(PROPRIO) not in j and str(INCONNU) not in j)
    check("aucun jeton", "TOKEN-SECRET" not in j and "MAUVAIS-TOKEN" not in j)
    print(f"\n{'ÉCHECS : ' + ', '.join(FAILS) if FAILS else 'Tout est bon.'}")
    return 1 if FAILS else 0


if __name__ == "__main__":
    raise SystemExit(main())
