"""Brief des projets et VPS lu sans mot de passe (brain/projets_tools.py), sans réseau ni SSH.

    cd core && .venv/bin/python -m jarvis_core._smoke_projets
"""
from __future__ import annotations

import time

FAILS: list[str] = []


def check(label: str, ok: bool, detail: str = "") -> None:
    print(("  OK  " if ok else "  ÉCHEC ") + label + (f" ({detail})" if detail and not ok else ""))
    if not ok:
        FAILS.append(label)


def passages_origines(p) -> None:
    """Journal de Traefik : User-Agent et Referer (JSON avec ou sans en-têtes, format common)."""
    import json

    lib = p.passages_lib()
    cat = lib["categorie_ua"]
    for ua, attendu in (("Claude-User (claude-code/2.1; +https://support.anthropic.com/)", ("agent IA", "Claude (Anthropic)")),
                        ("Mozilla/5.0 AppleWebKit/537.36 (KHTML, like Gecko; compatible; ClaudeBot/1.0)", ("agent IA", "Claude (Anthropic)")),
                        ("Mozilla/5.0 (compatible; ChatGPT-User/1.0; +https://openai.com/bot)", ("agent IA", "ChatGPT (OpenAI)")),
                        ("mcp-remote/0.1.29", ("agent IA", "client MCP")),
                        ("Mozilla/5.0 (compatible; Googlebot/2.1)", ("robot", "Googlebot")),
                        ("Mozilla/5.0 zgrab/0.x", ("robot", "zgrab")),
                        ("curl/8.5.0", ("outil / script", "curl")), ("python-httpx/0.27.0", ("outil / script", "httpx")),
                        ("Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 Chrome/141.0 Safari/537.36", ("navigateur", "Chrome")),
                        ("Mozilla/5.0 (Windows NT 10.0) Chrome/141.0 Safari/537.36 Edg/141.0", ("navigateur", "Edge")),
                        ("Mozilla/5.0 (X11; rv:131.0) Gecko/20100101 Firefox/131.0", ("navigateur", "Firefox")),
                        ("", ("vide", "—")), (None, ("non journalisé", "—"))):
        check(f"User-Agent classé : {str(ua)[:40]!r}", cat(ua) == attendu, str(cat(ua)))
    ref = lib["hote_referer"]
    check("Referer : hôte seul, jamais le chemin ni la requête",
          ref("https://www.google.com/search?q=x&token=SECRET", "304notfound.com") == "www.google.com")
    check("Referer interne", ref("https://304notfound.com/docs", "304notfound.com") == "(interne)")
    check("Referer absent", ref("-", "304notfound.com") == "(direct)" and ref(None, "h") is None)

    h, t = "304notfound.com", "2026-10-18T10:00:00.123456789Z"
    ancienne = json.dumps({"RequestHost": h, "StartUTC": t, "RequestMethod": "POST", "RequestPath": "/mcp",
                           "ClientHost": "203.0.113.7", "DownstreamStatus": 200})
    nouvelle = json.dumps({"RequestHost": h, "StartUTC": "2026-10-19T08:00:00Z", "RequestMethod": "POST",
                           "RequestPath": "/mcp?k=1", "ClientHost": "198.51.100.2", "DownstreamStatus": 200,
                           "request_User-Agent": "Claude-User/1.0", "request_Referer": "https://claude.ai/chat/abc"})
    autre_site = json.dumps({"RequestHost": "ichivol.example.com", "StartUTC": t, "request_User-Agent": "curl/8"})
    clf = ('192.0.2.9 - - [19/Oct/2026:09:00:00 +0000] "GET /llms.txt HTTP/2.0" 200 512 "https://www.perplexity.ai/" '
           '"Mozilla/5.0 (compatible; PerplexityBot/1.0)" 77 "nm304-api@file" "http://127.0.0.1:8304" 3ms')
    clf_autre = ('192.0.2.9 - - [19/Oct/2026:09:00:00 +0000] "GET / HTTP/2.0" 200 512 "-" "curl/8" 78 '
                 '"ichivol-web@docker" "http://x" 3ms')
    a = lib["agreger"]([ancienne, nouvelle, autre_site, clf, clf_autre, "pas une ligne", "{cassé"], h, "nm304", 0)
    check("lignes de 304 seulement (JSON et common)", a["total"] == 3, str(a["total"]))
    check("ancienne ligne tolérée, comptée sans en-têtes", a["sans_entetes"] == 1 and a["categories"].get("non journalisé") == 1,
          str(a["categories"]))
    check("agents IA comptés", a["categories"].get("agent IA") == 2, str(a["categories"]))
    check("Referers par hôte", dict(a["referers"]) == {"claude.ai": 1, "www.perplexity.ai": 1}, str(a["referers"]))
    check("par jour et par type", a["par_jour_categories"] == {"18/10": {"non journalisé": 1}, "19/10": {"agent IA": 2}},
          str(a["par_jour_categories"]))
    check("chemin sans requête", ["POST /mcp", 2] in [list(x) for x in a["chemins"]], str(a["chemins"]))

    f = p.fenetres_origines(a)
    check("fenêtres d'origine : tableau et courbe par jour", [w["type"] for w in f] == ["table", "chart"], str(f))
    check("tableau : agents puis sites d'origine", any(r[0] == "← claude.ai" for r in f[0]["rows"]), str(f[0]["rows"]))
    vieux = p.fenetres_origines({"total": 5, "sans_entetes": 5})
    check("en-têtes pas encore journalisés : dit simplement", "pas encore" in vieux[0]["text"])
    check("aucun passage : aucune fenêtre", p.fenetres_origines({"total": 0}) == [])


