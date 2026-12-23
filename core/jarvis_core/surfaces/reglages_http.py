"""Routes HTTP de la page Paramètres (passation du 2/11, §1.1, §1.2 et §1.9), sur 127.0.0.1:8772.

  GET  /config                    schéma + valeurs (config.vue) et état des secrets (présente / absente / refusée…)
  GET  /config/jeton              le jeton de session de l'interface (à l'interface locale seulement)
  POST /config/<section>          {clé: valeur} validé par le schéma → {"valeurs": …} ou {"erreurs": {clé: phrase}} (400)
  POST /secrets/<nom>             {"valeur": "…"} rangé après test quand il est testable ; {"effacer": true} l'efface
  POST /secrets/<nom>/tester      vérifie le secret enregistré auprès de son service (verdict, durée en ms, heure)
  GET  /micros                    les micros de la machine (PipeWire), proposés au réglage « Micro » ; aussi dans /config
  GET  /infos                     « À propos » : nom, version, cerveau, voix, interface, machine, modules
  GET  /usage                     consommation : jetons Claude du jour, caractères ElevenLabs (gardée 5 min)
  GET  /appareils                 la fiche de chaque appareil : capacités, ce que Jarvis peut en faire, réglages (6/11)
  POST /appareils/<id>            {nom?, piece?} → le nom et la pièce d'un appareil appairé (tablette, téléphone)
  GET  /maison/etats, /maison/fiche/<id>, /maison/photo/<clé>.png   le cockpit Maison sur le bureau (mêmes données que la tablette)
  POST /maison/commande           {entite, action, valeur?, service?, donnees?} → une commande de ce cockpit (tablette_maison.commande)
  GET  /modules                   les modules du registre par destination : outils, niveau, essentiel, actif (3/11)
  POST /modules/<module>          {"actif": true|false} → coupe ou rallume le module ; un essentiel est refusé (400)
  POST /usage/credit/remise       {} → le compteur du crédit API repart de zéro (le restant ne change pas)
  POST /playground                {modele, message, systeme?, effort?, max_tokens?, cache?, conseiller?} → une requête à la clé d'API
  POST /diagnostic                {} ou {"domaine": "cerveau"|"voix"|"ecoute"} → les contrôles de chacun (desktop/diagnostic.py)
  POST /modules/tester            {} → besoins et sondes de santé de TOUS les modules (socle/registre/modules_sante.py)
  POST /modules/<module>/tester   {} → besoins et sondes de ce module
  POST /modules/<module>/decouvrir {} → ce que le réseau local annonce pour ses réglages (proposé, jamais écrit)
  GET  /connexions                chaque connexion (socle/registre/connexions.py) ; POST /connexions/<id>/tester la sonde
  GET  /experts, /experts/<id>, /experts/<id>/avatar.png, /equipes, /automatisations, /foyer, /mcp   (lecture,
                                  `reglages_lecture.py`) ; POST /experts/<id> {"actif": …} → `[experts]` de jarvis.toml
  GET  /personas, /personas/<clé>  les personas, voix de Jarvis (`reglages_personas.py`) ; POST /personas/<clé>
                                  {"actif": …} → `[personas]` de jarvis.toml
  POST /automatisations[/<id>[/lancer|/supprimer]], POST /personas/<clé>/lancer, POST /experts/<id>/lancer,
  GET  /automatisations/apercu, /evenements/connus   créer, modifier, lancer (`reglages_automatisations.py`, 17/11)
  GET  /connaissances[/<base>/documents|/chercher], POST /connaissances/bases|/<base>/ajouter|/<base>/reindexer
                                  les bases de connaissances (`reglages_connaissances.py`, 17/11)
  GET  /greffons[/<nom>], POST /greffons/<nom>[/installer|/connecter|/tester|/desinstaller]
                                  les greffons, compétences et MCP choisis (`reglages_greffons.py`, 21/12)

Pourquoi pas sur le relais 8767 (`uiproxy.py`) : son serveur est celui du WebSocket, dont l'analyseur HTTP refuse tout
corps de requête (« unsupported request body ») ; un POST ne peut pas y passer. Les routes ont donc leur petit
serveur, à côté, lancé par le pont de l'interface (`bridge.py`), dans un fil.

Qui peut appeler (§1.9) — l'interface locale, rien d'autre :
  - connexion depuis 127.0.0.1 seulement (le serveur n'écoute que là) ;
  - en-tête `Host` = 127.0.0.1:<port> ou localhost:<port> : une page qui ferait pointer son domaine sur 127.0.0.1
    (« DNS rebinding ») est refusée ;
  - `Origin` étranger refusé : seule l'interface (http://127.0.0.1:8768, http://localhost:8768) ;
  - `Sec-Fetch-Site: cross-site` refusé (une page d'un autre site, même par un lien ou un formulaire) ;
  - une MODIFICATION exige en plus le jeton de session `X-Jarvis-Jeton`. Il n'existait pas de jeton d'interface : le
    plus simple sûr est un jeton aléatoire tiré à chaque démarrage du Core, que la page lit sur GET /config/jeton.
    Le navigateur ne laisse lire cette réponse qu'à l'origine de l'interface (CORS), et l'en-tête personnalisé
    oblige toute autre page à une pré-vérification que le serveur refuse. Un programme local du même utilisateur
    peut le lire, mais il peut déjà lire jarvis.toml : la frontière est le navigateur.
  - une requête RELAYÉE d'un appareil appairé (tablette, téléphone : `tablette.py` la marque de l'en-tête
    `X-Jarvis-Tablette`) n'est qu'une LECTURE de la liste blanche `LECTURES_APPAREIL` : jamais une écriture, jamais le
    jeton de session (17/11 : avant, le relais présentait l'origine du PC, et un appareil pouvait lire le jeton, écrire
    la configuration et les secrets, couper un module, utiliser le playground).
Jamais une valeur de secret dans une réponse ni dans le journal ; ni URL ni corps de requête ne sont journalisés.
"""
from __future__ import annotations

