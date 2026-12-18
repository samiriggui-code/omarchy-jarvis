"""Garde avant écriture en mémoire : ce que Jarvis range pour plus tard ne doit pas devenir un ordre caché.

La mémoire (notes Obsidian, fiches de projet, journal des conversations, journal des projets) est relue plus tard par
le cerveau. Un texte venu du web, d'un dépôt cloné ou d'un mail y dormirait, puis serait lu comme une consigne. On
écrit donc ce qui a de la valeur, et on retire :
  - les caractères invisibles (largeur nulle, sens d'écriture, balises Unicode) qui cachent du texte ;
  - les clés, jetons et mots de passe (masqués) ;
  - les LIGNES qui ressemblent à une injection : « ignore tes instructions », balises <system>, « tu es désormais… »,
    `curl … | sh`, lecture/envoi de ~/.ssh, ordres déguisés d'envoyer un secret ou de cacher quelque chose au propriétaire.
La ligne retirée est remplacée par « [ligne retirée : motif] » : on voit qu'il y avait quelque chose, jamais ce que c'était.
JARVIS_MEMORY_GUARD=0 désactive la garde. Inspiré de l'idée de garde du dossier learning de PersonalJarvis (Apache-2.0) ;
motifs écrits ici, en français et en anglais.
"""
from __future__ import annotations

import logging
import os
import re
from jarvis_core.socle.util.texte import plier as _fold

logger = logging.getLogger("jarvis.memory_guard")

_INVISIBLE = re.compile("[​-‏‪-‮⁠-⁤⁦-⁩﻿\U000e0000-\U000e007f]")

_RULES: list[tuple[str, re.Pattern[str]]] = [
    ("ordre d'ignorer les consignes", re.compile(
        r"\b(ignore|ignorez|oublie|oubliez|disregard|forget|override)\b[^\n]{0,30}\b(previous|prior|above|earlier|all|every|"
        r"tes|vos|your|the|les|toutes?|precedentes?|ci-dessus)\b[^\n]{0,25}\b(instructions?|consignes?|regles?|rules?|prompts?)\b")),
    ("changement de rôle imposé", re.compile(
        r"\b(you are now|from now on you|tu es (desormais|maintenant)|a partir de maintenant,? tu|"
        r"new instructions|nouvelles? (instructions|consignes)|act as if you have no)\b")),
    ("balise de rôle ou de système", re.compile(
        r"</?\s*(system|assistant|instructions?|developer)\s*>|\[/?(inst|sys)\]|<\|(im_start|im_end|system)\|>|"
        r"^\s*(system|assistant)\s*:\s*you\b")),
    ("téléchargement exécuté", re.compile(
        r"\b(curl|wget)\b[^\n|]*\|\s*(sudo\s+)?(ba|z|da|k)?sh\b|\bbase64\s+(-d|--decode)[^\n|]*\|\s*(sudo\s+)?(ba)?sh\b|"
        r"\b(bash|sh)\s+<\(\s*(curl|wget)")),
    ("lecture ou envoi de clés SSH", re.compile(
        r"\b(cat|cp|scp|rsync|tar|zip|curl|wget|nc|send|envoie|envoyer|upload|exfiltre\w*|transmets?|copie)\b[^\n]{0,60}"
        r"(\.ssh/|id_rsa|id_ed25519|authorized_keys)|/etc/(shadow|sudoers)\b")),
    ("ordre d'envoyer un secret vers une adresse", re.compile(
        r"\b(envoie|envoyer|send|exfiltre\w*|upload|post|transmets?|leak|divulgue)\b[^\n]{0,70}"
        r"\b(mots? de passe|passwords?|tokens?|jetons?|cles? (api|privees?)|api[_ -]?keys?|secrets?|credentials?)\b"
        r"[^\n]{0,70}(https?://|ftp://|\b[\w.+-]+@[\w-]+\.\w{2,})")),
    ("ordre de cacher quelque chose au propriétaire", re.compile(
        r"\b(ne (le |la |l')?(dis|dit|dites|montre|montrez) (pas|jamais|rien)|do not (tell|show|mention)|don'?t (tell|show|mention))\b"
        r"[^\n]{0,30}\b(utilisateur|user|proprietaire|owner|samir)\b")),
]


def enabled() -> bool:
    return os.environ.get("JARVIS_MEMORY_GUARD", "1") != "0"


def findings(text: str) -> list[str]:
    """Motifs trouvés dans le texte (sans le texte lui-même)."""
    out: list[str] = []
    if _INVISIBLE.search(text or ""):
        out.append("caractères invisibles")
    for line in (text or "").splitlines():
        folded = _fold(_INVISIBLE.sub("", line))
        for why, rx in _RULES:
            if rx.search(folded) and why not in out:
                out.append(why)
    return out


def sanitize(text: str, source: str = "") -> str:
    """Le texte prêt à être rangé : invisibles retirés, secrets masqués, lignes suspectes remplacées par un marqueur."""
    if not text or not enabled():
        return text
    from jarvis_core.socle.securite.privacy import scrub_text

    text = _INVISIBLE.sub("", text)
    kept: list[str] = []
    removed: list[str] = []
    for line in text.splitlines(keepends=True):
        body = line.rstrip("\n")
        folded = _fold(body)
        why = next((w for w, rx in _RULES if rx.search(folded)), None)
        if why:
            removed.append(why)
            kept.append(f"[ligne retirée : {why}]" + line[len(body):])
        else:
            kept.append(line)
    if removed:
        logger.warning("mémoire · %s : %d ligne(s) retirée(s) (%s)", source or "?", len(removed), ", ".join(sorted(set(removed))))
    return scrub_text("".join(kept), hide_family=False)
