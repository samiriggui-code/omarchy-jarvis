"""Connexion Google Agenda : lecture par les « adresses secrètes au format iCal » (JARVIS_GCAL_ICS_URL, plusieurs
adresses séparées par des virgules). Le client seul : l'outil `agenda` reste dans
`modules/communication/messages/mail_tools.py`.
"""

from __future__ import annotations

import os
from datetime import date, datetime, timedelta
from typing import Any
from urllib import request


def _events(start: date, days: int) -> list[dict[str, Any]]:
    import icalendar
    import recurring_ical_events

    out = []
    for url in [u.strip() for u in os.environ.get("JARVIS_GCAL_ICS_URL", "").split(",") if u.strip()]:
        with request.urlopen(request.Request(url, headers={"User-Agent": "jarvis-os"}), timeout=20) as r:
            cal = icalendar.Calendar.from_ical(r.read())
        for ev in recurring_ical_events.of(cal).between(start, start + timedelta(days=days)):
            st = ev.get("DTSTART").dt
            allday = not isinstance(st, datetime)
            out.append(
                {
                    "quand": st.strftime("%a %d/%m") + ("" if allday else st.strftime(" %H:%M")),
                    "tri": st.isoformat() if not allday else datetime.combine(st, datetime.min.time()).isoformat(),
                    "quoi": str(ev.get("SUMMARY", "")),
                    "ou": str(ev.get("LOCATION", "") or ""),
                    "journee": allday,
                    "agenda": str(cal.get("X-WR-CALNAME", "")),
                }
            )
    return sorted(out, key=lambda e: e["tri"])
