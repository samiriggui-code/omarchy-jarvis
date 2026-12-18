"""Contrôles de décision (14/10, étude mémoire §5, contrôles 2 et 3) : échéance et contradiction.

Sans réseau ni voix : journal des décisions temporaire.

    cd core && .venv/bin/python -m jarvis_core._smoke_decisions_controles
"""
from __future__ import annotations

import asyncio
import logging
import tempfile
from datetime import datetime
from pathlib import Path

FAILS: list[str] = []


def check(label: str, ok: bool, detail: str = "") -> None:
    print(("  OK  " if ok else "  ÉCHEC ") + label + (f" ({detail})" if detail and not ok else ""))
    if not ok:
        FAILS.append(label)


def main() -> int:
    logging.disable(logging.CRITICAL)
    from jarvis_core.brain import evenements as E
    from jarvis_core.brain import fil, memory_feed

    journal = Path(tempfile.mkdtemp(prefix="smoke-decisions-"))
    (journal / "decisions").mkdir()
    memory_feed.JOURNAL = journal
    E.JOURNAL = journal / "evenements.jsonl"

    print("1. Échéance")
    d0 = datetime(2026, 9, 14, 10, 0)
    check("« à revoir dans un mois » → 30 jours", fil.echeance("On garde Redis, à revoir dans un mois.", d0) == datetime(2026, 10, 14, 10, 0))
    check("« dans 2 semaines »", fil.echeance("à revoir dans 2 semaines", d0).date() == datetime(2026, 9, 28).date())
    check("« on en reparle le 3/11 »", fil.echeance("on en reparle le 3/11", d0).date() == datetime(2026, 11, 3).date())
    check("« à revoir le 15 novembre »", fil.echeance("À revoir le 15 novembre", d0).date() == datetime(2026, 11, 15).date())
    check("date passée → l'an prochain", fil.echeance("à revoir le 1/02", d0).date() == datetime(2027, 2, 1).date())
    check("décision sans échéance", fil.echeance("IchiVol reste en test virtuel.", d0) is None)
    (journal / "decisions" / "2026-09-14_1000-redis.md").write_text(
        "# décision — projet ichivol\nOn garde Redis pour le cache, à revoir dans un mois.\n", encoding="utf-8")
    (journal / "decisions" / "2026-09-20_1000-front.md").write_text(
        "# décision — projet ichivol\nLe front reste en Next.js.\n", encoding="utf-8")
    (journal / "decisions" / "2026-10-01_1000-docker.md").write_text(
        "# décision\nOn évite Celery dans les projets : trop lourd, à revoir le 1 décembre.\n", encoding="utf-8")
    dues = fil.echeances(datetime(2026, 10, 14, 9, 0))
    check("échue aujourd'hui : rappelée", len(dues) == 1 and "Redis" in dues[0][1], str(dues))
    check("pas encore échue : rien", fil.echeances(datetime(2026, 10, 10, 9, 0)) == [])
    check("trop vieille (retard > 14 j) : plus rappelée", fil.echeances(datetime(2026, 11, 5, 9, 0)) == [])
    reel = fil.echeances
    fil.echeances = lambda now=None, retard_max=14: reel(datetime(2026, 10, 14, 9, 0))
    check("le réveil la cite", "Décisions à revoir" in fil.bloc_reveil() and "Redis" in fil.bloc_reveil())
    fil.echeances = reel

    print("2. Le veilleur la signale une fois par jour")
    from jarvis_core.desktop import proactive as P

    class Bureau:
        dit: list[str] = []

        async def announce(self, t: str, force: bool = False) -> None:
            self.dit.append(t)

    async def veilleur() -> None:
        b = Bureau()
        v = P.Proactive(b)
        E.abonner(v._sur_evenement)
        reel = fil.echeances
        fil.echeances = lambda now=None, retard_max=14: reel(datetime(2026, 10, 14, 9, 0))
        await v._check_echeances()
        await asyncio.sleep(0.05)
        n = len(b.dit)
        await v._check_echeances()
        await asyncio.sleep(0.05)
        fil.echeances = reel
        E.desabonner(v._sur_evenement)
        check("dite une fois", n == 1 and "Redis" in b.dit[0] and len(b.dit) == 1, str(b.dit))

    class Neuf(datetime):                                     # 9 h du matin, quel que soit l'instant du test
        @classmethod
        def now(cls, tz=None):  # noqa: ARG003
            return datetime(2026, 10, 14, 9, 0)

    P.datetime = Neuf
    asyncio.run(veilleur())

    print("3. Contradiction")
    diff = ("diff --git a/requirements.txt b/requirements.txt\n--- a/requirements.txt\n+++ b/requirements.txt\n"
            "@@ -1 +1,3 @@\n fastapi\n+celery>=5\n+httpx\n"
            "diff --git a/app.py b/app.py\n--- a/app.py\n+++ b/app.py\n+import celery\n")
    check("dépendances ajoutées lues dans requirements.txt seulement", fil.dependances_ajoutees(diff) == {"celery", "httpx"},
          str(fil.dependances_ajoutees(diff)))
    pj = ('--- a/package.json\n+++ b/package.json\n+    "redis": "^4.6.0",\n+    "@tanstack/query": "5"\n')
    check("package.json : noms des paquets", fil.dependances_ajoutees(pj) == {"redis", "query"}, str(fil.dependances_ajoutees(pj)))
    c = fil.contradictions("IchiVol", diff)
    check("Celery écarté par une décision : signalé", len(c) == 1 and "celery" in c[0], str(c))
    check("Redis gardé (pas de refus) : rien à signaler", fil.contradictions("IchiVol", pj) == [])
    check("rien d'ajouté : rien", fil.contradictions("IchiVol", "--- a/app.py\n+++ b/app.py\n+x = 1\n") == [])

    print(f"\n{'ÉCHECS : ' + ', '.join(FAILS) if FAILS else 'Tout est bon.'}")
    return 1 if FAILS else 0


if __name__ == "__main__":
    raise SystemExit(main())
