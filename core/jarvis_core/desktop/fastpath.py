"""Commandes instantanées : les ordres simples s'exécutent sans passer par l'IA.

Une phrase reconnue ici part directement vers l'outil (mêmes fonctions que
celles de l'agent, mêmes garde-fous) et Jarvis répond d'un mot. Tout ce qui
n'est pas reconnu avec certitude retombe sur le cerveau — jamais de
devinette : une règle ne s'applique que si la phrase ENTIÈRE lui correspond.
"""
from __future__ import annotations

import logging
import re
from datetime import datetime
from typing import Any, Awaitable, Callable
from jarvis_core.socle.util.texte import plier

logger = logging.getLogger("jarvis.fastpath")

_POLITE = re.compile(
    r"^(?:(?:hey |ok |dis )?jarvis\W*)?(?:(?:est-ce que )?tu peux |peux-tu |pourrais-tu |je veux que tu )?|"
    r"\W*(?:s'il te plait|s'il vous plait|stp|svp|merci|jarvis)\W*$"
)


def _fold(text: str) -> str:
    t = plier(text)
    t = re.sub(r"[^\w' -]", " ", t)
    t = re.sub(r"\s+", " ", t).strip()
    prev = None
    while prev != t:  # « jarvis tu peux … s'il te plaît » → « … »
        prev, t = t, _POLITE.sub("", t).strip()
    return t


Handler = Callable[[re.Match[str]], Awaitable[str | None]]


# Branché par l'agent : chaque outil appelé ici allume aussi l'interface.
on_tool: Callable[[str, dict[str, Any]], None] | None = None
on_result: Callable[[str, str], None] | None = None


class ModuleCoupe(Exception):
    """L'outil d'une commande instantanée appartient à un module coupé dans les Paramètres : Jarvis le dit d'un mot."""


def _garde(nom: str) -> None:
    """Interrupteur du module (registre `socle/registre/modules.py`, jarvis.toml `[modules]`), vérifié avant tout geste."""
    from jarvis_core.socle.registre.modules import decision

    d = decision(nom)
    if not d.actif:
        from jarvis_core.socle.registre.modules import module

        m = module(d.module or "")
        raise ModuleCoupe(f"Le module {m.nom if m else d.module} est coupé dans les Paramètres.")


async def _call(tool: Any, args: dict[str, Any]) -> tuple[bool, str]:
    _garde(tool.name)
    if on_tool is not None:
        on_tool(tool.name, args)
    r = await tool.handler(args)
    text = "".join(c.get("text", "") for c in r.get("content", []))
    if on_result is not None:
        on_result(tool.name, text)
    return not r.get("is_error"), text


