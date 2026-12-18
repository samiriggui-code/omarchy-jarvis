"""diaporama (2/11) : une présentation PowerPoint (.pptx) rangée dans ~/Documents/Jarvis, ouverte par appli (Impress).

Un HOME temporaire : la présentation est vraiment écrite par python-pptx puis relue ; l'ouverture dans Impress est
simulée (aucune appli n'est lancée).

    cd core && .venv/bin/python -m jarvis_core.modules.bureau.bureautique.tests._smoke_presentation_pptx
"""
from __future__ import annotations

import asyncio
import json
import logging
import os
import tempfile
from pathlib import Path

FAILS: list[str] = []


def check(label: str, ok: bool, detail: str = "") -> None:
    print(("  OK  " if ok else "  ÉCHEC ") + label + (f" ({detail})" if detail and not ok else ""))
    if not ok:
        FAILS.append(label)


def main() -> int:
    logging.disable(logging.CRITICAL)
    home = Path(tempfile.mkdtemp(prefix="smoke-pptx-"))
    os.environ["HOME"] = str(home)
    (home / "Pictures").mkdir()
    (home / "secret").mkdir()
    (home / "Pictures" / ".cache").mkdir()
    from PIL import Image

    Image.new("RGB", (800, 400), (30, 90, 200)).save(home / "Pictures" / "schema.png")
    Image.new("RGB", (10, 10)).save(home / "secret" / "x.png")
    Image.new("RGB", (10, 10)).save(home / "Pictures" / ".cache" / "y.png")
    (home / "Pictures" / "notes.txt").write_text("pas une image")

    from jarvis_core.socle.util import ui_hook
    from jarvis_core.modules.bureau.omarchy import applis_tools
    from jarvis_core.modules.bureau.bureautique import office_tools as O

    vus: list[dict] = []
    ui_hook.emit = lambda m: vus.append(m)
    ouverts: list[tuple] = []

    async def faux_ouvrir(i, cible, dans_interface):
        ouverts.append((i, cible, dans_interface))
        return {"content": [{"type": "text", "text": "LibreOffice Impress ouverte dans l'interface"}]}

    applis_tools._ouvrir = faux_ouvrir

    def appel(**a):
        r = asyncio.run(O.diaporama.handler(a))
        return r, r["content"][0]["text"]

    print("1. Créer")
    r, t = appel(title="Le système solaire", subtitle="CM1 · Ève", slides=[
        {"title": "Le Soleil", "points": ["Une étoile", "99 % de la masse"], "notes": "Commencer par une question"},
        {"title": "Les planètes", "points": ["Mercure", "Vénus", "La Terre"], "image": "~/Pictures/schema.png"},
        {"title": "Conclusion"}])
    data = json.loads(t.split(" · ")[0]) if not r.get("is_error") else {}
    p = Path(data.get("pptx", "/absent"))
    check("rangée dans ~/Documents/Jarvis, en .pptx", not r.get("is_error") and p.parent == home / "Documents" / "Jarvis"
          and p.suffix == ".pptx" and p.is_file(), t)
    check("titre + 3 diapos = 4 diapositives", data.get("diapositives") == 4, t)
    from pptx import Presentation

    prs = Presentation(str(p)) if p.is_file() else None
    diapos = list(prs.slides) if prs else []
    check("diapo de titre : titre et sous-titre", diapos and diapos[0].shapes.title.text == "Le système solaire"
          and "CM1" in diapos[0].placeholders[1].text)
    textes = [[s.text_frame.text for s in d.shapes if s.has_text_frame] for d in diapos]
    check("titres et points des diapos", len(diapos) == 4 and textes[1][0] == "Le Soleil" and "99 % de la masse" in textes[1][1]
          and "La Terre" in textes[2][1], str(textes))
    images = [s for s in diapos[2].shapes if s.shape_type == 13] if len(diapos) > 2 else []
    check("l'image du disque sur sa diapo, dans la diapo", len(images) == 1 and images[0].left + images[0].width <= prs.slide_width
          and images[0].top + images[0].height <= prs.slide_height)
    check("notes de l'orateur", len(diapos) > 1 and diapos[1].notes_slide.notes_text_frame.text == "Commencer par une question")
    check("format 16:9", prs is not None and abs(prs.slide_width / prs.slide_height - 16 / 9) < 0.01)
    check("aperçu dans l'interface (liste des diapos)", vus and vus[-1].get("kind") == "display"
          and vus[-1]["panels"][0]["items"][1] == "Le Soleil")
    check("sans open : rien n'est ouvert", not ouverts)

    print("2. Ouvrir (appli, Impress)")
    r, t = appel(title="Ouvre-moi", slides=[{"title": "Une", "points": ["a"]}], open=True)
    check("open : ouverte par appli dans Impress, posée dans l'interface", not r.get("is_error") and ouverts
          and ouverts[-1][0] == "impress" and ouverts[-1][1].endswith(".pptx") and ouverts[-1][2] is True
          and "Impress" in t, f"{t} {ouverts}")

    print("3. Refus")
    for image, attendu, label in (("~/secret/x.png", "hors des dossiers permis", "image hors des dossiers permis"),
                                  ("~/Pictures/.cache/y.png", "caché", "image dans un dossier caché"),
                                  ("~/Pictures/notes.txt", "pas une image", "pas une image"),
                                  ("~/Pictures/absente.png", "introuvable", "image absente")):
        avant = sorted((home / "Documents" / "Jarvis").iterdir())
        r, t = appel(title="Refus", slides=[{"title": "x", "image": image}])
        check(f"refusé : {label}, rien n'est écrit", r.get("is_error") and attendu in t
              and sorted((home / "Documents" / "Jarvis").iterdir()) == avant, t)
    r, t = appel(title="", slides=[{"title": "x"}])
    check("sans titre : refusé", r.get("is_error"))

    print(f"\n{'ÉCHECS : ' + ', '.join(FAILS) if FAILS else 'Tout est bon.'}")
    return 1 if FAILS else 0


if __name__ == "__main__":
    raise SystemExit(main())
