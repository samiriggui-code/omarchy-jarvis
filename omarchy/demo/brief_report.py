#!/usr/bin/env python3
"""Bilan d'un brief de démonstration enregistré.

  - découpe la vidéo en séquences, une par étape (horodatage ~/.local/state/jarvis/brief-etapes.jsonl) ;
  - consommation Claude par étape (~/.local/state/jarvis/claude-usage.jsonl) et ElevenLabs (compteur avant/après) ;
  - écrit un compte rendu HTML (graphiques) et une note Obsidian « Jarvis/Brief démo ».

Usage : brief_report.py <video.mp4> [dossier de sortie]
"""
from __future__ import annotations

import html
import json
import os
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

STATE = Path.home() / ".local/state/jarvis"


def _load(name: str) -> list[dict]:
    p = STATE / name
    return [json.loads(l) for l in p.read_text(encoding="utf-8").splitlines() if l.strip()] if p.exists() else []


def _eleven_now() -> dict:
    key = os.environ.get("JARVIS_ELEVENLABS_API_KEY") or os.environ.get("ELEVENLABS_API_KEY")
    req = urllib.request.Request("https://api.elevenlabs.io/v1/user/subscription", headers={"xi-api-key": key or ""})
    return json.loads(urllib.request.urlopen(req, timeout=15).read())


def _slug(s: str) -> str:
    keep = "".join(c if c.isalnum() else "-" for c in s.lower())
    return "-".join(p for p in keep.split("-") if p)[:40] or "etape"


