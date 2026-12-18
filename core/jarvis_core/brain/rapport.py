"""Le rapport de la journée (14/10, cahier des charges §5.2) : rédigé le soir, gardé, lu par Jarvis quand on le demande.

Chaque soir à `JARVIS_RAPPORT_SOIR` (« 20:00 » par défaut ; « 0 » le coupe), le veilleur (`desktop/proactive.py`)
RÉDIGE le rapport du jour, une seule fois (`~/.local/state/jarvis/rapport-soir.txt`), et le GARDE :
  - en données : `~/.local/state/jarvis/rapports/AAAA-MM-JJ.json` (pour les fenêtres) ;
  - en mémoire lisible : la note Obsidian `Jarvis/Rapports/AAAA-MM-JJ.md` (si le coffre est là).
Il n'est PAS envoyé sur le téléphone (choix du propriétaire, 14/10) ; `JARVIS_RAPPORT_TELEPHONE=1` l'y envoie aussi.

Quand le propriétaire demande « le brief de la journée », l'outil `journee` (`journee_tools.py`) relit le rapport (ou le
rédige sur le moment avant l'heure du soir) et le montre dans l'interface, avec des fenêtres ; Jarvis le raconte.

Contenu : les évènements du jour (alertes d'abord, missions comprises), l'état du ProDesk (température actuelle, max du
jour et sa courbe heure par heure, disque, mémoire, services), le temps d'écran des iPads, l'avancement des projets de
l'orchestrateur. Lecture seule, sans réseau ni modèle (sauf Home Assistant pour les iPads).
"""
from __future__ import annotations

import json
import os
import time
from datetime import datetime
from pathlib import Path
from typing import Any

ETAT = Path.home() / ".local/state/jarvis/rapport-soir.txt"
DOSSIER = Path.home() / ".local/state/jarvis/rapports"


def heure() -> tuple[int, int] | None:
    brut = os.environ.get("JARVIS_RAPPORT_SOIR", "20:00").strip()
    if brut in ("", "0", "off", "non"):
        return None
    try:
        h, _, m = brut.partition(":")
        return max(0, min(23, int(h))), max(0, min(59, int(m or 0)))
    except ValueError:
        return 20, 0


def a_rediger(maintenant: datetime | None = None) -> bool:
    """Vrai si l'heure du rapport est passée et qu'il n'est pas encore rédigé aujourd'hui."""
    h = heure()
    if h is None:
        return False
    maintenant = maintenant or datetime.now()
    if (maintenant.hour, maintenant.minute) < h:
        return False
    try:
        return ETAT.read_text(encoding="utf-8").strip() != maintenant.strftime("%Y-%m-%d")
    except OSError:
        return True


def marquer_redige(maintenant: datetime | None = None) -> None:
    ETAT.parent.mkdir(parents=True, exist_ok=True)
    ETAT.write_text((maintenant or datetime.now()).strftime("%Y-%m-%d"), encoding="utf-8")


def _projets() -> list[dict[str, Any]]:
    try:
        from jarvis_core.modules.satellites.satellite_salon.salon_gateway import etat_projets

        return [{"projet": p["projet"], "integres": p["lots_integres"], "total": p["lots_total"],
                 "agents": p.get("agents_au_travail") or 0} for p in etat_projets()]
    except Exception:  # noqa: BLE001 — un projet illisible ne bloque pas le rapport
        return []


def _ipads() -> dict[str, int]:
    try:
        from .tablettes import minutes

        return minutes()
    except Exception:  # noqa: BLE001
        return {}


