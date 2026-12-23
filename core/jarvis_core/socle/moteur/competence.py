"""La compétence `jarvis` : le mode d'emploi de Jarvis pour N'IMPORTE QUEL agent (CDC §5.1, comme Omarchy).

Omarchy publie un seul `SKILL.md` (`/usr/share/omarchy/default/agents/skills/omarchy`), lié dans le dossier de
compétences de chaque agent (`~/.agents/skills`, `~/.claude/skills`, `~/.codex/skills`) : Claude Code, Codex, Grok,
Gemini, opencode, Pi… le lisent et pilotent Omarchy. Jarvis fait pareil pour son Core : la compétence dit ce que Jarvis
sait faire, destination par destination, quels outils appeler (serveur MCP `jarvis`) et ce qui est refusé.

Elle est GÉNÉRÉE depuis le registre des modules (`socle/registre/modules.py`) et le catalogue des outils
(`brain/omarchy_tools.py`) : un outil ajouté ou déplacé y apparaît au prochain démarrage du Core, rien à recopier.

    cd core && .venv/bin/python -m jarvis_core.socle.moteur.competence            # affiche la compétence
    cd core && .venv/bin/python -m jarvis_core.socle.moteur.competence --publier  # l'écrit et la lie chez les agents

Publication (au démarrage du Core, `JARVIS_COMPETENCE=0` la coupe) :
  - écrite dans `~/.local/share/jarvis/skills/jarvis/SKILL.md` (réécrite seulement si elle a changé) ;
  - liée (lien symbolique `jarvis`) dans chaque dossier de compétences d'agent qui EXISTE déjà ; un dossier `jarvis`
    qui n'est pas notre lien n'est jamais touché.
"""
from __future__ import annotations

import logging
import os
import re
import sys
from pathlib import Path

logger = logging.getLogger("jarvis.competence")

NOM = "jarvis"
SOURCE = Path.home() / ".local/share/jarvis/skills" / NOM
DOSSIERS_AGENTS = (
    Path.home() / ".agents/skills",
    Path.home() / ".claude/skills",
    Path.home() / ".codex/skills",
)

_DESCRIPTION = (
    "REQUIRED to act through Jarvis, the voice assistant of this home computer (Omarchy, ProDesk): its body (interface, "
    "camera, sound), the desktop, the house (TVs, Plex, Freebox, Home Assistant lights and heating), messages "
    "(WhatsApp, mail, calendar), dev projects and servers, memory and notes, the family, the satellites and the "
    "outside world. Use when the user asks Jarvis to do, show, find or remember something, or when tools named "
    "mcp__jarvis__* (or mcp__socle__*, mcp__<destination>__*) are available. Tells which Jarvis tool fits each "
    "request, the risk level of each tool, and what is always refused (critical actions need the owner's voice and face)."
)


def _premiere_phrase(texte: str, limite: int = 150) -> str:
    """La première phrase d'une description d'outil, sur une ligne."""
    t = " ".join((texte or "").split())
    m = re.search(r"(?<!\bex\.)(?<!\bcf\.)(?<=[.!?])\s(?=[A-ZÀ-ÖØ-Þ])", t)    # pas après « ex. », « cf. »
    if m and m.start() <= limite:
        return t[: m.start()]
    return t if len(t) <= limite else t[: limite - 1].rsplit(" ", 1)[0] + "…"


