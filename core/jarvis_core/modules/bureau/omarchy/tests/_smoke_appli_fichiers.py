"""Outil `appli`, lot 1 du 21/12 : PDF (fusionner, garder, retirer des pages), images (taille, format, noir et blanc,
WhatsApp) et son d'une vidéo. Par le vrai point d'entrée (`appli.handler`, comme le cerveau l'appelle), sur de vrais
fichiers créés dans un dossier jetable par qpdf, ImageMagick et ffmpeg. Rien n'est affiché ni envoyé.

    cd core && .venv/bin/python -m jarvis_core.tests appli_fichiers
"""
from __future__ import annotations

import asyncio
import shutil
import subprocess
import tempfile
from pathlib import Path

from jarvis_core.modules.bureau.omarchy import applis_tools as A

FAILS: list[str] = []


def check(label: str, ok: bool, detail: str = "") -> None:
    print(("  OK  " if ok else "  ÉCHEC ") + label + (f" ({detail})" if detail and not ok else ""))
    if not ok:
        FAILS.append(label)


def appli(**a) -> tuple[bool, str]:
    r = asyncio.run(A.appli.handler(a))
    return not r.get("is_error"), " ".join(p.get("text", "") for p in r.get("content") or [])


def pages(p: Path) -> int:
    out = subprocess.run(["qpdf", "--show-npages", str(p)], capture_output=True, text=True).stdout.strip()
    return int(out) if out.isdigit() else -1


def formes(p: Path) -> list[str]:
    """La forme de chaque page : L (en largeur, venue de a.pdf) ou H (en hauteur, venue de b.pdf)."""
    from pypdf import PdfReader

    return ["L" if pg.mediabox.width > pg.mediabox.height else "H" for pg in PdfReader(str(p)).pages]


def dims(p: Path) -> str:
    return subprocess.run(["magick", "identify", "-format", "%wx%h", str(p)], capture_output=True, text=True).stdout