def _rules() -> list[tuple[re.Pattern[str], Handler]]:
    from jarvis_core.modules.bureau.mains import desktop_plus_tools as dp
    from ..brain import omarchy_tools as ot
    from jarvis_core.modules.corps.son.sound_tools import sound

    async def media(action: str, said: str) -> str:
        from jarvis_core.modules.corps.soi import presentation

        # Pendant un brief, « pause » / « reprends » pilotent le brief, pas la musique.
        if presentation._tour["active"]:
            if action == "pause":
                presentation.tour_pause()
                return "Brief en pause. Dites « reprends » quand vous voulez."
            if action == "play" and presentation._tour["paused"]:
                presentation.tour_resume()
                return "On reprend."
        await _call(sound, {"action": action})
        return said

    async def vol_level(m: re.Match[str]) -> str:
        n = max(0, min(100, int(m.group("n"))))
        await _call(sound, {"action": "volume", "level": n})
        return f"Volume à {n}."

    async def vol_delta(d: int) -> str:
        await _call(sound, {"action": "volume", "delta": d})
        return "C'est fait."

    async def window(action: str, said: str, **extra: Any) -> str | None:
        ok, _ = await _call(dp.window, {"action": action, **extra})
        return said if ok else None

    async def workspace(m: re.Match[str]) -> str | None:
        n = int(m.group("n"))
        if not 1 <= n <= 10:
            return None
        return await window("workspace", f"Bureau {n}.", workspace=n)

    async def move_ws(m: re.Match[str]) -> str | None:
        n = int(m.group("n"))
        if not 1 <= n <= 10:
            return None
        return await window("move", f"Envoyée sur le bureau {n}.", workspace=n)

    async def open_app(m: re.Match[str]) -> str | None:
        name = m.group("app").strip()
        entries = ot._desktop_entries()
        want = name.lower()
        hit = next((n for _, n in entries if _fold(n) == want), None) or next(
            (n for _, n in entries if _fold(n).startswith(want) and len(want) >= 3), None
        )
        if hit is None:
            return None  # « lance Avatar » = Plex, pas une appli : au cerveau
        ok, _ = await _call(ot.open_app, {"name": hit})
        return f"J'ouvre {hit}." if ok else None

    async def house(m: re.Match[str]) -> str | None:
        from jarvis_core.modules.maison.home_assistant.house_tools import house_command

        ok, text = await _call(house_command, {"phrase": m.group(0)})
        return "C'est fait." if ok and '"ok": true' in text else None

    async def tv(m: re.Match[str]) -> str | None:
        from jarvis_core.modules.maison.cinema.tv_tools import launch

        room = "chambre" if "chambre" in m.group(0) else "salon"
        _garde("tv_app")                                  # appel direct (pas par _call) : l'interrupteur d'abord
        ok, text = await launch(m.group("app"), room)
        if on_tool:
            on_tool("tv_app", {"app": m.group("app"), "room": room})
        return text[0].upper() + text[1:] + "."           # réussite ou échec, la box a été interrogée : on le dit

    async def plex_episode(m: re.Match[str]) -> str | None:
        from jarvis_core.modules.maison.home_assistant.house_tools import plex_play

        room = m.group("room") or "salon"
        if on_tool:
            on_tool("plex_play", {"title": m.group("title"), "room": room})
        ok, text = await _call(plex_play, {"title": m.group("title"), "room": room})
        if not ok or '"ok": false' in text:
            return None                                  # le cerveau reprend et explique
        return f"Je lance {m.group('title')} sur la télé du {room}."

    async def music_off(_: re.Match[str]) -> str:
        from jarvis_core.modules.corps.son.sound_tools import silence

        stopped = await silence()
        if not stopped:
            return "Rien ne joue sur le PC. C'est peut-être la télé du salon ?"
        if stopped == ["la bande-son de Mission Dev"]:
            return "§mission_dev_music_stop"          # réplique préenregistrée
        return "J'ai coupé " + " et ".join(stopped) + "."

    async def iron_music(_: re.Match[str]) -> str | None:
        from ..brain import mission_launch
        from jarvis_core.modules.dev.sessions import studio_tools

        kind = "work" if studio_tools._jobs else "launch"
        if not await mission_launch.music_start(kind):
            return None
        return "La bande-son d'Iron Man, monsieur." if kind == "launch" else "§mission_dev_music_work"

    async def music_on(_: re.Match[str]) -> str | None:
        from ..brain import mission_launch
        from jarvis_core.modules.corps.soi import presentation
        from jarvis_core.modules.dev.sessions import studio_tools

        if presentation._tour.get("active") and presentation._tour.get("paused"):
            await mission_launch.music_start("work")         # pause du brief (correction) : musique d'attente
            return "§mission_dev_music_work"
        if not studio_tools._jobs:
            return None                                # pas de chantier : « relance la musique » = lecteur du bureau
        await mission_launch.music_start()
        return "§mission_dev_music_resume"

    async def music_where(_: re.Match[str]) -> str:
        from jarvis_core.modules.corps.son.sound_tools import sources

        now = await sources()
        return ("Ça vient de " + " et de ".join(now) + ".") if now else "Rien ne joue sur le PC. Peut-être la télé du salon ?"

    async def movie(state: str) -> str:
        await _call(dp.movie_mode, {"state": state})
        return "Mode film activé." if state == "on" else "Mode film désactivé."

    async def omarchy(args: str, said: str) -> str:
        from jarvis_core.modules.bureau.omarchy.computer_tools import omarchy_run

        await _call(omarchy_run, {"command": args})
        return said

    async def hour(_: re.Match[str]) -> str:
        now = datetime.now()
        return f"Il est {now.hour} heures {now.minute:02d}." if now.minute else f"Il est {now.hour} heures."

    async def persona_on(m: re.Match[str]) -> str | None:
        from jarvis_core.modules.famille.personas import personas as P

        k = P.find_persona(m.group("p"))
        if k is None:
            return None
        p = P.set_persona(k)
        from jarvis_core.socle.util import ui_hook

        if ui_hook.emit:  # un personnage a son décor : l'interface s'ouvre
            ui_hook.emit({"t": "ui_cmd", "cmd": "open"})
        return f"Bonjour, ici {p['name']}. Je vous écoute."

    async def brief_hold(_: re.Match[str]) -> str | None:
        from jarvis_core.modules.corps.soi import presentation

        if not presentation._tour["active"]:
            return None                      # pas de brief : la phrase suit son chemin
        presentation.tour_pause()
        return "Je m'arrête. Dites « reprends » quand vous voulez."

    async def brief_resume(_: re.Match[str]) -> str | None:
        from jarvis_core.modules.corps.soi import presentation

        if not presentation.tour_resume():
            return None          # pas de brief en cours : le cerveau répond
        return "On reprend."

    async def brief_goto(m: re.Match[str]) -> str | None:
        from jarvis_core.modules.corps.soi import presentation

        if not presentation._tour["active"]:
            return None
        i = presentation.tour_find(m.group("w"))
        if i is None:
            return None              # le cerveau demande laquelle
        presentation._tour["next"] = i
        presentation._tour["paused_at"] = 0.0
        presentation._tour["step_done"] = True       # l'étape visée est jouée telle quelle, sans retour en arrière
        presentation.tour_resume()
        return "On reprend là."

    async def filming_on(_: re.Match[str]) -> str:
        from jarvis_core.modules.corps.soi import presentation

        presentation.filming_mode(True)
        return "Mode tournage activé : je tais les prénoms, les adresses et les secrets. Dites « fin du mode tournage » quand c'est fini."

    async def filming_off(_: re.Match[str]) -> str:
        """« Retour en mode normal » : Jarvis redevient le patron — français, sa voix à lui seule, brief arrêté, plus aucun masquage
        (IP, visages, prénoms de la famille) ; seules les clés et mots de passe restent toujours masqués."""
        from jarvis_core.socle.langue import lang
        from jarvis_core.socle.securite import privacy
        from jarvis_core.modules.famille.personas import personas as P
        from jarvis_core.modules.corps.soi import presentation

        if presentation._tour.get("active"):
            presentation.tour_end()
        else:
            presentation.filming_mode(False)
        privacy.set_filming(False)
        privacy.set_camera_masked(False)
        lang.set("fr")                           # Friday (voix anglaise) n'existe que pour les utilisateurs anglophones
        P.set_persona(None)                      # aucune autre voix : ni personnage ni Friday
        P.set_speaker(None)
        return "Retour en mode normal : Jarvis reprend la main, en français, sans masquage."

    async def text_mode(on: bool) -> str:
        from ..voice.manager import set_text_only

        set_text_only(on)
        return ("Mode texte : je réponds par écrit, sans voix." if on else "Voix rétablie.")

    async def chantier_devant(_: re.Match[str]) -> str:
        from jarvis_core.socle.util import ui_hook

        ui_hook.show("focus", cible="chantier")       # l'interface ramène le chantier au premier plan (dock → devant)
        return "Voici le chantier."

    async def standby(_: re.Match[str]) -> str:
        from jarvis_core.socle.util import ui_hook

        if ui_hook.standby:
            ui_hook.standby()                     # micro ouvert : seul « Jarvis » le réveille
        return "En veille. Dites Jarvis pour me réveiller."

    async def ui_close(_: re.Match[str]) -> str:
        from jarvis_core.socle.util import ui_hook

        if ui_hook.emit:
            ui_hook.emit({"t": "ui_cmd", "cmd": "close"})
        return "Retour au bureau."

    async def ui_open(_: re.Match[str]) -> str:
        from jarvis_core.socle.util import ui_hook

        if ui_hook.emit:
            ui_hook.emit({"t": "ui_cmd", "cmd": "open"})
        return "Voilà l'interface."

    async def camera_mask(m: re.Match[str]) -> str:
        from jarvis_core.socle.securite import privacy
        from jarvis_core.socle.langue.lang import english

        on = bool(re.search(r"masque|cache|floute", m.group(0)))
        privacy.set_camera_masked(on)
        fr = "Caméra masquée dans le brief : aucune image de personne à l'écran." if on else "Caméra visible : je montre ce que je vois."
        en = "Camera hidden in the brief: no image of any person on screen." if on else "Camera visible: I show what I see."
        return en if english() else fr

    async def humour_level(m: re.Match[str]) -> str:
        from jarvis_core.modules.corps.soi import humour
        from jarvis_core.socle.langue.lang import english

        txt = m.group(0)
        order = ["off", "rare", "dose", "joueur"]
        cur = order.index(humour.get())
        if re.search(r"serieux|sans humour|fini les blagues|arrete (?:les |tes )?(?:blagues|ironie)|stop (?:l')?humour|no jokes|serious", txt):
            new = "off"
        elif re.search(r"plus d'humour|plus de blagues|plus joueur|more (?:humou?r|jokes)|plus d'ironie", txt):
            new = order[min(cur + 1, 3)]
        elif re.search(r"moins d'humour|moins de blagues|moins joueur|less (?:humou?r|jokes)|moins d'ironie", txt):
            new = order[max(cur - 1, 1)]
        else:
            new = "dose"                                   # « mode humour » : le dosage normal
        humour.set(new)
        fr = {"off": "Mode sérieux : plus de blagues.", "rare": "Humour rare : une pointe de temps en temps.",
              "dose": "Humour dosé, comme convenu.", "joueur": "Humour joueur : je me lâche un peu plus."}
        en = {"off": "Serious mode: no more jokes.", "rare": "Rare humour: a quip now and then.",
              "dose": "Humour at the usual dose.", "joueur": "Playful mode: I'll let myself go a little more."}
        return (en if english() else fr)[new]

    async def friday_on(m: re.Match[str]) -> str | None:
        """« Appelle Friday » : Jarvis passe en anglais (voix, interface, brief) jusqu'à « reviens Jarvis »."""
        from jarvis_core.modules.famille.personas import personas as P
        from jarvis_core.socle.langue import lang

        if P.active_persona() is not None:
            P.set_persona(None)               # Friday remplace le personnage en cours, sa voix comprise
        lang.set("en")
        try:
            from jarvis_core.socle.util import ui_hook as _uh

            _uh.warm_translations and _uh.warm_translations()      # répliques du cache vocal traduites d'avance
        except Exception:  # noqa: BLE001
            pass
        rest = (m.groupdict().get("rest") or "").strip()
        if rest:
            return None                       # « Friday, fais le brief complet » : la suite est traitée en anglais par le cerveau
        return "Friday online, sir. I'm the English-language clone of Jarvis, who was built in French. Same house, same memory. What can I do for you?"

    async def friday_off(_: re.Match[str]) -> str | None:
        from jarvis_core.socle.langue import lang

        if not lang.english():
            return None                       # pas en mode Friday : « reviens » garde son sens habituel
        bare = not re.search(r"francais|french", _fold(_RAW))
        if bare and "jarvis" not in _RAW.lower():
            return None                       # un « reviens » lancé dans la pièce ne ramène pas en français : il faut « reviens Jarvis »
        from jarvis_core.modules.famille.personas import personas as P

        P.set_persona(None)                   # Friday appelée par l'outil persona est un personnage : sa voix part avec elle
        lang.set("fr")
        return "Je suis de retour, monsieur."

    async def persona_off(_: re.Match[str]) -> str:
        from jarvis_core.modules.famille.personas import personas as P

        if P.active_persona() is None:          # pas de personnage : « reviens » = revenir à l'interface
            return await ui_open(_)
        P.set_persona(None)
        return "Je suis de retour, monsieur."

    async def cerveau_qui(_: re.Match[str]) -> str:
        """Vérité du Core : quel maillon répond vraiment (Grok peut se présenter comme Claude sinon)."""
        from jarvis_core.socle.moteur.moteur import cerveau_actif
        from jarvis_core.socle.langue.lang import tr
        c = cerveau_actif()
        return tr(f"Mon cerveau actif est {c['libelle']}.", f"My active brain is {c['libelle']}.")

    async def visage(m: re.Match[str]) -> str | None:
        from jarvis_core.socle.util import ui_hook

        montrer = not m.group("non")
        if not ui_hook.show("visage", montrer=montrer):
            return None
        if ui_hook.emit and montrer:
            ui_hook.emit({"t": "ui_cmd", "cmd": "open"})
        return "Me voici." if montrer else "Je reprends ma forme."

    async def constellation(m: re.Match[str]) -> str | None:
        from jarvis_core.socle.util import ui_hook

        montrer = not m.group("non")
        if not ui_hook.show("constellation", montrer=montrer):
            return None
        if ui_hook.emit and montrer:
            ui_hook.emit({"t": "ui_cmd", "cmd": "open"})
        return "Voici ma constellation." if montrer else "Je la range."

    async def redemarrer(m: re.Match[str]) -> str | None:
        from . import cycle

        if m.groupdict().get("nu") is not None and "jarvis" not in _RAW.lower():
            return None                       # « redémarre » tout court, sans son nom : redémarrer quoi ? le cerveau demande

        return cycle.redemarrer()

    R = re.compile
    _CIBLE = r"(?:-?(?:moi|toi|nous|sur|au|a|vers|le|la|l'|ton|ta|mon|ma|les|du|de|en|mode|jarvis|s'il te plait|stp) ?){0,3}"
    return [
        # « corps », « cœur » : ce que la transcription entend souvent pour « Core » (22/12)
        (R(r"(?:jarvis,? )?(?:te redemarrer|te relancer|(?:redemarre[rz]?|relance[rz]?|reboote[rz]?)(?:[ -]toi|(?: (?:le|la|ton|ta|jarvis))* (?:core|corps|coeur|noyau|jarvis)|(?P<nu>)))(?: jarvis)?(?: s'il te plait| stp)?"), redemarrer),
        (R(r"(?:jarvis,? )?(?:(?:montre|affiche|ouvre|lance|relance|demarre|active|mets|fais voir)(?:-moi| moi)?|(?P<non>ferme|cache|range|enleve|quitte)) (?:l'|ton |ta |la |ma |sa )?(?:interface |mode )?(?:en |de la |de ta )?constell?ations?(?: jarvis)?(?: s'il te plait| stp)?"), constellation),
        (R(r"(?:jarvis,? |friday,? )?(?:(?:montre|affiche|mets|fais voir|montre-moi|affiche-moi) (?:moi )?ton visage|montre-toi|(?P<non>(?:cache|enleve|retire|range|masque) ton visage|(?:remets|reprends|redeviens|affiche|montre) (?:moi )?(?:ton |l'|en )?orbe))(?: s'il te plait| stp)?"), visage),
        (R(r"(?:jarvis,? |friday,? )?(?:(?:masque|cache|floute|demasque|montre|affiche|montre-moi|affiche-moi) (?:la |ma )?camera)"), camera_mask),
        (R(r"(?:jarvis,? |friday,? )?(?:(?:quel(?:le)? est ton|quel|c'est quoi ton|tu (?:tournes|es) sur quel) (?:cerveau|moteur|modele)(?: (?:actif|utilises-tu|tu utilises|as-tu|tu as|es-tu))?"
           r"|(?:which|what)(?: is your| active)? (?:brain|model|engine)(?: (?:are you(?: (?:on|using|running(?: on)?))?|do you use|is active))?"
           r"|(?:tu es|es-tu|tu tournes sur|are you|are you running on) (?:claude|grok|mistral)(?: (?:ou|or) (?:claude|grok|mistral))?) ?\??"), cerveau_qui),
        (R(r"(?:jarvis,? |friday,? )?(?:mode (?:serieux|humour|ironie)|(?:plus|moins) d'(?:humour|ironie)|(?:plus|moins) de blagues|(?:plus|moins) joueur|sois serieux|sans humour|fini les blagues|arrete (?:les |tes )?blagues|arrete l'ironie|no jokes|more (?:humou?r|jokes)|less (?:humou?r|jokes)|be serious)"), humour_level),
        # Friday (Jarvis en anglais) : appeler / rendre la main
        (R(r"(?:reviens|retour|reprends? la main|rends-moi la main)|(?:repasse|passe|parle|mets-toi|bascule) (?:en|au) francais|speak french|back to"), friday_off),
        (R(r"(?:jarvis,? )?(?:(?:appelle|passe|mets|donne|lance|fais venir|je veux|va chercher)(?:-moi| moi)? (?:le |la )?friday|(?:passe|parle|mets-toi|repasse|bascule) en anglais|speak english)|(?:hey |ok )?friday(?:,? (?P<rest>.+))?"), friday_on),
        # Brief : s'arrêter (« attends », « stop »…) ; reprendre là où on s'était arrêté
        (R(r"attends?|attendez|stop|tais-toi|silence|fin du brief|arrete(?:-toi| le brief)?"), brief_hold),
        # Hors brief : « stop » = Jarvis se tait (la coupure a déjà eu lieu), simple accusé
        (R(r"stop|tais-toi|chut|silence|ca suffit|arrete(?:-toi)?|stop jarvis"), lambda m: _quiet()),
        (R(r"(?:jarvis,? )?(?:fin du|fin de|arrete le|stop au|termine le|sors du|quitte le) (?:mode )?tournage|(?:repasse |reviens |retour )?(?:en |au )?mode normal|on (?:est|repasse) en (?:reel|mode normal)|on n'est plus en (?:demo|tournage|mode demo)"), filming_off),
        (R(r"(?:jarvis,? )?(?:active |passe en |mets-toi en |lance le |on passe en )?mode tournage|on tourne|je vais (?:te )?filmer"), filming_on),
        (R(r"(?:.*\b(?:dit|demande) de )?(?:on )?(?:reprendre|reprends?|continuer?|poursuis|reviens|revenir|retourne|repars|recommencer?)(?: le brief| au brief)?(?: depuis| a partir de| a| aux?| sur| par)(?: l'etape| l etape)? (?P<w>.+)"), brief_goto),
        (R(r"(?:on )?(?:reprends?|continue|poursuis|reprend)(?: le brief| la suite)?|la suite"), brief_resume),
        # Épisode précis : « lance Farscape saison 1 épisode 1 (sur la télé du salon) »
        (R(r"(?:(?:tu )?(?:peux )?(?:mets?|met|mettre|lance|lancer|joue|passe|regarder?)(?:-moi| moi)? )"
           r"(?P<title>.+? (?:saison|s) ?\d{1,2},? ?(?:episode|e) ?\d{1,3})"
           r"(?: (?:sur|dans) (?:la )?(?:tele|tv|television)?(?: ?(?:du|de la|le|la))? ?(?P<room>salon|chambre))?(?: s'il te plait| stp)?"), plex_episode),
        # Applis télé : « mets Netflix sur la télé du salon », « lance Prime dans la chambre »
        (R(r"(?:(?:tu )?(?:peux )?(?:mets?|met|mettre|lance|lancer|ouvre|ouvrir|demarre|allume|passe)(?:-moi| moi)? )?(?:l'appli |l'application )?"
           r"(?P<app>netflix|prime(?: video)?|amazon(?: prime)?(?: video)?|disney\+?|canal\+?|oqee|free tv|molotov)"
           r"(?: (?:sur|dans|a) (?:la )?(?:tele|tv|television)?(?: ?(?:du|de la|le|la))? ?(?:salon|chambre)?)?(?: s'il te plait| stp)?"), tv),
        (R(r"(?:(?:tu )?(?:peux )?(?:mets?|met|mettre|lance|lancer|ouvre|ouvrir|demarre|passe)(?:-moi| moi)? )(?:l'appli |l'application )?"
           r"(?P<app>plex|youtube|spotify|twitch|arte|france ?tv)"
           r" (?:sur|dans) (?:la )?(?:(?:tele|tv|television)(?: ?(?:du|de la))? ?(?:salon|chambre)?|salon|chambre)(?: s'il te plait| stp)?"), tv),
        # Bureaux virtuels (avant « bureau » = quitter l'interface)
        (R(r"(?:va|vas|passe|bascule) (?:sur |au )?(?:le )?bureau (?P<n>\d{1,2})"), workspace),
        (R(r"(?:envoie|mets|deplace) (?:la |cette )?fenetre (?:sur |au )?(?:le )?bureau (?P<n>\d{1,2})"), move_ws),
        # Interface plein écran : la quitter / l'ouvrir
        # L'interface ou le bureau doivent être le COMPLÉMENT du verbe (« ferme l'interface », « retour au bureau ») :
        # « affiche Home Assistant dans l'interface », « enlève Netflix de l'interface » ou « mets Kdenlive sur le bureau »
        # parlent d'une appli et vont au cerveau (seuls quelques petits mots sont tolérés entre le verbe et la cible).
        (R(r".*\b(?:mets?|met|passe|retour|retourne|revenir|reviens|mode|donne|switch|bascule|va|aller|ramene|remets?|montre)\b ?" + _CIBLE
           + r"(?:bureau|desktop)\b(?! ?\d)(?: ?(?:s'il te plait|stp|jarvis))?$"
           r"|.*\b(?:ferme|quitte|cache|sors?|sortir|enleve|eteins?|arrete)\b ?" + _CIBLE + r"(?:interface|hud)\b.*|.*\bsortir d'ici\b.*"), ui_close),
        (R(r".*\b(?:reviens|revenir|retourne|retour|remets?|reprends|rouvre|reouvre|ouvre|affiche|montre|lance|repasse|passe|bascule|active|allume)\b ?" + _CIBLE
           + r"(?:interface|hud)\b.*"
           r"|.*\bmode (?:interface|hud)\b.*|(?:reviens a l'ecran|affiche-toi|montre-toi|reapparais|active-toi|reveille-toi|allume-toi)(?: jarvis)?"), ui_open),
        # Interface : le chantier en cours revient au premier plan
        (R(r"(?:montre|affiche|remets?|ramene|reviens sur|retourne sur|bascule sur|passe sur)(?:-moi| moi)? (?:le |mon )?chantier(?: en cours)?"),
         chantier_devant),
        # Réponses en texte (aucune synthèse vocale payante) / retour de la voix
        (R(r"(?:passe en |active le )?mode (?:texte|ecrit)|reponds(?:-moi)? par ecrit|coupe ta voix|(?:arrete|sans) (?:de parler|la voix)"),
         lambda m: text_mode(True)),
        (R(r"(?:remets?|rallume|reactive) ta voix|mode (?:voix|vocal)|(?:tu peux )?(?:re)?parle(?:r)? (?:a nouveau|de nouveau)|fin du mode texte"),
         lambda m: text_mode(False)),
        # Veille : plus d'écoute de suite, le micro reste ouvert (jamais coupé)
        (R(r"(?:(?:tu peux )?(?:te )?(?:mets?|met|remets?|passe)[- ]toi en veille|en veille|mode veille|va dormir|dors|"
           r"laisse[- ]nous(?: tranquilles?)?|tais[- ]toi un (?:moment|peu))(?: s'il te plait| stp)?(?: jarvis)?"), standby),
        # Mode film (avant « mode <personnage> »)
        (R(r"(?:active le |lance le |passe en )?mode film"), lambda m: movie("on")),
        (R(r"(?:fin du|arrete le|desactive le|quitte le) mode film"), lambda m: movie("off")),
        # Personnages
        (R(r"(?:passe[- ]moi|appelle|donne[- ]moi|je veux parler (?:a|au|avec)|mode) (?P<p>(?:l'|le |la )?[\w' -]{3,30})"), persona_on),
        (R(r"(?:reviens|redeviens|retour)(?: jarvis)?|fin du personnage"), persona_off),   # « jarvis » final déjà retiré
        # Son du PC : tout couper / dire d'où il vient
        (R(r"(?:arrete|coupe|stoppe|stop|eteins|enleve)(?:-moi| moi)? (?:la |cette |le |ce )?(?:musique|chanson|son de la video|video|bande-son)(?: qui (?:tourne|joue))?(?: (?:sur|dans) (?:le pc|l'ordi|l'ordinateur))?"), music_off),
        (R(r"(?:jarvis,? )?(?:tu peux |peux-tu )?(?:relance|remets?|reprends?|rallume|mets|lance|joue)r?(?:-moi| moi| nous)? (?:la |une |de la |le )?(?:musique|bande-son|bande son|theme)(?: d'|d')? ?iron ?man.*"), iron_music),
        (R(r"(?:jarvis,? )?(?:tu peux |peux-tu )?(?:relance|remets?|reprends?|rallume|mets|lance|joue)r?(?:-moi| moi| nous)? (?:la |une |de la )?(?:bande-son|bande son)(?: du chantier| de travail| de mission dev)?.*"), iron_music),
        (R(r"(?:relance|remets?|reprends?|rallume|mets|lance)(?:-moi| moi)? (?:la |une |de la )?(?:musique|bande-son)(?: d'attente| de travail| d'accompagnement)?"), music_on),
        (R(r"(?:d'ou vient|c'est quoi|qu'est-ce que c'est que|qui joue) (?:la |cette |ce )?(?:musique|son|bruit|chanson)(?: qui (?:tourne|joue))?"), music_where),
        # Médias
        (R(r"(?:mets? )?(?:en )?pause|pause la (?:musique|video|lecture)"), lambda m: media("pause", "Pause.")),
        (R(r"(?:reprends?|relance|remets?) (?:la )?(?:musique|video|lecture)|play|lecture"), lambda m: media("play", "Lecture.")),
        (R(r"(?:chanson|morceau|piste|video) suivante?|suivant|next"), lambda m: media("next", "Suivant.")),
        (R(r"(?:chanson|morceau|piste|video) precedente?|precedent"), lambda m: media("previous", "Précédent.")),
        # Volume
        (R(r"(?:mets |regle )?(?:le )?(?:son|volume) (?:a|au) (?P<n>\d{1,3})(?: ?%| pour ?cent)?"), vol_level),
        (R(r"(?:monte|monter|augmente|augmenter) (?:le )?(?:son|volume)(?: un peu)?|plus fort"), lambda m: vol_delta(10)),
        (R(r"(?:baisse|baisser|diminue|diminuer) (?:le )?(?:son|volume)(?: un peu)?|moins fort"), lambda m: vol_delta(-10)),
        (R(r"coupe le son|mute|silence"), lambda m: _mute()),
        (R(r"remets? le son|unmute"), lambda m: _unmute()),
        # Fenêtres
        (R(r"(?:ferme|fermer) (?:la |cette )?fenetre|ferme ca"), lambda m: window("close", "Fermée.")),
        (R(r"(?:mets? (?:en |la fenetre en )?)?plein ecran"), lambda m: window("fullscreen", "Plein écran.")),
        (R(r"(?:reduis|cache|range) (?:la |cette )?fenetre|reduis"), lambda m: window("hide", "Rangée.")),
        # Bureau / système
        (R(r"(?:verrouille|bloque)(?: l'ecran| l'ordi| l'ordinateur| le pc| la session| ma session)?"), lambda m: omarchy("system lock", "Session verrouillée.")),
        (R(r"(?:change (?:le |de )?fond d'ecran|fond d'ecran suivant)"), lambda m: omarchy("theme bg next", "C'est fait.")),
        (R(r"(?:active la )?lumiere nocturne"), lambda m: _ipc("nightlight", "enable", "Lumière nocturne activée.")),
        (R(r"(?:desactive|coupe|eteins) la lumiere nocturne"), lambda m: _ipc("nightlight", "disable", "Lumière nocturne coupée.")),
        (R(r"quelle heure (?:est-il|il est)|il est quelle heure|l'heure"), hour),
        # Maison : l'adaptateur Home Assistant décide, sans IA ; refus → cerveau
        (R(r"(?:allume|allumer|eteins|eteint|eteindre|demarre|coupe) (?:la |le |les |l')?(?:tele|tv|television|apple tv|freebox|lumiere|lampe)\b.*"), house),
        # Applis : seulement si le nom correspond à une appli installée
        (R(r"(?:ouvre|ouvrir|lance|lancer|demarre) (?:moi )?(?:l'appli |l'application )?(?P<app>[\w .+-]{2,40})"), open_app),
    ]


