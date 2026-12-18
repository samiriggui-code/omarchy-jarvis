"""Les bras et les mains de Jarvis : terminal, commandes Omarchy, clavier et souris.

Jarvis obéit à la VOIX : n'importe qui dans la pièce peut lui parler. D'où des
garde-fous, appliqués ici (pas laissés au bon vouloir du modèle) :
  - interdit : ce qui peut casser la machine (rm -rf /, mkfs, dd, fork bomb…) ;
  - TERMINAL : toute commande s'ouvre dans une fenêtre à l'écran et ne
    s'exécute qu'après que le propriétaire y a tapé SON mot de passe ;
  - COMPUTER : ni `type` ni `key` dans un terminal ni dans une invite de mot de passe (sinon le mot de passe du
    terminal serait contourné) ;
  - commandes Omarchy système : accord dit à voix haute, vérifié par le Core (`owner_gate`) ; celles qui exigent
    les droits administrateur s'ouvrent aussi dans un terminal à l'écran ;
  - un ENFANT qui parle : ni terminal, ni clavier/souris, ni commandes sensibles.
Les yeux : screen_look (capture à l'échelle 0,75) ; les coordonnées des clics
sont celles de cette image.
"""
from __future__ import annotations

import asyncio
import json
import re
import shlex
import shutil
from pathlib import Path
from typing import Any

from claude_agent_sdk import tool

from jarvis_core.connexions.omarchy import hypr
from jarvis_core.socle.securite import critique
from jarvis_core.socle.securite import owner_gate  # noqa: F401
from jarvis_core.socle.util._proc import _child, _run, _spawn, _text


async def _hypr(texte: str, **kw: Any) -> tuple[int, str]:
    """Hyprland par son socket (repli hyprctl) : (code, sortie) comme `_run("hyprctl", …)`."""
    return await hypr.executer(texte, **kw)

SHOT_SCALE = 0.75   # échelle maximale de la capture de screen_look
LARGEUR_MAX, HAUTEUR_MAX = 1280, 800   # image que Claude voit sans la redimensionner lui-même
_derniere_echelle = {"s": SHOT_SCALE}


def echelle_pour(largeur: float, hauteur: float) -> float:
    """Échelle de capture (17/11) : l'image tient dans 1280 × 800, jamais au-dessus de 0,75. Avant, 0,75 fixe donnait
    1440 × 810 sur l'écran 1920 × 1080 : l'API réduisait encore l'image et les clics de `computer` glissaient."""
    return min(SHOT_SCALE, LARGEUR_MAX / max(largeur, 1.0), HAUTEUR_MAX / max(hauteur, 1.0))


def retenir_echelle(s: float) -> None:
    """screen_look note l'échelle de sa dernière capture : computer convertit ses coordonnées avec elle."""
    _derniere_echelle["s"] = s


def echelle() -> float:
    return _derniere_echelle["s"] or SHOT_SCALE

_FORBIDDEN = re.compile(
    r"rm\s+-[a-z]*r[a-z]*f?\s+(/|~|\$HOME|/home)(\s|$|/\*)|\bmkfs\b|\bdd\s+if=|:\(\)\s*\{|>\s*/dev/sd|chmod\s+-R\s+777\s+/|"
    r"\b(shutdown|poweroff|halt)\b|(curl|wget)[^|]*\|\s*(ba|z)?sh|git\s+push\s+.*--force|\bwipefs\b|\bcryptsetup\b|"
    r"/etc/(passwd|shadow|sudoers)")


def _catalog() -> list[dict[str, Any]]:
    import subprocess

    try:
        out = subprocess.run(["omarchy", "commands", "--json"], capture_output=True, text=True, timeout=10).stdout
        return [c for c in json.loads(out).get("commands", []) if not c.get("hidden")]
    except Exception:  # noqa: BLE001
        return []


_CAT: list[dict[str, Any]] = []
# Familles Omarchy qui touchent au système : confirmation obligatoire.
_OMARCHY_CONFIRM = {"pkg", "install", "remove", "uninstall", "update", "refresh", "reset", "branch", "dev", "windows",
                    "system", "drive", "disk", "snapshot", "hibernation", "fingerprint", "fido2", "font"}
