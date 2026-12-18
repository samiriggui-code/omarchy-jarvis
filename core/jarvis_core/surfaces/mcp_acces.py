"""Le serveur MCP de Jarvis en HTTP local : pour les autres sessions Claude, et pour les cerveaux en ligne de commande.

Deux profils, chacun derrière son jeton (Bearer, exigé à CHAQUE requête, sinon 401), même adresse
`http://127.0.0.1:8771/mcp` (`JARVIS_MCP_PORT`), jamais sur Internet (« MCP jamais public ») :

  sessions (14/10, CDC §5.2 « Sessions Claude », §5.5) — une session Claude Code du propriétaire interroge Jarvis :
      `claude mcp add --transport http jarvis http://127.0.0.1:8771/mcp --header "Authorization: Bearer …"`.
      Jeton `JARVIS_MCP_TOKEN` (24 caractères au moins), sans lui ce profil n'existe pas. Outils = ceux d'une mission
      (`missions.outils_mission()`) : lecture seule, sans ce qui prend la scène. Chaque appel est noté dans les
      évènements et compte comme un geste DISTANT : une action critique reste refusée jusqu'à la prochaine phrase
      dite sur place.

  cerveau (17/10, CDC §5.1, comme Omarchy) — le cerveau de Jarvis quand c'est un agent en ligne de commande (Codex,
      opencode…) au lieu de Claude par l'Agent SDK. Jeton créé par le Core à son démarrage, gardé dans SON environnement
      (`JARVIS_MCP_JETON_CERVEAU`) : seuls les agents qu'il lance lui-même en héritent. Outils = lecture ET action du
      registre (`modules.py`), JAMAIS un outil critique (porte, alimentation, production, root, identités : voix et
      visage, donc Claude sur place). Les garde-fous du code des outils (enfant, dialogue IA, accord vocal) jouent comme
      d'habitude ; l'appel n'est pas « distant » : il répond à une phrase dite dans la pièce. Le serveur ne démarre
      qu'au premier tour d'un tel cerveau (`assurer_cerveau`).

Ce module n'importe ni le SDK de Claude ni uvicorn tant que l'accès n'est pas demandé.
"""
from __future__ import annotations

import asyncio
import contextvars
import hmac
import logging
import os
import secrets
from typing import Any, Callable

logger = logging.getLogger("jarvis.mcp_acces")

PORT = int(os.environ.get("JARVIS_MCP_PORT", "8771"))
HOTE = "127.0.0.1"
VAR_JETON_CERVEAU = "JARVIS_MCP_JETON_CERVEAU"
SESSIONS, CERVEAU = "sessions", "cerveau"

_profil: contextvars.ContextVar[str] = contextvars.ContextVar("jarvis_mcp_profil", default=SESSIONS)
_TACHE: asyncio.Task | None = None
_PRET: asyncio.Event | None = None
_SERVEUR: Any = None                      # le serveur uvicorn en cours (arrêt propre : should_exit)

# Posés par le moteur en ligne de commande pendant SON tour : l'interface voit les outils comme avec Claude.
RAPPELS: dict[str, Callable[..., None] | None] = {"on_tool": None, "on_tool_result": None}


def jeton() -> str:
    return os.environ.get("JARVIS_MCP_TOKEN", "").strip()


def jeton_cerveau() -> str:
    """Le jeton du profil cerveau : créé une fois par processus, dans l'environnement du Core (hérité par ses agents)."""
    j = os.environ.get(VAR_JETON_CERVEAU, "").strip()
    if len(j) < 24:
        j = secrets.token_urlsafe(32)
        os.environ[VAR_JETON_CERVEAU] = j
    return j


def url() -> str:
    return f"http://{HOTE}:{PORT}/mcp"


def outils(profil: str = SESSIONS) -> dict[str, Any]:
    """{nom: SdkMcpTool} exposés à ce profil."""
    from ..brain.omarchy_tools import TOOLS

    from jarvis_core.socle.registre import modules as M

    # Une seule décision (registre et interrupteurs, `modules.decision`) : cerveau = lecture et action, jamais un
    # critique ; sessions = les outils d'une mission. Un module coupé dans les Paramètres n'expose plus rien.
    ctx = {"canal": CERVEAU if profil == CERVEAU else SESSIONS, "coupes": M.coupes()}
    return {t.name: t for t in TOOLS if M.decision(t.name, contexte=ctx).permis}


