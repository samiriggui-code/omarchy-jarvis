"""Routines programmées par le propriétaire (2/11, passation « discipline de Cindy » §1.5).

« Tous les lundis à 8 h, fais-moi le point sur IchiVol », « chaque soir à 22 h, dis-moi ce qui s'est passé » : une tâche
récurrente, dite en français, que Jarvis fait seul à l'heure dite. Repris du planificateur de Cindy (`cindy_scheduler` :
créer, mettre en pause, reprendre, lancer tout de suite, supprimer, crochet avant exécution, historique), avec les
mécanismes de Jarvis :

  - l'horaire dit en français est converti en expression `OnCalendar` de systemd (`horaire()`), relu à voix haute avant
    la création (accord `owner_gate`) et vérifié par `systemd-analyze calendar` ;
  - persistance : `~/.local/share/jarvis/routines/routines.json` et l'historique des exécutions `historique.jsonl`
    (`JARVIS_ROUTINES_DIR` pour les tests) ;
  - exécution : un minuteur systemd UTILISATEUR par routine (unités `jarvis-routine-<id>.timer/.service` dans
    `~/.config/systemd/user`, comme les rappels de `reminder_tools.py` mais récurrents : ils survivent au redémarrage du
    PC). À l'heure, `routine.sh <id>` demande au Core de la lancer (`POST /v1/routines/declencher`, en local seulement,
    jeton du salon) ; Core injoignable : notification du bureau, et c'est noté ;
  - crochet avant exécution (`avant_execution`) : une routine ne part pas pendant une présentation, le mode tournage, un
    appel, quand Jarvis est en veille ou en pleine conversation : elle attend (`JARVIS_ROUTINES_ATTENTE_S`, 15 min) puis
    elle est notée « reportée » ;
  - le travail est une MISSION (`missions.py`) : une session à part, en lecture seule (aucun outil critique, aucun envoi,
    aucune écriture). Si la tâche demande une action, la mission ne la fait pas : elle dit ce qu'il faudrait faire, et
    Jarvis demandera l'accord habituel au propriétaire ;
  - le rendu (`rendre`) : à la voix si le propriétaire est devant le PC, sinon sur son téléphone (ntfy), sinon gardé pour
    son retour (bus `evenements.py`, que le veilleur lui dira).

Ce module n'importe pas le SDK de Claude (la route du Core le charge) ; l'outil `routines` est dans `routines_tools.py`.
"""
from __future__ import annotations

import asyncio
import json
import logging
import os
import re
import secrets
import sys
import time
from dataclasses import asdict, dataclass, field, fields
from pathlib import Path
from typing import Any, Awaitable, Callable

from jarvis_core.socle.util._proc import _run
from jarvis_core.socle.util.texte import plier_ascii

logger = logging.getLogger("jarvis.routines")

ACTIVE, EN_PAUSE = "active", "en pause"
LANCEE, REPORTEE, TERMINEE, ECHOUEE, IGNOREE = "lancée", "reportée", "terminée", "échouée", "ignorée"
_TICK_S = 30.0

# Lanceur remplaçable par les tests : (argv) → (code, sortie). Jamais de vrai systemctl dans un test.
lancer_cmd: Callable[..., Awaitable[tuple[int, str]]] = _run


def dossier() -> Path:
    return Path(os.environ.get("JARVIS_ROUTINES_DIR") or Path.home() / ".local/share/jarvis/routines")


def dossier_unites() -> Path:
    return Path(os.environ.get("JARVIS_ROUTINES_UNITES") or Path.home() / ".config/systemd/user")


SCRIPT = Path.home() / ".local/share/jarvis/bin/routine.sh"
ENV_CORE = Path(__file__).resolve().parents[2] / ".env"     # core/.env : le jeton du salon pour joindre le Core
_SCRIPT_TEXT = """#!/usr/bin/env bash
# routine.sh <id> : le minuteur systemd d'une routine de Jarvis demande au Core de la lancer (brain/routines.py).
# Local seulement (127.0.0.1), avec le jeton du salon lu dans core/.env par l'unité (EnvironmentFile).
port="${JARVIS_SALON_INGEST_PORT:-8766}"
auth=()
[ -n "${JARVIS_SALON_TOKEN:-}" ] && auth=(-H "Authorization: Bearer ${JARVIS_SALON_TOKEN}")
if ! curl -fsS -m 20 -X POST -H "Content-Type: application/json" "${auth[@]}" \\
     --data "{\\"id\\": \\"$1\\"}" "http://127.0.0.1:${port}/v1/routines/declencher" >/dev/null; then
  notify-send -a Jarvis "Routine" "Jarvis n'a pas pu lancer la routine $1 : le Core ne répond pas."
  mkdir -p "$HOME/.local/share/jarvis/routines"
  printf '{"id": "%s", "quand": %s, "issue": "échouée", "detail": "Core injoignable"}\\n' "$1" "$(date +%s)" \\
    >> "$HOME/.local/share/jarvis/routines/historique.jsonl"
fi
"""


