"""Paramètres › Diagnostic : POST /diagnostic par le vrai serveur des réglages, avec un faux Jarvis de bureau branché.

Rien de réel : HOME, JARVIS_CONFIG et trousseau factices, faux `pactl` et faux `claude` sur le PATH, l'appel à
ElevenLabs remplacé (on vérifie seulement qu'il est fait, en lecture)."""
from __future__ import annotations

import json
import os
import tempfile
import time
from pathlib import Path
from urllib import error, request

TMP = Path(tempfile.mkdtemp(prefix="jarvis-diagnostic-"))
os.environ["HOME"] = str(TMP)
os.environ["JARVIS_CONFIG"] = str(TMP / "cfg/jarvis.toml")
for k in [k for k in os.environ if k.startswith("JARVIS_") and k != "JARVIS_CONFIG"]:
    del os.environ[k]
for k in ("ELEVENLABS_API_KEY", "ANTHROPIC_API_KEY"):
    os.environ.pop(k, None)

import keyring  # noqa: E402
from keyring.backend import KeyringBackend  # noqa: E402


class Memoire(KeyringBackend):
    priority = 1  # type: ignore[assignment]

    def __init__(self) -> None:
        super().__init__()
        self.d: dict[tuple[str, str], str] = {}

    def get_password(self, service: str, username: str) -> str | None:
        return self.d.get((service, username))

    def set_password(self, service: str, username: str, password: str) -> None:
        self.d[(service, username)] = password

    def delete_password(self, service: str, username: str) -> None:
        self.d.pop((service, username), None)


keyring.set_keyring(Memoire())

ECHECS: list[str] = []


def check(nom: str, ok: bool, detail: str = "") -> None:
    print(("  OK  " if ok else "  ÉCHEC  ") + nom + (f" — {detail}" if detail and not ok else ""))
    if not ok:
        ECHECS.append(nom)


def _faux_programmes(muet: bool) -> None:
    b = TMP / "bin"
    b.mkdir(exist_ok=True)
    (b / "claude").write_text("#!/bin/sh\necho '9.9.9 (Claude Code)'\n")
    (b / "pactl").write_text("#!/bin/sh\ncase \"$1\" in\n get-default-sink) echo sortie_a ;;\n"
                             f" get-sink-mute) echo 'Mute: {'yes' if muet else 'no'}' ;;\n"
                             " get-sink-volume) echo 'Volume: front-left: 52428 /  80% / -5,81 dB' ;;\nesac\n")
    for f in b.iterdir():
        f.chmod(0o755)
    if str(b) not in os.environ["PATH"]:
        os.environ["PATH"] = f"{b}:{os.environ['PATH']}"


def _appel(port: int, jeton: str, corps: dict) -> tuple[int, dict]:
    req = request.Request(f"http://127.0.0.1:{port}/diagnostic", data=json.dumps(corps).encode(), method="POST",
                          headers={"Host": f"127.0.0.1:{port}", "Origin": "http://127.0.0.1:8768",
                                   "Content-Type": "application/json", "X-Jarvis-Jeton": jeton})
    try:
        with request.urlopen(req, timeout=10) as r:
            return r.status, json.loads(r.read())
    except error.HTTPError as exc:
        return exc.code, json.loads(exc.read() or b"{}")


class FauxAgent:
    """Les seuls attributs que le diagnostic lit, ceux du vrai DesktopAgent."""

    def __init__(self) -> None:
        from jarvis_core.boucle.micro import MicHealth

        self._mic_open = True
        self._mic_health = MicHealth()
        self._mic_health.alive = True
        self.wake_enabled = True
        self.orch = type("O", (), {"voice_cache": type("V", (), {"status": lambda self: {"available": True, "clips": 12, "voice": "test"}})()})()

    @property
    def _aec(self) -> bool:
        return True


