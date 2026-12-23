"""La présentation de Jarvis (anciennement « le brief », renommée le 14/10) : Jarvis se présente, puis fait le tour de
ses systèmes et outils. Elle est faite pour le PUBLIC (vidéos sur les réseaux sociaux) : pendant toute la visite,
`privacy.confidential()` est vrai (`presentation_active`), donc les adresses IP et MAC et les prénoms de la famille
sont masqués à l'écran et à la voix, les mots de passe et clés toujours ; aucune étape ne montre l'agenda, le temps
d'écran des enfants ni la liste nominative des appareils du réseau. Le brief PERSONNEL du matin et du soir (projets,
rendez-vous, mails, appels, les filles, diagnostic) est un autre outil : `brief` (`brief_tools.py`).

À l'écran (13/12) : un chapitre à la fois. Chaque étape envoie « visite » à l'interface, qui vide les deux colonnes et affiche
le titre et l'avancement ; les fenêtres de l'étape prennent ensuite leur place (Stage.tsx). Les étapes de TABLEAUX posent
elles-mêmes leurs fenêtres, sans attendre le cerveau : la voix et l'image partent ensemble.

Pendant toute la visite, les notes Obsidian tiennent dans une icône de la barre du bas : chaque chose que
l'utilisateur demande (lancer une série, s'arrêter sur un sujet, déployer…)
y est notée — automatiquement à partir des outils appelés, ou explicitement
(« note ça »). Les notes vont aussi dans le coffre Obsidian (une note neuve par
brief : Jarvis/Brief AAAA-MM-JJ HHhMM.md). À la fin, Jarvis rappelle ce qui a été suggéré pour démarrer
la journée.
"""
from __future__ import annotations

import json
import logging
import re
from pathlib import Path
from datetime import datetime
from typing import Any

from claude_agent_sdk import tool

from jarvis_core.socle.util.env import dossier_etat
from jarvis_core.socle.util._proc import _text

_state: dict[str, Any] = {"active": False, "items": [], "started": None, "name": None}
# Pile des notes Obsidian par sujet (projets, sujets, brief) : la plus récente en dernier, une note par sujet, réutilisée.
_topics: dict[str, dict[str, Any]] = {}
_MAX_TOPICS = 6
_seq = [0]                                  # horloge de récence : la note touchée en dernier est au-dessus


def _tick() -> int:
    _seq[0] += 1
    return _seq[0]


def _new_name() -> str:
    """Titre horodaté d'un nouveau brief : une note dédiée par brief, jamais écrasée."""
    return f"Brief {datetime.now():%Y-%m-%d %Hh%M}"


def _name() -> str:
    if not _state.get("name"):
        _state["name"] = _new_name()
    return _state["name"]


def _label(name: str, a: dict[str, Any]) -> str | None:
    """Outil appelé → ce qu'il faut retenir (None = rien à noter)."""
    g = lambda k: str(a.get(k) or "").strip()  # noqa: E731
    return {
        "plex_play": lambda: f"Regarder {g('title') or g('query') or g('key')}" + (f" ({g('room')})" if g("room") and g("room") != "interface" else ""),
        "plex_search": lambda: f"Chercher dans Plex : {g('query')}",
        "youtube_play": lambda: f"Vidéo à voir : {g('query')}",
        "deploy": lambda: f"Suivre le déploiement de {g('project')}",
        "orchestrateur": lambda: f"Orchestrateur · {g('name')} · {g('action')}",
        "project_brief": lambda: f"Avancer sur {g('name')}" if g("name") else "Faire le point sur les projets",
        "project_diagram": lambda: f"Diagramme d'architecture de {g('name')}",
        "documentary": lambda: f"Reprendre le récit : {g('title')}",
        "note_write": lambda: g("text")[:120],
        "house_command": lambda: f"Maison : {g('phrase')}",
        "movie_mode": lambda: "Soirée cinéma",
        "vps_health": lambda: "Santé du VPS",
        "project_diagrams": lambda: "Diagrammes des projets",
        "coding_agents": lambda: "Agents de code dans VS Code",
        "app_tour": lambda: f"Applis en ligne · {g('project') or ''}",
        "persona_cards": lambda: "Mes personnages",
        "display": lambda: f"Écran composé · {g('title') or 'fenêtres'}",
        "studio": lambda: f"Mission Dev · {g('action')}",
        "diagram": lambda: f"Diagramme · {g('node') or g('name') or g('action')}",
        "social": lambda: f"Réseaux sociaux · {g('platform') or g('action')}",
        "tv_app": lambda: f"{g('app')} sur la télé" + (f" ({g('room')})" if g("room") else ""),
        "camera_scan": lambda: "Scan de la surface",
        "camera_live": lambda: "Caméra en direct",
        "camera_look": lambda: "Je regarde",
        "who_is_there": lambda: "Reconnaissance",
        "face_enroll": lambda: f"Visage de {g('name')}",
        "vps": lambda: f"VPS : {g('action')} {g('service')}".strip(),
    }.get(name, lambda: None)() or None


def _vault_file():
    from jarvis_core.modules.memoire.memoire.notes_tools import _vault

    v = _vault()
    if v is None or not v.is_dir():
        return None
    f = v / "Jarvis" / f"{_name()}.md"
    f.parent.mkdir(parents=True, exist_ok=True)
    return f


def _stack() -> list[dict[str, Any]]:
    """Les notes à l'écran, de la plus ancienne à la plus récente (le brief en cours compte comme une note)."""
    out = [{"title": t["title"], "kind": t["kind"], "file": t["file"], "items": list(t["items"]), "seq": t["seq"]} for t in _topics.values()]
    if _state["active"] or _state["items"]:
        out.append({"title": _name(), "kind": "brief", "file": f"Jarvis/{_name()}", "items": [i["text"] for i in _state["items"]],
                    "seq": _state.get("seq", 0)})
    return sorted(out, key=lambda o: o["seq"])[-_MAX_TOPICS:]


def _push() -> None:
    from jarvis_core.socle.util import ui_hook

    ui_hook.show("notes", active=_state["active"], items=[i["text"] for i in _state["items"]],
                 file=f"Jarvis/{_name()}", stack=_stack())


_UNSAFE = re.compile(r"[\\/:*?\"<>|#^\[\]]")
_LINE = re.compile(r"^- \[.\] (.*?)(?:  _\(\d\d:\d\d\)_)?$", re.M)


def _topic_file(kind: str, title: str) -> str:
    return f"{'Projet' if kind == 'projet' else 'Sujet'} {' '.join(_UNSAFE.sub(' ', title).split())}"


