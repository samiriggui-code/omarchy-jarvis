"""Actions CRITIQUES (cahier des charges §5.3) : la parole ET le visage du propriétaire, jamais à distance.

`exiger(kind, *params, what=...)` garde une action critique (alimentation d'une machine, production, porte, commande
sur une autre machine…). Elle passe seulement si, dans cet ordre :
  1. la demande ne vient pas d'une session distante (passerelle des sessions Claude, `salon_gateway`) : sinon
     « impossible à distance », rien n'est fait, le propriétaire la redemande devant Jarvis ;
  2. le visage du propriétaire a été reconnu par la caméra du Core il y a moins de `JARVIS_CRITIQUE_VISAGE_S`
     secondes (60 par défaut) : sinon la consigne « regardez la caméra et dites « qui suis-je » » (c'est la phrase qui
     déclenche `who_is_there`) ;
  3. l'accord du propriétaire, dit à voix haute (ou tapé) APRÈS la demande : la mécanique et le jeton de
     `owner_gate.require`, inchangés (même `kind`, mêmes paramètres). La demande entre dans la file d'accords
     (`accords.py`) marquée critique : un « oui » venu de WhatsApp, de ntfy, du téléphone ou de l'interface n'y vaut
     jamais (un « non » de n'importe où la referme).
`JARVIS_CRITIQUE_VISAGE=0` : retour à l'accord vocal seul (le refus à distance reste).

D'où vient « visage reconnu » : `camera_tools.who_is_there` (et la vérification de visage de face_enroll / voice_enroll)
ouvre la caméra du Core, passe les images au moteur de visages (`vision/face_engine.py`, verdict FACE_SUCCESS) et
appelle `visage_vu()`. Seule une identification POSITIVE du propriétaire (prénom de `foyer.owner()`) ouvre la fenêtre ;
un autre visage, reconnu ou non, devant la caméra la referme. Rien d'autre ne l'ouvre : ni la voix (`personas.set_speaker`
est aussi posé par l'empreinte vocale), ni une image envoyée par une page, ni le modèle.
"""
from __future__ import annotations

import json
import os
import time
from jarvis_core.socle.util.texte import ascii_puis_minuscules

FENETRE_S = 60.0

_visage: tuple[float, str] | None = None       # (instant, prénom) : dernière identification positive du propriétaire
_distant: tuple[str, int] | None = None        # (source, rang de la dernière phrase locale quand la demande est arrivée)


def _key(name: str) -> str:
    s = ascii_puis_minuscules(name or "")
    return "".join(c for c in s if c.isalnum())[:30]


def _proprietaire() -> str:
    from jarvis_core.socle.config import foyer

    return foyer.owner()


def fenetre_s() -> float:
    try:
        return max(5.0, float(os.environ.get("JARVIS_CRITIQUE_VISAGE_S", FENETRE_S)))
    except ValueError:
        return FENETRE_S


def visage_requis() -> bool:
    return os.environ.get("JARVIS_CRITIQUE_VISAGE", "1").strip() != "0"


# ── Le visage ───────────────────────────────────────────────────────────────────────────────────────────────────────
def visage_vu(nom: str | None, *, visage_trouve: bool = True) -> None:
    """Verdict de la caméra du Core. `nom` = prénom reconnu (FACE_SUCCESS), None = visage inconnu ou personne.

    Propriétaire reconnu → la fenêtre s'ouvre. Un autre visage (reconnu ou inconnu) → elle se referme : ce n'est plus
    lui qui est devant la caméra. Aucun visage → rien ne change."""
    global _visage
    if nom and _key(nom) == _key(_proprietaire()):
        _visage = (time.monotonic(), nom)
    elif nom or visage_trouve:
        _visage = None


def proprietaire_vu(nom: str | None) -> None:
    """Pour une vérification qui ne cherche pas le propriétaire (face_enroll d'un proche) : n'enregistre que du positif."""
    if nom and _key(nom) == _key(_proprietaire()):
        visage_vu(nom)


def visage_recent() -> bool:
    return _visage is not None and time.monotonic() - _visage[0] <= fenetre_s()


