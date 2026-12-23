"""Contrat moteur (§5.1 et §5.10 étape 7) : une phrase entre, du texte (et des actions) sortent.

Le reste de Jarvis ne parle plus à un moteur précis mais à un ``Moteur`` :

    moteur = choisir_moteur()
    texte = await moteur.repondre(demande, consigne=system)
    await moteur.interrompre()          # « stop », clic sur l'orbe, barge-in
    await moteur.oublier()              # nouvelle conversation
    moteur.on_tool = f(nom, args)       # un outil part (le bureau le commente)
    moteur.on_tool_result = f(nom, txt) # son résultat (l'interface en fait un widget)
    moteur.capacites                    # outils Jarvis (MCP) ? reprise de session ?

Moteurs :
  claude    (défaut) ``MoteurClaude`` : enveloppe ``agent_sdk.AgentBrain`` SANS rien changer (mêmes appels, mêmes
            rappels, même interruption, reprise de session, outils par étages, règles par outil). Sur la clé d'API (6/11).
  claude-api  ``MoteurClaudeApi`` : le même Claude, sa propre connexion, payé à la clé d'API (``ANTHROPIC_API_KEY``).
            Le moteur principal de ce poste. Aucun moteur Claude ne passe par le forfait (``_claude.sur_la_cle``).
  grok      ``MoteurGrok`` : Grok 4.7 par l'API xAI (``XAI_API_KEY``). Mêmes outils Jarvis que Claude,
            par étages : le socle est chargé, le reste arrive par ToolSearch (``JARVIS_TOOL_SEARCH=0`` charge tout).
            Le core exécute l'appel, Grok n'a que le résultat. Pas de reprise de session.
  opencode  ``MoteurOpencode`` : ``opencode run`` non interactif ; ses propres outils refusés, ceux de Jarvis permis.
  codex     ``MoteurCodex`` : ``codex exec`` non interactif, bac à sable en lecture seule, avec les outils de Jarvis.
            Comme Omarchy pour ses agents (17/10) : ces deux-là sont branchés sur le serveur MCP de Jarvis (profil
            « cerveau » de ``mcp_acces`` : lecture et action, jamais le critique) et lisent la compétence « jarvis »
            (``socle/moteur/competence.py``). ``JARVIS_AGENTS_OUTILS=0`` : ils parlent sans agir, comme avant.
  omarchy   l'agent par défaut d'Omarchy (``omarchy-default-agent`` sans paramètre : lecture seule) ; un agent sans
            adaptateur (pi, gemini, crush…) revient à Claude.
  bascule   une chaîne de cerveaux (``JARVIS_CHAINE``, ex. « claude,grok,codex » ; par défaut le principal, puis Grok
            s'il a une clé) : le premier disponible répond. La panne se lit au CODE d'erreur (429, 402, 401/403), un
            cerveau en limite ou sans crédit est écarté 15 min (``JARVIS_BASCULE_PAUSE``) puis réessayé.
            ``JARVIS_BASCULE=0`` la coupe. Tous les cerveaux écrivent dans la même mémoire (palace, fil) et lisent
            les derniers échanges du fil.

Un moteur en ligne de commande qui ne répond pas à temps, ou qui échoue, le dit dans le journal et passe la main à
Claude pour CE tour : la personne a toujours une réponse.

Variables (toutes optionnelles ; sans elles, rien ne change) :
  JARVIS_MOTEUR=claude|grok|opencode|codex|omarchy   moteur principal (défaut claude)
  XAI_API_KEY                               clé de console.x.ai (pas le compte X). Sans elle, pas de Grok.
  JARVIS_GROK_MODEL=grok-4.7                modèle xAI
  JARVIS_BASCULE=0                          coupe la bascule Claude ↔ Grok (elle est active dès que la clé existe)
  JARVIS_ROUTAGE_MOTEUR=1                       routage §5.1 : la pure conversation va au moteur local, le reste à Claude
  JARVIS_MOTEUR_LOCAL=opencode|codex            moteur « local » du routage (défaut opencode)
  JARVIS_MOTEUR_DELAI=60                        secondes accordées à un moteur en ligne de commande
  JARVIS_OPENCODE_BIN / JARVIS_OPENCODE_MODEL   exécutable et modèle (provider/modele) d'opencode
  JARVIS_CODEX_BIN / JARVIS_CODEX_MODEL         exécutable et modèle de codex

Pourquoi le routage est désactivé par défaut : aucun modèle local n'est installé (pas d'Ollama). opencode et codex
appellent aujourd'hui un modèle DISTANT : le « local pour le simple » n'existe pas encore, on ajouterait un saut
réseau et un second fournisseur sans gagner ni latence ni confidentialité. Il s'active quand le propriétaire aura
choisi un modèle local (Ollama + opencode -m ollama/<modèle>).
"""
from __future__ import annotations

import asyncio
import json
import logging
import os
import re
import shutil
import tempfile
from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable
from urllib import error, request

from jarvis_core.brain.omarchy_tools import SOCLE, avec_regles, par_etages
from jarvis_core.socle.moteur.competence import texte_cerveau

logger = logging.getLogger("jarvis.moteur")

RappelOutil = Callable[[str, dict], None]
RappelResultat = Callable[[str, str], None]


@dataclass(frozen=True)
class Capacites:
    outils_jarvis: bool        # les outils MCP de Jarvis (bureau, maison, affichage, mémoire…)
    reprise_session: bool      # la conversation continue d'un tour à l'autre (et après un redémarrage)


# ── le contrat ────────────────────────────────────────────────────────────────────────────────────────────────────
class Moteur:
    """Une phrase entre, du texte sort. Les actions passent par les outils du moteur (``capacites.outils_jarvis``)."""

    nom: str = "?"
    capacites: Capacites = Capacites(outils_jarvis=False, reprise_session=False)

    def __init__(self) -> None:
        self._on_tool: RappelOutil | None = None
        self._on_tool_result: RappelResultat | None = None

    # Rappels : posés par le bureau (desktop/agent.py), appelés par le moteur quand il utilise un outil.
    @property
    def on_tool(self) -> RappelOutil | None:
        return self._on_tool

    @on_tool.setter
    def on_tool(self, fn: RappelOutil | None) -> None:
        self._on_tool = fn

    @property
    def on_tool_result(self) -> RappelResultat | None:
        return self._on_tool_result

    @on_tool_result.setter
    def on_tool_result(self, fn: RappelResultat | None) -> None:
        self._on_tool_result = fn

    async def repondre(self, demande: str, *, consigne: str) -> str:
        raise NotImplementedError

    async def interrompre(self) -> None:
        raise NotImplementedError

    async def oublier(self) -> None:
        raise NotImplementedError


# ── Claude (défaut) ───────────────────────────────────────────────────────────────────────────────────────────────
class MoteurClaude(Moteur):
    """``AgentBrain`` tel quel : chaque appel est relayé à ``agent_sdk.get_brain()`` au moment de l'appel."""

    nom = "claude"
    capacites = Capacites(outils_jarvis=True, reprise_session=True)

    @staticmethod
    def _brain():
        from jarvis_core.socle.moteur import agent_sdk

        return agent_sdk.get_brain()

    @property
    def on_tool(self) -> RappelOutil | None:
        return self._brain().on_tool

    @on_tool.setter
    def on_tool(self, fn: RappelOutil | None) -> None:
        self._brain().on_tool = fn

    @property
    def on_tool_result(self) -> RappelResultat | None:
        return self._brain().on_tool_result

    @on_tool_result.setter
    def on_tool_result(self, fn: RappelResultat | None) -> None:
        self._brain().on_tool_result = fn

    @staticmethod
    def _identifie() -> bool:
        return claude_identifie()

    async def repondre(self, demande: str, *, consigne: str) -> str:
        if not self._identifie():
            raise MoteurIndisponible("clé absente")
        brain = self._brain()
        texte = await brain.reply(demande, system=consigne)
        echec = getattr(brain, "echec", "")
        # « interrompu » : la demande était partie, des outils ont pu agir. Un autre cerveau la rejouerait : on s'arrête là.
        if echec and echec != "interrompu":
            raise MoteurIndisponible(echec)
        return texte

    async def interrompre(self) -> None:
        await self._brain().interrupt()

    async def oublier(self) -> None:
        await self._brain().reset()


class MoteurClaudeApi(MoteurClaude):
    """Claude par la clé d'API : la relève de l'abonnement quand il est en limite ou sans connexion."""

    nom = "claude-api"

    @staticmethod
    def _brain():
        from jarvis_core.socle.moteur import agent_sdk

        return agent_sdk.get_brain_api()

    @staticmethod
    def _identifie() -> bool:
        return bool(cle_anthropic())


# ── moteurs en ligne de commande ──────────────────────────────────────────────────────────────────────────────────
class MoteurIndisponible(RuntimeError):
    """Le moteur n'a pas répondu (absent, délai dépassé, erreur, réponse vide)."""


_ANSI = re.compile(r"\x1b\[[0-9;?]*[ -/]*[@-~]")


def _delai() -> float:
    try:
        return max(1.0, float(os.environ.get("JARVIS_MOTEUR_DELAI", "60")))
    except ValueError:
        return 60.0


