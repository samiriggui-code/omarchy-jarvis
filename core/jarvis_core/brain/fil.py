"""Le fil de conversation de Jarvis : chaque tour gardé sur disque, repris après un redémarrage, résumé en fin de session,
et les décisions captées sans attendre que Jarvis pense à `memoire_retenir`.

  Journal     ~/.local/share/jarvis/fil/AAAA-MM-JJ.jsonl : un tour par ligne (heure, interlocuteur, demande, réponse,
              outils et leur résultat résumé), ajouté d'un seul `write` en O_APPEND puis fsync : un plantage perd au pire
              le tour en cours, jamais le fichier. Écrit par un fil dédié : la chaîne vocale n'attend jamais le disque.
  Sessions    une session se ferme après `JARVIS_FIL_SESSION_IDLE` s sans tour (30 min), ou au démarrage suivant si le
              Core s'est arrêté avant. Son résumé structuré (sujets, décisions, changements, en suspens, erreurs
              corrigées) va dans fil/sessions/, dans le palais (aile conversations + journal d'agent `diary_write`) et
              dans la note Obsidian « Journal Jarvis/AAAA-MM-JJ ».
  Réveil      `bloc_reveil()` entre dans le prompt système de chaque nouvelle session du cerveau : règles de Samir,
              décisions des 7 derniers jours, tâches en suspens, résumé de la dernière session, derniers tours.
  Capture     après chaque tour, des règles repèrent une décision, une règle, une préférence ou un changement
              d'infrastructure ; un petit appel au modèle confirme et rédige ; c'est rangé dans l'aile decisions
              (`memory_feed.remember`). Un fait à valeur unique qui change passe par `kg_supersede`.

Tout ce qui est écrit passe par `nettoyer()` : secrets, jetons, mots de passe, adresses IP et MAC masqués, toujours
(pas seulement en tournage).

Variables : JARVIS_FIL (0 = coupé), JARVIS_FIL_RETENTION_DAYS (3650), JARVIS_FIL_REPRISE_TOURS (30),
JARVIS_FIL_REPRISE_HEURES (24), JARVIS_FIL_SESSION_IDLE (1800), JARVIS_FIL_CAPTURE (1), JARVIS_FIL_MODEL.
"""
from __future__ import annotations

import asyncio
import json
import logging
import os
import queue
import re
import threading
import time
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any
from jarvis_core.socle.util.texte import plier_ascii
from jarvis_core.socle.util.env import lire_entier as _env_int

logger = logging.getLogger("jarvis.fil")

HOME = Path.home()
ROOT = HOME / ".local/share/jarvis/fil"
SESSIONS_MD = HOME / ".local/share/jarvis/journal/sessions"      # indexé dans l'aile « conversations »
OBSIDIAN_DOSSIER = "Journal Jarvis"


def actif() -> bool:
    return os.environ.get("JARVIS_FIL", "1") != "0"


# ── filtre : rien de secret, aucune adresse ─────────────────────────────────────
_IPV4 = re.compile(r"\b(?!127\.)(?:25[0-5]|2[0-4]\d|1?\d?\d)(?:\.(?:25[0-5]|2[0-4]\d|1?\d?\d)){3}(?::\d{2,5})?\b")
_IPV6 = re.compile(r"\b(?:[0-9a-f]{1,4}:){3,7}[0-9a-f]{1,4}\b", re.I)
_MAC = re.compile(r"\b(?:[0-9a-f]{2}[:-]){5}[0-9a-f]{2}\b", re.I)
_BEARER = re.compile(r"(?i)\b(bearer|authorization:?)\s+\S+")
_JETON = re.compile(r"\b(?=[A-Za-z0-9_-]*\d)(?=[A-Za-z0-9_-]*[A-Za-z])[A-Za-z0-9_-]{28,}\b|\bsat_[A-Za-z0-9_-]{8,}")


def nettoyer(texte: str, source: str = "fil") -> str:
    """Le texte prêt à être gardé : garde mémoire du Core, puis jetons, IP et MAC masqués quel que soit le mode."""
    if not texte:
        return ""
    try:
        from jarvis_core.socle.securite.memory_guard import sanitize

        texte = sanitize(texte, source)
    except Exception:  # noqa: BLE001 — garde absente (tests) : on masque quand même ci-dessous
        pass
    texte = _BEARER.sub(lambda m: m.group(1) + " ••••••", texte)
    texte = _JETON.sub("••••••", texte)
    texte = _IPV4.sub("•••.•••.•••.•••", texte)
    texte = _IPV6.sub("•••.•••.•••.•••", texte)
    return _MAC.sub("••:••:••:••:••:••", texte)


# ── écriture : un fil dédié, une ligne entière par write, fsync ─────────────────
_file: queue.Queue = queue.Queue()
_ecrivain: dict[str, threading.Thread | None] = {"t": None}


