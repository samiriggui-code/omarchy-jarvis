"""Impact d'une commande shell : lecture, modification ou destructif — avant qu'elle ne parte.

Sert à (1) journaliser ce que Jarvis lance (`~/.local/state/jarvis/commandes.jsonl`, secrets masqués), (2) exiger une
confirmation vocale explicite pour le destructif, en plus du mot de passe. Ce n'est PAS un bac à sable : un classifieur
de chaîne de caractères se contourne (`$(…)`, `bash -c`, variables). Règle de prudence : tout ce qui n'est pas clairement
une lecture est au moins « modification » ; ce qu'on ne sait pas analyser (sous-shell, eval, bash -c) aussi.

Niveaux : "lecture" < "modification" < "destructif". JARVIS_COMMAND_IMPACT=0 : tout est « modification » (ancien comportement).
Idée de classer par impact : PersonalJarvis (Apache-2.0) ; règles réécrites ici.
"""
from __future__ import annotations

import json
import os
import re
import shlex
import time
from pathlib import Path

LECTURE, MODIFICATION, DESTRUCTIF = "lecture", "modification", "destructif"
_ORDER = {LECTURE: 0, MODIFICATION: 1, DESTRUCTIF: 2}
LOG = Path.home() / ".local/state/jarvis/commandes.jsonl"

_READ_CMDS = {
    "ls", "ll", "cat", "head", "tail", "less", "more", "grep", "egrep", "fgrep", "rg", "ag", "wc", "sort", "uniq", "cut", "tr",
    "pwd", "whoami", "id", "hostname", "uname", "date", "uptime", "df", "du", "free", "ps", "pgrep", "top", "htop", "which",
    "type", "file", "stat", "tree", "echo", "printf", "env", "printenv", "lsblk", "lsusb", "lspci", "ip", "ss", "ping",
    "dig", "nslookup", "journalctl", "dmesg", "lscpu", "sensors", "basename", "dirname", "realpath", "readlink", "diff",
    "cmp", "md5sum", "sha256sum", "jq", "column", "nl", "seq", "true", "false", "test", "[", "hyprctl", "wpctl", "pactl",
    "nmcli", "bluetoothctl", "playerctl", "sleep", "cd",
}
_GIT_READ = {"status", "log", "diff", "show", "branch", "remote", "config", "blame", "describe", "rev-parse", "ls-files",
             "ls-remote", "shortlog", "tag", "stash", "reflog", "grep", "cat-file", "worktree"}
_SYSTEMCTL_READ = {"status", "is-active", "is-enabled", "is-failed", "list-units", "list-unit-files", "show", "cat", "list-timers"}
_DOCKER_READ = {"ps", "images", "logs", "inspect", "info", "version", "stats", "top", "port", "network", "volume", "compose"}

_DESTRUCTIVE: list[tuple[str, re.Pattern[str]]] = [
    ("suppression récursive ou forcée", re.compile(r"(?<![\w/.-])(sudo\s+)?rm\s+(-[a-zA-Z]*[rRfF]|--recursive|--force)")),
    ("suppression de fichiers", re.compile(r"(?<![\w/.-])(sudo\s+)?(shred|wipefs|mkfs(\.\w+)?|fdisk|parted|sgdisk|dd|truncate)\b")),
    ("git irréversible", re.compile(r"\bgit\s+(push\s+.*(--force|-f\b|--delete|\s:\S)|reset\s+--hard|clean\s+-[a-z]*[fdx]|"
                                    r"checkout\s+(--\s|\.)|restore\s+(--source|\.)|branch\s+-D|stash\s+(drop|clear)|"
                                    r"filter-branch|reflog\s+expire|gc\s+--prune)")),
    ("arrêt ou désactivation de service", re.compile(r"\bsystemctl\s+(--user\s+)?(stop|disable|mask|kill|poweroff|reboot|halt)\b")),
    ("arrêt de la machine", re.compile(r"\b(shutdown|poweroff|reboot|halt|init\s+0)\b")),
    ("processus tués", re.compile(r"\b(kill\s+-9|killall|pkill)\b")),
    ("conteneurs ou volumes supprimés", re.compile(r"\bdocker\s+(rm|rmi|kill|system\s+prune|volume\s+(rm|prune)|network\s+rm|"
                                                  r"compose\s+down|container\s+prune|image\s+prune)\b")),
    ("droits changés récursivement", re.compile(r"\b(chmod|chown|chgrp)\s+(-[a-zA-Z]*R|--recursive)")),
    ("paquets retirés", re.compile(r"\b(pacman|yay|paru)\s+-[a-zA-Z]*R|\b(apt(-get)?\s+(remove|purge|autoremove)|"
                                   r"pip3?\s+uninstall|npm\s+(uninstall|rm)\s+-g|cargo\s+uninstall)\b")),
    ("base de données supprimée", re.compile(r"\b(drop\s+(database|table|schema)|delete\s+from\s+\w+\s*;?\s*$|truncate\s+table)\b", re.I)),
    ("écrasement d'un périphérique ou de la configuration système", re.compile(r">\s*/dev/(sd|nvme|mmc|disk)|>\s*/etc/")),
    ("téléchargement exécuté", re.compile(r"\b(curl|wget)\b[^|]*\|\s*(sudo\s+)?(ba|z|da|k)?sh\b|:\(\)\s*\{")),
    ("sauvegarde ou clé effacée", re.compile(r"\brm\b[^;&|]*(\.ssh|\.gnupg|\.local/share/jarvis|backup)")),
]
_UNANALYSABLE = re.compile(r"\$\(|`|\beval\b|\b(bash|sh|zsh)\s+(-\w*c|-c)\b|\bxargs\b|\bexec\b|<\(|\bsource\b|(^|[;&|]\s*)\.\s+\S")
_WRITE_CMDS = {"tee", "touch", "mkdir", "cp", "mv", "ln", "install", "sed", "chmod", "chown", "git", "npm", "pip", "pip3",
               "python", "python3", "node", "make", "cargo", "go", "systemctl", "docker", "pacman", "yay", "sudo", "ssh", "scp",
               "rsync", "curl", "wget", "tar", "unzip", "zip", "crontab", "ufw", "nmcli", "omarchy"}
