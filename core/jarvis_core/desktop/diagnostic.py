"""Diagnostic de Paramètres : le cerveau, la voix et l'écoute vérifiés d'un coup (4/11, repris de Cindy).

`POST /diagnostic` (reglages_http) → {"domaines": [{"id", "titre", "etat", "controles": [{nom, ok, detail}]}]}.
Chaque contrôle LIT, sans rien dépenser : aucun tour du modèle, aucune synthèse (le seul appel sortant est le test de
la clé ElevenLabs, une lecture gratuite du compte). `ok` vaut True, False, ou None (« sans objet » : réglé ainsi).

Le Jarvis de bureau s'y inscrit au démarrage (`brancher`) : le diagnostic lit son état vivant (micro ouvert, dernier
bloc lu, anti-écho, réveil) sans le toucher. Sans lui (tests, Core sans bureau), l'écoute dit « Jarvis de bureau absent ».
"""
from __future__ import annotations

import os
import shutil
import subprocess
import time
import weakref
from pathlib import Path
from typing import Any, Callable

_AGENT: Callable[[], Any] = lambda: None   # noqa: E731 — référence faible vers le DesktopAgent


def brancher(agent: Any) -> None:
    global _AGENT
    _AGENT = weakref.ref(agent)


def _c(nom: str, ok: bool | None, detail: str) -> dict[str, Any]:
    return {"nom": nom, "ok": ok, "detail": detail}


def _cmd(*argv: str, delai: float = 4.0) -> tuple[int, str]:
    try:
        r = subprocess.run(argv, capture_output=True, text=True, timeout=delai)
        return r.returncode, (r.stdout or r.stderr).strip()
    except (OSError, subprocess.SubprocessError):
        return 127, ""


def _reglage(cle: str) -> str:
    try:
        from jarvis_core.socle.config import config

        return str(config.get(cle) or "")
    except Exception:  # noqa: BLE001
        return ""


# ── cerveau ────────────────────────────────────────────────────────────────

def cerveau(*, identifiants: Path | None = None) -> list[dict[str, Any]]:
    from jarvis_core.socle.moteur._claude import claude_bin

    out = []
    binaire = claude_bin()
    code, version = _cmd(binaire, "--version") if Path(binaire).exists() or shutil.which(binaire) else (127, "")
    out.append(_c("Claude Code", code == 0, version.split("\n")[0][:60] if code == 0 else "introuvable"))
    cle = os.environ.get("ANTHROPIC_API_KEY", "").strip()
    # Jarvis ne passe que par la clé (_claude.sur_la_cle) : le compte Claude du poste ne compte pas ici.
    out.append(_c("Connexion", bool(cle), "clé d'API Anthropic" if cle else "clé d'API Anthropic absente"))
    modele = _reglage("cerveau.modele")
    out.append(_c("Modèle", True if modele else None, modele or "le défaut de Claude Code"))
    return out


# ── voix ───────────────────────────────────────────────────────────────────

def voix() -> list[dict[str, Any]]:
    from jarvis_core.socle.config import secrets

    out = []
    verdict = secrets.tester("ELEVENLABS_API_KEY")
    out.append(_c("Clé ElevenLabs", verdict == secrets.OK if verdict != secrets.ABSENTE else False, verdict))
    agent = _AGENT()
    cache = getattr(getattr(agent, "orch", None), "voice_cache", None) if agent is not None else None
    if cache is not None:
        st = cache.status() if hasattr(cache, "status") else {}
        out.append(_c("Banque de répliques", bool(st.get("available")), f"{st.get('clips', 0)} répliques, voix {st.get('voice', '?')}"))
    elif agent is not None:
        out.append(_c("Banque de répliques", False, "absente : synthèse seule"))
    code, sortie = _cmd("pactl", "get-default-sink")
    if code == 0 and sortie:
        _, muet = _cmd("pactl", "get-sink-mute", "@DEFAULT_SINK@")
        _, vol = _cmd("pactl", "get-sink-volume", "@DEFAULT_SINK@")
        pct = next((p for p in vol.replace("/", " ").split() if p.endswith("%")), "?")
        coupe = "yes" in muet.lower() or "oui" in muet.lower()
        out.append(_c("Sortie du son", not coupe, ("coupée" if coupe else f"volume {pct}")))
    else:
        out.append(_c("Sortie du son", False, "aucune sortie (PipeWire)"))
    return out


# ── écoute ─────────────────────────────────────────────────────────────────