def generer() -> str:
    """Le texte complet du SKILL.md, depuis le registre et le catalogue."""
    from jarvis_core.socle.registre import modules as R
    from jarvis_core.brain.omarchy_tools import SOCLE, TOOLS
    from jarvis_core.socle.moteur.regles_outils import REPERES

    descr = {t.name: t.description or "" for t in TOOLS}
    connus = set(descr)
    lignes: list[str] = [
        "---",
        f"name: {NOM}",
        "description: >",
        *[f"  {l}" for l in _plier(_DESCRIPTION, 110)],
        "---",
        "",
        "# Jarvis",
        "",
        "Jarvis est l'assistant vocal de la maison, sur le ProDesk (Omarchy, Hyprland). Son Core (`jarvis-core.service`) "
        "tient le corps : réveil, voix, caméra, interface, et des outils servis en MCP. Le cerveau qui les utilise peut "
        "être Claude (par défaut), Grok, Codex, Gemini ou un autre agent : cette compétence est la même pour tous.",
        "",
        "## Comment appeler Jarvis",
        "",
        "- **Dans le cerveau de Jarvis** : les outils sont déjà là (serveurs `socle` et un serveur par destination ; "
        "les outils différés se chargent avec ToolSearch).",
        "- **Depuis un autre agent** : le serveur MCP `jarvis` (HTTP local, `http://127.0.0.1:8771/mcp`, jeton "
        "`JARVIS_MCP_TOKEN` en `Authorization: Bearer`). Les outils s'appellent `mcp__jarvis__<outil>`. Il n'expose que "
        "ce que son profil permet ; un outil absent de ta liste n'est pas permis : ne le contourne pas (pas de shell à la "
        "place).",
        "- Lis la description de l'outil avant de t'en servir : elle contient ses règles d'usage.",
        "",
        "## Règles qui ne changent pas, quel que soit le cerveau",
        "",
        "- Tu parles à voix haute, en français : une ou deux phrases, sans markdown, sans liste, sans emoji.",
        "- Les actions **critiques** (porte, alimentation d'une machine, production, réseau ou système en root, "
        "identités) exigent la voix ET le visage du propriétaire, vérifiés par le Core. Depuis une session distante, "
        "elles sont refusées : dis-le, ne cherche pas d'autre chemin.",
        "- Un enfant qui parle, ou un dialogue avec une autre IA, verrouille les actions : l'outil refuse, tu l'annonces.",
        "- N'invente jamais un résultat d'outil. Si un outil échoue, dis ce qui a échoué en une phrase.",
        "- Ne relance pas une action déjà faite parce que tu n'as pas vu sa réponse : vérifie d'abord (outils de lecture).",
        "",
        "## Où aller pour quoi",
        "",
        REPERES,
        "",
        "## Destinations, modules et outils",
        "",
        "Niveau de risque : **lecture** (consulte, montre), **action** (change quelque chose, avec garde-fous), "
        "**critique** (voix et visage du propriétaire). ⚓ = outil du socle, toujours chargé.",
        "",
    ]
    vus: set[str] = set()
    for dest, titre in R.DESTINATIONS.items():
        mods = [m for m in R.modules() if m.destination == dest]
        if not mods:
            continue
        lignes += [f"### {titre}", ""]
        for m in mods:
            lignes.append(f"**{m.nom}** : {m.mission}")
            lignes.append("")
            for o in m.outils:
                if o.nom not in connus:
                    continue
                vus.add(o.nom)
                ancre = " ⚓" if o.nom in SOCLE else ""
                lignes.append(f"- `{o.nom}`{ancre} ({o.risque}) : {_premiere_phrase(descr[o.nom])}")
            for ext in m.externes:
                lignes.append(f"- `{ext}` (lecture, serveur MCP à part)")
            lignes.append("")
    hors = sorted(connus - vus)
    if hors:
        lignes += ["### Hors registre", ""]
        lignes += [f"- `{n}` : {_premiere_phrase(descr[n])}" for n in hors]
        lignes.append("")
    lignes += [
        "## Ce que Jarvis ne fait pas par cette compétence",
        "",
        "- Coder dans ses propres dépôts : c'est le travail de Claude Code, à la demande du propriétaire.",
        "- Parler : la voix (ElevenLabs) est faite par le Core à partir de ta réponse texte. N'appelle aucun outil de "
        "synthèse vocale pour répondre.",
        "",
    ]
    return "\n".join(lignes)


def _plier(texte: str, largeur: int) -> list[str]:
    mots, out, cour = texte.split(), [], ""
    for m in mots:
        if cour and len(cour) + 1 + len(m) > largeur:
            out.append(cour)
            cour = m
        else:
            cour = f"{cour} {m}" if cour else m
    if cour:
        out.append(cour)
    return out


def texte_cerveau() -> str:
    """La compétence publiée, plus les règles de voix, pour un cerveau qui ne lit pas les dossiers de compétences."""
    fichier = SOURCE / "SKILL.md"
    try:
        texte = fichier.read_text(encoding="utf-8") if fichier.is_file() else ""
    except OSError:
        texte = ""
    if not texte.strip():
        texte = generer()
    from jarvis_core.socle.moteur.agent_sdk import _regles_voix

    return texte.rstrip() + "\n\n" + _regles_voix()


def publier(source: Path = SOURCE, dossiers: tuple[Path, ...] = DOSSIERS_AGENTS) -> dict[str, str]:
    """Écrit la compétence et la lie chez les agents. Rend {chemin: ce qui a été fait} pour le journal."""
    fait: dict[str, str] = {}
    texte = generer()
    fichier = source / "SKILL.md"
    try:
        ancien = fichier.read_text(encoding="utf-8") if fichier.is_file() else ""
    except OSError:
        ancien = ""
    if ancien != texte:
        source.mkdir(parents=True, exist_ok=True)
        tmp = fichier.with_suffix(".md.tmp")
        tmp.write_text(texte, encoding="utf-8")
        tmp.replace(fichier)
        fait[str(fichier)] = "écrite" if not ancien else "mise à jour"
    for d in dossiers:
        if not d.is_dir():
            continue                                    # l'agent n'est pas installé : on ne crée pas son dossier
        lien = d / NOM
        if lien.is_symlink():
            if Path(os.readlink(lien)) == source:
                continue
            fait[str(lien)] = "lien ignoré : pointe ailleurs"
            continue
        if lien.exists():
            fait[str(lien)] = "ignoré : une compétence « jarvis » qui n'est pas la nôtre existe déjà"
            continue
        lien.symlink_to(source, target_is_directory=True)
        fait[str(lien)] = "lien créé"
    return fait


def publier_au_demarrage() -> None:
    """Appelée par le Core au démarrage (fil à part) : jamais bloquante, jamais fatale."""
    if os.environ.get("JARVIS_COMPETENCE", "1").strip() == "0":
        return
    try:
        fait = publier()
    except Exception as exc:  # noqa: BLE001
        logger.warning("compétence jarvis non publiée : %s", exc)
        return
    for chemin, quoi in fait.items():
        logger.info("compétence jarvis · %s · %s", quoi, chemin)


def main(argv: list[str]) -> int:
    if "--publier" in argv:
        for chemin, quoi in publier().items():
            print(f"{quoi} : {chemin}")
        return 0
    print(generer())
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
