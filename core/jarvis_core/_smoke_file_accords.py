"""Une seule file d'accords (2/11, `brain/accords.py`) : le premier canal qui répond tranche, partout.

Faux canaux seulement : la voix est `owner_gate.heard`, ntfy un faux serveur local et le bouton `?dire` de
`telephone.traiter` (Tailscale remplacé), WhatsApp le `_answer` de `wa_approvals` avec Autark remplacé. Aucun envoi réel.

    cd core && .venv/bin/python -m jarvis_core._smoke_file_accords
"""
from __future__ import annotations

import asyncio
import json
import logging
import os
import threading
import time
from http.server import BaseHTTPRequestHandler, HTTPServer
from urllib.parse import parse_qs, urlsplit

FAILS: list[str] = []
RECU: list[dict] = []


def check(label: str, ok: bool, detail: str = "") -> None:
    print(("  OK  " if ok else "  ÉCHEC ") + label + (f" ({detail})" if detail and not ok else ""))
    if not ok:
        FAILS.append(label)


class FauxNtfy(BaseHTTPRequestHandler):
    def do_POST(self) -> None:  # noqa: N802
        n = int(self.headers.get("Content-Length") or 0)
        RECU.append({"entetes": dict(self.headers), "corps": self.rfile.read(n)})
        self.send_response(200)
        self.end_headers()
        self.wfile.write(b'{"id":"x"}')

    def log_message(self, *_a) -> None:
        pass


JSON_ = {"Content-Type": "application/json", "Host": "100.64.0.3:8766", "Sec-Fetch-Site": "same-origin"}


