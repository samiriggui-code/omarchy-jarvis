"""Journal de séance dans Obsidian (mémoire persistante).

Quand un personnage est actif (Ève avec un enfant…), chaque échange est noté dans
le coffre : Jarvis/Séances/<Prénom> AAAA-MM-JJ.md (heure, qui parle, quoi —
clics du quiz compris). La fiche de la personne, Jarvis/Proches/<Prénom>.md,
est régénérée depuis sa mémoire (people.json) à chaque séance.
"""
from __future__ import annotations

import logging
import re
from datetime import datetime
from pathlib import Path

logger = logging.getLogger("jarvis.journal")
_open_files: set[Path] = set()


def _vault() -> Path | None:
    from jarvis_core.modules.memoire.memoire.notes_tools import _vault as v

    p = v()
    return p if p and p.is_dir() else None


def _who() -> tuple[str | None, str | None]:
    from jarvis_core.modules.famille.personas import personas

    act = personas.active_persona()
    sp = personas.active_speaker()
    return (act[1]["name"] if act else None), (sp["name"] if sp else None)


def _profile(vault: Path, name: str) -> None:
    from jarvis_core.modules.famille.personas import personas

    from jarvis_core.memoire.acces import Demandeur

    p = personas.recall(name, limit=40, pour=Demandeur())   # une note du coffre : rien de ce qu'un autre adulte a confié
    if not p:
        return
    f = vault / "Jarvis" / "Proches" / f"{p['name']}.md"
    f.parent.mkdir(parents=True, exist_ok=True)
    lines = [f"# {p['name']}", ""]
    for k, lab in (("relation", "Lien"), ("age", "Âge"), ("birth", "Naissance")):
        if p.get(k):
            lines.append(f"- **{lab}** : {p[k]}")
    if p.get("interests"):
        lines.append(f"- **Aime** : {', '.join(p['interests'])}")
    lines += ["", "## Ce que Jarvis retient", ""]
    lines += [f"- {m['fact']}  _({m.get('t', '')[:10]})_" for m in p.get("memories", [])]
    seances = sorted((vault / "Jarvis" / "Séances").glob(f"{p['name']} *.md"))
    if seances:
        lines += ["", "## Séances", ""] + [f"- [[{s.stem}]]" for s in seances[-20:]]
    f.write_text("\n".join(lines) + "\n", encoding="utf-8")


def log(role: str, text: str) -> None:
    """role : "user" (l'enfant / l'utilisateur) ou "jarvis" (le personnage)."""
    try:
        persona, speaker = _who()
        if not persona:
            return
        from jarvis_core.memoire import acces

        if acces.auteur():                       # la séance d'un autre adulte n'entre pas dans les notes du propriétaire
            return
        vault = _vault()
        if vault is None:
            return
        who = speaker or "Utilisateur"
        f = vault / "Jarvis" / "Séances" / f"{who} {datetime.now():%Y-%m-%d}.md"
        f.parent.mkdir(parents=True, exist_ok=True)
        if not f.exists():
            f.write_text(f"# Séance de {who} avec {persona} — {datetime.now():%d/%m/%Y}\n\n", encoding="utf-8")
        if f not in _open_files:
            _open_files.add(f)
            with f.open("a", encoding="utf-8") as fh:
                fh.write(f"\n## {datetime.now():%H:%M} — avec {persona}\n\n")
        clean = re.sub(r"\s+", " ", text).strip()
        if role == "user":
            line = f"- **{who}** : {clean.lstrip('▸ ').strip()}" if clean.startswith("▸") else f"- **{who}** : « {clean} »"
        else:
            line = f"  - *{persona}* : {clean}"
        with f.open("a", encoding="utf-8") as fh:
            fh.write(f"{line}  _{datetime.now():%H:%M}_\n")
        if speaker and role == "user":
            _profile(vault, speaker)
    except Exception as exc:  # noqa: BLE001 — le journal ne doit jamais gêner la conversation
        logger.debug("journal : %s", exc)
