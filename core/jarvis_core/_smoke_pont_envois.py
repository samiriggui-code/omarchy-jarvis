"""Pont de l'interface (8767) : un écran qui ne lit plus ou qui se coupe ne fait plus déborder le journal.

Le 20/12 à 21:07, la page du HUD figée a été rechargée six fois en deux minutes : les envois lancés vers elle échouaient
tous à la coupure (923 « socket.send() raised exception » d'asyncio). Vrai serveur websockets local branché sur le
vrai `OrbBridge._ws_client`, vrais clients ; rien ne sort du poste.

Usage (depuis core/, venv) :
  python -m jarvis_core._smoke_pont_envois
"""
from __future__ import annotations

import asyncio
import logging
import socket
import struct

from websockets.asyncio.client import connect
from websockets.asyncio.server import serve

from jarvis_core.surfaces import bridge as B

ECHECS: list[str] = []


def check(nom: str, ok: bool, detail: str = "") -> None:
    print(("  ok  " if ok else "  ÉCHEC  ") + nom + (f" — {detail}" if detail and not ok else ""))
    if not ok:
        ECHECS.append(nom)


class Compteur(logging.Handler):
    def __init__(self) -> None:
        super().__init__()
        self.n = 0

    def emit(self, record: logging.LogRecord) -> None:
        if "socket.send() raised exception" in record.getMessage():
            self.n += 1


async def attendre(cond, delai: float = 2.0) -> bool:
    fin = asyncio.get_running_loop().time() + delai
    while not cond():
        if asyncio.get_running_loop().time() > fin:
            return False
        await asyncio.sleep(0.01)
    return True


async def scenario() -> None:
    pont = B.OrbBridge(lambda _c: asyncio.sleep(0))
    compteur = Compteur()
    logging.getLogger("asyncio").addHandler(compteur)
    async with serve(pont._ws_client, "127.0.0.1", 0) as serveur:
        port = serveur.sockets[0].getsockname()[1]

        # 1. Un écran coupé net (RST, comme une page rechargée) pendant une rafale de messages.
        async with connect(f"ws://127.0.0.1:{port}") as client:
            await client.recv()                                  # l'état d'accueil
            check("l'écran est inscrit", await attendre(lambda: len(pont._ws) == 1))
            prise = client.transport.get_extra_info("socket")
            prise.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER, struct.pack("ii", 1, 0))
            client.transport.abort()                             # coupure brutale côté client
            for i in range(300):                                 # ~10 s de niveaux audio
                pont.emit({"t": "level", "v": i / 300})
            await asyncio.sleep(0.3)
        check("coupure pendant une rafale : rien d'asyncio dans le journal", compteur.n == 0,
              f"{compteur.n} ligne(s)")
        check("l'écran coupé est retiré", await attendre(lambda: not pont._ws))
        check("plus aucun envoi en attente pour lui", await attendre(lambda: not pont._en_attente),
              str(pont._en_attente))

        # 2. Un écran qui ne lit plus : au-delà du plafond, il est déconnecté au lieu d'accumuler les envois.
        plafond = B.PLAFOND_ENVOIS
        B.PLAFOND_ENVOIS = 3
        try:
            async with connect(f"ws://127.0.0.1:{port}") as client:
                await client.recv()
                await attendre(lambda: len(pont._ws) == 1)
                ws = next(iter(pont._ws))
                bloque = asyncio.Event()

                async def envoi_bloque(_data: str) -> None:      # la page figée : l'envoi ne finit jamais
                    await bloque.wait()

                ws.send = envoi_bloque
                for i in range(10):
                    pont.emit({"t": "level", "v": i / 10})
                await asyncio.sleep(0.05)
                check("écran qui ne lit plus : déconnecté au plafond", ws not in pont._ws)
                check("pas plus d'envois lancés que le plafond", pont._en_attente.get(ws, 0) <= 3,
                      str(pont._en_attente.get(ws)))
                bloque.set()
        finally:
            B.PLAFOND_ENVOIS = plafond

        # 3. Un écran sain reçoit tout, dans l'ordre.
        async with connect(f"ws://127.0.0.1:{port}") as client:
            await client.recv()
            await attendre(lambda: len(pont._ws) == 1)
            for i in range(50):
                pont.emit({"t": "level", "v": round(i / 50, 3)})
            recus = [await asyncio.wait_for(client.recv(), 2) for _ in range(50)]
            check("écran sain : les 50 messages arrivent", len(recus) == 50)
            check("écran sain : toujours inscrit", len(pont._ws) == 1)
    logging.getLogger("asyncio").removeHandler(compteur)


def main() -> int:
    asyncio.run(scenario())
    print(f"\n{len(ECHECS)} échec(s) : {', '.join(ECHECS)}" if ECHECS else "\nTout est bon.")
    return 1 if ECHECS else 0


if __name__ == "__main__":
    raise SystemExit(main())