def _marquer_distant(nom: str) -> None:
    """Comme la passerelle des satellites : jusqu'à la prochaine phrase dite sur place, aucune action critique."""
    from jarvis_core.socle.securite import critique

    critique.signaler_distant(f"accès MCP {nom}")


_TYPES = {str: "string", int: "integer", float: "number", bool: "boolean", list: "array", dict: "object"}


def schema(s: Any) -> dict[str, Any]:
    """Le schéma d'entrée en JSON Schema : les outils déclarés en raccourci ({"nom": str}) sont convertis comme le fait
    le SDK de Claude pour ses serveurs internes."""
    if isinstance(s, dict) and ("type" in s or "properties" in s):
        return s
    if isinstance(s, dict):
        return {"type": "object", "properties": {k: {"type": _TYPES.get(v, "string")} for k, v in s.items()},
                "required": list(s)}
    return {"type": "object", "properties": {}}


def _rappel(cle: str, *args: Any) -> None:
    fn = RAPPELS.get(cle)
    if fn is None:
        return
    try:
        fn(*args)
    except Exception as exc:  # noqa: BLE001 — un rappel d'interface ne casse jamais un outil
        logger.debug("rappel %s : %s", cle, exc)


def application(jetons: dict[str, str] | str) -> Any:
    """L'application ASGI (Starlette) : serveur MCP en HTTP, derrière la vérification du jeton.
    `jetons` : {jeton: profil} ; une chaîne seule = le profil « sessions » (compatibilité)."""
    from mcp import types as T
    from mcp.server.lowlevel import Server

    if isinstance(jetons, str):
        jetons = {jetons: SESSIONS}
    exposes = {p: outils(p) for p in set(jetons.values())}

    def coupes() -> frozenset[str]:
        """Relu à chaque requête : un module coupé dans les Paramètres disparaît sans redémarrer le serveur."""
        from jarvis_core.socle.registre.modules import outils_coupes

        return outils_coupes()

    async def lister(_ctx: Any, _params: Any) -> Any:
        c = coupes()
        return T.ListToolsResult(tools=[T.Tool(name=n, description=t.description, input_schema=schema(t.input_schema))
                                        for n, t in exposes[_profil.get()].items() if n not in c])

    async def appeler(_ctx: Any, params: Any) -> Any:
        profil = _profil.get()
        nom, args = params.name, dict(params.arguments or {})
        t = exposes[profil].get(nom)
        if t is None:
            return T.CallToolResult(content=[T.TextContent(type="text", text=f"outil non exposé : {nom}")], is_error=True)
        if nom in coupes():
            from jarvis_core.socle.registre.modules import refus_coupe

            return T.CallToolResult(content=[T.TextContent(type="text", text=refus_coupe(nom) or "module coupé dans les "
                                                           "Paramètres")], is_error=True)
        # La garde unique (étape 6B) : une session Claude est une autre IA (origine IA) ; le cerveau en ligne de
        # commande répond au tour en cours (origine fixée à l'entrée du tour).
        from jarvis_core.socle.securite import garde

        v = garde.verdict_appel(nom, args, garde.IA if profil == SESSIONS else None)
        v = garde.limiter(v, nom, garde.IA if profil == SESSIONS else None)  # limite de débit (B2), coupée par défaut
        garde.journaliser(nom, args, v, garde.IA if profil == SESSIONS else None)  # journal chaîné (B10), coupé
        if v.refuse:
            logger.info("accès MCP · %s · %s refusé par la garde", profil, nom)
            return T.CallToolResult(content=[T.TextContent(type="text", text=v.raison)], is_error=True)
        logger.info("accès MCP · %s · %s", profil, nom)
        if profil == SESSIONS:
            _marquer_distant(nom)
            try:
                from ..brain.evenements import publier

                publier("mcp", "appel", f"Une session Claude a utilisé l'outil {nom}.", priorite=1, cle=f"mcp|{nom}")
            except Exception:  # noqa: BLE001
                pass
        else:
            _rappel("on_tool", nom, args)
        try:
            r = await t.handler(args)
        except Exception as exc:  # noqa: BLE001
            texte = f"échec : {type(exc).__name__}"
            if profil == CERVEAU:
                _rappel("on_tool_result", nom, texte)
            return T.CallToolResult(content=[T.TextContent(type="text", text=texte)], is_error=True)
        textes = [str(c.get("text", "")) for c in (r or {}).get("content", []) if c.get("type") == "text"]
        texte = "\n".join(textes) or "(rien)"
        if profil == CERVEAU:
            _rappel("on_tool_result", nom, texte)
        return T.CallToolResult(content=[T.TextContent(type="text", text=texte)], is_error=bool((r or {}).get("is_error")))

    serveur = Server("jarvis", version="1.1.0",
                     instructions="Jarvis, l'assistant vocal de la maison. Mode d'emploi : la compétence « jarvis ».",
                     on_list_tools=lister, on_call_tool=appeler)
    app = serveur.streamable_http_app(stateless_http=True, json_response=True, host=HOTE)
    attendus = {f"Bearer {j}".encode(): p for j, p in jetons.items()}

    async def garde(scope: dict, receive: Any, send: Any) -> None:
        if scope["type"] == "http":
            recu = dict(scope.get("headers") or []).get(b"authorization", b"")
            profil = next((p for a, p in attendus.items() if hmac.compare_digest(recu, a)), None)
            if profil is None:
                await send({"type": "http.response.start", "status": 401,
                            "headers": [(b"content-type", b"application/json")]})
                await send({"type": "http.response.body", "body": b'{"error":"jeton requis"}'})
                return
            jeton_ctx = _profil.set(profil)
            try:
                await app(scope, receive, send)
            finally:
                _profil.reset(jeton_ctx)
            return
        await app(scope, receive, send)

    return garde


