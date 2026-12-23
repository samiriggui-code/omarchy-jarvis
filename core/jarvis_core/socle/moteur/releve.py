"""La relève hors conversation : ce qui tournait sur Claude seul (atelier, missions, artefacts, pages web, traductions)
continue sur Grok puis Mistral quand Claude est en limite, sans crédit ou sans clé (14/12, Samir : « basculer
automatiquement entre les cerveaux pour toutes les capacités »). La conversation, elle, bascule par ``MoteurBascule``.

L'ordre est celui de la chaîne du cerveau (``JARVIS_CHAINE``) ; seuls comptent les fournisseurs qui ont une clé.
``JARVIS_BASCULE=0`` coupe aussi cette relève.
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import re
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from jarvis_core.socle.moteur import moteur as M

logger = logging.getLogger("jarvis.releve")


@dataclass(frozen=True)
class Fournisseur:
    nom: str
    url: str
    cle: str
    modele: str

    def message(self, messages: list[dict[str, Any]], outils: list[dict[str, Any]], delai: float) -> dict[str, Any]:
        return M._http_compatible(self.url, self.cle, self.modele, messages, outils, delai=delai)


def fournisseurs() -> list[Fournisseur]:
    if os.environ.get("JARVIS_BASCULE", "").strip() == "0" or M.local_seulement():
        return []  # local seulement : Grok et Mistral sont en ligne, la relève hors conversation se tait
    connus = {
        "grok": (M._GROK_URL, M.cle_xai(), M.MoteurGrok),
        "mistral": (M._MISTRAL_URL, M._cle_env("MISTRAL_API_KEY"), M.MoteurMistral),
        "gpt": (M._OPENAI_URL, M._cle_env("OPENAI_API_KEY"), M.MoteurOpenAI),
    }
    chaine = [n for n in re.split(r"[\s,;]+", os.environ.get("JARVIS_CHAINE", "").lower()) if n in connus]
    rendus = []
    for nom in dict.fromkeys([*chaine, *connus]):
        url, cle, cls = connus[nom]
        modele = os.environ.get(cls.var_modele, "").strip() or cls.modele_defaut
        if cle and modele:  # gpt n'a pas de modèle par défaut : sans réglage, il ne relaie pas
            rendus.append(Fournisseur(nom, url, cle, modele))
    return rendus


def completer(prompt: str, *, system: str = "", delai: float = 120.0) -> str:
    """Un texte, sans outil, par le premier fournisseur qui répond. Bloquant. Lève ``MoteurIndisponible`` sinon."""
    messages = [{"role": "system", "content": system}] if system else []
    messages.append({"role": "user", "content": prompt})
    pannes = []
    for f in fournisseurs():
        try:
            texte = str(f.message(messages, [], delai).get("content") or "").strip()
        except M.MoteurIndisponible as exc:
            pannes.append(f"{f.nom} : {exc}")
            continue
        if texte:
            logger.info("relève · %s répond à la place de Claude", f.nom)
            return texte
        pannes.append(f"{f.nom} : réponse vide")
    raise M.MoteurIndisponible(" ; ".join(pannes) or "aucune relève configurée")


def _refus(reponse: dict[str, Any]) -> str:
    sortie = (reponse or {}).get("hookSpecificOutput") or {}
    if sortie.get("permissionDecision") == "deny":
        return str(sortie.get("permissionDecisionReason") or "refusé par la garde")
    return ""


async def refus_garde(garde: Any, outil: str, args: dict[str, Any]) -> str:
    """La même garde que pour Claude (crochet PreToolUse), pour un outil appelé par Grok ou Mistral. "" : permis.
    L'outil porte le nom de son vrai serveur : sous un autre, la garde le prendrait pour un outil extérieur."""
    from jarvis_core.brain.omarchy_tools import serveur_de

    return _refus(await garde({"tool_name": f"mcp__{serveur_de(outil)}__{outil}", "tool_input": args}, None, None))


async def travailler(
    f: Fournisseur,
    *,
    system: str,
    prompt: str,
    outils: list[Any],
    garde: Any,
    tours: int,
    suivre: Callable[[str, dict[str, Any]], None] | None = None,
    delai: float = 120.0,
) -> str:
    """Un travail de fond avec des outils de Jarvis, chacun soumis à `garde`. → le compte rendu final."""
    par_nom = {o.name: o for o in outils}
    schemas = [M._schema_outil(o) for o in outils]
    messages: list[dict[str, Any]] = [{"role": "system", "content": system}, {"role": "user", "content": prompt}]
    for reste in range(max(1, tours), 0, -1):
        if reste == 1:
            messages.append({"role": "user", "content": "Plus aucun outil : rends maintenant ton compte rendu final."})
        rep = await asyncio.to_thread(f.message, messages, [] if reste == 1 else schemas, delai)
        appels = rep.get("tool_calls") or []
        texte = str(rep.get("content") or "").strip()
        if not appels or reste == 1:
            if not texte:
                raise M.MoteurIndisponible("réponse vide")
            return texte
        messages.append({"role": "assistant", "content": rep.get("content") or "", "tool_calls": appels})
        for appel in appels:
            nom = M._nom_fonction(appel)
            args = M._arguments_outil((appel.get("function") or {}).get("arguments"))
            if suivre is not None:
                suivre(nom, args)
            if nom not in par_nom:
                rendu = f"outil inconnu : {nom}"
            elif refus := await refus_garde(garde, nom, args):
                rendu = refus
            else:
                try:
                    rendu = M._texte_outil(await par_nom[nom].handler(args))
                except Exception as exc:  # noqa: BLE001 — l'outil a échoué : le modèle en tient compte
                    rendu = f"erreur : {exc}"
            messages.append({"role": "tool", "tool_call_id": str(appel.get("id") or nom), "content": rendu[:60_000]})
    raise M.MoteurIndisponible("réponse vide")


def tableau_json(texte: str) -> Any:
    """Le premier JSON (objet ou tableau) d'une réponse, même entourée de texte ou de ```."""
    m = re.search(r"\{.*\}|\[.*\]", texte, re.S)
    if not m:
        raise ValueError("pas de JSON dans la réponse")
    return json.loads(m.group(0))


__all__ = ["Fournisseur", "completer", "fournisseurs", "refus_garde", "tableau_json", "travailler"]
