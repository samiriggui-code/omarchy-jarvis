"""Le routage des capacités par pièce (14/10) : le registre des appareils trouve qui fait quoi, et où.

Vrai registre, annonces simulées (mêmes messages que le Pi), aucune requête réseau.

    cd core && .venv/bin/python -m jarvis_core.modules.satellites.registre.tests._smoke_routage
"""
from __future__ import annotations

import asyncio
import json

FAILS: list[str] = []


def check(label: str, ok: bool, detail: str = "") -> None:
    print(("  OK  " if ok else "  ÉCHEC ") + label + (f" ({detail})" if detail and not ok else ""))
    if not ok:
        FAILS.append(label)


def annonce(reg, device_id: str, label: str, role: str, caps: list[dict]) -> None:
    reg.handle_http("POST", "/v1/devices/register", {"device_id": device_id, "type": "raspberry_pi",
                                                    "metadata": {"label": label, "role": role, "host": "jarvis-" + role}})
    reg.handle_http("POST", "/v1/devices/capabilities", {"device_id": device_id, "capabilities": caps})


CAPS_PI = [{"name": "camera", "capability_id": "camera.capture", "metadata": {"mjpeg": ":8768/stream.mjpg"}},
           {"name": "audio", "capability_id": "audio.input", "metadata": {"wake": "hey_jarvis"}},
           {"name": "audio", "capability_id": "audio.output", "metadata": {"device": "salon_speaker"}}]


def main() -> int:
    from jarvis_core.modules.satellites.registre import routage as R
    from jarvis_core.modules.satellites.satellite_salon import satellite
    from jarvis_core.modules.satellites.registre.devices import DeviceRegistry

    reg = DeviceRegistry()
    reg.register_local_core()
    annonce(reg, "pi-salon", "Salon", "salon", CAPS_PI)
    R.registre = lambda: reg

    print("1. Qui fait quoi, et où")
    check("le Pi est dans le salon", R.piece(reg.get_device("pi-salon")) == "salon")
    check("le Core est le bureau", R.piece(reg.get_device("nuc-main")) == "bureau")
    check("la sortie son du salon : le Pi", R.sortie_son("Salon") == "pi-salon")
    check("la sortie son du bureau : le PC", R.sortie_son("bureau") == "nuc-main")
    check("pas d'enceinte dans la cuisine", R.sortie_son("cuisine") is None)
    check("les caméras du salon", [d.device_id for d in R.appareils("camera.capture", "salon")] == ["pi-salon"])

    print("2. Où le joindre")
    pi = reg.get_device("pi-salon")
    check("sans annonce : son nom d'hôte .local", R.url(pi, "audio.output") == "http://jarvis-salon.local:8767")
    satellite.noter_annonce("pi-salon", "100.64.0.4")
    check("annoncé : l'adresse de son annonce", R.url(pi, "audio.output") == "http://100.64.0.4:8767")
    check("le port annoncé par la capacité (caméra :8768)", R.url(pi, "camera.capture") == "http://100.64.0.4:8768")
    from jarvis_core.modules.satellites.satellite_salon import salon_speaker

    check("la bouche du satellite suit le registre", salon_speaker._base("pi-salon") == "http://100.64.0.4:8767")

    print("3. Le Pi déménage dans la chambre : rien à toucher dans le Core")
    annonce(reg, "pi-salon", "Chambre", "chambre", CAPS_PI)
    check("il est maintenant dans la chambre", R.piece(reg.get_device("pi-salon")) == "chambre")
    check("la chambre a une enceinte, le salon n'en a plus", R.sortie_son("chambre") == "pi-salon" and R.sortie_son("salon") is None)

    print("4. La vue (pour le cerveau) : sans adresse")
    v = json.dumps(R.vue(), ensure_ascii=False)
    check("par pièce, appareils et capacités", '"chambre"' in v and "audio.output" in v and '"bureau"' in v)
    check("aucune adresse ni nom d'hôte", "100.64" not in v and ".local" not in v and "jarvis-chambre" not in v, v)

    print("5. L'outil pieces")
    from jarvis_core.modules.satellites.satellite_salon import satellite_tools as T

    dits: list = []

    async def parler(texte, dev):
        dits.append((texte, dev))
        return True

    R.parler = parler
    r = asyncio.run(T.pieces.handler({"action": "dire", "piece": "chambre", "texte": "Le dîner est prêt."}))
    check("dire dans la chambre : la voix part vers le Pi", not r.get("is_error") and dits == [("Le dîner est prêt.", "pi-salon")])
    r = asyncio.run(T.pieces.handler({"action": "dire", "piece": "garage", "texte": "test"}))
    check("une pièce sans enceinte : il le dit, avec les pièces connues", r.get("is_error") and "chambre" in r["content"][0]["text"])
    r = asyncio.run(T.pieces.handler({"action": "etat"}))
    check("etat : la vue par pièce", "chambre" in r["content"][0]["text"])
    reg.heartbeat("pi-salon", timestamp=0.0)
    reg._refresh_online() if hasattr(reg, "_refresh_online") else None
    if not reg.get_device("pi-salon").online:
        check("Pi hors ligne : plus de sortie son dans la chambre", R.sortie_son("chambre") is None)

    print(f"\n{'ÉCHECS : ' + ', '.join(FAILS) if FAILS else 'Tout est bon.'}")
    return 1 if FAILS else 0


if __name__ == "__main__":
    raise SystemExit(main())
