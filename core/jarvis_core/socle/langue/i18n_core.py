"""Traduction à la volée du contenu des fenêtres quand Jarvis parle anglais (Friday).

Les libellés fixes de l'interface sont traduits par son dictionnaire (public/i18n-en.json) ; ici, le CONTENU envoyé par
le Core (capacités, exemples, descriptions…) : chaque texte français est traduit une fois par Claude (CLI, abonnement),
puis gardé dans ~/.local/state/jarvis/i18n-en.json — la 2e fois, c'est instantané. Un texte pas encore en cache est
traduit en arrière-plan puis la scène est ré-émise (jamais d'attente bloquante).
"""
from __future__ import annotations

import json
import logging
import os
import re
import shutil
import subprocess
import threading
from pathlib import Path
from typing import Any, Callable

logger = logging.getLogger("jarvis.i18n")
CACHE = Path.home() / ".local/state/jarvis/i18n-en.json"
_lock = threading.Lock()
_cache: dict[str, str] | None = None
_pending: set[str] = set()
_FR = re.compile(r"[àâçéèêëîïôûùüœ]|\b(?:le|la|les|des|du|un|une|et|ou|est|pour|dans|sur|avec|vous|je|nous|mes|vos|votre|ton|ta|tes|"
                 r"qui|que|pas|plus|aux|au|en|ce|cette|ces|il|elle|mets|lance|allume|éteins|ouvre|montre|dis|fais|cherche|"
                 r"quel|quelle|quels|comment|combien|où|mon|ma)\b", re.I)


def _load() -> dict[str, str]:
    global _cache
    if _cache is None:
        try:
            _cache = json.loads(CACHE.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            _cache = {}
    return _cache


def _save() -> None:
    CACHE.parent.mkdir(parents=True, exist_ok=True)
    CACHE.write_text(json.dumps(_cache or {}, ensure_ascii=False, indent=0), encoding="utf-8")


def french(s: str) -> bool:
    s = s.strip()
    if len(s) < 3 or re.match(r"^(https?://|/|[#.\d])", s) or re.fullmatch(r"[\w.\-:/%]+", s) and not _FR.search(s):
        return False
    return bool(_FR.search(s))


def translate_batch(strings: list[str], model: str = "sonnet") -> dict[str, str]:
    """FR → EN pour une liste de textes, en UN appel à Claude (CLI, sans outils ni connecteurs)."""
    if not strings:
        return {}
    claude = shutil.which("claude") or str(Path.home() / ".local/share/mise/installs/claude/latest/claude")
    prompt = ("Translate these French UI texts into natural English, as for a polished voice-assistant interface. Keep brand and "
              "proper names (Jarvis, Plex, Netflix, Home Assistant, Omarchy, Hyprland, VS Code…), numbers, emojis, punctuation and "
              "any {placeholders}. Keep the tone (imperative examples stay imperative). Answer with ONLY a JSON array of strings, "
              "same length and same order as the input.\n" + json.dumps(strings, ensure_ascii=False))
    from jarvis_core.socle.moteur._claude import cle_ou_compte

    env = {**os.environ, "ENABLE_CLAUDEAI_MCP_SERVERS": "false", **cle_ou_compte()}
    env.pop("ELECTRON_RUN_AS_NODE", None)
    out = subprocess.run([claude, "-p", "--model", model, "--output-format", "text", "--strict-mcp-config",
                          "--permission-mode", "dontAsk"], input=prompt, capture_output=True, text=True, timeout=180, env=env)
    m = re.search(r"\[.*\]", out.stdout, re.S) if out.returncode == 0 else None
    arr = json.loads(m.group(0)) if m else []
    if len(arr) != len(strings):
        from jarvis_core.socle.moteur import releve

        if releve.fournisseurs():                    # Claude en limite ou clé refusée : Grok, puis Mistral
            arr = releve.tableau_json(releve.completer(prompt))
    if len(arr) != len(strings):
        raise ValueError(f"traduction : {len(arr)} réponses pour {len(strings)} textes")
    return {a: str(b) for a, b in zip(strings, arr)}


def warm(strings: list[str]) -> int:
    """Traduit (par lots) tout ce qui manque au cache ; rend le nombre de textes ajoutés."""
    c = _load()
    todo = sorted({s.strip() for s in strings if french(s) and s.strip() not in c})
    added = 0
    for i in range(0, len(todo), 60):
        chunk = todo[i:i + 60]
        try:
            res = translate_batch(chunk)
        except Exception as exc:  # noqa: BLE001
            logger.warning("traduction impossible (%d textes) : %s", len(chunk), exc)
            continue
        with _lock:
            c.update(res)
            _save()
        added += len(res)
    return added


def warm_async(strings: list[str]) -> None:
    """`warm` en arrière-plan (jamais bloquant)."""
    todo = [s for s in strings if s and french(s) and s.strip() not in _load()]
    if todo:
        threading.Thread(target=lambda: warm(todo), daemon=True).start()


def _walk(obj: Any, fn: Callable[[str], str]) -> Any:
    if isinstance(obj, str):
        return fn(obj)
    if isinstance(obj, list):
        return [_walk(x, fn) for x in obj]
    if isinstance(obj, dict):
        return {k: _walk(v, fn) for k, v in obj.items()}
    return obj


def strings_in(obj: Any) -> list[str]:
    found: list[str] = []
    _walk(obj, lambda s: (found.append(s), s)[1])
    return found


def translate_data(data: dict[str, Any], refresh: Callable[[], None] | None = None) -> dict[str, Any]:
    """Texte déjà en cache → anglais tout de suite ; le reste est traduit en arrière-plan puis `refresh()` ré-émet la scène."""
    c = _load()
    missing = {s.strip() for s in strings_in(data) if french(s) and s.strip() not in c and s.strip() not in _pending}
    if missing and refresh is not None:
        _pending.update(missing)

        def work() -> None:
            try:
                warm(sorted(missing))
            finally:
                _pending.difference_update(missing)
            try:
                refresh()
            except Exception:  # noqa: BLE001
                pass

        threading.Thread(target=work, daemon=True).start()
    return _walk(data, lambda s: c.get(s.strip(), s) if french(s) else s)
