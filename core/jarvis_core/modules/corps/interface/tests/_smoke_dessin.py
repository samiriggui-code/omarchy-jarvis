"""Le service dessin (21/12) : sujet × mode, droits avant le dessin, candidats acceptés par Archify, ordres de la page.

Les candidats sont validés par le vrai programme d'Archify (local, sans réseau), en parallèle, dans un dossier jetable :
`finalize` (qui contrôle aussi la mise en page) pour le flux de données, `validate` pour les autres. Sans Archify installé, cette partie est sautée.

    cd core && .venv/bin/python -m jarvis_core.tests dessin
"""
from __future__ import annotations

import asyncio
import concurrent.futures as cf
import json
import os
import subprocess
import tempfile
import time
from pathlib import Path

from jarvis_core.agents import roles
from jarvis_core.brain import missions as M
from jarvis_core.modules.corps.interface import dessin as D
from jarvis_core.modules.corps.interface import illustrations
from jarvis_core.modules.corps.interface.dessin import fournisseurs as F
from jarvis_core.modules.corps.interface.dessin import traducteurs as T
from jarvis_core.modules.corps.interface.dessin.donnees import Attribut, Donnees, Evenement, Lien, Noeud

FAILS: list[str] = []
PROPRIO = D.Demandeur(roles.PROPRIETAIRE)


def check(label: str, ok: bool, detail: str = "") -> None:
    print(("  OK  " if ok else "  ÉCHEC ") + label + (f" ({detail})" if detail and not ok else ""))
    if not ok:
        FAILS.append(label)


# ── des données de chaque forme, sans dépendre de la machine ──────────────────────────────────────────────────────
def _exemples() -> dict[str, Donnees]:
    t0 = time.time() - 86400
    arbre = Donnees("Arbre", "essai", noeuds=[Noeud("racine", "Racine", fort=True), Noeud("a", "A", parent="racine"),
                                                Noeud("b.c d", "B avec un identifiant à nettoyer", parent="racine")])
    erd = Donnees("Schéma", noeuds=[
        Noeud("noeud", "noeud", attributs=[Attribut("id", "text", "pk")]),
        Noeud("lien", "lien", attributs=[Attribut("de", "text", "pk,fk", "noeud.id"), Attribut("relation", "text")])],
        liens=[Lien("lien", "noeud", "de", plusieurs=True)])
    chrono = Donnees("Chronologie", voies=[("x", "X"), ("y", "Y")],
                     evenements=[Evenement(f"e{i}", t0 + i * 3600, f"évènement {i}", voie="xy"[i % 2]) for i in range(5)])
    cycle = Donnees("Cycle", chemin=["a", "b", "c"], noeuds=[Noeud("a", "A", genre="start"), Noeud("b", "B", genre="active"),
                                                              Noeud("c", "C", genre="success"), Noeud("d", "D", genre="failure")],
                    liens=[Lien("a", "b", "va"), Lien("b", "c", "fini"), Lien("b", "d", "erreur")])
    # plus de LIGNES_FLUX nœuds dans une colonne, et deux sources reliées aux deux mêmes cibles (le cas réel des missions
    # rendues à l'écran et en mémoire) : les deux pièges d'Archify
    cibles = [Noeud(f"c{i}", f"Cible numéro {i} au nom long", etape=1) for i in range(T.LIGNES_FLUX + 3)]
    flux = Donnees("Flux", etapes=["Source", "Cible"], noeuds=[Noeud("m1", "Mission 1", etape=0), Noeud("m2", "Mission 2", etape=0)]
                   + cibles, liens=[Lien(f"m{k}", c.id, "rend") for k in (1, 2) for c in cibles[:2]]
                   + [Lien("m1", c.id, "rend") for c in cibles[2:]])
    seq = Donnees("Séquence", noeuds=[Noeud("a", "A"), Noeud("b", "B"), Noeud("c", "C")],
                  liens=[Lien("a", "b", "demande"), Lien("b", "c", "confie"), Lien("c", "a", "rend")])
    return {"tree": arbre, "erd": erd, "timeline": chrono, "lifecycle": cycle, "dataflow": flux, "sequence": seq}


