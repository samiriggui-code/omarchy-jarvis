"""L'harmonie : le Core, l'interface et Omarchy se parlent-ils encore ? (22/12)

    jarvis harmonie            la check-list, en clair (code 1 s'il manque quelque chose)
    jarvis harmonie --json

Lecture seule, sans rien démarrer. Chaque point compare les DEUX bouts d'un même fil, lus dans le code et sur la machine : un message
envoyé que personne n'écoute, un bouton dont l'ordre n'arrive nulle part, un outil sans famille à l'écran, un réglage que rien ne lit,
une commande ou un service absent d'Omarchy, un fichier que plus rien n'utilise. Les points du code sont aussi un test
(`tests/test_harmonie.py`) : une coupure se voit avant la mise en service.
"""
from __future__ import annotations

import ast
import json
import re
import shutil
import subprocess
import sys
from collections.abc import Iterable
from dataclasses import asdict, dataclass
from functools import cache
from pathlib import Path

CORE = Path(__file__).resolve().parents[1]
RACINE = CORE.parents[1]
OMARCHY = RACINE / "omarchy"
UI = OMARCHY / "interface"

# Ce qui a une bonne raison de n'avoir qu'un bout ici. Une entrée devenue inutile est signalée elle aussi.
PERMIS = {
    "message": {"bienvenue", "battement", "code_demande", "code_faux", "entendu", "erreur", "etat", "inconnue", "jeton", "niveau", "ouvrir", "ouvrir_url",
                "recharger", "systeme", "voix"},   # la tablette et les satellites (tablette_satellite.js, le Pi)
}


@dataclass(frozen=True)
class Point:
    famille: str
    nom: str
    ok: bool
    detail: str = ""


def _lisible(p: Path) -> bool:
    return not any(x in p.parts for x in ("node_modules", "out", ".next", "__pycache__", ".venv", "archives"))


@cache
def _textes(racine: Path, *suffixes: str) -> dict[Path, str]:
    return {p: p.read_text(encoding="utf-8", errors="replace") for p in sorted(racine.rglob("*")) if p.is_file() and p.suffix in suffixes and _lisible(p)}


def _est_test(p: Path) -> bool:
    return p.name.startswith(("_smoke", "test_", "banc_", "e2e_")) or "tests" in p.parts or p.name == "tests.py"


def _core() -> dict[Path, str]:
    return {p: t for p, t in _textes(CORE, ".py").items() if not _est_test(p) and p != Path(__file__).resolve()}


def _ui() -> dict[Path, str]:
    return {p: t for d in ("app", "components", "lib") for p, t in _textes(UI / d, ".ts", ".tsx", ".jsx").items() if ".test." not in p.name}


def _tout(d: dict[Path, str]) -> str:
    return "\n".join(d.values())


def _trouve(motif: str, texte: str) -> set[str]:
    return set(re.findall(motif, texte))


def _point(famille: str, nom: str, manque: Iterable[str], bon: str) -> Point:
    m = sorted(set(manque))
    return Point(famille, nom, not m, bon if not m else ", ".join(m))


# ── Core ↔ interface ────────────────────────────────────────────────────────────────────────────────────────────────────


def _kinds_core() -> set[str]:
    """Les « media » que le Core montre : `ui_hook.show("kind", …)`, et les couples (kind, données) rendus par les flux."""
    vus: set[str] = set()
    for t in _core().values():
        if "show" not in t and "_etat\"" not in t:
            continue
        for n in ast.walk(ast.parse(t)):
            if isinstance(n, ast.Call) and n.args and getattr(n.func, "attr", getattr(n.func, "id", "")) in ("show", "_show", "montrer", "_montrer"):
                vus |= {c.value for c in ast.walk(n.args[0]) if isinstance(c, ast.Constant) and isinstance(c.value, str) and re.fullmatch(r"[a-z]+(_[a-z]+)*", c.value)}
            if isinstance(n, ast.Dict):
                d = {k.value: v for k, v in zip(n.keys, n.values, strict=True) if isinstance(k, ast.Constant)}
                t_, genre = d.get("t"), d.get("kind")
                if isinstance(t_, ast.Constant) and t_.value == "media" and isinstance(genre, ast.Constant):
                    vus.add(str(genre.value))
    return vus


def _kinds_ui() -> set[str]:
    t = _tout({p: x for p, x in _ui().items() if p.name != "demoScript.ts"})
    return _trouve(r'\bkind === "([a-z_]+)"', t) | _trouve(r'\bcase "([a-z_]+)":', t)


