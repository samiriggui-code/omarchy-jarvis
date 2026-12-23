"""Ce que Jarvis affiche, VU pour de vrai : son interface (fenêtres, zone, lecture, âge, ce qui a disparu) et les bureaux
d'Omarchy (qui occupe quoi, ce qui est à lui). Et la réorganisation de SES propres fenêtres pour faire de la place.

L'état de l'interface est tenu par la page elle-même (JarvisHolo → ui_hook.etat_interface), pas déduit des outils : le 12/10,
une vidéo YouTube avait disparu sans que Jarvis le sache, et « player resume » répondait « lecture ».
Jamais une fenêtre du propriétaire (VS Code, ses applis) n'est fermée ni déplacée : seulement celles de Jarvis.
"""
from __future__ import annotations

import json
import time
from typing import Any

from claude_agent_sdk import tool

from jarvis_core.socle.util._proc import _child, _text

MAX_PANNEAUX = 4      # deux par colonne (Stage.tsx)


def resume_interface() -> dict[str, Any]:
    from jarvis_core.socle.util import ui_hook

    e = ui_hook.etat_interface or {}
    age = round(time.time() - float(e.get("recu") or 0)) if e else None
    fen = e.get("fenetres") or []
    return {
        "interface_affichee": ui_hook.interface_visible,
        "etat_vu_il_y_a_s": age,
        "fenetres": fen, "nombre": len(fen), "place_restante": max(0, MAX_PANNEAUX - len(fen)),
        "rangees_en_icones": e.get("rangees") or [], "titre": e.get("titre") or "", "saisie_ouverte": bool(e.get("saisie")),
        "disparues_recemment": [{"type": f.get("type"), "titre": f.get("titre"), "il_y_a_s": round(time.time() - f["quand"])}
                                for f in ui_hook.fermetures if time.time() - f.get("quand", 0) < 900],
    }


_SUR_UNE_FICHE = {"devant": "devant les autres", "derriere": "en retrait, derrière les autres", "replier": "repliée sur son titre, à sa place",
                  "deplier": "dépliée", "poser": "posée"}
_OU = ("gauche", "droite", "haut", "bas", "centre")


def _fiche(action: str, pid: str, ou: str) -> dict[str, Any]:
    """Un ordre sur UNE fiche de l'interface (22/12) : devant, derrière, repliée sur son titre, posée d'un côté. « devant » ramène aussi
    une fiche rangée dans la barre du bas, ou cachée sur une autre page : c'est « reviens sur… »."""
    from jarvis_core.socle.util import ui_hook

    e = ui_hook.etat_interface or {}
    a_l_ecran = any(f.get("id") == pid for f in (e.get("fenetres") or []))
    rangee = any(pid == g.get("cle") or pid in (g.get("ids") or []) for g in (e.get("rangees") or []))
    if not pid or not (a_l_ecran or (rangee and action == "devant")):
        return _text(f"aucune fiche « {pid} » {'à l’écran, elle est rangée' if rangee else 'à l’écran'} (affichage etat pour les voir)", error=True)
    if action == "poser":
        mots = [m for m in _OU if m in ou.lower()]
        if not mots:
            return _text("où la poser ? gauche, droite, haut, bas ou centre", error=True)
        ui_hook.show("ui_layout", op=action, id=pid, ou=" ".join(mots))
        return _text("fiche posée : " + ", ".join(mots))
    ui_hook.show("ui_layout", op=action, id=pid)
    return _text("fiche " + _SUR_UNE_FICHE[action])


