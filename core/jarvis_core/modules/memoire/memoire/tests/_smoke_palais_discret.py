"""La mémoire ne relit pas au redémarrage ce qui n'a pas changé.

Vrai `mine_async()` et vrai index (`memoire_index`) sur un HOME factice ; seul le passage par `_mine` est compté."""
from __future__ import annotations

import asyncio
import os
import tempfile
import time
from pathlib import Path

TMP = Path(tempfile.mkdtemp(prefix="jarvis-palais-"))
os.environ["HOME"] = str(TMP)
os.environ["JARVIS_MEMOIRE_INDEX"] = str(TMP / "index.sqlite3")


def main() -> int:
    from jarvis_core.brain import memoire_index as M
    from jarvis_core.brain import palace as P

    assert P.HOME == TMP, "HOME factice non pris"
    P.CONVOS.mkdir(parents=True)
    (P.CONVOS / "2026-11-04.md").write_text("# échange\nle perroquet bleu\n")
    P._notes_source = lambda: None   # type: ignore[assignment] — seulement les conversations ici
    passages: list[str] = []
    vrai = P._mine

    async def compte(path: Path, mode: str, wing: str) -> None:
        passages.append(wing)
        await vrai(path, mode, wing)
    P._mine = compte                 # type: ignore[assignment]

    echecs = []

    def check(nom: str, ok: bool, detail: str = "") -> None:
        print(("  OK  " if ok else "  ÉCHEC  ") + nom + (f" — {detail}" if detail and not ok else ""))
        if not ok:
            echecs.append(nom)

    asyncio.run(P.mine_async())
    check("première fois : indexé", passages == ["conversations"] and bool(M.chercher("perroquet")), str(passages))
    check("l'état est gardé sur disque", P.ETAT.exists())

    P._last["convos"] = 0.0                       # redémarrage du Core : l'état en mémoire est perdu
    P._charger_etat()
    asyncio.run(P.mine_async())
    check("après redémarrage, rien de changé : pas de réindexation", len(passages) == 1, str(passages))

    time.sleep(0.01)
    (P.CONVOS / "2026-11-04.md").write_text("# échange\nle perroquet bleu\nune tortue de plus\n")
    os.utime(P.CONVOS / "2026-11-04.md", (time.time() + 5, time.time() + 5))
    asyncio.run(P.mine_async())
    check("une conversation nouvelle : réindexée", len(passages) == 2 and bool(M.chercher("tortue")), str(passages))
    print("\nTout est bon." if not echecs else f"\n{len(echecs)} échec(s)")
    return 1 if echecs else 0


if __name__ == "__main__":
    raise SystemExit(main())