def _ajouter_ligne(chemin: Path, ligne: str) -> None:
    chemin.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(chemin, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
    try:
        os.write(fd, (ligne.rstrip("\n") + "\n").encode("utf-8"))
        os.fsync(fd)
    finally:
        os.close(fd)


def ecrire_atomique(chemin: Path, texte: str) -> None:
    chemin.parent.mkdir(parents=True, exist_ok=True)
    tmp = chemin.with_name(f".{chemin.name}.{os.getpid()}.tmp")
    with open(tmp, "w", encoding="utf-8") as fh:
        fh.write(texte)
        fh.flush()
        os.fsync(fh.fileno())
    os.replace(tmp, chemin)


def _boucle_ecriture() -> None:
    while True:
        job = _file.get()
        try:
            job()
        except Exception as exc:  # noqa: BLE001 — le fil ne gêne jamais une réponse
            logger.warning("fil · écriture : %s", exc)
        finally:
            _file.task_done()


def _en_fond(job) -> None:
    t = _ecrivain["t"]
    if t is None or not t.is_alive():
        t = threading.Thread(target=_boucle_ecriture, name="jarvis-fil", daemon=True)
        t.start()
        _ecrivain["t"] = t
    _file.put(job)


def vider() -> None:
    """Attend que tout soit écrit (arrêt propre, tests)."""
    if _ecrivain["t"] is not None:
        _file.join()


# ── sessions ────────────────────────────────────────────────────────────────────
def _etat_chemin() -> Path:
    return ROOT / "etat.json"


def lire_etat() -> dict[str, Any]:
    try:
        return json.loads(_etat_chemin().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def _idle_s() -> int:
    return _env_int("JARVIS_FIL_SESSION_IDLE", 1800)


def _nouvelle_session(maintenant: float) -> dict[str, Any]:
    return {"session": datetime.fromtimestamp(maintenant).strftime("%Y-%m-%d_%H%M%S_%f")[:-3], "debut": maintenant,
            "dernier": maintenant, "tours": 0, "resumee": False}


_a_resumer: list[str] = []          # sessions closes en attente de résumé (prises par le gardien)
_etat_lock = threading.Lock()       # etat.json est relu puis réécrit par le fil d'écriture et par les résumés


def _session_pour(maintenant: float) -> dict[str, Any]:
    """La session du tour qui arrive ; ferme la précédente si elle dort depuis trop longtemps."""
    with _etat_lock:
        return _session_pour_verrou(maintenant)


def _session_pour_verrou(maintenant: float) -> dict[str, Any]:
    etat = lire_etat()
    if not etat or etat.get("resumee") or maintenant - float(etat.get("dernier") or 0) > _idle_s():
        if etat and etat.get("tours") and not etat.get("resumee"):
            _a_resumer.append(etat["session"])
        etat = _nouvelle_session(maintenant)
    etat["dernier"] = maintenant
    etat["tours"] = int(etat.get("tours") or 0) + 1
    ecrire_atomique(_etat_chemin(), json.dumps(etat, ensure_ascii=False))
    return etat


# ── un tour ─────────────────────────────────────────────────────────────────────
def _court(texte: str, n: int) -> str:
    texte = re.sub(r"\s+", " ", str(texte or "")).strip()
    return texte if len(texte) <= n else texte[: n - 1] + "…"


def noter_tour(demande: str, reponse: str, outils: list[dict[str, Any]] | None = None, *, qui: str = "",
               origine: str = "") -> None:
    """Consigne un échange réel. Rend la main tout de suite : l'écriture se fait en fond."""
    if not actif() or not (demande or "").strip():
        return
    maintenant = time.time()
    from jarvis_core.memoire import acces

    d = acces.demandeur()
    prive = acces.auteur(d)                      # un autre adulte : son fil à part, que le propriétaire ne lit pas
    qui = qui or nom_du_demandeur(d)
    identite = {} if d.proprietaire else {"role": d.role, "cle": d.cle}      # absente : le propriétaire, comme avant
    # L'identifiant du tour (socle/util/tour.py), lu MAINTENANT : l'écriture se fait plus tard, en fond. Coupé
    # (memoire.traces) : `etiquette` est vide et la ligne est celle d'avant, sans « tour » ni « erreur ».
    from jarvis_core.socle.util import tour as _tour

    etiquette = _tour.etiquette()
    outils_net = [{"nom": str(o.get("nom") or ""), "entree": _court(nettoyer(str(o.get("entree") or "")), 160),
                   "resultat": _court(nettoyer(str(o.get("resultat") or "")), 240),
                   **({"erreur": True} if etiquette and o.get("erreur") else {})} for o in (outils or [])][:20]
    brut = {"demande": demande.strip(), "reponse": (reponse or "").strip()}

    def job() -> None:
        etat = {"session": f"prive_{prive}"} if prive else _session_pour(maintenant)
        tour = {"ts": round(maintenant, 3), "heure": datetime.fromtimestamp(maintenant).isoformat(timespec="seconds"),
                "session": etat["session"], "qui": qui, "origine": origine,
                "demande": _court(nettoyer(brut["demande"]), 4000), "reponse": _court(nettoyer(brut["reponse"]), 4000),
                "outils": outils_net, **etiquette, **identite}
        if prive:
            _ajouter_ligne(_dossier_prive(prive) / f"{datetime.fromtimestamp(maintenant):%Y-%m-%d}.jsonl",
                           json.dumps(tour, ensure_ascii=False))
            return                               # ni session résumée, ni décision captée
        _ajouter_ligne(ROOT / f"{datetime.fromtimestamp(maintenant):%Y-%m-%d}.jsonl", json.dumps(tour, ensure_ascii=False))
        _apres_tour(tour)

    _en_fond(job)


def nom_du_demandeur(d: Any) -> str:
    """Le nom écrit devant la phrase : jamais celui du propriétaire pour une voix qu'on n'a pas reconnue."""
    from jarvis_core.memoire import acces
    from jarvis_core.modules.famille.personas import personas
    from jarvis_core.socle.config.foyer import owner

    if d.proprietaire:
        return owner()
    if d.role == acces.IA:
        return "Autre IA"
    return str(personas.people().get(d.cle, {}).get("name") or d.cle or acces.NON_RECONNUE)


def _dossier_prive(cle: str) -> Path:
    return ROOT / "prive" / cle


_boucle: dict[str, Any] = {"loop": None}


def _apres_tour(tour: dict[str, Any]) -> None:
    """Dans le fil d'écriture : capture des décisions (et résumés en attente) confiés à la boucle asyncio du Core."""
    loop = _boucle["loop"]
    if loop is None or loop.is_closed():
        return
    if os.environ.get("JARVIS_FIL_CAPTURE", "1") != "0" and du_proprietaire(tour) and candidat_decision(tour):
        asyncio.run_coroutine_threadsafe(capter(tour), loop)
    while _a_resumer:
        asyncio.run_coroutine_threadsafe(resumer(_a_resumer.pop(0)), loop)


def du_proprietaire(tour: dict[str, Any]) -> bool:
    """Seul le propriétaire fixe les règles et les décisions de la maison (19/12, A3)."""
    return not tour.get("role")


# ── lecture ─────────────────────────────────────────────────────────────────────
def lire_tours(jours: int = 2, dossier: Path | None = None) -> list[dict[str, Any]]:
    """Les tours des `jours` derniers jours, du plus ancien au plus récent (lignes illisibles ignorées)."""
    out: list[dict[str, Any]] = []
    for j in range(jours - 1, -1, -1):
        f = (dossier or ROOT) / f"{datetime.now() - timedelta(days=j):%Y-%m-%d}.jsonl"
        if not f.exists():
            continue
        for ligne in f.read_text(encoding="utf-8", errors="ignore").splitlines():
            try:
                out.append(json.loads(ligne))
            except ValueError:
                continue
    return sorted(out, key=lambda t: t.get("ts", 0))


def tours_recents(n: int | None = None, heures: int | None = None) -> list[dict[str, Any]]:
    """Les derniers échanges que la personne qui parle peut retrouver : tout le fil de la maison pour le propriétaire,
    les siens pour un enfant ou un autre adulte reconnu à la voix, rien pour les autres."""
    from jarvis_core.memoire import acces

    d = acces.demandeur()
    prive = acces.auteur(d)
    if d.role in (acces.INVITE, acces.IA) or (prive and not d.sur):
        return []
    n = n if n is not None else _env_int("JARVIS_FIL_REPRISE_TOURS", 30)
    heures = heures if heures is not None else _env_int("JARVIS_FIL_REPRISE_HEURES", 24)
    limite = time.time() - heures * 3600
    tours = [t for t in lire_tours(max(2, heures // 24 + 1), _dossier_prive(prive) if prive else None)
             if t.get("ts", 0) >= limite and (d.proprietaire or (d.cle and t.get("cle") == d.cle))]
    return tours[-n:] if n else tours


def tours_de_session(session: str) -> list[dict[str, Any]]:
    try:
        jour = datetime.strptime(session[:10], "%Y-%m-%d")
    except ValueError:
        return []
    jours = max(1, (datetime.now() - jour).days + 2)
    return [t for t in lire_tours(min(jours, 31)) if t.get("session") == session]


# ── résumés de session ──────────────────────────────────────────────────────────
_CLES = ("sujets", "decisions", "changements", "en_suspens", "erreurs_corrigees")
_TITRES = {"sujets": "Sujets", "decisions": "Décisions", "changements": "Changements (machines, projets)",
           "en_suspens": "En suspens", "erreurs_corrigees": "Erreurs corrigées"}


def _modele() -> str:
    m = os.environ.get("JARVIS_FIL_MODEL", "").strip()
    if m:
        return m
    from ..artifacts.llm import ask_model

    return ask_model()


async def _llm(prompt: str, system: str, timeout: float = 90) -> str:
    from ..artifacts.llm import complete

    return await complete(prompt, system=system, model=_modele(), timeout=timeout)


def _json_de(texte: str) -> dict[str, Any] | None:
    m = re.search(r"\{.*\}", texte or "", re.S)
    if not m:
        return None
    try:
        d = json.loads(m.group(0))
    except ValueError:
        return None
    return d if isinstance(d, dict) else None


def _transcription(tours: list[dict[str, Any]], limite: int = 24000) -> str:
    lignes = []
    for t in tours:
        h = str(t.get("heure", ""))[11:16]
        outils = "; ".join(f"{o['nom']} → {o['resultat']}" for o in t.get("outils") or [] if o.get("nom"))
        lignes.append(f"[{h}] {t.get('qui') or 'Samir'} : {t.get('demande')}\nJarvis : {t.get('reponse')}"
                      + (f"\n(outils : {outils})" if outils else ""))
    texte = "\n\n".join(lignes)
    return texte[-limite:]


_SYS_RESUME = (
    "Tu résumes une session de conversation entre Samir et Jarvis, son assistant, pour sa mémoire à long terme. "
    "Réponds UNIQUEMENT par un objet JSON : {\"resume\": \"2 ou 3 phrases\", \"sujets\": [...], \"decisions\": [...], "
    "\"changements\": [...], \"en_suspens\": [...], \"erreurs_corrigees\": [...]}. Chaque élément est une phrase courte et "
    "autonome, compréhensible dans un mois, avec le projet ou la machine concernés. « changements » = ce qui a été fait "
    "sur les machines et les projets (service créé, configuration modifiée, matériel déplacé…). « en_suspens » = ce qui "
    "reste à faire ou à vérifier. Listes vides si rien. Aucune adresse IP, aucun jeton, aucun mot de passe. En français.")


def _resume_secours(tours: list[dict[str, Any]]) -> dict[str, Any]:
    return {"resume": f"{len(tours)} échange(s) ; résumé automatique indisponible.",
            "sujets": [_court(t.get("demande", ""), 140) for t in tours[-8:]], "decisions": [], "changements": [],
            "en_suspens": [], "erreurs_corrigees": []}


async def resumer(session: str) -> dict[str, Any] | None:
    """Résume une session close et la range partout (fichiers, palais, journal d'agent, Obsidian). Idempotent."""
    # Le résumé nourrit le réveil du propriétaire : ce qu'a dit une voix non reconnue n'y entre pas.
    tours = [t for t in await asyncio.to_thread(tours_de_session, session) if t.get("role") not in ("invite", "ia")]
    fichier = ROOT / "sessions" / f"{session}.json"
    if not tours or fichier.exists():
        await asyncio.to_thread(_marquer_resumee, session)
        return None
    try:
        d = _json_de(await _llm(_transcription(tours), _SYS_RESUME)) or _resume_secours(tours)
    except Exception as exc:  # noqa: BLE001
        logger.info("fil · résumé par le modèle impossible (%s) : résumé de secours", type(exc).__name__)
        d = _resume_secours(tours)
    res = {"session": session, "debut": tours[0].get("heure"), "fin": tours[-1].get("heure"), "tours": len(tours),
           "resume": nettoyer(str(d.get("resume") or "")),
           **{k: [nettoyer(str(x)) for x in (d.get(k) or []) if str(x).strip()][:20] for k in _CLES}}
    await asyncio.to_thread(_ranger_resume, res)
    await asyncio.to_thread(_marquer_resumee, session)
    asyncio.ensure_future(_vers_palais(res))
    logger.info("fil · session %s résumée (%d tours)", session, len(tours))
    return res


def _marquer_resumee(session: str) -> None:
    """La session est close : le prochain tour en ouvrira une nouvelle."""
    with _etat_lock:
        etat = lire_etat()
        if etat.get("session") == session and not etat.get("resumee"):
            etat["resumee"] = True
            ecrire_atomique(_etat_chemin(), json.dumps(etat, ensure_ascii=False))


def resume_markdown(res: dict[str, Any]) -> str:
    debut, fin = str(res.get("debut") or ""), str(res.get("fin") or "")
    lignes = [f"## Session du {debut[8:10]}/{debut[5:7]} de {debut[11:16]} à {fin[11:16]} ({res.get('tours')} échanges)",
              "", res.get("resume") or "", ""]
    for k in _CLES:
        if res.get(k):
            lignes += [f"### {_TITRES[k]}", *[f"- {x}" for x in res[k]], ""]
    return "\n".join(lignes).rstrip() + "\n"


def _ranger_resume(res: dict[str, Any]) -> None:
    session = res["session"]
    ecrire_atomique(ROOT / "sessions" / f"{session}.json", json.dumps(res, ensure_ascii=False, indent=1))
    ecrire_atomique(SESSIONS_MD / f"{session}.md", f"# Résumé de session Jarvis {session}\n\n" + resume_markdown(res))
    _note_obsidian(session[:10])


def _note_obsidian(jour: str) -> None:
    """« Journal Jarvis/AAAA-MM-JJ » : réécrite en entier à partir des résumés du jour (jamais empilée)."""
    try:
        from jarvis_core.modules.memoire.memoire.notes_tools import _vault

        coffre = _vault()
    except Exception:  # noqa: BLE001
        coffre = None
    if coffre is None or not coffre.is_dir():
        return
    resumes = []
    for f in sorted((ROOT / "sessions").glob(f"{jour}_*.json")):
        try:
            resumes.append(json.loads(f.read_text(encoding="utf-8")))
        except (OSError, ValueError):
            continue
    if not resumes:
        return
    corps = f"# Journal Jarvis du {jour[8:10]}/{jour[5:7]}/{jour[:4]}\n\n" + "\n".join(resume_markdown(r) for r in resumes)
    ecrire_atomique(coffre / OBSIDIAN_DOSSIER / f"{jour}.md", corps)


_DIARY, _SUPERSEDE = "journal", "fait"


def _appel_mempalace(quoi: str, *args: str, timeout: int = 120) -> bool:
    """Le journal d'une session, ou un fait qui remplace le précédent, dans l'index de la mémoire (`memoire_index`)."""
    from . import memoire_index

    try:
        if quoi == _DIARY:
            memoire_index.ajouter("conversations", "journal", args[0])
        else:
            sujet, attribut, ancien, nouveau = args
            memoire_index.ajouter("decisions", "faits", f"{sujet} · {attribut} : {nouveau} (avant : {ancien})",
                                  cle=f"fait:{sujet}:{attribut}")
        return True
    except Exception as exc:  # noqa: BLE001
        logger.info("fil · mémoire indisponible : %s", type(exc).__name__)
        return False


async def _vers_palais(res: dict[str, Any]) -> None:
    try:
        from . import palace

        if not palace.available():
            return
        await palace._mine(SESSIONS_MD, "projects", "conversations")
        entree = f"Session {res['session']} · {res.get('resume') or ''}"
        for k in ("decisions", "changements", "en_suspens"):
            if res.get(k):
                entree += f" {_TITRES[k]} : " + " ; ".join(res[k])
        await asyncio.to_thread(_appel_mempalace, _DIARY, entree[:4000])
    except Exception as exc:  # noqa: BLE001
        logger.info("fil · palais : %s", exc)


# ── capture des décisions et des changements ────────────────────────────────────
def _plier(s: str) -> str:
    return plier_ascii(s or "")


_INDICES = re.compile(
    r"\b(on (garde|abandonne|choisit|part sur|passe a|reste sur|laisse tomber)|j'ai (decide|choisi|installe|change|modifie|"
    r"cree|corrige|remplace|deplace|branche|debranche|supprime|mis a jour|renomme)|je (decide|choisis|garde|veux que)|"
    r"decid|desormais|dorenavant|a partir de (maintenant|aujourd'hui)|a l'avenir|retiens|n'oublie (pas|jamais)|"
    r"(toujours|jamais|plus jamais) (dire|faire|annoncer|utiliser|parler)|ne dis (plus|jamais)|regle|je prefere|"
    r"ce n'est (pas|plus) (un|une|le|la))")
_FAITS_REPONSE = re.compile(
    r"\b(j'ai|c'est|est) (installe|configure|modifie|cree|redemarre|corrige|deploye|active|desactive|remplace|deplace|"
    r"bascule|mis a jour)")
_OUTILS_INFRA = re.compile(r"(^|__)(pi|sudo|service|systemd|systemctl|config|install|deploy|omarchy|hypr|audio_mode|"
                           r"satellite|remote_exec|devservers|ufw)", re.I)


def candidat_decision(tour: dict[str, Any]) -> bool:
    """Les règles : vrai si le tour PEUT contenir une décision, une règle, une préférence ou un changement."""
    outils = [str(o.get("nom") or "") for o in tour.get("outils") or []]
    if any(o.endswith("memoire_retenir") for o in outils):
        return False                                  # Jarvis l'a déjà retenue lui-même
    if _INDICES.search(_plier(tour.get("demande", ""))):
        return True
    if _FAITS_REPONSE.search(_plier(tour.get("reponse", ""))) and any(_OUTILS_INFRA.search(o) for o in outils):
        return True
    return False


_SYS_CAPTURE = (
    "Tu es le greffier de la mémoire de Samir. Pour l'échange donné, dis s'il contient une DÉCISION, une RÈGLE (comment "
    "Jarvis doit se comporter), une PRÉFÉRENCE, ou un CHANGEMENT réellement effectué sur une machine ou un projet. "
    "Une question, une simple discussion, une intention vague : rien à capter. Réponds UNIQUEMENT par un objet JSON : "
    "{\"capter\": true|false, \"kind\": \"decision|regle|preference|fait\", \"texte\": \"la chose, en une phrase "
    "autonome\", \"pourquoi\": \"la raison si elle est dite, sinon vide\", \"projet\": \"projet ou machine concernés, "
    "sinon vide\", \"fait_unique\": null ou {\"sujet\": ..., \"attribut\": ..., \"ancien\": ..., \"nouveau\": ...}}. "
    "fait_unique seulement pour une valeur unique qui change (la machine du Core, une version, la pièce d'un appareil), "
    "avec l'ancienne valeur si elle est connue. Aucune adresse IP, aucun jeton, aucun mot de passe. En français.")

_capture_lock = asyncio.Lock()


async def capter(tour: dict[str, Any]) -> Path | None:
    """Confirme par le modèle et range la décision (aile decisions). Ne lève jamais."""
    async with _capture_lock:
        try:
            echange = (f"Samir : {tour.get('demande')}\nJarvis : {tour.get('reponse')}\nOutils : "
                       + "; ".join(f"{o['nom']} → {o['resultat']}" for o in tour.get("outils") or []))
            d = _json_de(await _llm(echange[:8000], _SYS_CAPTURE, timeout=60))
        except Exception as exc:  # noqa: BLE001
            logger.info("fil · capture impossible : %s", type(exc).__name__)
            return None
        if not d or not d.get("capter") or len(str(d.get("texte") or "").strip()) < 8:
            return None
        kind = str(d.get("kind") or "decision")
        kind = kind if kind in ("decision", "regle", "preference", "fait") else "decision"
        texte = nettoyer(str(d["texte"]).strip())
        pourquoi = nettoyer(str(d.get("pourquoi") or "").strip())
        projet = nettoyer(str(d.get("projet") or "").strip())
        corps = texte + (f"\n\nPourquoi : {pourquoi}" if pourquoi else "") + \
            f"\n\n_Capté automatiquement dans la conversation du {str(tour.get('heure', ''))[:16].replace('T', ' à ')}._"
        from . import memory_feed

        f = await asyncio.to_thread(memory_feed.remember, kind, corps, projet)
        asyncio.ensure_future(memory_feed._index())
        fu = d.get("fait_unique")
        if isinstance(fu, dict) and all(str(fu.get(k) or "").strip() for k in ("sujet", "attribut", "ancien", "nouveau")):
            await asyncio.to_thread(_appel_mempalace, _SUPERSEDE, *(nettoyer(str(fu[k]))[:200]
                                                                     for k in ("sujet", "attribut", "ancien", "nouveau")))
        logger.info("fil · %s captée : %s", kind, f.name)
        return f


# ── réveil : ce que Jarvis doit savoir en ouvrant une session ───────────────────
def _decisions(jours: int | None, kinds: tuple[str, ...]) -> list[tuple[str, str, str]]:
    """(date, type, texte) des fichiers de l'aile decisions, les plus récents d'abord."""
    from .memory_feed import JOURNAL

    out = []
    limite = (datetime.now() - timedelta(days=jours)).strftime("%Y-%m-%d") if jours else ""
    for f in sorted((JOURNAL / "decisions").glob("*.md"), reverse=True):
        if limite and f.name[:10] < limite:
            break
        try:
            lignes = f.read_text(encoding="utf-8", errors="ignore").strip().splitlines()
        except OSError:
            continue
        tete = _plier(lignes[0] if lignes else "")
        kind = next((k for k in ("regle", "preference", "decision", "fait", "idee") if tete.startswith(f"# {k}")), "decision")
        if kind not in kinds:
            continue
        corps = " ".join(x.strip() for x in lignes[1:] if x.strip() and not x.startswith("_Capté"))
        projet = lignes[0].split("— projet", 1)[1].strip() if "— projet" in lignes[0] else ""
        out.append((f"{f.name[8:10]}/{f.name[5:7]} {f.name[11:13]}h{f.name[13:15]}", kind,
                    (f"[{projet}] " if projet else "") + _court(corps, 300)))
    return out


_VIDES = frozenset("avec dans pour sans plus moins tout tous toute toutes cette cela comme quoi quel quelle quels quelles "
                   "fais faire prepare prepare-moi moi nous vous elle elles ils leur leurs mais donc alors aussi tres bien "
                   "sont etre avoir fait une des les aux sur par que qui".split())


def memoire_mission(texte: str, max_car: int = 3500) -> str:
    """Ce que la mémoire sait d'utile pour une mission (§5.8, point 3) : les règles et préférences du propriétaire, puis
    les décisions (90 jours) qui partagent au moins deux mots avec le titre et la consigne. « » si rien."""
    if not actif():
        return ""
    try:
        mots = {w for w in re.findall(r"[a-z0-9]{4,}", _plier(texte)) if w not in _VIDES}
        regles = _decisions(None, ("regle", "preference"))[:10]
        proches = []
        for d, k, t in _decisions(90, ("decision", "fait", "idee")):
            communs = mots & set(re.findall(r"[a-z0-9]{4,}", _plier(t)))
            if len(communs) >= min(2, len(mots)) and communs:
                proches.append((len(communs), d, k, t))
        proches.sort(key=lambda x: -x[0])
        parties = []
        if regles:
            parties.append("Règles et préférences du propriétaire :\n" + "\n".join(f"- {t}" for _, _, t in regles))
        if proches:
            parties.append("Décisions et faits liés à cette mission :\n" + "\n".join(f"- {d} · {t}" for _, d, _, t in proches[:12]))
        return "\n\n".join(parties)[:max_car]
    except Exception as exc:  # noqa: BLE001 — la mémoire ne doit jamais empêcher une mission de partir
        logger.warning("fil · mémoire de mission : %s", exc)
        return ""


def decisions_projet(nom: str, max_car: int = 2500) -> str:
    """Les décisions et faits en vigueur d'un projet, pour le brief de Claude Code avant une tâche de l'atelier
    (étude mémoire §5, contrôle 1) : ceux rangés sous ce projet ou qui le nomment, les plus récents d'abord, puis les
    règles du propriétaire. « » si rien."""
    if not actif() or not nom.strip():
        return ""
    try:
        cle = re.sub(r"[^a-z0-9]", "", _plier(nom))
        if len(cle) < 3:
            return ""
        lignes = []
        for d, _k, t in _decisions(None, ("decision", "fait", "idee")):
            plat = re.sub(r"[^a-z0-9]", "", _plier(t))
            if cle in plat:
                lignes.append(f"- {d} · {t}")
            if len(lignes) >= 15:
                break
        regles = [f"- {t}" for _, _, t in _decisions(None, ("regle", "preference"))[:8]]
        parties = []
        if lignes:
            parties.append("Décisions en vigueur pour ce projet (les respecter ; ne pas refaire ce qui a été écarté) :\n"
                           + "\n".join(lignes))
        if regles:
            parties.append("Règles du propriétaire :\n" + "\n".join(regles))
        return "\n\n".join(parties)[:max_car]
    except Exception as exc:  # noqa: BLE001 — la mémoire ne doit jamais empêcher une tâche de partir
        logger.warning("fil · décisions du projet : %s", exc)
        return ""


_MOIS = {"janvier": 1, "fevrier": 2, "mars": 3, "avril": 4, "mai": 5, "juin": 6, "juillet": 7, "aout": 8,
         "septembre": 9, "octobre": 10, "novembre": 11, "decembre": 12}
_UNITES = {"jour": 1, "jours": 1, "semaine": 7, "semaines": 7, "mois": 30, "an": 365, "ans": 365}
_NOMBRES = {"un": 1, "une": 1, "deux": 2, "trois": 3, "quatre": 4, "cinq": 5, "six": 6, "huit": 8, "dix": 10, "quinze": 15}
_A_REVOIR = re.compile(r"\b(?:a revoir|a reconsiderer|a refaire le point|on en reparle|a reevaluer|revoir ca)\b"
                       r"(?:\s+(?:dans\s+(?P<n>\d+|un|une|deux|trois|quatre|cinq|six|huit|dix|quinze)\s+(?P<u>jours?|semaines?|mois|ans?)"
                       r"|le\s+(?P<j>\d{1,2})(?:/(?P<m>\d{1,2})|\s+(?P<mn>[a-z]+))))?")


def echeance(texte: str, depuis: datetime) -> datetime | None:
    """La date à laquelle une décision demande à être revue (« à revoir dans un mois », « on en reparle le 3/11 »,
    « à revoir le 15 novembre »), comptée depuis le jour de la décision. None si elle n'en demande pas."""
    m = _A_REVOIR.search(_plier(texte))
    if not m:
        return None
    if m["n"]:
        n = int(m["n"]) if m["n"].isdigit() else _NOMBRES[m["n"]]
        return depuis + timedelta(days=n * _UNITES[m["u"]])
    if m["j"]:
        mois = int(m["m"]) if m["m"] else _MOIS.get(m["mn"] or "")
        if not mois or not 1 <= mois <= 12:
            return None
        try:
            d = depuis.replace(month=mois, day=int(m["j"]), hour=0, minute=0)
        except ValueError:
            return None
        return d if d.date() >= depuis.date() else d.replace(year=d.year + 1)
    return depuis + timedelta(days=30)         # « à revoir » sans date : dans un mois


def echeances(jour: datetime | None = None, retard_max: int = 14) -> list[tuple[str, str]]:
    """(date de l'échéance, décision) arrivées à échéance aujourd'hui ou en retard de moins de `retard_max` jours."""
    from .memory_feed import JOURNAL

    jour = jour or datetime.now()
    out = []
    for f in sorted((JOURNAL / "decisions").glob("*.md")):
        try:
            depuis = datetime.strptime(f.name[:15], "%Y-%m-%d_%H%M")
            lignes = f.read_text(encoding="utf-8", errors="ignore").strip().splitlines()
        except (ValueError, OSError):
            continue
        corps = " ".join(x.strip() for x in lignes[1:] if x.strip() and not x.startswith("_Capté"))
        d = echeance(corps, depuis)
        if d and 0 <= (jour.date() - d.date()).days <= retard_max:
            out.append((d.strftime("%d/%m"), _court(corps, 300)))
    return out


_FICHIERS_DEPS = re.compile(r"(^|/)(requirements[^/]*\.txt|pyproject\.toml|package\.json|Cargo\.toml|go\.mod|Gemfile)$")
_REFUS = re.compile(r"\b(evite\w*|eviter|sans|pas de|plus de|abandonn\w*|retir\w*|ne veut pas|on ne garde pas|laisse tomber|refus\w*|interdi\w*)\b")


def dependances_ajoutees(diff: str) -> set[str]:
    """Les noms de dépendances ajoutés par un diff git (lignes « + » des fichiers de dépendances)."""
    noms: set[str] = set()
    fichier = ""
    for ligne in diff.splitlines():
        if ligne.startswith("+++ "):
            fichier = ligne[6:] if ligne.startswith("+++ b/") else ""
            continue
        if not fichier or not _FICHIERS_DEPS.search(fichier) or not ligne.startswith("+") or ligne.startswith("+++"):
            continue
        brut = ligne[1:].strip()
        m = (re.match(r'^"(@?[A-Za-z0-9_.\-/]+)"\s*:', brut) or re.match(r'^"?([A-Za-z0-9_.\-]+)', brut))
        if m and not brut.startswith(("#", "[", "{", "}")) and m.group(1).lower() not in (
                "name", "version", "description", "scripts", "dependencies", "devdependencies", "requires-python"):
            noms.add(m.group(1).lower().lstrip("@").split("/")[-1])
    return noms


def contradictions(projet: str, diff: str) -> list[str]:
    """Étude mémoire §5, contrôle 2 : une dépendance ajoutée alors qu'une décision du projet (ou générale) l'écarte.
    Jarvis signale, il ne bloque pas."""
    deps = dependances_ajoutees(diff)
    if not deps or not actif():
        return []
    cle = re.sub(r"[^a-z0-9]", "", _plier(projet))
    out = []
    for d, _k, t in _decisions(None, ("decision", "fait", "regle", "preference")):
        plat = _plier(t)
        if cle and cle not in re.sub(r"[^a-z0-9]", "", plat) and "[" in t[:1]:
            continue                                   # décision rangée sous un autre projet
        if not _REFUS.search(plat):
            continue
        for dep in deps:
            if re.search(rf"\b{re.escape(dep)}\b", plat):
                out.append(f"« {dep} » ajouté alors que le {d} : {t}")
    return out[:5]


def derniere_session() -> dict[str, Any] | None:
    fichiers = sorted((ROOT / "sessions").glob("*.json"))
    for f in reversed(fichiers):
        try:
            return json.loads(f.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
    return None


def bloc_reveil(max_car: int = 9000) -> str:
    """Le bloc « Ce que je dois savoir », pour le prompt système d'une nouvelle session. « » si rien."""
    if not actif():
        return ""
    try:
        from jarvis_core.memoire import acces

        foyer = acces.demandeur().proprietaire       # les règles, décisions et résumés de la maison : à lui seul
        parties: list[str] = []
        regles = _decisions(None, ("regle", "preference"))[:15] if foyer else []
        if regles:
            parties.append("### Règles et préférences de Samir (à respecter)\n" + "\n".join(f"- {t}" for _, _, t in regles))
        dec = _decisions(7, ("decision", "fait"))[:20] if foyer else []
        if dec:
            parties.append("### Décisions et changements des 7 derniers jours\n" + "\n".join(f"- {d} · {t}" for d, _, t in dec))
        dues = echeances() if foyer else []
        if dues:
            parties.append("### Décisions à revoir (échéance arrivée : rappelle-les à Samir au bon moment, sans insister)\n"
                           + "\n".join(f"- {d} · {t}" for d, t in dues))
        der = derniere_session() if foyer else None
        if der:
            s = f"### Dernière session résumée ({str(der.get('debut') or '')[:16].replace('T', ' ')})\n{der.get('resume') or ''}"
            if der.get("en_suspens"):
                s += "\nEn suspens :\n" + "\n".join(f"- {x}" for x in der["en_suspens"])
            parties.append(s)
        tours = tours_recents()
        if tours:
            fil = []
            for t in tours:
                h = str(t.get("heure", ""))
                fil.append(f"[{h[8:10]}/{h[5:7]} {h[11:16]}] {t.get('qui') or 'Samir'} : {_court(t.get('demande', ''), 220)}"
                           f"\n  Jarvis : {_court(t.get('reponse', ''), 260)}")
            texte_fil = "\n".join(fil)
            place = max(1500, max_car - sum(len(p) for p in parties) - 600)
            if len(texte_fil) > place:
                texte_fil = "…\n" + texte_fil[-place:]
            parties.append("### Le fil de la conversation (derniers échanges, du plus ancien au plus récent)\n" + texte_fil)
        if not parties:
            return ""
        return ("## Ce que je dois savoir (ma mémoire au réveil — ne pas la réciter)\n"
                "Tu reprends la conversation là où elle s'était arrêtée : « où on en était ? » se répond avec le fil "
                "ci-dessous ; « qu'est-ce qu'on a décidé (ce matin, sur X) ? » avec les décisions datées ci-dessous, puis "
                "palace_query pour le détail ou plus ancien. Donne toujours la date.\n\n" + "\n\n".join(parties))[:max_car + 800]
    except Exception as exc:  # noqa: BLE001 — le réveil ne doit jamais empêcher le cerveau de démarrer
        logger.warning("fil · bloc de réveil : %s", exc)
        return ""


# ── reprise des conversations d'avant le fil ────────────────────────────────────
_ENTETE = re.compile(r"^## (\d{2}):(\d{2})\s*$")


def importer_conversations(jour: str) -> int:
    """Verse dans le fil les échanges déjà consignés par `palace.record` (conversations/AAAA-MM-JJ.md), une seule fois
    par jour. Rend le nombre de tours importés."""
    from .palace import CONVOS

    src = CONVOS / f"{jour}.md"
    cible = ROOT / f"{jour}.jsonl"
    if not src.exists():
        return 0
    if cible.exists() and '"origine": "import"' in cible.read_text(encoding="utf-8", errors="ignore"):
        return 0
    lignes = src.read_text(encoding="utf-8", errors="ignore").splitlines()
    tours, courant = [], None
    for ligne in lignes:
        m = _ENTETE.match(ligne)
        if m:
            if courant:
                tours.append(courant)
            courant = {"h": (int(m.group(1)), int(m.group(2))), "qui": "", "demande": [], "reponse": [], "cote": ""}
            continue
        if courant is None:
            continue
        if ligne.startswith("Jarvis : "):
            courant["cote"] = "reponse"
            courant["reponse"].append(ligne[9:])
        elif not courant["cote"] and " : " in ligne:
            courant["qui"], texte = ligne.split(" : ", 1)
            courant["cote"] = "demande"
            courant["demande"].append(texte)
        elif courant["cote"]:
            courant[courant["cote"]].append(ligne)
    if courant:
        tours.append(courant)
    base = datetime.strptime(jour, "%Y-%m-%d")
    n = 0
    for i, t in enumerate(tours):
        quand = base.replace(hour=t["h"][0], minute=t["h"][1]) + timedelta(milliseconds=i)
        demande, reponse = "\n".join(t["demande"]).strip(), "\n".join(t["reponse"]).strip()
        if not demande:
            continue
        tour = {"ts": round(quand.timestamp(), 3), "heure": quand.isoformat(timespec="seconds"), "session": f"{jour}_import",
                "qui": t["qui"] or "Samir", "origine": "import", "demande": _court(nettoyer(demande), 4000),
                "reponse": _court(nettoyer(reponse), 4000), "outils": []}
        _ajouter_ligne(cible, json.dumps(tour, ensure_ascii=False))
        n += 1
    return n


def rattraper(jours: int = 2) -> int:
    """Au démarrage : les conversations des `jours` derniers jours d'avant le fil y entrent (une fois)."""
    return sum(importer_conversations(f"{datetime.now() - timedelta(days=j):%Y-%m-%d}") for j in range(jours))


# ── gardien : démarrage, inactivité, rétention ──────────────────────────────────
def purger(jours: int | None = None) -> int:
    jours = jours if jours is not None else _env_int("JARVIS_FIL_RETENTION_DAYS", 3650)
    if jours <= 0 or not ROOT.is_dir():
        return 0
    limite = (datetime.now() - timedelta(days=jours)).strftime("%Y-%m-%d")
    limite_prive = (datetime.now() - timedelta(days=min(jours, 90))).strftime("%Y-%m-%d")   # le fil privé d'un autre adulte ne s'allonge pas
    n = 0
    for f in [*ROOT.glob("*.jsonl"), *(ROOT / "sessions").glob("*.json"), *(ROOT / "prive").glob("*/*.jsonl")]:
        if f.name[:10] < (limite_prive if "prive" in f.parts else limite):
            f.unlink(missing_ok=True)
            n += 1
    return n


async def fermer_si_endormie(maintenant: float | None = None) -> dict[str, Any] | None:
    """Résume la session courante si elle dort depuis plus que le délai (ou si on le force au démarrage)."""
    etat = lire_etat()
    maintenant = maintenant or time.time()
    if etat.get("tours") and not etat.get("resumee") and maintenant - float(etat.get("dernier") or 0) > _idle_s():
        return await resumer(etat["session"])
    return None


async def au_demarrage() -> None:
    """Au démarrage du Core : la session d'avant l'arrêt est close et résumée (le Core est reparti de zéro)."""
    etat = lire_etat()
    if etat.get("tours") and not etat.get("resumee"):
        await resumer(etat["session"])


def arret() -> None:
    """Arrêt propre : tout ce qui est en file est écrit (le résumé se fera au démarrage suivant)."""
    vider()


async def gardien() -> None:
    """Tâche de fond du Core : résumé de la session d'avant, puis une veille par minute sur l'inactivité."""
    _boucle["loop"] = asyncio.get_running_loop()
    if not actif():
        return
    await asyncio.to_thread(purger)
    try:
        n = await asyncio.to_thread(rattraper)
        if n:
            logger.info("fil · %d échange(s) d'avant le fil repris des conversations", n)
    except Exception as exc:  # noqa: BLE001
        logger.warning("fil · reprise des conversations : %s", exc)
    try:
        await au_demarrage()
    except Exception as exc:  # noqa: BLE001
        logger.warning("fil · démarrage : %s", exc)
    while True:
        await asyncio.sleep(60)
        try:
            while _a_resumer:
                await resumer(_a_resumer.pop(0))
            await fermer_si_endormie()
        except Exception as exc:  # noqa: BLE001
            logger.warning("fil · veille : %s", exc)