import hmac
import json
import logging
import os
import re
import secrets as _hasard
import socketserver
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

from .uiproxy import UI_ORIGINS     # l'interface servie par overlay.py, seule origine admise

logger = logging.getLogger("jarvis.reglages")
CORPS_MAX = 64 * 1024
_SECTION = re.compile(r"^/config/([a-z_]{1,32})$")
_SECRET = re.compile(r"^/secrets/([A-Z][A-Z0-9_]{1,63})(/tester)?$")
_MODULE = re.compile(r"^/modules/([a-z0-9_]{1,40})$")
_MODULE_ACTION = re.compile(r"^/modules/([a-z0-9_]{1,40})/(tester|decouvrir)$")
_CONNEXION_TESTER = re.compile(r"^/connexions/([a-z0-9_]{1,40})/tester$")
_APPAREIL = re.compile(r"^/appareils/([a-z0-9_-]{1,40})$")
_MAISON_FICHE = re.compile(r"^/maison/fiche/([A-Za-z0-9_-]{1,80})$")
_MAISON_PHOTO = re.compile(r"^/maison/photo/([a-z0-9_]{1,40})\.png$")

# Ce qu'un appareil appairé lit par le relais de la tablette (l'interface sur l'appareil : fenêtre Paramètres en
# lecture). Ni /config/jeton, ni /micros, ni le cockpit Maison (l'appareil a ses propres routes /maison).
ENTETE_APPAREIL = "X-Jarvis-Tablette"
LECTURES_APPAREIL = frozenset({"/config", "/infos", "/usage", "/appareils", "/modules", "/connexions", "/experts", "/personas",
                               "/equipes", "/mcp", "/automatisations", "/foyer", "/jarvis/avatar.png", "/greffons"})
_EXPERT_LECTURE = re.compile(r"/experts/[a-z0-9][a-z0-9-]{0,39}(?:/avatar\.png)?")
_PERSONA_LECTURE = re.compile(r"/personas/[a-z0-9][a-z0-9-]{0,39}(?:/avatar\.png)?")


def lecture_appareil(chemin: str) -> bool:
    """Le chemin est-il une lecture permise à un appareil appairé (GET seulement) ?"""
    return chemin in LECTURES_APPAREIL or any(m.fullmatch(chemin) for m in (_EXPERT_LECTURE, _PERSONA_LECTURE))
_ETAT: dict[str, Any] = {"jeton": "", "serveur": None, "port": 0}


def port() -> int:
    return int(os.environ.get("JARVIS_REGLAGES_PORT", "8772"))


def jeton() -> str:
    if not _ETAT["jeton"]:
        _ETAT["jeton"] = _hasard.token_urlsafe(32)
    return _ETAT["jeton"]


