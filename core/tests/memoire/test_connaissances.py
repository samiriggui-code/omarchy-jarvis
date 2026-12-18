"""Les bases de connaissances (17/11) : `memoire/connaissances/`, ses connexions (ollama, mistral) et sa rubrique des
Paramètres (`surfaces/reglages_connaissances.py`).

- découpage : fenêtres qui se chevauchent, coupées sur un blanc, chaque passage avec sa page ;
- un faux Ollama LOCAL (vrai serveur HTTP, vecteurs calculés par sac de mots) : ajouter → la file indexe → la
  recherche hybride rend le bon passage, avec sa citation (document, page) ; un même fichier n'entre qu'une fois ;
- secours : bge-m3 absent → embeddinggemma ; Ollama éteint et pas de clé Mistral → rangé quand même, cherchable par
  les mots, et la raison est notée ;
- un scan sans clé Mistral ni tesseract : refusé avec la raison ;
- l'outil : un enfant ne lit que école et famille, un invité rien ; l'ajout refusé à un enfant, accord du propriétaire ;
- les routes 8772 : lecture et écritures locales (jeton), dépôt d'un fichier ; refusées quand c'est relayé d'un appareil.
Aucun réseau extérieur, aucun service, dossiers temporaires seulement.
"""

from __future__ import annotations

import asyncio
import base64
import hashlib
import http.client
import json
import re
import sys
import threading
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from jarvis_core.agents import roles
from jarvis_core.memoire.connaissances import bases, decoupage, file, lecture, outils, recherche, vecteurs
from jarvis_core.memoire.connaissances.index import PRET, REFUSE, Index
from jarvis_core.socle.securite import owner_gate
from jarvis_core.surfaces import reglages_http as H
from jarvis_core.surfaces.uiproxy import UI_ORIGINS

DIM = 64


def faux_vecteur(texte: str) -> list[float]:
    v = [0.0] * DIM
    for mot in re.findall(r"\w+", texte.lower()):
        v[int(hashlib.md5(mot.encode()).hexdigest(), 16) % DIM] += 1.0
    return v


class FauxOllama(BaseHTTPRequestHandler):
    modeles: tuple[str, ...] = ("bge-m3:latest", "embeddinggemma:latest")
    appels: list[str] = []

    def log_message(self, *args: Any) -> None:
        pass

    def _json(self, d: Any) -> None:
        brut = json.dumps(d).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(brut)))
        self.end_headers()
        self.wfile.write(brut)

    def do_GET(self) -> None:
        self._json({"models": [{"name": m} for m in self.modeles]})

    def do_POST(self) -> None:
        d = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        type(self).appels.append(d["model"])
        if f"{d['model']}:latest" not in self.modeles:
            self.send_response(404)
            self.end_headers()
            return
        self._json({"model": d["model"], "embeddings": [faux_vecteur(t) for t in d["input"]]})