_OMARCHY_CHILD_OK = {"theme", "toggle", "reminder", "capture", "menu", "version"}
# Repris de l'ancien outil `omarchy` (fusionné ici le 13/10, CDC §5.5) : verrouiller la session ne demande ni accord ni
# visage, même à un enfant ; et si le catalogue ne répond pas, cette liste fermée passe quand même (thème, rappel…).
_OMARCHY_SANS_ACCORD = {("system", "lock")}
_OMARCHY_REPLI = {"theme", "toggle", "reminder", "capture", "version"}
_OMARCHY_REPLI_PAIRS = {("system", "lock"), ("system", "reboot"), ("system", "shutdown"), ("system", "logout"),
                        ("menu", "clipboard"), ("menu", "emoji")}


@tool(
    "omarchy_commands",
    "Cherche dans les des centaines de commandes d'Omarchy (le système sur lequel tu tournes) : `query` = mots-clés "
    "(anglais ou français, ex. « wifi », « bluetooth », « screenshot », « font », « webapp »). Renvoie les commandes, "
    "ce qu'elles font, leurs arguments et si elles demandent les droits administrateur. Puis lance-les avec omarchy_run.",
    {"type": "object", "properties": {"query": {"type": "string"}}, "required": ["query"], "additionalProperties": False},
)
async def omarchy_commands(a: dict[str, Any]) -> dict[str, Any]:
    global _CAT
    if not _CAT:
        _CAT = await asyncio.to_thread(_catalog)
    words = [w for w in re.split(r"\W+", str(a.get("query", "")).lower()) if len(w) > 1]
    scored = []
    for c in _CAT:
        hay = f"{c['route']} {c.get('summary', '')} {' '.join(c.get('aliases') or [])}".lower()
        s = sum(hay.count(w) for w in words)
        if s:
            scored.append((s, c))
    scored.sort(key=lambda x: -x[0])
    rows = [{"commande": c["route"], "fait": c.get("summary"), "args": c.get("args"), "admin": c.get("requires_sudo")}
            for _, c in scored[:15]]
    return _text(json.dumps(rows, ensure_ascii=False) if rows else "aucune commande trouvée")


@tool(
    "omarchy_run",
    "Pilote le bureau Omarchy : lance une commande du catalogue (`command` = la route complète, ex. « omarchy theme set "
    "Nord », « omarchy toggle nightlight »). Courantes : theme list | current | set <nom>, theme bg next (fond d'écran "
    "suivant), toggle nightlight, reminder <minutes> <texte> | show | clear, capture screenshot, menu clipboard "
    "(historique du presse-papiers à l'écran), menu emoji, system lock (verrouiller, sans accord), version. Les familles "
    "système (installer, supprimer, mettre à jour, alimentation : system reboot | shutdown | logout…) "
    "sont refusées tant que le propriétaire n'a pas dit « oui » à voix haute (rappelle ensuite avec la même commande ; le "
    "Core vérifie sa parole). Une commande qui demande les droits administrateur "
    "s'ouvre dans un terminal à l'écran pour que le propriétaire tape son mot de passe.",
    {"type": "object", "properties": {"command": {"type": "string"}},
     "required": ["command"], "additionalProperties": False},
)
async def omarchy_run(a: dict[str, Any]) -> dict[str, Any]:
    global _CAT
    if not _CAT:
        _CAT = await asyncio.to_thread(_catalog)
    parts = str(a.get("command", "")).split()
    if parts and parts[0] == "omarchy":
        parts = parts[1:]
    if not parts:
        return _text("commande vide", error=True)
    match = max((c for c in _CAT if parts[:len(c["route"].split()) - 1] == c["route"].split()[1:]),
                key=lambda c: len(c["route"]), default=None)
    if match is None and not _CAT and (parts[0] in _OMARCHY_REPLI or tuple(parts[:2]) in _OMARCHY_REPLI_PAIRS):
        match = {"route": "omarchy " + " ".join(parts[:2]), "group": parts[0]}   # catalogue muet : la liste fermée
    if match is None:
        return _text("commande inconnue d'Omarchy : cherche-la d'abord avec omarchy_commands", error=True)
    group = match.get("group") or parts[0]
    libre = tuple(parts[:2]) in _OMARCHY_SANS_ACCORD
    if _child() and group not in _OMARCHY_CHILD_OK and not libre:
        return _text("c'est un enfant qui parle : cette commande attendra papa ou maman", error=True)
    if parts[:2] == ["theme", "set"] and len(parts) > 3:
        parts = ["theme", "set", " ".join(parts[2:])]       # « theme set Tokyo Night » : un seul nom de thème
    from jarvis_core.socle.securite import command_impact

    level, why = command_impact.classify("omarchy " + " ".join(parts))
    command_impact.log("omarchy_run", "omarchy " + " ".join(parts), level, why)
    if (group in _OMARCHY_CONFIRM and not libre) or level == command_impact.DESTRUCTIF:
        if refus := critique.exiger("omarchy_run", *parts, what=f"« {match['route']} » (touche au système)"):
            return _text(refus)
    if match.get("requires_sudo"):
        _spawn("omarchy-launch-terminal", "bash", "-c", f"omarchy {shlex.join(parts)}; echo; echo 'Terminé.'; exec bash")
        return _text("ouvert dans un terminal à l'écran : le propriétaire doit taper son mot de passe. Dis-le-lui.")
    code, out = await _run("omarchy", *parts, timeout=120, limit=6000)
    return _text(out.strip() or f"ok (code {code})", error=code != 0)


