"""WhatsApp (WhatsApp Web, dans le navigateur de Jarvis) : messages et appels vocaux / vidéo, à la voix.

Connexion UNE fois : le propriétaire scanne le QR code avec son téléphone (WhatsApp > Appareils connectés).
Garde-fous (dans le code) :
  - envoyer un message ou lancer un appel : l'accord dit par la personne (`owner_gate`) après un « oui » — avant, le message est
    seulement écrit dans la conversation, à l'écran, et relu à voix haute ;
  - un enfant qui parle : pas de message ni d'appel ;
  - Jarvis ne lit pas les conversations de lui-même.
Pendant un appel, Jarvis lâche la caméra (gestes) et n'écoute plus que « Hey Jarvis » (« Hey Jarvis, raccroche ») :
il ne réagit pas à la conversation ; à la fin de l'appel (détectée), tout reprend.
"""
from __future__ import annotations

import asyncio
import os
from pathlib import Path
import re
import time
from typing import Any

from claude_agent_sdk import tool

from jarvis_core.socle.securite import owner_gate
from jarvis_core.socle.util._proc import _child, _text

logger = __import__("logging").getLogger("jarvis.whatsapp")
URL = "https://web.whatsapp.com/"
_call: dict[str, Any] = {"on": False}


PORT = int(__import__("os").environ.get("JARVIS_WHATSAPP_PORT", "9444"))
_LAUNCHER = Path(__file__).resolve().parents[5] / "omarchy/bin/jarvis-whatsapp"
_cdp_browser: dict[str, Any] = {"b": None}


DOWNLOADS = Path.home() / "Downloads"


def _free_name(name: str) -> Path:
    base = Path(re.sub(r"[/\\]", "_", name or "telechargement")).name or "telechargement"
    dest = DOWNLOADS / base
    n = 1
    while dest.exists():
        dest = DOWNLOADS / f"{dest.stem.rsplit(' (', 1)[0]} ({n}){Path(base).suffix}"
        n += 1
    return dest


async def _save_download(download) -> None:
    """Un fichier téléchargé dans la fenêtre WhatsApp (piloté par Playwright) allait dans /tmp/playwright-artifacts-*, effacé à la
    déconnexion : il « disparaissait ». On le range dans ~/Downloads."""
    try:
        DOWNLOADS.mkdir(parents=True, exist_ok=True)
        dest = _free_name(download.suggested_filename)
        await download.save_as(str(dest))
        logger.info("WhatsApp · fichier téléchargé rangé : %s", dest)
        from jarvis_core.socle.util import ui_hook

        if ui_hook.announce is not None:
            await ui_hook.announce(f"Le fichier {dest.name} est dans votre dossier Téléchargements.")
    except Exception as exc:  # noqa: BLE001
        logger.warning("WhatsApp · téléchargement non rangé : %s", exc)


async def _wa_permanent(reveal: bool = True):
    """La fenêtre WhatsApp PERMANENTE du poste (jarvis-whatsapp.service, profil dédié) : une seule session, celle qu'il voit."""
    import urllib.request

    from jarvis_core.modules.bureau.mains import browser_tools as bt

    try:
        await asyncio.to_thread(lambda: urllib.request.urlopen(f"http://127.0.0.1:{PORT}/json/version", timeout=2).read())
    except Exception:  # noqa: BLE001
        return None                                        # pas lancée : repli sur le navigateur de Jarvis
    if bt._state["pw"] is None:
        from playwright.async_api import async_playwright

        bt._state["pw"] = await async_playwright().start()
    b = _cdp_browser["b"]
    if b is None or not b.is_connected():
        b = _cdp_browser["b"] = await bt._state["pw"].chromium.connect_over_cdp(f"http://127.0.0.1:{PORT}")
    ctx = b.contexts[0]
    if not getattr(ctx, "_jarvis_downloads", False):
        ctx._jarvis_downloads = True
        ctx.on("download", lambda d: asyncio.ensure_future(_save_download(d)))
    try:
        await ctx.grant_permissions(["camera", "microphone", "notifications"], origin=URL.rstrip("/"))
    except Exception:  # noqa: BLE001
        pass
    wa = next((p for p in ctx.pages if not p.is_closed() and p.url.startswith(URL)), None)
    if wa is None:
        wa = await ctx.new_page()
        await wa.goto(URL, wait_until="domcontentloaded")
    if reveal:
        await asyncio.to_thread(lambda: __import__("subprocess").run([str(_LAUNCHER), "reveal"], timeout=20, capture_output=True))
    return wa


