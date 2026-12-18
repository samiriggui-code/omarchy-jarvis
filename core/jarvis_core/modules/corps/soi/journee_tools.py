"""Le brief de la journée (14/10) : Jarvis relit le rapport du soir et le montre dans l'interface, avec des fenêtres.

Le rapport est rédigé et gardé chaque soir par le veilleur (`rapport.py`). Avant l'heure du soir, ou s'il manque, il est
rédigé sur le moment avec ce que le Core sait déjà (même santé du ProDesk que le veilleur). Lecture seule.

Fenêtres (`display`) : les chiffres de la journée, la courbe de température du ProDesk heure par heure, la frise des
évènements, le temps d'écran des iPads face à la limite, l'avancement des projets.
"""
from __future__ import annotations

import asyncio
from datetime import datetime, timedelta
from typing import Any

from claude_agent_sdk import tool

from jarvis_core.socle.util._proc import _text


def _panneaux(r: dict[str, Any], *, ipads: bool = True) -> list[dict[str, Any]]:
    from jarvis_core.brain.tablettes import duree, seuil_min

    pd = r.get("prodesk") or {}
    stats = [{"label": "Alertes", "value": r.get("alertes", 0)},
             {"label": "Évènements", "value": len(r.get("evenements") or [])}]
    if pd.get("temp_max") is not None:
        stats.append({"label": "Processeur, max du jour", "value": round(pd["temp_max"]), "unit": "°C"})
    for point, pct in (pd.get("disques") or {}).items():
        stats.append({"label": f"Disque {point}", "value": round(pct), "unit": "%"})
    if pd.get("memoire_libre") is not None:
        stats.append({"label": "Mémoire libre", "value": round(pd["memoire_libre"]), "unit": "%"})
    p: list[dict[str, Any]] = [{"type": "stats", "title": "La journée", "zone": "L", "items": stats[:6]}]
    courbe = pd.get("courbe") or {}
    if len(courbe) >= 2:
        p.append({"type": "chart", "title": "Température du ProDesk", "subtitle": "max par heure, °C", "zone": "R",
                  "kind": "line", "labels": [f"{h} h" for h in courbe], "series": [{"name": "°C", "values": list(courbe.values())}]})
    evs = r.get("evenements") or []
    if evs:
        p.append({"type": "timeline", "title": "Ce qui s'est passé", "zone": "B",
                  "items": [{"date": e["heure"], "title": e["texte"][:90], "text": e["source"]} for e in evs[:10]]})
    if ipads and r.get("ipads"):
        limite = seuil_min()
        p.append({"type": "progress", "title": "Temps d'écran des iPads", "subtitle": f"limite {duree(limite)}", "zone": "R",
                  "items": [{"label": f"{n} · {duree(m)}", "value": m, "max": limite} for n, m in r["ipads"].items()]})
    if r.get("projets"):
        p.append({"type": "progress", "title": "Projets", "zone": "L",
                  "items": [{"label": x["projet"], "value": x["integres"], "max": max(1, x["total"])} for x in r["projets"][:6]]})
    return p[:6]


def _sante_du_veilleur() -> Any:
    """La santé suivie par le veilleur (courbe et max du jour), sinon une mesure sur le moment."""
    from jarvis_core.brain import sante

    s = sante.INSTANCE or sante.Sante()
    if not s.derniere:
        s.verifier()
    return s


@tool(
    "journee",
    "Le brief de la JOURNÉE (« le brief de la journée », « comment s'est passée la journée », « le rapport de "
    "ce soir / d'hier ») : relit le rapport du soir gardé par Jarvis (ou le rédige sur le moment) et l'affiche "
    "dans l'interface en fenêtres (chiffres, courbe de température du ProDesk, frise des évènements, temps "
    "d'écran des iPads, projets). Champs : jour (« aujourd'hui » par défaut, « hier », ou AAAA-MM-JJ), sans_ipads "
    "(true pendant le brief général ou devant du monde : le temps d'écran des enfants n'est ni affiché ni lu). Raconte-le "
    "ensuite naturellement, en commentant les fenêtres ; ne récite pas la liste. Différent de `brief` (la visite "
    "guidée de tes systèmes).",
    {"type": "object", "properties": {"jour": {"type": "string"}, "sans_ipads": {"type": "boolean"}},
     "additionalProperties": False},
)
async def journee(a: dict[str, Any]) -> dict[str, Any]:
    from jarvis_core.brain import rapport
    from jarvis_core.socle.util import ui_hook
    from jarvis_core.modules.corps.interface.display_tools import _prepare

    jour = str(a.get("jour") or "").strip().lower()
    aujourd_hui = datetime.now().strftime("%Y-%m-%d")
    date = {"": aujourd_hui, "aujourd'hui": aujourd_hui, "aujourdhui": aujourd_hui,
            "hier": (datetime.now() - timedelta(days=1)).strftime("%Y-%m-%d")}.get(jour, jour)
    r = await asyncio.to_thread(rapport.lire, date)
    en_cours = False
    if r is None and date == aujourd_hui:
        r = await asyncio.to_thread(lambda: rapport.rediger(_sante_du_veilleur()))
        en_cours = True
    if r is None:
        return _text(f"pas de rapport gardé pour le {date} (les rapports sont rédigés le soir, depuis le 14/10)", error=True)
    if a.get("sans_ipads"):
        r = {**r, "ipads": {}}
    panels = [x for x in (_prepare(p) for p in _panneaux(r)) if not isinstance(x, str)]
    if panels:
        if ui_hook.emit is not None:
            ui_hook.emit({"t": "ui_cmd", "cmd": "open"})
        quand = "en cours de journée" if en_cours else f"rédigé à {r.get('redige_a', '?')}"
        ui_hook.show("display", title=f"La journée du {r['date'][8:]}/{r['date'][5:7]}", subtitle=quand,
                     mode="replace", panels=panels)
    return _text(("[Rapport rédigé sur le moment : la journée n'est pas finie.]\n" if en_cours else "")
                 + rapport.texte(r) + "\n\n[Fenêtres affichées. Raconte la journée en deux ou trois phrases vivantes, "
                 "en commentant ce qui s'affiche ; une alerte d'abord s'il y en a.]")


JOURNEE_TOOLS = [journee]

__all__ = ["JOURNEE_TOOLS"]
