"""Artefacts Jarvis — pages HTML autonomes générées par Claude, stockées, servies
dans une iframe en bac à sable, avec des capacités runtime contrôlées.

  store.py         dossiers, meta.json, versions
  db.py            SQLite par artefact (jarvis.db.*)
  capabilities.py  catalogue des capacités, contrôle, journal d'audit
  bridge.py        appel {cap, method, args} → contrôle → handler
  shell.py         page shell, injection du SDK (sdk.js), en-têtes CSP
  server.py        serveur HTTP local (127.0.0.1:8769)
  llm.py           un appel Claude sans outils (Agent SDK, compte Max)
  generate.py      jarvis artifact new / edit
  data_sources.py  ichivol, github, 304notmodified (lecture seule)
  cli.py           python -m jarvis_core.artifacts new|edit|list|open|serve
"""
