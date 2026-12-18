"""Les applis de bureau courantes, dans l'interface : moniteur système, Docker, sécurité, lecteur vidéo / audio.

Tout est en lecture seule (aucune commande qui modifie la machine) et s'affiche avec les composants de
display_tools : chiffres clés, graphique, tableau, terminal, lecteur avec liste de lecture.
"""
from __future__ import annotations

import asyncio
import json
import re
import time
from pathlib import Path
from typing import Any

from claude_agent_sdk import tool

from jarvis_core.socle.util._proc import _run, _text
from jarvis_core.modules.corps.interface.display_tools import _local

_live: dict[str, asyncio.Task] = {}        # un seul affichage en direct par appli


def _show(title: str, panels: list[dict[str, Any]], subtitle: str = "", live: str = "") -> None:
    from jarvis_core.socle.util import ui_hook

    ui_hook.show("display", title=title, subtitle=subtitle, mode="replace", panels=panels, live=live)


def _open_ui() -> None:
    from jarvis_core.socle.util import ui_hook

    if ui_hook.emit is not None:
        ui_hook.emit({"t": "ui_cmd", "cmd": "open"})


def _stop_live(keep: str = "") -> None:
    for k, t in list(_live.items()):
        if k != keep:
            t.cancel()
            _live.pop(k, None)


# ── moniteur système ─────────────────────────────────────────────────────────────
def _sys_snapshot(hist: list[float]) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    import psutil

    cpu = psutil.cpu_percent(interval=None)
    hist.append(round(cpu, 1))
    del hist[:-30]
    mem, disk = psutil.virtual_memory(), psutil.disk_usage(str(Path.home()))
    temps = psutil.sensors_temperatures().get("coretemp") or []
    temp = max((t.current for t in temps), default=None)
    procs = []
    for p in psutil.process_iter(["name", "cpu_percent", "memory_info"]):
        try:
            procs.append((p.info["cpu_percent"] or 0.0, (p.info["memory_info"].rss if p.info["memory_info"] else 0), p.info["name"]))
        except Exception:  # noqa: BLE001
            continue
    procs.sort(reverse=True)
    stats = [{"label": "Processeur", "value": f"{cpu:.0f}", "unit": "%"},
             {"label": "Mémoire", "value": f"{mem.used / 2**30:.1f}", "unit": f"/ {mem.total / 2**30:.0f} Go"},
             {"label": "Disque", "value": f"{disk.percent:.0f}", "unit": f"% de {disk.total / 2**30:.0f} Go"}]
    if temp is not None:
        stats.append({"label": "Température", "value": f"{temp:.0f}", "unit": "°C"})
    stats.append({"label": "Allumé depuis", "value": f"{(time.time() - psutil.boot_time()) / 3600:.1f}", "unit": "h"})
    panels = [
        {"type": "stats", "title": "Système", "subtitle": "en direct", "zone": "L", "items": stats},
        {"type": "chart", "title": "Processeur", "subtitle": "dernière minute", "zone": "R", "kind": "line",
         "labels": [""] * len(hist), "series": [{"name": "CPU %", "values": hist}]},
        {"type": "table", "title": "Ce qui consomme", "zone": "B", "columns": ["Programme", "CPU %", "Mémoire"],
         "rows": [[n, f"{c:.0f}", f"{m / 2**20:.0f} Mo"] for c, m, n in procs[:8]]},
    ]
    summary = {"cpu": cpu, "memoire_go": round(mem.used / 2**30, 1), "memoire_totale_go": round(mem.total / 2**30),
               "disque_pct": disk.percent, "temperature": temp,
               "gros_consommateurs": [n for _, _, n in procs[:4]]}
    return panels, summary


def _etat_texte() -> str:
    """L'état du PC en une ligne (l'ancien outil `system_status`) : CPU, RAM, disque, uptime, batterie."""
    import psutil

    vm = psutil.virtual_memory()
    du = psutil.disk_usage(str(Path.home()))
    parts = [
        f"CPU {psutil.cpu_percent(interval=0.3):.0f}%",
        f"RAM {vm.used / 2**30:.1f}/{vm.total / 2**30:.1f} Go",
        f"disque {du.percent:.0f}% utilisé",
        f"uptime {int((time.time() - psutil.boot_time()) // 3600)} h",
    ]
    bat = psutil.sensors_battery() if hasattr(psutil, "sensors_battery") else None
    if bat is not None:
        parts.append(f"batterie {bat.percent:.0f}%{' (secteur)' if bat.power_plugged else ''}")
    return " · ".join(parts)


