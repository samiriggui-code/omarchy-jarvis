"""Test de l'index de la mémoire (`brain/memoire_index.py`) : le vrai SQLite, le vrai serveur MCP lancé comme le cerveau.

    cd core && .venv/bin/python -m jarvis_core.tests memoire_index

Tout se passe dans un dossier temporaire ; aucun modèle, aucun réseau.
"""
from __future__ import annotations

import json
import os
import sqlite3
import subprocess
import sys
import tempfile
import time
from pathlib import Path

TMP = Path(tempfile.mkdtemp(prefix="jarvis-memoire-"))
os.environ["JARVIS_MEMOIRE_INDEX"] = str(TMP / "idx/index.sqlite3")

FAILS: list[str] = []


def check(label: str, ok: bool, detail: str = "") -> None:
    print(f"  {'OK ' if ok else 'ÉCHEC'} {label}" + (f" ({detail})" if detail and not ok else ""))
    if not ok:
        FAILS.append(label)


def faux_palais(racine: Path, fichier_existant: Path) -> Path:
    racine.mkdir()
    c = sqlite3.connect(racine / "chroma.sqlite3")
    c.executescript("""
      CREATE TABLE collections(id TEXT, name TEXT); CREATE TABLE segments(id TEXT, collection TEXT);
      CREATE TABLE embeddings(id INTEGER, segment_id TEXT); CREATE TABLE embedding_metadata(id INTEGER, key TEXT, string_value TEXT);
      INSERT INTO collections VALUES ('d','mempalace_drawers'),('k','mempalace_closets');
      INSERT INTO segments VALUES ('sd','d'),('sk','k');
      INSERT INTO embeddings VALUES (1,'sd'),(2,'sd'),(3,'sk');""")
    for i, doc, src in ((1, "Souvenir perdu du pylône", "/nulle/part.md"), (2, "Déjà dans un fichier", str(fichier_existant)), (3, "Résumé closet", "/nulle/part.md")):
        for k, v in (("chroma:document", doc), ("wing", "decisions"), ("room", "r"), ("source_file", src), ("filed_at", "2026-10-10T00:00")):
            c.execute("INSERT INTO embedding_metadata VALUES (?,?,?)", (i, k, v))
    c.commit()
    c.close()
    return racine


def principal() -> None:
    from jarvis_core.brain import memoire_index as M, palace

    d = TMP / "notes"
    d.mkdir()
    a, b = d / "docker.md", d / "ephemere.md"
    a.write_text("# Décision\n\nOn arrête les conteneurs quand le PC chauffe.\n\nAutre paragraphe sur le réseau.", encoding="utf-8")
    b.write_text("Une note qui va disparaître : zéphyr.", encoding="utf-8")
    (d / "image.bin").write_bytes(b"\x00zephyr")
    r = M.indexer(d, "notes")
    check("les fichiers texte seulement", r == {"lus": 2, "retires": 0}, str(r))
    check("relancer ne relit rien", M.indexer(d, "notes") == {"lus": 0, "retires": 0})
    trouve = lambda q, **k: [x["texte"] for x in M.chercher(q, **k)]
    check("sans accents dans la question", any("Décision" in t for t in trouve("decision")))
    check("les mots vides n'empêchent rien", any("conteneurs" in t for t in trouve("quand est-ce qu'on arrête les conteneurs ?")))
    check("une racine commune retrouve le mot (arrêter ↔ arrête)", any("conteneurs" in t for t in trouve("arrêter")))
    check("tous les mots passent avant un seul", trouve("conteneurs chauffe") and "chauffe" in trouve("conteneurs chauffe")[0])
    check("une aile filtre", not trouve("conteneurs", aile="plex"))
    time.sleep(0.02)
    a.write_text("Le serveur tourne sur un EliteDesk.", encoding="utf-8")
    os.utime(a, (time.time() + 5, time.time() + 5))
    b.unlink()
    check("modifié relu, disparu retiré", M.indexer(d, "notes") == {"lus": 1, "retires": 1})
    check("l'ancienne version n'existe plus", not trouve("conteneurs") and trouve("EliteDesk"))
    check("la note supprimée non plus", not trouve("zéphyr"))
    check("une question sans aucun mot ne casse rien", M.chercher("?? !!") == [])
    check("des guillemets dans la question ne cassent rien", isinstance(M.chercher('docker" OR "x'), list))

    M.ajouter("decisions", "faits", "Core · machine : NUC", cle="fait:Core:machine")
    M.ajouter("decisions", "faits", "Core · machine : EliteDesk", cle="fait:Core:machine")
    check("un fait remplace le précédent", len(trouve("Core machine", aile="decisions")) == 1 and "EliteDesk" in trouve("Core machine", aile="decisions")[0])
    from jarvis_core.brain import fil
    check("journal de session", fil._appel_mempalace(fil._DIARY, "Session de test") and M.journal(1)[0]["texte"] == "Session de test")

    pal = faux_palais(TMP / "palais", a)
    avant = (pal / "chroma.sqlite3").read_bytes()
    check("reprise : seulement ce qui n'existe plus ailleurs", M.migrer_palais(pal) == 1 and trouve("pylône"))
    check("… les closets non, le fichier existant non", not trouve("closet") and not trouve("Déjà dans un fichier"))
    check("… une seule fois, et l'ancien dossier intact", M.migrer_palais(pal) == 0 and (pal / "chroma.sqlite3").read_bytes() == avant)

    srv = palace.mcp_server()
    check("le serveur du cerveau ne garde que l'environnement utile", set(srv["env"]) <= {"HOME", "PATH", "JARVIS_MEMOIRE_INDEX"})
    p = subprocess.Popen([srv["command"], *srv["args"]], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True, env=srv["env"])
    def appel(i: int, methode: str, **params: object) -> dict:
        p.stdin.write(json.dumps({"jsonrpc": "2.0", "id": i, "method": methode, "params": params}) + "\n")
        p.stdin.flush()
        return json.loads(p.stdout.readline())
    t0 = time.monotonic()
    check("initialize", appel(1, "initialize", protocolVersion="2025-06-18")["result"]["serverInfo"]["name"] == "mempalace")
    p.stdin.write(json.dumps({"jsonrpc": "2.0", "method": "notifications/initialized"}) + "\n")
    check("le même nom d'outil (les consignes ne changent pas)", appel(2, "tools/list")["result"]["tools"][0]["name"] == "palace_query")
    def poser(i: int, **a: object) -> dict:
        return json.loads(appel(i, "tools/call", name="palace_query", arguments=a)["result"]["content"][0]["text"])
    check("texte libre", any(x["aile"] == "notes" for x in poser(3, query="EliteDesk")["resultats"]))
    check("l'ancienne forme FIND … IN … LIMIT", len(poser(4, query='FIND "machine" IN decisions/faits LIMIT 1')["resultats"]) == 1)
    check("STATUS", poser(5, query="STATUS")["morceaux"] >= 3)
    check("une forme disparue le dit", "erreur" in poser(6, query="KG Max"))
    check("un autre outil est refusé", "error" in appel(7, "tools/call", name="palace_exec", arguments={}))
    check("le serveur n'écrit rien : rapide et sans modèle", time.monotonic() - t0 < 3)
    p.stdin.close()
    p.wait(timeout=3)


if __name__ == "__main__":
    principal()
    print("échecs :", FAILS) if FAILS else print("OK")
    sys.exit(1 if FAILS else 0)