async def _wa(reveal: bool = True):
    """La page WhatsApp Web : la fenêtre permanente du poste si elle tourne, sinon le navigateur de Jarvis (caméra et micro autorisés)."""
    wa = await _wa_permanent(reveal)
    if wa is not None:
        return wa
    from jarvis_core.modules.bureau.mains import browser_tools as bt

    page = await bt._page()
    ctx = bt._state["ctx"]
    try:
        await ctx.grant_permissions(["camera", "microphone", "notifications"], origin=URL.rstrip("/"))
    except Exception:  # noqa: BLE001
        pass
    wa = next((p for p in ctx.pages if not p.is_closed() and p.url.startswith(URL)), None)
    if wa is None:
        wa = page if page.url in ("about:blank", "") else await ctx.new_page()
        await wa.goto(URL, wait_until="domcontentloaded")
    await wa.bring_to_front()
    return wa


async def _ready(wa, timeout: float = 25) -> str:
    """'ok' si la liste des discussions est là, 'qr' s'il faut scanner, '' sinon."""
    loop = asyncio.get_running_loop()
    end = loop.time() + timeout
    while loop.time() < end:
        if await wa.locator("#pane-side, [aria-label*='iste des discussions'], [aria-label*='hat list']").count():
            try:       # session liée : le service peut désormais garder la fenêtre cachée
                (Path.home() / ".local/share/jarvis/whatsapp-profile/.linked").touch()
            except OSError:
                pass
            return "ok"
        if await wa.locator("canvas[aria-label*='QR'], [data-ref] canvas, div[data-ref]").count():
            return "qr"
        await asyncio.sleep(1)
    return ""


async def _open_chat(wa, contact: str) -> str | None:
    """Ouvre la conversation de `contact` ; rend le nom exact trouvé, ou None."""
    search = wa.locator("#side div[contenteditable='true'], div[contenteditable='true'][role='textbox']").first
    await search.click()
    await search.press("Control+A")
    await search.press("Backspace")
    await search.type(contact, delay=40)
    await asyncio.sleep(1.8)
    hit = wa.locator(f"#pane-side span[title], span[title]").filter(has_text=re.compile(re.escape(contact), re.I)).first
    if not await hit.count():
        return None
    name = await hit.get_attribute("title") or contact
    await hit.click()
    await asyncio.sleep(1.2)
    return name


# ── lecture des messages du propriétaire (à sa demande seulement) ─────────────────────────────────────────────────
ROBOT = "🤖"          # les messages automatiques (AUTARK, via Jarvis) commencent TOUJOURS par une tête de robot ; les siens non
_ALERTS_CONF = Path.home() / ".config/jarvis/whatsapp-alerts.json"
_APPROVALS_STATE = Path.home() / ".local/state/jarvis/wa_approvals.json"
_HEAD_JS = """()=>[...document.querySelectorAll('#main header span[title]')].map(h=>h.getAttribute('title')||'')"""
_SELF_RX = re.compile(r"\((vous|you)\)|envoyez-vous un message|message yourself", re.I)


def _is_own(titles: list[str], known: str) -> bool:
    """La conversation affichée est-elle celle du propriétaire avec lui-même (nom connu, « (vous) », « Envoyez-vous un message ») ?"""
    return any((known and t.strip() == known) or _SELF_RX.search(t) for t in titles)
# Les emojis sont des <img alt="🤖"> : innerText les perdrait, et avec eux la tête de robot qui distingue AUTARK de samir.
_READ_JS = """(n)=>{
  const tx=x=>x.nodeType===3?x.textContent:x.tagName==='IMG'?(x.alt||''):x.tagName==='BR'?'\\n':[...x.childNodes].map(tx).join('');
  return [...document.querySelectorAll('[data-id]')].map(r=>{
    const ts=[...r.querySelectorAll('span.selectable-text')].filter(s=>!s.closest('[aria-label*="cité"],[data-testid*="quoted"]'));
    const t=ts.length?ts[ts.length-1]:null;
    const c=r.querySelector('[data-pre-plain-text]');
    return {id:r.getAttribute('data-id')||'', text:t?tx(t).trim():'', meta:c?c.getAttribute('data-pre-plain-text'):'', out:/(^|_)true_/.test(r.getAttribute('data-id')||'')};
  }).filter(m=>m.id&&m.text).slice(-n)}"""