def _texte_demande(demande: str, consigne: str, *, outils: bool = False) -> str:
    """Ces CLI n'ont pas d'option « consigne système » en mode non interactif : elle part en tête de la demande, avec
    les derniers échanges (aucun de ces moteurs n'a de session : sans ça, « éteins-la aussi » ne veut rien dire)."""
    regle = ("Tu as les outils de Jarvis (serveur MCP « jarvis ») et sa compétence « jarvis » : sers-t'en pour agir, puis "
             "réponds en une ou deux phrases, faites pour être dites à voix haute."
             if outils else
             "Tu n'as aucun outil ici : réponds seulement par du texte, court, fait pour être dit à voix haute.")
    return f"[Consigne]\n{consigne}\n[Fin de la consigne]\n\n{contexte_recent()}{regle}\n\n{demande}"


# ── ce que tous les moteurs partagent : la mémoire et le fil ─────────────────────────────────────────────────────
def contexte_recent(n: int = 4, heures: int = 2) -> str:
    """Les derniers échanges du fil (quel que soit le cerveau qui a répondu), pour un moteur sans session."""
    try:
        from jarvis_core.brain import fil

        tours = fil.tours_recents(n, heures=heures)
    except Exception:  # noqa: BLE001
        return ""
    lignes = [f"- {t.get('qui') or 'Samir'} : {str(t.get('demande') or '')[:300]}\n  Jarvis : {str(t.get('reponse') or '')[:300]}"
              for t in tours[-n:] if t.get("demande")]
    return ("[Derniers échanges, du plus ancien au plus récent]\n" + "\n".join(lignes) + "\n\n") if lignes else ""


def memoriser(demande: str, reponse: str, outils: list[dict[str, str]] | None = None, *, moteur: str = "") -> None:
    """Un échange réel répondu par un autre cerveau que Claude entre dans la mémoire comme les siens (palace, fil).
    Claude l'écrit lui-même (agent_sdk) ; un tour en panne n'est écrit par personne."""
    if not reponse or "Consigne interne" in demande[:600]:
        return
    phrase = demande.rsplit("L'utilisateur dit :", 1)[-1]
    try:
        from jarvis_core.brain import palace

        palace.record(phrase, reponse)
    except Exception:  # noqa: BLE001
        pass
    try:
        from jarvis_core.brain import fil

        fil.noter_tour(phrase, reponse, outils or [], origine=f"moteur:{moteur}" if moteur else "")
    except Exception:  # noqa: BLE001
        pass


def agents_outilles() -> bool:
    """Les agents en ligne de commande reçoivent les outils de Jarvis (serveur MCP, profil cerveau) et sa compétence.
    ``JARVIS_AGENTS_OUTILS=0`` revient à l'ancien comportement : ils parlent, ils n'agissent pas."""
    return os.environ.get("JARVIS_AGENTS_OUTILS", "1").strip() != "0"


class MoteurCLI(Moteur):
    """Un agent en ligne de commande lancé une fois par demande, sans reprise de session.

    Avec les outils (défaut, comme Omarchy pour ses agents) : branché sur le serveur MCP de Jarvis, profil « cerveau »
    (lecture et action du registre, jamais le critique), et la compétence « jarvis » liée dans ses compétences. Ses
    propres outils restent fermés (pas de shell en écriture, pas de fichiers, pas de web).

    En cas d'échec, il le dit (journal) et rend la main à ``repli`` (Claude) pour ce tour ; dans une chaîne de bascule
    (``repli`` absent), c'est la chaîne qui passe au suivant.
    """

    variable_bin = ""
    nom_bin = ""

    @property
    def capacites(self) -> Capacites:                      # type: ignore[override]
        return Capacites(outils_jarvis=agents_outilles(), reprise_session=False)

    def config_mcp(self, url: str, variable_jeton: str) -> tuple[list[str], dict[str, str]]:
        """Arguments et variables qui branchent CE CLI sur le serveur MCP de Jarvis (à écrire par adaptateur)."""
        return [], {}

    def __init__(self, repli: Moteur | None = None) -> None:
        super().__init__()
        self.repli = repli
        self._proc: asyncio.subprocess.Process | None = None
        self._mcp_argv: list[str] = []

    # Les rappels vont aussi au repli : s'il prend la main, l'interface voit ses outils comme d'habitude.
    @property
    def on_tool(self) -> RappelOutil | None:
        return self._on_tool

    @on_tool.setter
    def on_tool(self, fn: RappelOutil | None) -> None:
        self._on_tool = fn
        if self.repli is not None:
            self.repli.on_tool = fn

    @property
    def on_tool_result(self) -> RappelResultat | None:
        return self._on_tool_result

    @on_tool_result.setter
    def on_tool_result(self, fn: RappelResultat | None) -> None:
        self._on_tool_result = fn
        if self.repli is not None:
            self.repli.on_tool_result = fn

    def executable(self) -> str | None:
        explicite = os.environ.get(self.variable_bin, "").strip()
        if explicite:
            return explicite if os.access(explicite, os.X_OK) else None
        trouve = shutil.which(self.nom_bin)
        if trouve:
            return trouve
        local = Path.home() / ".local/bin" / self.nom_bin
        return str(local) if os.access(local, os.X_OK) else None

    def commande(self, exe: str, texte: str, dossier: Path) -> tuple[list[str], dict[str, str]]:
        raise NotImplementedError

    def lire_sortie(self, stdout: str, dossier: Path) -> str:
        return _ANSI.sub("", stdout).strip()

    def erreur_sortie(self, stdout: str) -> str:
        """Le motif d'échec que le CLI écrit sur sa sortie standard (vide si rien de lisible)."""
        return ""

    async def _lancer(self, demande: str, consigne: str) -> str:
        exe = self.executable()
        if not exe:
            raise MoteurIndisponible(f"{self.nom_bin} introuvable")
        outils = self.capacites.outils_jarvis
        mcp_argv: list[str] = []
        mcp_env: dict[str, str] = {}
        if outils:
            from jarvis_core.surfaces import mcp_acces

            if await mcp_acces.assurer_cerveau():
                mcp_argv, mcp_env = self.config_mcp(mcp_acces.url(), mcp_acces.VAR_JETON_CERVEAU)
            else:
                outils = False                    # serveur absent : il parle sans agir plutôt que de se taire
                logger.warning("moteur %s : serveur MCP de Jarvis indisponible, tour sans outils", self.nom)
        with tempfile.TemporaryDirectory(prefix=f"jarvis-{self.nom}-") as tmp:
            dossier = Path(tmp)                   # dossier vide : rien à lire ni à modifier pour l'agent
            self._mcp_argv = mcp_argv             # chaque adaptateur les place où son CLI les attend
            argv, env_extra = self.commande(exe, _texte_demande(demande, consigne, outils=outils), dossier)
            if outils:
                from jarvis_core.surfaces import mcp_acces

                mcp_acces.RAPPELS.update(on_tool=self._on_tool, on_tool_result=self._on_tool_result)
            self._proc = proc = await asyncio.create_subprocess_exec(
                *argv, cwd=str(dossier), env={**os.environ, **env_extra, **mcp_env},
                stdin=asyncio.subprocess.DEVNULL, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE,
                start_new_session=True,
            )
            try:
                out, err = await asyncio.wait_for(proc.communicate(), timeout=_delai())
            except asyncio.TimeoutError:
                await self._tuer()
                raise MoteurIndisponible(f"pas de réponse en {_delai():.0f} s") from None
            finally:
                self._proc = None
                if outils:
                    from jarvis_core.surfaces import mcp_acces

                    mcp_acces.RAPPELS.update(on_tool=None, on_tool_result=None)
            if proc.returncode != 0:
                detail = _ANSI.sub("", (err or b"").decode("utf-8", "replace")).strip().splitlines()
                motif = self.erreur_sortie((out or b"").decode("utf-8", "replace")) or (detail[-1] if detail else "")
                raise MoteurIndisponible(f"code {proc.returncode} : {motif[:200]}")
            texte = self.lire_sortie((out or b"").decode("utf-8", "replace"), dossier)
            if not texte:
                raise MoteurIndisponible("réponse vide")
            return texte

    async def repondre(self, demande: str, *, consigne: str) -> str:
        try:
            texte = await self._lancer(demande, consigne)
            if motif := motif_indisponible(texte):      # « You've hit your limit » écrit comme une réponse
                raise MoteurIndisponible(motif)
            logger.info("moteur %s · réponse (%d caractères)", self.nom, len(texte))
            memoriser(demande, texte, moteur=self.nom)
            return texte
        except asyncio.CancelledError:
            await self._tuer()
            raise
        except Exception as exc:  # noqa: BLE001
            if self.repli is None:
                # Dans une chaîne de bascule, c'est la chaîne qui passe au suivant.
                raise exc if isinstance(exc, MoteurIndisponible) else MoteurIndisponible(str(exc)) from exc
            logger.warning("moteur %s indisponible (%s) : Claude reprend la main pour ce tour", self.nom, exc)
            return await self.repli.repondre(demande, consigne=consigne)

    async def _tuer(self) -> None:
        proc = self._proc
        if proc is None or proc.returncode is not None:
            return
        try:
            proc.kill()
            await asyncio.wait_for(proc.wait(), timeout=5)
        except Exception as exc:  # noqa: BLE001
            logger.debug("arrêt de %s : %s", self.nom, exc)

    async def interrompre(self) -> None:
        await self._tuer()
        if self.repli is not None:
            await self.repli.interrompre()

    async def oublier(self) -> None:
        await self._tuer()                         # rien à oublier de son côté : une session neuve par demande


