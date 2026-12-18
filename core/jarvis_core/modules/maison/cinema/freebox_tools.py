"""La Freebox par son API (12/10) : programme télé, téléchargements, enregistrements.

Clé d'accès : celle de l'application « Home Assistant » enregistrée sur la box le 12/10 (le propriétaire lui a donné tous
les droits). Elle est relue à chaque fois dans le stockage de Home Assistant : si Home Assistant se réenregistre, Jarvis
suit sans rien changer. Jamais affichée, jamais dite. La box est jointe en local (mafreebox.freebox.fr).

Le Freebox Player Pop (Android TV) n'a pas l'API « player » de la box (api_available = false) : on change de chaîne
dans Free TV (appli OQEE), par ADB, comme une personne avec la télécommande — mesuré le 12/10 :
  - ouvrir OQEE par son nom ramène à l'accueil de Free (le lanceur de la box) ; un toucher y vaut « OK » sur l'élément
    sélectionné (YouTube s'ouvrait) : on y descend d'une ligne, on vérifie que « Free TV » est sélectionné, puis OK ;
  - dans Free TV, le premier chiffre ouvre le lecteur ; le numéro complet se tape ensuite D'UN COUP ;
  - preuve : le programme annoncé par la box (session média d'OQEE) = celui que le guide donne pour cette chaîne.
"""
from __future__ import annotations

import asyncio
import datetime as dt
import json
import logging
import re
import time
from typing import Any

from claude_agent_sdk import tool

from jarvis_core.connexions.freebox.client import FreeboxErreur, _api
from jarvis_core.socle.util._proc import _child, _text
from jarvis_core.socle.util.texte import plier_nfd

logger = logging.getLogger("jarvis.freebox")

# Les chaînes nationales gratuites (TNT), par numéro Freebox.
NATIONALES = list(range(1, 28))

_chaines: tuple[float, dict[int, dict[str, str]]] | None = None


def plier(t: str) -> str:
    return plier_nfd(t or "").strip()


def chaines() -> dict[int, dict[str, str]]:
    """Numéro → {uuid, nom}, pour le bouquet Freebox TV (gardé une heure)."""
    global _chaines
    if _chaines and time.monotonic() - _chaines[0] < 3600:
        return _chaines[1]
    noms = _api("/tv/channels/")
    out = {}
    for c in _api("/tv/bouquets/freeboxtv/channels/"):
        n, u = c.get("number"), c.get("uuid")
        if n and u and n not in out and c.get("available", True):
            out[int(n)] = {"uuid": u, "nom": (noms.get(u) or {}).get("name") or f"chaîne {n}"}
    _chaines = (time.monotonic(), out)
    return out


def trouver_chaine(dit: str) -> int | None:
    """« TF1 », « la 6 », « France 2 » → numéro."""
    d = plier(dit)
    if m := re.fullmatch(r"(?:la\s+|chaine\s+)?(\d{1,3})", d):
        return int(m.group(1))
    tout = chaines()
    exact = [n for n, c in tout.items() if plier(c["nom"]) == d]
    if exact:
        return min(exact)
    part = [n for n, c in tout.items() if plier(c["nom"]).startswith(d)]
    return min(part) if part else None


def moment(quand: str) -> int:
    """« soir » (21 h 10), « maintenant », « 20h45 » → horodatage."""
    q = plier(quand or "soir")
    now = dt.datetime.now()
    if q in ("maintenant", "en ce moment", "now"):
        return int(now.timestamp())
    if m := re.search(r"(\d{1,2})\s*[h:]\s*(\d{2})?", q):
        return int(now.replace(hour=int(m.group(1)), minute=int(m.group(2) or 0), second=0).timestamp())
    if "deuxieme partie" in q or "fin de soiree" in q:
        return int(now.replace(hour=22, minute=40, second=0).timestamp())
    return int(now.replace(hour=21, minute=10, second=0).timestamp())


