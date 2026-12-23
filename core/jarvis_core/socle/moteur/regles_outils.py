"""Les règles de voix découpées par outil (13/10, chargement par étages §5.6, étage 3).

Les règles de voix (`agent_sdk._VOICE_RULES`, ~8 700 tokens) partaient à chaque tour, alors que la plupart décrivent un
outil précis, aujourd'hui différé derrière ToolSearch. Ici, le texte d'origine n'est PAS réécrit : il est coupé en
morceaux, chacun reconnu par son début exact (DECOUPAGE). Un morceau marqué `None` reste dans la consigne de chaque
tour (humour, règle d'or, façon de répondre, sécurité, tournage, décisions…). Un morceau marqué d'outils part dans la
description de ces outils : il n'est lu que quand le modèle les charge. Une carte courte (REPERES) dit dans la
consigne quel outil aller chercher pour quel sujet.

Recoller tous les morceaux redonne le texte d'origine à l'octet près (test `_smoke_regles_outils`) : rien n'est perdu.
JARVIS_TOOL_SEARCH=0 remet les règles d'origine en entier dans la consigne et les descriptions d'origine.
"""
from __future__ import annotations

# (début exact du morceau, outils qui le reçoivent ; None = reste dans la consigne de chaque tour), dans l'ordre du texte.
DECOUPAGE: list[tuple[str, list[str] | None]] = [
    ("HUMOUR (tous tes personnages", None),
    ("Tu parles à voix haute via une synthèse vocale", None),
    ("- « Comment va la maison »", ["home_overview"]),
    ("- La maison (TV, Apple TV, Freebox", ["house_devices", "plex_play"]),
    ("- Le bureau n'a pas de boutons de fenêtre", None),
    ("- « Prépare / rédige-moi un prompt pour Claude Code »", ["claude_prompt"]),
    ("- La météo : TOUJOURS l'outil weather", None),
    ("- Le bureau à la voix :", ["document", "spreadsheet"]),
    ("- Mails et agenda :", ["gmail", "agenda"]),
    ("- Démarches et formulaires en ligne", ["browser"]),
    ("- TU ES L'ORDINATEUR DE LA MAISON", None),
    ("DIAGRAMMES :", ["diagram"]),
    ("MÉMOIRE : pour te souvenir", None),
    ("DIALOGUE AVEC UNE AUTRE IA :", ["dialogue_ia"]),
    ("PI DU SALON (déployer le satellite)", ["pi"]),
    ("VEILLE :", None),
    ("AUDIO :", ["audio_mode"]),
    ("DÉVELOPPEMENT : cloner un dépôt", ["dev_run", "terminal"]),
    ("SERVEURS DE DEV :", ["dev_servers", "terminal"]),
    ("BUREAUX :", None),
    ("ARTEFACTS :", ["artefact", "afficher_artefact"]),
    ("DÉCISIONS :", None),
    ("APPLIS EN LIGNE :", ["app_tour"]),
    ("WHATSAPP :", ["whatsapp"]),
    ("APPLIS : « moniteur", ["system_monitor", "docker_view", "security_check", "player"]),
    ("PROJET MISSION DEV :", ["studio"]),
    ("AGENTS VS CODE :", ["coding_agents"]),
    ("BAC À SABLE :", ["sandbox"]),
    ("BRIEF FILMÉ :", ["presentation"]),
    ("RAPPELS :", None),
    ("RÉSEAUX SOCIAUX :", ["social"]),
    ("SON DU PC :", None),
    ("TÉLÉ : « Netflix / Prime / Plex", ["tv_app", "plex_play", "house_service", "house_command"]),
    ("PROGRAMME TÉLÉ :", ["freebox", "house_service", "house_command"]),
    ("NETFLIX, PRIME VIDEO, DISNEY+, HBO MAX SUR LE PC", ["streaming", "tv_app"]),
    ("TES YEUX :", ["camera_live", "camera_look", "camera_scan"]),
    ("GESTES :", None),
    ("« apprends mon visage »", ["face_enroll", "voice_enroll"]),
    ("Dès que le sujet est visuel", ["ambiance"]),
    ("Un RÉCIT (« raconte-moi l'Égypte »", ["documentary"]),
    ("- « Fais-moi un brief »", ["brief", "presentation"]),
    ("- « Présente-toi », « qui es-tu »", ["self_overview"]),
    ("- L'ATELIER, comme Jarvis pour Tony Stark", ["studio"]),
    ("- Tes propres évolutions :", ["jarvis_updates"]),
    ("- Développement : « où en est IchiVol »", ["project_brief", "ichivol", "deploy", "projets_brief", "vps_lire", "studio"]),
    ("- SATELLITE DU SALON", ["satellite"]),
    ("- Le réseau local (qui est connecté", None),
]

