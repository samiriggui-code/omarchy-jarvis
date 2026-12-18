"""La carte des ports de Jarvis (chantier « Jarvis structuré », étape 11) : qui écoute où, et qui s'y connecte.

Lue par `jarvis etat` (quels ports sont ouverts, sans rien sonder : la table du noyau, /proc/net/tcp) et recopiée en
clair dans docs/ETAT.md. Ce fichier ne démarre rien et n'importe aucune surface. Chaque port garde son réglage à
l'endroit où il est lu (la variable ci-dessous) ; le défaut écrit ici est vérifié contre ce code par les tests
(tests/surfaces/test_ports.py), il n'en est pas une seconde source.

Pas de fusion en un seul serveur à cette étape : chaque port a des clients hors du Core (l'interface et son origine
8768, la tablette, le Pi du salon, les sessions Claude qui ont 8771 dans leur configuration). La proposition de fusion
est dans docs/ETAT.md, à valider par samir.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

LOCAL = "127.0.0.1"
RESEAU = "réseau local"


@dataclass(frozen=True)
class Port:
    numero: int  # le défaut
    variable: str  # le réglage qui le change (lu par le code qui ouvre le port)
    nom: str
    service: str  # l'unité systemd (omarchy/systemd) dont le processus l'ouvre
    ecoute: str  # LOCAL ou RESEAU
    serveur: str  # la bibliothèque du serveur
    code: str  # le fichier qui l'ouvre, depuis core/ ou omarchy/
    clients: tuple[str, ...]

    def effectif(self, environ: dict[str, str] | None = None) -> int:
        """Le port en vigueur : la variable si elle est posée (jarvis.toml l'y met au démarrage), sinon le défaut."""
        env = os.environ if environ is None else environ
        brut = (env.get(self.variable) or "").strip()
        return int(brut) if brut.isdigit() else self.numero


# Les ports ouverts sur le ProDesk par les services de Jarvis.
PORTS: tuple[Port, ...] = (
    Port(
        8766,
        "JARVIS_SALON_INGEST_PORT",
        "Arrivée des satellites (voix du Pi, passerelle, évènements)",
        "jarvis-core",
        LOCAL,
        "http.server",
        "core/jarvis_core/modules/satellites/satellite_salon/salon_ingest.py",
        ("Pi du salon (par nginx)", "téléphone", "jarvis-mdns (annonce)"),
    ),
    Port(
        8767,
        "JARVIS_UI_WS_PORT",
        "Pont de l'interface (WebSocket) et son relais HTTP",
        "jarvis-core",
        LOCAL,
        "websockets",
        "core/jarvis_core/surfaces/bridge.py",
        ("interface HUD (origine 8768)", "tablette (relais /relais)", "jarvis-ui"),
    ),
    Port(
        8768,
        "JARVIS_UI_PORT",
        "Interface HUD compilée (pages statiques)",
        "jarvis-interface",
        LOCAL,
        "http.server",
        "omarchy/interface/overlay.py",
        ("la fenêtre WebKit de la surcouche",),
    ),
    Port(
        8769,
        "JARVIS_ARTIFACTS_PORT",
        "Artefacts (pages HTML générées)",
        "jarvis-artifacts",
        LOCAL,
        "http.server",
        "core/jarvis_core/artifacts/server.py",
        ("navigateur", "commande jarvis artifact", "outil artifact"),
    ),
    Port(
        8771,
        "JARVIS_MCP_PORT",
        "Serveur MCP de Jarvis (jeton)",
        "jarvis-core",
        LOCAL,
        "uvicorn (MCP en HTTP)",
        "core/jarvis_core/surfaces/mcp_acces.py",
        ("sessions Claude Code (claude mcp add)", "cerveaux en ligne de commande"),
    ),
    Port(
        8772,
        "JARVIS_REGLAGES_PORT",
        "Paramètres et cockpit Maison (jeton de session)",
        "jarvis-core",
        LOCAL,
        "http.server (fil du pont)",
        "core/jarvis_core/surfaces/reglages_http.py",
        ("interface : Paramètres, cockpit Maison", "tablette (relais)"),
    ),
    Port(
        8774,
        "JARVIS_TABLETTE_PORT",
        "Tablette murale (HTTPS, appareils appairés)",
        "jarvis-core",
        RESEAU,
        "aiohttp (TLS)",
        "core/jarvis_core/modules/satellites/android/tablette.py",
        ("tablette murale",),
    ),
    Port(
        8775,
        "JARVIS_TABLETTE_PORT_HA",
        "Tunnel TLS vers Home Assistant pour la tablette (0 = coupé)",
        "jarvis-core",
        RESEAU,
        "aiohttp (TLS)",
        "core/jarvis_core/modules/satellites/android/tablette.py",
        ("tablette murale",),
    ),
    Port(
        9444,
        "JARVIS_WHATSAPP_PORT",
        "Débogage de la fenêtre WhatsApp Web (CDP)",
        "jarvis-whatsapp",
        LOCAL,
        "Chromium",
        "omarchy/bin/jarvis-whatsapp",
        ("outil whatsapp", "accords WhatsApp (wa_approvals)"),
    ),
)

# Les prises Unix (pas de port) : $XDG_RUNTIME_DIR/jarvis/…
PRISES: tuple[tuple[str, str, str], ...] = (
    ("orb.sock", "pont de l'orbe (barre, commandes jarvis-*, rappels)", "core/jarvis_core/surfaces/bridge.py"),
    ("voix-pipecat.sock", "voix Pipecat ↔ Core (JARVIS_VOIX=pipecat)", "core/jarvis_core/boucle/pipecat/protocole.py"),
    ("voix-pipecat-commandes.sock", "commandes vers la voix Pipecat", "core/jarvis_core/boucle/pipecat/protocole.py"),
    ("mission-mpv.sock", "lecteur des missions", "core/jarvis_core/brain/mission_launch.py"),
)

# Hors du ProDesk ou hors de Jarvis : réservés, jamais ouverts par les services de ce dépôt.
AILLEURS: tuple[tuple[int, str], ...] = (
    (8765, "ancien WebSocket de l'Orchestrator : archivé (core/archives/ancien-monde), plus ouvert"),
    (8767, "sur le Pi du salon : jarvis-ear (voix), même numéro que le pont mais sur l'autre machine"),
    (8768, "sur le Pi du salon : caméra (jarvis-cam)"),
    (8770, "sur le Pi du salon : page d'état du satellite"),
    (8123, "Home Assistant (Docker), pas un service de Jarvis"),
    (8787, "AUTARK (projet à part), 8788 et 8789 de même"),
)


def par_numero() -> dict[int, Port]:
    return {p.numero: p for p in PORTS}


def _ports_en_ecoute(texte: str) -> set[int]:
    """Les ports en LISTEN d'une table /proc/net/tcp ou tcp6 (colonne local_address « ADRESSE:PORT » en hexadécimal)."""
    ports: set[int] = set()
    for ligne in texte.splitlines()[1:]:
        champs = ligne.split()
        if len(champs) > 3 and champs[3] == "0A":  # 0A : TCP_LISTEN
            _, _, port_hex = champs[1].rpartition(":")
            try:
                ports.add(int(port_hex, 16))
            except ValueError:
                continue
    return ports


def en_ecoute(tables: tuple[Path, ...] = (Path("/proc/net/tcp"), Path("/proc/net/tcp6"))) -> set[int] | None:
    """Les ports TCP en écoute sur la machine, lus dans la table du noyau : rien n'est sondé ni ouvert. None si la
    table est illisible (autre système)."""
    trouves: set[int] = set()
    lu = False
    for t in tables:
        try:
            trouves |= _ports_en_ecoute(t.read_text(encoding="ascii", errors="replace"))
            lu = True
        except OSError:
            continue
    return trouves if lu else None
