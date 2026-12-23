"""Le diagnostic de Jarvis par lui-même (14/10) : relit son journal et relève les anomalies de son fonctionnement.

Lu dans le brief du matin et du soir (`brief_tools.py`) et à la demande (outil `diagnostic`), pour que le propriétaire
jette un coup d'œil, corrige les bugs ou tranche les décisions. Lecture seule : rien n'est corrigé ni relancé ici.

Ce qui est relu : le journal systemd des services de Jarvis (`JARVIS_DIAGNOSTIC_SERVICES`) sur les dernières heures.
Les lignes sont reconnues par des RÈGLES (motif → type, gravité, titre) et regroupées par SIGNATURE (le message sans ses
nombres, identifiants, chemins variables ni texte cité) : une anomalie = un titre, un nombre, une première et une
dernière heure, un exemple. Types :
  - bug        : plantage dans le code (traceback, exception, échec du cerveau) ;
  - panne      : un service ou un appareil qui ne répond pas (voicebox, enceinte du salon, service arrêté) ;
  - échec      : une action qui n'a pas abouti (envoi WhatsApp, ouverture, délai dépassé) ;
  - matériel   : micro, caméra, gestes (bruit des pilotes, souvent sans conséquence) ;
  - réglage    : quelque chose de mal configuré ou absent (manifeste, modèle, dépendance) ;
  - refus      : une requête non traitée (phrase ignorée ou refusée, accès refusé) — pour info.
Une anomalie vue plusieurs jours de suite (`~/.local/state/jarvis/diagnostic-historique.json`) devient une DÉCISION à
prendre (corriger, régler ou accepter). Le résultat est gardé dans Obsidian (`Jarvis/Diagnostics/`).

Jamais de phrase entendue ni de texte cité : les lignes « entendu · », les annonces et tout ce qui est entre « » sont
écartés ou masqués, et le texte passe par la garde mémoire (secrets).
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import time
from dataclasses import asdict, dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, Iterable

HISTORIQUE = Path.home() / ".local/state/jarvis/diagnostic-historique.json"
SERVICES = "jarvis-core,jarvis-interface,jarvis-whatsapp,jarvis-artifacts,jarvis-mdns,autark"
GRAVITE = {"bug": 3, "panne": 3, "échec": 2, "réglage": 2, "matériel": 1, "refus": 1}

# Lignes écartées d'office : la vie privée (ce qui est entendu, annoncé) et le bruit connu sans valeur.
_ECARTER = re.compile(r"entendu · |annonce · |Cache vocal · \{|'error': None|absl::InitializeLog|websockets\.server\] "
                      r"(connection|HTTP)|transcription \d|mot de passe|password|/favicon\.ico", re.I)

# (motif, type, titre) dans l'ordre : la première règle qui correspond l'emporte.
REGLES: list[tuple[re.Pattern[str], str, str]] = [(re.compile(m, re.I), t, titre) for m, t, titre in [
    (r"AgentBrain échec", "bug", "Le cerveau a échoué à répondre"),
    (r"résultat en erreur : error_max_turns", "réglage", "Le cerveau a atteint son plafond de tours"),
    (r"résultat en erreur : (\w+)", "bug", "Tour du cerveau en erreur"),
    (r"Failed with result|Main process exited, code=(?:killed|dumped)", "panne", "Un service s'est arrêté en erreur"),
    (r'"(?:GET|POST|PUT) [^"]*" 5\d\d', "bug", "Requête HTTP en erreur serveur (5xx)"),
    (r'"(?:GET|POST|PUT) [^"]*" (?:401|403)', "refus", "Requête HTTP refusée (jeton ou appareil)"),
    (r'"(?:GET|POST|PUT) [^"]*" (?:400|404|405|415|422|429)', "refus", "Requête HTTP rejetée"),
    (r"alsa|pa_linux_alsa|PaAlsaStream", "matériel", "Micro : décrochages du flux audio (ALSA)"),
    (r"Calculator::Process|CalculatorGraph::Run|mediapipe", "matériel", "Gestes : erreurs du moteur de vision"),
    (r"cap_v4l|VIDEOIO|/dev/video", "matériel", "Caméra : délai ou périphérique absent"),
    (r"non envoyé", "échec", "Un envoi n'est pas parti"),
    (r"voicebox injoignable", "panne", "Voix locale (voicebox) injoignable"),
    (r"→ degraded|injoignable|ne répond plus|Connection refused|unreachable", "panne", "Un service ne répond pas"),
    (r"timed out|timeout|délai dépassé|TimeoutError", "échec", "Délai dépassé"),
    (r"manifeste absent|No module named|pas de modèle|non configuré|absent\b", "réglage", "Élément manquant ou non configuré"),
    (r"IGNORÉE|REFUSÉE|refusé", "refus", "Requête non traitée (ignorée ou refusée)"),
    (r"échec|échoué|échouée|impossible|introuvable|failed|indisponible|non démarré|pas envoyé|Exception|Error\b",
     "échec", "Échec"),
]]
# Ce qui est CITÉ dans une ligne n'en dit pas l'issue : le texte entre « » (une phrase, une réponse) et les arguments
# d'un appel d'outil (« agent → outil X {'text': 'sudo timeout 20 …'} » n'est pas un délai dépassé, 21/12). Les règles
# lisent la ligne sans eux.
_CITE = re.compile(r"«[^»]*»")
_ARGUMENTS = re.compile(r"(→ outil \S+).*")


def a_classer(message: str) -> str:
    """La ligne telle que les règles la lisent : sans texte cité ni arguments d'outil."""
    return _ARGUMENTS.sub(r"\1", _CITE.sub("«…»", message))


