"""JARVIS Core : point d'entrée du processus jarvis-core (le Jarvis de bureau, DesktopCore + DesktopAgent)."""

from __future__ import annotations

import asyncio
import logging

from .surfaces.ws.routes import (
    BOOT_ANNOUNCE_GRACE_S,
    HOST,
    PORT,
    ROUTES,
    Route,
    SalonNullWs,
    _SalonNullWs,
)

logger = logging.getLogger("jarvis.core")

__all__ = [
    "BOOT_ANNOUNCE_GRACE_S",
    "HOST",
    "PORT",
    "ROUTES",
    "Route",
    "SalonNullWs",
    "_SalonNullWs",
    "configurer_journal",
    "main",
    "run",
]


def configurer_journal() -> None:
    """La seule configuration du journal du Core (les autres points d'entrée, des outils en ligne de commande, gardent
    la leur). httpx et httpcore à WARNING : sinon chaque requête sortante y est écrite, avec son adresse."""
    logging.basicConfig(level=logging.INFO, format="[%(name)s] %(message)s", force=True)
    for nom in ("httpx", "httpcore"):
        logging.getLogger(nom).setLevel(logging.WARNING)


async def main() -> None:
    from . import desktop_core

    def _diagnostic_taches() -> None:
        """`kill -USR2 <pid>` : chaque tâche asyncio et où elle attend, dans le journal (diagnostic, sans effet)."""
        import io
        import signal

        def vider() -> None:
            for t in asyncio.all_tasks():
                buf = io.StringIO()
                t.print_stack(limit=6, file=buf)
                logger.warning("tâche %s\n%s", t.get_name(), buf.getvalue())

        try:
            asyncio.get_running_loop().add_signal_handler(signal.SIGUSR2, vider)
        except (NotImplementedError, RuntimeError):
            pass

    if desktop_core.possible():
        # Jarvis de bureau (13/10) : le DesktopCore remplace l'ancien Orchestrator du HUD. JARVIS_LEGACY_CORE=1 le remet.
        from .desktop.agent import DesktopAgent

        core = desktop_core.DesktopCore()
        logger.info("JARVIS Core · DesktopCore (sans l'Orchestrator ni le WebSocket 8765) · mode=%s",
                    core.providers.current_mode())
        await core.start_background()
        _diagnostic_taches()
        try:
            await DesktopAgent(core).start()
        except BaseException:
            # Sans ce journal, une erreur ici restait muette : asyncio.run attend alors la fin des tâches déjà lancées
            # (voix, veilleur, pont), Jarvis semble tourner mais « Jarvis bureau prêt » n'arrive jamais.
            logger.exception("démarrage du bureau : échec")
            raise
        await asyncio.Future()
        return

    # Chantier « Jarvis structuré » (17/11) : l'ancien Orchestrator et son WebSocket 8765 (JARVIS_LEGACY_CORE=1) sont
    # sortis du paquet, dans core/archives/ancien-monde (et l'étiquette git archive/avant-structure).
    logger.error("JARVIS Core : le bureau n'est pas disponible (desktop_core.possible() faux) ; plus d'ancien Core.")
    raise SystemExit(1)


def run() -> None:
    configurer_journal()
    try:
        from pathlib import Path

        from dotenv import load_dotenv

        env_path = Path(__file__).resolve().parents[1] / ".env"
        load_dotenv(env_path)
    except ImportError:
        pass
    # Le TOML fait foi (passation du 2/11, §1.1) : ~/.config/jarvis/jarvis.toml est posé dans l'environnement AVANT
    # tout import qui le lit, par-dessus core/.env et les drop-ins systemd ; puis les secrets du trousseau (§1.2).
    from jarvis_core.socle.config import config
    from jarvis_core.socle.config import secrets

    config.appliquer()
    secrets.appliquer()
    config.surveiller()
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        print("\nArrêt Core.")


if __name__ == "__main__":
    run()