# Messages SORTANTS affichés : id, texte, icône d'état (msg-time = horloge, pas encore parti ; msg-check = accepté par
# WhatsApp ; msg-dblcheck = distribué ; *-ack = lu).
_OUT_JS = """()=>[...document.querySelectorAll('[data-id]')].filter(r=>/(^|_)true_/.test(r.getAttribute('data-id')||'')).map(r=>{
  const ts=[...r.querySelectorAll('span.selectable-text')];const t=ts.length?ts[ts.length-1].innerText:'';
  const ic=[...r.querySelectorAll('span[data-icon]')].map(s=>s.getAttribute('data-icon')).filter(x=>/^msg-/.test(x));
  return {id:r.getAttribute('data-id'), text:(t||'').trim(), icon:ic.length?ic[ic.length-1]:''}})"""


def _same_text(a: str, b: str) -> bool:
    norm = lambda s: re.sub(r"\s+", " ", s).strip().lower()  # noqa: E731
    a, b = norm(a), norm(b)
    return bool(a) and (a == b or a[:40] == b[:40])


def send_verdict(before: set[str], after: list[dict], text: str) -> tuple[str, str]:
    """(état, phrase) d'après les messages sortants avant/après Entrée : envoye | distribue | lu | affiche | en_attente | inconnu."""
    new = [m for m in after if m.get("id") not in before and _same_text(str(m.get("text") or ""), text)]
    if not new:
        return "inconnu", ("je ne vois pas le message apparaître dans la conversation : envoi NON confirmé. Ne le renvoie pas "
                           "automatiquement (il est peut-être parti) : dis-le et propose de vérifier à l'écran.")
    icon = str(new[-1].get("icon") or "")
    if icon.endswith("-ack"):
        return "lu", "message envoyé et déjà lu."
    if icon.startswith("msg-dblcheck"):
        return "distribue", "message envoyé et distribué sur son téléphone."
    if icon.startswith("msg-check"):
        return "envoye", "message envoyé (accepté par WhatsApp, pas encore distribué)."
    if not icon.startswith("msg-time"):
        return "affiche", ("message affiché dans la conversation ; je n'ai pas pu lire son indicateur d'envoi (✓) : dis "
                           "« il est dans la conversation », pas « il est arrivé ».")
    return "en_attente", ("message dans la conversation mais toujours en attente d'envoi (horloge) : envoi NON confirmé, "
                          "probablement un souci de connexion. Ne le renvoie pas : il partira tout seul quand la connexion revient.")


def _owner_digits() -> str:
    try:
        return re.sub(r"\D", "", str(__import__("json").loads(_ALERTS_CONF.read_text(encoding="utf-8")).get("owner") or ""))
    except (OSError, ValueError):
        return ""


def _known_title() -> str:
    try:
        return str(__import__("json").loads(_APPROVALS_STATE.read_text(encoding="utf-8")).get("title") or "")
    except (OSError, ValueError):
        return ""


async def _open_own_chat(wa) -> str | None:
    """Ouvre la conversation du propriétaire avec lui-même ; rend son titre, ou None. Si elle est déjà affichée, aucun geste."""
    known = _known_title()
    try:
        titles = list(await wa.evaluate(_HEAD_JS) or [])
    except Exception:  # noqa: BLE001
        titles = []
    if _is_own(titles, known):
        return next((t for t in titles if t.strip()), known)
    search = wa.locator("#side input[type='text'], input[aria-label*='echerch'], input[type='text']").first
    for term in [t for t in (_owner_digits()[-9:], "(vous)", "(You)") if t]:
        await search.click()
        await search.fill("")
        await search.type(term, delay=40)
        await asyncio.sleep(2)
        rows = wa.locator("#pane-side [role='listitem'], #pane-side [role='row']")
        for i in range(await rows.count()):
            txt = (await rows.nth(i).inner_text()).strip()
            if txt and txt.lower() not in ("discussions", "contacts", "groupes", "messages", "chats"):
                await rows.nth(i).click()
                await asyncio.sleep(1.5)
                titles = list(await wa.evaluate(_HEAD_JS) or [])
                if _is_own(titles, known):
                    return next((t for t in titles if t.strip()), known)
        await search.fill("")
    return None