def main() -> int:
    from jarvis_core.modules.dev.projets import projets_tools as p

    # vps_lire : liste fermée, noms validés, aucune commande qui écrit.
    for action in ("etat", "erreurs", "projets", "disque"):
        cmd = p.commande_lecture(action)
        check(f"lecture « {action} » sans écriture",
              not any(w in cmd for w in ("restart", " rm ", "kill", "docker stop", "docker exec", "> /", "tee ")))
    for mauvais in ("x; rm -rf /", "$(id)", "a b", "../etc"):
        try:
            p.commande_lecture("conteneur", mauvais)
            check(f"nom refusé : {mauvais!r}", False)
        except ValueError:
            check(f"nom refusé : {mauvais!r}", True)
    try:
        p.commande_lecture("restart", "ichivol-engine")
        check("action hors liste refusée", False)
    except ValueError:
        check("action hors liste refusée", True)
    check("bornes heures et lignes", "--since 168h --tail 300" in p.commande_lecture("conteneur", "web", 9999, 9999))

    # Journal : secrets masqués, sections lues.
    sortie = ("##C ichivol-engine\nrunning|2026-10-18T00:00:00Z|0|\n##N ichivol-engine\n3\n##T ichivol-engine\n"
              "2026-10-17T21:19:51\n##E ichivol-engine\n     43 ERROR api_key=sk-abcdef123456 refusée par 10.1.2.3\n"
              "##K ichivol-engine\n      2 HTTP 401 Unauthorized token=abc\n")
    s = p.lire_sante(sortie)
    check("santé lue", s and s[0]["erreurs_24h"] == 3 and s[0]["etat"].startswith("running"), str(s))
    check("secret masqué", "sk-abcdef" not in str(s) and "token=abc" not in str(s), str(s))
    check("IP masquée dans le journal", "10.1.2.3" not in str(s) and "10.1.2.x" in str(s), str(s))
    check("causes regroupées et dernière erreur", s[0]["dernieres_erreurs"][0].startswith("43× ")
          and s[0]["derniere_erreur"] == "2026-10-17 21:19", str(s))

    # 304 : répétitions par agent, argent, spécialités, impressions ; textes réservés à l'écran.
    now = time.time()
    req = lambda q, c, o, cost=0.0: {"ts": now - 60, "question": q, "client": c, "outcome": o, "cost_eur": cost,
                                     "domain": "tech"}
    donnees = {
        "stats": {"requests": 6, "distinct_questions": 3, "repeat_rate": 0.5, "cache_hit_rate": 0.5,
                  "outcomes": {"hit": 2, "miss": 2, "unanswered": 2}, "channels": {"mcp": 4, "http": 2},
                  "clients": [{"client": "mcp:claude", "requests": 4}, {"client": "curl/8", "requests": 2}],
                  "estimated_cost_eur": 0.02, "estimated_revenue_eur": 0.02, "estimated_margin_eur": 0.0,
                  "economics": {"estimated_avoided_cost_eur": 0.01, "unanswered_cost_eur": 0.005},
                  "top_repeated_questions": [{"question": "Prix du SMIC 2026 ?", "requests": 3}],
                  "feedback": {"count": 2, "useful_rate": 0.5}},
        "domains": [{"domain": "tech", "label": "Tech", "specialty": False, "requests": 6, "unanswered": 2,
                     "cache_hit_rate": 0.2, "feedback": 0, "useful": 0}],
        "requests": [req("Prix du SMIC 2026 ?", "mcp:claude", "miss", 0.01), req("prix du smic 2026", "mcp:claude", "hit"),
                     req("Prix du SMIC 2026 ?", "mcp:claude", "hit"), req("autre", "curl/8", "unanswered", 0.005)],
        "feedback": [{"ts": now - 30, "useful": False, "issue": "outdated", "comment": "réponse périmée de 2025",
                      "client": "mcp:claude", "question": "Prix du SMIC 2026 ?"}],
    }
    b = p.analyse_304(donnees, 7, now)
    claude = next(a for a in b["agents"] if a["agent"] == "mcp:claude")
    check("répétitions du même agent", claude["questions_repetees"] == 1 and claude["requetes_en_trop"] == 2, str(claude))
    check("argent : coût et recette", b["argent"]["cout_recherches_eur"] == 0.02 and b["argent"]["aurait_rapporte_eur"] == 0.02)
    check("spécialité à créer", "créer une spécialité" in b["specialites"][0]["conseil"], str(b["specialites"]))
    check("impressions comptées", b["impressions"]["problemes"] == {"outdated": 1})
    sans_ecran = str({k: v for k, v in b.items() if k != "ecran"})
    check("questions et commentaires hors du cerveau", "SMIC" not in sans_ecran and "périmée" not in sans_ecran, sans_ecran[:200])
    f = p.fenetres_304(b, {"total": 10, "visiteurs": 2, "chemins": [["POST /mcp", 8]], "ips": [["1.2.3.x", 7]],
                           "statuts": {"2xx": 9}}, s, {"branche": "main", "ci": "CI : success"})
    check("fenêtres 304 valides", all(w["type"] in ("stats", "table", "list", "text") for w in f) and len(f) == 8, str(len(f)))
    check("adresse IP tronquée", p._ip("203.0.113.42") == "203.0.113.x")

    passages_origines(p)

    # IchiVol : le moteur trade-t-il ?
    pf = [{"code": "A", "label": "Ichimoku", "compte": {"equity": 10100.0}, "stats": {"taux_reussite": 60},
           "ouvertes": [{"depuis": time.strftime("%Y-%m-%dT%H:%M", time.gmtime(now - 3600))}], "clotures": []}]
    i = p.analyse_ichivol(pf, s, now)
    check("IchiVol trade ces 24 h", i["trade_ces_24h"] and i["moteur_en_marche"], str(i))
    check("IchiVol : argent virtuel annoncé", "VIRTUEL" in i["argent"])
    check("fenêtres IchiVol (dont Ève)", len(p.fenetres_ichivol(i, s, {})) == 3)
    e = p._fenetre_eve({"autonomie": False, "decisions_24h": 4, "actions_24h": {"SKIP": 3, "LONG": 1}})
    check("Ève sans autonomie : ne trade pas", "NON" in str(e), str(e))
    check("Autark illisible signalé", "illisible" in str(p.fenetres_autark(None, "connexion refusée", {})))

    print("\nTout est bon." if not FAILS else f"\nÉCHECS : {', '.join(FAILS)}")
    return 1 if FAILS else 0


if __name__ == "__main__":
    raise SystemExit(main())
