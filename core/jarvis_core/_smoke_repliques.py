"""Phrases d'attente selon la situation (12/10) : type de demande, outil lancé, « je vérifie » seulement si c'est vrai,
« Cela demande un peu plus de temps » seulement si la tâche l'est vraiment, jamais deux fois la même phrase de suite.

    cd core && .venv/bin/python -m jarvis_core._smoke_repliques
"""
from __future__ import annotations

from jarvis_core.boucle import attente as R
from jarvis_core.voice.cache import VoiceCache

FAILS: list[str] = []


def check(label: str, ok: bool, detail: str = "") -> None:
    print(("  OK  " if ok else "  ÉCHEC ") + label + (f" ({detail})" if detail and not ok else ""))
    if not ok:
        FAILS.append(label)


def main() -> int:
    cas = {
        "Écris-moi un prompt pour Claude Code sur le lecteur YouTube": "redaction",
        "Rédige un mail à Léa pour samedi": "redaction",
        "Lance Farscape saison 1 épisode 2 sur la télé du salon": "media",
        "Mets TF1 sur la box": "media",
        "Éteins la lumière du salon": "maison",
        "Relance le projet GlobalITSS": "projet",
        "Est-ce que le serveur Plex répond ?": "etat",
        "Cherche le prix d'un Mac mini": "recherche",
        "Qu'est-ce qu'il y a ce soir à la télé ?": "media",
        "Raconte-moi une blague": "question",
    }
    for demande, attendu in cas.items():
        s = R.situation(demande)
        check(f"« {demande[:45]} » → {attendu}", s == attendu, s)
    sit = R.situation("Écris-moi un prompt pour Claude Code")
    ev = R.evenement_debut(sit)
    check("un prompt ne déclenche JAMAIS « je vérifie » au début", ev not in R.REGARD and R.regard_permis("att_etat", sit, []) is False)
    check("…sauf si un outil qui cherche vraiment a été lancé", R.regard_permis("att_recherche", sit, ["WebSearch"]))
    check("une recherche dit « recherche en cours »", R.evenement_debut(R.situation("Cherche les horaires du musée")) == "att_recherche")
    check("outil : téléchargement / compilation / tests / déploiement nommés",
          (R.evenement_outil("dev_run", {"command": "git clone https://…"}), R.evenement_outil("dev_run", {"command": "npm run build"}),
           R.evenement_outil("dev_run", {"command": "pytest -q"}), R.evenement_outil("mcp__desktop__deploy_app"))
          == ("att_telechargement", "att_compilation", "att_tests", "att_deploiement"))
    check("la télé du salon annonce son délai, la chambre non", R.evenement_outil("plex_play", {"room": "salon"}) == "att_media_box"
          and R.evenement_outil("plex_play", {"room": "chambre"}) == "att_media")
    check("« long » : pas à 12 s pour une simple recherche", R.vraiment_long(12.0, 0) is False)
    check("« long » : oui après 25 s, ou dès qu'un outil lent tourne", R.vraiment_long(26.0, 0) and R.vraiment_long(12.0, 1))
    check("outils lents reconnus (télé, chaîne, chantier)", R.est_lent("plex_play") and R.est_lent("freebox", {"action": "chaine"})
          and not R.est_lent("freebox", {"action": "programme"}) and R.est_lent("mcp__desktop__orchestrateur_lancer"))

    c = VoiceCache()
    manquants = [e for e in set(R.DEBUT.values()) | {"att_long", "att_media_box", "att_telechargement", "att_compilation", "att_tests",
                                                     "att_relance", "att_deploiement", "att_agent"} if e not in c.by_event]
    check("toutes les phrases de la banque « attente » sont enregistrées", not manquants, str(manquants))
    vus = []
    for _ in range(12):
        e = c.select("att_long", user_role="admin", eviter=vus[-3:])
        vus.append(e["text"])
    check("jamais deux fois de suite la même phrase", all(a != b for a, b in zip(vus, vus[1:])), str(vus[:5]))
    check("« monsieur » pour le propriétaire", any("monsieur" in t for t in vus) and not any("mademoiselle" in t for t in vus))
    print("tout est vert" if not FAILS else f"{len(FAILS)} échec(s)")
    return 1 if FAILS else 0


if __name__ == "__main__":
    raise SystemExit(main())
