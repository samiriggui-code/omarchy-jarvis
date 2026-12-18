"""Smoke test — fin de l'atelier fiable (étape 3) : groupe de processus, porte « premier octet », coût, limite d'usage.

Un FAUX `claude` (script shell placé en tête du PATH, dans un dossier temporaire) joue chaque scénario : aucun vrai
Claude Code, aucun réseau, aucune note Obsidian écrite, journal de coût détourné.

    python -m jarvis_core._smoke_studio_guard
"""
from __future__ import annotations

import asyncio
import json
import os
import sys
import tempfile
import time
from pathlib import Path

TMP = Path(tempfile.mkdtemp(prefix="smoke-studio-"))
os.environ["JARVIS_PROJECTS_ROOT"] = str(TMP / "Projects")
os.environ["PATH"] = f"{TMP / 'bin'}:{os.environ['PATH']}"
# Ce test garde Claude Code : jamais la relève Grok/Mistral (choisie en « auto » d'après l'état réel de la machine).
os.environ["JARVIS_STUDIO_CODEUR"] = "claude"
(TMP / "bin").mkdir(parents=True)
(TMP / "Projects" / "demo").mkdir(parents=True)

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from jarvis_core.socle.moteur import agent_sdk  # noqa: E402
from jarvis_core.modules.dev.sessions import studio_tools as st  # noqa: E402

from jarvis_core.modules.dev.sessions import studio_codeur  # noqa: E402

st._remember = lambda *a, **k: None                      # aucune note Obsidian écrite
studio_codeur.releve_disponible = lambda: False           # aucune relève Grok/Mistral : ni réseau ni crédit
agent_sdk.USAGE_LOG = TMP / "claude-usage.jsonl"          # journal de coût détourné


def fake_claude(body: str) -> None:
    f = TMP / "bin" / "claude"
    f.write_text("#!/usr/bin/env bash\n" + body + "\n")
    f.chmod(0o755)


def alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    try:                                                  # un zombie compte comme mort
        return Path(f"/proc/{pid}/stat").read_text().split(")")[1].split()[0] != "Z"
    except OSError:
        return False


def ok(msg: str) -> None:
    print(f"  ✓ {msg}")


async def run_job() -> st.Chantier:
    ch = st.Chantier("demo", "task", "Modifications")
    await st._claude_job_run("demo", "fais quelque chose", ch, opening=False)
    return ch


async def main() -> None:
    # 1. Claude Code muet : arrêté à la porte « premier octet ».
    st._FIRST_OUTPUT_S = 1.0
    fake_claude("sleep 60")
    t0 = time.monotonic()
    ch = await run_job()
    assert getattr(ch, "_silent", False), "la porte n'a pas joué"
    assert time.monotonic() - t0 < 6, "arrêt trop tardif"
    assert any("aucune réponse" in l for l in ch.log), ch.log
    ok("muet : arrêté à la porte (1 s ici), message clair dans le journal du chantier")

    # 2. Le délai maximal tue AUSSI les enfants (npm install, serveur de test…) : plus aucun processus du groupe.
    st._FIRST_OUTPUT_S = 30.0
    st._TIMEOUT = 1.5
    pidfile = TMP / "child.pid"
    fake_claude(f'echo \'{{"type":"system","subtype":"init","model":"fake"}}\'\nsleep 300 &\necho $! > {pidfile}\nsleep 300')
    ch = await run_job()
    child = int(pidfile.read_text())
    for _ in range(30):
        if not alive(child):
            break
        await asyncio.sleep(0.1)
    assert not alive(child), "l'enfant de Claude Code a survécu à l'arrêt"
    assert getattr(ch, "_expired", False)
    ok("délai dépassé : Claude Code ET son enfant sont morts (groupe de processus)")

    # 2 bis. Fin normale : un enfant resté en arrière-plan est emporté aussi.
    st._TIMEOUT = 3600.0
    fake_claude(f'echo \'{{"type":"result","result":"fini"}}\'\n(sleep 300 & echo $! > {pidfile}) ; sleep 0.3')
    await run_job()
    straggler = int(pidfile.read_text())
    for _ in range(30):
        if not alive(straggler):
            break
        await asyncio.sleep(0.1)
    assert not alive(straggler), "un enfant orphelin est resté après la fin du travail"
    ok("fin normale : un processus resté en arrière-plan est emporté")

    # 3. Le coût du travail est journalisé (source = studio).
    (TMP / "claude-usage.jsonl").unlink(missing_ok=True)
    fake_claude('echo \'{"type":"system","subtype":"init","model":"claude-fake"}\'\n'
                'echo \'{"type":"result","result":"terminé","total_cost_usd":0.0123,"duration_ms":1500,"num_turns":3,'
                '"usage":{"input_tokens":10,"output_tokens":20,"cache_read_input_tokens":5}}\'')
    await run_job()
    lines = [json.loads(l) for l in (TMP / "claude-usage.jsonl").read_text().splitlines()]
    assert len(lines) == 1, lines
    row = lines[0]
    assert row["source"] == "studio" and row["projet"] == "demo" and row["modele"] == "claude-fake", row
    assert row["cout_usd"] == 0.0123 and row["duree_ms"] == 1500 and row["tours"] == 3 and row["sortie"] == 20, row
    assert set(row) >= {"t", "entree", "cache_cree", "cache_lu"}, "même format que le journal du cerveau"
    ok("coût : une ligne `source: studio` dans claude-usage.jsonl, même format que le cerveau")

    # 4. Limite d'usage : annonce, aucune relance pendant 20 min.
    fake_claude('echo "Claude AI usage limit reached|1760000000"\nexit 1')
    assert st._limited_until == 0.0
    ch = await run_job()
    assert st._limited_until > time.time() + 1000, "la pause n'est pas posée"
    assert any("limite d'usage" in l for l in ch.log), ch.log
    handler = getattr(st.studio, "handler", None)
    if handler is not None:
        res = await handler({"action": "task", "name": "demo", "text": "encore"})
        assert res.get("is_error") and "limite d'usage" in json.dumps(res, ensure_ascii=False), res
        ok("limite d'usage : pause posée, une nouvelle tâche est refusée avec l'heure de reprise")
    else:
        ok("limite d'usage : pause posée (handler non exposé : refus non testé)")
    st._limited_until = 0.0

    # 5. JARVIS_STUDIO_FIRST_OUTPUT_S=0 : pas de porte (comportement d'avant).
    st._FIRST_OUTPUT_S = 0.0
    fake_claude('sleep 2\necho \'{"type":"result","result":"ok"}\'')
    ch = await run_job()
    assert not getattr(ch, "_silent", False)
    ok("porte à 0 : désactivée")

    print("tout est vert")


if __name__ == "__main__":
    asyncio.run(main())