_REDIRECT = re.compile(r"(?<![0-9&<])>>?(?!&)\s*(?!/dev/null\b)\S")

# Règles en DONNÉES (`commandes_dangereuses.toml`, reprises d'Octop) : elles ne font que MONTER le niveau. Un fichier
# illisible ne baisse rien : chaque commande est alors au moins « modification » (on ne sait plus tout reconnaître).
REGLES_FICHIER = Path(__file__).resolve().parent / "commandes_dangereuses.toml"


def charger_regles(chemin: Path = REGLES_FICHIER) -> list[tuple[str, str, list[re.Pattern[str]], list[re.Pattern[str]]]]:
    """[(niveau, raison, motifs, exclusions)] ; lève ValueError si le fichier est faux (niveau inconnu, motif cassé)."""
    import tomllib

    regles = []
    for r in tomllib.loads(chemin.read_text(encoding="utf-8")).get("regle", []):
        niveau = r.get("niveau")
        if niveau not in (MODIFICATION, DESTRUCTIF) or not r.get("motifs") or not r.get("raison"):
            raise ValueError(f"règle {r.get('id', '?')} : niveau, raison et motifs obligatoires (jamais « lecture »)")
        try:
            regles.append((niveau, str(r["raison"]), [re.compile(m) for m in r["motifs"]],
                           [re.compile(m) for m in r.get("exclusions", [])]))
        except re.error as exc:
            raise ValueError(f"règle {r.get('id', '?')} : motif invalide ({exc})") from exc
    return regles


def regles_ou_prudence(chemin: Path = REGLES_FICHIER) -> tuple[list, str]:
    """(règles, « ») ; ou ([], la raison) si le fichier est illisible ou faux : la prudence s'applique alors."""
    try:
        return charger_regles(chemin), ""
    except (OSError, ValueError) as exc:  # tomllib.TOMLDecodeError est une ValueError
        return [], f"règles de commandes illisibles ({type(exc).__name__}) : prudence"


_REGLES_DONNEES, _REGLES_ILLISIBLES = regles_ou_prudence()


def _segments(cmd: str) -> list[str]:
    """Découpe sur ; && || | et retours à la ligne (hors guillemets simples/doubles, approximativement)."""
    out, cur, quote = [], [], ""
    i = 0
    while i < len(cmd):
        c = cmd[i]
        if quote:
            cur.append(c)
            if c == quote and (i == 0 or cmd[i - 1] != "\\"):
                quote = ""
        elif c in "'\"":
            quote = c
            cur.append(c)
        elif c in ";\n" or (c == "|" ) or (c == "&" and cmd[i:i + 2] == "&&"):
            out.append("".join(cur))
            cur = []
            if cmd[i:i + 2] in ("&&", "||"):
                i += 1
        else:
            cur.append(c)
        i += 1
    out.append("".join(cur))
    return [s.strip() for s in out if s.strip()]


