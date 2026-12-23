"""Les adaptateurs de la mémoire unique : chacun parle à un stockage EXISTANT, sans en changer le format.

  decisions   journal/decisions/*.md (`brain/memory_feed.remember`)        foyer, projet        écrit
  index       index plein texte SQLite FTS5 (`brain/memoire_index`)       tous les niveaux     lit seulement
  proches     ~/.config/jarvis/people.json (`personas.remember/recall`)   personne             écrit
  carnets     ~/.config/jarvis/carnets/<persona>/<proche>.json            personne + expert    écrit
  fil         ~/.local/share/jarvis/fil/*.jsonl (`brain/fil`)             conversation         lit seulement
  foyer_v2    « Memory Manager V2 » en JSON (`memory/`, profil « local ») foyer                écrit, oublie

Les modules sont importés au premier usage (et relus à chaque appel) : un test qui déplace un dossier
(`memory_feed.JOURNAL`, `carnets.DOSSIER`…) déplace aussi ce que voit l'adaptateur. Rien n'est jamais supprimé, sauf
par `foyer_v2.oublier`, qui pose une pierre tombale (le souvenir reste dans le fichier, marqué oublié).
"""

from __future__ import annotations

import logging
import sqlite3
from collections.abc import Iterator
from pathlib import Path
from typing import Any, Protocol

from jarvis_core.memoire.modele import (
    CONVERSATION,
    FOYER_N,
    PERSONNE,
    PROJET,
    Portee,
    Souvenir,
    correspond,
    mots,
)

logger = logging.getLogger("jarvis.memoire")


class Adaptateur(Protocol):
    nom: str
    niveaux: frozenset[str]  # les niveaux que ce stockage garde
    ecrit: bool
    oublie: bool

    def retenir(self, portee: Portee, texte: str, genre: str, meta: dict[str, Any]) -> Souvenir: ...

    def rappeler(self, portee: Portee, limite: int) -> list[Souvenir]: ...

    def chercher(self, texte: str, portee: Portee, limite: int) -> list[Souvenir]: ...

    def oublier(self, ident: str) -> bool: ...


class _Base:
    """Par défaut : n'écrit pas, n'oublie pas, ne rappelle rien. Chaque adaptateur prend ce qu'il sait faire."""

    nom = ""
    niveaux: frozenset[str] = frozenset()
    ecrit = False
    oublie = False

    def retenir(self, portee: Portee, texte: str, genre: str, meta: dict[str, Any]) -> Souvenir:
        raise NotImplementedError(self.nom)

    def rappeler(self, portee: Portee, limite: int) -> list[Souvenir]:
        return []

    def chercher(self, texte: str, portee: Portee, limite: int) -> list[Souvenir]:
        requete = mots(texte)
        return [s for s in self.rappeler(portee, 10_000) if correspond(requete, s.texte, s.portee.cle)][:limite]

    def oublier(self, ident: str) -> bool:
        raise NotImplementedError(self.nom)


# ── decisions : le journal des décisions (memoire_retenir, capture du fil, forge) ─────────────────────────────────────
class JournalDecisions(_Base):
    nom = "decisions"
    niveaux = frozenset({FOYER_N, PROJET})
    ecrit = True

    def retenir(self, portee: Portee, texte: str, genre: str, meta: dict[str, Any]) -> Souvenir:
        from jarvis_core.brain import memory_feed

        projet = portee.cle if portee.niveau == PROJET else ""
        f = memory_feed.remember(genre, texte, projet)
        return self._souvenir(f) or Souvenir(f"{self.nom}:{f.name}", texte, portee, genre, origine=self.nom, ref=str(f))

    def _souvenir(self, f: Path) -> Souvenir | None:
        try:
            lignes = f.read_text(encoding="utf-8", errors="ignore").strip().splitlines()
        except OSError:
            return None
        tete = lignes[0] if lignes else ""
        genre = tete.removeprefix("# ").split(" du ", 1)[0].strip().lower()
        projet = tete.split("— projet", 1)[1].strip() if "— projet" in tete else ""
        corps = "\n".join(x for x in lignes[1:] if x.strip()).strip()
        portee = Portee.projet(projet) if projet else Portee()
        date = f"{f.name[:10]}T{f.name[11:13]}:{f.name[13:15]}" if len(f.name) > 15 else ""
        return Souvenir(f"{self.nom}:{f.name}", corps, portee, genre, date, self.nom, str(f))

    def rappeler(self, portee: Portee, limite: int) -> list[Souvenir]:
        from jarvis_core.brain import memory_feed

        out: list[Souvenir] = []
        for f in sorted((memory_feed.JOURNAL / "decisions").glob("*.md"), reverse=True):
            s = self._souvenir(f)
            if s is not None and portee.contient(s.portee):
                out.append(s)
            if len(out) >= limite:
                break
        return out