def core_interface() -> list[Point]:
    F, core, ui = "Core → interface", _tout(_core()), _tout(_ui())
    omarchy = "\n".join(t for r, s in ((OMARCHY / "plugin", ".qml"), (UI, ".py"), (CORE, ".js"), (OMARCHY / "bin", "")) for t in _textes(r, s).values())
    emis = _trouve(r'["\']t["\']: ?["\']([a-z_]+)["\']', core)
    lus = _trouve(r'\.t ===? "([a-z_]+)"', ui + omarchy) | _trouve(r'get\("t"\) == "([a-z_]+)"', omarchy)
    kinds, dits = _kinds_core(), _tout(_ui())
    return [
        _point(F, "chaque message envoyé est écouté", emis - lus - PERMIS["message"], f"{len(emis)} sortes de messages"),
        _point(F, "chaque fenêtre demandée par le Core existe à l'écran", {k for k in kinds if not re.search(rf'"{k}"|\b{k}:', dits)}, f"{len(kinds)} sortes de fenêtres et d'ordres"),
        _point(F, "l'écran n'attend rien que le Core n'envoie plus", {k for k in _trouve(r'\bm\.kind === "([a-z_]+)"', ui) if not re.search(rf'["\']{k}["\']', core)}, "aucune écoute morte"),
    ]


def interface_core() -> list[Point]:
    F, ui = "Interface → Core", _tout(_ui())
    surcouche, agent = (UI / "overlay.py").read_text(encoding="utf-8"), (CORE / "desktop/agent.py").read_text(encoding="utf-8")
    envoyes = _trouve(r'(?:postMessage|post|envoyer|dire|poste)\(["`]([a-z]+)[:"`]', ui)
    pris = _trouve(r'msg(?: ==|\.startswith\() ?"([a-z]+)', surcouche)
    verbes = _trouve(r'self\._tell\("([a-z]+)', surcouche)
    connus = _trouve(r'verb == "([a-z]+)"', agent) | {v for g in _trouve(r'verb in \(([^)]*)\)', agent) for v in _trouve(r'"([a-z]+)"', g)}
    plugin = _trouve(r'send\((?:on \? )?"([a-z]+)', "\n".join(_textes(OMARCHY / "plugin", ".qml").values()))
    emis = _trouve(r'''new (?:Custom)?Event\(["'](jarvis-[a-z-]+)["']''', ui + surcouche + "\n".join(_textes(CORE, ".js").values()))
    ecoutes = _trouve(r'addEventListener\("(jarvis-[a-z-]+)"', ui + "\n".join(_textes(CORE, ".js").values())) | {"jarvis-artefact-refus"}   # celui-là sert aux essais
    routes = _trouve(r'["\'^(](/[a-z]+)', "\n".join(t for p, t in _core().items() if "surfaces" in p.parts or p.name.startswith("tablette")) + surcouche)
    appels = _trouve(r'(?:lireRelais|lire|poster|envoyer|supprimer|demander|fetch|reglages|json)(?:<[^>]*>)?\(["`](/[a-z]+)', ui) - {"/_pont", "/monde", "/formes", "/i"}
    return [
        _point(F, "chaque bouton de l'écran a quelqu'un au bout", envoyes - pris, f"{len(envoyes)} ordres"),
        _point(F, "chaque ordre transmis est compris par le Core", (verbes | plugin) - connus, f"{len(verbes | plugin)} verbes"),
        _point(F, "les évènements de la page ont un émetteur et un auditeur", {f"{e} (jamais émis)" for e in ecoutes - emis} | {f"{e} (jamais écouté)" for e in emis - ecoutes}, f"{len(emis)} évènements"),
        _point(F, "chaque adresse lue par l'écran est servie", appels - routes, f"{len(appels)} adresses"),
    ]


# ── Les outils ──────────────────────────────────────────────────────────────────────────────────────────────────────────


@cache
def outils_declares() -> frozenset[str]:
    import tomllib

    return frozenset(o["nom"] for f in (CORE / "modules").rglob("module.toml") for o in tomllib.loads(f.read_text(encoding="utf-8")).get("outil", []))