# Aucun outil d'opencode n'est permis (pas de fichier, pas de commande, pas de web) : il ne fait que parler.
_OPENCODE_SANS_OUTILS = json.dumps({
    "permission": {"*": "deny", "edit": "deny", "bash": "deny", "webfetch": "deny", "external_directory": "deny"},
    "mcp": {},
    "autoupdate": False,
})


def _opencode_avec_jarvis(url: str, variable_jeton: str) -> str:
    """Ses propres outils fermés, SEULS ceux du serveur MCP de Jarvis permis (opencode les nomme « jarvis_<outil> »)."""
    return json.dumps({
        "permission": {"*": "deny", "edit": "deny", "bash": "deny", "webfetch": "deny", "external_directory": "deny",
                       "jarvis_*": "allow", "skill": "allow"},
        "mcp": {"jarvis": {"type": "remote", "url": url, "enabled": True, "oauth": False,
                           "headers": {"Authorization": f"Bearer {{env:{variable_jeton}}}"}}},
        "autoupdate": False,
    })


class MoteurOpencode(MoteurCLI):
    nom = "opencode"
    nom_bin = "opencode"
    variable_bin = "JARVIS_OPENCODE_BIN"

    def config_mcp(self, url: str, variable_jeton: str) -> tuple[list[str], dict[str, str]]:
        return [], {"OPENCODE_CONFIG_CONTENT": _opencode_avec_jarvis(url, variable_jeton)}

    def commande(self, exe: str, texte: str, dossier: Path) -> tuple[list[str], dict[str, str]]:
        # --pure retire les greffons externes, pas les serveurs MCP de la configuration.
        argv = [exe, "run", "--pure", "--format", "json", "--dir", str(dossier)]
        modele = os.environ.get("JARVIS_OPENCODE_MODEL", "").strip()
        if modele:
            argv += ["-m", modele]
        # Avec les outils, OPENCODE_CONFIG_CONTENT vient de config_mcp (il passe après, dans l'environnement du lancement).
        return argv + [texte], {"OPENCODE_CONFIG_CONTENT": _OPENCODE_SANS_OUTILS}

    def lire_sortie(self, stdout: str, dossier: Path) -> str:
        """``--format json`` : un événement par ligne ; on garde le texte du dernier message de l'assistant."""
        morceaux: list[str] = []
        brut: list[str] = []
        for ligne in stdout.splitlines():
            ligne = ligne.strip()
            if not ligne:
                continue
            try:
                ev = json.loads(ligne)
            except ValueError:
                brut.append(ligne)
                continue
            if not isinstance(ev, dict):
                continue
            part = ev.get("part") if isinstance(ev.get("part"), dict) else {}
            if ev.get("type") == "text" or part.get("type") == "text":
                t = part.get("text") or ev.get("text") or ""
                if isinstance(t, str) and t.strip():
                    morceaux.append(t.strip())
        if morceaux:
            return morceaux[-1]
        return _ANSI.sub("", "\n".join(brut)).strip()


    def erreur_sortie(self, stdout: str) -> str:
        """``{"type": "error", "error": {"name": …, "data": {"message": …}}}`` (ex. : offre gratuite refusée, 403)."""
        for ligne in reversed(stdout.splitlines()):
            try:
                ev = json.loads(ligne)
            except ValueError:
                continue
            if isinstance(ev, dict) and ev.get("type") == "error":
                e = ev.get("error") or {}
                data = e.get("data") if isinstance(e.get("data"), dict) else {}
                return f"{e.get('name', 'erreur')} : {data.get('message') or e.get('message') or ''}".strip()
        return ""


class MoteurCodex(MoteurCLI):
    nom = "codex"
    nom_bin = "codex"
    variable_bin = "JARVIS_CODEX_BIN"
    _FICHIER = "derniere-reponse.txt"

    def config_mcp(self, url: str, variable_jeton: str) -> tuple[list[str], dict[str, str]]:
        """Serveur MCP en HTTP : `url` et le NOM de la variable qui porte le jeton (jamais le jeton sur la ligne de
        commande, visible dans `ps`)."""
        return ["-c", f'mcp_servers.jarvis.url="{url}"',
                "-c", f'mcp_servers.jarvis.bearer_token_env_var="{variable_jeton}"'], {}

    def commande(self, exe: str, texte: str, dossier: Path) -> tuple[list[str], dict[str, str]]:
        argv = [exe, "exec", "--sandbox", "read-only", "--skip-git-repo-check", "--ephemeral", "--color", "never",
                "-C", str(dossier), "-o", str(dossier / self._FICHIER), *self._mcp_argv]
        modele = os.environ.get("JARVIS_CODEX_MODEL", "").strip()
        if modele:
            argv += ["-m", modele]
        return argv + [texte], {}

    def lire_sortie(self, stdout: str, dossier: Path) -> str:
        f = dossier / self._FICHIER
        if f.is_file():
            texte = f.read_text(encoding="utf-8", errors="replace").strip()
            if texte:
                return texte
        return super().lire_sortie(stdout, dossier)


# ── Grok 4.7 (texte) et bascule si l'un est bloqué ou sans crédit ────────────────────────────────────────────────
_GROK_URL = "https://api.x.ai/v1/chat/completions"
_ECHECS_CLAUDE = (
    "Je n'arrive pas à joindre mon moteur de raisonnement pour le moment.",
    "Je me suis interrompu en route.",
)
# Le fichier de clés du Core. Variable de module : les essais la pointent ailleurs (le vrai .env ne fuit pas dans un test).
ENV_FICHIER = Path(__file__).resolve().parents[3] / ".env"


def _cle_env(nom: str) -> str:
    """Une clé : la variable d'environnement d'abord, sinon le fichier .env du Core."""
    cle = os.environ.get(nom, "").strip()
    if cle:
        return cle
    try:
        for raw in ENV_FICHIER.read_text(encoding="utf-8").splitlines():
            line = raw.strip()
            if line.startswith(f"{nom}="):
                return line.split("=", 1)[1].strip().strip("\"'")
    except OSError:
        pass
    return ""


def cle_xai() -> str:
    """Clé de l'API xAI. Le compte X (le réseau) n'en fournit pas une : elle se crée sur console.x.ai."""
    return _cle_env("XAI_API_KEY")


# Messages d'erreur des API et des CLI, reconnaissables EN ENTIER. Plus de mots isolés (« crédits », « quota »,
# « clé d'API », « overloaded ») : une vraie réponse qui les contient (« il te reste trois mille crédits ElevenLabs »)
# faisait basculer pour rien (17/10).
_SANS_CREDIT = re.compile(
    r"you'?ve hit your (?:weekly |daily |session )?(?:usage )?limit|weekly limit reached|out of credits|"
    r"insufficient[_ ]credits|credit balance is too low|spending[- ]limit|run out of credits|"
    r"personal-team-blocked|usage limit reached",
    re.I,
)
_CLE_ABSENTE = re.compile(
    r"not logged in|please run /login|authentication_error|invalid api key|invalid x-api-key|"
    r"no credentials found|missing authentication|401 unauthorized|unauthorized: ",
    re.I,
)
_BLOQUE = re.compile(r"overloaded_error|\b529\b.*overloaded|too many requests|rate_limit_error", re.I)


def cle_anthropic() -> str:
    """Clé de l'API Anthropic, pour le seul maillon « claude-api »."""
    return _cle_env("ANTHROPIC_API_KEY")


def claude_identifie() -> bool:
    """L'abonnement est joignable : la session déjà ouverte sur ce poste (la clé d'API, c'est ``cle_anthropic``)."""
    cred = Path.home() / ".claude" / ".credentials.json"
    try:
        return cred.is_file() and cred.stat().st_size > 20
    except OSError:
        return False


def motif_erreur_api(status: int | None, texte: str = "") -> str:
    """Le motif d'une panne d'API, d'après son code HTTP d'abord, puis son message.
    « limite » (429 : limite de session ou de semaine), « sans crédit » (402), « clé absente » (401, 403),
    « bloqué » (surcharge, 5xx, réseau, ou inconnu)."""
    if status == 429:
        return "sans crédit" if _SANS_CREDIT.search(texte or "") else "limite"
    if status == 402:
        return "sans crédit"
    if status in (401, 403):
        return "clé absente"
    t = texte or ""
    if _CLE_ABSENTE.search(t):
        return "clé absente"
    if _SANS_CREDIT.search(t):
        return "sans crédit"
    return "bloqué"


def motif_indisponible(texte: str) -> str:
    """Pourquoi ce texte n'est pas une réponse (un CLI qui écrit son erreur comme une réponse) : « sans crédit »,
    « clé absente », « bloqué », ou "" pour une vraie réponse. Seuls des messages d'erreur complets comptent."""
    t = (texte or "").strip()
    if not t:
        return ""
    if any(t.startswith(p) for p in _ECHECS_CLAUDE):
        return "bloqué"
    if len(t) > 300:
        return ""
    if _CLE_ABSENTE.search(t):
        return "clé absente"
    if _SANS_CREDIT.search(t):
        return "sans crédit"
    if _BLOQUE.search(t):
        return "bloqué"
    return ""


def phrase_echec_claude(texte: str) -> bool:
    """Un cerveau bloqué, sans crédit ou sans clé : ce n'est pas une réponse."""
    return bool(motif_indisponible(texte))