# un tout petit atlas hors code : deux domaines, trois entités, deux liens, trois faits, une contradiction
ATLAS_ESSAI = {
    "titre": "Essai",
    "domaines": [{"id": "gens", "label": "Personnes"}, {"id": "projets", "label": "Projets"}],
    "entites": [{"id": "gens/a", "domaine": "gens", "label": "A", "texte": "une personne", "faits": [{"nom": "habite_ici", "preuves": 3}]},
                {"id": "projets/p", "domaine": "projets", "label": "P", "faits": [{"nom": "commence", "preuves": 1},
                                                                                 {"nom": "fini", "preuves": 2}]},
                {"id": "projets/q", "domaine": "projets", "label": "Q"}],
    "liens": [{"de": "gens/a", "vers": "projets/p", "label": "travaille sur"}, {"de": "gens/a", "vers": "projets/q", "label": "suit"}],
    "contradictions": [{"entite": "projets/p", "message": "commencé et fini à la même date", "gravite": "warning"}],
}


def _valider(mode: str, candidat: dict) -> tuple[bool, str]:
    """`archify validate` : le schéma de chaque mode (le flux de données, lui, passe par le rendu complet plus bas)."""
    with tempfile.TemporaryDirectory(prefix="jarvis-smoke-dessin-") as tmp:
        f = Path(tmp) / "c.json"
        f.write_text(json.dumps(candidat, ensure_ascii=False), encoding="utf-8")
        p = subprocess.run([D._node(), str(D.ARCHIFY), "validate", T.TRADUCTEURS[mode][0], str(f), "--json"], cwd=tmp,
                           capture_output=True, text=True, timeout=60, env={**os.environ, **D._ENV})
        return p.returncode == 0, D._diagnostics(p.stdout) or p.stdout[-300:] or p.stderr[-300:]


