"""Le crédit API : le coût d'un tour, conseiller compris, et le playground (sans réseau).

    cd core && .venv/bin/python -m jarvis_core._smoke_credit_api
"""
from __future__ import annotations

import os
import sys
import tempfile
import time

from jarvis_core import usage
from jarvis_core.desktop.playground import corps_requete
from jarvis_core.usage import cout_tour

echecs = 0


def check(nom: str, ok: bool, detail: str = "") -> None:
    global echecs
    print(f"  {'OK' if ok else 'ÉCHEC'}  {nom}" + (f" — {detail}" if not ok else ""))
    echecs += 0 if ok else 1


simple = cout_tour("claude-opus-5-5", {"input_tokens": 1000, "output_tokens": 100, "cache_read_input_tokens": 10_000,
                                       "cache_creation_input_tokens": 1000})
check("entrée, sortie, cache lu, cache écrit à 5 min", abs(simple - (0.004 + 0.002 + 0.002 + 0.005)) < 1e-9, str(simple))
une_h = cout_tour("claude-opus-5-5", {"cache_creation": {"ephemeral_1h_input_tokens": 1000, "ephemeral_5m_input_tokens": 0},
                                      "cache_creation_input_tokens": 1000})
check("cache écrit à 1 h : 2 × l'entrée", abs(une_h - 0.008) < 1e-9, str(une_h))
avec = cout_tour("claude-sonnet-5-5", {"input_tokens": 1, "output_tokens": 1, "iterations": [
    {"type": "message", "input_tokens": 1000, "output_tokens": 0},
    {"type": "advisor_message", "model": "claude-opus-5-5", "input_tokens": 1000, "output_tokens": 0}]})
check("le conseiller est compté, à son tarif", abs(avec - (0.002 + 0.004)) < 1e-9, str(avec))

check("modèle inconnu refusé", corps_requete({"modele": "x", "message": "a"}) == "modèle inconnu")
check("message vide refusé", corps_requete({"modele": "claude-opus-5-5", "message": " "}) == "message vide")
pret = corps_requete({"modele": "claude-sonnet-5-5", "message": "a", "cache": True, "conseiller": "claude-opus-5-5"})
assert not isinstance(pret, str)
check("cache automatique demandé", pret[0]["cache_control"] == {"type": "ephemeral"})
check("conseiller : outil et en-tête bêta", pret[0]["tools"][0]["type"] == "advisor_20260301" and "anthropic-beta" in pret[1])
check("la clé n'est pas dans le corps ni les en-têtes préparés", "x-api-key" not in pret[1])


with tempfile.TemporaryDirectory() as d:
    usage._USAGE_LOG, usage._CREDIT_ETAT = f"{d}/u.jsonl", f"{d}/e.json"
    os.environ["JARVIS_API_CREDIT_USD"], os.environ["JARVIS_USD_EUR"] = "100", "0.9"
    usage._noter_api_direct("claude-opus-5-5", 0, 0, 10.0)
    usage._credit_cache = (0.0, None)
    avant = usage.credit_api()
    check("100 $ de crédit, 10 $ dépensés", avant["depense"] == 10 and avant["restant"] == 90 and avant["pct"] == 10, str(avant))
    apres = usage.remettre_credit_api()
    check("remise à zéro : le compteur repart de zéro", apres["depense"] == 0 and apres["appels"] == 0, str(apres))
    check("remise à zéro : le restant ne remonte pas", apres["restant"] == 90 and apres["total"] == 10, str(apres))
    time.sleep(0.01)
    usage._noter_api_direct("claude-opus-5-5", 0, 0, 1.0)
    usage._credit_cache = (0.0, None)
    fin = usage.credit_api()
    check("la suite se compte", fin["depense"] == 1 and fin["restant"] == 89 and fin["taux"] == 0.9, str(fin))

print("\ntout est vert" if not echecs else f"\n{echecs} échec(s)")
sys.exit(1 if echecs else 0)