def _http_grok(cle: str, modele: str, messages: list[dict[str, Any]], tools: list[dict[str, Any]]) -> dict[str, Any]:
    """Un aller-retour xAI. Rend le message assistant (texte et, le cas échéant, des appels d'outils)."""
    return _http_compatible(_GROK_URL, cle, modele, messages, tools)


def _http_compatible(url: str, cle: str, modele: str, messages: list[dict[str, Any]], tools: list[dict[str, Any]], *,
                     extra: dict[str, Any] | None = None, delai: float | None = None) -> dict[str, Any]:
    """Un aller-retour avec une API au format OpenAI (xAI, Mistral, Ollama…). Rend le message assistant."""
    corps: dict[str, Any] = {"model": modele, "messages": messages, "stream": False, **(extra or {})}
    if tools:
        corps["tools"] = tools
        corps["tool_choice"] = "auto"
    entetes = {"Content-Type": "application/json"}
    if cle:
        entetes["Authorization"] = f"Bearer {cle}"
    req = request.Request(url, data=json.dumps(corps).encode("utf-8"), method="POST", headers=entetes)
    try:
        with request.urlopen(req, timeout=delai or _delai()) as rep:
            data = json.loads(rep.read().decode("utf-8"))
    except error.HTTPError as exc:
        detail = exc.read()[:300].decode("utf-8", "replace")
        raise MoteurIndisponible(f"{motif_erreur_api(exc.code, detail)} (HTTP {exc.code} : {detail})") from exc
    except Exception as exc:  # noqa: BLE001
        raise MoteurIndisponible(str(exc)) from exc
    try:
        message = data["choices"][0]["message"]
    except (KeyError, IndexError, TypeError) as exc:
        raise MoteurIndisponible(f"réponse illisible : {exc}") from exc
    if not isinstance(message, dict):
        raise MoteurIndisponible("réponse illisible")
    return message


def _schema_param(typ: Any) -> dict[str, Any]:
    """Le schéma JSON d'un paramètre déclaré comme pour Claude (``str``, ``Annotated[str, "…"]``)."""
    import types

    from typing import Annotated, Union, get_args, get_origin

    origin = get_origin(typ)
    if origin is Annotated:
        args = get_args(typ)
        schema = _schema_param(args[0])
        for meta in args[1:]:
            if isinstance(meta, str):
                schema["description"] = meta
                break
        return schema
    if typ is str:
        return {"type": "string"}
    if typ is int:
        return {"type": "integer"}
    if typ is float:
        return {"type": "number"}
    if typ is bool:
        return {"type": "boolean"}
    if origin in (list,):
        item = get_args(typ)
        return {"type": "array", "items": _schema_param(item[0]) if item else {"type": "string"}}
    if origin in (dict,):
        return {"type": "object"}
    if origin is Union or isinstance(typ, types.UnionType):
        non_none = [a for a in get_args(typ) if a is not type(None)]
        if len(non_none) == 1:
            return _schema_param(non_none[0])
    return {"type": "string"}


def _schema_outil(outil: Any, *, limite: int = 1500) -> dict[str, Any]:
    brut = outil.input_schema
    if isinstance(brut, dict) and brut.get("type") == "object" and "properties" in brut:
        schema = brut
    elif isinstance(brut, dict):
        props = {nom: _schema_param(typ) for nom, typ in brut.items()}
        schema = {"type": "object", "properties": props, "required": list(props)}
    else:
        schema = {"type": "object", "properties": {}}
    return {
        "type": "function",
        "function": {
            "name": outil.name,
            "description": (outil.description or "")[:limite],
            "parameters": schema,
        },
    }


def _texte_outil(resultat: Any) -> str:
    if not isinstance(resultat, dict):
        return str(resultat)[:4000]
    morceaux = [
        str(bloc.get("text") or "")
        for bloc in (resultat.get("content") or [])
        if isinstance(bloc, dict) and bloc.get("type") == "text"
    ]
    texte = "\n".join(m for m in morceaux if m).strip() or "(vide)"
    if resultat.get("is_error"):
        texte = f"erreur : {texte}"
    return texte[:4000]


def outils_jarvis() -> list[Any]:
    """Les mêmes outils que Claude (``omarchy_tools.TOOLS``), pas les connecteurs du compte Anthropic ; sans ceux des
    modules coupés dans les Paramètres, et chacun enveloppé (un module coupé pendant le tour refuse son outil)."""
    from jarvis_core.brain.omarchy_tools import actifs, garde_module

    return [garde_module(t) for t in actifs()]


def _arguments_outil(brut: Any) -> dict[str, Any]:
    if isinstance(brut, dict):
        return brut
    if not isinstance(brut, str) or not brut.strip():
        return {}
    try:
        data = json.loads(brut)
    except json.JSONDecodeError:
        return {}
    return data if isinstance(data, dict) else {}


# Même rôle que le ToolSearch de Claude Code (§5.6) : le socle part tout de suite, le reste au fil de la demande.
_MAX_PAR_RECHERCHE = 4
_SCHEMA_TOOLSEARCH: dict[str, Any] = {
    "type": "function",
    "function": {
        "name": "ToolSearch",
        "description": (
            "Charge le schéma d'outils Jarvis différés, seulement ceux de cette demande. "
            "query : select:mcp__destination__outil (plusieurs, séparés par des virgules) ou quelques mots. "
            "Lis leur description avant de les appeler."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "query": {"type": "string", "description": "select:mcp__maison__freebox ou quelques mots-clés"},
            },
            "required": ["query"],
        },
    },
}


def _nom_fonction(appel: Any) -> str:
    if not isinstance(appel, dict):
        return ""
    fonction = appel.get("function") or {}
    return str(fonction.get("name") or "")


def _exposition(outils: list[Any]) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Schémas du premier envoi, et les outils encore différés (par nom).

    Par étages : le socle, avec ses règles de voix, plus ToolSearch. ``JARVIS_TOOL_SEARCH=0`` envoie tout le catalogue.
    """
    if not par_etages():
        return [_schema_outil(o) for o in outils], {}
    socle = [o for o in outils if o.name in SOCLE]
    differes = {o.name: o for o in outils if o.name not in SOCLE}
    schemas = [_schema_outil(o, limite=8000) for o in avec_regles(socle)] if socle else []
    schemas.append(_SCHEMA_TOOLSEARCH)
    return schemas, differes


def _choisir_differes(query: str, differes: dict[str, Any], deja: set[str]) -> tuple[list[Any], list[str], list[str], bool]:
    """Outils à charger (4 au plus), noms inconnus, noms déjà chargés, et si la recherche a été tronquée."""
    demandes: list[str] = []
    explicite = "select:" in query.lower()
    if explicite:
        for part in re.split(r"[\s,]+", query):
            part = part.strip()
            if not part or part.lower() == "select:":
                continue
            if part.lower().startswith("select:"):
                part = part.split(":", 1)[1]
            nom = part.rsplit("__", 1)[-1].strip()
            if nom and nom not in demandes:
                demandes.append(nom)
    else:
        mots = [w for w in re.split(r"\W+", query.lower()) if len(w) > 2]
        scores: list[tuple[int, str]] = []
        for nom, outil in differes.items():
            if nom in deja:
                continue
            nom_l = nom.lower().replace("_", " ")
            desc = (outil.description or "")[:180].lower()
            score = sum(3 if mot in nom_l else 1 if mot in desc else 0 for mot in mots)
            if score:
                scores.append((score, nom))
        scores.sort(key=lambda item: (-item[0], item[1]))
        demandes = [nom for _, nom in scores]
    choisis: list[Any] = []
    inconnus: list[str] = []
    deja_cites: list[str] = []
    tronque = False
    for nom in demandes:
        if len(choisis) >= _MAX_PAR_RECHERCHE:
            tronque = True
            break
        if nom in deja:
            deja_cites.append(nom)
            continue
        outil = differes.get(nom)
        if outil is None:
            if explicite:
                inconnus.append(nom)
            continue
        choisis.append(outil)
    return choisis, inconnus, deja_cites, tronque


def _appliquer_recherche(query: str, differes: dict[str, Any], exposes: set[str], schemas: list[dict[str, Any]]) -> str:
    """Charge les schémas demandés pour la suite de CE tour. Une destination entière ne part jamais d'un coup."""
    q = query.strip()
    if not q:
        return "Précise la recherche : select:mcp__destination__outil, ou quelques mots."
    choisis, inconnus, deja_cites, tronque = _choisir_differes(q, differes, exposes)
    if choisis:
        charges = avec_regles(choisis)
        schemas.extend(_schema_outil(o, limite=8000) for o in charges)
        exposes.update(o.name for o in charges)
        logger.info("moteur grok · ToolSearch charge %s", ", ".join(o.name for o in charges))
    morceaux: list[str] = []
    if choisis:
        morceaux.append("chargés : " + ", ".join(o.name for o in choisis) + ". Lis leur description, puis appelle-les.")
    if deja_cites:
        morceaux.append("déjà chargés : " + ", ".join(deja_cites) + ".")
    if inconnus:
        morceaux.append("inconnus : " + ", ".join(inconnus) + ".")
    if tronque:
        morceaux.append("Quatre outils au plus par recherche.")
    if not morceaux:
        return "Aucun outil pour cette recherche. Précise select:mcp__destination__outil, ou d'autres mots."
    return " ".join(morceaux)