# ── index : la recherche plein texte (ce que sert palace_query) ───────────────────────────────────────────────────────
_AILES = {
    FOYER_N: ("",),
    PERSONNE: ("famille",),
    PROJET: ("decisions", "projets", "projets-docs"),
    CONVERSATION: ("conversations",),
}
_NIVEAU_DE_L_AILE = {
    "famille": PERSONNE,
    "decisions": PROJET,
    "projets": PROJET,
    "projets-docs": PROJET,
    "conversations": CONVERSATION,
}


class IndexPleinTexte(_Base):
    nom = "index"
    niveaux = frozenset({FOYER_N, PERSONNE, PROJET, CONVERSATION})

    def chercher(self, texte: str, portee: Portee, limite: int) -> list[Souvenir]:
        from jarvis_core.brain import memoire_index

        out: list[Souvenir] = []
        if portee.expert:  # les carnets ne sont pas dans l'index : rien ici n'est à cet expert
            return out
        for aile in _AILES[portee.niveau]:
            try:
                trouves = memoire_index.chercher(texte, aile=aile, limite=limite)
            except (OSError, sqlite3.Error) as exc:  # index absent ou illisible : rien, la mémoire ne casse pas
                logger.debug("mémoire · index : %s", exc)
                return out
            for t in trouves:
                # Un proche : les fichiers À SON NOM (sa fiche, ses séances), pas tout ce qui parle de lui.
                textes = () if portee.niveau == PERSONNE else (t.get("texte", ""),)
                if portee.cle and not correspond(mots(portee.cle), *textes, t.get("source", "")):
                    continue
                niveau = _NIVEAU_DE_L_AILE.get(t.get("aile", ""), FOYER_N)
                p = Portee(niveau, portee.cle if niveau == portee.niveau else "")
                out.append(
                    Souvenir(
                        f"{self.nom}:{t.get('source', '')}",
                        t.get("texte", ""),
                        p,
                        t.get("aile", ""),
                        t.get("date", ""),
                        self.nom,
                        t.get("source", ""),
                        {"piece": t.get("piece", "")},
                    )
                )
        return out[:limite]


# ── proches : people.json (souvenirs datés et notés) ──────────────────────────────────────────────────────────────────
class Proches(_Base):
    nom = "proches"
    niveaux = frozenset({PERSONNE})
    ecrit = True

    def retenir(self, portee: Portee, texte: str, genre: str, meta: dict[str, Any]) -> Souvenir:
        from jarvis_core.modules.famille.personas import personas as P

        if not portee.cle:
            raise ValueError("personne manquante : à qui rattacher ce souvenir ?")
        k = P.remember(portee.cle, texte, int(meta.get("importance") or 5))
        mems = P.people().get(k, {}).get("memories", [])
        m = mems[-1] if mems else {}
        return Souvenir(
            f"{self.nom}:{k}#{len(mems) - 1}",
            str(m.get("fact", texte)),
            Portee.personne(k),
            genre or "fait",
            str(m.get("t", "")),
            self.nom,
            k,
            {"importance": m.get("importance")},
        )

    def _tous(self, portee: Portee) -> Iterator[Souvenir]:
        from jarvis_core.memoire import acces
        from jarvis_core.modules.famille.personas import personas as P

        gens, d = P.people(), acces.demandeur()
        cles = [P.find_person(portee.cle)] if portee.cle else list(gens)
        for k in cles:
            if not k or k not in gens:
                continue
            permis = {id(m) for m in acces.visibles(k, gens[k].get("memories", []), d)}
            for i, m in enumerate(gens[k].get("memories", [])):
                if id(m) not in permis:
                    continue
                yield Souvenir(
                    f"{self.nom}:{k}#{i}",
                    str(m.get("fact", "")),
                    Portee.personne(k),
                    "fait",
                    str(m.get("t", "")),
                    self.nom,
                    k,
                    {"importance": m.get("importance", 5)},
                )

    def rappeler(self, portee: Portee, limite: int) -> list[Souvenir]:
        if portee.expert:
            return []
        # Comme `personas.recall` : les plus importants d'abord, puis les plus récents.
        tous = sorted(self._tous(portee), key=lambda s: (s.meta.get("importance", 5), s.date), reverse=True)
        return tous[:limite]