def programme_a(numero: int, t: int) -> dict[str, Any] | None:
    c = chaines().get(numero)
    if not c:
        return None
    progs = sorted((_api(f"/tv/epg/by_channel/{c['uuid']}/{t}/") or {}).values(), key=lambda p: p.get("date", 0))
    p = next((p for p in progs if p.get("date", 0) <= t < p.get("date", 0) + p.get("duration", 0)), None) or \
        next((p for p in progs if p.get("date", 0) >= t), None)
    if not p:
        return None
    return {"numero": numero, "chaine": c["nom"], "heure": dt.datetime.fromtimestamp(p["date"]).strftime("%H:%M"),
            "titre": p.get("title") or "", "sous_titre": p.get("sub_title") or "", "genre": p.get("category_name") or "",
            "duree_min": round((p.get("duration") or 0) / 60)}


def _sel(xml: str) -> list[str]:
    """Les textes contenus dans l'élément sélectionné (focus) de l'écran."""
    from jarvis_core.modules.maison.cinema.plex_android import noeuds

    boites = [tuple(map(int, re.search(r'bounds="\[(\d+),(\d+)\]\[(\d+),(\d+)\]"', n).groups()))
              for n in re.findall(r'<node[^>]*focused="true"[^>]*>', xml)]
    return [n.texte for n in noeuds(xml) for b in boites
            if n.texte and b[0] <= n.boite[0] and n.boite[2] <= b[2] and b[1] <= n.boite[1] and n.boite[3] <= b[3]]


async def _premier_plan(adb) -> str:
    return await adb("dumpsys window | grep -E 'mCurrentFocus' | head -1")


async def ouvrir_free_tv(adb) -> None:
    """Free TV au premier plan : accueil de Free, puis on SE DIRIGE vers la tuile « Free TV » (sa place est lue à l'écran ;
    la sélection de départ varie selon l'appli quittée), on vérifie qu'elle est sélectionnée, puis OK. Rien à l'aveugle."""
    from jarvis_core.modules.maison.cinema.plex_android import noeuds

    if "net.oqee.androidtv" in await _premier_plan(adb):
        return
    await adb("input keyevent KEYCODE_HOME")
    await asyncio.sleep(2.5)
    await adb("input keyevent KEYCODE_DPAD_UP KEYCODE_DPAD_UP KEYCODE_DPAD_UP KEYCODE_DPAD_UP")   # haut de l'accueil
    await asyncio.sleep(1.2)
    for _ in range(14):
        xml = await adb("uiautomator dump /sdcard/jarvis_ui.xml >/dev/null 2>&1; cat /sdcard/jarvis_ui.xml")
        if "Free TV" in _sel(xml):
            await adb("input keyevent KEYCODE_DPAD_CENTER")
            for _ in range(10):
                await asyncio.sleep(1)
                if "net.oqee.androidtv" in await _premier_plan(adb):
                    return
            raise FreeboxErreur("Free TV ne s'est pas ouvert")
        tuile = next((n for n in noeuds(xml) if n.texte == "Free TV" and n.visible), None)
        sel = [tuple(map(int, re.search(r'bounds="\[(\d+),(\d+)\]\[(\d+),(\d+)\]"', n).groups()))
               for n in re.findall(r'<node[^>]*focused="true"[^>]*>', xml)]
        if tuile is None or not sel:
            touche = "KEYCODE_DPAD_UP" if tuile is None else "KEYCODE_DPAD_DOWN"   # tuile hors écran : elle est plus haut
        else:
            (x1, y1, x2, y2), (cx, cy) = sel[-1], tuile.centre
            touche = ("KEYCODE_DPAD_DOWN" if y2 <= cy else "KEYCODE_DPAD_UP" if y1 >= cy else
                      "KEYCODE_DPAD_LEFT" if x1 >= cx else "KEYCODE_DPAD_RIGHT")
        await adb(f"input keyevent {touche}")
        await asyncio.sleep(1.0)
    raise FreeboxErreur("la tuile « Free TV » est introuvable sur l'accueil de la box")


