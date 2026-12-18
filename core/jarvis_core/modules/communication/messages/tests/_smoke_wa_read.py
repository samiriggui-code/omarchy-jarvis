"""Smoke test — lecture des messages WhatsApp du propriétaire (action `read`), sans WhatsApp réel.

    python -m jarvis_core.tests wa_read
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[5]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from jarvis_core.socle.moteur import agent_sdk
from jarvis_core.socle.util import ui_hook  # noqa: E402
from jarvis_core.modules.communication.messages import whatsapp_tools as w  # noqa: E402


def main() -> None:
    # Qui est dans quelle conversation.
    assert w._is_own(["Samir Durand (vous)", "Envoyez-vous un message"], "")
    assert w._is_own(["Envoyez-vous un message"], "Samir Durand") and w._is_own(["Samir Durand", "x"], "Samir Durand")
    assert w._is_own(["Message yourself"], "") and w._is_own(["Samir (You)"], "")
    assert not w._is_own(["Marie Dupont", "en ligne"], "Samir Durand") and not w._is_own([], "Samir Durand")
    print("  ✓ conversation du propriétaire reconnue (nom connu, « (vous) », « Envoyez-vous un message »), pas celle d'un autre")

    assert w._when("[21:14, 10/10/2026] Samir Durand: ") == "10/10 21:14"
    assert w._when("[9:05 PM, 10/10/2026] Samir: ") == "10/10 9:05" and w._when("") == ""
    print("  ✓ date et heure lues dans l'attribut du message")

    # Les messages automatiques commencent par la tête de robot ; l'emoji est lu depuis <img alt> (le JS le garde).
    assert "x.alt" in w._READ_JS and "data-pre-plain-text" in w._READ_JS and w.ROBOT == "🤖"
    print("  ✓ extraction : l'emoji 🤖 est lu depuis l'attribut alt (innerText l'aurait perdu)")

    shown: list[dict] = []
    ui_hook.emit = lambda ev: None
    ui_hook.show = lambda kind, **kw: shown.append({"kind": kind, **kw})
    msgs = [{"when": "10/10 21:14", "auto": True, "text": "🤖 ✅ Approuvé"}, {"when": "10/10 21:13", "auto": False, "text": "OK"}]
    w._show_messages(msgs, "Samir Durand (vous)")
    rows = shown[-1]["panels"][0]["rows"]
    assert shown[-1]["kind"] == "display" and rows[0][1].startswith("🤖") and rows[1][1] == "Moi", rows
    assert shown[-1]["panels"][0]["columns"] == ["Quand", "De", "Message"]
    print("  ✓ fenêtre de l'interface : « 🤖 AUTARK » pour les automatiques, « Moi » pour les siens")

    import asyncio
    import tempfile

    w.DOWNLOADS = Path(tempfile.mkdtemp()) / "Downloads"

    class Fake:
        suggested_filename = "Fiverr Premium Kit.zip"

        async def save_as(self, p: str) -> None:
            Path(p).write_bytes(b"zip")

    asyncio.run(w._save_download(Fake()))
    asyncio.run(w._save_download(Fake()))
    names = sorted(f.name for f in w.DOWNLOADS.iterdir())
    assert names == ["Fiverr Premium Kit (1).zip", "Fiverr Premium Kit.zip"], names
    evil = w._free_name("../../etc/passwd")
    assert evil.parent == w.DOWNLOADS and "/" not in evil.name and evil.name not in ("", ".", ".."), evil
    print("  ✓ téléchargement WhatsApp rangé dans ~/Downloads, sans écraser ni sortir du dossier")

    assert "read" in str(w.whatsapp.input_schema) and "limit" in str(w.whatsapp.input_schema)
    assert "whatsapp read" in Path(agent_sdk.__file__).read_text(encoding="utf-8")
    print("  ✓ action `read` déclarée, avec sa consigne vocale")
    print("tout est vert")


if __name__ == "__main__":
    main()
