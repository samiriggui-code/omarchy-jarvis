"""Projets protégés : Jarvis propose, il ne met jamais en production de lui-même.

Pour 304NotModified, IchiVol et les projets clients (GSMS, la pizzeria), les règles
du propriétaire sont tenues ici, en code, et pas seulement dans les consignes :

- le travail se fait sur une branche ``jarvis/<sujet>``, jamais sur la branche principale ;
- Claude Code n'y a ni ``git`` (donc pas de push), ni ``docker``, ni ``ssh`` ;
- avant tout commit, le diff est contrôlé : secrets, prix, quotas, plafonds et routage
  de ``/internal`` arrêtent tout ; facturation, authentification et clés d'API sont signalées ;
- un déploiement exige que le propriétaire ait lui-même dit « je confirme le déploiement
  de <projet> » (voix ou clavier, jamais un geste), pour un commit précis, une seule fois.

Liste complétable sans toucher au code : JARVIS_PROTECTED_PROJECTS=projetA,projetB.
"""
from __future__ import annotations

import os
import re
import time
from dataclasses import dataclass, field
from jarvis_core.socle.util.texte import ascii_puis_minuscules, ascii_puis_minuscules as _fold

# Variables et fichiers qu'aucune modification proposée par Jarvis ne touche sans demande explicite.
_COMMON_FORBIDDEN_PATHS = (r"(^|/)\.env($|\.(?!example$))", r"(^|/)[^/]*\.(pem|key|p12)$", r"(^|/)id_(rsa|ed25519)")
_COMMON_FORBIDDEN_LINES = (
    r"-----BEGIN [A-Z ]*PRIVATE KEY-----",
    r"\bsk-(ant|or)-[A-Za-z0-9_-]{8,}",
    r"\b(api[_-]?key|secret|token|password|passwd)\b\s*[:=]\s*['\"][^'\"\s]{12,}['\"]",
)
# Sujets à signaler en tête de PR (chemin du fichier ou ligne modifiée).
_SENSITIVE = {
    "facturation": r"factur|billing|invoice|price|prix|quota|cost_eur|payment|paiement|stripe|tarif",
    "authentification": r"\bauth|login|password|mot_de_passe|session|require_admin|throttle",
    "clés d'API": r"api[_-]?key|create_key|presented_key|admin_token|\bkeys?\b",
}


@dataclass(frozen=True)
class Policy:
    name: str
    client: bool = False                      # données qui ne sont pas au propriétaire : prudence maximale
    forbidden_paths: tuple[str, ...] = ()
    forbidden_lines: tuple[str, ...] = ()
    checks: tuple[str, ...] = ()              # vérifications lancées avant le commit (dans le dossier du projet)
    notes: tuple[str, ...] = field(default=())  # consignes ajoutées au brief de Claude Code


_304 = Policy(
    "304NotModified",
    forbidden_paths=(r"^deploy/", r"(^|/)304notmodified\.env$"),
    forbidden_lines=(
        r"PRICE_PER_REQUEST_EUR", r"FREE_QUOTA", r"SERVICE_DAILY_CAP_EUR", r"ADMIN_TOKEN",
        r"/etc/304notmodified\.env", r"PathPrefix\(\s*`?/internal",
    ),
    checks=(".venv/bin/ruff check .", ".venv/bin/ruff format --check .", ".venv/bin/python -m pytest -q tests"),
    notes=(
        "Ne touche jamais aux secrets (/etc/304notmodified.env, ADMIN_TOKEN, clés d'API), aux quotas, aux prix "
        "(PRICE_PER_REQUEST_EUR, FREE_QUOTA) ni à SERVICE_DAILY_CAP_EUR.",
        "Les routes /internal/* ne doivent jamais être exposées sur Internet ni routées par Traefik.",
        "Aucune vraie question ni réponse d'utilisateur dans le code, les tests ou la documentation : "
        "exemples inventés ou anonymisés uniquement.",
    ),
)
_ICHIVOL = Policy("IchiVol")
_CLIENT_NOTE = ("Projet client : ce ne sont pas les données du propriétaire. Aucune donnée réelle (clients, "
                "commandes, élèves, factures) dans le code, les tests, les commits ou les logs.",)
_CLIENTS = tuple(Policy(n, client=True, notes=_CLIENT_NOTE)
                 for n in ("gsms-platform", "gsms-qualiopi", "Gsms-archify", "gsms-school-aps", "RestaurantOS"))

_KNOWN = {p.name.lower(): p for p in (_304, _ICHIVOL, *_CLIENTS)}


def policy(name: str) -> Policy | None:
    """La politique du projet (dossier ~/Projects/<name>), ou None s'il n'est pas protégé."""
    key = name.strip().lower()
    if key in _KNOWN:
        return _KNOWN[key]
    if key.startswith("gsms"):
        return Policy(name, client=True, notes=_CLIENT_NOTE)
    extra = {n.strip().lower() for n in os.environ.get("JARVIS_PROTECTED_PROJECTS", "").split(",") if n.strip()}
    return Policy(name) if key in extra else None


def is_protected(name: str) -> bool:
    return policy(name) is not None