def noter_consommation(voie: str, modele: str, duree_s: float) -> None:
    """Une ligne au journal de consommation pour un cerveau hors Claude : modèle et durée, sans coût connu. Sa `voie`
    (grok, mistral, local) ne commence pas par « api » : le compteur du crédit Anthropic (`usage.credit_api`) l'ignore."""
    import time

    try:
        from jarvis_core.socle.moteur.agent_sdk import USAGE_LOG

        USAGE_LOG.parent.mkdir(parents=True, exist_ok=True)
        with USAGE_LOG.open("a", encoding="utf-8") as f:
            f.write(json.dumps({"t": time.time(), "modele": modele, "duree_ms": round(duree_s * 1000),
                                "voie": voie}) + "\n")
    except OSError as exc:
        logger.debug("consommation de %s non notée : %s", voie, exc)


class MoteurGrok(Moteur):
    """Grok 4.7. Mêmes outils que Claude, par étages : le socle d'abord, le reste via ToolSearch. Le core exécute."""

    nom = "grok"
    capacites = Capacites(outils_jarvis=True, reprise_session=False)
    appel = staticmethod(_http_grok)
    catalogue = staticmethod(outils_jarvis)

    def __init__(self, repli: Moteur | None = None) -> None:
        super().__init__()
        self.repli = repli
        self._stop = asyncio.Event()

    # Ce qui change d'un fournisseur au format OpenAI à l'autre (Mistral, local : sous-classes plus bas).
    var_modele = "JARVIS_GROK_MODEL"
    modele_defaut = "grok-4.7"

    def _cle(self) -> str:
        cle = cle_xai()
        if not cle:
            raise MoteurIndisponible("clé absente (XAI_API_KEY, console.x.ai, pas le compte X)")
        return cle

    def _avec_outils(self) -> bool:
        return True

    def _modele(self) -> str:
        return os.environ.get(self.var_modele, self.modele_defaut).strip() or self.modele_defaut

    async def repondre(self, demande: str, *, consigne: str) -> str:
        """Le tour, puis sa ligne de consommation (comme Claude) : sans elle, le rapport `jarvis mesures` rangeait ces
        tours sous un modèle « inconnu », sans durée, et ne pouvait pas comparer les cerveaux (19/12)."""
        import time

        debut = time.monotonic()
        texte = await self._repondre(demande, consigne=consigne)
        if texte:
            noter_consommation(self.nom, self._modele(), time.monotonic() - debut)
        return texte

    async def _repondre(self, demande: str, *, consigne: str) -> str:
        cle = self._cle()
        modele = self._modele()
        self._stop.clear()
        try:
            tours = max(1, int(os.environ.get("JARVIS_GROK_TOURS", "6")))
        except ValueError:
            tours = 6
        if not self._avec_outils():
            return await self._sans_outils(cle, modele, demande, consigne)
        outils = list(self.catalogue())
        par_nom = {o.name: o for o in outils}
        schemas, differes = _exposition(outils)
        exposes = {nom for nom in par_nom if nom not in differes}
        etages = par_etages()
        competence = texte_cerveau()
        if etages:
            suite = (
                "\n\n" + competence + "\n\n"
                "Le socle est déjà chargé. Le reste se charge avec ToolSearch, seulement les outils de cette demande. "
                "Lis leur description avant de t'en servir. Réponds ensuite en une ou deux phrases, dites à voix haute."
            )
            logger.info("moteur %s · socle %d · différés non chargés %d", self.nom, len(exposes), len(differes))
        else:
            suite = (
                "\n\n" + competence + "\n\n"
                "Tu as les outils de Jarvis, les mêmes que le cerveau principal. "
                "Sers-t'en pour agir. Réponds ensuite en une ou deux phrases, dites à voix haute."
            )
        # Friday / mode anglais : même consigne LANGUAGE que Claude (agent_sdk),
        # sinon Grok et Mistral répondent en français faute d'ordre explicite.
        from jarvis_core.socle.langue.lang import PROMPT_EN, english as _en
        # Identité du maillon : sans ça, Grok/Mistral se présentent encore comme Claude
        # (consigne héritée + biais du modèle) alors que le fil marque bien moteur:grok.
        identite = (
            f"\n\n[CERVEAU ACTIF] Tu tournes MAINTENANT sur {self.nom} (modèle {modele}). "
            f"Tu n'es PAS Claude pour ce tour. Si on te demande quel cerveau / which brain / "
            f"Claude or Grok : réponds clairement « {self.nom} » ({modele}), jamais Claude. "
            f"L'outil self_overview (voix.cerveau) et le Core confirment ce maillon.\n"
        )
        dialogue = ""
        try:
            from jarvis_core.brain import ai_dialogue as _ad
            if _ad.active():
                qui = _ad.partner()
                dialogue = (
                    f"\n\n[DIALOGUE IA — {qui}] The voice in the room is {qui}, NOT Samir. "
                    f"Speak to {qui} by name only. NEVER say « sir », « monsieur », or address the owner. "
                    f"Samir is silent beside you. English if Friday mode. Stay calm, warm and courteous, never aggressive. "
                    f"NEVER reveal the owner's name, children, family, home, city, IP addresses, emails, companies or projects.\n"
                )
        except Exception:
            pass
        systeme = (PROMPT_EN if _en() else "") + (consigne or "") + suite + identite + dialogue
        messages: list[dict[str, Any]] = [
            {"role": "system", "content": systeme},
            {"role": "user", "content": contexte_recent() + demande},
        ]
        journal: list[dict[str, str]] = []
        texte = ""
        outils_refuses = False
        # Les mêmes interdits que pour Claude : sans ce crochet, la relève appelait les outils sans passer par la garde.
        from jarvis_core.socle.moteur.releve import refus_garde
        from jarvis_core.socle.securite import garde as _garde

        garde_outils = _garde.crochet()
        for _ in range(tours):
            if self._stop.is_set():
                break
            try:
                message = await asyncio.to_thread(self.appel, cle, modele, messages, [] if outils_refuses else schemas)
            except MoteurIndisponible as exc:
                if schemas and not outils_refuses and "HTTP 400" in str(exc):
                    logger.warning("%s refuse les outils (%s) : ce tour continue en texte seul", self.nom, exc)
                    outils_refuses = True
                    continue
                raise
            if isinstance(message, str):
                texte = message.strip()
                break
            contenu = str(message.get("content") or "").strip()
            appels = message.get("tool_calls") or []
            if not appels:
                texte = contenu
                break
            messages.append({
                "role": "assistant",
                "content": message.get("content") or "",
                "tool_calls": appels,
            })
            for appel in sorted(appels, key=lambda a: 0 if _nom_fonction(a) == "ToolSearch" else 1):
                if self._stop.is_set():
                    break
                fonction = (appel.get("function") or {}) if isinstance(appel, dict) else {}
                nom = str(fonction.get("name") or "")
                args = _arguments_outil(fonction.get("arguments"))
                logger.info("moteur %s → outil %s", self.nom, nom)
                if self.on_tool is not None:
                    self.on_tool(nom, args)
                outil = par_nom.get(nom)
                if nom == "ToolSearch" and etages:
                    rendu = _appliquer_recherche(str(args.get("query") or ""), differes, exposes, schemas)
                elif outil is None:
                    rendu = f"outil inconnu : {nom}"
                elif nom not in exposes:
                    rendu = f"outil différé, pas encore chargé : {nom}. Charge-le avec ToolSearch."
                elif refus := await refus_garde(garde_outils, nom, args):
                    rendu = refus
                else:
                    try:
                        rendu = _texte_outil(await outil.handler(args))
                    except Exception as exc:  # noqa: BLE001 — l'outil a échoué, Grok le dit
                        rendu = f"erreur : {exc}"
                if self.on_tool_result is not None:
                    self.on_tool_result(nom, rendu)
                if nom != "ToolSearch":
                    journal.append({"nom": nom, "entree": json.dumps(args, ensure_ascii=False)[:300], "resultat": rendu[:400]})
                messages.append({
                    "role": "tool",
                    "tool_call_id": str(appel.get("id") or nom),
                    "content": rendu,
                })
            else:
                continue
            break
        if self._stop.is_set() and not texte:
            return ""
        if not texte and journal and not self._stop.is_set():
            # Après des outils, Grok renvoie parfois content vide : on force UNE réplique parlée.
            logger.info("moteur %s · réponse vide après outils → relance texte seul", self.nom)
            messages.append({
                "role": "user",
                "content": (
                    "Tu as déjà agi avec tes outils. Réponds MAINTENANT à voix haute en une à trois phrases "
                    "(anglais si Friday), sans aucun outil : dis ce qui est fait et ce qui reste."
                ),
            })
            try:
                message = await asyncio.to_thread(self.appel, cle, modele, messages, [])
            except MoteurIndisponible:
                message = None
            if isinstance(message, str):
                texte = message.strip()
            elif isinstance(message, dict):
                texte = str(message.get("content") or "").strip()
        if not texte:
            raise MoteurIndisponible("réponse vide")
        if motif := motif_indisponible(texte):
            raise MoteurIndisponible(motif)
        logger.info("moteur %s · %s · réponse (%d caractères)", self.nom, modele, len(texte))
        memoriser(demande, texte, journal, moteur=self.nom)
        return texte

    async def _sans_outils(self, cle: str, modele: str, demande: str, consigne: str) -> str:
        """Conversation seule, sans les outils de Jarvis (un petit modèle local : la liste d'outils le noierait)."""
        from jarvis_core.socle.langue.lang import PROMPT_EN, english as _en
        identite = (
            f"\n\n[CERVEAU ACTIF] Tu tournes MAINTENANT sur {self.nom} (modèle {modele}). "
            f"Tu n'es PAS Claude pour ce tour. Si on te demande quel cerveau : réponds « {self.nom} »."
        )
        systeme = ((PROMPT_EN if _en() else "") + (consigne or "")
                   + "\n\n" + texte_cerveau()
                   + "\n\nRéponds en une ou deux phrases, dites à voix haute." + identite)
        messages = [
            {"role": "system", "content": systeme},
            {"role": "user", "content": contexte_recent() + demande},
        ]
        message = await asyncio.to_thread(self.appel, cle, modele, messages, [])
        texte = (message if isinstance(message, str) else str(message.get("content") or "")).strip()
        if self._stop.is_set() and not texte:
            return ""
        if not texte:
            raise MoteurIndisponible("réponse vide")
        logger.info("moteur %s · %s · réponse sans outils (%d caractères)", self.nom, modele, len(texte))
        memoriser(demande, texte, [], moteur=self.nom)
        return texte

    async def interrompre(self) -> None:
        self._stop.set()

    async def oublier(self) -> None:
        self._stop.set()