@tool(
    "system_monitor",
    "Moniteur système dans l'interface, façon btop : processeur (courbe en direct), mémoire, disque, température, "
    "programmes qui consomment le plus. « Comment va l'ordi ? », « qu'est-ce qui rame ? », « ouvre le moniteur ». "
    "Reste en direct `seconds` secondes (défaut 60). `ecran` false = l'état du PC en une ligne, sans rien afficher "
    "(CPU, RAM, disque, batterie, uptime) : pour un diagnostic rapide ou un dialogue.",
    {"type": "object", "properties": {"seconds": {"type": "integer"}, "ecran": {"type": "boolean"}}, "additionalProperties": False},
)
async def system_monitor(a: dict[str, Any]) -> dict[str, Any]:
    if a.get("ecran") is False:            # l'ancien system_status : texte seul, rien à l'écran
        from jarvis_core.brain.voix import cue

        cue("diag_start")                  # « Diagnostic système en cours. »
        return _text(await asyncio.to_thread(_etat_texte))
    import psutil

    psutil.cpu_percent(interval=None)
    hist: list[float] = []
    await asyncio.sleep(0.5)
    panels, summary = _sys_snapshot(hist)
    _open_ui()
    _show("Moniteur système", panels, live="sysmon")
    secs = max(10, min(int(a.get("seconds") or 60), 600))

    async def loop() -> None:
        for _ in range(secs // 2):
            await asyncio.sleep(2)
            _show("Moniteur système", _sys_snapshot(hist)[0], live="sysmon")

    _stop_live()
    _live["sysmon"] = asyncio.ensure_future(loop())
    return _text(json.dumps(summary, ensure_ascii=False) + " — en direct à l'écran ; résume en une ou deux phrases.")


# ── Docker ───────────────────────────────────────────────────────────────────────
@tool(
    "docker_view",
    "Docker dans l'interface, façon lazydocker (lecture seule) : action overview = conteneurs (état, image, ports, "
    "processeur, mémoire), images et volumes ; logs = les dernières lignes du journal d'un conteneur (`name`).",
    {"type": "object", "properties": {"action": {"type": "string", "enum": ["overview", "logs"]}, "name": {"type": "string"}},
     "required": ["action"], "additionalProperties": False},
)
async def docker_view(a: dict[str, Any]) -> dict[str, Any]:
    _stop_live()
    if a["action"] == "logs":
        name = str(a.get("name") or "")
        if not re.fullmatch(r"[A-Za-z0-9_.-]{1,64}", name):
            return _text("nom de conteneur invalide", error=True)
        code, out = await _run("docker", "logs", "--tail", "80", name, timeout=15, limit=20000)
        if code:
            return _text(f"conteneur introuvable : {out.strip()[:200]}", error=True)
        lines = out.splitlines()[-80:]
        _open_ui()
        _show(f"Docker · {name}", [{"type": "terminal", "title": f"Journal · {name}", "subtitle": "80 dernières lignes",
                                    "zone": "R", "lines": lines}])
        return _text("\n".join(lines[-15:]))
    code, ps = await _run("docker", "ps", "-a", "--format", "{{json .}}", timeout=15, limit=50000)
    if code:
        return _text(f"Docker ne répond pas : {ps.strip()[:200]}", error=True)
    cont = [json.loads(l) for l in ps.splitlines() if l.strip().startswith("{")]
    _, st = await _run("docker", "stats", "--no-stream", "--format", "{{json .}}", timeout=20, limit=50000)
    stats = {s.get("Name"): s for s in (json.loads(l) for l in st.splitlines() if l.strip().startswith("{"))}
    _, im = await _run("docker", "images", "--format", "{{.Repository}}:{{.Tag}} {{.Size}}", timeout=15)
    _, vo = await _run("docker", "volume", "ls", "-q", timeout=15)
    rows = []
    for c in cont:
        s = stats.get(c.get("Names"), {})
        rows.append([c.get("Names"), ("● " if c.get("State") == "running" else "○ ") + str(c.get("Status")), c.get("Image"),
                     (c.get("Ports") or "—")[:40], s.get("CPUPerc", "—"), (s.get("MemUsage") or "—").split(" / ")[0]])
    running = sum(1 for c in cont if c.get("State") == "running")
    images = [l for l in im.splitlines() if l.strip()]
    _open_ui()
    _show("Docker", [
        {"type": "stats", "title": "Vue d'ensemble", "zone": "L", "items": [
            {"label": "Conteneurs actifs", "value": running, "unit": f"/ {len(cont)}"},
            {"label": "Images", "value": len(images)}, {"label": "Volumes", "value": len([v for v in vo.splitlines() if v.strip()])}]},
        {"type": "table", "title": "Conteneurs", "zone": "R", "columns": ["Nom", "État", "Image", "Ports", "CPU", "Mémoire"], "rows": rows},
        {"type": "list", "title": "Images", "zone": "B", "items": images[:12]},
    ])
    return _text(json.dumps({"actifs": running, "total": len(cont), "conteneurs": [r[:3] for r in rows]}, ensure_ascii=False))


# ── sécurité ─────────────────────────────────────────────────────────────────────
@tool(
    "security_check",
    "Bilan de sécurité de l'ordinateur dans l'interface (lecture seule) : pare-feu, ports ouverts au réseau, "
    "accès SSH, chiffrement du disque, mises à jour en attente, dernières connexions, échecs de mot de passe sudo, "
    "conteneurs exposés. « L'ordi est-il sécurisé ? », « bilan sécurité ». Résume ce qui va et ce qui est à faire.",
    {"type": "object", "properties": {}, "additionalProperties": False},
)
async def security_check(_: dict[str, Any]) -> dict[str, Any]:
    from jarvis_core.brain.voix import cue

    cue("diag_start")
    _stop_live()
    checks: list[dict[str, Any]] = []

    def add(label: str, ok: bool | None, detail: str) -> None:
        checks.append({"label": f"{label} — {detail}", "done": ok})

    _, fw = await _run("systemctl", "is-active", "ufw", timeout=5)
    add("Pare-feu", fw.strip() == "active", "actif" if fw.strip() == "active" else "INACTIF")
    _, ssh = await _run("systemctl", "is-active", "sshd", timeout=5)
    add("Accès SSH", ssh.strip() != "active", "fermé" if ssh.strip() != "active" else "ouvert (vérifie qu'il le faut)")
    _, ss = await _run("ss", "-ltnH", timeout=5, limit=20000)
    exposed = sorted({m.group(2) for m in (re.match(r"\S+\s+\S+\s+\S+\s+(\S+):(\d+)", l) for l in ss.splitlines())
                      if m and not m.group(1).startswith(("127.", "[::1]", "::1"))}, key=int)
    add("Ports ouverts au réseau", len(exposed) <= 3, f"{len(exposed)} ({', '.join(exposed[:8]) or 'aucun'})")
    _, lsblk = await _run("lsblk", "-o", "TYPE", "-n", timeout=5)
    add("Disque chiffré", "crypt" in lsblk, "oui (LUKS)" if "crypt" in lsblk else "non")
    _, upd = await _run("checkupdates", timeout=60, limit=50000)
    n_upd = len([l for l in upd.splitlines() if "->" in l])
    add("Mises à jour", n_upd < 20, f"{n_upd} paquet(s) en attente")
    _, sud = await _run("journalctl", "--since", "-7d", "_COMM=sudo", "--no-pager", "-o", "cat", timeout=15, limit=200000)
    fails = len(re.findall(r"authentication failure|incorrect password", sud))
    add("Échecs de mot de passe (7 j)", fails < 5, str(fails))
    _, dk = await _run("docker", "ps", "--format", "{{.Names}} {{.Ports}}", timeout=10)
    pub = [l.split()[0] for l in dk.splitlines() if "0.0.0.0:" in l or ":::" in l]
    add("Conteneurs exposés", not pub, ", ".join(pub) or "aucun")
    _, lst = await _run("last", "-n", "6", "-w", timeout=5)
    logins = [l for l in lst.splitlines() if l.strip() and not l.startswith(("wtmp", "reboot"))][:6]
    good = sum(1 for c in checks if c["done"])
    _open_ui()
    _show("Sécurité", [
        {"type": "stats", "title": "Bilan", "zone": "L", "items": [{"label": "Points au vert", "value": good, "unit": f"/ {len(checks)}"},
                                                                   {"label": "Ports exposés", "value": len(exposed)},
                                                                   {"label": "Mises à jour", "value": n_upd}]},
        {"type": "list", "title": "Contrôles", "zone": "R", "items": checks},
        {"type": "terminal", "title": "Dernières connexions", "zone": "B", "lines": logins},
    ])
    return _text(json.dumps({"controles": [c["label"] for c in checks], "au_vert": good, "total": len(checks)}, ensure_ascii=False))


# ── lecteur vidéo / audio ────────────────────────────────────────────────────────
_VIDEO = {".mp4", ".mov", ".m4v", ".webm", ".mkv"}
_AUDIO = {".mp3", ".m4a", ".flac", ".ogg", ".opus", ".wav", ".aac", ".webm"}


@tool(
    "player",
    "Lecteur vidéo / audio de l'interface, avec liste de lecture. action play : `src` = un fichier ou un DOSSIER "
    "(~/Videos, ~/Music…, toute la liste du dossier) ou une adresse ; `kind` video ou audio (sinon deviné) ; "
    "`shuffle` pour mélanger. Puis pause, resume, next, previous, stop pour piloter à la voix "
    "(« suivante », « pause », « mets la vidéo d'avant »).",
    {"type": "object", "properties": {
        "action": {"type": "string", "enum": ["play", "pause", "resume", "next", "previous", "stop"]},
        "src": {"type": "string"}, "kind": {"type": "string", "enum": ["video", "audio"]}, "shuffle": {"type": "boolean"}},
     "required": ["action"], "additionalProperties": False},
)
async def player(a: dict[str, Any]) -> dict[str, Any]:
    from jarvis_core.socle.util import ui_hook

    act = a["action"]
    if act in ("pause", "resume", "stop") and any(f.get("type") == "streaming" for f in ui_hook.fenetres_media()):
        # Netflix / Prime / Disney+ / HBO Max dans l'interface : commandé dans la page, état réel en retour.
        from jarvis_core.modules.maison.cinema import streaming_tools

        e = await streaming_tools.commande(act)
        if e is None or not e.get("video"):
            return _text("pas de vidéo en cours dans la fenêtre de streaming (accueil ou choix du profil) : dis-le simplement.",
                         error=True)
        return _text(("en lecture" if e.get("lecture") else "en pause") + f" — {e.get('titre', '')}")
    if act != "play":
        # Le lecteur doit EXISTER à l'écran (état tenu par l'interface) : sinon « lecture » était répondu dans le vide.
        if ui_hook.etat_interface:
            media = ui_hook.fenetres_media()
            if not media or ui_hook.interface_visible is False:
                return _text("aucune lecture en cours : il n'y a pas de lecteur à l'écran (affichage etat). Dis-le simplement.",
                             error=True)
            if act in ("pause", "resume") and all(f.get("lecture") is None for f in media):
                return _text("la vidéo YouTube n'a pas encore répondu (chargement) : réessaie dans quelques secondes, "
                             "ne clique jamais dessus toi-même (l'interface passerait derrière).", error=True)
        ui_hook.show("player_cmd", cmd=act)
        return _text({"pause": "en pause", "resume": "lecture", "next": "piste suivante", "previous": "piste précédente",
                      "stop": "lecteur arrêté"}[act])
    src = str(a.get("src") or "").strip()
    if not src:
        return _text("src manquant : un fichier, un dossier ou une adresse", error=True)
    items: list[dict[str, str]] = []
    kind = a.get("kind")
    if src.startswith(("http://", "https://")):
        items = [{"title": src, "src": src}]
    else:
        p = Path(src).expanduser()
        files = sorted(f for f in p.iterdir() if f.is_file()) if p.is_dir() else [p]
        exts = _VIDEO if kind == "video" else _AUDIO if kind == "audio" else _VIDEO | _AUDIO
        for f in files:
            if f.suffix.lower() in exts and f.stat().st_size > 100_000:
                url = _local(str(f))
                if url:
                    items.append({"title": f.stem, "src": url})
            if len(items) >= 200:
                break
        if not kind and items:
            kind = "video" if Path(files[0]).suffix.lower() in _VIDEO - {".webm"} else "audio"
    if not items:
        return _text(f"rien à lire dans {src} (ou hors des dossiers permis)", error=True)
    if a.get("shuffle"):
        import random

        random.shuffle(items)
    _stop_live()
    _open_ui()
    title = Path(src).name if not src.startswith("http") else "Lecture"
    _show("Lecteur " + ("vidéo" if kind == "video" else "audio"), [
        {"type": "player", "title": title, "subtitle": f"{len(items)} élément(s)", "zone": "R", "kind": kind or "video",
         "items": items}])
    return _text(f"{len(items)} élément(s) en lecture ({kind}) : {', '.join(i['title'] for i in items[:5])}"
                 + ("…" if len(items) > 5 else "") + ". Dis-le en une phrase.")


APPS_TOOLS = [system_monitor, docker_view, security_check, player]

__all__ = ["APPS_TOOLS"]