_TERM_DIR = Path.home() / ".cache/jarvis/terminal"


@tool(
    "terminal",
    "Exécute une commande shell sur l'ordinateur. GARDE-FOU : chaque commande s'ouvre dans une fenêtre de terminal "
    "à l'écran et ne s'exécute qu'après que le PROPRIÉTAIRE y a tapé son mot de passe (Ctrl+C = refus). Annonce-le : "
    "« je vous ouvre le terminal, tapez votre mot de passe pour autoriser ». Le résultat te revient ensuite. "
    "Les commandes qui peuvent casser la machine sont refusées d'office.",
    {"type": "object", "properties": {"command": {"type": "string"}, "cwd": {"type": "string"}, "confirmed": {"type": "boolean"}},
     "required": ["command"], "additionalProperties": False},
)
async def terminal(a: dict[str, Any]) -> dict[str, Any]:
    import shlex
    import time
    import uuid

    cmd = str(a.get("command", "")).strip()
    if not cmd:
        return _text("commande vide", error=True)
    if _child():
        return _text("c'est un enfant qui parle : pas de terminal. Propose-lui autre chose.", error=True)
    if _FORBIDDEN.search(cmd):
        return _text("commande interdite (elle peut endommager l'ordinateur) : je ne l'exécute pas.", error=True)
    from jarvis_core.socle.securite import command_impact

    level, why = command_impact.classify(cmd)
    command_impact.log("terminal", cmd, level, why)
    if level == command_impact.DESTRUCTIF and not a.get("confirmed"):
        return _text(f"commande DESTRUCTIVE ({'; '.join(why)}) : lis-la à voix haute au propriétaire, explique ce qu'elle "
                     "supprime ou arrête, et demande « je confirme ? ». Après son « oui » explicite, rappelle terminal avec "
                     "confirmed à true ; son mot de passe sera demandé ensuite.")
    cwd = Path(str(a.get("cwd") or "~")).expanduser()
    if not cwd.is_dir():
        cwd = Path.home()
    # Interface disponible : le mot de passe se tape DANS une fenêtre de l'interface (jamais vu par le cerveau), la commande
    # tourne ensuite en arrière-plan et sa sortie s'affiche dans l'interface. Sinon : l'ancienne fenêtre de terminal.
    from jarvis_core.socle.util import ui_hook

    if ui_hook.emit is not None:
        from jarvis_core.socle.langue.lang import tr
        from jarvis_core.socle.securite import pwgate

        try:
            if ui_hook.say is not None:
                await ui_hook.say(tr("J'ai besoin de votre mot de passe pour lancer cette commande.",
                                     "I need your password to run this command."))
        except Exception:  # noqa: BLE001
            pass
        warn = "⚠ DESTRUCTIF · " if level == command_impact.DESTRUCTIF else ""
        if not await pwgate.ask(tr(f"{warn}Autoriser Jarvis à exécuter : {cmd[:140]}", f"{warn}Allow Jarvis to run: {cmd[:140]}"),
                                tr("Autorisation", "Authorisation")):
            return _text("le propriétaire n'a pas autorisé la commande (mot de passe refusé ou annulé).", error=True)
        proc = await asyncio.create_subprocess_exec("bash", "-lc", cmd, cwd=str(cwd), stdout=asyncio.subprocess.PIPE,
                                                    stderr=asyncio.subprocess.STDOUT)
        try:
            raw, _ = await asyncio.wait_for(proc.communicate(), 180)
        except asyncio.TimeoutError:
            proc.kill()
            return _text("toujours en cours après 3 minutes : commande longue, interrompue.", error=True)
        body = raw.decode(errors="replace")[-8000:]
        st = str(proc.returncode or 0)
        ui_hook.emit({"t": "ui_cmd", "cmd": "open"})
        ui_hook.show("display", title="Terminal", subtitle=cmd[:80], mode="replace", panels=[
            {"type": "terminal", "title": "Terminal", "subtitle": "terminé" if st == "0" else f"code {st}", "zone": "R",
             "lines": [f"$ {cmd}"] + body.splitlines()[-120:] + [("✓ terminé" if st == "0" else f"✗ code {st}")]}])
        return _text(f"code {st}\n{body.strip()}", error=st != "0")
    _TERM_DIR.mkdir(parents=True, exist_ok=True)
    rid = uuid.uuid4().hex[:8]
    out, status, err = _TERM_DIR / f"{rid}.log", _TERM_DIR / f"{rid}.status", _TERM_DIR / f"{rid}.err"
    script = _TERM_DIR / f"{rid}.sh"
    # Le mot de passe du propriétaire est l'autorisation : `sudo -v` le vérifie,
    # puis la commande tourne avec ses droits d'utilisateur (sudo reste possible).
    script.write_text(f"""#!/bin/bash
echo "=== JARVIS veut exécuter ==="
echo
printf '  $ %s\\n  (dans %s)\\n' {shlex.quote(cmd)} {shlex.quote(str(cwd))}
echo
echo "Tape ton mot de passe pour AUTORISER — Ctrl+C pour REFUSER."
sudo -k
if ! sudo -v 2>>{shlex.quote(str(err))}; then echo refuse > {shlex.quote(str(status))}; echo "Refusé."; sleep 2; exit 1; fi
cd {shlex.quote(str(cwd))}
( {cmd} ) 2>&1 | tee {shlex.quote(str(out))}
echo "${{PIPESTATUS[0]}}" > {shlex.quote(str(status))}
sudo -k
echo; echo "Terminé — tu peux fermer cette fenêtre."; sleep 3
""", encoding="utf-8")
    script.chmod(0o700)
    # L'interface passe par-dessus tout : elle s'efface, sinon la fenêtre du mot de passe est cachée derrière
    # et ce qu'on tape part ailleurs. Puis la fenêtre prend le focus.
    from jarvis_core.socle.util import ui_hook

    if ui_hook.emit is not None:
        ui_hook.emit({"t": "ui_cmd", "cmd": "close"})
    title = f"Jarvis · autorisation {rid}"
    _spawn("uwsm-app", "--", "xdg-terminal-exec", f"--title={title}", str(script))
    for _ in range(20):
        await asyncio.sleep(0.5)
        code, listing = await _hypr("j/clients")
        try:
            win = next((c for c in json.loads(listing or "[]") if c.get("title") == title), None)
        except ValueError:
            win = None
        if win:
            await _hypr(f'dispatch hl.dsp.focus({{ window = "address:{win["address"]}" }})')
            break
    t0 = time.monotonic()
    while time.monotonic() - t0 < 180:
        if status.exists():
            st = status.read_text().strip()
            if st == "refuse":
                why = err.read_text(errors="replace").strip()[-300:] if err.exists() else ""
                return _text("le propriétaire n'a pas autorisé la commande (mot de passe refusé ou annulé)"
                             + (f" — sudo : {why}" if why else "") + ".", error=True)
            body = out.read_text(errors="replace")[-8000:] if out.exists() else ""
            if ui_hook.emit is not None:                     # la sortie revient aussi dans l'interface
                ui_hook.emit({"t": "ui_cmd", "cmd": "open"})
            ui_hook.show("display", title="Terminal", subtitle=cmd[:80], mode="replace", panels=[
                {"type": "terminal", "title": "Terminal", "subtitle": "terminé" if st == "0" else f"code {st}", "zone": "R",
                 "lines": [f"$ {cmd}"] + body.splitlines()[-120:] + [("✓ terminé" if st == "0" else f"✗ code {st}")]}])
            return _text(f"code {st}\n{body.strip()}", error=st != "0")
        await asyncio.sleep(1)
    return _text("toujours en attente dans la fenêtre du terminal (mot de passe non tapé, ou commande longue).")