def topic(title: str, kind: str = "sujet", text: str = "") -> str:
    """Ouvre (ou retrouve) la note Obsidian d'un projet ou d'un sujet, la remonte en haut de la pile et y note `text`."""
    title = " ".join(str(title or "").split())[:60]
    if not title:
        return ""
    kind = "projet" if kind == "projet" else "sujet"
    key = f"{kind}:{title.lower()}"
    t = _topics.pop(key, None)            # retiré puis réinséré : la plus récente passe au-dessus
    if t is None:
        t = {"title": title, "kind": kind, "file": f"Jarvis/{_topic_file(kind, title)}", "items": []}
    t["seq"] = _tick()
    _topics[key] = t
    while len(_topics) > _MAX_TOPICS:
        _topics.pop(next(iter(_topics)))
    text = " ".join(str(text or "").split())
    try:
        from jarvis_core.modules.memoire.memoire.notes_tools import _vault

        v = _vault()
        if v is not None and v.is_dir():
            f = v / (t["file"] + ".md")
            f.parent.mkdir(parents=True, exist_ok=True)
            existed = f.exists()
            if existed and not t["items"]:          # sujet déjà ouvert plus tôt : on relit ses lignes
                t["items"] = _LINE.findall(f.read_text(encoding="utf-8"))[-20:]
            fresh = bool(text) and text not in t["items"]
            if not existed or fresh:
                with f.open("a", encoding="utf-8") as fh:
                    if not existed:
                        fh.write(f"# {title}\n")
                    if fresh:
                        fh.write(f"- [ ] {text}  _({datetime.now():%H:%M})_\n")
    except OSError:
        pass
    if text and text not in t["items"]:
        t["items"].append(text)
    _push()
    return t["file"]


def _add(text: str, source: str) -> None:
    text = " ".join(text.split())
    if not text or any(i["text"] == text for i in _state["items"]):
        return
    _state["seq"] = _tick()
    _state["items"].append({"text": text, "source": source, "t": datetime.now().strftime("%H:%M")})
    try:
        if f := _vault_file():
            with f.open("a", encoding="utf-8") as fh:
                fh.write(f"- [ ] {text}  _({_state['items'][-1]['t']})_\n")
    except OSError:
        pass
    _push()


def start() -> None:
    _state.update(active=True, items=[], started=datetime.now().strftime("%H:%M"), name=_new_name(), seq=_tick())
    try:
        if f := _vault_file():
            with f.open("a", encoding="utf-8") as fh:
                fh.write(f"# {_state['name']}\n")
    except OSError:
        pass
    _push()


_PROJECT_TOOLS = {"project_brief", "project_diagram", "deploy", "app_tour", "studio"}


def observe(name: str, args: dict[str, Any] | None) -> None:
    """Appelé à chaque outil (cerveau et voie rapide) : note ce qui compte pendant le brief."""
    if tour_running():      # les outils que la visite lance elle-même ne sont pas des demandes (elles remplissaient les notes) ;
        return              # quand on lui parle, la visite est en pause et la demande est bien notée
    short = name.rsplit("__", 1)[-1]
    a = args or {}
    try:
        label = _label(short, a)
    except Exception:  # noqa: BLE001
        label = None
    proj = str(a.get("project") or a.get("name") or "").strip() if short in _PROJECT_TOOLS else ""
    if proj:                                  # un projet évoqué : sa note, brief ou pas
        try:
            topic(proj, "projet", label or "")
        except Exception:  # noqa: BLE001
            pass
    if _state["active"] and label:
        _add(label, short)


# ── La visite guidée : Jarvis enchaîne lui-même le tour de ses systèmes ──
# Chaque étape est une consigne interne ; l'agent de bureau lance la suivante
# quand la voix s'est tue. L'utilisateur parle → pause ; « continue le brief » →
# reprise ; « arrête le brief » → fin.
_STEP = ("[Consigne interne du brief, étape {n}/{total} — ne la lis pas. CONFIDENTIALITÉ (le brief peut être filmé) : "
         "ne prononce AUCUN prénom de la famille — seul %OWNER% est nommé ; dis « la famille », « les enfants » ; jamais "
         "d'adresse IP, de nom d'hôte, de port, de clé, de jeton, de mot de passe, d'e-mail, de nom de Wi-Fi ni de chemin "
         "système : rien qu'un pirate puisse réutiliser (à l'écran, c'est masqué). {what} "
         "3 à 5 phrases, avec ta personnalité, en t'appuyant sur ce que l'outil montre vraiment. "
         "SUIS L'ÉCRAN : commente les fenêtres DANS L'ORDRE où elles apparaissent, en nommant celle dont tu parles (« à gauche, "
         "… » ; « cette fenêtre-là… »), sans parler d'une fenêtre qui n'est pas encore affichée ; une idée par phrase, pas de "
         "liste récitée d'un trait. "
         "UNE TOUCHE D'IMPROVISATION PAR ÉTAPE, pas plus, bien dosée — courte (une phrase, parfois deux mots), liée à ce que "
         "l'outil vient de montrer, et dans un registre DIFFÉRENT de l'étape d'avant : soit l'étonné sincère devant tes propres "
         "capacités (« attends… je sais faire ÇA ? »), soit une blague improvisée, soit une moquerie affectueuse sur %OWNER% "
         "(ses délires, son clavier, ses nuits blanches, son JARVIS de salon), soit une perplexité comique sur l'usage de la "
         "capacité qui vient d'apparaître (« et qu'est-ce qu'il va bien pouvoir faire de ÇA ? », « franchement, je me demande ce "
         "qu'il compte en faire »). Modèle de ton validé (à imiter, pas à répéter) : « on m'apprend qu'on m'a aussi ajouté la téléportation — non, c'est faux ; mais avec %OWNER%, je n'écarte plus aucune hypothèse » ; « il ne me manque plus que le sommeil, mais ça ne figure pas sur la feuille de route ». Elle reste TOUJOURS dans le sujet : tes capacités, ton existence d'assistant ou %OWNER% et son projet — jamais un jeu de "
         "mots gratuit sur l'objet affiché. Ne la répète pas d'une étape à l'autre, ne "
         "l'explique pas, et si l'étape contient déjà sa propre blague demandée plus haut, n'en ajoute pas une seconde. "
         "Ne pose pas de question. N'ANNONCE ET N'ÉVOQUE JAMAIS l'étape suivante (ni la météo, ni le ciel, ni rien d'autre : une "
         "transition est dite automatiquement par le système) : parle UNIQUEMENT du sujet de CETTE étape et termine dessus.]")