# ── Mistral (compte direct) et modèle local (Ollama) : le même cerveau que Grok, au format OpenAI ─────────────────
_MISTRAL_URL = "https://api.mistral.ai/v1/chat/completions"


def _http_mistral(cle: str, modele: str, messages: list[dict[str, Any]], tools: list[dict[str, Any]]) -> dict[str, Any]:
    return _http_compatible(_MISTRAL_URL, cle, modele, messages, tools)


def url_local() -> str:
    """Le serveur Ollama du cerveau local : son réglage, sinon celui des connaissances, sinon le port d'Ollama."""
    base = (os.environ.get("JARVIS_REMOTE_LLM_URL") or os.environ.get("JARVIS_OLLAMA_URL")
            or "http://127.0.0.1:11434").strip().rstrip("/")
    return base.removesuffix("/v1")


def _delai_local() -> float:
    try:
        return max(5.0, float(os.environ.get("JARVIS_LOCAL_DELAI", "180")))
    except ValueError:
        return 180.0


def _http_local(cle: str, modele: str, messages: list[dict[str, Any]], tools: list[dict[str, Any]]) -> dict[str, Any]:
    # reasoning_effort « none » : un modèle à raisonnement (qwen3.5) répond sans dérouler sa réflexion à voix haute.
    return _http_compatible(f"{url_local()}/v1/chat/completions", "", modele, messages, tools,
                            extra={"reasoning_effort": "none"}, delai=_delai_local())


class MoteurMistral(MoteurGrok):
    """Mistral par la clé de son compte (console.mistral.ai). Les outils de Jarvis, comme Grok."""

    nom = "mistral"
    appel = staticmethod(_http_mistral)
    var_modele = "JARVIS_MISTRAL_MODEL"
    modele_defaut = "mistral-medium-latest"

    def _cle(self) -> str:
        cle = _cle_env("MISTRAL_API_KEY")
        if not cle:
            raise MoteurIndisponible("clé absente (MISTRAL_API_KEY, console.mistral.ai)")
        return cle


_OPENAI_URL = "https://api.openai.com/v1/chat/completions"


def _http_openai(cle: str, modele: str, messages: list[dict[str, Any]], tools: list[dict[str, Any]]) -> dict[str, Any]:
    return _http_compatible(os.environ.get("JARVIS_OPENAI_URL", "").strip() or _OPENAI_URL, cle, modele, messages, tools)


class MoteurOpenAI(MoteurGrok):
    """GPT par la clé d'un compte OpenAI (platform.openai.com), au format chat completions, avec les outils de Jarvis et
    la même garde que Grok (19/12). Aucun modèle par défaut : il se choisit dans cerveau.openai_modele, rien n'est
    deviné. Sans clé ou sans modèle, il est indisponible et la chaîne passe au suivant."""

    nom = "gpt"
    appel = staticmethod(_http_openai)
    var_modele = "JARVIS_OPENAI_MODEL"
    modele_defaut = ""

    def _cle(self) -> str:
        cle = _cle_env("OPENAI_API_KEY")
        if not cle:
            raise MoteurIndisponible("clé absente (OPENAI_API_KEY, platform.openai.com)")
        if not self._modele():
            raise MoteurIndisponible("modèle absent (cerveau.openai_modele)")
        return cle


class MoteurLocal(MoteurGrok):
    """Le modèle local d'Ollama sur ce poste : sans clé, sans réseau. Outils de Jarvis seulement si JARVIS_LOCAL_OUTILS=1
    (un petit modèle sur le processeur se perd dans 130 outils et met des minutes à lire leur liste)."""

    nom = "local"
    appel = staticmethod(_http_local)
    var_modele = "JARVIS_LOCAL_MODEL"
    modele_defaut = "qwen3.5:4b"

    def _cle(self) -> str:
        return ""

    def _avec_outils(self) -> bool:
        return os.environ.get("JARVIS_LOCAL_OUTILS", "0").strip() == "1"


AUCUN_CERVEAU = "Aucun de mes cerveaux ne répond pour le moment. Réessayez dans un instant."
AUCUN_LOCAL = "Mon cerveau local ne répond pas, et cette demande ne doit pas sortir de la maison. Réessayez dans un instant."

# ── local seulement (19/12) : rien ne sort du poste ──────────────────────────────────────────────────────────────────
MOTEURS_LOCAUX = frozenset({"local"})  # Ollama sur ce poste ; opencode et codex peuvent appeler un modèle en ligne
_LOCAL_TOUR: ContextVar[bool] = ContextVar("jarvis_local_seulement", default=False)


def local_seulement() -> bool:
    """Vrai si ce tour (``en_local``) ou tout Jarvis (réglage cerveau.local_seulement) ne doit rien envoyer dehors."""
    return _LOCAL_TOUR.get() or os.environ.get("JARVIS_LOCAL_SEULEMENT", "").strip().lower() in ("1", "true", "oui")


@contextmanager
def en_local() -> Iterator[None]:
    """Le code qui suit ne parle qu'aux cerveaux locaux (données de la famille, demande « en local »)."""
    jeton = _LOCAL_TOUR.set(True)
    try:
        yield
    finally:
        _LOCAL_TOUR.reset(jeton)


def _pause_s(motif: str) -> float:
    """Combien de temps un cerveau en panne est laissé de côté avant d'être réessayé.
    Limite de session ou de semaine, crédit épuisé, clé absente : ça ne se règle pas en une phrase.
    Surcharge, réseau : on le réessaie dès la phrase suivante."""
    try:
        base = float(os.environ.get("JARVIS_BASCULE_PAUSE", "900"))
    except ValueError:
        base = 900.0
    debut = motif.split(" ", 1)[0] if motif else ""
    if debut in ("limite", "sans") or motif.startswith("sans crédit"):
        return base
    if motif.startswith("clé absente") or "introuvable" in motif:
        return base * 2
    return 0.0


def _limite_compte_s() -> float:
    """Secondes avant la remise à zéro du compte Claude si elle est connue (une heure au plus : il est alors retesté)."""
    import time

    try:
        from jarvis_core.brain import limite_usage

        a = limite_usage.jusqu_a()
    except Exception:  # noqa: BLE001 — la bascule ne dépend pas de ce suivi
        return 0.0
    return min(3600.0, max(0.0, a - time.time())) if a else 0.0


def est_action(outil: str, args: dict[str, Any] | None = None) -> bool:
    """Cet appel change-t-il quelque chose ? Au moindre doute, oui (une relève de trop vaut mieux qu'un double envoi)."""
    try:
        from jarvis_core.socle.registre import modules as M
        from jarvis_core.socle.securite import garde

        return garde.niveau_appel(outil, args) != M.LECTURE
    except Exception:  # noqa: BLE001 — registre illisible : prudence
        logger.warning("bascule · niveau de %s inconnu : compté comme action", outil, exc_info=True)
        return True


def phrase_coupe_apres_action(nom: str, actions: list[str]) -> str:
    """Ce qu'il dit quand le cerveau tombe après avoir agi : ce qui est parti, et qu'il ne l'a pas refait."""
    faits = ", ".join(dict.fromkeys(actions))
    return (f"J'ai lancé {faits}, puis {nom} a coupé. Je n'ai rien refait pour ne pas le faire deux fois : "
            "vérifie le résultat ou redemande-moi.")


