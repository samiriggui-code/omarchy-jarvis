"""IchiVol : portefeuilles, positions ouvertes et derniers trades, lus sur le VPS.

Lecture seule, par SSH (clé de Jarvis) → moteur IchiVol à l'intérieur de son
conteneur (API interne, rien d'exposé). L'interface en fait une scène
« Marchés » : comptes, positions empilées une à une, trades clôturés.
"""
from __future__ import annotations

import asyncio
import json
from typing import Any

from claude_agent_sdk import tool

from jarvis_core.socle.util._proc import _text

# Exécuté DANS le conteneur du moteur : appels GET sur son API interne, sortie compacte.
_REMOTE = r'''
import os, json, urllib.request as u
P = os.environ.get("ENGINE_API_PREFIX", "/api/engine")
def g(p): return json.loads(u.urlopen("http://127.0.0.1:8000" + P + p, timeout=20).read())
def market(s):
    s = s.upper()
    if s.endswith("USDT"): return "Crypto"
    if s in ("EURUSD", "GBPUSD", "USDJPY"): return "Forex"
    if s in ("XAUUSD", "XAGUSD"): return "Métaux"
    if s in ("SPX", "NDX", "DJI"): return "Indices"
    if s in ("WTI", "BRENT"): return "Énergie"
    return "Autre"
out = []
for p in g("/paper/portfolios")["portfolios"]:
    if not p.get("is_active"): continue
    o = g("/paper/portfolios/%s/overview" % p["code"])
    pos = o.get("positions") or []
    opn = [x for x in pos if x.get("status") == "OPEN"]
    cls = sorted([x for x in pos if x.get("status") == "CLOSED"], key=lambda x: x.get("exit_time") or "", reverse=True)
    wins = [x for x in cls if (x.get("realized_pnl") or 0) > 0]
    curve = o.get("equity_curve") or []
    step = max(1, len(curve) // 60)
    pr = o.get("progress") or {}
    out.append({
        "code": p["code"], "label": p.get("label"), "depuis": (p.get("started_at") or "")[:10],
        "compte": {k: round(v, 2) if isinstance(v, float) else v for k, v in (o.get("account") or {}).items()
                   if k in ("initial_cash", "cash", "invested", "equity", "unrealized_pnl", "realized_pnl", "total_pnl", "day_change", "open_positions")},
        "ouvertes": [{"symbole": x["symbol"], "marche": market(x["symbol"]), "sens": x.get("direction"), "tf": x.get("timeframe"),
                      "entree": x.get("entry_price"), "cours": x.get("current_price"), "stop": x.get("stop_price"), "objectif": x.get("take_profit_price"),
                      "montant": round(x.get("notional") or 0, 2), "pnl": round(x.get("unrealized_pnl") or 0, 2),
                      "pnl_pct": round((x.get("unrealized_pct") or 0) * 100, 2), "depuis": (x.get("entry_time") or "")[:16]} for x in opn],
        "clotures": [{"symbole": x["symbol"], "marche": market(x["symbol"]), "sens": x.get("direction"), "raison": x.get("exit_reason"),
                      "pnl": round(x.get("realized_pnl") or 0, 2), "pnl_pct": round((x.get("pnl_pct") or 0) * 100, 2),
                      "le": (x.get("exit_time") or "")[:16]} for x in cls[:10]],
        "stats": {"trades_clotures": len(cls), "gagnants": len(wins), "taux_reussite": round(100 * len(wins) / len(cls)) if cls else None,
                  "drawdown_max_pct": pr.get("max_drawdown_pct"), "verdict": pr.get("verdict_label")},
        "courbe": [round(c["equity"], 2) for c in curve[::step]],
    })
print(json.dumps(out))
'''


async def _read() -> list[dict[str, Any]]:
    from jarvis_core.modules.dev.projets.dev_tools import _ssh_base

    base = _ssh_base()
    if base is None:
        raise RuntimeError("VPS non configuré")
    proc = await asyncio.create_subprocess_exec(
        *base, "docker exec -i ichivol-engine python -",
        stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE,
    )
    out, err = await asyncio.wait_for(proc.communicate(_REMOTE.encode()), 60)
    if proc.returncode:
        raise RuntimeError(err.decode(errors="replace")[-300:] or f"code {proc.returncode}")
    return json.loads(out)


@tool(
    "ichivol",
    __import__("jarvis_core.socle.config.foyer", fromlist=["fill"]).fill(
    "IchiVol, l'application de trading développée par %OWNER%. IchiVol est déployée sur le VPS de production en phase de test : elle trade avec des portefeuilles virtuels pour mesurer, en conditions réelles de marché, ce que valent ses stratégies (le nuage d'Ichimoku et d'autres concepts), avant d'envisager quoi que ce soit avec de l'argent réel. Ses portefeuilles sont donc VIRTUELS — dis-le "
    "toujours, personne ne doit croire qu'il s'agit d'argent réel. Sur le VPS : portefeuilles (capital, P&L réalisé et "
    "latent, variation du jour), positions OUVERTES par marché (crypto, forex, métaux, indices, "
    "énergie) et derniers trades clôturés, avec la scène « Marchés » dans l'interface. Lecture "
    "seule. Pour « mon portefeuille », « mes positions », « mes trades », et AVANT un déploiement d'IchiVol."),
    {"type": "object", "properties": {}, "additionalProperties": False},
)
async def ichivol(a: dict[str, Any]) -> dict[str, Any]:
    from jarvis_core.socle.util import ui_hook

    try:
        data = await _read()
    except Exception as exc:  # noqa: BLE001
        return _text(f"IchiVol illisible : {exc}", error=True)
    ui_hook.show("market", portefeuilles=data)
    brief = [{**p, "courbe": None, "clotures": p["clotures"][:5]} for p in data]
    return _text(json.dumps(brief, ensure_ascii=False)[:7000])


TRADING_TOOLS = [ichivol]

__all__ = ["TRADING_TOOLS"]