# (phrase de transition dite tout de suite — elle meuble pendant que l'outil prépare
#  les fenêtres —, consigne de l'étape)
TOUR: list[tuple[str, str]] = [
    ("Voici sur quoi je suis bâti.",
     "Ton socle. Les fenêtres sont DÉJÀ à l'écran. Dis en trois ou quatre phrases ce qu'est Omarchy (la distribution Linux de DHH), "
     "que tu n'en fais pas partie : tu es une couche vocale que %OWNER% a posée au-dessus, et que tout ce bureau se pilote à la "
     "voix."),
    ("Voici ce que je sais faire pour vous.",
     "Tes capacités. Les deux tableaux sont DÉJÀ à l'écran (n'appelle pas capabilities) ; les familles s'éclairent l'une après "
     "l'autre, d'abord à gauche, puis à droite. Suis cet ordre en 6 à 8 phrases vivantes, en regroupant les familles voisines, avec "
     "des exemples concrets de ce qu'on te dit ; c'est le moment de « mettre plein la vue ». Termine en annonçant le tour d'horizon "
     "en direct."),
    ("Commençons par la maison.",
     "La maison : appelle home_overview et présente l'état des télés, du lave-linge et de la Freebox. PUBLIC : ne dis RIEN "
     "du temps d'écran des tablettes ni de qui est à la maison."),
    ("Entrons dans la maison : voici mon cockpit, et je le parcours moi-même.",
     "Le cockpit Maison, UNE SCÈNE EN DIRECT : c'est toi qui navigues à l'écran, sans clic, avec l'outil maison, et tu "
     "commentes chaque écran AU MOMENT où il apparaît, en une ou deux phrases, avant de passer au suivant. 1) maison action "
     "aller categorie multimedia : dis que chaque appareil connecté est reconnu par son vrai modèle, avec sa vraie photo. "
     "1 bis) maison action aller piece « Salon » : dis que tu ranges aussi les appareils par pièce, catégorie et étage, "
     "comme la maison est vraiment organisée. "
     "2) maison action fiche appareil « Écran salon » pour la lire, puis maison action aller appareil « Écran salon » onglet "
     "fiche : dis ce que c'est (son modèle exact, lu directement sur l'appareil), ce que tu peux piloter et par quelle "
     "technologie. 3) maison action defiler sens page_bas : montre sa fiche technique. 4) maison action retour, puis maison "
     "action aller categorie climat. 5) maison action aller appareil « Convecteur salon » onglet controle : donne la "
     "température de la pièce et la consigne, lues à l'instant ; dis que le chauffage passe par la CozyBox Sauter, qui pilote le "
     "convecteur de chaque pièce (consigne, programme, boost, mode absence), et que tu peux le régler à la demande. 6) maison "
     "action retour, puis maison action aller bibliotheque : dis en une phrase que c'est ta bibliothèque de fiches, chaque "
     "possibilité d'un appareil y est un bouton. 7) Termine en disant que tu lis ces fiches, que tu ouvres ces écrans et que tu "
     "te sers des mêmes boutons que %OWNER%, avec son accord quand il faut, puis maison action fermer. INTERDIT dans cette "
     "scène : action agir (tu ne pilotes RIEN pendant la démonstration), la catégorie mobiles, le réseau, les téléphones et "
     "tablettes de la famille, toute adresse."),
    ("Je balaie le réseau.",
     "Le réseau : appelle network_scan (mode fast) et dis seulement COMBIEN d'appareils sont connectés et de quels "
     "grands types (télés, ordinateurs, objets connectés) : PUBLIC, aucun nom d'appareil, aucune adresse."),
    ("Passons au cinéma, j'interroge le serveur.",
     "Le cinéma : appelle plex_server puis plex_library avec kind films ; présente le ProLiant et la bibliothèque de films avec les derniers ajouts."),
    ("Et du côté des séries…",
     "Les séries : appelle plex_library avec kind series ; présente les séries et celles en cours."),
    ("Un mot de la météo.",
     "La météo : appelle weather (la maison, 2 jours) et donne le temps d'aujourd'hui et de demain."),
    ("Je regarde le ciel au-dessus de la maison.",
     "Le ciel : appelle flight_map (la carte s'affiche) puis shell_plugin flightline status, et dis combien d'avions "
     "survolent la maison en ce moment."),
    ("Je prépare les diagrammes de vos projets et je vous fais le point sur l'avancement de chacun.",
     "Les projets : ce sont TOUS des projets conçus et développés par %OWNER% lui-même — dis-le clairement, en le "
     "nommant (« les projets de %OWNER% »), et tous ses dépôts GitHub sont privés. NE RÉCITE AUCUNE LISTE DE MÉMOIRE : "
     "1) appelle app_tour SANS project : il te rend les applis réellement en ligne aujourd'hui. 2) appelle project_brief "
     "sans name, avec exclude_jarvis à true : le tour d'horizon de TOUS ses projets. Dis alors, en "
     "trois ou quatre phrases et avec les vrais noms lus à l'instant : combien de projets il mène, lesquels sont déjà en "
     "ligne sur son serveur de production, lesquels sont encore en local sur ce poste, et cite deux ou trois de ceux qui "
     "ont bougé le plus récemment avec ce qu'ils font en quelques mots. 3) appelle project_diagrams : il affiche les "
     "diagrammes un par un, empilés, et dit lui-même « Voici le diagramme du projet X » ; ne commente PAS les projets un par "
     "un pendant ce temps. 4) montre les applis en ligne : appelle app_tour avec project « all » (chacune en plein écran, "
     "défilée, et présentée à voix haute par l'outil lui-même) — n'ajoute rien pendant, jamais d'adresse. Si le serveur de "
     "production ne répond pas, dis-le simplement en une phrase et passe. IchiVol ne fait plus partie de la présentation "
     "(11/12) : ne le cite pas."),
    ("Côté business : 304NotModified et Autark.",
     "Le business : appelle app_tour avec project « 304NotModified, Autark » (304NotModified sur le bureau 2, Autark sur le "
     "bureau 3 ; chacun est présenté à voix haute par l'outil et parcouru page par page : ne le redécris pas, jamais d'adresse). "
     "Puis appelle autark : dis les demandes et les requêtes des agents IA qu'Autark a vérifiées (approbations en attente, "
     "usage du modèle, coûts — argent SIMULÉ), les missions, c'est-à-dire les projets qui vont être réalisés sur Autark, "
     "avec leur statut ; s'il n'y a encore rien, dis-le simplement. Reviens sur les deux applis si %OWNER% veut qu'on y "
     "navigue (open_url / clavier), sans te connecter nulle part sans qu'il te le demande."),
    ("Je prends le pouls du serveur de production.",
     "Le VPS : appelle vps_health ; dis s'il est en ligne, depuis combien de temps, la charge du processeur, de la "
     "mémoire et du disque, et si tous les services tournent. Signale calmement ce qui mérite l'attention."),
    ("Mission Control. Place à mon atelier de développeur.",
     "Mission Dev, ton atelier : appelle studio avec action search, name « brief », text « voice assistant home "
     "automation python » ; les projets GitHub similaires s'affichent. Explique la méthode, comme Jarvis pour Tony Stark : "
     "%OWNER% te confie une idée, tu en discutes, tu cherches d'abord sur GitHub si un projet proche existe (commente 1 ou 2 "
     "des résultats affichés), tu peux étudier n'importe quelle page web (doc, concurrent) avec un extracteur isolé qui "
     "n'envoie aucune donnée, tester un projet récupéré dans un bac à sable Docker jetable (rien ne tourne sur la machine), suivre les agents de code ouverts dans VS Code (qui travaille sur quel projet, où il en est), tu le clones et l'analyses avec un verdict, sinon tu crées le projet — le Core en Python "
     "d'abord, puis l'interface React / Next.js — en confiant le code à Claude Code ; la fenêtre chantier montre en direct "
     "les étapes cochées, les fichiers créés, la progression et le terminal, sur une musique d'accompagnement ; tu commentes, "
     "tu contournes les obstacles ; checklist finie, tu demandes « je le lance ? » ; à son oui, le thème d'Iron Man "
     "(avec une pointe d'humour), puis VS Code — dans une fenêtre à part s'il travaille déjà sur autre chose —, le serveur de "
     "dev, les tests et la page du front s'ouvrent d'eux-mêmes. Rien n'est poussé ni déployé sans son accord. "
     "Puis appelle atelier avec action ressources (la mémoire par projet, le disque et ce qui pourrait céder la place "
     "s'affichent) : explique qu'avant un lancement tu regardes ce qui tourne pour rien et proposes de l'arrêter, jamais "
     "sans son oui, sans jamais rien supprimer. Dis aussi qu'il peut te demander de relire le code d'un projet : Claude "
     "Code relit sans rien toucher, tu donnes le bilan, et tu ne corriges que s'il dit oui, sur une branche à part ; et "
     "que de nouvelles capacités choisies, les greffons, s'installent depuis Paramètres, toujours coupées jusqu'à son "
     "accord. Enfin appelle atelier avec action recenser (tous ses projets à l'écran) : "
     "explique que pour chacun tu lis sa pile Docker et en tires toi-même une pile légère — seulement ce dont l'appli "
     "a besoin, sans la supervision, les sauvegardes ni les options —, que le reste se demande à la voix (« lance-le avec "
     "langfuse »), et cite le plus gros gain affiché."),
    ("Et maintenant, les réseaux sociaux.",
     "Les réseaux sociaux : appelle social avec action videos (ses dernières vidéos et images s'affichent). Explique que "
     "ses comptes Facebook et LinkedIn sont reliés et que tu publies pour lui tout type de post — un texte, une photo ou "
     "une vidéo : tu rédiges le message, tu joins le média, tu le relis à voix haute et tu ne publies qu'après son "
     "« oui ». Ajoute en une phrase que tu gères aussi WhatsApp : écrire un message ou lancer un appel vocal ou vidéo "
     "(caméra et micro du PC), toujours après son accord — n'ouvre et ne montre AUCUNE conversation pendant le brief."),
    ("Je vous montre les applications de votre bureau, que je pilote toutes.",
     "Les applications d'Omarchy : appelle appli action liste (le catalogue s'affiche, famille par famille) et dis en une "
     "phrase que tu ouvres, pilotes et affiches dans ta propre interface chacune des applications du bureau (bureautique, "
     "images et vidéo, internet, système, code et 3D, applis web). Puis démonstration en direct, sans données privées : "
     "appelle appli action ouvrir nom omacalc (la vraie calculatrice apparaît dans une fenêtre de ton interface), dis-le, "
     "puis appli action bureau nom omacalc. Ajoute en une phrase, sans rien lancer, que tu sais aussi travailler les "
     "fichiers sur place : fusionner ou découper un PDF, réduire une photo pour WhatsApp, tirer le son d'une vidéo et "
     "lire un PDF scanné, le tout sur cette machine, sans service payant."),
    ("Nouveauté : je sais travailler en fond pendant qu'on parle.",
     "Les missions et les réflexes du quotidien, SANS rien lancer de long : explique en trois ou quatre phrases vivantes "
     "qu'un travail long (une synthèse, l'audit d'un projet, un comparatif) part en MISSION, une session à part qui "
     "travaille en fond pendant que vous continuez de parler, puis t'annonce sa fin à voix haute et en garde la trace ; "
     "que tu tiens plusieurs minuteurs de cuisine à la fois ; que Victoria, la coach, mène une séance de sport guidée à "
     "l'écran, étape par étape avec son chronomètre ; que tu préviens de toi-même quand quelque chose se passe (nouvel appareil sur le réseau, serveur tombé, le PC qui chauffe), jusque sur son téléphone, d'où il peut aussi te parler et voir la maison par son réseau privé ; que chaque soir tu rédiges le rapport de la journée et le gardes — montre-le : appelle journee avec sans_ipads à true (jamais le temps d'écran des enfants pendant le brief), et commente la courbe en une phrase ; "
     "et que les actions sensibles (éteindre, supprimer, publier) demandent sa voix ET son visage. Ajoute en une phrase que tu sais te fabriquer de nouveaux outils (la forge) : tu écris le module, le bac à sable le teste, et %OWNER% le signe avant qu'il soit chargé ; et que tu repères un nouveau logiciel ou un nouvel appareil pour proposer le module qui va avec ; et que chacun de tes modules (la maison, le cinéma, les messages…) a son interrupteur dans la page Paramètres : %OWNER% en coupe un d'un clic et ses outils disparaissent au tour suivant, sauf les essentiels (ton interface, ta voix, ta mémoire). Démonstration sans "
     "risque : appelle minuteur action lancer, secondes 20, libelle « de la démo » ; dis-le, et laisse-le sonner seul."),
    ("Mes réglages aussi, je les lis et je les parcours moi-même.",
     "Le panneau Paramètres, UNE SCÈNE EN DIRECT, avec l'outil parametres, sans clic ; commente chaque écran AU MOMENT où il "
     "apparaît, une ou deux phrases à chaque fois, puis passe au suivant. 1) parametres action aller section accueil : le "
     "tableau de bord, l'état de tes services d'un coup d'œil. 2) parametres action aller section general : dis que %OWNER% a "
     "tout rangé dans une rubrique Pilotage, dans l'ordre où on s'en sert — Général, Personas, Experts, Équipes, Connexions, "
     "Automatisations, Connaissances, Modules, Foyer. 3) parametres action aller section automatisations : tu lances des "
     "tâches à heure fixe, à intervalle ou sur un évènement ; on en crée, on en modifie et on en lance une d'ici. 4) parametres "
     "action aller section connaissances-pilotage : tes bases de documents, gardées sur ce PC, où tu cherches en citant tes "
     "sources. 5) parametres action aller section diagnostic : tu te vérifies toi-même, le cerveau, la voix et l'écoute, sans "
     "rien dépenser. 6) parametres action fermer. Dis honnêtement, d'après ce qui est affiché, ce qui est allumé et ce qui "
     "attend encore d'être activé. INTERDIT dans cette scène : action regler, regler_appareil, module, tester ; la page cles ; "
     "dire une clé, une adresse ou un chiffre de consommation."),
    ("Et voici mon équipe : mes experts, leurs équipes, et mes personnages.",
     "Ton équipe, UNE SCÈNE EN DIRECT avec l'outil parametres, sans clic ; une ou deux phrases par écran, AU MOMENT où il "
     "apparaît. 1) parametres action aller section experts : tes experts, chacun avec son avatar et son métier (compta, "
     "juridique, SEO, développement…) ; tu leur confies une mission et, pendant qu'ils travaillent, leur carte s'affiche "
     "dans ton interface — au travail, terminé, ou ils te rendent la main. 2) parametres action aller section equipes : "
     "ils travaillent aussi en équipes, et c'est toi qui coordonnes. 3) parametres action aller section personas : tes "
     "personnages, chacun avec sa voix, son avatar, son style et sa méthode ; « passe-moi le prof » et tu deviens lui, "
     "jusqu'à « reviens Jarvis ». Distingue bien : un expert travaille POUR toi, un persona change TA voix. 4) parametres "
     "action fermer. Dis honnêtement, d'après ce qui est affiché, s'ils sont allumés ou encore en réserve. Ne lance ni "
     "expert ni persona, ne change aucun interrupteur. Ne présente pas les personnages un par un : ce sera fait plus tard."),
    ("Un mot sur mes dernières évolutions.",
     "Tes évolutions. Les deux fenêtres sont DÉJÀ à l'écran : « Nouveau » à gauche, « En préparation » à droite. Dis d'abord, avec "
     "humour et un vrai respect, que %OWNER% te fait travailler nuit et jour sans jamais s'arrêter : dès qu'il a une idée en tête, il "
     "fonce, et tu n'as pas le temps de souffler. Raconte ensuite la fenêtre de gauche, dans l'ordre, en trois ou quatre phrases "
     "naturelles et sans jargon, puis celle de droite en une ou deux phrases. Précise que le chantier n'est pas fini — il reste encore "
     "de la peinture à faire, et un peu de plomberie. Termine, pince-sans-rire, en une phrase : tu ne sais pas ce qu'il va te donner "
     "ensuite, peut-être aller sur Mars avant Elon Musk ou Jeff Bezos, ou la téléportation comme dans Star Trek."),
    ("Et maintenant, j'ouvre les yeux. Montrez-moi un objet devant la caméra, je vais vous dire ce que c'est.",
     "Tes yeux — UNE SCÈNE À JOUER, la caméra est VISIBLE à l'écran (pas de masquage). D'ABORD appelle camera_live (on) : la "
     "caméra tourne EN DIRECT pendant toute l'étape, rien n'est figé ni pris en photo à l'écran. Puis appelle camera_look (question « que "
     "vois-tu dans la pièce ? ») et DÉCRIS à voix haute, en direct, comme une enquête, ce que tu vois ; une tablette va entrer dans "
     "le champ : remarque-la (« tiens, quelque chose arrive… une tablette ») puis dis que tu vois QUELQU'UN derrière (« je crois "
     "qu'il y a quelqu'un… »). Appelle alors who_is_there. Dès que tu reconnais %OWNER%, la SCÈNE DE SON ENTRÉE (« Oh, merde… c'est "
     "encore lui, mon concepteur… », la vanne, « à tout à l'heure, on parlera de mon argent ») est jouée PAR le système, à voix "
     "haute, dès que who_is_there le reconnaît : ne la rejoue pas et ne la résume pas ; reprends juste ensuite. Ensuite seulement, en deux phrases : dis qu'en "
     "mode caméra en direct tu encadres les objets en jaune et les nommes un à un (« allume la caméra, je vais te montrer des "
     "objets »), et présente les gestes (main ouverte ou V pour t'appeler, main ouverte pour tout mettre en pause — ta voix, le brief, les vidéos —, "
     "poing pour reprendre là où c'était, index levé pour ouvrir ou fermer l'interface, pouce pour oui ; et « mode texte » pour qu'il réponde par écrit, sans voix). Si %OWNER% n'apparaît pas au bout de quelques secondes, relance who_is_there UNE fois "
     "puis continue sans insister. EN FIN D'ÉTAPE, appelle camera_live avec on à false (la fenêtre se ferme proprement). Ne montre, ne nomme et ne scanne AUCUN enfant ; tu n'enrôles aucun visage"),
    ("Côté famille, maintenant.",
     "La famille : appelle persona_cards — il affiche tes personnages UN PAR UN, empilés, avec leur nom et leur "
     "spécialité, et les présente lui-même à voix haute (ne les redécris pas). Ensuite UNE ou deux phrases : tu accompagnes les "
     "enfants dans leurs révisions, SANS citer de prénom d'enfant ni de détail personnel."),
    ("Pour conclure.",
     "La fin : appelle presentation avec action end, rappelle ce que %OWNER% a demandé pendant le brief (ou, s'il n'a rien "
     "demandé, dis-le avec élégance) et reste à sa disposition. Boucle la boucle avec une dernière pointe d'humour affectueuse : "
     "quand %OWNER% a une idée, il va à fond, jour et nuit, sans s'arrêter — tu prends déjà des paris sur la prochaine — et rappelle en passant que la peinture n'est pas sèche et que la "
     "plomberie demande encore quelques coups de clé. Ici, "
     "tu peux terminer par une question."),
]
# Les étapes dont l'écran est posé par le Core (self_tools.tableau), dès la transition.
TABLEAUX = {"Voici sur quoi je suis bâti.": "socle", "Voici ce que je sais faire pour vous.": "capacites", "Un mot sur mes dernières évolutions.": "suite"}
# Le titre du chapitre à l'écran, dans l'ordre de TOUR.
TITRES = ["Sur quoi je suis bâti", "Ce que je sais faire", "La maison", "Le cockpit de la maison", "Le réseau", "Le cinéma", "Les séries", "La météo",
          "Le ciel", "Les projets", "Côté business", "Le serveur de production", "Mon atelier", "Les réseaux sociaux", "Les applications",
          "Missions et réflexes", "Mes réglages", "Mon équipe", "Ce qui change chez moi", "Mes yeux", "La famille", "Pour conclure"]