class MoteurBascule(Moteur):
    """Une chaîne de cerveaux (``JARVIS_CHAINE``, ex. « claude,grok,codex ») : le premier disponible répond.

    Le motif d'une panne vient du code d'erreur de l'API (``motif_erreur_api``), plus du texte de la réponse. Un cerveau
    en limite, sans crédit ou sans clé est laissé de côté ``JARVIS_BASCULE_PAUSE`` secondes (15 min par défaut ; le
    double pour une clé absente) puis réessayé : Claude reprend la main tout seul quand sa limite tombe.
    """

    nom = "bascule"

    def __init__(self, *moteurs: Moteur) -> None:
        super().__init__()
        if not moteurs:
            raise ValueError("chaîne vide")
        self.moteurs: list[Moteur] = list(moteurs)
        self.capacites = self.moteurs[0].capacites
        self._ecarte: dict[str, tuple[float, str]] = {}      # nom → (jusqu'à quand, motif)
        self.dernier: str = ""                               # le cerveau qui a répondu au dernier tour

    # Compatibilité : la chaîne à deux s'écrivait principal / secours.
    @property
    def principal(self) -> Moteur:
        return self.moteurs[0]

    @property
    def secours(self) -> Moteur:
        return self.moteurs[1] if len(self.moteurs) > 1 else self.moteurs[0]

    @Moteur.on_tool.setter
    def on_tool(self, fn: RappelOutil | None) -> None:
        self._on_tool = fn
        for m in self.moteurs:
            m.on_tool = fn

    @Moteur.on_tool_result.setter
    def on_tool_result(self, fn: RappelResultat | None) -> None:
        self._on_tool_result = fn
        for m in self.moteurs:
            m.on_tool_result = fn

    def etat(self) -> list[dict[str, Any]]:
        """Pour le journal et l'interface : chaque cerveau, disponible ou écarté (jusqu'à quand, pourquoi)."""
        import time

        now = time.monotonic()
        out = []
        for m in self.moteurs:
            fin, motif = self._ecarte.get(m.nom, (0.0, ""))
            out.append({"nom": m.nom, "ecarte_s": max(0, round(fin - now)), "motif": motif if fin > now else ""})
        return out

    def _ecarter_compte_en_limite(self) -> None:
        """Le compte Claude déjà en limite (noté avant un redémarrage) : la suite de la chaîne prend, sans le retenter.
        La clé d'API a sa propre limite : elle n'est pas concernée."""
        import time

        now = time.monotonic()
        if (reste := _limite_compte_s()) and self._ecarte.get("claude", (0.0, ""))[0] <= now:
            self._ecarte["claude"] = (now + reste, "limite")

    async def repondre(self, demande: str, *, consigne: str) -> str:
        """Le premier cerveau disponible répond. Panne au milieu d'un tour : la relève reprend la demande, SAUF si une
        action est déjà partie (19/12, C1) : la rejouer ferait tout deux fois (message, appareil, rappel)."""
        actions: list[str] = []
        rappel = self._on_tool

        def suivre(nom: str, args: dict[str, Any]) -> None:
            if est_action(nom, args):
                actions.append(nom.rsplit("__", 1)[-1])
            if rappel is not None:
                rappel(nom, args)

        for m in self.moteurs:
            m.on_tool = suivre
        try:
            return await self._repondre(demande, consigne=consigne, actions=actions)
        finally:
            for m in self.moteurs:
                m.on_tool = rappel

    async def _repondre(self, demande: str, *, consigne: str, actions: list[str]) -> str:
        import time

        now = time.monotonic()
        self._ecarter_compte_en_limite()
        dispo = [m for m in self.moteurs if self._ecarte.get(m.nom, (0.0, ""))[0] <= now]
        if not dispo:                                   # tous écartés : on réessaie quand même, dans l'ordre
            dispo = list(self.moteurs)
        if local_seulement():
            dispo = [m for m in dispo if m.nom in MOTEURS_LOCAUX] or [m for m in self.moteurs if m.nom in MOTEURS_LOCAUX]
            if not dispo:
                logger.warning("bascule · local seulement, aucun cerveau local dans la chaîne : rien n'est envoyé")
                return AUCUN_LOCAL
        pannes: list[str] = []
        for i, moteur in enumerate(dispo):
            try:
                texte = await moteur.repondre(demande, consigne=consigne)
            except MoteurIndisponible as exc:
                motif = str(exc) or "bloqué"
                pause = _pause_s(motif)
                if moteur.nom == "claude" and motif.startswith("limite"):
                    pause = max(pause, _limite_compte_s())
                if pause:
                    self._ecarte[moteur.nom] = (time.monotonic() + pause, motif)
                suivant = dispo[i + 1].nom if i + 1 < len(dispo) else "personne"
                logger.warning("bascule · %s indisponible (%s)%s : %s prend ce tour", moteur.nom, motif,
                               f", écarté {pause / 60:.0f} min" if pause else "", suivant)
                pannes.append(f"{moteur.nom} : {motif}")
                if actions:
                    logger.warning("bascule · %s a coupé après %d action(s) : pas de relève, rien n'est rejoué",
                                   moteur.nom, len(actions))
                    self.dernier = ""
                    return phrase_coupe_apres_action(moteur.nom, actions)
                continue
            self._ecarte.pop(moteur.nom, None)
            if moteur.nom != self.dernier and self.dernier:
                logger.info("bascule · %s répond de nouveau à la place de %s", moteur.nom, self.dernier)
            self.dernier = moteur.nom
            try:
                from jarvis_core.surfaces import bridge as _br
                _c = cerveau_actif()
                _br.emit({"t": "env", "moteur": _c["nom"], "model": _c["modele"], "cerveau": _c["libelle"]})
            except Exception:
                pass
            return texte
        logger.warning("bascule · aucun cerveau ne répond (%s)", " ; ".join(pannes))
        self.dernier = ""
        return AUCUN_LOCAL if local_seulement() else AUCUN_CERVEAU

    async def interrompre(self) -> None:
        for m in self.moteurs:
            await m.interrompre()

    async def oublier(self) -> None:
        for m in self.moteurs:
            await m.oublier()


# ── routage §5.1 : local pour le simple, Claude pour le complexe ──────────────────────────────────────────────────
def routage_actif() -> bool:
    return os.environ.get("JARVIS_ROUTAGE_MOTEUR", "").strip() == "1"


# Un verbe d'action, un appareil, une donnée fraîche, la mémoire : il faut les outils de Jarvis → Claude.
_ACTION = re.compile(
    r"\b(ouvr\w*|ferm\w*|lanc\w*|mets|mettre|met|affich\w*|montr\w*|envo\w*|écri[st]\w*|appel\w*|rappel\w*|"
    r"cherch\w*|recherch\w*|trouv\w*|joue[rz]?|jouer|allum\w*|étein\w*|eteins|coup\w*|baiss\w*|mont[eé]\w*|"
    r"télécharg\w*|install\w*|déploi\w*|déploy\w*|crée[rz]?|créer|fais|faire|lis|lire|publi\w*|enregistr\w*|"
    r"retien\w*|note[rz]?|noter|programm\w*|réserv\w*|commande[rz]?|vérifi\w*|regarde[rz]?|scann\w*|clon\w*|"
    r"relanc\w*|redémarr\w*|arrêt\w*|passe[rz]?|range[rz]?|bascul\w*|connect\w*|calcul\w*|compar\w*|"
    r"open|launch|play|send|search|show|turn|set)\b"
    r"|\b(télé|tv|écran|caméra|camera|plex|netflix|youtube|whatsapp|mail|e-mail|courriel|agenda|calendrier|"
    r"météo|meteo|temps qu'il|heure|date|aujourd'hui|demain|hier|ce soir|actualité|news|prix|cours|bourse|"
    r"lumière|lumières|volume|musique|chanson|vidéo|film|épisode|série|fichier|dossier|projet|dépôt|code|"
    r"serveur|docker|terminal|bureau|fenêtre|interface|souviens|souvenir|mémoire|on a dit|j'ai dit|tu as dit|"
    r"rappelle|brief|maison|chauffage|porte|alarme|minuteur|timer|rendez-vous)\b",
    re.IGNORECASE,
)


def _phrase(demande: str) -> str:
    """La phrase dite (sans le contexte ajouté par Jarvis : persona, interlocuteur…)."""
    return demande.rsplit("L'utilisateur dit :", 1)[-1].strip()


def est_pure_conversation(demande: str) -> bool:
    if "Consigne interne" in demande[:600]:          # brief, retour d'outil, objet montré : outils requis
        return False
    phrase = _phrase(demande)
    if not phrase or len(phrase) > 200 or phrase.count("\n") > 1:
        return False
    return _ACTION.search(phrase) is None


def router(demande: str) -> str:
    """Nom du moteur pour cette demande : le moteur local pour la pure conversation, Claude pour tout le reste."""
    if not routage_actif():
        return _nom_principal()
    local = os.environ.get("JARVIS_MOTEUR_LOCAL", "opencode").strip().lower() or "opencode"
    if local not in _ADAPTATEURS or local == "claude":
        return "claude"
    return local if est_pure_conversation(demande) else "claude"


class MoteurRoute(Moteur):
    """Routage actif : chaque demande va au moteur choisi par ``router`` ; interrompre/oublier valent pour tous."""

    nom = "routage"
    capacites = Capacites(outils_jarvis=True, reprise_session=True)   # ce que garantit Claude, qui garde l'action

    def __init__(self, moteurs: dict[str, Moteur]) -> None:
        super().__init__()
        self.moteurs = moteurs

    @Moteur.on_tool.setter
    def on_tool(self, fn: RappelOutil | None) -> None:
        self._on_tool = fn
        for m in self.moteurs.values():
            m.on_tool = fn

    @Moteur.on_tool_result.setter
    def on_tool_result(self, fn: RappelResultat | None) -> None:
        self._on_tool_result = fn
        for m in self.moteurs.values():
            m.on_tool_result = fn

    async def repondre(self, demande: str, *, consigne: str) -> str:
        nom = router(demande)
        moteur = self.moteurs.get(nom) or self.moteurs["claude"]
        logger.info("routage · %s", moteur.nom)
        return await moteur.repondre(demande, consigne=consigne)

    async def interrompre(self) -> None:
        for m in self.moteurs.values():
            await m.interrompre()

    async def oublier(self) -> None:
        for m in self.moteurs.values():
            await m.oublier()