def _keys(combo: str) -> list[str]:
    """« ctrl+shift+t » → arguments wtype (-M ctrl -M shift -k t -m shift -m ctrl)."""
    mods = {"ctrl": "ctrl", "control": "ctrl", "shift": "shift", "alt": "alt", "super": "logo", "win": "logo", "meta": "logo"}
    parts = [p.strip() for p in combo.split("+") if p.strip()]
    held = [mods[p.lower()] for p in parts[:-1] if p.lower() in mods]
    key = parts[-1] if parts else ""
    names = {"enter": "Return", "entree": "Return", "entrée": "Return", "esc": "Escape", "echap": "Escape", "tab": "Tab",
             "space": "space", "espace": "space", "backspace": "BackSpace", "up": "Up", "down": "Down", "left": "Left",
             "right": "Right", "delete": "Delete", "suppr": "Delete", "home": "Home", "end": "End"}
    key = names.get(key.lower(), key)
    args: list[str] = []
    for m in held:
        args += ["-M", m]
    args += ["-k", key]
    for m in reversed(held):
        args += ["-m", m]
    return args


# Fenêtres où le clavier virtuel est interdit : terminaux (le mot de passe de l'outil `terminal` serait contourné) et
# invites de mot de passe (gestionnaires, polkit, pinentry…).
_NO_TYPING_CLASS = re.compile(
    r"alacritty|foot|kitty|ghostty|wezterm|konsole|xterm|urxvt|rxvt|terminator|tilix|ptyxis|terminal|console|"
    r"^st(-256color)?$|pinentry|polkit|askpass|keepass|bitwarden|1password|gcr-prompter|seahorse|kwallet|pass(word|phrase)?s?",
    re.I)
