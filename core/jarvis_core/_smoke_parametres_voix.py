"""L'outil parametres : changer un réglage et parcourir le panneau, avec ses gardes (sans écrire le vrai jarvis.toml).

    cd core && .venv/bin/python -m jarvis_core._smoke_parametres_voix
"""
from __future__ import annotations

import asyncio
import sys

from jarvis_core.socle.config import config
from jarvis_core.socle.securite import owner_gate
from jarvis_core.socle.util import ui_hook
from jarvis_core.modules.corps.soi import parametres_tools as P

echecs = 0


def check(nom: str, ok: bool, detail: str = "") -> None:
    global echecs
    print(f"  {'OK' if ok else 'ÉCHEC'}  {nom}" + (f" — {detail}" if not ok else ""))
    echecs += 0 if ok else 1


def appel(**a: object) -> tuple[str, bool]:
    r = asyncio.run(P.parametres.handler(a))
    return r["content"][0]["text"], bool(r.get("is_error"))


ecrits: list[tuple[str, dict]] = []
config.set = lambda s, c, **k: (ecrits.append((s, c)) or ({}, {}))  # type: ignore[assignment]

check("réglage inconnu refusé", appel(action="regler", reglage="voix.rien", valeur=1)[1])
t, e = appel(action="regler", reglage="securite.garde_memoire", valeur=False)
check("la section Sécurité est refusée", e and "Sécurité" in t, t)
vrai_require = owner_gate.require
owner_gate.require = lambda *a, **k: "RIEN N'EST FAIT : accord"  # type: ignore[assignment]
t, e = appel(action="regler", reglage="voix.flux", valeur=not config.get("voix.flux"))
check("sans accord du propriétaire, rien n'est écrit", e and not ecrits, t)
owner_gate.require = lambda *a, **k: None  # type: ignore[assignment]
t, e = appel(action="regler", reglage="voix.flux", valeur=not config.get("voix.flux"))
check("avec l'accord, le réglage est écrit", not e and ecrits == [("voix", {"flux": not config.get("voix.flux")})], f"{t} {ecrits}")
ecrits.clear()
t, e = appel(action="regler", reglage="voix.flux", valeur=config.get("voix.flux"))
check("même valeur : rien à faire", not e and not ecrits and "déjà" in t, t)
owner_gate.require = vrai_require  # type: ignore[assignment]

cmds: list[dict] = []
ui_hook.emit = lambda m: cmds.append(m)  # type: ignore[assignment]
ui_hook.etat_interface = {"parametres": {"ouvert": False}}
check("fermé : on le dit", "fermé" in appel(action="etat")[0])
check("défiler fermé : refusé", appel(action="defiler")[1])
check("section inconnue refusée", appel(action="aller", section="rien")[1])
t, e = appel(action="aller", section="voix")
check("aller : ouvre et choisit la section", not e and any(c.get("cmd") == "parametres" for c in cmds), t + str(cmds))
ui_hook.etat_interface = {"parametres": {"ouvert": True, "section": "voix", "pct": 40}}
check("etat : section et défilement", "voix" in appel(action="etat")[0] and "40" in appel(action="etat")[0])
check("défiler ouvert", not appel(action="defiler", sens="page_bas", fois=2)[1])
check("agrandir", "agrandi" in appel(action="ajuster", taille="grande")[0])

from jarvis_core.socle.registre import modules_sante as S  # noqa: E402
from jarvis_core.desktop import diagnostic as D  # noqa: E402
from jarvis_core.surfaces import reglages_http as H  # noqa: E402
from jarvis_core.modules.corps.soi import parametres_tools as P  # noqa: E402
from jarvis_core.modules.satellites.android import tablette as Tb  # noqa: E402
from jarvis_core.modules.satellites.registre import fiches_appareils as F  # noqa: E402

