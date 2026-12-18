"""Les cinq correctifs du 17/11 (chantier « Jarvis structuré », étape 1), par leurs vrais points d'entrée.

1. La garde : une portée ou une action accentuée n'est plus coupée en morceaux (brain/modules._mots, niveau).
2. Le relais 8767 refuse une origine étrangère (surfaces/uiproxy.process_request).
3. Aucun modèle chinois par défaut (config, providers, voicebox).
4. La capture de screen_look tient dans 1280 × 800 : les clics de computer ne glissent plus.
5. La prise de l'orbe ne perd plus la ligne d'un client qui écrit puis ferme aussitôt (surfaces/bridge).

Usage (depuis core/, venv) :
  python -m jarvis_core._smoke_correctifs_1711
"""

from __future__ import annotations

import asyncio
import os
import sys
import tempfile
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


def check(label: str, cond: bool, detail: str = "") -> None:
    status = "OK" if cond else "FAIL"
    suffix = f" — {detail}" if detail else ""
    print(f"  [{status}] {label}{suffix}")
    if not cond:
        raise SystemExit(1)


def test_accents_de_la_garde() -> None:
    from jarvis_core.socle.registre import modules

    check("« déplacer » reste un mot", modules._mots("ranger, fermer, déplacer") == {"ranger", "fermer", "deplacer"})
    check("« Entrée » reste un mot", modules._mots("Entrée") == {"entree"})
    check("un service utilisateur demande l'accord", modules.niveau("appli", "service") == modules.OWNER_GATE)


def test_relais_origine_etrangere() -> None:
    from jarvis_core.surfaces import uiproxy

    def requete(**entetes: str) -> SimpleNamespace:
        return SimpleNamespace(path="/lang", headers=entetes)

    refus = asyncio.run(uiproxy.process_request(None, requete(Origin="https://exemple.invalid")))
    check("origine étrangère refusée (403)", refus is not None and refus.status_code == 403)
    croise = asyncio.run(uiproxy.process_request(None, requete(**{"Sec-Fetch-Site": "cross-site"})))
    check("requête inter-sites refusée (403)", croise is not None and croise.status_code == 403)
    ok = asyncio.run(uiproxy.process_request(None, requete(Origin=uiproxy.UI_ORIGINS[0])))
    check("l'interface locale passe", ok is not None and ok.status_code == 200)


def test_rien_de_chinois_par_defaut() -> None:
    from jarvis_core.socle.config import config
    from jarvis_core.voice import voicebox

    sources = (Path(config.__file__), ROOT / "jarvis_core" / "socle" / "moteur" / "providers.py")
    check("aucun qwen par défaut", not any("qwen/" in p.read_text(encoding="utf-8") for p in sources))
    check("voicebox sans moteur qwen", not any(e.startswith("qwen") for e in voicebox.ENGINES))


def test_echelle_des_captures() -> None:
    from jarvis_core.modules.bureau.omarchy import computer_tools

    s = computer_tools.echelle_pour(1920, 1080)
    check("1920 × 1080 → 1280 × 720", round(1920 * s) == 1280 and round(1080 * s) == 720)
    check("jamais au-dessus de 0,75", computer_tools.echelle_pour(800, 600) == computer_tools.SHOT_SCALE)
    computer_tools.retenir_echelle(s)
    check("computer convertit avec la dernière échelle", computer_tools.echelle() == s)


def test_prise_orbe_ligne_unique() -> None:
    from jarvis_core.surfaces import bridge

    async def scenario() -> list[str]:
        recues: list[str] = []

        async def commande(cmd: str) -> None:
            recues.append(cmd)

        with tempfile.TemporaryDirectory() as tmp:
            os.environ["XDG_RUNTIME_DIR"] = tmp
            os.environ["JARVIS_UI_WS_PORT"] = "0"
            pont = bridge.OrbBridge(commande)
            await pont.start()
            for i in range(5):
                _, w = await asyncio.open_unix_connection(str(bridge.socket_path()))
                w.write(f"announce essai {i}\n".encode())
                await w.drain()
                w.close()
            await asyncio.sleep(0.3)
            pont._server.close()  # type: ignore[union-attr]
        return recues

    recues = asyncio.run(scenario())
    check("5 lignes sur 5 reçues", len(recues) == 5, str(recues))


def main() -> None:
    test_accents_de_la_garde()
    test_relais_origine_etrangere()
    test_rien_de_chinois_par_defaut()
    test_echelle_des_captures()
    test_prise_orbe_ligne_unique()
    print("\n_smoke_correctifs_1711 : OK")


if __name__ == "__main__":
    main()
