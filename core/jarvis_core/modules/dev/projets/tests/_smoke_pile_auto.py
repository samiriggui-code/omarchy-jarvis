"""Test : la pile LÉGÈRE de n'importe quel projet, déduite de ses fichiers (brain/pile_auto.py, 3/11).

Des projets factices dans un dossier temporaire, passés par les vrais points d'entrée : `pile_dev.charger` (la fiche que
suit le lancement), `Fiche.commande_infra` (la commande docker compose), `pile_dev.ecrire` (la fiche rangée pour être
ajustée) et l'outil `atelier` (actions recenser et ecrire). Rien n'est lancé, aucun docker n'est appelé.

    cd core && .venv/bin/python -m jarvis_core.tests pile_auto
"""
from __future__ import annotations

import asyncio
import json
import sys
import tempfile
import time
import tomllib
from pathlib import Path

ECHECS: list[str] = []


def check(nom: str, ok: bool, detail: str = "") -> None:
    print(("  OK  " if ok else "  ÉCHEC  ") + nom + (f" — {detail}" if detail and not ok else ""))
    if not ok:
        ECHECS.append(nom)


# Un projet tout en Docker : appli construite, base, cache, supervision, sauvegarde, une initialisation de stockage
# sous profil, et une variante de production qui ne doit jamais être prise.
TOUT_DOCKER = """
services:
  api:
    build: .
    depends_on: [postgres, redis]
  web:
    build: ./web
    ports: ["${WEB_PORT:-3020}:3000"]
    depends_on: [api]
  worker:
    build: .
    depends_on: {api: {condition: service_started}, minio: {condition: service_healthy}}
  postgres: {image: "postgres:16-alpine"}
  redis: {image: "redis:7-alpine"}
  minio: {image: "minio/minio:latest"}
  minio-init: {image: "minio/mc", depends_on: [minio]}
  prometheus: {image: "prom/prometheus"}
  postgres-exporter: {image: "prometheuscommunity/postgres-exporter", depends_on: [postgres]}
  grafana: {image: "grafana/grafana", depends_on: [prometheus]}
  backup: {build: ./backup, depends_on: [postgres]}
  ollama: {image: "ollama/ollama", profiles: [ia, full]}
"""
PROD = "services:\n  api: !reset\n    image: x\n"

# Un projet dont l'API et le front tournent sur la machine : la pile de dev ne garde que leurs dépendances.
DEV_INFRA = """
services:
  postgres: {image: "paradedb/paradedb"}
  redis: {image: "redis:7"}
  docreader: {build: ./docreader}
  langfuse-db-init: {image: "paradedb/paradedb", profiles: [langfuse, full], depends_on: [postgres]}
  langfuse-web: {image: "langfuse/langfuse:3", profiles: [langfuse, full], depends_on: [langfuse-db-init]}
  neo4j: {image: "neo4j", profiles: [neo4j, full]}
"""
MAKEFILE = "build:\n\tgo build .\ndev-app:\n\tgo run ./cmd/server\ndev-frontend:\n\tcd frontend && npm run dev\ntest:\n\tgo test ./...\n"

# La base + une surcouche de dev qui n'est qu'un réglage (services sans image ni construction).
BASE = "services:\n  db: {image: postgis/postgis}\n  backend: {build: ., depends_on: [db]}\n  frontend: {build: ./front, ports: ['3000:3000']}\n"
SURCOUCHE = "services:\n  backend: {environment: {DEBUG: '1'}}\n"