@tool(
    "affichage",
    "Ce qui est RÉELLEMENT affiché, avant de montrer quoi que ce soit, et la réorganisation de TES fenêtres. "
    "action etat : l'interface JARVIS (fenêtres : type, titre, zone L/R/B, lecture en cours, âge ; icônes rangées ; "
    "fenêtres disparues récemment) ET les bureaux 1 à 5 d'Omarchy (fenêtres, à toi ou à lui, bureau où il est, inactivité). "
    "Les fenêtres de l'interface RESTENT jusqu'à ce qu'on les ferme ou les range : ne range ou ne ferme rien sans qu'on te le "
    "demande. BARRE DU BAS (scènes repliées) — action ranger / fermer : un panneau (`id` vu dans etat) passe en icône ou se ferme "
    "(fermer marche aussi sur une icône : `id` = sa cle) ; action rouvrir : une icône rangée (`id` = cle vue dans "
    "etat.interface.rangees_en_icones) revient à l'écran ; action bureau : aller sur le bureau `bureau` (1 à 5 ; l'interface "
    "s'efface) ; action montrer_fenetre : afficher une fenêtre du PC (`address` vue dans etat : VS Code, navigateur…), "
    "l'interface s'efface ; action interface : l'interface revient par-dessus (« range VS Code », « reviens »). "
    "action constellation : ta CONSTELLATION, la vue de toutes tes familles autour de l'orbe (« lance ta constellation », « l'interface "
    "constellation ») ; `id` = fermer pour la ranger. Ce n'est ni un projet ni une branche : ne cherche rien, appelle l'action. "
    "« replie tout », « range tout » : ranger avec `id` = tout ; « ferme tout » : fermer avec `id` = tout ; les notes : `id` = notes. "
    "action agrandir / reduire : un panneau (la vidéo YouTube md-youtube…) passe en grand au centre ou revient à sa place, "
    "SANS couper la lecture — ne clique JAMAIS à l'écran pour ça ; action defiler : fait défiler le contenu d'une fenêtre "
    "(`id`, `sens` : bas, haut, page_bas, page_haut, debut, fin ; `fois` pour répéter) — la bibliothèque de films, une liste "
    "longue… ; etat donne pour chaque fenêtre son « defilement » (pct, en_haut, en_bas) : défile jusqu'à en_bas si on te "
    "demande de tout parcourir ; "
    "action devant : une fiche passe devant les autres, ou revient si elle est rangée ou sur une autre page (« reviens sur… ») ; "
    "derriere : en retrait ; replier / deplier : réduite à son titre, sur place ; poser : `ou` = gauche, droite, haut, bas ou "
    "centre. etat dit pour chaque fiche si elle est visible, où, et devant ou derrière. "
    "action fermer_fenetre / deplacer_fenetre : une fenêtre d'un bureau (`address` vu dans etat, `bureau` pour déplacer) — "
    "SEULEMENT une fenêtre à toi (refusé sinon). Après une réorganisation, dis en UNE phrase ce que tu as déplacé.",
    {"type": "object", "properties": {
        "action": {"type": "string", "enum": ["etat", "ranger", "fermer", "rouvrir", "agrandir", "reduire", "defiler", "bureau", "montrer_fenetre",
                                              "interface", "constellation", "fermer_fenetre", "deplacer_fenetre", "devant", "derriere", "replier", "deplier", "poser"]},
        "id": {"type": "string"}, "address": {"type": "string"}, "bureau": {"type": "integer"}, "ou": {"type": "string"},
        "sens": {"type": "string", "enum": ["bas", "haut", "page_bas", "page_haut", "debut", "fin"]}, "fois": {"type": "integer"}},
     "required": ["action"], "additionalProperties": False},
)
async def affichage(a: dict[str, Any]) -> dict[str, Any]:
    from jarvis_core.socle.util import ui_hook
    from jarvis_core.socle.util import workspaces

    action = a["action"]
    if action == "etat":
        try:
            desks = await workspaces.snapshot()
            bureaux = [{"bureau": d.id, "vide": d.empty, "il_y_est": d.focused, "inactif_depuis_s": None if d.idle_s is None else int(d.idle_s),
                        "fenetres": [{"address": w.address, "classe": w.cls, "titre": w.title[:50], "a": w.owner} for w in d.windows]}
                       for d in desks]
        except Exception as exc:  # noqa: BLE001
            bureaux = [{"erreur": type(exc).__name__}]
        return _text(json.dumps({"interface": resume_interface(), "panneau_parametres": ui_hook.etat_interface.get("parametres") or {"ouvert": False},
                                 "bureaux": bureaux}, ensure_ascii=False)[:7000])
    if _child():
        return _text("c'est un enfant qui parle : l'affichage reste comme il est.", error=True)
    # Navigation (ne ferme ni ne déplace rien) : bureaux, fenêtres du PC, retour de l'interface.
    if action == "interface":
        if ui_hook.emit:
            ui_hook.emit({"t": "ui_cmd", "cmd": "open"})
        return _text("interface réaffichée par-dessus")
    if action == "constellation":
        montrer = str(a.get("id") or "") != "fermer"
        if not ui_hook.show("constellation", montrer=montrer):
            return _text("l'interface n'est pas reliée : rien n'a été affiché", error=True)
        if montrer and ui_hook.emit:
            ui_hook.emit({"t": "ui_cmd", "cmd": "open"})
        return _text("constellation affichée" if montrer else "constellation rangée")
    if action == "bureau":
        n = int(a.get("bureau") or 0)
        if not 1 <= n <= workspaces.COUNT:
            return _text("bureau invalide (1 à 5)", error=True)
        if ui_hook.emit:
            ui_hook.emit({"t": "ui_cmd", "cmd": "close"})
        await workspaces._hypr(f'hl.dsp.focus({{ workspace = "{n}" }})')
        return _text(f"bureau {n} affiché (l'interface revient avec « affichage interface »)")
    if action == "montrer_fenetre":
        addr = str(a.get("address") or "")
        win = next((w for d in await workspaces.snapshot() for w in d.windows if w.address == addr), None)
        if win is None:
            return _text("fenêtre introuvable (affichage etat pour les adresses)", error=True)
        if ui_hook.emit:
            ui_hook.emit({"t": "ui_cmd", "cmd": "close"})
        await workspaces._hypr(f'hl.dsp.focus({{ window = "address:{win.address}" }})')
        return _text(f"« {win.title[:40] or win.cls} » affichée (bureau {win.ws})")
    rangees = [str(g.get("cle")) for g in (ui_hook.etat_interface.get("rangees") or [])]
    if action in _SUR_UNE_FICHE:
        return _fiche(action, str(a.get("id") or ""), str(a.get("ou") or ""))
    if action == "rouvrir":
        cle = str(a.get("id") or "")
        if any(f.get("id") == cle for f in (ui_hook.etat_interface.get("fenetres") or [])):
            return _fiche("devant", cle, "")      # déjà à l'écran, ou sur une autre page de sa colonne : on y revient
        if cle not in rangees:
            return _text(f"aucune icône « {cle} » dans la barre (affichage etat : rangees_en_icones)", error=True)
        ui_hook.show("ui_layout", op="rouvrir", id=cle)
        return _text("icône rouverte : la fenêtre est revenue à l'écran")
    if action == "defiler":
        pid = str(a.get("id") or "")
        f = next((f for f in (ui_hook.etat_interface.get("fenetres") or []) if f.get("id") == pid), None)
        if f is None:
            return _text(f"aucun panneau « {pid} » à l'écran (affichage etat pour les voir)", error=True)
        if not f.get("defilement"):
            return _text("cette fenêtre n'a rien à faire défiler (tout est déjà visible)", error=True)
        sens = str(a.get("sens") or "bas")
        ui_hook.show("ui_layout", op="defiler", id=pid, sens=sens, fois=max(1, min(20, int(a.get("fois") or 1))))
        d = f["defilement"]
        return _text(f"défilé ({sens}) — avant : {d.get('pct')} %{' (tout en bas)' if d.get('en_bas') else ''} ; "
                     "affichage etat pour la nouvelle position")
    if action in ("ranger", "fermer", "agrandir", "reduire"):
        pid = str(a.get("id") or "")
        if pid == "tout" and action in ("ranger", "fermer"):
            ui_hook.show("ui_layout", op=action, id=pid)
            return _text("toutes les fenêtres sont " + ("repliées dans la barre du bas" if action == "ranger" else "fermées"))
        if pid == "notes" and action in ("ranger", "fermer"):
            ui_hook.show("ui_layout", op=action, id=pid)
            return _text("notes repliées")
        if action == "fermer" and pid in rangees:
            ui_hook.show("ui_layout", op="fermer", id=pid)
            return _text("icône fermée")
        if not any(f.get("id") == pid for f in (ui_hook.etat_interface.get("fenetres") or [])):
            return _text(f"aucun panneau « {pid} » à l'écran (affichage etat pour les voir)", error=True)
        ui_hook.show("ui_layout", op=action, id=pid)
        return _text("panneau " + {"ranger": "rangé en icône", "fermer": "fermé", "agrandir": "agrandi au centre",
                                    "reduire": "revenu à sa place"}[action])
    # fenêtres des bureaux : seulement celles de Jarvis
    addr = str(a.get("address") or "")
    win = next((w for d in await workspaces.snapshot() for w in d.windows if w.address == addr), None)
    if win is None:
        return _text("fenêtre introuvable (affichage etat pour les adresses)", error=True)
    if win.owner != "jarvis":
        return _text(f"refusé : « {win.cls} » est une fenêtre du propriétaire, je n'y touche pas", error=True)
    if action == "fermer_fenetre":
        await workspaces.close_windows([win])
        return _text(f"fenêtre « {win.title[:40] or win.cls} » fermée (bureau {win.ws})")
    n = int(a.get("bureau") or 0)
    if not 1 <= n <= workspaces.COUNT:
        return _text("bureau invalide", error=True)
    await workspaces._hypr(f'hl.dsp.window.move({{ window = "address:{win.address}", workspace = "{n}", follow = false }})')
    return _text(f"fenêtre « {win.title[:40] or win.cls} » déplacée du bureau {win.ws} vers le bureau {n}")


AFFICHAGE_TOOLS = [affichage]

__all__ = ["AFFICHAGE_TOOLS", "resume_interface"]
