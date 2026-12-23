"""Les applications d'Omarchy pilotées par Jarvis (12/10) : catalogue, noms dits à la voix, commandes de lancement,
cibles validées, et les vraies commandes (conversion LibreOffice, découpe vidéo, place sur le disque, garde-fous des
services). Rien n'est affiché ni lancé à l'écran.

    cd core && .venv/bin/python -m jarvis_core.tests applis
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


def texte(r) -> str:
    return " ".join(p.get("text", "") for p in r.get("content") or [])


def main() -> int:
    A._show = lambda *a, **k: None                                          # rien à l'écran pendant le test
    import jarvis_core.modules.bureau.systeme.apps_tools as apps

    apps._show = lambda *a, **k: None

    print("— catalogue")
    attendues = ["obsidian", "omawrite", "writer", "calc", "impress", "omacalc", "xournal", "evince", "pinta", "tensaku",
                 "imv", "mpv", "vlc", "omacut", "kdenlive", "obs", "cliamp", "chromium", "localsend", "moonlight", "aether",
                 "fichiers", "disques", "dua", "btop", "lazydocker", "lazygit", "services", "instantanes", "voxtype",
                 "vscode", "neovim", "hey", "basecamp", "contacts", "maps", "messages", "photos",
                 "youtube", "x", "discord", "zoom", "homeassistant"]
    manque = [i for i in attendues if i not in A.CATALOGUE]
    check("toutes les applis d'Omarchy sont au catalogue", not manque, ", ".join(manque))
    sans_bin = [i for i, f in A.CATALOGUE.items() if not shutil.which(A.argv(i)[0] if not f.get("terminal") else "foot")]
    check("chaque commande de lancement existe sur la machine", not sans_bin, ", ".join(sans_bin))
    check("chaque fiche a une description et une famille connue",
          all(f.get("quoi") and f["famille"] in A.FAMILLES for f in A.CATALOGUE.values()))

    print("— noms dits à la voix")
    for dit, attendu in [("LibreOffice Calc", "calc"), ("le lecteur PDF", "evince"), ("calculatrice", "omacalc"),
                         ("VS Code", "vscode"), ("Home Assistant", "homeassistant"), ("Disques", "disques"),
                         ("excel", "calc"), ("git", "lazygit")]:
        check(f"« {dit} » → {attendu}", A.trouver(dit) == attendu, str(A.trouver(dit)))
    check("nom inconnu → rien", A.trouver("photoshop pro max") is None)

    print("— lancement")
    check("appli texte dans un terminal reconnaissable", A.argv("btop")[:2] == ["foot", "--app-id=jarvis-appli-btop"])
    check("sans cible, l'argument {cible} disparaît", A.argv("evince") in (["papers"], ["evince"]))
    check("avec cible, elle est passée", A.argv("evince", "/tmp/a.pdf")[1:] == ["/tmp/a.pdf"])
    check("lazygit s'ouvre dans le dossier du projet", "--working-directory=/tmp" in A.argv("lazygit", "/tmp"))
    check("appli web : fenêtre d'application Omarchy", A.argv("hey")[0] == "omarchy-launch-webapp")
    check("cible fichier inexistant refusée", A.cible_valide("evince", "/nulle/part.pdf")[1] != "")
    check("lien non http refusé", A.cible_valide("chromium", "file:///etc/passwd")[1] != "")
    check("appli sans cible : cible refusée", A.cible_valide("omacalc", "/tmp")[1] != "")
    check("dossier attendu, fichier donné → son dossier", A.cible_valide("fichiers", "/etc/hostname")[0] == "/etc")

    with tempfile.TemporaryDirectory() as d:
        dd = Path(d)
        print("— commandes directes")
        if shutil.which("soffice"):
            src = dd / "lettre.txt"
            src.write_text("Bonjour,\nceci est un essai.\n", encoding="utf-8")
            r = asyncio.run(A.convertir(str(src), "pdf"))
            check("LibreOffice : conversion en PDF", (dd / "lettre.pdf").exists(), texte(r))
            r = asyncio.run(A.convertir(str(src), "pdf"))
            check("pas d'écrasement d'un fichier existant", r.get("is_error") is True)
        if shutil.which("ffmpeg"):
            vid = dd / "clip.mp4"
            subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-f", "lavfi", "-i", "testsrc=duration=6:size=320x240:rate=25",
                            "-pix_fmt", "yuv420p", str(vid)], check=False)
            r = asyncio.run(A.couper_video(str(vid), "1", "0:04"))
            out = dd / "clip-coupee.mp4"
            dur = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(out)],
                                 capture_output=True, text=True).stdout.strip() if out.exists() else ""
            check("découpe vidéo : nouveau fichier de ~3 s, original intact", out.exists() and 2.0 <= float(dur or 0) <= 4.2
                  and vid.exists(), f"{texte(r)} durée={dur}")
            check("fin avant début refusée", asyncio.run(A.couper_video(str(vid), "5", "2")).get("is_error") is True)
        check("temps en mm:ss compris", A._secondes("1:30") == 90 and A._secondes("12,5") == 12.5)
        (dd / "gros").mkdir()
        (dd / "gros" / "f.bin").write_bytes(b"0" * 300_000)
        (dd / "petit.txt").write_text("x")
        r = asyncio.run(A.disque(str(dd)))
        check("place sur le disque : le plus gros d'abord", "gros" in texte(r).split("Les plus gros :")[-1][:20], texte(r))

    print("— impression (rien n'est imprimé)")
    check("actions imprimer et imprimante présentes", "imprimer" in A.ACTIONS and "imprimante" in A.ACTIONS)
    r = asyncio.run(A.imprimer("/nulle/part.pdf", "", 1))
    check("fichier introuvable : rien n'est envoyé", r.get("is_error") is True, texte(r))

    print("— garde-fous des services")
    r = asyncio.run(A.service("jarvis-core", "restart"))
    check("Jarvis ne redémarre pas son propre cœur", r.get("is_error") is True)
    check("nom de service piégé refusé", asyncio.run(A.service("x; rm -rf ~", "stop")).get("is_error") is True)
    r = asyncio.run(A.service("jarvis-whatsapp", "restart"))
    check("redémarrer un service attend l'accord du propriétaire", "RIEN N'EST FAIT" in texte(r), texte(r)[:120])

    print("\n" + ("TOUT VERT" if not FAILS else f"{len(FAILS)} ÉCHEC(S) : " + " · ".join(FAILS)))
    return 1 if FAILS else 0


if __name__ == "__main__":
    raise SystemExit(main())