async def main_async() -> None:
    from jarvis_core.modules.satellites.android import telephone as T
    from jarvis_core.brain import accords as A
    from jarvis_core.socle.securite import critique as C
    from jarvis_core.socle.securite import owner_gate as G
    from jarvis_core.modules.communication.messages import ntfy_tools as N

    serveur = HTTPServer(("127.0.0.1", 0), FauxNtfy)
    threading.Thread(target=serveur.serve_forever, daemon=True).start()
    os.environ["JARVIS_NTFY_URL"] = f"http://127.0.0.1:{serveur.server_port}/jarvis-test"
    os.environ["JARVIS_TELEPHONE_URL"] = "http://100.64.0.3:8766/v1/telephone"
    T.appareil = lambda ip: "iphone-samir"
    tours: list[str] = []

    async def tour(texte: str) -> str:
        G.heard(texte)                                  # comme tour_telephone : la phrase tapée vaut parole
        tours.append(texte)
        return "ok"

    async def bouton(lien: str) -> tuple[int, dict]:
        q = parse_qs(urlsplit(lien).query)
        code, _, corps = await T.traiter("POST", "/v1/telephone/dire", "100.64.0.1",
                                         {"texte": q["dire"][0], "jeton": q["j"][0]}, tour, entetes=JSON_)
        return code, json.loads(corps)

    def liens() -> dict[str, str]:
        """Les boutons de la dernière notification envoyée au faux ntfy : {libellé: url}."""
        brut = RECU[-1]["entetes"].get("Actions", "")
        from email.header import decode_header

        brut = "".join(b.decode(c or "utf-8") if isinstance(b, bytes) else b for b, c in decode_header(brut))
        out = {}
        for a in brut.split(";"):
            parts = [p.strip() for p in a.split(",")]
            if len(parts) >= 3:
                out[parts[1]] = parts[2]
        return out

    print("1. La file : identifiant, premier qui tranche, expiration")
    A.reset()
    d = A.ouvrir("x", "fp1", "l'envoi du message à Bob")
    check("une demande a un identifiant et attend", d.id.startswith("acc-") and d.ouverte() and A.en_attente() == [d])
    check("la même action ne crée pas une deuxième demande", A.ouvrir("x", "fp1", "autre") is d)
    prevenus: list[tuple[str, str]] = []
    A.abonner("whatsapp", lambda dd: prevenus.append(("whatsapp", dd.canal)))
    A.abonner("ntfy", lambda dd: prevenus.append(("ntfy", dd.canal)))
    ok, _ = A.trancher(d.id, True, "ntfy")
    check("le premier canal tranche", ok and d.etat == A.ACCORDEE and d.canal == "ntfy")
    check("les AUTRES canaux sont prévenus (pas celui qui a tranché)", prevenus == [("whatsapp", "ntfy")], str(prevenus))
    ok, msg = A.trancher(d.id, False, "whatsapp")
    check("le deuxième ne peut plus trancher, et on lui dit pourquoi", not ok and d.etat == A.ACCORDEE and "déjà tranchée" in msg, msg)
    check("canal inconnu refusé", not A.trancher(A.ouvrir("x", "fp2").id, True, "pigeon")[0])
    e = A.ouvrir("x", "fp3", "test", ttl=30)
    e.expire = time.time() - 1
    ok, msg = A.trancher(e.id, True, "voix")
    check("une demande expirée ne se tranche plus", not ok and e.etat == A.EXPIREE and "expiré" in msg, msg)

    print("2. owner_gate : compatibilité, et le oui d'un autre canal")
    G.reset()
    check("1er appel : refus + demande dans la file", G.require("gmail", "a", "b", what="l'envoi du mail") is not None
          and len(A.en_attente()) == 1)
    d = A.en_attente()[0]
    check("la demande dit ce qui va se passer", d.quoi == "l'envoi du mail" and not d.critique)
    G.heard("oui")
    check("la voix sur place accorde (comme avant)", G.require("gmail", "a", "b", what="l'envoi du mail") is None)
    check("… et ferme la demande pour tous les canaux", d.etat == A.ACCORDEE and d.canal == "voix" and not A.en_attente())
    ok, msg = A.trancher(d.id, False, "ntfy")
    check("un « non » arrivé après ne change rien", not ok and "déjà tranchée" in msg)
    check("usage unique (comme avant)", G.require("gmail", "a", "b", what="l'envoi du mail") is not None)
    G.reset()
    G.require("whatsapp", "message", "Bob", "salut", what="l'envoi à Bob")
    d = A.en_attente()[0]
    A.trancher(d.id, True, "whatsapp")
    check("un « oui » d'un autre canal autorise l'action (sans phrase sur place)",
          G.require("whatsapp", "message", "Bob", "salut", what="l'envoi à Bob") is None)
    check("… une seule fois", G.require("whatsapp", "message", "Bob", "salut", what="l'envoi à Bob") is not None)
    G.reset()
    G.require("gmail", "c", what="l'envoi du mail C")
    d = A.en_attente()[0]
    A.trancher(d.id, False, "ntfy", motif="pas maintenant")
    G.heard("oui")
    refus = G.require("gmail", "c", what="l'envoi du mail C")
    check("refusée ailleurs : le oui d'ici ne la rouvre pas, le refus est dit", refus is not None and "refusé" in refus
          and "pas maintenant" in refus, str(refus))
    check("après le refus lu, une nouvelle demande est posée", G.require("gmail", "c", what="l'envoi du mail C") is not None
          and len(A.en_attente()) == 1 and A.en_attente()[0].id != d.id)
    G.reset()
    G.require("x", 1, what="a")
    G.heard("non")
    G.heard("oui, envoie")
    check("sur place, « non » puis « oui » : la dernière phrase compte (comme avant)", G.require("x", 1, what="a") is None)

    print("3. Action critique : jamais un oui d'ailleurs")
    G.reset()
    C.reset()
    vu = C.visage_requis
    C.visage_requis = lambda: False                     # le visage est testé par _smoke_critique ; ici la file seule
    try:
        check("1er appel critique : refus", C.exiger("deploy", "ichivol", what="le déploiement d'IchiVol") is not None)
        d = A.en_attente()[0]
        check("la demande est marquée critique", d.critique)
        for canal in ("whatsapp", "ntfy", "telephone", "interface"):
            ok, msg = A.trancher(d.id, True, canal)
            check(f"« oui » {A.NOMS[canal]} refusé, la demande reste ouverte", not ok and d.ouverte() and "critique" in msg, msg)
        check("rien n'est autorisé", C.exiger("deploy", "ichivol", what="le déploiement d'IchiVol") is not None)
        check("un bouton ntfy ne se lie jamais à une demande critique", N._demande_ouverte("") == "" and N._demande_ouverte(d.id) == "")
        G.heard("oui")
        check("la parole sur place l'accorde", C.exiger("deploy", "ichivol", what="le déploiement d'IchiVol") is None
              and d.etat == A.ACCORDEE and d.canal == "voix")
        G.reset()
        C.exiger("deploy", "ichivol", what="le déploiement d'IchiVol")
        d = A.en_attente()[0]
        check("un « non » de n'importe où la referme", A.trancher(d.id, False, "whatsapp")[0] and d.etat == A.REFUSEE)
        G.heard("oui")
        check("… et la parole d'ici ne la rouvre pas", C.exiger("deploy", "ichivol", what="le déploiement d'IchiVol") is not None)
    finally:
        C.visage_requis = vu

    print("4. ntfy : les boutons Oui / Non tranchent LA demande, une seule fois")
    G.reset()
    RECU.clear()
    G.require("gmail", "d", what="l'envoi du mail D")
    d = A.en_attente()[0]
    ok, _ = N.envoyer("Jarvis", "Je peux envoyer le mail D ?", question=True)
    b = liens()
    check("la question part avec Oui / Non / Répondre", ok and set(b) >= {"Oui", "Non", "Répondre"}, str(b))
    check("la demande sait qu'elle est sur le téléphone", "ntfy" in d.canaux)
    code, rep = await bouton(b["Oui"])
    check("le bouton Oui tranche la demande, puis le tour part", code == 200 and d.etat == A.ACCORDEE and d.canal == "ntfy"
          and tours[-1:] == ["oui"], f"{code} {rep} {d.etat}")
    check("l'outil rappelé passe", G.require("gmail", "d", what="l'envoi du mail D") is None)
    code, _ = await bouton(b["Non"])
    check("le bouton Non de la même notification ne sert plus (déjà tranché)", code == 200 and d.etat == A.ACCORDEE)
    G.reset()
    RECU.clear()
    G.require("gmail", "e", what="l'envoi du mail E")
    d = A.en_attente()[0]
    N.envoyer("Jarvis", "Je peux envoyer le mail E ?", question=True)
    b = liens()
    n = len(RECU)
    G.heard("oui")
    check("la voix tranche d'abord", G.require("gmail", "e", what="l'envoi du mail E") is None and d.canal == "voix")
    for _ in range(50):
        if len(RECU) > n:
            break
        await asyncio.sleep(0.05)
    check("le téléphone est prévenu : « réglé »", len(RECU) == n + 1 and "accordée" in RECU[-1]["corps"].decode(),
          str([r["corps"][:80] for r in RECU[n:]]))
    nt = len(tours)
    code, rep = await bouton(b["Non"])
    check("le Non touché ensuite ne change rien et ne lance aucun tour", code == 200 and d.etat == A.ACCORDEE
          and len(tours) == nt and "déjà tranchée" in rep.get("reponse", "").lower(), str(rep))

    print("5. WhatsApp (approbations d'Autark) : même file")
    from jarvis_core.desktop import wa_approvals as W

    A.reset()
    W.STATE = __import__("pathlib").Path(os.environ["JARVIS_TMP"]) / "wa.json"
    appliques: list[tuple[str, str]] = []
    W.apply_decision = lambda act, ref, reason, notified: (appliques.append((act, ref)), f"🤖 appliqué {act}")[1]
    bot = W.WaApprovals()
    bot.state["notified"] = ["apr_1", "apr_2"]
    d1 = W.ouvrir_accord({"id": "apr_1", "kind": "budget_increase", "title": "Budget +10 €"})
    check("l'approbation signalée entre dans la file", d1.ouverte() and "whatsapp" in d1.canaux and "Budget" in d1.quoi)
    r = await bot._answer("OK apr_1", ["apr_1", "apr_2"])
    check("« OK apr_1 » sur WhatsApp tranche et s'applique", d1.etat == A.ACCORDEE and d1.canal == "whatsapp"
          and appliques == [("grant", "apr_1")] and "appliqué" in (r or ""), str(r))
    r = await bot._answer("NON apr_1 trop cher", ["apr_2"])
    check("un deuxième « NON apr_1 » ne change rien, et le dit", appliques == [("grant", "apr_1")]
          and "déjà tranchée" in (r or "").lower(), str(r))
    d2 = W.ouvrir_accord({"id": "apr_2", "kind": "mission_start", "title": "Mission X"})
    A.trancher(d2.id, False, "interface", motif="pas cette semaine")
    for _ in range(20):
        await asyncio.sleep(0.02)
    check("tranchée dans l'interface : appliquée sur Autark", appliques[-1] == ("reject", "apr_2"), str(appliques))
    check("… et la confirmation attend d'être envoyée sur WhatsApp", bot._ailleurs and "interface" in bot._ailleurs[-1],
          str(bot._ailleurs))
    r = await bot._answer("OK apr_2", ["apr_2"])
    check("le « OK apr_2 » tardif sur WhatsApp est refusé, sans rien appliquer",
          "déjà tranchée" in (r or "").lower() and appliques.count(("grant", "apr_2")) == 0, str(r))
    A.desabonner("whatsapp", bot._sur_decision)

    serveur.shutdown()
    for k in ("JARVIS_NTFY_URL", "JARVIS_TELEPHONE_URL"):
        os.environ.pop(k, None)


def main() -> int:
    import tempfile

    logging.disable(logging.CRITICAL)
    with tempfile.TemporaryDirectory() as tmp:
        os.environ["JARVIS_TMP"] = tmp
        asyncio.run(main_async())
    print(f"\n{'ÉCHECS : ' + ', '.join(FAILS) if FAILS else 'Tout est bon.'}")
    return 1 if FAILS else 0


if __name__ == "__main__":
    raise SystemExit(main())