FICHE = {"id": "tablette-1", "nom": "Tablette", "famille": "Tablette", "piece": "salon", "en_ligne": True, "modele": "X", "systeme": "", "batterie": "", "micro": "",
         "limites": [], "modifiable": True, "capacites": [{"id": "display", "libelle": "Écran"}], "reglages": ["tablette"],
         "pouvoirs": [{"libelle": "Lire", "disponible": True, "raison": ""}, {"libelle": "Voir", "disponible": False, "raison": "pas encore"}], "fiche": {"caracteristiques": {"Écran": "10"}}}
F.vue = lambda **k: {"appareils": [FICHE, {**FICHE, "id": "pi", "nom": "Salon", "famille": "Satellite", "modifiable": False}], "sans_appareil": []}  # type: ignore[assignment]
t, e = appel(action="appareils")
check("appareils : la liste et ce qui est possible", not e and "1 sur 2 possibles" in t and "Salon" in t, t)
t, e = appel(action="appareils", appareil="tablette")
check("appareils : une fiche, avec la raison de ce qui manque", not e and "pas encore" in t and "Écran" in t, t)
check("appareil inconnu : dit", appel(action="appareils", appareil="grille-pain")[1])
cmds.clear()
appel(action="aller", section="appareils", appareil="tablette-1")
check("aller : la fiche d'un appareil à l'écran", "tablette-1" in str(cmds), str(cmds))
check("aller : diagnostic existe", not appel(action="aller", section="diagnostic")[1])
reglages_faits: list = []
Tb.regler_appareil = lambda i, nom=None, piece=None: reglages_faits.append((i, nom, piece)) or ""  # type: ignore[assignment]
t, e = appel(action="regler_appareil", appareil="tablette", piece="cuisine")
check("régler un appareil : rien sans accord", e and not reglages_faits, t)
owner_gate.require = lambda *a, **k: None  # type: ignore[assignment]
check("avec l'accord, la pièce change", not appel(action="regler_appareil", appareil="tablette", piece="cuisine")[1] and reglages_faits == [("tablette-1", None, "cuisine")], str(reglages_faits))
check("le Pi ne se règle pas d'ici", appel(action="regler_appareil", appareil="salon", nom="x")[1])
P._child = lambda: True  # type: ignore[assignment]
check("un enfant ne règle pas un appareil", "enfant" in appel(action="regler_appareil", appareil="tablette", piece="x")[0])
P._child = lambda: False  # type: ignore[assignment]
owner_gate.require = vrai_require  # type: ignore[assignment]
D.diagnostiquer = lambda s="": {"domaines": [{"titre": "Voix", "etat": "ok", "controles": [{"nom": "Clé", "ok": True, "detail": "présente"}]}]}  # type: ignore[assignment]
check("diagnostic lu", "Clé : ok" in appel(action="diagnostic", domaine="voix")[0])
check("diagnostic : domaine inconnu", appel(action="diagnostic", domaine="martien")[1])


async def _sante(m: str) -> dict:
    return {"etat": "ok", "sondes": [{"sonde": "http:x", "ok": False}], "besoins": {"manquants": ["clé"]}}
S.tester = _sante  # type: ignore[assignment]
nom_module = next(iter(__import__("jarvis_core.socle.registre.modules", fromlist=["modules"]).modules())).module
t, e = appel(action="tester", module=nom_module)
check("tester un module : son état, ce qui manque, ce qui échoue", not e and "manque clé" in t and "http" in t, t)
import jarvis_core.socle.config.secrets as Sec  # noqa: E402
Sec.etats = lambda: [{"nom": "ABC_KEY", "libelle": "Clé ABC", "etat": "présente"}]  # type: ignore[assignment]
Sec.tester = lambda n, valeur=None: "ok"  # type: ignore[assignment]
t, e = appel(action="tester", cle="abc")
check("tester une clé : le verdict, jamais la valeur", not e and t == "Clé ABC : ok", t)
H._usage = lambda: {"claude": {"pct": 16}, "credit_api": None, "elevenlabs": None}  # type: ignore[assignment]
check("consommation lue", "16" in appel(action="consommation")[0])
check("modifies répond", isinstance(appel(action="modifies")[0], str) and not appel(action="modifies")[1])

print("\ntout est vert" if not echecs else f"\n{echecs} échec(s)")
sys.exit(1 if echecs else 0)