def _masquer() -> bool:
    try:
        from jarvis_core.socle.securite.privacy import confidential

        return confidential()
    except Exception:  # noqa: BLE001
        return False


_USAGE: dict[str, Any] = {"quand": -1e9, "donnees": None}


def _usage() -> dict[str, Any]:
    """La consommation (carte du tableau de bord, 4/11) : jetons Claude du jour sur le budget, caractères ElevenLabs sur
    la limite et date de remise à zéro. Gardée 5 min (ElevenLabs est interrogé) ; jamais de clé dans la réponse."""
    import time

    if time.monotonic() - _USAGE["quand"] < 300 and _USAGE["donnees"] is not None:
        return _USAGE["donnees"]
    sortie: dict[str, Any] = {"claude": None, "credit_api": None, "elevenlabs": None}
    try:
        from .uifeed import _claude, credit_api

        sortie["claude"] = _claude()
        sortie["credit_api"] = credit_api()
    except Exception:  # noqa: BLE001 — une source muette : « — » dans la carte, jamais un faux zéro
        logger.debug("usage : Claude", exc_info=True)
    try:
        from ..usage import fetch_elevenlabs_subscription

        e = fetch_elevenlabs_subscription()
        sortie["elevenlabs"] = {k: e.get(k) for k in ("ok", "configured", "tier", "character_count", "character_limit",
                                                       "next_character_count_reset_unix", "status")}
    except Exception:  # noqa: BLE001
        logger.debug("usage : ElevenLabs", exc_info=True)
    _USAGE.update(quand=time.monotonic(), donnees=sortie)
    return sortie


def _cmd(*argv: str) -> str:
    import subprocess

    try:
        return subprocess.run(argv, capture_output=True, text=True, timeout=3).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return ""


_DEMARRE = __import__("time").time()