_NO_TYPING_TITLE = re.compile(r"mot de passe|password|passphrase|authenticat|authentifi|sudo|polkit", re.I)


async def _typing_refusal() -> str | None:
    """Pourquoi le clavier virtuel est interdit ici — `None` si la fenêtre active l'accepte. Illisible = refus."""
    from jarvis_core.socle.securite import pwgate

    if pwgate.pending():
        return "une invite de mot de passe est ouverte : le propriétaire la remplit LUI-MÊME."
    code, out = await _hypr("j/activewindow", limit=50_000)
    try:
        win = json.loads(out)
    except Exception:  # noqa: BLE001
        win = None
    if code != 0 or not isinstance(win, dict) or not win.get("class"):
        return "je ne peux pas lire la fenêtre active : je ne tape pas à l'aveugle."
    cls, title = str(win.get("class", "")), str(win.get("title", ""))
    if _NO_TYPING_CLASS.search(cls) or _NO_TYPING_TITLE.search(title):
        return (f"la fenêtre active ({cls}) est un terminal ou une invite de mot de passe : je n'y tape rien au clavier. "
                "Pour une commande, utilise l'outil terminal (mot de passe du propriétaire) ; un mot de passe, "
                "il le tape lui-même.")
    return None


@tool(
    "computer",
    "Tes mains sur l'ordinateur, là où il n'y a pas d'outil dédié : `action` type (taper `text` dans la fenêtre "
    "active), key (raccourci `keys`, ex. « ctrl+l », « enter », « super+space »), click / double_click / right_click "
    "aux coordonnées `x`,`y` de la DERNIÈRE image de screen_look, scroll (`amount` positif = vers le bas ; donne `x`,`y` : la molette agit sous le pointeur ; pour une fenêtre de l'interface JARVIS, utilise plutôt affichage defiler). "
    "Méthode : screen_look pour voir, agir, puis screen_look pour vérifier. Jamais pour un mot de passe ni un paiement.",
    {"type": "object", "properties": {
        "action": {"type": "string", "enum": ["type", "key", "click", "double_click", "right_click", "scroll"]},
        "text": {"type": "string"}, "keys": {"type": "string"}, "x": {"type": "number"}, "y": {"type": "number"},
        "amount": {"type": "integer"}}, "required": ["action"], "additionalProperties": False},
)
async def computer(a: dict[str, Any]) -> dict[str, Any]:
    if _child():
        return _text("c'est un enfant qui parle : pas de contrôle du clavier ni de la souris.", error=True)
    act = a["action"]
    if act in ("type", "key") and (refus := await _typing_refusal()):
        return _text(refus, error=True)
    if act == "type":
        code, out = await _run("wtype", "--", str(a.get("text", "")))
        return _text("tapé" if code == 0 else out, error=code != 0)
    if act == "key":
        code, out = await _run("wtype", *_keys(str(a.get("keys", ""))))
        return _text("touche envoyée" if code == 0 else out, error=code != 0)
    if not shutil.which("ydotool"):
        return _text("les clics ne sont pas encore installés (ydotool) : utilise le clavier (key / type) en attendant.", error=True)
    if act == "scroll":
        # La molette agit SOUS LE POINTEUR : sans position, elle tombait où était la souris (souvent sur rien, 12/10).
        # Avec x, y (image de screen_look), le pointeur y est placé d'abord. Une fenêtre de l'interface : affichage defiler.
        if a.get("x") is not None and a.get("y") is not None:
            await _hypr(f"dispatch hl.dsp.cursor.move({{ x = {int(float(a['x']) / echelle())}, y = {int(float(a['y']) / echelle())} }})")
            await asyncio.sleep(0.05)
        code, out = await _run("ydotool", "mousemove", "-w", "-x", "0", "-y", str(-int(a.get("amount") or 3)))
        return _text("défilé sous le pointeur" if code == 0 else out, error=code != 0)
    x, y = float(a.get("x", 0)) / echelle(), float(a.get("y", 0)) / echelle()
    # Placement par Hyprland (au pixel près) ; ydotool ne fait que cliquer (son déplacement
    # passe par l'accélération de la souris et tombe à côté).
    code, out = await _hypr(f"dispatch hl.dsp.cursor.move({{ x = {int(x)}, y = {int(y)} }})")
    if code != 0 or "error" in out.lower():
        return _text(f"curseur : {out}", error=True)
    await asyncio.sleep(0.05)
    btn = {"click": ["0xC0"], "double_click": ["0xC0", "0xC0"], "right_click": ["0xC1"]}[act]
    for b in btn:
        await _run("ydotool", "click", b)
        await asyncio.sleep(0.08)
    return _text(f"{act} en ({int(x)}, {int(y)}) — vérifie avec screen_look")


COMPUTER_TOOLS = [omarchy_commands, omarchy_run, terminal, computer]

__all__ = ["COMPUTER_TOOLS"]