_EXC = re.compile(r"^(?:[A-Za-z_][\w.]*\.)?([A-Z]\w*(?:Error|Exception|Exit|Interrupt|Timeout)\w*)\b:?\s?(.*)$")
_CADRE = re.compile(r'^\s*File "([^"]*jarvis_core/[^"]+)", line \d+, in (\w+)')


@dataclass
class Anomalie:
    type: str
    titre: str
    signature: str
    nombre: int = 0
    premiere: float = 0.0
    derniere: float = 0.0
    exemple: str = ""
    service: str = ""
    ou: str = ""                                # pour un bug : fichier et fonction du code de Jarvis
    jours: int = 1                              # jours où elle a été vue (historique)
    decision: bool = False
    gravite: int = field(default=1)

    def heure(self, t: float) -> str:
        return datetime.fromtimestamp(t).strftime("%d/%m %H:%M")


def services() -> list[str]:
    return [s.strip() for s in os.environ.get("JARVIS_DIAGNOSTIC_SERVICES", SERVICES).split(",") if s.strip()]


def _filtrer(texte: str) -> str:
    texte = re.sub(r"«[^»]*»", "«…»", texte)
    try:
        from jarvis_core.socle.securite.memory_guard import sanitize

        texte = sanitize(texte, source="diagnostic")
    except Exception:  # noqa: BLE001
        pass
    return texte.strip()


def signature(message: str) -> str:
    """Le message sans ce qui change d'une fois à l'autre."""
    s = re.sub(r"«[^»]*»", "«…»", message)
    s = re.sub(r"\b[0-9a-f]{8,}\b|\b[A-Za-z0-9_-]*\d[A-Za-z0-9_-]{6,}\b", "#", s)      # identifiants
    s = re.sub(r"\d+(?:[.,]\d+)?", "N", s)
    s = re.sub(r"\{[^}]{40,}\}", "{…}", s)
    return re.sub(r"\s+", " ", s).strip()[:160]


def _journal(heures: float, unites: Iterable[str]) -> list[dict[str, Any]]:
    cmd = ["journalctl", "--user", "--no-pager", "-o", "json", "--since", f"-{max(1, int(heures * 60))}min",
           "--output-fields=MESSAGE,_SYSTEMD_USER_UNIT,UNIT,USER_UNIT,__REALTIME_TIMESTAMP"]
    for u in unites:
        cmd += ["-u", u]
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=60)
    except (OSError, subprocess.SubprocessError):
        return []
    lignes = []
    for brut in r.stdout.splitlines():
        try:
            d = json.loads(brut)
        except ValueError:
            continue
        msg = d.get("MESSAGE")
        if isinstance(msg, list):                  # message binaire : octets
            try:
                msg = bytes(msg).decode(errors="replace")
            except (TypeError, ValueError):
                continue
        lignes.append({"t": int(d.get("__REALTIME_TIMESTAMP", 0)) / 1e6, "msg": str(msg or ""),
                       "service": str(d.get("_SYSTEMD_USER_UNIT") or d.get("USER_UNIT") or d.get("UNIT") or "")
                       .removesuffix(".service")})
    return lignes