def visage_enregistre() -> bool:
    """Le propriétaire a-t-il un visage enregistré (profil SFace dans core/data/users/*/face_profile) ?"""
    try:
        from jarvis_core.auth.db import default_data_dir

        root = default_data_dir() / "users"
        cible = _key(_proprietaire())
        for f in root.glob("*/face_profile") if root.is_dir() else []:
            try:
                data = json.loads(f.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                continue
            if cible in (_key(str(data.get("username") or "")), _key(f.parent.name)):
                return True
    except Exception:  # noqa: BLE001
        return True                                   # dans le doute : on exige le visage (refus qui explique quoi faire)
    return False


# ── La distance ─────────────────────────────────────────────────────────────────────────────────────────────────────
def signaler_distant(source: str) -> None:
    """Une demande arrive d'une session distante (passerelle des sessions Claude). Jusqu'à la prochaine phrase dite
    ou tapée sur place (owner_gate.heard), aucune action critique n'est possible."""
    global _distant
    from jarvis_core.socle.securite import owner_gate

    _distant = (str(source or "session distante")[:40], owner_gate.last_rank())


def distant() -> str | None:
    """La source distante en cours, ou None si la dernière parole est locale."""
    global _distant
    if _distant is None:
        return None
    from jarvis_core.socle.securite import owner_gate

    if owner_gate.last_rank() != _distant[1]:      # quelqu'un a parlé (ou tapé) sur place depuis : tour local
        _distant = None
        return None
    return _distant[0]


def reset() -> None:
    """Remise à zéro (tests)."""
    global _visage, _distant
    _visage = None
    _distant = None


# ── Le contrôle ─────────────────────────────────────────────────────────────────────────────────────────────────────
# Les trois refus, en textes seuls : `preconditions` ci-dessous et la garde unique (`garde.py`) disent les mêmes mots.
def texte_distant(what: str, src: str) -> str:
    return (f"IMPOSSIBLE À DISTANCE : {what} est une action critique et la demande vient d'une session distante "
            f"({src}). Rien n'est fait. Elle ne se fait que devant Jarvis, à la maison : dis-le simplement ; le "
            "propriétaire la redemandera de vive voix, face à la caméra.")


def texte_sans_profil(what: str) -> str:
    return (f"RIEN N'EST FAIT : {what} est une action critique, elle demande le visage du propriétaire, et aucun "
            "visage du propriétaire n'est enregistré. Propose-lui d'enregistrer son visage (face_enroll, face à la "
            "caméra), puis de redemander. (Réglage de secours : JARVIS_CRITIQUE_VISAGE=0, l'accord vocal seul.)")


def texte_sans_visage(what: str, s: int) -> str:
    return (f"RIEN N'EST FAIT : {what} est une action critique : il faut le visage du propriétaire reconnu à la "
            f"caméra (moins de {s} secondes) PUIS son accord à voix haute. Dis-lui : « Regardez la caméra et dites "
            "« qui suis-je ». » Quand il le dit, appelle who_is_there ; s'il est reconnu, rappelle cet outil avec "
            "exactement les mêmes paramètres : son accord lui sera alors demandé.")


def preconditions(what: str) -> str | None:
    """Distance et visage seulement (pour un accord qui n'est pas owner_gate, ex. « je confirme le déploiement de »).
    None = on peut passer à l'accord ; sinon le message à rendre au modèle."""
    if src := distant():
        return texte_distant(what, src)
    if not visage_requis():
        return None
    s = int(fenetre_s())
    if not visage_enregistre():
        return texte_sans_profil(what)
    if not visage_recent():
        return texte_sans_visage(what, s)
    return None


def exiger(kind: str, *params: object, what: str) -> str | None:
    """`None` = autorisé (jeton owner_gate consommé). Sinon le message à rendre au modèle (rien n'est fait)."""
    if refus := preconditions(what):
        return refus
    from jarvis_core.socle.securite import owner_gate

    refus = owner_gate.require(kind, *params, what=what, critique=True)
    if refus and visage_requis():
        refus += (f" Action critique : le visage du propriétaire est reconnu ; s'il s'écoule plus de {int(fenetre_s())} "
                  "secondes avant son accord, il faudra redire « qui suis-je » face à la caméra.")
    return refus