def _when(meta: str) -> str:
    m = re.match(r"\[(\d{1,2}:\d{2})(?::\d{2})?(?: [AP]M)?, (\d{1,2}/\d{1,2}/\d{4})\]", meta or "")
    return f"{m.group(2)[:5]} {m.group(1)}" if m else ""


async def _read_own(limit: int) -> tuple[list[dict[str, Any]], str] | str:
    """(messages du plus récent au plus ancien, titre) ou un message d'erreur. Fenêtre WhatsApp NON affichée."""
    wa = await _wa(reveal=False)
    state = await _ready(wa)
    if state == "qr":
        return "WhatsApp n'est pas relié : il faut scanner le QR code."
    if state != "ok":
        return "WhatsApp Web ne s'est pas chargé."
    title = await _open_own_chat(wa)
    if not title:
        return "je ne retrouve pas ta conversation avec toi-même dans WhatsApp."
    raw = await wa.evaluate(_READ_JS, max(1, min(limit, 15)))
    from jarvis_core.socle.securite.privacy import scrub_text

    out = []
    for m in reversed(raw):
        text = scrub_text(str(m["text"]))
        out.append({"when": _when(m.get("meta", "")), "auto": text.lstrip().startswith(ROBOT), "text": text})
    return out, title


def _show_messages(msgs: list[dict[str, Any]], title: str) -> None:
    from jarvis_core.socle.util import ui_hook

    if ui_hook.emit is None:
        return
    ui_hook.emit({"t": "ui_cmd", "cmd": "open"})
    rows = [[m["when"] or "—", f"{ROBOT} AUTARK" if m["auto"] else "Moi", m["text"][:400]] for m in msgs]
    ui_hook.show("display", title="Mes messages WhatsApp", subtitle=f"{len(msgs)} derniers · {title}", mode="replace", panels=[
        {"type": "table", "title": "Du plus récent au plus ancien", "zone": "R",
         "columns": ["Quand", "De", "Message"], "rows": rows}])


def _show_browser() -> None:
    from jarvis_core.socle.util import ui_hook

    if ui_hook.emit is not None:
        ui_hook.emit({"t": "ui_cmd", "cmd": "close"})      # l'interface s'efface : la conversation est à l'écran


def _signaler_appel(appel: dict[str, Any]) -> None:
    """L'appel est fini : noté en silence (priorité 1). Le nom reste dans les données, pas dans le journal des évènements."""
    from jarvis_core.brain import evenements

    evenements.publier("whatsapp", "appel", "Un appel WhatsApp est terminé.", priorite=1,
                       cle=f"whatsapp|appel|{appel['debut']}", **appel)


async def _call_mode(on: bool) -> None:
    """Appel en cours : la caméra est lâchée par les gestes, Jarvis n'écoute plus ; puis tout reprend."""
    from jarvis_core.socle.util import ui_hook
    from jarvis_core.modules.corps.vision.camera_tools import gesture_yield

    _call["on"] = on
    if not on and (appel := _call.pop("appel", None)):
        _signaler_appel(appel)
    if on:
        gesture_yield.set()
    else:
        gesture_yield.clear()
    if ui_hook.call_mode is not None:
        ui_hook.call_mode(on)


def _appel_max_s() -> float:
    try:
        return float(os.environ.get("JARVIS_CALL_MAX_S") or 7200)
    except ValueError:
        return 7200.0


async def _watch_call(wa) -> None:
    """Fin d'appel détectée (plus de bouton « raccrocher ») : caméra et écoute rendues. Sortie garantie (2/11, défaut
    17) : quoi qu'il arrive à cette surveillance (erreur, annulation, délai maximal JARVIS_CALL_MAX_S), le mode appel
    est refermé."""
    fin = time.monotonic() + _appel_max_s()
    try:
        await asyncio.sleep(15)
        gone = 0
        while _call["on"] and time.monotonic() < fin:
            try:
                n = await wa.locator("[aria-label*='accrocher'], [aria-label*='End call'], [aria-label*='Terminer l']").count()
            except Exception:  # noqa: BLE001
                n = 0
            gone = gone + 1 if n == 0 else 0
            if gone >= 2:
                break
            await asyncio.sleep(3)
    finally:
        if _call["on"]:
            await _call_mode(False)