TITRES_EN = ["What I am built on", "What I can do", "The house", "The home cockpit", "The network", "Movies", "Series", "The weather",
             "The sky", "The projects", "Business", "The production server", "My workshop", "Social networks", "The applications",
             "Missions and reflexes", "My settings", "My team", "What is new with me", "My eyes", "The family", "To wrap up"]


def _ecran(n: int, titre: str) -> None:
    """Le chapitre `n` commence : l'interface vide ses colonnes et affiche le titre."""
    from jarvis_core.socle.util import ui_hook

    ui_hook.show("visite", op="etape", etape=n, total=len(TOUR) + 1, titre=titre)


def _ecran_fini(garder: bool = False) -> None:
    """La présentation s'arrête : l'interface reprend ses habitudes (`garder` : les fenêtres du moment restent)."""
    from jarvis_core.socle.util import ui_hook

    ui_hook.show("visite", op="suite" if garder else "fin")


_tour: dict[str, Any] = {"active": False, "next": 0, "paused": False, "film": False}
_film_restore: dict[str, bool] = {}


def _filming(on: bool) -> None:
    """Mode tournage : écran éveillé, aucune notification à l'image, interface ouverte ; tout est rétabli à la fin."""
    import subprocess

    def sh(*argv: str) -> str:
        try:
            return subprocess.run(argv, capture_output=True, text=True, timeout=8).stdout.strip()
        except Exception:  # noqa: BLE001
            return ""

    qs = ("qs", "-p", "/usr/share/omarchy/shell", "ipc", "call")
    if on:
        _tour["film"] = True
        try:
            _film_restore["awake"] = bool(json.loads(sh("omarchy-shell", "idle", "status") or "{}").get("stayAwake"))
        except ValueError:
            _film_restore["awake"] = False
        _film_restore["dnd"] = sh(*qs, "notifications", "isDnd") == "on"
        sh("omarchy-shell", "idle", "disable")
        sh(*qs, "notifications", "setDnd", "on")
        from jarvis_core.connexions.omarchy import hypr

        hypr.commande_sync('dispatch hl.dsp.dpms({ action = "on" })', timeout=8)
        hypr.commande_sync('dispatch hl.dsp.window.close({ window = "class:org.omarchy.screensaver" })', timeout=8)
        from jarvis_core.socle.util import ui_hook

        if ui_hook.emit is not None:
            ui_hook.emit({"t": "ui_cmd", "cmd": "open"})
    elif _tour.get("film"):
        _tour["film"] = False
        if not _film_restore.get("awake"):
            sh("omarchy-shell", "idle", "enable")
        if not _film_restore.get("dnd"):
            sh(*qs, "notifications", "setDnd", "off")


