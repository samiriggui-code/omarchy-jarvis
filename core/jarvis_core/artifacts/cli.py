"""jarvis artifact — ligne de commande des artefacts.

  new "<demande>" [--open]        génère un artefact (Claude) et publie v1
  edit <id> "<modif>" [--open]    renvoie la version actuelle au modèle, publie v<n+1>
  publish <fichier.html> [--id ID] [--title T] [--caps db,ask]   publie un HTML écrit à la main
  list                            artefacts, du plus récent au plus ancien
  open <id>                       fenêtre Chromium --app (démarre le serveur si besoin)
  log [id]                        derniers appels de capacité (journal)
  serve                           serveur local (service jarvis-artifacts)
"""
from __future__ import annotations

import argparse
import asyncio
import json
import os
import shutil
import socket
import subprocess
import sys
import time
from pathlib import Path


def _load_env() -> None:
    try:
        from dotenv import load_dotenv

        load_dotenv(Path(__file__).resolve().parents[2] / ".env")
    except ImportError:
        pass
    from jarvis_core.socle.config import config
    from jarvis_core.socle.config import secrets      # comme le Core : le TOML et le trousseau font foi

    config.appliquer()
    secrets.appliquer()


def _server_up() -> bool:
    from .server import port

    with socket.socket() as s:
        s.settimeout(0.5)
        return s.connect_ex(("127.0.0.1", port())) == 0


def ensure_server() -> None:
    if _server_up():
        return
    subprocess.run(["systemctl", "--user", "start", "jarvis-artifacts.service"], capture_output=True)
    for _ in range(30):
        if _server_up():
            return
        time.sleep(0.2)
    raise SystemExit("serveur d'artefacts injoignable (systemctl --user status jarvis-artifacts)")


def open_window(artifact_id: str) -> None:
    from . import store
    from .server import shell_url

    if store.load(artifact_id) is None:
        raise SystemExit("artefact introuvable")
    ensure_server()
    browser = os.environ.get("JARVIS_ARTIFACT_BROWSER") or next(
        (b for b in ("chromium", "chromium-browser", "google-chrome-stable") if shutil.which(b)), None)
    if not browser:
        raise SystemExit("Chromium introuvable")
    # Profil à part : les artefacts ne voient ni les cookies ni les sessions du navigateur habituel.
    profile = Path.home() / ".local/share/jarvis/artifacts-browser"
    subprocess.Popen(
        [browser, f"--app={shell_url(artifact_id)}", f"--user-data-dir={profile}", "--no-first-run",
         "--no-default-browser-check", "--ozone-platform-hint=auto"],
        stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True,
    )


def _print_result(res: dict) -> None:
    from .server import shell_url

    print(f"{res['id']} · v{res['version']} · {res['title']}")
    print(f"  {shell_url(res['id'])}")
    print(f"  capacités : {', '.join(res['capabilities']) or 'aucune'}")
    for w in res.get("warnings") or []:
        print(f"  ⚠ {w}")


def main(argv: list[str] | None = None) -> int:
    _load_env()
    p = argparse.ArgumentParser(prog="jarvis artifact")
    sub = p.add_subparsers(dest="cmd", required=True)
    n = sub.add_parser("new")
    n.add_argument("request")
    n.add_argument("--open", action="store_true")
    e = sub.add_parser("edit")
    e.add_argument("id")
    e.add_argument("request")
    e.add_argument("--open", action="store_true")
    pb = sub.add_parser("publish")
    pb.add_argument("file")
    pb.add_argument("--id")
    pb.add_argument("--title", default="")
    pb.add_argument("--caps", default="")
    sub.add_parser("list")
    o = sub.add_parser("open")
    o.add_argument("id")
    lg = sub.add_parser("log")
    lg.add_argument("id", nargs="?")
    sub.add_parser("serve")
    a = p.parse_args(argv)

    from . import generate, store

    try:
        if a.cmd == "serve":
            import logging

            logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(message)s")
            from .server import serve

            serve()
            return 0
        if a.cmd == "new":
            res = asyncio.run(generate.new(a.request))
            _print_result(res)
            if a.open:
                open_window(res["id"])
        elif a.cmd == "edit":
            res = asyncio.run(generate.edit(a.id, a.request))
            _print_result(res)
            if a.open:
                open_window(a.id)
        elif a.cmd == "publish":
            page = Path(a.file).read_text(encoding="utf-8")
            caps = [c for c in a.caps.split(",") if c] or generate.resolve_capabilities([], page)
            meta = (store.publish(a.id, page, capabilities=caps, title=a.title or None) if a.id
                    else store.create(title=a.title or Path(a.file).stem, description="", capabilities=caps, html=page))
            _print_result({"id": meta["id"], "version": meta["current"], "title": meta["title"],
                           "capabilities": meta["capabilities"], "warnings": generate.lint(page)})
        elif a.cmd == "list":
            for m in store.list_all():
                print(f"{m['id']}  v{m['current']:<3} {m['title']}  [{', '.join(m['capabilities'])}]")
        elif a.cmd == "open":
            open_window(a.id)
        elif a.cmd == "log":
            from .capabilities import Audit

            for r in Audit(store.root() / "_audit.sqlite").recent(a.id):
                print(json.dumps(r, ensure_ascii=False))
    except (store.StoreError, generate.GenerationError) as exc:
        print(f"erreur : {exc}", file=sys.stderr)
        return 1
    except Exception as exc:  # noqa: BLE001
        from .capabilities import CapabilityError

        if isinstance(exc, CapabilityError):
            print(f"erreur : {exc}", file=sys.stderr)
            return 1
        raise
    return 0