@tool(
    "whatsapp",
    "WhatsApp du propriétaire (WhatsApp Web dans ton navigateur). action connect = ouvrir / vérifier la connexion "
    "(la première fois : il scanne le QR code avec son téléphone, WhatsApp > Appareils connectés) ; "
    "message = écrire `text` à `contact` : le message est d'abord seulement écrit dans la conversation — "
    "relis-le à voix haute et demande « j'envoie ? » ; après son « oui » dit à voix haute, rappelle avec les mêmes "
    "paramètres (le Core vérifie lui-même sa parole) ; "
    "call = appel vocal à `contact` (video à true pour un appel vidéo), même règle : demande, puis rappelle après son « oui » ; "
    "pendant l'appel tu n'écoutes plus et la caméra est libérée ; hangup = raccrocher (tout reprend). "
    "read = quand il demande à lire SES messages WhatsApp (« lis mes messages », « qu'est-ce que j'ai envoyé sur WhatsApp ») : "
    "les `limit` derniers (5 par défaut) de sa conversation avec lui-même, du plus récent au plus ancien, affichés dans une "
    "fenêtre de l'interface sans ouvrir WhatsApp ; les messages AUTOMATIQUES d'AUTARK commencent toujours par une tête de "
    "robot 🤖, les siens non : dis qui a écrit quoi (« AUTARK t'a écrit… », « tu t'étais noté… »), sans réciter chaque mot. "
    "Ne lis jamais une conversation sans qu'on te le demande.",
    {"type": "object", "properties": {
        "action": {"type": "string", "enum": ["connect", "message", "call", "hangup", "read"]},
        "contact": {"type": "string"}, "text": {"type": "string"}, "video": {"type": "boolean"},
        "limit": {"type": "integer"}},
     "required": ["action"], "additionalProperties": False},
)
async def whatsapp(a: dict[str, Any]) -> dict[str, Any]:
    act = a["action"]
    if _child() and act in ("message", "call", "read"):
        return _text("c'est un enfant qui parle : pas de message ni d'appel sans papa ou maman.", error=True)
    if act == "read":
        try:
            res = await asyncio.wait_for(_read_own(int(a.get("limit") or 5)), 75)
        except asyncio.TimeoutError:
            return _text("WhatsApp ne répond pas : lecture abandonnée.", error=True)
        except Exception as exc:  # noqa: BLE001
            return _text(f"lecture impossible : {exc}", error=True)
        if isinstance(res, str):
            return _text(res, error=True)
        msgs, title = res
        if not msgs:
            return _text("aucun message dans ta conversation.")
        _show_messages(msgs, title)
        lines = [f"{i}. {m['when'] or '—'} · {'AUTARK (automatique)' if m['auto'] else 'toi'} : {m['text'][:220]}"
                 for i, m in enumerate(msgs, 1)]
        return _text(f"{len(msgs)} derniers messages affichés dans l'interface (du plus récent au plus ancien) :\n" + "\n".join(lines))
    try:
        wa = await _wa()
    except Exception as exc:  # noqa: BLE001
        return _text(f"navigateur indisponible : {exc}", error=True)
    _show_browser()
    if act == "hangup":
        btn = wa.locator("[aria-label*='accrocher'], [aria-label*='End call'], [aria-label*='Terminer']").first
        if await btn.count():
            await btn.click()
        await _call_mode(False)
        return _text("appel terminé : la caméra et l'écoute sont revenues")
    state = await _ready(wa)
    if state == "qr":
        return _text("WhatsApp n'est pas encore relié : le QR code est à l'écran. Dis-lui d'ouvrir WhatsApp sur son "
                     "téléphone > Réglages > Appareils connectés > Connecter un appareil, et de le scanner.")
    if state != "ok":
        return _text("WhatsApp Web ne s'est pas chargé ; réessaie dans un instant.", error=True)
    if act == "connect":
        return _text("WhatsApp est connecté et ouvert à l'écran.")
    contact = str(a.get("contact") or "").strip()
    if not contact:
        return _text("contact manquant", error=True)
    name = await _open_chat(wa, contact)
    if name is None:                                # « maman » absent tel quel : le nom de LA fiche sûre du carnet
        from jarvis_core.modules.communication.messages.contacts_tools import noms_whatsapp

        for autre in await asyncio.to_thread(noms_whatsapp, contact):
            if (name := await _open_chat(wa, autre)) is not None:
                break
    if name is None:
        return _text(f"aucun contact « {contact} » dans WhatsApp : demande le nom exact tel qu'enregistré.", error=True)
    if act == "message":
        text = str(a.get("text") or "").strip()
        if not text:
            return _text("message vide", error=True)
        box = wa.locator("footer div[contenteditable='true']").first
        if not await box.count():
            return _text("zone de message introuvable", error=True)
        current = (await box.inner_text()).strip()
        if current != text:
            await box.click()
            await box.press("Control+A")
            await box.press("Backspace")
            await box.type(text, delay=15)
        if refus := owner_gate.require("whatsapp", "message", name, text, what=f"l'envoi de ce message à {name}"):
            return _text(f"message écrit dans la conversation avec {name}, PAS envoyé. " + refus)
        try:
            before = {m["id"] for m in (await wa.evaluate(_OUT_JS) or [])}
        except Exception:  # noqa: BLE001
            before = set()
        await box.press("Enter")
        state, said = "inconnu", ""
        for _ in range(16):                         # jusqu'à 8 s : le ✓ arrive quand WhatsApp a accepté le message
            await asyncio.sleep(0.5)
            try:
                state, said = send_verdict(before, list(await wa.evaluate(_OUT_JS) or []), text)
            except Exception:  # noqa: BLE001
                continue
            if state in ("envoye", "distribue", "lu"):
                break
        logger.info("WhatsApp · envoi à %s : %s", name, state)
        ok = state in ("envoye", "distribue", "lu", "affiche")
        return _text(f"{name} : {said}", error=not ok)
    # appel
    if refus := owner_gate.require("whatsapp", "call", name, bool(a.get("video")), what=f"l'appel à {name}"):
        return _text(f"conversation avec {name} ouverte. " + refus)
    label = r"vid[ée]o|Video" if a.get("video") else r"vocal|Voice|Audio"
    cands = wa.locator("header [aria-label]")
    target = None
    for i in range(await cands.count()):
        lab = await cands.nth(i).get_attribute("aria-label") or ""
        if re.search(label, lab, re.I) and re.search(r"appel|call", lab, re.I):
            target = cands.nth(i)
            break
    if target is None:
        return _text("pas de bouton d'appel dans WhatsApp Web pour ce contact (les appels ne sont peut-être pas "
                     "encore disponibles dans le navigateur) : propose d'appeler depuis le téléphone.", error=True)
    await _call_mode(True)
    try:
        await target.click()
    except BaseException:
        await _call_mode(False)          # le clic a échoué : Jarvis ne reste pas sourd (défaut 17)
        raise
    _call["appel"] = {"contact": name, "video": bool(a.get("video")), "debut": time.time()}
    _call["watch"] = asyncio.ensure_future(_watch_call(wa))
    return _text(f"appel {'vidéo ' if a.get('video') else ''}vers {name} lancé. Pendant l'appel tu n'entends que "
                 "« Hey Jarvis » (« Hey Jarvis, raccroche » → hangup) ; dis juste « J'appelle, je me mets en retrait. »")


async def keeper() -> None:
    """Tâche permanente du Core : garde une connexion à la fenêtre WhatsApp du poste, pour ranger dans ~/Downloads ce que samir
    y télécharge (sans connexion, ou avec une connexion sans gestionnaire, le fichier partait dans /tmp et était effacé)."""
    await asyncio.sleep(45)
    while True:
        try:
            if _cdp_browser["b"] is None or not _cdp_browser["b"].is_connected():
                await _wa_permanent(reveal=False)
        except Exception as exc:  # noqa: BLE001
            logger.debug("WhatsApp · connexion de veille : %s", exc)
        await asyncio.sleep(60)


WHATSAPP_TOOLS = [whatsapp]

__all__ = ["WHATSAPP_TOOLS", "keeper"]
