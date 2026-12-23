"""Connexion Gmail : IMAP pour lire, SMTP pour envoyer, avec un « mot de passe d'application » Google
(JARVIS_GMAIL_USER, JARVIS_GMAIL_APP_PASSWORD). Le client seul : l'outil `gmail` (accord du propriétaire pour envoyer,
verrou enfant) reste dans `modules/communication/messages/mail_tools.py`.
"""

from __future__ import annotations

import email
import imaplib
import os
import re
import smtplib
from email.header import decode_header, make_header
from email.message import EmailMessage
from email.utils import parseaddr, parsedate_to_datetime
from typing import Any


def _creds() -> tuple[str, str] | None:
    u, p = os.environ.get("JARVIS_GMAIL_USER", ""), os.environ.get("JARVIS_GMAIL_APP_PASSWORD", "").replace(" ", "")
    return (u, p) if u and p else None


def _h(v: Any) -> str:
    try:
        return str(make_header(decode_header(v or "")))
    except Exception:  # noqa: BLE001
        return str(v or "")


def _body(msg: email.message.Message) -> str:
    part = None
    if msg.is_multipart():
        for p in msg.walk():
            if p.get_content_type() == "text/plain" and "attachment" not in str(p.get("Content-Disposition", "")):
                part = p
                break
        if part is None:
            for p in msg.walk():
                if p.get_content_type() == "text/html":
                    part = p
                    break
    else:
        part = msg
    if part is None:
        return ""
    raw = part.get_payload(decode=True) or b""
    text = raw.decode(part.get_content_charset() or "utf-8", errors="replace")
    if part.get_content_type() == "text/html":
        text = re.sub(r"<[^>]+>", " ", re.sub(r"(?is)<(script|style).*?</\1>", " ", text))
    return re.sub(r"\s+\n", "\n", re.sub(r"[ \t]+", " ", text)).strip()


def _imap(op: str, query: str = "", uid: str = "", n: int = 10) -> Any:
    user, pw = _creds()
    M = imaplib.IMAP4_SSL("imap.gmail.com")
    M.login(user, pw)
    try:
        M.select('"[Gmail]/All Mail"' if op == "search" else "INBOX", readonly=(op != "read"))
        if op == "read":
            typ, data = M.uid("fetch", uid, "(RFC822)")
            msg = email.message_from_bytes(data[0][1])
            return {
                "de": _h(msg["From"]),
                "a": _h(msg["To"]),
                "objet": _h(msg["Subject"]),
                "date": msg["Date"],
                "message_id": msg["Message-ID"],
                "texte": _body(msg)[:6000],
            }
        crit = ("X-GM-RAW", f'"{query}"') if op == "search" else (("UNSEEN",) if query == "unread" else ("ALL",))
        typ, data = M.uid("search", None, *crit)
        uids = data[0].split()[-n:][::-1]
        out = []
        for u in uids:
            typ, d = M.uid("fetch", u, "(BODY.PEEK[HEADER.FIELDS (FROM SUBJECT DATE)] FLAGS)")
            hdr = email.message_from_bytes(d[0][1])
            flags = d[0][0].decode(errors="ignore")
            try:
                when = parsedate_to_datetime(hdr["Date"]).strftime("%d/%m %H:%M")
            except Exception:  # noqa: BLE001
                when = ""
            out.append(
                {
                    "uid": u.decode(),
                    "de": re.sub(r"\s*<[^>]+>", "", _h(hdr["From"])),
                    "objet": _h(hdr["Subject"]),
                    "date": when,
                    "lu": "\\Seen" in flags,
                }
            )
        return out
    finally:
        M.logout()


# Ce qu'une machine met dans ses mails et qu'une personne ne met pas.
_MACHINE = re.compile(
    r"(^|[^a-z])(no|ne|do)[-_.]?(not[-_.]?)?reply|pas[-_.]?repondre|mailer-daemon|notification|newsletter", re.I
)


def nouveaux(repere: str, n: int = 20) -> tuple[str, list[dict[str, Any]]]:
    """Les mails arrivés dans la boîte depuis `repere` (rendu par l'appel d'avant ; vide : note seulement où on en est).
    → (nouveau repère, au plus `n` mails, le plus ancien d'abord). Lecture seule : rien n'est marqué comme lu."""
    user, pw = _creds()
    M = imaplib.IMAP4_SSL("imap.gmail.com", timeout=30)
    try:
        M.login(user, pw)
        M.select("INBOX", readonly=True)
        validite, suivant = (int(M.response(k)[1][0]) for k in ("UIDVALIDITY", "UIDNEXT"))
        fin = f"{validite}:{suivant - 1}"
        avant, _, dernier = repere.partition(":")
        if avant != str(validite) or not dernier.isdigit() or int(dernier) >= suivant - 1:
            return fin, []
        uids = M.uid("search", None, "UID", f"{int(dernier) + 1}:{suivant - 1}")[1][0].split()
        out = []
        for u in uids[-n:]:
            champs = "FROM SUBJECT DATE LIST-UNSUBSCRIBE LIST-ID PRECEDENCE AUTO-SUBMITTED"
            d = M.uid("fetch", u, f"(BODY.PEEK[HEADER.FIELDS ({champs})])")[1]
            if not d or not isinstance(d[0], tuple):  # supprimé entre-temps
                continue
            h = email.message_from_bytes(d[0][1])
            nom, adresse = parseaddr(_h(h["From"]))
            try:
                quand = parsedate_to_datetime(h["Date"]).astimezone().strftime("%d/%m %H:%M")
            except Exception:  # noqa: BLE001
                quand = ""
            machine = (
                bool(h["List-Unsubscribe"] or h["List-Id"])
                or str(h["Precedence"] or "").lower() in ("bulk", "list", "junk")
                or str(h["Auto-Submitted"] or "no").lower() != "no"
                or bool(_MACHINE.search(adresse))
                or adresse.lower() == user.lower()
            )
            out.append({"uid": u.decode(), "de": nom or adresse, "objet": _h(h["Subject"]), "date": quand, "automatique": machine})
        return fin, out
    finally:
        try:  # noqa: SIM105
            M.logout()
        except Exception:  # noqa: BLE001 — déjà coupé
            pass


def _send(to: str, subject: str, body: str, reply_to_id: str = "") -> None:
    user, pw = _creds()
    msg = EmailMessage()
    msg["From"], msg["To"], msg["Subject"] = user, to, subject
    if reply_to_id:
        msg["In-Reply-To"] = msg["References"] = reply_to_id
    msg.set_content(body)
    with smtplib.SMTP_SSL("smtp.gmail.com", 465) as s:
        s.login(user, pw)
        s.send_message(msg)