def main() -> int:
    check("les trois actions sont déclarées", {"pdf", "image", "extraire_son"} <= set(A.ACTIONS))
    with tempfile.TemporaryDirectory(prefix="jarvis-appli-") as d:
        dd = Path(d)

        if shutil.which("qpdf") and shutil.which("magick"):
            print("— PDF")
            for nom, n, taille in (("a", 3, "300x200"), ("b", 2, "200x300")):   # a : pages en largeur ; b : en hauteur
                imgs = []
                for i in range(1, n + 1):
                    img = dd / f"{nom}{i}.png"
                    subprocess.run(["magick", "-size", taille, "xc:white", "-pointsize", "40", "-annotate", "+40+110",
                                    f"{nom.upper()}{i}", str(img)], check=True)
                    imgs.append(str(img))
                subprocess.run(["magick", *imgs, str(dd / f"{nom}.pdf")], check=True)
            a, b = dd / "a.pdf", dd / "b.pdf"
            ok, t = appli(action="pdf", op="fusionner", fichiers=[str(a), str(b)])
            fusion = dd / "a-fusion.pdf"
            check("fusionner : 5 pages, dans l'ordre (a puis b)", ok and formes(fusion) == ["L", "L", "L", "H", "H"],
                  f"{t} · {formes(fusion) if fusion.exists() else '-'}")
            ok, t = appli(action="pdf", op="garder", cible=str(a), pages="1,3")
            extrait = dd / "a-extrait.pdf"
            check("garder 1,3 : 2 pages", ok and pages(extrait) == 2, t)
            ok, t = appli(action="pdf", op="retirer", cible=str(a), pages="2")
            check("retirer la page 2 : 2 pages", ok and pages(dd / "a-sans-pages.pdf") == 2, t)
            ok, t = appli(action="pdf", op="garder", cible=str(a), pages="2-z")
            check("« z » veut dire la dernière page", ok and pages(dd / "a-extrait-2.pdf") == 2, t)
            check("l'original n'est jamais touché", pages(a) == 3)
            check("page hors du PDF refusée", not appli(action="pdf", op="garder", cible=str(a), pages="4")[0])
            check("pages piégées refusées", not appli(action="pdf", op="garder", cible=str(a), pages="1;rm -rf ~")[0])
            check("tout retirer refusé", not appli(action="pdf", op="retirer", cible=str(a), pages="1-3")[0])
            check("fusionner un seul PDF refusé", not appli(action="pdf", op="fusionner", fichiers=[str(a)])[0])
            check("un fichier qui n'est pas un PDF refusé",
                  not appli(action="pdf", op="fusionner", fichiers=[str(a), str(dd / "a1.png")])[0])
            check("pages : « 1-3,5 » compris", A._liste_pages("1-3,5", 6) == [1, 2, 3, 5] and A._plages([1, 2, 3, 5]) == "1-3,5")

        if shutil.which("magick"):
            print("— images")
            photo = dd / "photo.png"
            subprocess.run(["magick", "-size", "2400x1600", "gradient:red-blue", str(photo)], check=True)
            ok, t = appli(action="image", cible=str(photo), whatsapp=True)
            wa = dd / "photo-whatsapp.jpg"
            check("WhatsApp : JPEG, 1600 px au plus long, plus léger", ok and wa.exists() and dims(wa) == "1600x1067"
                  and wa.stat().st_size < photo.stat().st_size, f"{t} · {dims(wa) if wa.exists() else '-'}")
            ok, t = appli(action="image", cible=str(photo), noir_et_blanc=True)
            nb = dd / "photo-nb.png"
            gris = subprocess.run(["magick", "identify", "-format", "%[colorspace]", str(nb)], capture_output=True,
                                  text=True).stdout if nb.exists() else ""
            check("noir et blanc : en niveaux de gris", ok and gris == "Gray", f"{t} · {gris}")
            ok, t = appli(action="image", cible=str(photo), format="webp")
            check("changer de format : WebP", ok and (dd / "photo.webp").exists(), t)
            ok, t = appli(action="image", cible=str(photo), largeur=8000)
            check("jamais agrandie", ok and dims(dd / "photo-8000px.png") == "2400x1600", t)
            check("rien demandé : refusé", not appli(action="image", cible=str(photo))[0])
            check("format de sortie inconnu refusé", not appli(action="image", cible=str(photo), format="exe")[0])
            heic = dd / "x.heic"
            heic.write_bytes(b"0")
            check("HEIC : dit non lu", not appli(action="image", cible=str(heic), whatsapp=True)[0])

        if shutil.which("ffmpeg"):
            print("— son d'une vidéo")
            vid = dd / "clip.mp4"
            subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-f", "lavfi", "-i", "testsrc=duration=2:size=160x120",
                            "-f", "lavfi", "-i", "sine=frequency=440:duration=2", "-shortest", "-pix_fmt", "yuv420p", str(vid)],
                           check=True)
            ok, t = appli(action="extraire_son", cible=str(vid))
            mp3 = dd / "clip.mp3"
            codec = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "stream=codec_name", "-of", "csv=p=0", str(mp3)],
                                   capture_output=True, text=True).stdout.strip() if mp3.exists() else ""
            check("MP3 extrait, vidéo intacte", ok and codec == "mp3" and vid.exists(), f"{t} · {codec}")
            muet = dd / "muet.mp4"
            subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-f", "lavfi", "-i", "testsrc=duration=1:size=160x120",
                            "-pix_fmt", "yuv420p", str(muet)], check=True)
            ok, t = appli(action="extraire_son", cible=str(muet))
            check("vidéo sans son : dit clairement, aucun fichier vide", not ok and "pas de son" in t
                  and not (dd / "muet.mp3").exists(), t)

    print("\n" + ("TOUT VERT" if not FAILS else f"{len(FAILS)} ÉCHEC(S) : " + " · ".join(FAILS)))
    return 1 if FAILS else 0


if __name__ == "__main__":
    raise SystemExit(main())