def main() -> int:
    t0 = time.monotonic()
    tmp = Path(tempfile.mkdtemp(prefix="jarvis-pile-auto-"))
    projets = tmp / "Projects"
    for n in ("logistique", "qualif", "carto", "vide"):
        (projets / n).mkdir(parents=True)

    lo = projets / "logistique"
    (lo / "docker-compose.yml").write_text(TOUT_DOCKER)
    (lo / "docker-compose.prod.yml").write_text(PROD)
    (lo / ".env.example").write_text("X=1\n")
    (lo / "package.json").write_text(json.dumps({"scripts": {"test": "vitest run"}}))
    (lo / "pnpm-lock.yaml").write_text("")

    qu = projets / "qualif"
    (qu / "docker-compose.yml").write_text("services:\n  app: {build: ., depends_on: [postgres]}\n  postgres: {image: postgres}\n")
    (qu / "docker-compose.dev.yml").write_text(DEV_INFRA)
    (qu / "Makefile").write_text(MAKEFILE)
    (qu / "go.mod").write_text("module x\n\ngo 1.26.0\n")
    (qu / "frontend").mkdir()
    (qu / "frontend" / "package.json").write_text(json.dumps({"devDependencies": {"vite": "7"}}))
    (qu / "frontend" / "vite.config.ts").write_text("export default { server: { port: 5199 } }\n")

    ca = projets / "carto"
    (ca / "docker-compose.yml").write_text(BASE)
    (ca / "docker-compose.dev.yml").write_text(SURCOUCHE)
    (ca / "deploy").mkdir()
    (ca / "deploy" / "docker-compose.yml").write_text("services: {proxy: {image: traefik}}\n")

    (projets / "vide" / "README.md").write_text("rien\n")

    from jarvis_core.modules.dev.projets import atelier_tools as A
    from jarvis_core.brain import pile_auto, pile_dev

    pile_dev.FICHES = tmp / "fiches"
    A.PROJECTS = projets
    A._child = lambda: False

    print("1. Les fichiers compose")
    check("la variante de production est écartée", pile_auto.fichiers_compose(lo) == ["docker-compose.yml"])
    check("une variante dev qui se suffit est prise seule", pile_auto.fichiers_compose(qu) == ["docker-compose.dev.yml"])
    check("une surcouche de dev passe par-dessus la base", pile_auto.fichiers_compose(ca) == ["docker-compose.yml", "docker-compose.dev.yml"])
    check("deploy/ n'est jamais pris", "deploy" not in " ".join(pile_auto.fichiers_compose(ca)))
    check("les balises de compose (!reset) ne font pas tomber la lecture",
          pile_auto._lire_yaml(lo / "docker-compose.prod.yml").get("services", {}).get("api") == {"image": "x"})
    check("sans fichier compose : pas d'analyse", pile_auto.analyser(projets / "vide").vide)

    print("2. Un projet tout en Docker")
    f = pile_dev.charger(lo, confiance=True)
    check("fiche déduite", f is not None and f.source == "déduite")
    up = f.commande_infra("up")
    legere = up[up.index("-d") + 1:]
    check("la pile légère garde l'appli et ce qu'elle attend",
          set(legere) == {"api", "web", "worker", "postgres", "redis", "minio", "minio-init"}, str(legere))
    check("supervision et sauvegarde sont écartées", not {"prometheus", "grafana", "postgres-exporter", "backup"} & set(legere))
    check("un service sous profil n'y est pas", "ollama" not in legere and "--profile" not in up)
    check("minio, attendu par le worker, reste malgré tout", "minio" in legere)
    check("les écartés deviennent des extras nommés",
          set(f.noms_extras) >= {"supervision", "sauvegarde", "ia"}, str(f.noms_extras))
    sup = f.commande_infra("up", ["supervision"])
    check("« avec la supervision » ajoute ses services", {"prometheus", "grafana", "postgres-exporter"} <= set(sup))
    ia = f.commande_infra("up", ["ia"])
    check("un extra sous profil réveille son profil le plus étroit", ia[ia.index("--profile") + 1] == "ia" and "full" not in ia)
    stop = f.commande_infra("stop", complete=True)
    check("l'arrêt complet vise toute la pile (profils compris)", stop[-1] == "stop" and "ia" in stop and "api" not in stop)
    check("le front du conteneur web est repéré (port par défaut de la variable)", f.url == "http://localhost:3020", f.url)
    check("le .env est requis (il y a un .env.example)", f.manquants(lo) == [".env"])
    check("les tests du package.json, avec son gestionnaire", f.tests == [(".", "pnpm test")], str(f.tests))
    check("aucun service sur la machine", f.services == [])

    print("3. Une appli qui tourne sur la machine")
    g = pile_dev.charger(qu, confiance=True)
    up = g.commande_infra("up")
    check("seules ses dépendances partent en Docker", up[up.index("-d") + 1:] == ["postgres", "redis", "docreader"], str(up))
    check("API et front par les cibles du Makefile", [s.commande.split(" -- ")[-1] for s in g.services] == ["make dev-app", "make dev-frontend"])
    check("Go passe par la version du go.mod quand mise est là",
          not pile_auto.shutil.which("mise") or g.services[0].commande.startswith("mise exec go@1.26 -- "))
    check("le port du front vient de la config Vite", g.services[1].url == "http://localhost:5199", g.services[1].url)
    lf = g.commande_infra("up", ["langfuse"])
    check("« avec langfuse » : ses services et leur ordre d'attente", {"langfuse-web", "langfuse-db-init"} <= set(lf) and "langfuse" in lf)

    print("4. La surcouche et l'ordre des fiches")
    h = pile_dev.charger(ca, confiance=True)
    check("les deux fichiers sont passés", h.commande_infra("up")[:6] == ["docker", "compose", "-f", "docker-compose.yml", "-f", "docker-compose.dev.yml"])
    check("un projet étranger n'a jamais de fiche déduite", pile_dev.charger(ca, confiance=False) is None)
    check("sans pile compose : l'ancienne détection garde la main", pile_dev.charger(projets / "vide", confiance=True) is None)

    print("5. La fiche rangée pour être ajustée")
    chemin = pile_dev.ecrire(f)
    relue = pile_dev.charger(lo, confiance=True)
    check("elle fait foi désormais", relue.source == "fiche" and str(chemin).startswith(str(pile_dev.FICHES)))
    check("même commande après l'aller-retour TOML",
          all(relue.commande_infra(v, x, c) == f.commande_infra(v, x, c)
              for v, x, c in (("up", None, False), ("up", ["supervision", "ia"], False), ("stop", None, True))))
    check("même adresse du front et mêmes tests", relue.url == f.url and relue.tests == f.tests)
    try:
        pile_dev.ecrire(f)
        check("une fiche existante n'est jamais écrasée", False)
    except FileExistsError:
        check("une fiche existante n'est jamais écrasée", True)
    for nom, toml in (("service compose invalide", '[infra]\ncompose = "docker-compose.yml"\nservices = ["a;rm -rf /"]\n'),
                      ("surcouche hors du projet", '[infra]\ncompose = "docker-compose.yml"\nsuperposer = ["../x.yml"]\n'),
                      ("adresse invalide", '[infra]\ncompose = "docker-compose.yml"\nurl = "javascript:x"\n')):
        try:
            pile_dev.lire(tomllib.loads(toml), lo, "fiche")
            check(f"refusé : {nom}", False, "accepté")
        except pile_dev.FicheInvalide:
            check(f"refusé : {nom}", True)

    print("6. L'outil atelier")
    import jarvis_core.socle.moteur._claude as cl

    cl.trusted_repo = lambda _p: True
    montre: list[dict] = []
    from jarvis_core.socle.util import ui_hook

    ui_hook.show = lambda *a, **k: montre.append(k) or True
    res = asyncio.run(A.atelier.handler({"action": "recenser"}))
    txt = res["content"][0]["text"]
    lignes = json.loads(txt[txt.index("["):])
    par = {l["projet"]: l for l in lignes}
    check("une ligne par projet", set(par) == {"logistique", "qualif", "carto", "vide"}, str(list(par)))
    check("la fiche écrite est reconnue", par["logistique"]["source"] == "fiche")
    check("le gain de la pile légère est chiffré", par["qualif"]["conteneurs"] == {"legere": 3, "total": 6}, str(par["qualif"]))
    check("ce qui est écarté est dit", "profils optionnels" in par["qualif"].get("ecartes", []))
    check("ce qui tourne sur la machine est dit", par["qualif"]["sur_la_machine"] == ["API", "Front"])
    check("la scène montre barres, anneau et tableau", montre and {p["type"] for p in montre[0]["panels"]} >= {"chart", "table"})
    res = asyncio.run(A.atelier.handler({"action": "ecrire", "projet": "qualif"}))
    check("ecrire range la fiche déduite", (pile_dev.FICHES / "qualif.toml").is_file() and not res.get("is_error"))
    res = asyncio.run(A.atelier.handler({"action": "ecrire", "projet": "vide"}))
    check("ecrire sans pile compose est refusé avec la raison", bool(res.get("is_error")))
    A._child = lambda: True
    res = asyncio.run(A.atelier.handler({"action": "ecrire", "projet": "carto"}))
    check("un enfant ne range rien", bool(res.get("is_error")) and not (pile_dev.FICHES / "carto.toml").exists())
    res = asyncio.run(A.atelier.handler({"action": "recenser"}))
    check("mais il peut regarder le recensement", not res.get("is_error"))

    duree = time.monotonic() - t0
    check("moins de 5 s", duree < 5, f"{duree:.1f} s")
    print("\nTout est bon." if not ECHECS else f"\n{len(ECHECS)} échec(s) : {', '.join(ECHECS)}")
    return 1 if ECHECS else 0


if __name__ == "__main__":
    sys.exit(main())
