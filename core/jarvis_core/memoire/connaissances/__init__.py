"""Les bases de connaissances de Jarvis : vos documents, cherchés par le sens ET par les mots, avec leurs sources.

Porté du moteur d'Octop (`gsms-octop/src/octop/infra/knowledge/` : parse, chunk, embed, index, retrieve, rerank,
citations, ocr, jobs, tools), adapté sans dépendre d'Octop :

  lecture.py     PDF (page par page), DOCX, TXT/MD, HTML ; images et scans par OCR (Mistral si la clé est là, sinon
                 tesseract s'il est installé, sinon refusé avec la raison)                       ← parse.py, ocr.py
  decoupage.py   des passages de taille fixe qui se chevauchent, coupés sur un blanc, page gardée ← chunk.py
  vecteurs.py    bge-m3 → embeddinggemma (Ollama, local) → mistral-embed (si la clé existe)     ← embed.py
  index.py       une base SQLite par public (~/.local/share/jarvis/connaissances/<base>.sqlite3) : documents, passages,
                 leurs vecteurs (sqlite-vec s'il est là, sinon numpy) et un index plein texte FTS5 ← index.py
  recherche.py   hybride (vecteurs + mots, fusion RRF), reclassement simple, citations          ← retrieve.py, rerank.py,
                                                                                                   citations.py
  bases.py       les bases (famille, ecole, maison, projets, + celles qu'on crée), leurs lecteurs (rôles du foyer),
                 ajouter, réindexer
  file.py        la file d'indexation : un fil à part, un document à la fois (le Core n'attend jamais) ← jobs.py
  outils.py      les outils `connaissances` (lecture) et `connaissances_ajouter` (accord)      ← tools.py

Laissé d'Octop : le graphe de connaissances (graph*.py, extraction d'entités par un modèle de langage à chaque
document : coûteux, à reprendre plus tard), le reclassement par un service distant (/rerank), les blobs distants et
pgvector, les tableurs et diaporamas. Jamais GsKnora pour ces bases (réservé à l'entreprise).
"""