def work_branch(subject: str) -> str:
    """« Ajouter une source officielle aux impôts » → jarvis/ajouter-une-source-officielle-aux-impots."""
    s = ascii_puis_minuscules(subject)
    s = re.sub(r"[^a-z0-9]+", "-", s).strip("-")[:48].rstrip("-")
    return f"jarvis/{s or 'amelioration'}"


# ── Contrôle du diff ─────────────────────────────────────────────────────────

@dataclass
class DiffReport:
    blockers: list[str] = field(default_factory=list)   # arrêt : on ne commite pas, on demande
    flags: list[str] = field(default_factory=list)      # à signaler en tête de PR

    @property
    def ok(self) -> bool:
        return not self.blockers


def _files(diff: str) -> dict[str, list[str]]:
    """Diff unifié → {fichier: lignes ajoutées ou retirées}."""
    out: dict[str, list[str]] = {}
    current: str | None = None
    for line in diff.splitlines():
        if line.startswith("diff --git "):
            m = re.match(r"diff --git a/(.+?) b/(.+)$", line) or re.match(r"diff --git \w/(.+?) \w/(.+)$", line)
            current = m.group(2) if m else None        # (2e forme : préfixes c/ i/ w/ de diff.mnemonicPrefix)
            if current is not None:
                out.setdefault(current, [])
        elif current is None or line.startswith(("+++", "---")):
            continue
        elif line[:1] in "+-" and line[:1]:
            out[current].append(line[1:])
    return out


def check_diff(name: str, diff: str) -> DiffReport:
    """Ce que le diff (``git diff`` unifié) a le droit de contenir pour ce projet."""
    pol = policy(name) or Policy(name)
    rep = DiffReport()
    paths = (*_COMMON_FORBIDDEN_PATHS, *pol.forbidden_paths)
    lines_rx = [re.compile(p, re.I) for p in (*_COMMON_FORBIDDEN_LINES, *pol.forbidden_lines)]
    files = _files(diff)
    if diff.strip() and not files:
        rep.blockers.append("diff illisible : je ne peux pas vérifier ce qu'il touche")     # jamais « rien vu = rien à signaler »
    for f, changed in files.items():
        if any(re.search(p, f) for p in paths):
            rep.blockers.append(f"fichier protégé modifié : {f}")
            continue
        for rx in lines_rx:
            if any(rx.search(l) for l in changed):
                rep.blockers.append(f"{f} : ligne touchant à « {rx.pattern} »")
        for flag, rx in _SENSITIVE.items():
            if flag not in rep.flags and (re.search(rx, f, re.I) or any(re.search(rx, l, re.I) for l in changed)):
                rep.flags.append(flag)
    return rep


def pr_banner(flags: list[str]) -> str:
    """Avertissement à mettre en tête de la PR (vide si rien à signaler)."""
    if not flags:
        return ""
    return f"> ⚠️ **Cette PR touche à : {', '.join(flags)}.** À relire avec attention avant tout merge.\n\n"


def task_rules(name: str, branch: str) -> str:
    """Consignes ajoutées au brief de Claude Code pour un projet protégé."""
    pol = policy(name) or Policy(name)
    return "\n".join((
        f"PROJET PROTÉGÉ. Tu travailles sur la branche {branch}, déjà créée : ne change pas de branche.",
        "Ne fais NI commit NI push : Jarvis vérifie le diff, lance les tests et commite lui-même.",
        "Aucun déploiement, aucune commande docker, ssh ou serveur.",
        *pol.notes,
    ))


# ── Accord de déploiement : la parole du propriétaire, pour un commit, une fois ──

_pending: dict[str, tuple[str, int, float]] = {}   # projet → (commit, rang de la dernière parole à la demande, instant)
_CONFIRM_S = 180.0


def heard(text: str, *, trusted: bool = True) -> None:
    """Une phrase de la personne (transcription vocale ou texte tapé) — jamais un geste ni une consigne interne.
    `trusted=False` : voix non reconnue comme un adulte du foyer, elle ne vaut jamais accord."""
    from jarvis_core.socle.securite import owner_gate

    owner_gate.heard(text, trusted=trusted)


def ask_deploy(project: str, commit: str) -> None:
    """Le déploiement de ce commit attend l'accord du propriétaire."""
    from jarvis_core.socle.securite import owner_gate

    _pending[project.lower()] = (commit, owner_gate.last_rank(), time.monotonic())


def confirmed_by_owner(project: str, commit: str) -> bool:
    """Vrai une seule fois, si la DERNIÈRE phrase du propriétaire, dite APRÈS la demande, est « je confirme le
    déploiement de <projet> » sans négation, pour le même commit et dans les 3 minutes."""
    from jarvis_core.socle.securite import owner_gate

    key = project.lower()
    asked = _pending.get(key)
    if asked is None or asked[0] != commit:
        return False
    said = owner_gate.last_phrase()
    rx = re.compile(rf"\bconfirm\w*\b.*\bdeploi\w*\b.*\b{re.escape(_fold(project))}\b")
    if owner_gate.last_rank() > asked[1] and time.monotonic() - asked[2] < _CONFIRM_S \
            and rx.search(_fold(said)) and not owner_gate.has_negation(said):
        del _pending[key]
        return True
    return False