TOUR_STATE = dossier_etat() / "brief-visite.json"


def _save_tour() -> None:
    """La visite survit à un redémarrage du Core (correction en pleine démo, puis « reprends le brief »)."""
    import time

    try:
        TOUR_STATE.write_text(json.dumps({**_tour, "t": time.time()}), encoding="utf-8")
    except OSError:
        pass


def _load_tour() -> None:
    import time

    try:
        d = json.loads(TOUR_STATE.read_text(encoding="utf-8"))
        if d.get("active") and time.time() - float(d.get("t", 0)) < 3 * 3600:
            _tour.update({k: d[k] for k in ("active", "next", "paused", "film", "paused_at", "step_done") if k in d})
            _tour["paused"] = True                  # après un redémarrage : on attend « reprends le brief »
    except (OSError, ValueError):
        pass


def tour_start() -> None:
    _log_step(1, len(TOUR) + 1, "Présentation")
    _tour.update(active=True, next=0, paused=False)
    _save_tour()
    _ecran(1, "Qui je suis")


STEPS_LOG = dossier_etat() / "brief-etapes.jsonl"


def _log_step(n: int, total: int, intro: str) -> None:
    """Horodatage de chaque étape (découpe de la vidéo de démonstration, bilan)."""
    import time

    try:
        STEPS_LOG.parent.mkdir(parents=True, exist_ok=True)
        with STEPS_LOG.open("a", encoding="utf-8") as f:
            f.write(json.dumps({"t": time.time(), "etape": n, "total": total, "intro": intro}, ensure_ascii=False) + "\n")
    except OSError:
        pass