def ecoute() -> list[dict[str, Any]]:
    agent = _AGENT()
    if agent is None:
        return [_c("Jarvis de bureau", False, "absent : personne n'écoute")]
    voix_pipecat = getattr(agent, "_voix_pipecat", None)
    if voix_pipecat is not None:
        return _ecoute_pipecat(voix_pipecat)
    out = []
    ouvert = bool(getattr(agent, "_mic_open", False))
    sante = getattr(agent, "_mic_health", None)
    if ouvert and sante is not None:
        age = time.monotonic() - float(getattr(sante, "last_read", 0.0))
        out.append(_c("Micro", age < 3, f"ouvert, dernier son lu il y a {age:.1f} s" if age < 3 else f"bloqué depuis {age:.0f} s"))
        out.append(_c("Signal", bool(getattr(sante, "alive", False)),
                      "le micro capte" if getattr(sante, "alive", False) else "silence numérique (micro muet ?)"))
    else:
        out.append(_c("Micro", False, "fermé"))
    try:
        aec = bool(agent._aec)  # noqa: SLF001
    except Exception:  # noqa: BLE001
        aec = False
    out.append(_c("Anti-écho", aec, "micro sans écho" if aec else "micro brut (sa voix repasse dans le micro)"))
    reveil = bool(getattr(agent, "wake_enabled", False))
    out.append(_c("Réveil « Jarvis »", True if reveil else None, "actif" if reveil else "coupé (muet)"))
    micro = _reglage("ecoute.micro")
    out.append(_c("Micro choisi", True, micro or "celui du système"))
    return out


def _ecoute_pipecat(voix: Any) -> list[dict[str, Any]]:
    """voix.moteur = pipecat : le Core n'ouvre pas le micro, c'est le service à part (jarvis-voix-pipecat) qui écoute.
    On regarde donc la prise de la voix, et le flux de capture du service dans PipeWire (sur quelle source il écoute)."""
    out = []
    connectee = bool(getattr(voix, "connectee", False))
    out.append(_c("Voix Pipecat", connectee,
                  f"reliée au Core, état « {getattr(voix, 'etat_voix', '?')} »" if connectee
                  else "pas reliée : service jarvis-voix-pipecat arrêté ?"))
    source_ids: list[str] = []
    code, sortie = _cmd("pactl", "list", "source-outputs")
    if code == 0:
        bloc = ""
        for ligne in [*sortie.splitlines(), "Source Output #fin"]:
            if ligne.startswith("Source Output #"):
                if "alsa_capture.python" in bloc or "pipecat" in bloc.lower():
                    source_ids += [m.split(":", 1)[1].strip() for m in bloc.splitlines() if m.strip().startswith("Source:")]
                bloc = ""
            bloc += ligne + "\n"
    noms: dict[str, str] = {}
    code2, sources = _cmd("pactl", "list", "short", "sources")
    if code2 == 0:
        noms = {c.split("\t")[0]: c.split("\t")[1] for c in sources.splitlines() if "\t" in c}
    ecoutees = [noms.get(i, i) for i in source_ids]
    out.append(_c("Micro", bool(ecoutees), ("ouvert par la voix Pipecat : " + ", ".join(ecoutees)) if ecoutees
                  else "aucun flux de capture de la voix Pipecat"))
    aec = any("aec" in s for s in ecoutees)
    out.append(_c("Anti-écho", aec, "micro sans écho" if aec else "micro brut (sa voix repasse dans le micro)"))
    out.append(_c("Réveil « Jarvis »", None, "raccourci et orbe (pas de mot de réveil en mode Pipecat)"))
    micro = _reglage("ecoute.micro")
    out.append(_c("Micro choisi", True, micro or "celui du système"))
    return out


DOMAINES: tuple[tuple[str, str, Callable[[], list[dict[str, Any]]]], ...] = (
    ("cerveau", "Cerveau", cerveau), ("voix", "Voix", voix), ("ecoute", "Écoute", ecoute))


def diagnostiquer(seulement: str = "") -> dict[str, Any]:
    domaines = []
    for id_, titre, f in DOMAINES:
        if seulement and id_ != seulement:
            continue
        t0 = time.monotonic()
        try:
            controles = f()
        except Exception as exc:  # noqa: BLE001 — un domaine en erreur se dit, il n'arrête pas les autres
            controles = [_c("Diagnostic", False, f"erreur : {type(exc).__name__}")]
        oks = [c["ok"] for c in controles if c["ok"] is not None]
        etat = "ok" if all(oks) else "dégradé" if any(oks) else "en panne"
        domaines.append({"id": id_, "titre": titre, "etat": etat, "controles": controles,
                         "ms": round((time.monotonic() - t0) * 1000)})
    return {"domaines": domaines, "quand": time.time()}
