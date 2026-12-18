"""Reconstruit le pack vocal (cache WAV) depuis l'historique ElevenLabs — sans repayer.

Les phrases des dialogues (core/dialogues/*.yaml) ont déjà été synthétisées un
jour : elles sont dans l'historique du compte ElevenLabs. On les retrouve mot
pour mot pour une voix donnée, on télécharge l'audio, on le convertit en WAV
sous le nom attendu (empreinte du générateur), puis rebuild_voice_manifest.py
écrit le manifeste.

    python scripts/restore_voice_cache_from_history.py --voice-name jarvis3
"""
from __future__ import annotations

import argparse
import importlib.util
import json
import os
import re
import subprocess
import sys
import urllib.request
from pathlib import Path

CORE = Path(__file__).resolve().parents[1]
API = "https://api.elevenlabs.io/v1"


def _gen():
    spec = importlib.util.spec_from_file_location("generate_voice_cache", CORE / "scripts/generate_voice_cache.py")
    g = importlib.util.module_from_spec(spec)
    sys.modules["generate_voice_cache"] = g
    spec.loader.exec_module(g)
    return g


def _get(path: str, key: str) -> bytes:
    return urllib.request.urlopen(urllib.request.Request(API + path, headers={"xi-api-key": key}), timeout=60).read()


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--voice-name", default="jarvis3", help="nom de la voix dans l'historique ElevenLabs")
    args = ap.parse_args()
    key = os.environ["ELEVENLABS_API_KEY"]

    items, last = [], None
    while True:
        d = json.loads(_get("/history?page_size=1000" + (f"&start_after_history_item_id={last}" if last else ""), key))
        items += d["history"]
        if not d.get("has_more"):
            break
        last = d["last_history_item_id"]
    norm = lambda t: re.sub(r"\s+", " ", t or "").strip()  # noqa: E731
    mine = [i for i in items if (i.get("voice_name") or "").strip() == args.voice_name.strip()]
    if not mine:
        print(f"aucun clip pour la voix « {args.voice_name} »")
        return 1
    by_text: dict[str, dict] = {}
    for i in sorted(mine, key=lambda i: i.get("date_unix", 0)):   # le plus récent gagne
        by_text[norm(i.get("text"))] = i
    voice_id = mine[0]["voice_id"]
    model_id = mine[-1].get("model_id") or "eleven_multilingual_v2"

    g = _gen()
    cfg_path = CORE / "data/voice/cache_config.yaml"
    cfg = g.load_yaml(cfg_path)
    el = cfg.setdefault("elevenlabs", {})
    el.update(voice_id=voice_id, voice_name=args.voice_name, model_id=model_id, output_format="wav")
    cfg.setdefault("user_roles", {"admin": "admin", "user": "user", "child": "child"})
    cfg.setdefault("role_titles", {"admin": "monsieur", "user": "madame", "child": "mademoiselle"})
    import yaml

    cfg_path.write_text("# Voix JARVIS — pack vocal reconstruit depuis l'historique ElevenLabs.\n"
                        + yaml.safe_dump(cfg, allow_unicode=True, sort_keys=False), encoding="utf-8")

    skey = g.settings_key(el.get("voice_settings") or {})
    clips = g.collect_clips(cfg.get("placeholders") or {}, g.load_pronunciation(),
                            user_roles=cfg["user_roles"], role_titles=cfg["role_titles"])
    clips += g.number_fragments(cfg, g.load_pronunciation())
    out = CORE / "data/voice/cache" / args.voice_name
    got = miss = 0
    for c in clips:
        item = by_text.get(norm(c.text))
        if not item:
            miss += 1
            continue
        wav = out / c.domain / f"{c.digest(voice_id, model_id, skey)}.wav"
        if not wav.exists():
            wav.parent.mkdir(parents=True, exist_ok=True)
            audio = _get(f"/history/{item['history_item_id']}/audio", key)
            fmt = str(item.get("output_format") or "")
            # Clips récents : PCM brut (pcm_24000) ; anciens : MP3. Tous convertis en WAV mono.
            src = (["-f", "s16le", "-ar", fmt.split("_")[1], "-ac", "1"] if fmt.startswith("pcm_") else [])
            subprocess.run(["ffmpeg", "-loglevel", "error", "-y", *src, "-i", "pipe:0", "-ac", "1", "-ar", "24000", str(wav)],
                           input=audio, check=True)
        got += 1
    print(f"{got} clips en place, {miss} sans équivalent dans l'historique")
    subprocess.run([sys.executable, str(CORE / "scripts/rebuild_voice_manifest.py"),
                    "--voice-id", voice_id, "--folder", args.voice_name], check=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