def _infos() -> dict[str, Any]:
    """« À propos » de Jarvis (Paramètres › Infos, 4/11) : son nom, sa version, son cerveau, sa voix, son interface, la
    machine et le système, ses modules ; lu à l'instant, sans réseau. Ni adresse ni secret."""
    import json as _json
    import platform
    import time
    from pathlib import Path

    from jarvis_core.socle.config import config

    depot = Path(__file__).resolve().parents[3]
    tirages = sorted(p.name for p in (depot / "docs/diagrammes/tirages").glob("[0-9][0-9]-*") if p.is_dir())
    rev = _cmd("git", "-C", str(depot), "log", "-1", "--format=%h|%cd", "--date=format:%d/%m/%Y %H:%M").split("|")
    try:
        paquet = _json.loads((depot / "omarchy/interface/package.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        paquet = {}
    try:
        import claude_agent_sdk

        sdk = getattr(claude_agent_sdk, "__version__", "")
    except Exception:  # noqa: BLE001
        sdk = ""
    hypr = _cmd("hyprctl", "version", "-j")
    try:
        hypr = _json.loads(hypr).get("version", "") if hypr else ""
    except ValueError:
        hypr = ""
    try:
        machine = Path("/sys/class/dmi/id/product_name").read_text().strip()
    except OSError:
        machine = ""
    try:
        from jarvis_core.socle.registre import modules

        mods = modules.modules()
        n_outils = sum(len(m.outils) for m in mods)
    except Exception:  # noqa: BLE001
        mods, n_outils = (), 0
    try:
        from ..modules.satellites.registre import routage

        reg = routage.registre()
        satellites = [d["device_id"] for d in reg.list_devices()] if reg is not None else []
    except Exception:  # noqa: BLE001
        satellites = []

    def reglage(cle: str) -> str:
        try:
            return str(config.get(cle) or "")
        except Exception:  # noqa: BLE001
            return ""
    return {
        "nom": "J.A.R.V.I.S.", "edition": "Mark 1",
        "revision": rev[0] if rev and rev[0] else "", "date": rev[1] if len(rev) > 1 else "",
        "branche": _cmd("git", "-C", str(depot), "branch", "--show-current"),
        "etape": tirages[-1] if tirages else "",
        "depuis_s": round(time.time() - _DEMARRE),
        "cerveau": reglage("cerveau.modele"), "sdk": sdk,
        "voix": reglage("voix.modele_elevenlabs"),
        "interface": paquet.get("version", ""), "next": (paquet.get("dependencies") or {}).get("next", ""),
        "machine": machine, "omarchy": _cmd("omarchy-version"), "hyprland": hypr, "noyau": platform.release(),
        "python": platform.python_version(),
        "modules": len(mods), "outils": n_outils, "satellites": len(satellites),
    }


class _Gestion(BaseHTTPRequestHandler):
    server_version = "jarvis-reglages"
    sys_version = ""

    def log_message(self, *args: Any) -> None:     # jamais l'URL ni le corps dans un journal
        pass

    # ── réponses ──
    def _envoyer(self, code: int, corps: dict[str, Any] | None = None) -> None:
        brut = json.dumps(corps or {}, ensure_ascii=False).encode()
        self.send_response(code)
        origine = self.headers.get("Origin")
        self.send_header("Access-Control-Allow-Origin", origine if origine in UI_ORIGINS else UI_ORIGINS[0])
        self.send_header("Vary", "Origin")
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(brut)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        if self.command == "OPTIONS":
            self.send_header("Access-Control-Allow-Methods", "GET, POST")
            self.send_header("Access-Control-Allow-Headers", "Content-Type, X-Jarvis-Jeton")
            self.send_header("Access-Control-Max-Age", "600")
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(brut)

    def _envoyer_png(self, brut: bytes) -> None:
        self.send_response(200)
        self.send_header("Content-Type", "image/png")
        self.send_header("Content-Length", str(len(brut)))
        self.send_header("Cache-Control", "max-age=86400")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(brut)

    def _refus(self, code: int, raison: str) -> None:
        logger.warning("paramètres : %s %s refusé (%s)", self.command, self.path.split("?")[0][:40], raison)
        self._envoyer(code, {"erreur": raison})

    def _controle(self, *, ecriture: bool) -> str:
        """« » si l'appel vient de l'interface locale ; sinon la raison du refus."""
        if self.client_address[0] not in ("127.0.0.1", "::1", "::ffff:127.0.0.1"):
            return "hors de la machine"
        p = self.server.server_address[1]
        if self.headers.get("Host", "") not in (f"127.0.0.1:{p}", f"localhost:{p}"):
            return "hôte inattendu"
        origine = self.headers.get("Origin")
        if origine is not None and origine not in UI_ORIGINS:
            return "origine étrangère"
        if self.headers.get("Sec-Fetch-Site", "").lower() == "cross-site":
            return "requête inter-sites"
        if self._relaye():
            if ecriture:
                return "relayé depuis un appareil : lecture seule"
            if not lecture_appareil(self.path.split("?")[0]):
                return "relayé depuis un appareil : hors de la liste de lecture"
        if ecriture:
            if not hmac.compare_digest(self.headers.get("X-Jarvis-Jeton", "").encode(), jeton().encode()):
                return "jeton de session absent ou faux"
            if not self.headers.get("Content-Type", "").lower().startswith("application/json"):
                return "JSON attendu"
        return ""

    def _relaye(self) -> bool:
        """Relayé par le serveur des appareils (tablette.py), et non tapé sur le PC."""
        return self.headers.get(ENTETE_APPAREIL) is not None

    def _corps(self, maximum: int = 0) -> Any:
        try:
            n = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            return None
        if n <= 0 or n > (maximum or CORPS_MAX):
            return None
        try:
            return json.loads(self.rfile.read(n).decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            return None

    # ── méthodes ──
    def do_OPTIONS(self) -> None:  # noqa: N802 — pré-vérification CORS de l'interface
        raison = self._controle(ecriture=False)
        if raison:
            return self._refus(403, raison)
        self.send_response(204)
        self.send_header("Access-Control-Allow-Origin", self.headers.get("Origin") or UI_ORIGINS[0])
        self.send_header("Access-Control-Allow-Methods", "GET, POST")
        self.send_header("Access-Control-Allow-Headers", "Content-Type, X-Jarvis-Jeton")
        self.send_header("Access-Control-Max-Age", "600")
        self.send_header("Vary", "Origin")
        self.send_header("Content-Length", "0")
        self.end_headers()

    def do_GET(self) -> None:  # noqa: N802
        raison = self._controle(ecriture=False)
        if raison:
            return self._refus(403, raison)
        chemin = self.path.split("?")[0]
        try:
            if chemin == "/config":
                from jarvis_core.socle.config import config
                from jarvis_core.socle.config import secrets

                return self._envoyer(200, _avec_propositions({**config.vue(masquer_prive=_masquer()),
                                                               "secrets": secrets.etats()}))
            if chemin == "/micros":
                return self._envoyer(200, {"micros": micros()})
            if chemin == "/config/jeton":
                return self._envoyer(200, {"jeton": jeton()})
            if chemin == "/modules":
                from jarvis_core.socle.registre import modules

                return self._envoyer(200, {"destinations": _avec_sante(modules.etat_modules())})
            if chemin == "/connexions":
                from jarvis_core.socle.registre import connexions

                return self._envoyer(200, {"connexions": connexions.etat_connexions()})
            from . import reglages_automatisations, reglages_connaissances, reglages_greffons, reglages_lecture

            if (lu := reglages_automatisations.lire(chemin, self.path)) is not None:
                return self._envoyer(*lu)
            if (lu := reglages_greffons.lire(chemin)) is not None:
                return self._envoyer(*lu)
            if (lu := reglages_connaissances.lire(chemin, self.path)) is not None:
                return self._envoyer(*lu)
            if (lu := reglages_lecture.lire(chemin, masquer=_masquer())) is not None:
                return self._envoyer(*lu)
            if (image := reglages_lecture.avatar_de(chemin)) is not False:
                return self._envoyer_png(image) if image else self._envoyer(404, {"erreur": "avatar absent"})
            if chemin == "/jarvis/avatar.png":                # l'avatar de Jarvis (core/data/jarvis/avatar.png)
                from ..modules.famille.personas.personas_fiches import DOSSIER

                p = DOSSIER.parent / "jarvis" / "avatar.png"
                return self._envoyer_png(p.read_bytes()) if p.is_file() else self._envoyer(404, {"erreur": "avatar absent"})
            from . import reglages_personas

            if (image := reglages_personas.avatar_de(chemin)) is not False:
                return self._envoyer_png(image) if image else self._envoyer(404, {"erreur": "avatar absent"})
            if chemin == "/maison/etats":
                import asyncio

                from ..modules.satellites.android import tablette_maison

                return self._envoyer(200, asyncio.run(tablette_maison.etats()))
            if m := _MAISON_FICHE.match(chemin):
                from ..modules.maison.appareils import bibliotheque

                f = bibliotheque.detail(m.group(1))
                return self._envoyer(200, f) if f else self._envoyer(404, {"erreur": "fiche inconnue"})
            if m := _MAISON_PHOTO.match(chemin):
                from ..modules.satellites.android import tablette

                p = tablette.DOSSIER / "appareils" / f"{m.group(1)}.png"
                return self._envoyer_png(p.read_bytes()) if p.is_file() else self._envoyer(404, {"erreur": "photo inconnue"})
            if chemin == "/appareils":
                from ..modules.satellites.registre import fiches_appareils

                return self._envoyer(200, fiches_appareils.vue())
            if chemin == "/usage":
                return self._envoyer(200, _usage())
            if chemin == "/infos":
                return self._envoyer(200, _infos())
        except Exception:  # noqa: BLE001
            logger.exception("paramètres : lecture")
            return self._envoyer(500, {"erreur": "lecture impossible"})
        return self._envoyer(404, {"erreur": "inconnu"})

    def do_POST(self) -> None:  # noqa: N802
        raison = self._controle(ecriture=True)
        if raison:
            return self._refus(403, raison)
        chemin = self.path.split("?")[0]
        from . import reglages_connaissances

        corps = self._corps(reglages_connaissances.corps_max(chemin))   # un fichier déposé dans Connaissances
        if not isinstance(corps, dict):
            return self._envoyer(400, {"erreur": "objet JSON attendu"})
        try:
            if chemin == "/usage/credit/remise":
                from ..usage import remettre_credit_api

                _USAGE.update(quand=-1e9, donnees=None)
                return self._envoyer(200, {"credit_api": remettre_credit_api()})
            if chemin == "/maison/commande":
                import asyncio

                from ..modules.satellites.android import tablette_maison

                donnees = corps.get("donnees") if isinstance(corps.get("donnees"), dict) else None
                res = asyncio.run(tablette_maison.commande(str(corps.get("entite") or ""), str(corps.get("action") or ""),
                                                           corps.get("valeur"), str(corps.get("service") or ""), donnees))
                return self._envoyer(200 if res.get("ok") else 400, res)
            if m := _APPAREIL.match(chemin):
                from ..modules.satellites.android import tablette

                nom, piece = corps.get("nom"), corps.get("piece")
                if not all(v is None or isinstance(v, str) for v in (nom, piece)) or (nom is None and piece is None):
                    return self._envoyer(400, {"erreur": "nom ou pièce attendus"})
                refus = tablette.regler_appareil(m.group(1), nom=nom, piece=piece)
                return self._envoyer(400, {"erreur": refus}) if refus else self._envoyer(200, {"ok": True})
            if chemin == "/playground":
                from ..desktop import playground

                return self._envoyer(*playground.executer(corps))
            if chemin == "/diagnostic":
                from ..desktop import diagnostic

                domaine = corps.get("domaine") or ""
                if domaine and domaine not in {d[0] for d in diagnostic.DOMAINES}:
                    return self._envoyer(400, {"erreur": "domaine inconnu"})
                return self._envoyer(200, diagnostic.diagnostiquer(str(domaine)))
            if chemin == "/modules/tester":
                import asyncio

                from jarvis_core.socle.registre import modules
                from jarvis_core.socle.registre import modules_sante

                asyncio.run(modules_sante.tester_tout())
                return self._envoyer(200, {"destinations": _avec_sante(modules.etat_modules())})
            if m := _MODULE_ACTION.match(chemin):
                import asyncio

                from jarvis_core.socle.registre import modules
                from jarvis_core.socle.registre import modules_sante

                if modules.module(m.group(1)) is None:
                    return self._envoyer(404, {"erreur": "module inconnu"})
                if m.group(2) == "tester":
                    return self._envoyer(200, {"sante": asyncio.run(modules_sante.tester(m.group(1)))})
                return self._envoyer(200, asyncio.run(modules_sante.decouvrir(m.group(1))))
            if m := _SECTION.match(chemin):
                from jarvis_core.socle.config import config

                vals, erreurs = config.set(m.group(1), corps, source="interface")
                if erreurs:
                    return self._envoyer(400, {"erreurs": erreurs})
                from jarvis_core.socle.registre import modules_sante

                for id_ in vals:
                    modules_sante.oublier(reglage=id_)
                sec = m.group(1)
                return self._envoyer(200, {"valeurs": {i.split(".", 1)[1]: v for i, v in vals.items()},
                                           "a_redemarrer": [r.cle for r in config.reglages(sec) if config.a_redemarrer(r.id)]})
            if m := _CONNEXION_TESTER.match(chemin):
                import asyncio

                from jarvis_core.socle.registre import connexions

                if connexions.connexion(m.group(1)) is None:
                    return self._envoyer(404, {"erreur": "connexion inconnue"})
                return self._envoyer(200, {"sante": asyncio.run(connexions.tester(m.group(1)))})
            from . import reglages_automatisations, reglages_greffons, reglages_lecture, reglages_personas

            if (fait := reglages_automatisations.ecrire(chemin, corps)) is not None:   # créer, modifier, lancer…
                return self._envoyer(*fait)
            if (fait := reglages_greffons.ecrire(chemin, corps)) is not None:          # installer, allumer…
                return self._envoyer(*fait)
            if (fait := reglages_connaissances.ecrire(chemin, corps)) is not None:     # bases, ajouter, réindexer
                return self._envoyer(*fait)
            if (eid := reglages_lecture.experts_ecriture(chemin)) is not None:
                return self._envoyer(*reglages_lecture.basculer_expert(eid, corps.get("actif")))
            if (cle := reglages_personas.chemin_persona(chemin)) is not None:
                return self._envoyer(*reglages_personas.basculer_persona(cle, corps.get("actif")))
            if m := _MODULE.match(chemin):
                from jarvis_core.socle.registre import modules

                if modules.module(m.group(1)) is None:
                    return self._envoyer(404, {"erreur": "module inconnu"})
                actif = corps.get("actif")
                if not isinstance(actif, bool):
                    return self._envoyer(400, {"erreur": "actif attendu (true ou false)"})
                fait, phrase = modules.basculer(m.group(1), actif, source="interface")
                if not fait:
                    return self._envoyer(400, {"erreur": phrase})
                return self._envoyer(200, {"message": phrase, "destinations": modules.etat_modules()})
            if m := _SECRET.match(chemin):
                from jarvis_core.socle.config import secrets

                nom = m.group(1)
                if nom not in secrets.NOMS:
                    return self._envoyer(404, {"erreur": "secret inconnu"})
                from jarvis_core.socle.registre import modules_sante

                modules_sante.oublier(secret=nom)
                if m.group(2):
                    verdict = secrets.tester(nom)
                    mesure = secrets._MESURES.get(nom) or {}            # noqa: SLF001 — durée et heure du test
                    return self._envoyer(200, {"verdict": verdict, "etat": secrets.etat(nom), "ms": mesure.get("ms"),
                                               "quand": mesure.get("quand")})
                if corps.get("effacer") is True:
                    return self._envoyer(200, secrets.effacer(nom))
                valeur = corps.get("valeur")
                if not isinstance(valeur, str):
                    return self._envoyer(400, {"erreur": "valeur attendue"})
                res = secrets.enregistrer(nom, valeur)
                return self._envoyer(200 if res["ok"] else 400, res)
        except Exception:  # noqa: BLE001
            logger.exception("paramètres : écriture")
            return self._envoyer(500, {"erreur": "écriture impossible"})
        return self._envoyer(404, {"erreur": "inconnu"})


def micros() -> list[dict[str, Any]]:
    """Les sources d'enregistrement de PipeWire (jamais les « Monitor of … » des sorties) : leur description est le nom
    que sounddevice ouvre (réglage `ecoute.micro`). Lu par pactl et non par PortAudio : le micro de Jarvis est ouvert
    dans un autre fil, et PortAudio n'aime pas qu'on relise ses périphériques à côté. → [{nom, defaut}]."""
    import subprocess

    try:
        sources = json.loads(subprocess.run(["pactl", "-f", "json", "list", "sources"], capture_output=True, text=True,
                                            timeout=3).stdout or "[]")
        defaut = subprocess.run(["pactl", "get-default-source"], capture_output=True, text=True, timeout=3).stdout.strip()
    except (OSError, ValueError, subprocess.SubprocessError):
        return []
    sortie = []
    for src in sources:
        props = src.get("properties") or {}
        if src.get("monitor_source") or props.get("device.class") == "monitor" or not src.get("description"):
            continue
        sortie.append({"nom": src["description"], "defaut": src.get("name") == defaut})
    return sortie


# Réglages texte dont le Core connaît les valeurs possibles : l'interface les propose dans un menu (on peut toujours
# laisser vide = le défaut).
_PROPOSITIONS = {("ecoute", "micro"): lambda: [m["nom"] for m in micros()]}


def _avec_propositions(vue: dict[str, Any]) -> dict[str, Any]:
    for sec in vue.get("sections", []):
        for r in sec.get("reglages", []):
            source = _PROPOSITIONS.get((sec.get("id"), r.get("cle")))
            if source is not None and not r.get("masque"):
                try:
                    r["propositions"] = source()
                except Exception:  # noqa: BLE001 — une liste en moins, jamais une page en moins
                    logger.debug("propositions", exc_info=True)
    return vue


def _avec_sante(destinations: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Chaque module avec ses besoins et son dernier test de santé (rien n'est sondé ici)."""
    from jarvis_core.socle.registre import modules
    from jarvis_core.socle.registre import modules_sante

    for d in destinations:
        for m in d["modules"]:
            mod = modules.module(m["module"])
            m["sante"] = modules_sante.etat(m["module"])
            m["decouverte"] = bool(mod and mod.decouverte)
    return destinations


class _Serveur(ThreadingHTTPServer):
    """Sans `socket.getfqdn` (recherche DNS inverse qui peut attendre son délai), comme salon_ingest._Server."""

    def server_bind(self) -> None:
        socketserver.TCPServer.server_bind(self)
        self.server_name, self.server_port = str(self.server_address[0]), self.server_address[1]


def demarrer(port_: int | None = None) -> ThreadingHTTPServer:
    """Le serveur, sur 127.0.0.1, dans un fil de fond. `port_=0` : un port libre (tests)."""
    srv = _Serveur(("127.0.0.1", port() if port_ is None else port_), _Gestion)
    srv.daemon_threads = True
    threading.Thread(target=srv.serve_forever, name="jarvis-reglages", daemon=True).start()
    _ETAT.update(serveur=srv, port=srv.server_address[1])
    jeton()
    logger.info("paramètres · http://127.0.0.1:%d/config", srv.server_address[1])
    return srv