def main() -> int:
    print("— sujets et modes")
    sujets = {s["sujet"]: s for s in D.liste()}
    check("les 7 sujets d'avant sont toujours là", set(illustrations.SUJETS) == set(D.FOURNISSEURS) and
          {"jarvis", "agents", "automatisations", "memoire", "plans", "claude", "code"} <= set(sujets))
    check("le mode par défaut garde le nom d'avant (illustration-<sujet>)",
          all(s["nom"] == f"illustration-{k}" == s["modes"][0]["nom"] for k, s in sujets.items()))
    check("chaque mode déclaré a son traducteur (ou c'est l'atlas)",
          all(m in T.TRADUCTEURS or m == "atlas" for f in D.FOURNISSEURS.values() for m in f.modes))
    check("chacun des six modes est rempli par au moins un sujet",
          set(T.TRADUCTEURS) <= {m for f in D.FOURNISSEURS.values() for m in f.modes})
    for sujet, mode in (("jarvis", "timeline"), ("inconnu", ""), ("plans", "nimporte")):
        try:
            D.dessiner(sujet, mode, PROPRIO)
            check(f"« {sujet} {mode} » est refusé", False)
        except ValueError:
            check(f"« {sujet} {mode} » est refusé", True)

    print("— les droits passent avant le dessin")
    lus: list[str] = []
    vrai = D.FOURNISSEURS["plans"]
    D.FOURNISSEURS["plans"] = F.Fournisseur(vrai.quoi, vrai.modes, lambda m, q: lus.append(q.role) or Donnees("x"))
    try:
        for role in (roles.ADULTE, roles.ENFANT, roles.INVITE, roles.IA):
            try:
                D.dessiner("plans", "", D.Demandeur(role))
                check(f"{role} : refusé", False)
            except PermissionError:
                check(f"{role} : refusé", True)
        check("…sans que le fournisseur ait rien lu", lus == [], str(lus))
    finally:
        D.FOURNISSEURS["plans"] = vrai

    with tempfile.TemporaryDirectory(prefix="jarvis-smoke-missions-") as tmp:
        ancien = os.environ.get("JARVIS_MISSIONS_DIR")
        os.environ["JARVIS_MISSIONS_DIR"] = tmp
        try:
            expert = next(iter(next(iter(M.RESERVES.values()))))
            m = M.Mission(id="essai-privee", titre="Lire les mails secrets", consigne="CONSIGNE-SECRETE", expert=expert,
                          etat=M.TERMINEE, resultat="RESULTAT-SECRET", notifie=["écran"], fin=time.time())
            M.sauver(m)
            check("la mission d'essai est bien privée", M.privee(m))
            tout = json.dumps([T.TRADUCTEURS[mode][2](F.automatisations(mode, PROPRIO)) for mode in
                               ("sequence", "timeline", "dataflow", "lifecycle")], ensure_ascii=False)
            check("une mission privée ne laisse ni titre, ni consigne, ni résultat dans une page",
                  not any(x in tout for x in ("CONSIGNE-SECRETE", "RESULTAT-SECRET", "mails secrets")))
            check("…mais elle compte (son état est là)", "Mission privée" in tout)
        finally:
            if ancien is None:
                os.environ.pop("JARVIS_MISSIONS_DIR", None)
            else:
                os.environ["JARVIS_MISSIONS_DIR"] = ancien

    print("— les traducteurs")
    ex = _exemples()
    cands = {mode: T.TRADUCTEURS[mode][2](d) for mode, d in ex.items()}
    flux = cands["dataflow"]
    par_colonne: dict[int, int] = {}
    for n in flux["nodes"]:
        par_colonne[n["stage"]] = par_colonne.get(n["stage"], 0) + 1
    check(f"flux : au plus {T.LIGNES_FLUX} lignes par colonne, le reste réuni et nommé",
          max(par_colonne.values()) <= T.LIGNES_FLUX and any(n["label"].startswith("+ ") and "detail" in n for n in flux["nodes"]))
    check("flux : les étiquettes de flux frères s'écartent", len({f.get("labelDy") for f in flux["flows"]}) > 1)
    check("cycle de vie : la version de schéma exigée", cands["lifecycle"]["schema_version"] == T.VERSIONS["lifecycle"])
    check("séquence : le premier message assez bas", cands["sequence"]["messages"][0]["y"] == T.Y_PREMIER)
    check("schéma : une clé composée pk + fk", cands["erd"]["entities"][1]["attributes"][0]["key"] == ["pk", "fk"])

    if not D.ARCHIFY.is_file():
        print("  (Archify absent : validation et rendu sautés)")
        return 1 if FAILS else 0
    print("— la version d'Archify est figée")
    check(f"la version installée est celle essayée ({D.VERSION_ARCHIFY})", D.version_installee() == D.VERSION_ARCHIFY,
          D.version_installee())
    vraie = D.VERSION_ARCHIFY
    D.VERSION_ARCHIFY = "0.0.0-autre"
    try:
        D.dessiner("plans", "", PROPRIO)
        check("une autre version d'Archify est refusée, avant tout dessin", False)
    except RuntimeError as exc:
        check("une autre version d'Archify est refusée, avant tout dessin", "figé" in str(exc), str(exc))
    finally:
        D.VERSION_ARCHIFY = vraie
    print("— Archify accepte chaque mode, et rend une page")
    with tempfile.TemporaryDirectory(prefix="jarvis-smoke-pages-") as tmp:
        ancien_dossier, vrai = D.DIAGRAMS, D.FOURNISSEURS["automatisations"]
        D.DIAGRAMS = Path(tmp)
        D.FOURNISSEURS["automatisations"] = F.Fournisseur(vrai.quoi, vrai.modes, lambda m, q: ex[m])
        try:
            with cf.ThreadPoolExecutor(len(cands) + 1) as pool:
                verdicts = {mode: pool.submit(_valider, mode, c) for mode, c in cands.items() if mode != "dataflow"}
                garde = pool.submit(D.atlas, ATLAS_ESSAI, Path(tmp) / "atlas")
                # le flux de données par le vrai chemin : dessiner() → traducteur → `archify finalize`, qui contrôle
                # aussi la mise en page (chevauchements d'étiquettes, lignes par colonne)
                rendu = pool.submit(D.dessiner, "automatisations", "dataflow", PROPRIO)
                for mode, v in verdicts.items():
                    ok, msg = v.result()
                    check(f"{mode} : candidat valide", ok, msg)
                try:
                    r, erreur = rendu.result(), ""
                except RuntimeError as exc:
                    r, erreur = {"nom": ""}, str(exc)
            try:
                a, erreur_atlas = garde.result(), ""
            except RuntimeError as exc:
                a, erreur_atlas = {}, str(exc)
            html = (Path(tmp) / "atlas" / "atlas.html")
            check("atlas hors code (format interne d'Archify) : fichiers valides, page construite",
                  a.get("erreurs") == [] and (a.get("domaines"), a.get("entites"), a.get("liens"), a.get("faits"), a.get("constats"))
                  == (2, 3, 2, 3, 1) and html.is_file() and "bauify-atlas-script" in html.read_text("utf-8"),
                  erreur_atlas or json.dumps(a, ensure_ascii=False)[:300])
            page = Path(tmp) / f"{r['nom']}.html"
            check("dataflow : rendu par dessiner(), mise en page acceptée, sous son nom de mode",
                  r["nom"] == "illustration-automatisations-dataflow" and page.is_file() and page.stat().st_size > 1000,
                  erreur or json.dumps(r, ensure_ascii=False))
        finally:
            D.DIAGRAMS, D.FOURNISSEURS["automatisations"] = ancien_dossier, vrai

    print("— les ordres de la vue graphe et de la voix")
    from jarvis_core.modules.corps.interface import diagram_tools
    from jarvis_core.modules.memoire.graphe import graphe_tools
    from jarvis_core.socle.util import ui_hook

    appels: list[tuple] = []
    vrai_dessiner, vrai_role, vrai_show = D.dessiner, roles.role_courant, ui_hook.show
    D.dessiner = lambda s, m="", q=None: appels.append((s, m, q.role if q else "")) or {
        "nom": D.nom(s, m), "titre": s, "noeuds": 1, "secondes": 0, "sujet": s, "mode": m or D.modes(s)[0]}
    ui_hook.show = lambda kind, **d: True
    try:
        roles.role_courant = lambda: roles.PROPRIETAIRE
        r = asyncio.run(graphe_tools.commande("illustrer automatisations timeline"))
        check("« graphe:illustrer <sujet> <mode> » dessine ce mode", appels[-1][:2] == ("automatisations", "timeline")
              and r[0][1]["nom"] == "illustration-automatisations-timeline", str(appels[-1:]))
        asyncio.run(graphe_tools.commande("illustrer jarvis"))
        check("« graphe:illustrer <sujet> » : le mode par défaut, comme avant", appels[-1][:2] == ("jarvis", ""))
        asyncio.run(diagram_tools.diagram.handler({"action": "illustrer", "sujet": "memoire", "mode": "erd"}))
        check("l'outil diagram passe le mode", appels[-1] == ("memoire", "erd", roles.PROPRIETAIRE), str(appels[-1:]))
        n = len(appels)
        roles.role_courant = lambda: roles.ENFANT
        r1 = asyncio.run(graphe_tools.commande("illustrer plans timeline"))
        r2 = asyncio.run(diagram_tools.diagram.handler({"action": "illustrer", "sujet": "plans", "mode": "timeline"}))
        check("un enfant est refusé par la page et par la voix, sans dessin", len(appels) == n
              and r1[0][1].get("refus") and r2.get("is_error"))
    finally:
        D.dessiner, roles.role_courant, ui_hook.show = vrai_dessiner, vrai_role, vrai_show

    print(f"\n{'ÉCHECS : ' + ', '.join(FAILS) if FAILS else 'tout est bon'}")
    return 1 if FAILS else 0


if __name__ == "__main__":
    raise SystemExit(main())