# ── L'horaire en français → OnCalendar ──────────────────────────────────────────────────────────────────────────────
JOURS = {"lundi": "Mon", "mardi": "Tue", "mercredi": "Wed", "jeudi": "Thu", "vendredi": "Fri", "samedi": "Sat",
         "dimanche": "Sun"}
_ORDRE = list(JOURS)
_PLURIEL = {f"{j}s": j for j in JOURS}
_ORDINAUX = {"premier": 1, "1er": 1, "deuxieme": 2, "second": 2, "troisieme": 3, "quatrieme": 4, "dernier": -1}


def _plie(t: str) -> str:
    t = plier_ascii(str(t or ""))
    return re.sub(r"\s+", " ", t.replace("’", "'").replace("-", " ")).strip()


def _heure_fr(h: int, m: int) -> str:
    return "midi" if (h, m) == (12, 0) else "minuit" if (h, m) == (0, 0) else f"{h} h" + (f" {m:02d}" if m else "")


def _heure(t: str) -> tuple[int, int] | None:
    """L'heure dite (« 8 h », « 22h30 », « 7 heures et demie », « midi », « 6 h du soir »), ou None."""
    if re.search(r"\bmidi\b", t):
        h, m = 12, 0
    elif re.search(r"\bminuit\b", t):
        h, m = 0, 0
    elif mt := re.search(r"\b(\d{1,2})\s*(?:h|heures?|:)\s*(\d{2})?\b", t):
        h, m = int(mt.group(1)), int(mt.group(2) or 0)
        if re.search(r"\b(?:du soir|de l'apres midi|pm)\b", t) and h < 12:
            h += 12
    else:
        return None
    if re.search(r"\bet demie?\b", t):
        m = 30
    elif re.search(r"\bet quart\b", t):
        m = 15
    elif re.search(r"\bmoins le quart\b", t):
        h, m = (h - 1) % 24, 45
    if not (0 <= h < 24 and 0 <= m < 60):
        return None
    return h, m


class HoraireIncompris(ValueError):
    """L'horaire dit n'a pas pu être converti : le message dit quoi préciser."""