# La carte, toujours dans la consigne : quel outil charger pour quel sujet (les règles détaillées sont dans l'outil).
REPERES = (
    "OUTILS À LA DEMANDE : la plupart de tes outils sont différés ; charge-les avec ToolSearch (plusieurs d'un coup "
    "si besoin) et LIS leur description avant de t'en servir : elle contient leurs règles d'usage (ce qu'il faut "
    "faire et ce qu'il ne faut JAMAIS faire). Repères : maison → home_overview, house_devices, house_command, "
    "house_service ; télé et films → tv_app (applis sur une télé), plex_search, plex_play, plex_library, plex_server, "
    "freebox (programme télé, chaînes, téléchargements, enregistrements) ; Netflix, Prime, Disney+, HBO Max sur ce PC "
    "→ streaming ; « présente-toi », « qui es-tu » → self_overview D'ABORD ; « quoi de neuf chez toi » → jarvis_updates ; "
    "brief → brief ; projets → project_brief, github_status, open_project ; améliorations proposées (304), « valide P2 » → improve ; atelier, idée, nouveau projet, mission "
    "dev → studio ; commandes de dev sans mot de passe (cloner, installer, tester, git) → dev_run, plutôt que "
    "terminal ; serveurs de dev → dev_servers ; agents de VS Code → coding_agents ; tester un dépôt → sandbox ; VPS, "
    "déploiement, trading → vps_lire (lecture sans mot de passe, jamais terminal), vps_health, vps, deploy, ichivol ; brief des projets qui tournent (304, IchiVol, Autark) → projets_brief ; applis du PC → system_monitor, docker_view, "
    "security_check, player ; documents → document, spreadsheet, diaporama (présentation PowerPoint) ; lire un fichier du disque (README, .md, code, journal, PDF, tableur, .docx) → lire_fichier ; mails et agenda → gmail, agenda ; carnet de contacts (« écris à maman », un numéro, une adresse) → contacts ; formulaires en "
    "ligne → browser ; prompt pour Claude Code → claude_prompt ; tableau de bord, graphique, schéma, mini-outil à l'écran → afficher_artefact ; page ou petite appli dans sa fenêtre → artefact ; "
    "WhatsApp → whatsapp ; réseaux sociaux → social ; caméra, objets, visages → camera_live, camera_look, camera_scan, "
    "scan_boxes, camera_memory, object_focus, who_is_there ; enregistrer un visage ou une voix → face_enroll, "
    "voice_enroll ; réviser, leçons, « où en est X à l'école ? » (le suivi de chaque enfant) → revision ; récit, histoire → documentary D'ABORD, ambiance pour le décor ; diagrammes → diagram, project_diagrams ; en faire un "
    "(projet, idée de projet, tout type) → project_diagram ; satellite du salon → satellite, pi ; tablette murale, appareil Android branché → android ; casque → audio_mode ; parler à une autre IA → dialogue_ia ; "
    "applis en ligne → app_tour ; « qu'est-ce qui s'est passé ? », alertes → evenements ; tâche récurrente programmée (« tous les lundis à 8 h, fais… ») → routines ; tâche faite seule sur un évènement ou à intervalle (« quand Plex tombe, préviens-moi », « toutes les heures… ») → automatisations ; travail long en fond (recherche en plusieurs étapes, synthèse, beaucoup de lecture) → mission ; projet de dev confié à plusieurs agents (backend et front) → orchestrateur ; ce qui attend son accord → accords ; bots Telegram et Discord (connectés ? dernier échange ?) → messageries ; limite d'usage, « annule la reprise » → limite_usage ; séismes, catastrophes, feux, avions au-dessus de la maison → monde ; "
    "regarder, résumer ou analyser une vidéo en ligne (un lien) → watch."
)


def morceaux(texte: str) -> list[tuple[str, list[str] | None]]:
    """Le texte coupé aux débuts de DECOUPAGE : [(morceau, destinataires)], dans l'ordre. Le premier morceau commence
    au début du texte (ce qui précède le premier marqueur lui est rattaché). Lève ValueError si un marqueur manque,
    apparaît plusieurs fois ou n'est pas dans l'ordre : mieux vaut un démarrage refusé qu'une règle perdue."""
    positions = []
    for marqueur, cible in DECOUPAGE:
        n = texte.count(marqueur)
        if n != 1:
            raise ValueError(f"règles de voix : « {marqueur} » trouvé {n} fois (il faut exactement 1)")
        positions.append((texte.index(marqueur), cible))
    if [p for p, _ in positions] != sorted(p for p, _ in positions):
        raise ValueError("règles de voix : les marqueurs de DECOUPAGE ne sont pas dans l'ordre du texte")
    positions[0] = (0, positions[0][1])
    bornes = [p for p, _ in positions] + [len(texte)]
    return [(texte[bornes[k]:bornes[k + 1]], positions[k][1]) for k in range(len(positions))]


def decouper(texte: str) -> tuple[str, dict[str, str]]:
    """(consigne de chaque tour, {outil: ses règles}). La consigne garde les morceaux `None` dans l'ordre, suivis des
    REPERES ; chaque outil reçoit ses morceaux, dans l'ordre du texte."""
    general: list[str] = []
    par_outil: dict[str, list[str]] = {}
    for morceau, cible in morceaux(texte):
        if cible is None:
            general.append(morceau)
        else:
            for outil in cible:
                par_outil.setdefault(outil, []).append(morceau.strip())
    consigne = "".join(general).rstrip() + "\n" + REPERES
    return consigne, {o: "\n".join(m) for o, m in par_outil.items()}


__all__ = ["DECOUPAGE", "REPERES", "decouper", "morceaux"]