def _segment_level(seg: str) -> tuple[str, str]:
    for why, rx in _DESTRUCTIVE:
        if rx.search(seg):
            return DESTRUCTIF, why
    try:
        words = shlex.split(seg)
    except ValueError:
        return MODIFICATION, "commande non analysable"
    while words and (re.fullmatch(r"\w+=\S*", words[0]) or words[0] in ("sudo", "time", "nice", "nohup", "command", "env")):
        words = words[1:]
    if not words:
        return LECTURE, ""
    exe = Path(words[0]).name
    args = words[1:]
    if _REDIRECT.search(seg):
        return MODIFICATION, "redirection vers un fichier"
    if exe == "omarchy":
        if any(a in ("remove", "uninstall", "reset", "wipe", "delete", "nuke", "purge", "restore") for a in args):
            return DESTRUCTIF, "omarchy " + next(a for a in args if a in ("remove", "uninstall", "reset", "wipe", "delete", "nuke", "purge", "restore"))
        return MODIFICATION, "omarchy"
    if exe == "git":
        sub = next((a for a in args if not a.startswith("-")), "")
        if sub in _GIT_READ and not (sub in ("branch", "tag", "stash", "config", "worktree", "remote") and any(
                a in args for a in ("-d", "-m", "-M", "add", "remove", "prune", "set-url", "--set", "--unset", "push", "pop", "apply"))):
            return LECTURE, ""
        return MODIFICATION, f"git {sub}".strip()
    if exe == "systemctl":
        sub = next((a for a in args if not a.startswith("-")), "status")
        return (LECTURE, "") if sub in _SYSTEMCTL_READ else (MODIFICATION, f"systemctl {sub}")
    if exe == "docker":
        sub = next((a for a in args if not a.startswith("-")), "")
        return (LECTURE, "") if sub in _DOCKER_READ and not (sub in ("network", "volume", "compose") and any(
            a in args for a in ("create", "rm", "up", "down", "prune", "build", "run"))) else (MODIFICATION, f"docker {sub}".strip())
    if exe == "find":
        return (MODIFICATION, "find -delete / -exec") if any(a in ("-delete", "-exec", "-execdir", "-ok") for a in args) else (LECTURE, "")
    if exe == "sed":
        return (MODIFICATION, "sed -i") if any(a.startswith("-i") or a == "--in-place" for a in args) else (LECTURE, "")
    if exe in ("curl", "wget"):
        post = any(a in ("-X", "--request", "-d", "--data", "-F", "-T", "-o", "-O", "--output") or a.startswith(("--data", "-d")) for a in args)
        return (MODIFICATION, f"{exe} avec envoi ou écriture") if post else (LECTURE, "")
    if exe in ("ip", "nmcli", "hyprctl", "pactl", "wpctl", "bluetoothctl", "playerctl"):
        verbs = {"set", "add", "del", "delete", "flush", "up", "down", "connect", "disconnect", "modify", "dispatch", "keyword",
                 "reload", "kill", "set-default-sink", "set-volume", "set-mute", "load-module", "unload-module", "pair", "remove",
                 "play", "pause", "next", "previous", "stop", "power", "radio", "device", "con", "monitor"}
        if exe == "nmcli":
            return (LECTURE, "") if args[:1] in (["device"], ["dev"], ["general"], ["con"], ["connection"]) and (len(args) < 2 or args[1] in ("status", "show", "list", "wifi")) and "connect" not in args else (MODIFICATION, "nmcli")
        if any(a in verbs for a in args):
            return MODIFICATION, f"{exe} {next(a for a in args if a in verbs)}"
        return LECTURE, ""
    if exe in _READ_CMDS:
        return LECTURE, ""
    if exe in _WRITE_CMDS:
        return MODIFICATION, exe
    return MODIFICATION, f"commande inconnue ({exe})"


def classify(cmd: str) -> tuple[str, list[str]]:
    """(niveau, raisons) : le niveau le plus élevé de tous les morceaux de la commande."""
    if os.environ.get("JARVIS_COMMAND_IMPACT", "1") == "0":
        return MODIFICATION, ["classement désactivé"]
    cmd = (cmd or "").strip()
    if not cmd:
        return LECTURE, []
    level, reasons = LECTURE, []

    def up(lv: str, why: str) -> None:
        nonlocal level
        if _ORDER[lv] > _ORDER[level]:
            level = lv
        if why and why not in reasons and lv != LECTURE:
            reasons.append(why)

    for why, rx in _DESTRUCTIVE:                          # sur la commande entière : un `rm -rf` caché dans un pipe ou un -c
        if rx.search(cmd):
            up(DESTRUCTIF, why)
    for lv, why, motifs, exclusions in _REGLES_DONNEES:   # les règles en données (sur la commande entière)
        if any(m.search(cmd) for m in motifs) and not any(x.search(cmd) for x in exclusions):
            up(lv, why)
    if _REGLES_ILLISIBLES:
        up(MODIFICATION, _REGLES_ILLISIBLES)
    if _UNANALYSABLE.search(cmd):
        up(MODIFICATION, "sous-shell, eval ou bash -c : non analysable")
    for seg in _segments(cmd):
        lv, why = _segment_level(seg)
        up(lv, why)
    return level, reasons


def log(source: str, cmd: str, level: str, reasons: list[str], extra: dict | None = None) -> None:
    """Une ligne par commande, secrets masqués. Ne casse jamais l'appelant."""
    try:
        from jarvis_core.socle.securite.privacy import scrub_text

        LOG.parent.mkdir(parents=True, exist_ok=True)
        with LOG.open("a", encoding="utf-8") as f:
            f.write(json.dumps({"t": time.time(), "source": source, "niveau": level, "raisons": reasons,
                                "commande": scrub_text(cmd, hide_family=False)[:400], **(extra or {})}, ensure_ascii=False) + "\n")
    except Exception:  # noqa: BLE001
        pass