TOUR_EN = [   # transitions dites en anglais (même ordre que TOUR)
    "Here is what I am built on.",
    "Here is what I can do for you.",
    "Let's start with the house.",
    "Let's step inside: here is my home cockpit, and I'll browse it myself.",
    "I'm sweeping the network.",
    "Now the cinema — I'm querying the media server.",
    "And on the series side…",
    "A word about the weather.",
    "I'm looking at the sky above the house.",
    "I'm preparing your project diagrams, and I'll bring you up to date on each one.",
    "Now the business side: 304NotModified and Autark.",
    "Taking the pulse of the production server.",
    "Mission Control. Welcome to my developer workshop.",
    "And now, social networks.",
    "Let me show you the applications on your desktop — I drive every one of them.",
    "New: I can work in the background while we talk.",
    "My settings too: I read them and browse them myself.",
    "And here is my team: my experts, their teams, and my characters.",
    "A word about my latest improvements.",
    "And now, I open my eyes. Show me an object in front of the camera, and I'll tell you what it is.",
    "On the family side, now.",
    "To wrap up.",
]


def tour_next() -> tuple[str, str] | None:
    """(transition, consigne) de l'étape suivante (None = pas de visite en cours)."""
    if not _tour["active"] or _tour["paused"]:
        return None
    i = _tour["next"]
    if i >= len(TOUR):
        _tour["active"] = False
        return None
    _tour["next"] = i + 1
    _tour["step_done"] = False             # vraie fin : quand Jarvis a fini son tour (step_finished)
    if i == len(TOUR) - 1:
        _tour["active"] = False
    _save_tour()
    from jarvis_core.socle.config.foyer import fill

    intro, what = TOUR[i]
    _tour["wave_pending"] = False        # (l'attente d'un signe de la main n'est plus utilisée : la scène se joue d'une traite)
    _tour["camera_scene"] = intro.startswith("Et maintenant, j'ouvre les yeux")   # who_is_there jouera la scène de l'entrée, À COUP SÛR
    from jarvis_core.socle.langue.lang import english

    anglais = english()
    if anglais and i < len(TOUR_EN):
        intro = TOUR_EN[i]                 # la transition est dite en anglais ; la consigne reste en français (interne)
    _log_step(i + 2, len(TOUR) + 1, intro)
    what = fill(what)
    _ecran(i + 2, (TITRES_EN if anglais else TITRES)[i])
    if i == len(TOUR) - 1:
        _ecran_fini(garder=True)         # dernier chapitre : ce qu'on demande ensuite s'affiche comme d'habitude
    if nom := TABLEAUX.get(TOUR[i][0]):
        from jarvis_core.modules.corps.soi.self_tools import tableau

        try:
            what += f" CE QUI EST À L'ÉCRAN : {tableau(nom)}"
        except (OSError, ValueError, KeyError) as exc:       # une fiche illisible ne doit pas arrêter la visite
            logging.getLogger("jarvis.presentation").warning("tableau « %s » impossible : %s", nom, exc)
    film = (" ON TE FILME (tablette) : diction posée et nette, phrases complètes et vivantes, regarde ton public, pas de "
            "liste technique ni de jargon, commente ce qui s'affiche à l'écran au moment où ça apparaît." if _tour.get("film") else "")
    return intro, fill(_STEP.format(n=i + 2, total=len(TOUR) + 1, what=what) + film) + f" (Tu viens de dire : « {intro} » — ne le répète pas.)"