def horaire(texte: str) -> tuple[str, str]:
    """« tous les lundis à 8 h » → ("Mon *-*-* 08:00:00", "tous les lundis à 8 h"). Lève HoraireIncompris."""
    t = _plie(texte)
    if not t:
        raise HoraireIncompris("il faut un horaire (« tous les lundis à 8 h », « chaque soir à 22 h »)")
    # Toutes les N heures / toutes les heures (sans heure précise).
    if mt := re.search(r"\btoutes les (\d{1,2}) heures\b", t):
        n = int(mt.group(1))
        if not 1 <= n <= 12:
            raise HoraireIncompris("toutes les 1 à 12 heures, pas plus")
        return f"*-*-* 00/{n}:00:00", f"toutes les {n} heures"
    if re.search(r"\btoutes les heures\b", t):
        return "*-*-* *:00:00", "toutes les heures"
    hm = _heure(t)
    if hm is None:
        if re.search(r"\b(?:chaque|tous les|le) matin", t):
            hm = (8, 0)
        elif re.search(r"\b(?:chaque|tous les|le) soir", t):
            hm = (20, 0)
        else:
            raise HoraireIncompris("à quelle heure ? (« à 8 h », « à 22 h 30 »)")
    h, m = hm
    quand = f"à {_heure_fr(h, m)}"
    heure = f"{h:02d}:{m:02d}:00"
    # Un jour du mois : « le 15 de chaque mois », « le 1er du mois », « chaque premier lundi du mois ».
    if mt := re.search(r"\b(premier|1er|deuxieme|second|troisieme|quatrieme|dernier) (" + "|".join(JOURS) + r")s? (?:de chaque|du) mois\b", t):
        n, jour = _ORDINAUX[mt.group(1)], mt.group(2)
        if n == -1:
            raise HoraireIncompris("le dernier jour d'un type dans le mois n'est pas encore possible ; dis plutôt « le 25 de chaque mois »")
        debut = (n - 1) * 7 + 1
        return (f"{JOURS[jour]} *-*-{debut:02d}..{debut + 6:02d} {heure}",
                f"chaque {mt.group(1).replace('1er', 'premier').replace('deuxieme', 'deuxième').replace('troisieme', 'troisième').replace('quatrieme', 'quatrième')} {jour} du mois {quand}")
    if mt := re.search(r"\b(?:le )?(\d{1,2}|1er|premier) (?:de chaque|du|de tous les) mois\b|\bchaque mois le (\d{1,2}|1er|premier)\b", t):
        brut = mt.group(1) or mt.group(2)
        n = 1 if brut in ("1er", "premier") else int(brut)
        if not 1 <= n <= 28:
            raise HoraireIncompris("un jour du mois entre le 1er et le 28 (tous les mois en ont un)")
        return f"*-*-{n:02d} {heure}", f"le {'1er' if n == 1 else n} de chaque mois {quand}"
    # Jours de la semaine.
    if re.search(r"\b(?:du lundi au vendredi|en semaine|jours? ouvres?|jours? de (?:la )?semaine)\b", t):
        return f"Mon..Fri *-*-* {heure}", f"du lundi au vendredi {quand}"
    if re.search(r"\b(?:le |les |chaque )?week ?ends?\b|\bsamedi et (?:le )?dimanche\b", t):
        return f"Sat,Sun *-*-* {heure}", f"le week-end {quand}"
    mots = re.findall(r"[a-z]+", t)
    jours = []
    for w in mots:
        j = _PLURIEL.get(w, w)
        if j in JOURS and j not in jours:
            jours.append(j)
    if jours:
        jours.sort(key=_ORDRE.index)
        noms = [f"{j}s" for j in jours]
        dit = noms[0] if len(noms) == 1 else ", ".join(noms[:-1]) + " et " + noms[-1]
        return f"{','.join(JOURS[j] for j in jours)} *-*-* {heure}", f"tous les {dit} {quand}"
    if re.search(r"\b(?:tous les jours|chaque jour|chaque matin|chaque soir|tous les matins|tous les soirs|quotidien\w*|"
                 r"chaque nuit|toutes les nuits|chaque apres midi|tous les apres midi)\b", t):
        return f"*-*-* {heure}", f"tous les jours {quand}"
    raise HoraireIncompris("quels jours ? (« tous les jours », « tous les lundis », « du lundi au vendredi », "
                           "« le 1er de chaque mois »)")


async def verifier(expr: str) -> tuple[bool, str]:
    """`systemd-analyze calendar` : l'expression est-elle valable, et quand est la prochaine fois ? → (ok, prochaine)."""
    code, out = await lancer_cmd("systemd-analyze", "calendar", expr)
    if code != 0:
        return False, out.strip()[-200:]
    mt = re.search(r"Next elapse:\s*(.+)", out)
    return True, (mt.group(1).strip() if mt else "")


def prochaine_fr(brut: str) -> str:
    """« Mon 2026-11-09 08:00:00 CET » → « lundi 9/11 à 8 h »."""
    mt = re.search(r"(\w{3})\s+(\d{4})-(\d{2})-(\d{2})\s+(\d{2}):(\d{2})", brut or "")
    if not mt:
        return brut or ""
    inv = {v: k for k, v in JOURS.items()}
    return f"{inv.get(mt.group(1), mt.group(1))} {int(mt.group(4))}/{int(mt.group(3))} à {_heure_fr(int(mt.group(5)), int(mt.group(6)))}"


# ── Les routines ─────────────────────────────────────────────────────────────────────────────────────────────────────
@dataclass
class Routine:
    id: str
    texte: str                      # la tâche, telle que dite (« fais-moi le point sur IchiVol »)
    horaire: str                    # l'horaire relu en français (« tous les lundis à 8 h »)
    oncalendar: str                 # l'expression systemd (« Mon *-*-* 08:00:00 »)
    nom: str = ""                   # nom court (« point IchiVol »)
    etat: str = ACTIVE
    cree: float = field(default_factory=time.time)
    derniere: float = 0.0           # dernier déclenchement
    derniere_issue: str = ""

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> "Routine":
        noms = {f.name for f in fields(cls)}
        return cls(**{k: v for k, v in d.items() if k in noms})

    @property
    def unite(self) -> str:
        return f"jarvis-routine-{self.id}"

    def libelle(self) -> str:
        return self.nom or (self.texte[:50] + ("…" if len(self.texte) > 50 else ""))