def main() -> int:
    from jarvis_core.socle.config import secrets
    from jarvis_core.desktop import diagnostic as D
    from jarvis_core.surfaces import reglages_http

    appels: list[str] = []
    secrets._http_get = lambda url, h, timeout=8.0: (appels.append(url), 200)[1]  # type: ignore[assignment]
    secrets._oublier_coffre()
    _faux_programmes(muet=False)
    srv = reglages_http.demarrer(0)
    port, jeton = srv.server_address[1], reglages_http.jeton()

    print("1. Sans Jarvis de bureau, sans compte ni clé")
    code, r = _appel(port, jeton, {})
    doms = {d["id"]: d for d in r.get("domaines", [])}
    check("trois domaines, dans l'ordre", code == 200 and [d["id"] for d in r["domaines"]] == ["cerveau", "voix", "ecoute"], str(r))
    cerv = {c["nom"]: c for c in doms["cerveau"]["controles"]}
    check("Claude Code trouvé, sa version lue", cerv["Claude Code"]["ok"] is True and "9.9.9" in cerv["Claude Code"]["detail"])
    check("ni compte ni clé : connexion à revoir", cerv["Connexion"]["ok"] is False)
    check("le cerveau est « dégradé »", doms["cerveau"]["etat"] == "dégradé")
    voix = {c["nom"]: c for c in doms["voix"]["controles"]}
    check("clé ElevenLabs absente : à revoir, sans appel", voix["Clé ElevenLabs"]["ok"] is False and not appels)
    check("sortie du son : volume lu", voix["Sortie du son"]["ok"] is True and "80%" in voix["Sortie du son"]["detail"])
    check("personne n'écoute : écoute en panne", doms["ecoute"]["etat"] == "en panne")

    print("2. Compte Claude connecté, clé posée, bureau branché")
    (TMP / ".claude").mkdir(exist_ok=True)
    os.environ["ANTHROPIC_API_KEY"] = "cle-test"   # Jarvis ne passe que par la clé, jamais par le compte du poste
    (TMP / ".claude/.credentials.json").write_text(json.dumps({"claudeAiOauth": {
        "accessToken": "a", "refreshToken": "r", "subscriptionType": "max",
        "refreshTokenExpiresAt": (time.time() + 86400) * 1000}}))
    secrets.coffre().ecrire("ELEVENLABS_API_KEY", "cle-factice")
    agent = FauxAgent()
    D.brancher(agent)
    code, r = _appel(port, jeton, {})
    doms = {d["id"]: d for d in r["domaines"]}
    check("tout est ok", all(d["etat"] == "ok" for d in doms.values()), json.dumps(r, ensure_ascii=False)[:400])
    check("la clé ElevenLabs testée, en lecture du compte", appels and appels[-1].endswith("/v1/user"))
    check("jamais une valeur de secret dans la réponse", "cle-factice" not in json.dumps(r))
    eco = {c["nom"]: c for c in doms["ecoute"]["controles"]}
    check("micro ouvert, anti-écho, réveil", eco["Micro"]["ok"] and eco["Anti-écho"]["ok"] and eco["Réveil « Jarvis »"]["ok"])

    print("3. Ce qui se voit")
    agent._mic_health.last_read -= 30
    agent.wake_enabled = False
    _faux_programmes(muet=True)
    code, r = _appel(port, jeton, {"domaine": "ecoute"})
    eco = {c["nom"]: c for c in r["domaines"][0]["controles"]}
    check("un seul domaine demandé", code == 200 and len(r["domaines"]) == 1)
    check("micro bloqué depuis 30 s", eco["Micro"]["ok"] is False and "bloqué" in eco["Micro"]["detail"])
    check("réveil coupé : sans objet, pas une panne", eco["Réveil « Jarvis »"]["ok"] is None)
    code, r = _appel(port, jeton, {"domaine": "voix"})
    check("son coupé : à revoir", {c["nom"]: c for c in r["domaines"][0]["controles"]}["Sortie du son"]["ok"] is False)
    check("domaine inconnu refusé", _appel(port, jeton, {"domaine": "x"})[0] == 400)
    check("sans jeton : refusé", _appel(port, "", {})[0] == 403)
    srv.shutdown()

    print(f"\n{len(ECHECS)} échec(s)" + (f" : {', '.join(ECHECS)}" if ECHECS else "") if ECHECS else "\nTout est bon.")
    return 1 if ECHECS else 0


if __name__ == "__main__":
    raise SystemExit(main())