def outils() -> list[Point]:
    F, table = "Outils ↔ constellation", (UI / "components/hud/sources.ts").read_text(encoding="utf-8")
    rang = {o for g in re.findall(r'\["[a-z]+", "[^"]+", \w+, \w+, "([^"]+)"\]', table) for o in g.split()}
    moteur = (CORE / "socle/moteur/agent_sdk.py").read_text(encoding="utf-8") + (CORE / "brain/missions.py").read_text(encoding="utf-8")
    # Ce que Claude apporte lui-même (web, compétences, lecture, experts). ToolSearch charge les autres : il ne se montre pas.
    claude = {o for g in re.findall(r"(?m)^\s*(?:builtin \+?=|CLAUDE_CODE =) [\[(](.*?)[\])]", moteur) for o in re.findall(r'"(\w+)"', g)} | {"Agent"}
    hors = claude | {"web_search", "Task", "palace_query"}      # et les noms des autres moteurs, la mémoire : sans module
    scene = re.search(r"SCENE_TOOLS = new Set\(\[(.*?)\]\)", (UI / "components/hud/JarvisHolo.tsx").read_text(encoding="utf-8"), re.S)
    composes = _trouve(r'"([a-zA-Z_]+)"', scene.group(1)) if scene else set()
    vrais = outils_declares() | hors
    return [
        _point(F, "chaque outil a sa famille à l'écran", outils_declares() - rang, f"{len(outils_declares())} outils"),
        _point(F, "chaque capacité de Claude a sa famille à l'écran", claude - rang, ", ".join(sorted(claude))),
        _point(F, "aucune famille ne cite un outil disparu", rang - vrais, f"{len(rang)} outils rangés"),
        _point(F, "aucune fenêtre n'attend un outil disparu", composes - vrais, f"{len(composes)} outils qui composent leur fenêtre"),
    ]


# ── Le rangement : ce que plus rien n'utilise ───────────────────────────────────────────────────────────────────────────


def modules_orphelins() -> set[str]:
    """Les modules Python qu'aucun autre n'importe, qu'aucune ligne de commande ni aucun service ne lance."""
    noms = {".".join(p.relative_to(CORE.parent).with_suffix("").parts).removesuffix(".__init__"): p for p in _textes(CORE, ".py")}
    vus: set[str] = set()
    for nom, p in noms.items():
        paquet = nom if p.name == "__init__.py" else nom.rpartition(".")[0]
        for n in ast.walk(ast.parse(_textes(CORE, ".py")[p])):
            cibles: list[str] = []
            if isinstance(n, ast.Import):
                cibles = [a.name for a in n.names]
            elif isinstance(n, ast.ImportFrom):
                base = n.module or ""
                if n.level:
                    haut = paquet.split(".")
                    base = ".".join([*haut[: len(haut) - n.level + 1], *([base] if base else [])])
                cibles = [base, *(f"{base}.{a.name}" for a in n.names)]
            vus |= {c for c in cibles if c != nom and not (_est_test(p) and c in noms)}
    ailleurs = "\n".join([*_textes(CORE, ".toml", ".py", ".md").values(), *_textes(OMARCHY, ".service", ".sh", ".py", "").values(),
                          *_textes(CORE.parent / "tests", ".py").values(), *_textes(CORE.parent / "scripts", ".py", ".sh").values()])
    orphelins = set()
    for nom, p in noms.items():
        if nom in vus or _est_test(p) or p.name in ("__init__.py", "__main__.py"):
            continue
        court = nom.rpartition(".")[2]
        if not re.search(rf'-m {re.escape(nom)}\b|"{re.escape(nom)}"|["/]{court}\.py|import {court}\b|import_module\(.*{court}', ailleurs):
            orphelins.add(nom.removeprefix("jarvis_core."))
    return orphelins


def rangement() -> list[Point]:
    F = "Rangement"
    from jarvis_core.socle.config import config

    ui, styles = _ui(), {p: t for d in ("app", "components") for p, t in _textes(UI / d, ".css").items()}
    texte = _tout(ui) + "\n".join(styles.values())
    seuls = {str(p.relative_to(UI)) for p in [*ui, *styles] if "app" not in p.relative_to(UI).parts[:1]
             and not re.search(rf'[/"\']{re.escape(p.name if p.suffix == ".css" else p.stem)}["\']', texte) and p.stem != "index"}
    tout = _tout({p: t for p, t in _core().items() if p.name != "config.py"}) + "\n".join(
        [*_textes(OMARCHY, ".py", ".sh", ".service", "", ".js").values(), *_textes(CORE, ".toml", ".js").values()])
    reglages = {f"{r.section}.{r.cle}" for r in config.SCHEMA if r.env and r.env not in tout and f"{r.section}.{r.cle}" not in tout}
    return [
        _point(F, "chaque fichier de l'interface sert", seuls, f"{len(ui) + len(styles)} fichiers"),
        _point(F, "chaque module du Core sert", modules_orphelins(), f"{len(_core())} modules"),
        _point(F, "chaque réglage affiché est lu par quelqu'un", reglages, f"{len(config.SCHEMA)} réglages"),
    ]


# ── Omarchy : la machine, telle qu'elle est ─────────────────────────────────────────────────────────────────────────────


def _dit(*argv: str) -> str:
    try:
        return subprocess.run(argv, capture_output=True, text=True, timeout=15, check=False).stdout
    except (OSError, subprocess.TimeoutExpired):
        return ""