async def _quiet() -> str:
    return "§ack_cancelled"            # « Action annulée. » / « J'annule. » (pack vocal)


async def _mute() -> str:
    from jarvis_core.modules.corps.son.sound_tools import sound

    await _call(sound, {"action": "volume", "mute": True})
    return "Son coupé."


async def _unmute() -> str:
    from jarvis_core.modules.corps.son.sound_tools import sound

    await _call(sound, {"action": "volume", "mute": False})
    return "Son rétabli."


async def _ipc(target: str, fn: str, said: str) -> str:
    from jarvis_core.modules.bureau.mains import desktop_plus_tools as dp

    await _call(dp.shell_plugin, {"target": target, "function": fn})
    return said


_RULES: list[tuple[re.Pattern[str], Handler]] | None = None


_RAW = ""
# « Friday » tel que la reconnaissance vocale l'entend en français : friday, frayday, fraiday, fraidé, fridé, fredé…
# « Friday » et ses transcriptions (fraiday, frayday, fridé) — pas « Frida », « Fredy », « frédé ».
_FRIDAY = re.compile(r"\bfr(?:ai|ay|ei|ey|i)d(?:ay|ai|ey|ei|e)\b")
# Bascule seulement sur un APPEL : phrase courte (« Friday ? », « hey Friday ») ou verbe d'appel. Une phrase où Friday
# est simplement nommé (« on avait mis Friday ton clone… ») ne change plus la langue.
_FRIDAY_CALL = re.compile(r"\b(?:appelle|appeler|passe|passer|mets|fais venir|lance|call|bring|switch|give me|talk to)\b")


