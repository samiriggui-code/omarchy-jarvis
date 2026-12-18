"""La voix Pipecat (étape 9, décision E7) : la boucle vocale dans un processus à part, reliée au cerveau de jarvis-core.

    service jarvis-voix-pipecat (son propre environnement Python, avec Pipecat)
        micro → porte (raccourci, orbe) → Scribe temps réel → fin de tour (Silero + Smart Turn v3)
              → [qui parle ? SpeechBrain ECAPA, si activé] → prise locale ──────────────┐
        enceintes ← voix ElevenLabs en flux ← la réponse, phrase par phrase ←────────┐  │
                                                                                      │  ▼
    jarvis-core (boucle/pipecat/prise.py) : chaîne des canaux, origine VOIX → le cerveau du bureau

    protocole.py   la prise (chemin, une ligne JSON par paquet) et le verdict du locuteur, sans dépendance
    prise.py       côté jarvis-core : le serveur de la prise et le tour du cerveau en texte (sans voix du Core)
    chaine.py      côté voix : la chaîne Pipecat (porte, oreille, niveaux, mesures, cerveau distant)
    locuteur.py    côté voix : le son de l'énoncé et l'identification du locuteur (voice/speaker_id.py, ECAPA)
    service.py     côté voix : le service (micro, Scribe, ElevenLabs, commandes parler / dormir / etat)
    banc.py        outil de développement : latence et coupure mesurées sur des fichiers audio, services simulés

Seuls chaine.py, service.py et banc.py importent Pipecat ; ce paquet reste léger à l'import pour jarvis-core.
Choisi par le réglage `voix.moteur` (JARVIS_VOIX=pipecat) ; la boucle classique reste le défaut.
"""