@pytest.fixture
def ollama(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[type[FauxOllama]]:
    class Faux(FauxOllama):
        modeles = FauxOllama.modeles
        appels: list[str] = []

    srv = ThreadingHTTPServer(("127.0.0.1", 0), Faux)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    monkeypatch.setenv("JARVIS_OLLAMA_URL", f"http://127.0.0.1:{srv.server_address[1]}")
    monkeypatch.setenv("JARVIS_CONNAISSANCES_DIR", str(tmp_path / "bases"))
    monkeypatch.setenv("HOME", str(tmp_path / "maison"))
    (tmp_path / "maison").mkdir()
    monkeypatch.setattr(lecture, "cle_mistral", lambda: "")
    monkeypatch.setattr(file, "PAUSE_S", 0.0)
    vecteurs.oublier()
    owner_gate.reset()
    yield Faux
    srv.shutdown()
    srv.server_close()
    vecteurs.oublier()


def fichier(nom: str, texte: str) -> Path:
    p = Path.home() / "docs" / nom
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(texte, encoding="utf-8")
    return p


def pdf(nom: str, pages: list[str]) -> Path:
    """Un vrai PDF minimal (une ligne de texte par page), lisible par pypdf."""
    objets = ["<< /Type /Catalog /Pages 2 0 R >>", ""]
    kids = []
    for texte in pages:
        flux = f"BT /F1 12 Tf 50 700 Td ({texte}) Tj ET".encode("latin-1")
        n = len(objets) + 1
        objets.append(
            f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents {n + 1} 0 R "
            f"/Resources << /Font << /F1 << /Type /Font /Subtype /Type1 /BaseFont /Helvetica >> >> >> >>"
        )
        objets.append(f"<< /Length {len(flux)} >>\nstream\n{flux.decode('latin-1')}\nendstream")
        kids.append(f"{n} 0 R")
    objets[1] = f"<< /Type /Pages /Kids [{' '.join(kids)}] /Count {len(pages)} >>"
    sortie, positions = b"%PDF-1.4\n", []
    for i, o in enumerate(objets, 1):
        positions.append(len(sortie))
        sortie += f"{i} 0 obj\n{o}\nendobj\n".encode("latin-1")
    xref = len(sortie)
    sortie += f"xref\n0 {len(objets) + 1}\n0000000000 65535 f \n".encode()
    sortie += "".join(f"{p:010d} 00000 n \n" for p in positions).encode()
    sortie += f"trailer\n<< /Size {len(objets) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode()
    p = Path.home() / "docs" / nom
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(sortie)
    return p


def ajouter_et_attendre(base: str, p: Path, **kw: Any) -> dict[str, Any]:
    doc, _ = bases.ajouter(base, p, **kw)
    assert file.attendre(10), "la file n'a pas fini"
    d = Index(base).document(doc["id"])
    assert d is not None
    return d


# ── découpage ────────────────────────────────────────────────────────────────────────────────────────────────────────
def test_decoupage_chevauche_sans_couper_les_mots() -> None:
    texte = " ".join(f"mot{i}" for i in range(400))
    morceaux = decoupage.decouper(texte, taille=200, chevauchement=40)
    assert len(morceaux) > 5
    assert all(len(m) <= 200 for m in morceaux)
    mots = set(texte.split())
    assert all(set(m.split()) <= mots for m in morceaux)  # aucun mot coupé en deux
    assert all(a.split()[-1] in b for a, b in zip(morceaux, morceaux[1:], strict=False))  # chevauchement
    pages = decoupage.morceaux([(1, "un " * 10), (2, "deux " * 10)], taille=50, chevauchement=10)
    assert {m.page for m in pages} == {1, 2}


# ── indexation, recherche, citations ─────────────────────────────────────────────────────────────────────────────────
def test_ajouter_indexer_chercher_avec_citation(ollama: type[FauxOllama]) -> None:
    fichier(
        "fractions.md", "Les fractions décimales au cours moyen.\n\nMultiplier un nombre décimal par 10, 100, 1000."
    )
    p = pdf("volcans.pdf", ["Introduction aux sciences de la Terre", "Les volcans et les seismes du globe"])
    d = ajouter_et_attendre("ecole", p, titre="Sciences", etiquettes=("CM2",))
    assert d["etat"] == PRET and d["pages"] == 2 and d["modele"] == "ollama:bge-m3", d
    ajouter_et_attendre("ecole", Path.home() / "docs/fractions.md")
    trouves = recherche.chercher("volcans seismes", ["ecole"], 3)
    assert trouves and trouves[0].titre == "Sciences" and trouves[0].page == 2
    texte = recherche.rendre(trouves)
    assert "[1] « Sciences » (base ecole, page 2)" in texte and "Sources :" in texte
    c = trouves[0].citation()
    assert c["document"] == d["id"] and c["page"] == 2 and "volcans" in str(c["passage"])
    # le même fichier n'entre qu'une fois : ses étiquettes s'ajoutent
    deja, nouveau = bases.ajouter("ecole", p, etiquettes=("6e",))
    assert not nouveau and deja["etiquettes"] == ["CM2", "6e"]
    assert Index("ecole").compter()["documents"] == 2


def test_secours_embeddinggemma_puis_mots_seulement(ollama: type[FauxOllama], monkeypatch: pytest.MonkeyPatch) -> None:
    ollama.modeles = ("embeddinggemma:latest",)
    d = ajouter_et_attendre("maison", fichier("notice.txt", "Notice du lave-linge : programme coton à 40 degrés."))
    assert d["modele"] == "ollama:embeddinggemma" and "bge-m3" not in ollama.appels
    # Ollama éteint, pas de clé Mistral : rangé quand même, cherchable par les mots, raison notée
    monkeypatch.setenv("JARVIS_OLLAMA_URL", "http://127.0.0.1:9")
    vecteurs.oublier()
    d2 = ajouter_et_attendre("maison", fichier("garantie.txt", "Garantie du réfrigérateur : deux ans."))
    assert d2["etat"] == PRET and d2["modele"] == "" and "mots seulement" in d2["erreur"]
    assert recherche.chercher("garantie refrigerateur", ["maison"], 3)[0].doc_id == d2["id"]
    assert recherche.chercher("lave-linge coton", ["maison"], 3)[0].doc_id == d["id"]  # sans vecteurs : les mots


def test_scan_sans_ocr_refuse(ollama: type[FauxOllama], monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(lecture.shutil, "which", lambda nom: None)
    p = Path.home() / "docs" / "photo.png"
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(b"\x89PNG\r\n\x1a\n")
    d = ajouter_et_attendre("famille", p)
    assert d["etat"] == REFUSE and "clé Mistral" in d["erreur"]


def test_chemins_interdits(ollama: type[FauxOllama]) -> None:
    cache = Path.home() / ".ssh" / "cle.txt"
    cache.parent.mkdir()
    cache.write_text("secret")
    for brut in (cache, "/etc/hostname", Path.home() / "absent.md"):
        with pytest.raises(bases.Invalide):
            bases.chemin_permis(brut)


# ── l'outil : les rôles et l'accord ──────────────────────────────────────────────────────────────────────────────────
def appeler(t: Any, a: dict[str, Any]) -> str:
    r = asyncio.run(t.handler(a))
    return str(r["content"][0]["text"])


def test_outil_filtre_les_bases_selon_le_role(ollama: type[FauxOllama], monkeypatch: pytest.MonkeyPatch) -> None:
    ajouter_et_attendre("maison", fichier("code.txt", "Le code du portail est dans le carnet."))
    ajouter_et_attendre("ecole", fichier("lecon.txt", "La leçon sur le portail des châteaux forts."))
    monkeypatch.setattr(outils, "_role", lambda: roles.ENFANT)
    assert set(bases.lisibles(roles.ENFANT)) == {"famille", "ecole"}
    assert "maison" not in appeler(outils.connaissances, {"action": "bases"})
    assert "pas ouverte" in appeler(
        outils.connaissances, {"action": "chercher", "question": "portail", "base": "maison"}
    )
    rendu = appeler(outils.connaissances, {"action": "chercher", "question": "portail"})
    assert "châteaux" in rendu and "carnet" not in rendu
    monkeypatch.setattr(outils, "_role", lambda: roles.INVITE)
    assert "aucune base" in appeler(outils.connaissances, {"action": "chercher", "question": "portail"})
    monkeypatch.setattr(outils, "_role", lambda: roles.IA)
    assert "aucune base" in appeler(outils.connaissances, {"action": "bases"})
    monkeypatch.setattr(outils, "_role", lambda: roles.PROPRIETAIRE)
    assert "carnet" in appeler(outils.connaissances, {"action": "chercher", "question": "code portail"})


def test_ajouter_par_l_outil_enfant_puis_accord(ollama: type[FauxOllama], monkeypatch: pytest.MonkeyPatch) -> None:
    p = fichier("contrat.txt", "Contrat d'assurance habitation.")
    monkeypatch.setattr(outils, "_child", lambda: True)
    assert "enfant" in appeler(outils.connaissances_ajouter, {"base": "maison", "chemin": str(p)})
    monkeypatch.setattr(outils, "_child", lambda: False)
    assert "RIEN N'EST FAIT" in appeler(outils.connaissances_ajouter, {"base": "maison", "chemin": str(p)})
    assert not Index("maison").chemin.exists() or not Index("maison").documents()
    monkeypatch.setattr(owner_gate, "authorized", lambda kind, fp, **kw: kind == "connaissances_ajouter")
    assert "ajouté" in appeler(outils.connaissances_ajouter, {"base": "maison", "chemin": str(p)})
    assert file.attendre(10) and Index("maison").documents()[0]["etat"] == PRET


# ── les routes des Paramètres (8772) ─────────────────────────────────────────────────────────────────────────────────
def appel(
    port: int, methode: str, chemin: str, corps: Any = None, entetes: dict[str, str] | None = None
) -> tuple[int, dict[str, Any]]:
    c = http.client.HTTPConnection("127.0.0.1", port, timeout=20)
    h = {"Host": f"127.0.0.1:{port}", "Origin": UI_ORIGINS[0], **(entetes or {})}
    brut = None
    if corps is not None:
        brut = json.dumps(corps).encode()
        h["Content-Type"] = "application/json"
    c.request(methode, chemin, body=brut, headers=h)
    r = c.getresponse()
    return r.status, json.loads(r.read() or b"{}")


@pytest.fixture
def serveur(ollama: type[FauxOllama]) -> Iterator[int]:
    srv = H.demarrer(0)
    yield srv.server_address[1]
    srv.shutdown()
    srv.server_close()


def test_routes_locales(serveur: int) -> None:
    jeton = {"X-Jarvis-Jeton": H.jeton()}
    p = fichier("recette.md", "Recette de la tarte aux pommes de grand-mère.")
    code, r = appel(serveur, "POST", "/connaissances/famille/ajouter", {"chemin": str(p)}, jeton)
    assert code == 200 and r["nouveau"], r
    contenu = base64.b64encode("Le règlement intérieur de l'école.".encode()).decode()
    code, r = appel(
        serveur, "POST", "/connaissances/ecole/ajouter", {"nom": "reglement.txt", "contenu": contenu}, jeton
    )
    assert code == 200 and r["nouveau"], r
    assert file.attendre(10)
    code, v = appel(serveur, "GET", "/connaissances")
    assert code == 200 and {b["nom"] for b in v["bases"]} >= {"famille", "ecole", "maison", "projets"}
    famille = next(b for b in v["bases"] if b["nom"] == "famille")
    assert famille["documents"] == 1 and famille["passages"] == 1 and "enfant" in famille["lecteurs"]
    code, r = appel(serveur, "GET", "/connaissances/chercher?q=tarte%20pommes")
    assert code == 200 and r["resultats"][0]["titre"] == "recette.md" and r["resultats"][0]["base"] == "famille"
    code, r = appel(serveur, "GET", "/connaissances/ecole/documents")
    assert code == 200 and r["documents"][0]["etat"] == PRET
    code, r = appel(serveur, "POST", "/connaissances/ecole/reindexer", {}, jeton)
    assert code == 200 and file.attendre(10)
    code, r = appel(serveur, "POST", "/connaissances/bases", {"nom": "sante", "lecteurs": ["adulte"]}, jeton)
    assert code == 200 and r["base"]["lecteurs"] == ["proprietaire", "adulte"]
    assert appel(serveur, "POST", "/connaissances/bases", {"nom": "sante"}, jeton)[0] == 400


def test_routes_refusees_relayees_ou_sans_jeton(serveur: int) -> None:
    p = fichier("x.md", "texte")
    tablette = {"X-Jarvis-Tablette": "1", "X-Jarvis-Jeton": H.jeton()}
    assert appel(serveur, "POST", "/connaissances/famille/ajouter", {"chemin": str(p)}, tablette)[0] == 403
    assert appel(serveur, "GET", "/connaissances", None, {"X-Jarvis-Tablette": "1"})[0] == 403
    assert appel(serveur, "GET", "/connaissances/chercher?q=texte", None, {"X-Jarvis-Tablette": "1"})[0] == 403
    assert appel(serveur, "POST", "/connaissances/famille/ajouter", {"chemin": str(p)})[0] == 403
    assert not Index("famille").chemin.exists()


# ── réglages, connexion Ollama, personas ─────────────────────────────────────────────────────────────────────────────
def test_ordre_des_secours_et_details_ollama(ollama: type[FauxOllama], monkeypatch: pytest.MonkeyPatch) -> None:
    from jarvis_core.connexions import ollama as connexion

    assert vecteurs.chaine() == ["ollama:bge-m3", "ollama:embeddinggemma", "mistral:mistral-embed"]
    monkeypatch.setenv("JARVIS_CONNAISSANCES_ORDRE", "principal-mistral-secours")
    assert vecteurs.chaine() == ["ollama:bge-m3", "mistral:mistral-embed", "ollama:embeddinggemma"]
    d = connexion.details()
    assert d["joignable"] and d["principal_present"] and any("bge-m3" in x for x in d["lignes"])
    ollama.modeles = ("embeddinggemma:latest",)
    assert not connexion.details()["principal_present"]
    monkeypatch.setenv("JARVIS_OLLAMA_URL", "http://127.0.0.1:9")
    assert connexion.details()["joignable"] is False


def test_persona_ne_cite_pas_l_outil_coupe(monkeypatch: pytest.MonkeyPatch) -> None:
    from jarvis_core.modules.famille.personas import personas as P

    prof = P.personas(tous=True)["prof"]
    assert "connaissances" in prof["outils"]
    monkeypatch.setenv("JARVIS_CONNAISSANCES", "0")
    assert "connaissances" not in P.bloc_persona(prof)
    monkeypatch.setenv("JARVIS_CONNAISSANCES", "1")
    assert "connaissances" in P.bloc_persona(prof)
