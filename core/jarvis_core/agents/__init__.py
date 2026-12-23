"""Jarvis et ses experts (chantier « Jarvis structuré », étape 8A) : un dossier par expert, des personnalités, des équipes.

    agents/experts/<id>/      agent.toml (nom, description, outils, MCP, modèle, voix, personnalité), SOUL.md, skills/
    agents/personnalites/     les 16 profils MBTI (<CODE>.toml) ; un expert en cite un, son texte rejoint sa consigne
    agents/equipes/<id>.toml  des experts (ou des personnages, l'équipe Éducation) réunis sous Jarvis (coordinateur)
    chargeur.py               lit et valide le tout (un outil inconnu ou critique refuse l'expert)
    delegation.py             les sous-agents du Claude Agent SDK (`AgentDefinition`), derrière JARVIS_EXPERTS (coupé)
    roles.py                  les rôles du foyer (propriétaire, adulte, enfant, invité), regroupés depuis l'existant

Jarvis reste le chef : il délègue par l'outil `Agent` du SDK. Un expert n'a jamais plus de droits que Jarvis : ses
outils sont un sous-ensemble de ceux de Jarvis, et chaque appel passe par la même garde (`socle/securite/garde.py`).
"""