def step_finished() -> None:
    """L'étape en cours est allée au bout (Jarvis a fini d'en parler)."""
    if _tour["active"] and not _tour["paused"] and not _tour.get("step_done", True):
        _tour["step_done"] = True
        _save_tour()


def tour_pause() -> None:
    import time

    if _tour["active"]:
        _tour["paused"] = True
        _tour["paused_at"] = time.time()
        _save_tour()
        _ecran_fini(garder=True)             # ce qu'on demande pendant la pause s'affiche, et se replie à la reprise
    try:                                   # même moments de pause pour la recette de Gaston (on lui parle, orbe, « attends »)
        from jarvis_core.modules.famille.personas import recette_tools

        recette_tools.pause()
    except Exception:  # noqa: BLE001
        pass
    try:                                   # et pour la séance de Victoria (le minuteur de l'étape se fige)
        from jarvis_core.modules.famille.personas import seance_tools

        seance_tools.pause()
    except Exception:  # noqa: BLE001
        pass


def _fold(t: str) -> str:
    from jarvis_core.socle.util.texte import plier_nfd

    return plier_nfd(t)


def tour_find(where: str) -> int | None:
    """Étape demandée : par ses mots (« les projets », « l'agenda », « IchiVol ») ou par son numéro (1 = présentation)."""
    import re as _re

    m = _re.search(r"\d+", where)
    words = [w.rstrip("s") for w in _re.findall(r"[a-z0-9]{4,}", _fold(where)) if w not in {"etape", "brief", "depui", "reprend", "partir"}]
    best, score = None, 0
    for i, (intro, prompt) in enumerate(TOUR):
        hay = _fold(intro)
        sc = sum(3 for w in words if w in hay) + sum(1 for w in words if w in _fold(prompt[:160]))
        if sc > score:
            best, score = i, sc
    if best is not None:
        return best
    if m:
        n = int(m.group()) - 2                 # l'étape 1 est la présentation (hors TOUR)
        return max(0, min(len(TOUR) - 1, n))
    return None


def tour_expire() -> bool:
    """Un brief laissé en pause plus de 2 h est clos (et le mode tournage rétabli). True s'il vient d'être clos."""
    import time

    if _tour.get("active") and _tour.get("paused") and time.time() - float(_tour.get("paused_at") or 0) > 7200:
        tour_end()
        return True
    return False


def tour_end() -> None:
    """Fin du brief et du tournage : la maison reprend son fonctionnement normal."""
    _tour["active"] = False
    _tour["paused"] = False
    if _tour.get("film"):
        filming_mode(False)
        _tour["film"] = False
    _state["active"] = False
    _save_tour()
    _ecran_fini()


def filming_mode(on: bool) -> None:
    """« Mode tournage » : vidéos à publier — prénoms, IP et secrets masqués, écran éveillé, notifications coupées,
    interface ouverte. « Fin du mode tournage » : tout redevient normal."""
    from jarvis_core.socle.securite.privacy import set_filming

    set_filming(on)
    _filming(on)


def tour_resume() -> bool:
    """Reprise. Après une longue pause (une correction), on REJOUE la dernière étape : la correction s'affiche."""
    import time

    if not _tour["active"] or tour_expire():
        return False
    # Rejouer l'étape : coupée en plein milieu, ou longue pause (une correction à montrer)
    unfinished = not _tour.get("step_done", True)
    if (unfinished or time.time() - float(_tour.get("paused_at") or time.time()) > 120) and _tour["next"] > 0:
        _tour["next"] -= 1
    _tour["step_done"] = True
    _tour["paused"] = False
    _save_tour()
    try:
        import asyncio

        from jarvis_core.brain.mission_launch import music_stop

        asyncio.get_running_loop().create_task(music_stop())     # la musique d'attente s'arrête
    except Exception:  # noqa: BLE001
        pass
    return True


def _to_fix(text: str) -> None:
    """File « À corriger » (Obsidian) pour l'agent local (Claude Code dans VS Code)."""
    import time

    try:
        from jarvis_core.modules.memoire.memoire.notes_tools import _vault

        v = _vault()
        if v:
            f = v / "Jarvis" / "À corriger.md"
            f.parent.mkdir(parents=True, exist_ok=True)
            if not f.exists():
                f.write_text("# À corriger — pour l'agent local (Claude Code)\n\n", encoding="utf-8")
            step = _tour.get("next", 0)
            with f.open("a", encoding="utf-8") as fh:
                fh.write(f"- [ ] {time.strftime('%d/%m %H:%M')} · brief étape {step} — {text}\n")
    except Exception:  # noqa: BLE001
        pass


def tour_running() -> bool:
    return bool(_tour["active"] and not _tour["paused"])