def rediger(sante: Any | None = None, maintenant: datetime | None = None) -> dict[str, Any]:
    """Le rapport du jour, en données (ce qui est connu du Core au moment de l'appel)."""
    from .evenements import historique

    maintenant = maintenant or datetime.now()
    minuit = maintenant.replace(hour=0, minute=0, second=0, microsecond=0)
    evs = [e for e in historique(200, depuis_s=max(1.0, time.time() - minuit.timestamp())) if e.priorite >= 2]
    evs.sort(key=lambda e: (-e.priorite, -e.quand))
    prodesk: dict[str, Any] = {}
    if sante is not None:
        d = sante.derniere or {}
        jour = maintenant.strftime("%Y-%m-%d")
        prodesk = {"resume": sante.resume(), "temperature": d.get("temp"), "memoire_libre": d.get("memoire"),
                   "disques": d.get("disques") or {}, "alertes": sorted(sante.alertes),
                   "temp_max": sante.temp_max[1] if sante.temp_max[0] == jour else None,
                   "courbe": {str(h): round(v) for h, v in sorted(sante.courbe[1].items())} if sante.courbe[0] == jour else {}}
    return {
        "date": maintenant.strftime("%Y-%m-%d"), "redige_a": maintenant.strftime("%H:%M"),
        "evenements": [{"heure": datetime.fromtimestamp(e.quand).strftime("%H:%M"), "source": e.source,
                        "texte": e.texte, "priorite": e.priorite} for e in evs[:30]],
        "alertes": sum(e.priorite >= 4 for e in evs),
        "prodesk": prodesk, "ipads": _ipads(), "projets": _projets(),
    }


def texte(r: dict[str, Any]) -> str:
    """Le rapport en clair (note Obsidian, notification, lecture par Jarvis)."""
    from .tablettes import duree

    lignes = [f"# Rapport du {datetime.strptime(r['date'], '%Y-%m-%d'):%d/%m/%Y} (rédigé à {r['redige_a']})", ""]
    evs = r.get("evenements") or []
    if evs:
        lignes.append(f"**Journée** : {len(evs)} évènement(s)" + (f", dont {r['alertes']} alerte(s)." if r.get("alertes") else "."))
        lignes += [f"- {e['heure']} · {e['texte']}" for e in evs[:12]]
    else:
        lignes.append("**Journée** : rien à signaler.")
    if r.get("prodesk"):
        lignes += ["", f"**ProDesk** : {r['prodesk'].get('resume', '')}"]
    if r.get("ipads"):
        lignes += ["", "**iPads** : " + ", ".join(f"{n} {duree(m)}" for n, m in r["ipads"].items()) + "."]
    if r.get("projets"):
        lignes += ["", "**Projets** : " + " ; ".join(f"{p['projet']} {p['integres']}/{p['total']} lots" for p in r["projets"][:6]) + "."]
    return "\n".join(lignes)


def garder(r: dict[str, Any]) -> Path:
    """Le rapport est gardé : données (fenêtres) et note Obsidian (mémoire lisible)."""
    DOSSIER.mkdir(parents=True, exist_ok=True)
    f = DOSSIER / f"{r['date']}.json"
    f.write_text(json.dumps(r, ensure_ascii=False, indent=1), encoding="utf-8")
    os.chmod(f, 0o600)
    try:
        from jarvis_core.modules.memoire.memoire.notes_tools import _vault

        v = _vault()
        if v is not None and v.is_dir():
            note = v / "Jarvis" / "Rapports" / f"{r['date']}.md"
            note.parent.mkdir(parents=True, exist_ok=True)
            note.write_text(texte(r) + "\n", encoding="utf-8")
    except Exception:  # noqa: BLE001 — pas de coffre : les données suffisent
        pass
    return f


def lire(jour: str = "") -> dict[str, Any] | None:
    """Le rapport gardé d'un jour (AAAA-MM-JJ ; vide = le plus récent)."""
    try:
        fichiers = sorted(DOSSIER.glob("*.json"))
    except OSError:
        return None
    if jour:
        fichiers = [f for f in fichiers if f.stem == jour]
    if not fichiers:
        return None
    try:
        return json.loads(fichiers[-1].read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def rediger_et_garder(sante: Any | None = None) -> tuple[dict[str, Any], bool]:
    """Le soir : rédige, garde, et (sur demande seulement) envoie au téléphone. → (rapport, envoyé ?)."""
    r = rediger(sante)
    garder(r)
    envoye = False
    if os.environ.get("JARVIS_RAPPORT_TELEPHONE", "0").strip() == "1":
        from jarvis_core.modules.communication.messages import ntfy_tools

        envoye = ntfy_tools.envoyer(f"Rapport du {r['date'][8:]}/{r['date'][5:7]}", texte(r).split("\n", 2)[-1],
                                    priorite=3, tags=["memo"], volet="projets")[0]
    return r, envoye


__all__ = ["a_rediger", "garder", "heure", "lire", "marquer_redige", "rediger", "rediger_et_garder", "texte"]
