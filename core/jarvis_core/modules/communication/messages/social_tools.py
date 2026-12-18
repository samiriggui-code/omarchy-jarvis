"""Réseaux sociaux (Facebook, LinkedIn, YouTube) : publier les vidéos du propriétaire, avec son accord.

Pas d'API ni de mot de passe : le navigateur de Jarvis (profil gardé) est connecté UNE
fois par le propriétaire lui-même ; Jarvis prépare ensuite le post (vidéo + texte), le
relit à voix haute, et ne clique « Publier » qu'après un « oui » explicite (garde-fou du
navigateur : accord vérifié par le Core, `owner_gate`).
"""
from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any

from claude_agent_sdk import tool

from jarvis_core.socle.util._proc import _child, _text

VIDEO_DIRS = [Path.home() / d for d in ("Vidéos", "Videos", "Images", "Pictures")]
_EXT = {".mp4", ".mov", ".webm", ".mkv", ".m4v", ".jpg", ".jpeg", ".png", ".webp", ".gif"}
_VIDEO = {".mp4", ".mov", ".webm", ".mkv", ".m4v"}
SITES = {
    "facebook": ("Facebook", "https://www.facebook.com/", "https://www.facebook.com/"),
    "linkedin": ("LinkedIn", "https://www.linkedin.com/login", "https://www.linkedin.com/feed/?shareActive=true"),
    # YouTube Studio : « Créer » → « Importer des vidéos » → fichier → titre, description → visibilité → Publier
    "youtube": ("YouTube", "https://accounts.google.com/ServiceLogin?service=youtube&continue=https://studio.youtube.com/",
                "https://studio.youtube.com/"),
}


def _videos(n: int = 8) -> list[dict[str, Any]]:
    files = [f for d in VIDEO_DIRS if d.is_dir() for f in d.rglob("*") if f.suffix.lower() in _EXT and f.is_file()]
    files.sort(key=lambda f: f.stat().st_mtime, reverse=True)
    return [{"fichier": str(f), "nom": f.stem, "type": "vidéo" if f.suffix.lower() in _VIDEO else "image",
             "taille_mo": round(f.stat().st_size / 1e6, 1),
             "date": time.strftime("%d/%m %H:%M", time.localtime(f.stat().st_mtime))} for f in files[:n]]


@tool(
    "social",
    __import__("jarvis_core.socle.config.foyer", fromlist=["fill"]).fill(
    "Réseaux sociaux de %OWNER% (Facebook, LinkedIn, YouTube). Sur YouTube (Studio) : bouton « Créer » → « Importer des vidéos » → upload de la vidéo → titre et description que TU rédiges → visibilité (demande-lui : privée, non répertoriée ou publique ; par défaut non répertoriée) → « Publier » seulement après son oui. action : login = ouvre le site dans ton navigateur pour que "
    "%OWNER% se connecte LUI-MÊME (déjà fait : ses comptes sont reliés) ; videos = ses dernières vidéos et images "
    "(~/Videos, ~/Pictures) prêtes à publier ; post = prépare une publication de TOUT TYPE (`platform`, `text` = le "
    "message que TU rédiges, sobre et accrocheur, sans données privées ; `video` = chemin d'une vidéo OU d'une image, "
    "facultatif : sans média, c'est un post texte) : ouvre l'éditeur, puis avec browser : read → (si média : clique "
    "« Photo/vidéo » ou « Ajouter un média » → upload `path`) → fill du texte → RELIS le texte à voix haute et "
    "demande « je publie ? » → click « Publier » seulement après son oui dit à voix haute (rappelle avec les mêmes paramètres)."),
    {"type": "object", "properties": {
        "action": {"type": "string", "enum": ["login", "videos", "post"]},
        "platform": {"type": "string", "enum": ["facebook", "linkedin", "youtube"]},
        "video": {"type": "string"}, "text": {"type": "string"}},
     "required": ["action"], "additionalProperties": False},
)
async def social(a: dict[str, Any]) -> dict[str, Any]:
    from jarvis_core.socle.util import ui_hook
    from jarvis_core.modules.bureau.mains.browser_tools import browser

    if _child():
        return _text("c'est un enfant qui parle : les réseaux sociaux attendront papa ou maman.", error=True)
    act = a["action"]
    if act == "videos":
        vids = _videos()
        ui_hook.show("social", videos=vids)
        return _text(json.dumps(vids, ensure_ascii=False) if vids else "aucune vidéo ni image dans ~/Videos ou ~/Pictures")
    plat = str(a.get("platform") or "")
    if plat not in SITES:
        return _text("platform : facebook, linkedin ou youtube", error=True)
    name, login_url, compose_url = SITES[plat]
    if act == "login":
        # Google, Facebook et LinkedIn refusent la connexion dans un navigateur PILOTÉ : on ouvre un Chromium
        # normal sur le profil de Jarvis ; une fois connecté et la fenêtre fermée, Jarvis réutilise la session.
        from jarvis_core.socle.util._proc import _spawn
        from jarvis_core.modules.bureau.mains.browser_tools import PROFILE, _state

        if _state.get("ctx") is not None:
            try:
                await _state["ctx"].close()
            except Exception:  # noqa: BLE001
                pass
            _state.update(ctx=None, page=None)
        _spawn("uwsm-app", "--", "chromium", f"--user-data-dir={PROFILE}", "--new-window", login_url)
        return _text(f"{name} est ouvert dans un Chromium normal (les réseaux refusent les navigateurs pilotés) : "
                     "dis-lui de se connecter lui-même avec son e-mail et son mot de passe, puis de FERMER cette "
                     "fenêtre — ensuite tu pourras publier pour lui.")
    video = str(a.get("video") or "")
    if video and not Path(video).expanduser().is_file():
        return _text(f"média introuvable : {video} (action videos pour la liste)", error=True)
    ui_hook.show("social", videos=_videos(), post={"plateforme": name, "video": Path(video).name if video else "",
                                                  "texte": str(a.get("text") or "")})
    import subprocess

    from jarvis_core.modules.bureau.mains.browser_tools import PROFILE

    if subprocess.run(["pgrep", "-f", f"user-data-dir={PROFILE}"], capture_output=True).returncode == 0 and \
            subprocess.run(["pgrep", "-f", "remote-debugging-pipe"], capture_output=True).returncode != 0:
        return _text("la fenêtre de connexion est encore ouverte : demande-lui de la fermer, puis recommence.")
    res = await browser.handler({"action": "open", "url": compose_url})
    page = str(res.get("content", [{}])[0].get("text", ""))[:3000]
    if "login" in page.lower() and ("password" in page.lower() or "mot de passe" in page.lower()):
        return _text(f"{name} demande une connexion : propose-lui de se connecter (action login).")
    steps = f"bouton média → upload {video} → " if video else ""
    return _text(f"éditeur de {name} ouvert. Suis les étapes : read → {steps}fill du texte → "
                 "relis à voix haute → « je publie ? » → click Publier après son oui dit à voix haute (le Core le vérifie).\n" + page)


SOCIAL_TOOLS = [social]

__all__ = ["SOCIAL_TOOLS"]