async def try_fast(text: str) -> str | None:
    """Exécute la commande si elle est reconnue ; rend la réplique à dire, sinon None."""
    global _RULES, _RAW
    if _RULES is None:
        _RULES = _rules()
    _RAW = text                                       # la phrase d'origine (« reviens Jarvis » perd « Jarvis » une fois repliée)
    folded = _fold(text)
    if folded and _FRIDAY.search(folded) and (len(folded.split()) <= 4 or _FRIDAY_CALL.search(folded)):
        from jarvis_core.socle.langue import lang

        if not lang.english():
            from jarvis_core.modules.famille.personas import personas as P

            if P.active_persona() is not None:
                P.set_persona(None)                           # Friday remplace le personnage en cours
            lang.set("en")
            try:
                from jarvis_core.socle.util import ui_hook as _uh

                if _uh.warm_translations:
                    _uh.warm_translations()               # répliques du cache vocal traduites d'avance (arrière-plan)
            except Exception:  # noqa: BLE001
                pass
            rest = re.sub(r"\b(?:hey|he|eh|ok|jarvis|appelle|appeler|passe|mets|donne|lance|fais venir|peux|peut|tu|s'il|te|plait|moi|"
                          r"le|la|un|une|et|stp|friday|frayday|je|veux|va|chercher|please|vous|vite|maintenant)\b|[^\w ]|" + _FRIDAY.pattern, " ", folded)
            if len(rest.split()) <= 2:                    # juste un appel : il se présente
                return "Friday online, sir. I'm the English-language clone of Jarvis, who was built in French. Same house, same memory. What can I do for you?"
            return None                                   # appel + demande : Friday répond, en anglais, à la demande
    # « Là, tu me saoules. Jarvis, lance l'interface Constellation. » : l'ordre est dans la dernière phrase (22/12). Réservé à
    # ce qui le concerne lui (constellation, redémarrage) : ailleurs, le début de la phrase compte.
    fin = re.split(r"[.!?…]\s+", text.strip())[-1]
    fin = _fold(fin) if fin != text.strip() else ""
    for rx, handler in _RULES if fin and len(fin) <= 80 else ():
        if handler.__name__ in ("constellation", "redemarrer") and (m := rx.fullmatch(fin)) and (said := await handler(m)):
            logger.info("instantané · « %s » → %s", fin, said)
            return said
    if not folded or len(folded) > 80:
        return None
    for rx, handler in _RULES:
        m = rx.fullmatch(folded)
        if m is None:
            continue
        try:
            said = await handler(m)
        except ModuleCoupe as exc:                     # module coupé : on le dit, sans passer par le cerveau
            from jarvis_core.socle.langue.lang import english

            logger.info("instantané · « %s » → %s", folded, exc)
            return "That module is switched off in the settings." if english() else str(exc)
        except Exception as exc:  # noqa: BLE001 — en cas de doute, le cerveau reprend
            logger.warning("commande instantanée « %s » : %s", folded, exc)
            return None
        if said:
            from jarvis_core.socle.langue.lang import FAST_EN, english

            if english():
                said = FAST_EN.get(said, "Understood." if said.startswith("§") else said)
            logger.info("instantané · « %s » → %s", folded, said)
            return said or None
        # la règle a renoncé (ex. « lance Avatar » n'est pas une appli) : on essaie les suivantes
    return None
    return None