def main() -> None:
    video = Path(sys.argv[1]).expanduser()
    out = Path(sys.argv[2]).expanduser() if len(sys.argv) > 2 else video.parent / f"brief-demo-{time.strftime('%Y-%m-%d_%H-%M')}"
    out.mkdir(parents=True, exist_ok=True)
    t_rec = float((STATE / "demo-enregistrement-debut.txt").read_text().strip())
    steps = _load("brief-etapes.jsonl")
    usage = _load("claude-usage.jsonl")
    dur = float(subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(video)],
                               capture_output=True, text=True).stdout.strip() or 0)
    t_end = t_rec + dur

    # séquences
    seqs = []
    for i, st in enumerate(steps):
        a = max(0.0, st["t"] - t_rec - 1)
        b = (steps[i + 1]["t"] - t_rec - 1) if i + 1 < len(steps) else dur
        if b - a < 2:
            continue
        f = out / f"{st['etape']:02d}-{_slug(st['intro'])}.mp4"
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-ss", f"{a:.2f}", "-to", f"{b:.2f}", "-i", str(video),
                        "-c:v", "libx264", "-preset", "veryfast", "-crf", "20", "-c:a", "aac", "-b:a", "160k", str(f)], check=False)
        tok = [u for u in usage if st["t"] <= u["t"] < (steps[i + 1]["t"] if i + 1 < len(steps) else t_end + 600)]
        seqs.append({"etape": st["etape"], "titre": st["intro"], "fichier": f.name, "duree_s": round(b - a),
                     "tours": len(tok), "cache_lu": sum(u.get("cache_lu") or 0 for u in tok),
                     "cache_cree": sum(u.get("cache_cree") or 0 for u in tok), "sortie": sum(u.get("sortie") or 0 for u in tok),
                     "entree": sum(u.get("entree") or 0 for u in tok), "cout_usd": round(sum(u.get("cout_usd") or 0 for u in tok), 3),
                     "secondes_claude": round(sum((u.get("duree_ms") or 0) for u in tok) / 1000)})

    before = json.loads((STATE / "demo-elevenlabs-avant.json").read_text())
    try:
        after = _eleven_now()
        el_chars = (after.get("character_count") or 0) - (before.get("caracteres_utilises") or 0)
        el_limit = after.get("character_limit")
    except Exception:  # noqa: BLE001
        el_chars, el_limit = None, before.get("limite")
    models: dict[str, int] = {}
    for u in usage:
        if t_rec <= u["t"] <= t_end + 600:
            models[u["modele"]] = models.get(u["modele"], 0) + 1
    tot = {k: sum(s[k] for s in seqs) for k in ("tours", "cache_lu", "cache_cree", "sortie", "entree", "secondes_claude")}
    tot["cout_usd"] = round(sum(s["cout_usd"] for s in seqs), 2)
    data = {"video": str(video), "duree_s": round(dur), "sequences": seqs, "total_claude": tot, "modeles": models,
            "elevenlabs_caracteres": el_chars, "elevenlabs_limite": el_limit}
    (out / "bilan.json").write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")

    # compte rendu HTML (barres en SVG, sans dépendance)
    mx = max([s["cache_lu"] + s["cache_cree"] + s["sortie"] for s in seqs] or [1])
    rows = "".join(
        f"<tr><td>{s['etape']}</td><td>{html.escape(s['titre'])}</td><td>{s['duree_s']} s</td><td>{s['tours']}</td>"
        f"<td><svg width='220' height='12'><rect width='{220 * s['cache_lu'] / mx:.0f}' height='12' fill='#59ebff'/>"
        f"<rect x='{220 * s['cache_lu'] / mx:.0f}' width='{220 * s['cache_cree'] / mx:.0f}' height='12' fill='#ff941f'/></svg></td>"
        f"<td>{s['cache_lu'] + s['cache_cree'] + s['entree']:,}</td><td>{s['sortie']:,}</td><td>{s['secondes_claude']} s</td>"
        f"<td><a href='{s['fichier']}'>vidéo</a></td></tr>" for s in seqs).replace(",", " ")
    page = f"""<!doctype html><html lang="fr"><meta charset="utf-8"><title>Bilan brief démo</title>
<style>body{{font-family:system-ui;background:#0b1020;color:#e6f3fa;margin:24px}}td,th{{padding:6px 10px;border-bottom:1px solid #223}}
th{{text-align:left;color:#59ebff}}.k{{display:inline-block;margin:0 24px 16px 0}}.k b{{font-size:26px;color:#59ebff;display:block}}</style>
<h1>Bilan du brief de démonstration</h1>
<div class="k"><b>{round(dur/60)} min</b>durée</div><div class="k"><b>{len(seqs)}</b>séquences</div>
<div class="k"><b>{tot['tours']}</b>tours Claude</div><div class="k"><b>{(tot['cache_lu']+tot['cache_cree']+tot['entree']):,}</b>tokens lus</div>
<div class="k"><b>{tot['sortie']:,}</b>tokens écrits</div><div class="k"><b>{el_chars if el_chars is not None else '?'}</b>caractères ElevenLabs</div>
<div class="k"><b>{tot['cout_usd']} $</b>équivalent API (inclus dans l'abonnement Max)</div>
<p>Modèles : {', '.join(f'{k} × {v}' for k, v in models.items()) or '—'} · barres : <span style="color:#59ebff">relu en cache</span> /
<span style="color:#ff941f">mis en cache</span></p>
<table><tr><th>#</th><th>Étape</th><th>Durée</th><th>Tours</th><th>Tokens (cache)</th><th>Lus</th><th>Écrits</th><th>Claude</th><th></th></tr>{rows}</table>
</html>""".replace(",", " ")
    (out / "bilan.html").write_text(page, encoding="utf-8")

    # note Obsidian
    vault = Path.home() / "Documents/Obsidian Vault/Jarvis"
    if vault.parent.is_dir():
        vault.mkdir(parents=True, exist_ok=True)
        lines = [f"# Brief démo — {time.strftime('%d/%m/%Y %H:%M')}", "", f"- Vidéo complète : `{video}`", f"- Séquences : `{out}`",
                 f"- Durée : {round(dur / 60)} min · {len(seqs)} séquences · {tot['tours']} tours Claude · "
                 f"{tot['cache_lu'] + tot['cache_cree'] + tot['entree']} tokens lus · {tot['sortie']} écrits · "
                 f"ElevenLabs {el_chars} caractères", "", "## Étapes", ""]
        lines += [f"{s['etape']}. **{s['titre']}** — {s['duree_s']} s · {s['tours']} tours · `{s['fichier']}`" for s in seqs]
        (vault / "Brief démo.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(json.dumps({"dossier": str(out), "sequences": len(seqs), "total": tot, "elevenlabs": el_chars}, ensure_ascii=False))


if __name__ == "__main__":
    main()