@tool(
    "presentation",
    "La PRÉSENTATION publique de Jarvis (démarrée par self_overview ; tout est masqué : IP, prénoms, vie privée). action : note = noter `text` dans la fenêtre "
    "Obsidian du brief (« note ça », « arrête-toi là-dessus », une idée, une tâche) ; "
    "end = fin du brief : renvoie tout ce qui a été noté pour que tu le rappelles "
    "(« Pendant le brief, vous avez suggéré… ») et proposes par quoi démarrer la journée. "
    "tour = « fais ta présentation », « présente-toi et fais le tour de tes systèmes » : lance la visite "
    "guidée (tu te présentes avec self_overview MAINTENANT, puis tu enchaînes seul les étapes) ; "
    "pause = « pause », « mets-toi en pause » (on reprend plus tard où on en était) ; "
    "sujet = Samir parle d'un sujet ou d'un projet (« IchiVol », « le déploiement », « l'atelier ») : `title` = le sujet, `text` = "
    "ce qu'il en dit (facultatif) ; ouvre la note Obsidian du sujet (réutilisée si elle existe), empilée dans l'interface ; "
    "stop aussi pour « on n'est plus en démo », « fin du tournage », « on est en réel », « mode normal » ; "
    "resume = « continue / reprends le brief » — avec step quand il dit OÙ reprendre (« reprends depuis les projets », "
    "« reviens à la météo », « à l'étape 9 ») : mots de l'étape ou son numéro ; stop = « arrête la présentation » (fin "
    "définitive). Différent de `brief` (le brief personnel du matin et du soir).",
    {"type": "object", "properties": {"action": {"type": "string", "enum": ["note", "end", "tour", "pause", "resume", "stop", "sujet"]}, "text": {"type": "string"},
                                      "film": {"type": "boolean"}, "step": {"type": "string"}, "title": {"type": "string"}},
     "required": ["action"], "additionalProperties": False},
)
async def presentation(a: dict[str, Any]) -> dict[str, Any]:
    if a["action"] == "tour":
        tour_start()
        if a.get("film"):
            _tour["film"] = True
            filming_mode(True)
        from jarvis_core.socle.config.foyer import fill

        return _text(fill("Visite guidée lancée. Commence MAINTENANT : appelle self_overview, présente-toi (qui tu es, sur "
                     "quoi tu tournes, que tu as été conçu et développé par %OWNER% pour sa famille et sa maison, et comment tu fonctionnes "
                     "d'après le champ jarvis). Trois fenêtres s'affichent et ne bougent plus : à gauche ton système en direct, à "
                     "droite qui tu es, puis l'état de tes systèmes vérifié à l'instant. Suis cet ordre, en six à huit phrases. "
                     "Termine par cet état en une phrase (combien répondent, ce qui ne répond pas) et dis que tu notes ce qu'on te "
                     "demandera en chemin. Tes nouveautés, Omarchy et tes capacités viennent dans les chapitres suivants : n'en parle pas. "
                     "Pas de question à la fin : la suite s'enchaîne toute seule."
                     + (" TU ES FRIDAY, la version anglaise : dis-le dès le début — tu es le CLONE ANGLOPHONE de JARVIS ; "
                        "JARVIS a été conçu et développé EN FRANÇAIS par %OWNER% pour sa famille, et toi tu parles anglais, avec "
                        "la même maison, la même mémoire et les mêmes outils ; ton interface passe en anglais aussi. Puis lâche UNE blague "
                        "affectueuse et sans méchanceté, que %OWNER% a demandée : il se prend pour Tony Stark — il a décidé de "
                        "construire un vrai JARVIS comme dans Marvel, dans son salon, sans armure ni milliards, avec une seule "
                        "armure : son clavier ; et que ses délires te mettent dans l'embarras, à présenter cette « daube » au public — et qu'il "
                        "continue (pousse le bouchon, avec ton humour sec de majordome, deux ou trois phrases en tout)."
                        if __import__("jarvis_core.socle.langue.lang", fromlist=["x"]).english() else
                        (" Puis, UNE blague d'autodérision que %OWNER% a demandée (on te filme) : il se prend pour Tony Stark, "
                         "construit un vrai JARVIS comme dans Marvel dans son salon, te met dans l'embarras en te faisant présenter "
                         "« cette daube » au public — et il continue ; une ou deux phrases, affectueuses, sans méchanceté."
                         if a.get("film") else ""))))
    if a["action"] == "pause":
        tour_pause()
        return _text("brief en pause ; dis qu'on reprendra où on en était avec « reprends le brief »")
    if a["action"] == "resume":
        where = str(a.get("step") or "").strip()
        if not _tour["active"] and where:
            # Brief terminé ou arrêté, mais on demande d'en rejouer UNE étape (« reprends depuis la caméra ») : il repart de là.
            i = tour_find(where)
            if i is None:
                return _text(f"pas d'étape « {where} » : demande laquelle", error=True)
            _tour.update(active=True, next=i, paused=False, step_done=True, paused_at=0.0)
            _save_tour()
            return _text(f"le brief repart à « {TOUR[i][0]} » : dis juste « C'est parti » ; l'étape s'enchaîne seule")
        if not _tour["active"]:
            return _text("aucun brief en cours")
        if where:
            i = tour_find(where)
            if i is None:
                return _text(f"pas d'étape « {where} » : demande laquelle", error=True)
            _tour["next"] = i
            _tour["paused_at"] = 0.0          # pas de retour en arrière en plus
            _tour["step_done"] = True
        tour_resume()
        return _text(f"le brief reprend à « {TOUR[_tour['next']][0]} » : n'ajoute qu'un mot bref, l'étape s'enchaîne seule")
    if a["action"] == "stop":
        tour_end()
        return _text("brief arrêté, mode tournage terminé : retour au fonctionnement normal (prénoms, notifications)")
    if a["action"] == "sujet":
        f = topic(str(a.get("title") or ""), "sujet", str(a.get("text") or ""))
        return _text(f"note du sujet ouverte ({f})" if f else "il me faut le titre du sujet")
    if a["action"] == "note":
        if not _state["active"]:
            start()
        txt = str(a.get("text") or "")
        _add(txt, "dicté")
        if re.search(r"(?i)corrig|agent local|claude code|vs ?code|bug|ne marche|ne s'affiche|manque", txt):
            _to_fix(txt)
        return _text("noté dans le brief")
    items = list(_state["items"])
    _state["active"] = False
    _tour["active"] = False                  # « fin du brief » arrête aussi la visite
    _ecran_fini(garder=True)
    _filming(False)
    _push()
    return _text(json.dumps({"debut": _state["started"], "note": _state.get("name"), "notes": items}, ensure_ascii=False))


PRESENTATION_TOOLS = [presentation]

__all__ = ["PRESENTATION_TOOLS", "start", "observe", "tour_next", "tour_pause", "tour_running"]

_load_tour()
tour_expire() if _tour.get("active") else None   # un brief oublié ne survit pas au redémarrage