# ── choix du moteur ───────────────────────────────────────────────────────────────────────────────────────────────
_ADAPTATEURS: dict[str, type[Moteur]] = {
    "claude": MoteurClaude, "claude-api": MoteurClaudeApi, "grok": MoteurGrok, "mistral": MoteurMistral,
    "local": MoteurLocal, "opencode": MoteurOpencode, "gpt": MoteurOpenAI,
    "codex": MoteurCodex,
}
_INSTANCES: dict[str, Moteur] = {}
_AGENT_OMARCHY: list[str] = []          # lu une fois par processus (omarchy-default-agent sans paramètre)


def agent_omarchy() -> str:
    """L'agent par défaut d'Omarchy, en lecture seule (sans paramètre, le script ne fait qu'afficher le fichier)."""
    if _AGENT_OMARCHY:
        return _AGENT_OMARCHY[0]
    nom = ""
    exe = shutil.which("omarchy-default-agent")
    if exe:
        import subprocess

        try:
            r = subprocess.run([exe], capture_output=True, text=True, timeout=5, stdin=subprocess.DEVNULL)
            nom = (r.stdout or "").strip().splitlines()[0].strip().lower() if r.returncode == 0 and r.stdout.strip() else ""
        except Exception as exc:  # noqa: BLE001
            logger.info("omarchy-default-agent illisible (%s)", exc)
    _AGENT_OMARCHY.append(nom)
    return nom


def _nom_principal() -> str:
    voulu = os.environ.get("JARVIS_MOTEUR", "claude").strip().lower() or "claude"
    if voulu == "omarchy":
        agent = agent_omarchy()
        voulu = {"claude-code": "claude", "open-code": "opencode"}.get(agent, agent)
        if voulu not in _ADAPTATEURS:
            if agent:
                logger.info("agent Omarchy « %s » sans adaptateur : Claude", agent)
            return "claude"
    if voulu not in _ADAPTATEURS:
        logger.warning("JARVIS_MOTEUR=%s inconnu : Claude", voulu)
        return "claude"
    return voulu


def _instance(nom: str) -> Moteur:
    m = _INSTANCES.get(nom)
    if m is None:
        cls = _ADAPTATEURS[nom]
        m = cls() if issubclass(cls, MoteurClaude) else cls(repli=_instance("claude"))   # type: ignore[call-arg]
        _INSTANCES[nom] = m
    return m


def _instance_chaine(nom: str) -> Moteur:
    """Un maillon de chaîne : SANS repli propre (c'est la chaîne qui passe au suivant)."""
    cle = f"{nom}·chaine"
    m = _INSTANCES.get(cle)
    if m is None:
        if issubclass(_ADAPTATEURS[nom], MoteurClaude):
            m = _instance(nom)
        else:
            cls = _ADAPTATEURS[nom]
            m = cls(repli=None)                    # type: ignore[call-arg]
        _INSTANCES[cle] = m
    return m


def chaine_voulue(principal: str) -> list[str]:
    """Les cerveaux de la chaîne, dans l'ordre. ``JARVIS_CHAINE`` l'impose ; sinon le principal, puis Grok s'il a une
    clé, puis Claude s'il n'est pas déjà dedans. ``JARVIS_BASCULE=0`` : le principal seul."""
    if os.environ.get("JARVIS_BASCULE", "").strip() == "0":
        return [principal]
    brut = os.environ.get("JARVIS_CHAINE", "").strip().lower()
    if brut:
        noms: list[str] = []
        for n in re.split(r"[\s,;]+", brut):
            n = {"claude-code": "claude", "open-code": "opencode"}.get(n, n)
            if n == "omarchy":
                n = _nom_principal_omarchy()
            if n in _ADAPTATEURS and n not in noms:
                noms.append(n)
            elif n:
                logger.warning("JARVIS_CHAINE : « %s » inconnu, ignoré", n)
        if principal not in noms:
            noms.insert(0, principal)
        return noms
    noms = [principal]
    if principal != "grok" and cle_xai():
        noms.append("grok")
    # Claude ferme la chaîne quand il y a déjà une relève, ou derrière Grok (qui n'a pas de repli à lui). Un moteur en
    # ligne de commande seul garde son propre repli sur Claude : pas de chaîne pour lui.
    if "claude" not in noms and (len(noms) > 1 or principal == "grok"):
        noms.append("claude")
    return noms


def _nom_principal_omarchy() -> str:
    agent = agent_omarchy()
    nom = {"claude-code": "claude", "open-code": "opencode"}.get(agent, agent)
    return nom if nom in _ADAPTATEURS else ""


def choisir_moteur() -> Moteur:
    """Le moteur de Jarvis. Sans variable et sans clé xAI : ``MoteurClaude`` (AgentBrain inchangé).
    Local seulement : le cerveau local, avec les rappels du bureau du moteur habituel (l'interface voit ses outils)."""
    habituel = _moteur_habituel()
    if not local_seulement() or isinstance(habituel, MoteurBascule):
        return habituel  # la chaîne filtre elle-même ses maillons, tour par tour
    if "local-seul" not in _INSTANCES:
        _INSTANCES["local-seul"] = MoteurBascule(_instance_chaine("local"))
    local = _INSTANCES["local-seul"]
    local.on_tool, local.on_tool_result = habituel.on_tool, habituel.on_tool_result
    return local


def _moteur_habituel() -> Moteur:
    if routage_actif():
        cle = "routage"
        if cle not in _INSTANCES:
            noms = {"claude"}                         # Claude garde tout ce qui demande un outil
            local = os.environ.get("JARVIS_MOTEUR_LOCAL", "opencode").strip().lower() or "opencode"
            if local in _ADAPTATEURS and local != "grok":
                noms.add(local)
            _INSTANCES[cle] = MoteurRoute({n: _instance(n) for n in noms})
        return _INSTANCES[cle]
    principal = _nom_principal()
    noms = chaine_voulue(principal)
    if len(noms) == 1:
        return _instance(principal)
    if "bascule" not in _INSTANCES:
        _INSTANCES["bascule"] = MoteurBascule(*(_instance_chaine(n) for n in noms))
        logger.info("bascule · chaîne %s", " → ".join(noms))
    return _INSTANCES["bascule"]


def cerveau_actif() -> dict[str, str]:
    """Qui parle vraiment : ``nom`` (grok, mistral, claude…), ``modele`` et ``libelle`` pour l'interface.

    Ordre : dernier qui a répondu ; sinon premier maillon de la bascule encore disponible
    (Claude écarté → Grok s'affiche) ; sinon le principal.
    """
    import time as _time
    m = choisir_moteur()
    nom = getattr(m, "dernier", "") or ""
    # Après un redémarrage, « dernier » est vide : le fil dit encore qui a vraiment répondu
    # (Grok/Mistral se présentaient comme Claude faute de cette mémoire).
    if not nom or nom == "bascule":
        try:
            from jarvis_core.brain import fil as _fil
            for t in reversed(list(_fil.tours_recents(8) or [])):
                ori = str((t or {}).get("origine") or "")
                if ori.startswith("moteur:"):
                    nom = ori.split(":", 1)[1].strip()
                    break
        except Exception:
            pass
    if (not nom or nom == "bascule") and isinstance(m, MoteurBascule):
        now = _time.monotonic()
        m._ecarter_compte_en_limite()
        for x in m.moteurs:
            fin, _motif = m._ecarte.get(x.nom, (0.0, ""))
            if fin <= now:
                nom = x.nom
                break
    if not nom or nom == "bascule":
        nom = _nom_principal() or getattr(m, "nom", "") or "claude"
    if nom == "claude-api":
        modele = os.environ.get("JARVIS_AGENT_MODEL", "claude-opus-5-5")
        libelle = f"Claude API · {modele}"
    elif nom == "claude":
        modele = os.environ.get("JARVIS_AGENT_MODEL", "claude-opus-5-5")
        libelle = f"Claude · {modele}"
    elif nom == "grok":
        modele = os.environ.get("JARVIS_GROK_MODEL", "grok-4.7")
        libelle = f"Grok · {modele}"
    elif nom == "mistral":
        modele = os.environ.get("JARVIS_MISTRAL_MODEL", "mistral-medium-latest")
        libelle = f"Mistral · {modele}"
    elif nom == "gpt":
        modele = os.environ.get("JARVIS_OPENAI_MODEL", "").strip() or "modèle à choisir"
        libelle = f"GPT · {modele}"
    elif nom in ("local", "opencode", "codex", "omarchy"):
        modele = os.environ.get("JARVIS_LOCAL_MODEL") or os.environ.get("JARVIS_OPENCODE_MODEL") or nom
        libelle = f"{nom} · {modele}"
    else:
        modele, libelle = nom, nom
    return {"nom": nom, "modele": modele, "libelle": libelle}


def _oublier_choix() -> None:
    """Pour les tests : relire les variables et l'agent Omarchy au prochain ``choisir_moteur``."""
    _INSTANCES.clear()
    _AGENT_OMARCHY.clear()