def _fichier() -> Path:
    return dossier() / "routines.json"


def charger() -> dict[str, Routine]:
    try:
        brut = json.loads(_fichier().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    out = {}
    for d in brut if isinstance(brut, list) else []:
        try:
            r = Routine.from_dict(d)
        except TypeError:
            continue
        out[r.id] = r
    return out


def sauver(rs: dict[str, Routine]) -> None:
    d = dossier()
    d.mkdir(parents=True, exist_ok=True)
    tmp = d / ".routines.tmp"
    tmp.write_text(json.dumps([asdict(r) for r in sorted(rs.values(), key=lambda r: r.cree)], ensure_ascii=False, indent=1),
                   encoding="utf-8")
    tmp.replace(_fichier())


def noter(rid: str, issue: str, detail: str = "", **plus: Any) -> None:
    """Une ligne de l'historique des exécutions (et la dernière issue sur la routine)."""
    ligne = {"id": rid, "quand": time.time(), "issue": issue, "detail": str(detail or "")[:400], **plus}
    try:
        dossier().mkdir(parents=True, exist_ok=True)
        with (dossier() / "historique.jsonl").open("a", encoding="utf-8") as f:
            f.write(json.dumps(ligne, ensure_ascii=False) + "\n")
    except OSError as exc:
        logger.info("routine %s : historique non écrit (%s)", rid, exc)
    rs = charger()
    if rid in rs:
        rs[rid].derniere_issue = issue
        if issue in (LANCEE, REPORTEE, IGNOREE):
            rs[rid].derniere = ligne["quand"]
        sauver(rs)
    logger.info("routine %s · %s%s", rid, issue, f" · {detail[:80]}" if detail else "")


def historique(rid: str = "", n: int = 20) -> list[dict[str, Any]]:
    try:
        lignes = (dossier() / "historique.jsonl").read_text(encoding="utf-8").splitlines()
    except OSError:
        return []
    out = []
    for l in lignes:
        try:
            d = json.loads(l)
        except ValueError:
            continue
        if not rid or d.get("id") == rid:
            out.append(d)
    return out[-n:][::-1]


def trouver(ref: str, rs: dict[str, Routine] | None = None) -> Routine | None:
    """Par identifiant, ou par un bout du nom ou de la tâche (« celle d'IchiVol »)."""
    rs = charger() if rs is None else rs
    ref = (ref or "").strip()
    if not ref:
        return None
    if ref in rs:
        return rs[ref]
    p = _plie(ref).removeprefix("celle ").removeprefix("la routine ").removeprefix("du ").removeprefix("de ").strip()
    hits = [r for r in rs.values() if p and (p in _plie(r.nom) or p in _plie(r.texte) or p in _plie(r.horaire))]
    return hits[-1] if len(hits) >= 1 else None


# ── Les minuteurs systemd ────────────────────────────────────────────────────────────────────────────────────────────
def _unites(r: Routine) -> tuple[str, str]:
    desc = f"Jarvis · routine {r.id} : {r.libelle()} ({r.horaire})".replace("\n", " ")
    service = (f"[Unit]\nDescription={desc}\n\n[Service]\nType=oneshot\nEnvironmentFile=-{ENV_CORE}\n"
               f"ExecStart={SCRIPT} {r.id}\n")
    timer = (f"[Unit]\nDescription={desc}\n\n[Timer]\nOnCalendar={r.oncalendar}\nAccuracySec=30s\nPersistent=false\n"
             f"Unit={r.unite}.service\n\n[Install]\nWantedBy=timers.target\n")
    return service, timer


async def installer(r: Routine) -> tuple[bool, str]:
    """Écrit le script, le service et le minuteur, puis active le minuteur. → (ok, détail)."""
    SCRIPT.parent.mkdir(parents=True, exist_ok=True)
    if not SCRIPT.exists() or SCRIPT.read_text(encoding="utf-8") != _SCRIPT_TEXT:
        SCRIPT.write_text(_SCRIPT_TEXT, encoding="utf-8")
        SCRIPT.chmod(0o755)
    d = dossier_unites()
    d.mkdir(parents=True, exist_ok=True)
    service, timer = _unites(r)
    (d / f"{r.unite}.service").write_text(service, encoding="utf-8")
    (d / f"{r.unite}.timer").write_text(timer, encoding="utf-8")
    code, out = await lancer_cmd("systemctl", "--user", "daemon-reload")
    if code != 0:
        return False, out[-200:]
    return await activer(r, True)


async def activer(r: Routine, on: bool) -> tuple[bool, str]:
    code, out = await lancer_cmd("systemctl", "--user", "enable" if on else "disable", "--now", f"{r.unite}.timer")
    return code == 0, out[-200:]


async def desinstaller(r: Routine) -> None:
    await lancer_cmd("systemctl", "--user", "disable", "--now", f"{r.unite}.timer")
    for ext in ("timer", "service"):
        try:
            (dossier_unites() / f"{r.unite}.{ext}").unlink()
        except OSError:
            pass
    await lancer_cmd("systemctl", "--user", "daemon-reload")


def nouvel_id() -> str:
    return f"r{time.strftime('%y%m%d')}-{secrets.token_hex(2)}"


async def creer(texte: str, horaire_dit: str, nom: str = "") -> tuple[Routine | None, str]:
    """Crée et arme la routine (l'accord est demandé AVANT par l'outil). → (routine, message)."""
    expr, dit = horaire(horaire_dit)
    ok, prochaine = await verifier(expr)
    if not ok:
        return None, f"horaire refusé par systemd ({prochaine})"
    r = Routine(id=nouvel_id(), texte=" ".join(texte.split())[:600], horaire=dit, oncalendar=expr, nom=nom[:60])
    ok, detail = await installer(r)
    if not ok:
        await desinstaller(r)
        return None, f"minuteur impossible : {detail}"
    rs = charger()
    rs[r.id] = r
    sauver(rs)
    noter(r.id, "créée", f"{dit} · {r.texte[:120]}")
    return r, prochaine_fr(prochaine)


# ── Le crochet avant exécution ───────────────────────────────────────────────────────────────────────────────────────
def avant_execution() -> str | None:
    """None = la routine peut partir. Sinon pourquoi elle attend (présentation, tournage, appel, veille, conversation)."""
    from jarvis_core.socle.util import ui_hook

    try:
        from jarvis_core.modules.corps.soi import presentation

        if presentation.tour_running():
            return "une présentation est en cours"
    except Exception:  # noqa: BLE001
        pass
    try:
        from jarvis_core.socle.securite.privacy import filming

        if filming():
            return "le mode tournage est actif"
    except Exception:  # noqa: BLE001
        pass
    if (wt := sys.modules.get("jarvis_core.modules.communication.messages.whatsapp_tools")) is not None and getattr(wt, "_call", {}).get("on"):
        return "un appel est en cours"
    for nom, motif in (("en_appel", "un appel est en cours"), ("en_veille", "Jarvis est en veille"),
                       ("en_brief", "un brief est en cours")):
        fn = getattr(ui_hook, nom, None)
        try:
            if fn is not None and fn():
                return motif
        except Exception:  # noqa: BLE001
            pass
    try:
        if ui_hook.busy is not None and ui_hook.busy():
            return "Jarvis est en pleine conversation"
    except Exception:  # noqa: BLE001
        pass
    return None


def attente_max_s() -> float:
    try:
        return max(0.0, float(os.environ.get("JARVIS_ROUTINES_ATTENTE_S", "900")))
    except ValueError:
        return 900.0


def consigne(r: Routine) -> str:
    return (f"Routine programmée par le propriétaire ({r.horaire}) : {r.texte}\n\n"
            "C'est une tâche récurrente qu'il t'a confiée : fais-la maintenant, pour lui. Elle est en LECTURE SEULE : si "
            "elle demande une action (envoyer, publier, modifier, acheter, supprimer, allumer…), ne la fais pas ; dis "
            "dans ton compte rendu ce qu'il faudrait faire : Jarvis lui demandera son accord, comme d'habitude.")


_en_cours: set[str] = set()


async def declencher(rid: str, *, manuel: bool = False) -> tuple[str, str]:
    """Le minuteur (ou « lance-la maintenant ») : crochet, puis la mission. → (issue, détail)."""
    rs = charger()
    r = rs.get(rid)
    if r is None:
        return IGNOREE, "routine inconnue"
    if r.etat != ACTIVE and not manuel:
        noter(r.id, IGNOREE, "en pause")
        return IGNOREE, "en pause"
    if rid in _en_cours:
        return IGNOREE, "déjà en train de partir"
    _en_cours.add(rid)
    try:
        if not manuel:
            debut = time.monotonic()
            while (motif := avant_execution()) is not None:
                if time.monotonic() - debut >= attente_max_s():
                    noter(r.id, REPORTEE, motif)
                    from .evenements import publier

                    publier("routine", "reportee", f"La routine « {r.libelle()} » n'a pas été faite à l'heure : {motif}.",
                            priorite=1, cle=f"routine|{r.id}|reportee|{int(time.time() // 3600)}")
                    return REPORTEE, motif
                await asyncio.sleep(min(_TICK_S, max(0.05, attente_max_s() / 30)))
        from . import missions

        g = await missions.pret()
        try:
            m = g.lancer(f"Routine · {r.libelle()}", consigne(r), origine=f"routine:{r.id}")
        except missions.MissionRefusee as exc:
            noter(r.id, ECHOUEE, str(exc))
            return ECHOUEE, str(exc)
        noter(r.id, LANCEE, "à la demande" if manuel else "", mission=m.id)
        return LANCEE, m.id
    finally:
        _en_cours.discard(rid)


# ── Le rendu ─────────────────────────────────────────────────────────────────────────────────────────────────────────
_QS = ("qs", "-p", "/usr/share/omarchy/shell", "ipc", "call", "idle", "status")


async def _present_qs() -> bool | None:
    code, out = await lancer_cmd(*_QS)
    if code != 0:
        return None
    try:
        return not bool(json.loads(out).get("idle"))
    except ValueError:
        return None


# Le propriétaire est-il devant le PC ? (remplaçable par les tests) → True, False, ou None (on ne sait pas).
presence: Callable[[], Awaitable[bool | None]] = _present_qs


async def rendre(m: Any) -> list[str]:
    """Le résultat d'une routine (sa mission est finie) : voix s'il est là, sinon ntfy, sinon gardé pour son retour."""
    from . import missions
    from jarvis_core.socle.util import ui_hook

    rid = str(getattr(m, "origine", "")).removeprefix("routine:")
    r = charger().get(rid)
    nom = r.libelle() if r else m.titre.removeprefix("Routine · ")
    reussi = m.etat == missions.TERMINEE
    tete = next((l.strip() for l in (m.resultat or "").splitlines() if l.strip()), "") if reussi else ""
    phrase = missions._court(f"Votre routine « {nom} » : {tete}" if reussi else
                             f"Votre routine « {nom} » n'a pas abouti : {m.erreur or 'erreur inconnue'}.", 400)
    canaux: list[str] = []
    try:
        la = await presence()
    except Exception:  # noqa: BLE001
        la = None
    bloque = avant_execution()
    if la and ui_hook.announce is not None and (bloque is None or bloque == "Jarvis est en pleine conversation"):
        if missions.afficher(m):
            canaux.append("écran")
        missions._garder(ui_hook.announce(phrase))          # announce attend lui-même un blanc dans la conversation
        canaux.append("voix")
    else:
        from jarvis_core.modules.communication.messages import ntfy_tools

        if ntfy_tools.disponible():
            ok, _ = await asyncio.to_thread(ntfy_tools.envoyer, f"Routine · {nom}",
                                            missions._court(m.resultat if reussi else phrase, 3000),
                                            priorite=3, tags=["alarm_clock"])
            if ok:
                canaux.append("téléphone")
    from .evenements import publier

    # Gardé pour son retour (le veilleur le lui dira) si rien d'autre ne l'a rendu ; sinon noté seulement (priorité 1).
    publier("routine", "terminee" if reussi else "echouee", phrase, priorite=1 if canaux else 3,
            cle=f"routine|{rid}|{m.id}")
    canaux.append("bus" if len(canaux) == 0 else "historique")
    if missions.tracer(m):
        canaux.append("mémoire")
    noter(rid, TERMINEE if reussi else ECHOUEE, tete or m.erreur, mission=m.id, canaux=canaux)
    return canaux


__all__ = ["Routine", "horaire", "HoraireIncompris", "verifier", "prochaine_fr", "charger", "sauver", "trouver",
           "historique", "creer", "installer", "activer", "desinstaller", "declencher", "avant_execution", "rendre",
           "consigne", "ACTIVE", "EN_PAUSE"]