# ── carnets : le programme et l'historique d'un persona avec un proche ────────────────────────────────────────────────
class Carnets(_Base):
    nom = "carnets"
    niveaux = frozenset({PERSONNE})
    ecrit = True

    def retenir(self, portee: Portee, texte: str, genre: str, meta: dict[str, Any]) -> Souvenir:
        from jarvis_core.modules.famille.personas import carnets

        if not portee.expert:
            raise ValueError("persona manquant : quel carnet ?")
        d = carnets.noter(portee.expert, portee.cle, texte)  # ValueError si rien à noter (la garde a tout retiré)
        h = d["historique"][-1]
        f = carnets.chemin(portee.expert, portee.cle)
        return Souvenir(
            f"{self.nom}:{f.parent.name}/{f.stem}#{len(d['historique']) - 1}",
            h["texte"],
            Portee.personne(f.stem, expert=f.parent.name),
            genre or "seance",
            h["t"],
            self.nom,
            str(f),
        )

    def rappeler(self, portee: Portee, limite: int) -> list[Souvenir]:
        from jarvis_core.memoire import acces
        from jarvis_core.modules.famille.personas import carnets

        out: list[Souvenir] = []
        d = acces.demandeur()
        for f in sorted(carnets.DOSSIER.glob("*/*.json")) if carnets.DOSSIER.is_dir() else []:
            p = Portee.personne(f.stem, expert=f.parent.name)
            if not portee.contient(p) and portee.niveau != FOYER_N:
                continue
            if not acces.peut_lire_carnet(f.parent.name, f.stem, d):
                continue
            for i, h in enumerate(carnets.lire(f.parent.name, f.stem)["historique"]):
                out.append(
                    Souvenir(
                        f"{self.nom}:{f.parent.name}/{f.stem}#{i}",
                        str(h.get("texte", "")),
                        p,
                        "seance",
                        str(h.get("t", "")),
                        self.nom,
                        str(f),
                    )
                )
        return sorted(out, key=lambda s: s.date, reverse=True)[:limite]


# ── fil : les tours de conversation ───────────────────────────────────────────────────────────────────────────────────
class Fil(_Base):
    nom = "fil"
    niveaux = frozenset({CONVERSATION})
    jours = 7

    def rappeler(self, portee: Portee, limite: int) -> list[Souvenir]:
        from jarvis_core.brain import fil

        out: list[Souvenir] = []
        for t in reversed(fil.lire_tours(self.jours)):
            p = Portee.conversation(str(t.get("session", "")))
            if portee.niveau != FOYER_N and not portee.contient(p):
                continue
            texte = f"{t.get('qui', '')} : {t.get('demande', '')}\nJarvis : {t.get('reponse', '')}"
            out.append(
                Souvenir(
                    f"{self.nom}:{t.get('ts', '')}",
                    texte,
                    p,
                    "tour",
                    str(t.get("heure", "")),
                    self.nom,
                    str(t.get("session", "")),
                )
            )
            if len(out) >= limite:
                break
        return out


# ── foyer_v2 : « Memory Manager V2 » (fichiers JSON par profil ; le chemin PostgreSQL est archivé) ─────────────────────
class FoyerV2(_Base):
    nom = "foyer_v2"
    niveaux = frozenset({FOYER_N})
    ecrit = True
    oublie = True

    def __init__(self, api: Any | None = None, utilisateur: str = "local") -> None:
        self._api = api
        self.utilisateur = utilisateur

    def api(self) -> Any:
        if self._api is None:
            from jarvis_core.memory import get_memory_api

            self._api = get_memory_api()
        return self._api

    def _souvenir(self, rec: Any) -> Souvenir:
        return Souvenir(
            f"{self.nom}:{rec.id}",
            str(rec.content),
            Portee(),
            str(rec.kind),
            str(rec.created_at),
            self.nom,
            str(rec.id),
            {"titre": rec.title},
        )

    def retenir(self, portee: Portee, texte: str, genre: str, meta: dict[str, Any]) -> Souvenir:
        from jarvis_core.memory import MemoryDraft, MemorySource, Rejected
        from jarvis_core.memory.types import KINDS

        draft = MemoryDraft(
            user_id=self.utilisateur,
            kind=genre if genre in KINDS else "note",
            content=texte,
            title=meta.get("titre"),
            writer="core",
            source=MemorySource(type="core", ref="memoire"),
        )
        rec = self.api().store(draft)
        if isinstance(rec, Rejected):
            raise ValueError(f"refusé par la mémoire du foyer : {rec.reason}")
        return self._souvenir(rec)

    def rappeler(self, portee: Portee, limite: int) -> list[Souvenir]:
        res = self.api().list(self.utilisateur, limit=limite)
        return [self._souvenir(r) for r in res] if isinstance(res, list) else []

    def chercher(self, texte: str, portee: Portee, limite: int) -> list[Souvenir]:
        res = self.api().search(texte, self.utilisateur, limit=limite)
        # Sans rapport, la recherche V2 rend quand même ses souvenirs au score plancher (0,2) : seuil du chat (0,3).
        return [self._souvenir(h.record) for h in res if h.score >= 0.3] if isinstance(res, list) else []

    def oublier(self, ident: str) -> bool:
        """Pierre tombale (oubli « doux ») : le souvenir n'est plus rendu, mais reste dans le fichier."""
        return bool(self.api().forget(ident, self.utilisateur, hard=False, writer="core").ok)


def par_defaut() -> list[Adaptateur]:
    return [JournalDecisions(), IndexPleinTexte(), Proches(), Carnets(), Fil(), FoyerV2()]
