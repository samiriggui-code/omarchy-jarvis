"""Mails (Gmail) et agenda (Google Agenda), en accès direct (les clients : `connexions/mail`, `connexions/agenda`).

Gmail : IMAP / SMTP avec un « mot de passe d'application » Google
  (JARVIS_GMAIL_USER, JARVIS_GMAIL_APP_PASSWORD dans core/.env).
Agenda : lecture par l'« adresse secrète au format iCal » de Google Agenda
  (JARVIS_GCAL_ICS_URL, plusieurs adresses séparées par des virgules).
Garde-fous : envoyer ou répondre demande l'accord dit par la personne (`owner_gate`) après un « oui »
explicite ; un enfant qui parle n'a pas accès aux mails.
En fond (missions seulement, `canaux` du manifeste) : `mails_lire` et `agenda_lire`, sans fenêtre ; `mails_lire` ne sait
ni envoyer ni répondre, et ne marque jamais un mail comme lu.
"""
from __future__ import annotations

import asyncio
import email
import imaplib
import json
import os
import re
from datetime import date, timedelta
from typing import Any

from claude_agent_sdk import tool

from jarvis_core.connexions.agenda.client import _events
from jarvis_core.connexions.mail.client import _body, _creds, _h, _imap, _send
from jarvis_core.socle.util._proc import _child, _text


@tool(
    "gmail",
    "Les mails (Gmail). `action` : inbox (derniers mails ; `unread` true = non lus seulement), search (`query` à la "
    "Gmail, ex. « from:ecole », « facture EDF », « newer_than:7d »), read (`uid`), send (`to`, `subject`, `body`), "
    "reply (`uid`, `body`). Résume les mails à l'oral sans tout lire ; pour envoyer ou répondre, rédige, RELIS le "
    "texte à voix haute et demande confirmation ; après son accord dit à voix haute, rappelle avec les MÊMES paramètres "
    "(le Core vérifie lui-même sa parole).",
    {"type": "object", "properties": {
        "action": {"type": "string", "enum": ["inbox", "search", "read", "send", "reply"]},
        "unread": {"type": "boolean"}, "query": {"type": "string"}, "uid": {"type": "string"}, "to": {"type": "string"},
        "subject": {"type": "string"}, "body": {"type": "string"}, "count": {"type": "integer"}},
     "required": ["action"], "additionalProperties": False},
)
async def gmail(a: dict[str, Any]) -> dict[str, Any]:
    from jarvis_core.socle.securite import owner_gate
    from jarvis_core.socle.util import ui_hook

    if _child():
        return _text("c'est un enfant qui parle : les mails sont réservés aux parents.", error=True)
    if not _creds():
        return _text("Gmail n'est pas encore relié : il faut JARVIS_GMAIL_USER et JARVIS_GMAIL_APP_PASSWORD (mot de passe "
                     "d'application Google) dans core/.env.", error=True)
    act = a["action"]
    try:
        if act in ("inbox", "search"):
            rows = await asyncio.to_thread(_imap, act, "unread" if a.get("unread") else str(a.get("query") or ""), "",
                                           max(1, min(int(a.get("count") or 10), 25)))
            ui_hook.show("mail", title="Boîte de réception" if act == "inbox" else f"Recherche · {a.get('query')}", rows=rows)
            return _text(json.dumps(rows, ensure_ascii=False))
        if act == "read":
            m = await asyncio.to_thread(_imap, "read", "", str(a.get("uid") or ""))
            ui_hook.show("mail_read", **{k: m[k] for k in ("de", "objet", "date", "texte")})
            return _text(json.dumps(m, ensure_ascii=False))
        if act in ("send", "reply"):
            if act == "send" and "@" not in str(a.get("to") or ""):     # « écris à maman » : le carnet de contacts tranche
                from jarvis_core.modules.communication.messages.contacts_tools import adresse_pour

                adresse, raison = await asyncio.to_thread(adresse_pour, str(a.get("to") or ""))
                if not adresse:
                    return _text(raison, error=True)
                a = {**a, "to": adresse}
            if refus := owner_gate.require("gmail", act, a.get("to"), a.get("uid"), a.get("subject"), a.get("body"),
                                           what="l'envoi de ce mail"):
                return _text(refus)
            if act == "reply":
                orig = await asyncio.to_thread(_imap, "read", "", str(a.get("uid") or ""))
                to = re.search(r"<([^>]+)>", orig["de"]).group(1) if "<" in orig["de"] else orig["de"]
                subj = orig["objet"] if orig["objet"].lower().startswith("re:") else "Re: " + orig["objet"]
                await asyncio.to_thread(_send, to, subj, str(a.get("body") or ""), orig.get("message_id") or "")
            else:
                await asyncio.to_thread(_send, str(a.get("to") or ""), str(a.get("subject") or ""), str(a.get("body") or ""))
            return _text("envoyé")
    except imaplib.IMAP4.error as exc:
        return _text(f"Gmail refuse la connexion ({exc}) : vérifie le mot de passe d'application.", error=True)
    except Exception as exc:  # noqa: BLE001
        return _text(f"Gmail : {str(exc)[:200]}", error=True)
    return _text("action inconnue", error=True)