def _jetons(cerveau: bool) -> dict[str, str]:
    out: dict[str, str] = {}
    j = jeton()
    if j and len(j) >= 24:
        out[j] = SESSIONS
    if cerveau:
        out[jeton_cerveau()] = CERVEAU
    return out


async def _servir(jetons: dict[str, str]) -> None:
    import uvicorn

    global _PRET
    pret = _PRET = _PRET or asyncio.Event()

    class _Serveur(uvicorn.Server):
        async def startup(self, sockets: Any = None) -> None:
            await super().startup(sockets=sockets)
            if self.started:
                pret.set()

    global _SERVEUR
    serveur = _Serveur(uvicorn.Config(application(jetons), host=HOTE, port=PORT, log_level="warning", lifespan="on"))
    _SERVEUR = serveur
    profils = sorted(set(jetons.values()))
    logger.info("accès MCP · %s · profils %s", url(), ", ".join(f"{p} ({len(outils(p))} outils)" for p in profils))
    try:
        await serveur.serve()
    except (OSError, SystemExit) as exc:
        logger.warning("accès MCP indisponible : %s", exc)
    except asyncio.CancelledError:
        serveur.should_exit = True                # une annulation seule laissait le port ouvert
        raise
    finally:
        pret.clear()
        if _SERVEUR is serveur:
            _SERVEUR = None


async def demarrer() -> None:
    """Tâche de fond du Core : rien si JARVIS_MCP_TOKEN est absent (fermé par défaut). Le profil cerveau est servi aussi,
    pour qu'un cerveau en ligne de commande trouve le serveur déjà là."""
    global _TACHE
    j = jeton()
    if not j:
        return
    if len(j) < 24:
        logger.warning("accès MCP non démarré : JARVIS_MCP_TOKEN trop court (24 caractères au moins)")
        return
    if _TACHE is not None and not _TACHE.done():
        return
    _TACHE = asyncio.current_task()
    await _servir(_jetons(cerveau=True))


async def assurer_cerveau(delai: float = 10.0) -> bool:
    """Le serveur tourne et sert le profil cerveau : le démarre au besoin. True s'il répond."""
    global _TACHE, _PRET
    jeton_cerveau()
    if _TACHE is None or _TACHE.done():
        _PRET = asyncio.Event()
        _TACHE = asyncio.ensure_future(_servir(_jetons(cerveau=True)))
    try:
        await asyncio.wait_for((_PRET or asyncio.Event()).wait(), delai)
    except asyncio.TimeoutError:
        logger.warning("accès MCP : pas prêt en %.0f s", delai)
        return False
    return True


async def arreter() -> None:
    """Arrête proprement le serveur (port libéré) : ``should_exit``, puis on attend la fin de sa tâche."""
    global _TACHE
    t, _TACHE = _TACHE, None
    if _SERVEUR is not None:
        _SERVEUR.should_exit = True
    if t is not None and not t.done() and t is not asyncio.current_task():
        try:
            await asyncio.wait_for(asyncio.shield(t), 10)
        except asyncio.TimeoutError:
            t.cancel()
        except (asyncio.CancelledError, Exception):  # noqa: BLE001
            pass


__all__ = ["application", "assurer_cerveau", "demarrer", "jeton", "jeton_cerveau", "outils", "url", "PORT", "RAPPELS"]