def omarchy() -> list[Point]:
    F, maison = "Omarchy", Path.home()
    unites, bin_ = maison / ".config/systemd/user", maison / ".local/bin"
    voulues = {p.name for p in (OMARCHY / "systemd").iterdir()}
    code = _tout({p: t for p, t in _core().items() if "mesure" not in p.parts}) + "\n".join(_textes(UI, ".py").values())
    lances = _trouve(r'(?:which\(|_run\(|_spawn\(|\brun\(\[|Popen\(\[|create_subprocess_exec\(|_cmd\()\s*"([a-z][a-zA-Z0-9._-]+)"', code)
    absents_unites = {f"{u.name} → {m}" for u in unites.glob("jarvis-*.service") for m in _trouve(r"(?m)^ExecStart=[-@:+!]*(/\S+)", u.read_text(encoding="utf-8", errors="replace")) if not Path(m).exists()}
    connues = {" ".join(str(c.get("route", "")).split()) for c in _json(_dit("omarchy", "commands", "--json"))}
    dites = {" ".join(g) for g in re.findall(r'"(omarchy)", "([a-z][a-z-]*)", "([a-z][a-z-]*)"', code)}
    raccourcis = "\n".join(p.read_text(encoding="utf-8", errors="replace") for p in (maison / ".config/hypr").glob("*.lua"))
    residus = [p.name for p in unites.glob("jarvis-routine-*.timer") if _dit("systemctl", "--user", "is-enabled", p.name).strip() != "enabled"]
    sorties = _dit("systemctl", "--user", "--failed", "--plain", "--no-legend", "list-units", "jarvis*").split("\n")
    cli = _trouve(r'sub\.add_parser\("([a-z]+)"', (CORE / "cli.py").read_text(encoding="utf-8"))
    relais = re.search(r"^  (etat\|[a-z|]+)\)", (OMARCHY / "bin/jarvis").read_text(encoding="utf-8"), re.M)
    savoirs = maison / ".claude/skills"
    casses = {p.name for p in savoirs.glob("*") if p.is_symlink() and not p.exists()} | {n for n in ("jarvis", "omarchy") if not (savoirs / n / "SKILL.md").exists()}
    return [
        _point(F, "Claude a les compétences d'Omarchy et de Jarvis", casses, f"{sum(1 for _ in savoirs.glob('*/SKILL.md'))} compétences"),
        _point(F, "les services de Jarvis sont installés", {u for u in voulues if not (unites / u).exists()}, f"{len(voulues)} unités"),
        _point(F, "chaque service lance un programme qui existe", absents_unites, "tous présents"),
        _point(F, "aucun service de Jarvis en échec", {s.split()[0] for s in sorties if s.strip()}, "aucun"),
        _point(F, "les programmes dont le Core se sert sont installés", {b for b in lances if not shutil.which(b) and not (OMARCHY / "bin" / b).exists()}, f"{len(lances)} programmes"),
        _point(F, "les commandes Omarchy demandées existent", {d for d in dites if connues and not any(c.startswith(d) for c in connues)}, f"{len(dites)} commandes"),
        _point(F, "les raccourcis clavier mènent à une commande présente", {c for c in _trouve(r'"(jarvis-[a-z-]+)[ "]', raccourcis) if not shutil.which(c) and not (bin_ / c).exists()}, "tous"),
        _point(F, "les liens posés dans ~/.local/bin sont valides", {p.name for p in bin_.glob("jarvis*") if p.is_symlink() and not p.exists()}, "tous"),
        _point(F, "la commande « jarvis » connaît tout ce que le Core sait faire", cli - set(relais.group(1).split("|") if relais else ()), f"{len(cli)} commandes"),
        _point(F, "aucune minuterie abandonnée", residus, "aucune"),
    ]


def _json(texte: str) -> list[dict[str, object]]:
    try:
        d = json.loads(texte)
    except ValueError:
        return []
    d = d.get("commands", []) if isinstance(d, dict) else d
    return [x for x in d if isinstance(x, dict)] if isinstance(d, list) else []


def du_code() -> list[Point]:
    return [*core_interface(), *interface_core(), *outils(), *rangement()]


def main(argv: list[str] | None = None) -> int:
    points = [*du_code(), *omarchy()]
    if "--json" in (sys.argv[1:] if argv is None else argv):
        print(json.dumps([asdict(p) for p in points], ensure_ascii=False, indent=1))
    else:
        famille = ""
        for p in points:
            if p.famille != famille:
                famille = p.famille
                print(f"\n{famille}")
            print(f"  {'✓' if p.ok else '✗'} {p.nom} : {p.detail}")
        n = sum(not p.ok for p in points)
        print(f"\n{len(points) - n} points sur {len(points)} en harmonie." + (f" {n} à voir." if n else ""))
    return int(any(not p.ok for p in points))


if __name__ == "__main__":
    raise SystemExit(main())