async def programme_affiche(adb) -> str:
    """Le titre que Free TV annonce (session média d'OQEE)."""
    # `grep -A` de la box (toybox) ne rend rien ici : on filtre large, puis on prend la description qui SUIT OQEE.
    s = await adb("dumpsys media_session | grep -E 'package=|description='")
    apres = s.split("package=net.oqee.androidtv", 1)[1] if "package=net.oqee.androidtv" in s else ""
    m = re.search(r"description=(.*?), null", apres.split("package=", 1)[0])
    return m.group(1).strip() if m else ""


async def mettre_chaine(numero: int, adb) -> tuple[bool, str]:
    """Met la chaîne et la VÉRIFIE (titre annoncé par la box = programme du guide). → (confirmé, raison)."""
    c = (await asyncio.to_thread(chaines)).get(numero)
    if not c:
        return False, f"pas de chaîne {numero} dans le bouquet Freebox"
    await ouvrir_free_tv(adb)
    touches = " ".join(f"KEYCODE_{d}" for d in str(numero))
    if "PlayerActivity" not in await _premier_plan(adb):
        await adb(f"input keyevent KEYCODE_{str(numero)[0]}")       # le premier chiffre ouvre le lecteur
        for _ in range(8):
            await asyncio.sleep(1)
            if "PlayerActivity" in await _premier_plan(adb):
                break
        await asyncio.sleep(1.5)
    await adb(f"input keyevent {touches}")                          # le numéro complet, d'un coup
    attendu = await asyncio.to_thread(programme_a, numero, moment("maintenant"))
    vu = ""
    for _ in range(8):
        await asyncio.sleep(1.5)
        vu = await programme_affiche(adb)
        if attendu and vu and (plier(attendu["titre"]) in plier(vu) or plier(vu).startswith(plier(attendu["titre"])[:12])):
            return True, f"{c['nom']} : « {vu} » à l'écran"
    return False, f"la box affiche « {vu or 'rien de lisible'} », alors que {c['nom']} diffuse « {attendu['titre'] if attendu else '?'} »"