def analyser_lignes(lignes: list[dict[str, Any]]) -> list[Anomalie]:
    """Lignes du journal → anomalies regroupées (sans historique)."""
    groupes: dict[str, Anomalie] = {}

    def noter(type_: str, titre: str, sig: str, t: float, exemple: str, service: str, ou: str = "") -> None:
        cle = f"{type_}|{sig}"
        a = groupes.get(cle)
        if a is None:
            a = groupes[cle] = Anomalie(type_, titre, sig, premiere=t, exemple=_filtrer(exemple)[:240], service=service,
                                        ou=ou, gravite=GRAVITE.get(type_, 1))
        a.nombre += 1
        a.premiere, a.derniere = min(a.premiere, t), max(a.derniere, t)

    i = 0
    while i < len(lignes):
        l = lignes[i]
        msg = l["msg"].rstrip()
        if msg.startswith("Traceback (most recent call last)"):
            # Un plantage : on lit la pile jusqu'à la ligne de l'exception (même service, quelques secondes).
            ou, fin, j = "", "", i + 1
            while j < len(lignes) and j - i < 80 and lignes[j]["service"] == l["service"] and lignes[j]["t"] - l["t"] < 5:
                m = lignes[j]["msg"].rstrip()
                if c := _CADRE.match(m):
                    ou = f"{c.group(1).split('jarvis_core/', 1)[1]} · {c.group(2)}"
                if (e := _EXC.match(m)) and not m.startswith((" ", "\t")):
                    fin = m
                    break
                j += 1
            exc = _EXC.match(fin)
            titre = f"Plantage : {exc.group(1)}" if exc else "Plantage dans le code"
            noter("bug", titre, signature(f"{fin} @ {ou}"), l["t"], fin or msg, l["service"], ou)
            i = j + 1
            continue
        if not msg or msg.startswith((" ", "\t")) or _ECARTER.search(msg):
            i += 1
            continue
        lu = a_classer(msg)
        for motif, type_, titre in REGLES:
            if motif.search(lu):
                noter(type_, titre, signature(msg), l["t"], msg, l["service"])
                break
        i += 1
    return sorted(groupes.values(), key=lambda a: (-a.gravite, -a.nombre))


def _historique(anomalies: list[Anomalie]) -> None:
    """Jours où chaque signature a été vue ; trois jours ou plus → décision à prendre."""
    try:
        h = json.loads(HISTORIQUE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        h = {}
    jour = time.strftime("%Y-%m-%d")
    for a in anomalies:
        cle = f"{a.type}|{a.signature}"
        jours = sorted(set(h.get(cle, [])) | {jour})[-30:]
        h[cle] = jours
        a.jours = len(jours)
        a.decision = a.jours >= 3 and a.type in ("bug", "panne", "échec", "réglage")
    if len(h) > 2000:
        h = dict(sorted(h.items(), key=lambda kv: kv[1][-1])[-1000:])
    HISTORIQUE.parent.mkdir(parents=True, exist_ok=True)
    HISTORIQUE.write_text(json.dumps(h, ensure_ascii=False), encoding="utf-8")


def analyser(heures: float = 24.0, *, garder: bool = True) -> dict[str, Any]:
    """Le diagnostic des `heures` passées. → {periode_h, anomalies[...], compte{type: n}, decisions, note}."""
    t0 = time.time()
    anomalies = analyser_lignes(_journal(heures, [f"{s}.service" for s in services()]))
    if garder:
        _historique(anomalies)
    compte: dict[str, int] = {}
    for a in anomalies:
        compte[a.type] = compte.get(a.type, 0) + a.nombre
    res = {"periode_h": heures, "quand": datetime.now().strftime("%Y-%m-%d %H:%M"), "duree_s": round(time.time() - t0, 1),
           "anomalies": [asdict(a) | {"premiere_h": a.heure(a.premiere), "derniere_h": a.heure(a.derniere)}
                         for a in anomalies[:40]],
           "compte": compte, "decisions": sum(a.decision for a in anomalies)}
    if garder:
        res["note"] = _note(res)
    return res


def texte(res: dict[str, Any], *, max_lignes: int = 12) -> str:
    an = res.get("anomalies") or []
    if not an:
        return f"Diagnostic ({res['periode_h']:.0f} h) : aucune anomalie relevée."
    c = res.get("compte") or {}
    lignes = [f"Diagnostic des {res['periode_h']:.0f} dernières heures : " + ", ".join(f"{n} {t}" for t, n in c.items())
              + (f" ; {res['decisions']} décision(s) à prendre." if res.get("decisions") else ".")]
    for a in an[:max_lignes]:
        lignes.append(f"- [{a['type']}] {a['titre']} ×{a['nombre']} (dernière {a['derniere_h']}"
                      + (f", {a['ou']}" if a.get("ou") else "") + (f", vue {a['jours']} jours → DÉCISION" if a.get("decision") else "")
                      + f") : {a['exemple'][:140]}")
    return "\n".join(lignes)


def _note(res: dict[str, Any]) -> str:
    try:
        from jarvis_core.modules.memoire.memoire.notes_tools import _vault

        v = _vault()
        if v is None or not v.is_dir():
            return ""
        f = v / "Jarvis" / "Diagnostics" / f"{res['quand'].replace(':', 'h')}.md"
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(f"# Diagnostic du {res['quand']}\n\n" + texte(res, max_lignes=40) + "\n", encoding="utf-8")
        return str(f.relative_to(v))
    except Exception:  # noqa: BLE001
        return ""


__all__ = ["Anomalie", "REGLES", "a_classer", "analyser", "analyser_lignes", "services", "signature", "texte"]