@tool(
    "agenda",
    "L'agenda (Google Agenda) : `days` = combien de jours à partir d'aujourd'hui (1 = aujourd'hui, 7 = la semaine). "
    "« Qu'est-ce que j'ai aujourd'hui / demain / cette semaine ? ». Lecture seule : pour AJOUTER un rendez-vous, "
    "ouvre calendar.google.com avec browser.",
    {"type": "object", "properties": {"days": {"type": "integer"}, "offset": {"type": "integer"}}, "additionalProperties": False},
)
async def agenda(a: dict[str, Any]) -> dict[str, Any]:
    from jarvis_core.socle.util import ui_hook

    if not os.environ.get("JARVIS_GCAL_ICS_URL"):
        return _text("l'agenda n'est pas encore relié : il faut JARVIS_GCAL_ICS_URL (adresse secrète iCal de Google Agenda) "
                     "dans core/.env.", error=True)
    start = date.today() + timedelta(days=int(a.get("offset") or 0))
    try:
        evs = await asyncio.to_thread(_events, start, max(1, min(int(a.get("days") or 1), 31)))
    except Exception as exc:  # noqa: BLE001
        return _text(f"agenda illisible : {str(exc)[:200]}", error=True)
    ui_hook.show("agenda", title="Agenda", events=evs)
    return _text(json.dumps(evs, ensure_ascii=False) if evs else "rien de prévu")


# ── En fond (missions) : mêmes données, sans fenêtre, sans rien changer ──────────────────────────────────────────────
_BOITES = {"inbox": "INBOX", "search": '"[Gmail]/All Mail"'}      # un uid n'a de sens que dans sa boîte


def _lire_sans_marquer(boite: str, uid: str) -> dict[str, Any] | None:
    """Un mail, boîte ouverte en lecture seule (BODY.PEEK) : il reste non lu. (`_imap("read")` le marque comme lu.)"""
    user, pw = _creds()
    M = imaplib.IMAP4_SSL("imap.gmail.com", timeout=30)
    try:
        M.login(user, pw)
        M.select(_BOITES[boite], readonly=True)
        _, data = M.uid("fetch", uid, "(BODY.PEEK[])")
        if not data or not isinstance(data[0], tuple):
            return None
        msg = email.message_from_bytes(data[0][1])
        return {"de": _h(msg["From"]), "objet": _h(msg["Subject"]), "date": msg["Date"], "texte": _body(msg)[:6000]}
    finally:
        M.logout()


@tool(
    "mails_lire",
    "Lire les mails (Gmail) en travail de fond, sans fenêtre. `action` : inbox (derniers mails ; `unread` true = non lus "
    "seulement), search (`query` à la Gmail, ex. « from:ecole », « newer_than:7d »), read (`uid` rendu par inbox ou "
    "search). Lecture seule : n'envoie rien, ne répond pas, ne marque rien comme lu.",
    {"type": "object", "properties": {
        "action": {"type": "string", "enum": ["inbox", "search", "read"]},
        "unread": {"type": "boolean"}, "query": {"type": "string"}, "uid": {"type": "string"},
        "count": {"type": "integer", "minimum": 1, "maximum": 25}},
     "required": ["action"], "additionalProperties": False},
)
async def mails_lire(a: dict[str, Any]) -> dict[str, Any]:
    if _child():
        return _text("c'est un enfant qui parle : les mails sont réservés aux parents.", error=True)
    if not _creds():
        return _text("Gmail n'est pas relié (JARVIS_GMAIL_USER, JARVIS_GMAIL_APP_PASSWORD).", error=True)
    act = str(a.get("action") or "")
    try:
        if act in _BOITES:
            # Sans guillemet, barre ni saut de ligne : la recherche reste UNE chaîne de la commande IMAP.
            query = re.sub(r'["\\\x00-\x1f]+', " ", str(a.get("query") or "")) if act == "search" else (
                "unread" if a.get("unread") else "")
            rows = await asyncio.to_thread(_imap, act, query, "", max(1, min(int(a.get("count") or 10), 25)))
            return _text(json.dumps([{**r, "uid": f"{act}:{r['uid']}"} for r in rows], ensure_ascii=False))
        if act == "read":
            boite, _, uid = str(a.get("uid") or "").partition(":")
            if boite not in _BOITES or not re.fullmatch(r"[0-9]+", uid):
                return _text("uid attendu tel que rendu par inbox ou search (ex. « inbox:123 »)", error=True)
            m = await asyncio.to_thread(_lire_sans_marquer, boite, uid)
            return _text(json.dumps(m, ensure_ascii=False)) if m else _text("mail introuvable", error=True)
    except Exception as exc:  # noqa: BLE001
        return _text(f"Gmail : {str(exc)[:200]}", error=True)
    return _text("action inconnue : inbox, search ou read", error=True)


@tool(
    "agenda_lire",
    "Lire l'agenda (Google Agenda) en travail de fond, sans fenêtre : `days` = combien de jours (1 par défaut, 31 au "
    "plus) à partir d'aujourd'hui décalé de `offset` jours. Lecture seule.",
    {"type": "object", "properties": {"days": {"type": "integer", "minimum": 1, "maximum": 31},
                                      "offset": {"type": "integer"}}, "additionalProperties": False},
)
async def agenda_lire(a: dict[str, Any]) -> dict[str, Any]:
    if not os.environ.get("JARVIS_GCAL_ICS_URL"):
        return _text("l'agenda n'est pas relié (JARVIS_GCAL_ICS_URL).", error=True)
    try:
        start = date.today() + timedelta(days=int(a.get("offset") or 0))
        evs = await asyncio.to_thread(_events, start, max(1, min(int(a.get("days") or 1), 31)))
    except Exception as exc:  # noqa: BLE001 — jamais le message : il peut contenir l'adresse iCal secrète
        return _text(f"agenda illisible ({type(exc).__name__})", error=True)
    return _text(json.dumps(evs, ensure_ascii=False) if evs else "rien de prévu")


MAIL_TOOLS = [gmail, agenda, mails_lire, agenda_lire]

__all__ = ["MAIL_TOOLS"]