@tool(
    "freebox",
    "La Freebox par son API. action programme : le programme télé (`quand` : soir par défaut, maintenant, « 20h45 » ; "
    "`chaines` : numéros ou noms, sinon les chaînes nationales 1 à 27), affiché dans l'interface — résume les grandes "
    "soirées en quelques phrases, ne lis pas tout le tableau. action telechargements : ce qui se télécharge. "
    "action telecharger (url) : le Core demande lui-même l'accord du propriétaire (le 1er appel le dit) ; après son oui, "
    "rappelle avec la même url. action pause / reprendre / supprimer (id vu dans telechargements ; supprimer garde les fichiers). "
    "action enregistrements : enregistrements finis et programmés. action chaine (`chaines` : [nom ou numéro], télé du "
    "salon) : met la chaîne dans Free TV sur la box et VÉRIFIE à l'écran (environ 15 s) — c'est le SEUL moyen de changer "
    "de chaîne (jamais select_source, play_media channel ni house_command).",
    {"type": "object", "properties": {
        "action": {"type": "string", "enum": ["programme", "telechargements", "telecharger", "pause", "reprendre", "supprimer",
                                              "enregistrements", "chaine"]},
        "quand": {"type": "string"}, "chaines": {"type": "array", "items": {"type": "string"}},
        "url": {"type": "string"}, "id": {"type": "integer"}},
     "required": ["action"], "additionalProperties": False},
)
async def freebox(a: dict[str, Any]) -> dict[str, Any]:
    from jarvis_core.modules.bureau.systeme.apps_tools import _show

    action = a["action"]
    try:
        if action == "programme":
            t = moment(str(a.get("quand") or "soir"))
            nums = [n for n in (trouver_chaine(str(c)) for c in (a.get("chaines") or [])) if n] if a.get("chaines") else \
                [n for n in NATIONALES if n in await asyncio.to_thread(chaines)]
            progs = [p for p in await asyncio.gather(*(asyncio.to_thread(programme_a, n, t) for n in nums)) if p]
            if not progs:
                return _text("pas de programme trouvé pour ces chaînes à cette heure", error=True)
            heure = dt.datetime.fromtimestamp(t).strftime("%H:%M")
            _show(f"À la télé vers {heure}", [{"type": "table", "title": f"Programme · {heure}",
                  "columns": ["Chaîne", "Heure", "Programme", "Genre", "Durée"],
                  "rows": [[f"{p['numero']} · {p['chaine']}", p["heure"], p["titre"] + (f" — {p['sous_titre']}" if p["sous_titre"] else ""),
                            p["genre"], f"{p['duree_min']} min"] for p in progs], "width": 900}], subtitle="Freebox TV")
            return _text(json.dumps(progs, ensure_ascii=False)[:6000])
        if action == "chaine":
            from jarvis_core.modules.maison.cinema.plex import PLAYERS
            from jarvis_core.modules.maison.cinema.plex_android import adb_par_home_assistant

            dit = str((a.get("chaines") or [""])[0])
            numero = await asyncio.to_thread(trouver_chaine, dit)
            if not numero:
                return _text(f"chaîne « {dit} » introuvable dans le bouquet Freebox", error=True)
            ok, raison = await mettre_chaine(numero, adb_par_home_assistant(PLAYERS["salon"].target))
            return _text(("chaîne mise et vérifiée — " if ok else "NON CONFIRMÉ : ") + raison + ("" if ok else ". Dis-le tel quel."),
                         error=not ok)
        if action == "telechargements":
            liste = await asyncio.to_thread(_api, "/downloads/") or []
            return _text(json.dumps([{"id": d.get("id"), "nom": d.get("name"), "etat": d.get("status"),
                                      "avancement_pct": round((d.get("rx_pct") or 0) / 100), "taille_mo": round((d.get("size") or 0) / 1e6)}
                                     for d in liste], ensure_ascii=False) if liste else "aucun téléchargement en cours")
        if action == "enregistrements":
            finis = await asyncio.to_thread(_api, "/pvr/finished/") or []
            prevus = await asyncio.to_thread(_api, "/pvr/programmed/") or []
            if not finis and not prevus:
                return _text("aucun enregistrement, ni fini ni programmé")
            f = lambda e: {"nom": e.get("name"), "chaine": e.get("channel_name"), "debut": dt.datetime.fromtimestamp(e.get("start", 0)).strftime("%d/%m %H:%M")}
            return _text(json.dumps({"finis": [f(e) for e in finis][:20], "programmes": [f(e) for e in prevus][:20]}, ensure_ascii=False))
        if _child():
            return _text("c'est un enfant qui parle : les téléchargements, c'est pour les adultes.", error=True)
        if action == "telecharger":
            url = str(a.get("url") or "").strip()
            if not re.match(r"^(https?|ftp|magnet):", url):
                return _text("adresse de téléchargement invalide", error=True)
            from jarvis_core.socle.securite import owner_gate

            # L'accord est vérifié par le Core (parole du propriétaire après la demande), plus par un paramètre du modèle.
            if refus := owner_gate.require("freebox_telecharger", url, what=f"le téléchargement de {url[:160]} sur la Freebox"):
                return _text(refus, error=True)
            r = await asyncio.to_thread(_api, "/downloads/add", {"download_url": url})
            return _text(f"téléchargement lancé sur la Freebox (id {r.get('id')})")
        dl = int(a.get("id") or 0)
        if not dl:
            return _text("id du téléchargement manquant (freebox telechargements pour les voir)", error=True)
        if action in ("pause", "reprendre"):
            await asyncio.to_thread(_api, f"/downloads/{dl}", {"status": "stopped" if action == "pause" else "downloading"}, "PUT")
            return _text("téléchargement " + ("en pause" if action == "pause" else "repris"))
        await asyncio.to_thread(_api, f"/downloads/{dl}", None, "DELETE")
        return _text("téléchargement retiré de la liste (les fichiers restent sur la box)")
    except FreeboxErreur as exc:
        return _text(f"Freebox : {exc}", error=True)


FREEBOX_TOOLS = [freebox]

__all__ = ["FREEBOX_TOOLS", "chaines", "moment", "programme_a", "trouver_chaine"]
