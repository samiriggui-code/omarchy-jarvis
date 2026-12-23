"""Le chargeur des experts, des personnalités et des équipes (étape 8A du chantier « Jarvis structuré »).

Un expert = un dossier `experts/<id>/` :
    agent.toml   [agent] id, nom, description, modele (« inherit » par défaut), personnalite (code MBTI, facultatif),
                 voix (facultatif), lecture_seule, genre (« f » ou « m », facultatif), avatar (nom d'une image du
                 dossier, facultatif : l'image peut manquer, l'expert se charge quand même) ; [outils] noms (outils du registre ou intégrés de Claude), modules
                 (identifiants de modules du registre), mcp (serveurs MCP extérieurs par leur nom, aucun par défaut)
    SOUL.md      rôle, ton, limites (en français, vouvoiement envers le propriétaire, marqueur %OWNER%)
    skills/*.md  savoir-faire facultatifs, ajoutés à sa consigne

Validation (un expert faux est écarté, avec sa raison dans `erreurs`) : un outil inconnu du registre, un outil
CRITIQUE (risque critique ou garde-fou « critique »), un module inconnu, un modèle qui n'est pas Claude, une personnalité
inconnue, un nom de serveur MCP réservé à Jarvis. Les outils critiques d'un module cité sont laissés de côté (`exclus`).
Avec `lecture_seule`, seuls les outils de risque « lecture » sont permis.

Rien ici ne démarre ni n'appelle quoi que ce soit : lecture de fichiers et du registre seulement.
"""

from __future__ import annotations

import re
import tomllib
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from jarvis_core.socle.registre import modules as M

RACINE = Path(__file__).resolve().parent
EXPERTS = RACINE / "experts"
PERSONNALITES = RACINE / "personnalites"
EQUIPES = RACINE / "equipes"
PERSONNAGES = RACINE.parents[1] / "data/personas"

COORDINATEUR = "jarvis"  # le chef de toute équipe : Jarvis lui-même
MODELES = frozenset({"inherit", "sonnet", "opus", "haiku"})  # alias du SDK ; sinon un identifiant « claude-… »
_ID = re.compile(r"[a-z0-9][a-z0-9-]{0,39}")
_MBTI = re.compile(r"[EI][SN][TF][JP]")
CLES_AGENT = frozenset(
    {"id", "nom", "description", "modele", "personnalite", "voix", "lecture_seule", "genre", "avatar"}
)
GENRES = frozenset({"f", "m"})
_AVATAR = re.compile(r"[a-z0-9][a-z0-9_-]{0,39}\.(png|jpg|jpeg|webp)")
CLES_OUTILS = frozenset({"noms", "modules", "mcp"})
CLES_PERSONNALITE = frozenset({"code", "nom", "traits", "reponse", "conflit", "organisation"})
CLES_EQUIPE = frozenset({"id", "nom", "description", "coordinateur", "membres", "personnages", "pilote"})


@dataclass(frozen=True)
class Personnalite:
    code: str
    nom: str
    traits: str
    reponse: str
    conflit: str = ""
    organisation: str = ""

    def texte(self) -> str:
        """Le paragraphe ajouté à la consigne de l'expert qui la cite."""
        lignes = [f"Votre caractère ({self.code}, {self.nom}) : {self.traits}", f"Façon de répondre : {self.reponse}"]
        if self.conflit:
            lignes.append(f"Face à un désaccord : {self.conflit}")
        if self.organisation:
            lignes.append(f"Organisation : {self.organisation}")
        return "\n".join(lignes)


@dataclass(frozen=True)
class Expert:
    id: str
    nom: str
    description: str
    soul: str
    outils: tuple[str, ...]  # noms courts du registre et outils intégrés de Claude, dans l'ordre, sans doublon
    mcp: tuple[str, ...] = ()
    modele: str = "inherit"
    personnalite: str = ""
    voix: str = ""
    lecture_seule: bool = False
    skills: tuple[tuple[str, str], ...] = ()  # (nom du fichier sans .md, texte)
    exclus: tuple[str, ...] = ()  # outils critiques d'un module cité, laissés de côté
    dossier: Path = field(default=EXPERTS)
    genre: str = ""  # « f » ou « m » (pour l'interface et la voix) ; vide : non dit
    avatar: str = ""  # nom de l'image dans le dossier de l'expert ; elle peut ne pas encore exister

    def avatar_chemin(self) -> Path | None:
        """L'image de l'expert si elle est posée, sinon None (l'expert reste valable sans elle)."""
        if not self.avatar:
            return None
        p = self.dossier / self.avatar
        return p if p.is_file() else None


@dataclass(frozen=True)
class Equipe:
    id: str
    nom: str
    description: str
    membres: tuple[str, ...]
    coordinateur: str = COORDINATEUR
    personnages: tuple[str, ...] = ()  # des personas (core/data/personas), pour une équipe qui parle elle-même (éducation)
    pilote: str = ""  # celui des personnages qui mène


@dataclass
class Bibliotheque:
    experts: dict[str, Expert] = field(default_factory=dict)
    personnalites: dict[str, Personnalite] = field(default_factory=dict)
    equipes: dict[str, Equipe] = field(default_factory=dict)
    erreurs: list[str] = field(default_factory=list)


# ── Les outils ───────────────────────────────────────────────────────────────────────────────────────────────────────
def integres() -> frozenset[str]:
    """Les outils intégrés de Claude qu'un expert peut citer : ceux que la garde tient pour des lectures."""
    from jarvis_core.socle.securite.garde import INTEGRES

    return INTEGRES


def critique(o: M.Outil) -> bool:
    """Un outil critique : risque critique, ou un garde-fou « critique » (même pour une partie de ses actions)."""
    return o.risque == M.CRITIQUE or any(g.id == "critique" for g in o.garde_fous)


def _liste(v: Any, ou: str, erreurs: list[str]) -> list[str]:
    if v is None:
        return []
    if not isinstance(v, list) or not all(isinstance(x, str) and x.strip() for x in v):
        erreurs.append(f"{ou} : une liste de noms est attendue")
        return []
    return [x.strip() for x in v]


def _outil_nomme(nom: str, lecture_seule: bool, erreurs: list[str]) -> bool:
    if nom in integres():
        return True
    f = M.fiche(nom)
    if f is None:
        erreurs.append(f"outil inconnu du registre : « {nom} »")
    elif critique(f):
        erreurs.append(f"outil critique refusé à un expert : « {nom} » (voix et visage du propriétaire, Jarvis seul)")
    elif lecture_seule and f.risque != M.LECTURE:
        erreurs.append(f"expert en lecture seule : « {nom} » est de risque « {f.risque} »")
    else:
        return True
    return False


def resoudre_outils(
    noms: list[str], modules: list[str], lecture_seule: bool = False
) -> tuple[tuple[str, ...], tuple[str, ...], list[str]]:
    """(outils permis, outils critiques d'un module laissés de côté, erreurs). Les noms d'abord, puis les modules."""
    erreurs: list[str] = []
    permis: dict[str, None] = {}
    exclus: list[str] = []
    for n in noms:
        if _outil_nomme(n, lecture_seule, erreurs):
            permis[n] = None
    for mid in modules:
        m = M.module(mid)
        if m is None:
            erreurs.append(f"module inconnu du registre : « {mid} »")
            continue
        for o in m.outils:
            if critique(o) or (lecture_seule and o.risque != M.LECTURE):
                exclus.append(o.nom)
            else:
                permis[o.nom] = None
    return tuple(permis), tuple(dict.fromkeys(x for x in exclus if x not in permis)), erreurs


# ── Lecture des fichiers ─────────────────────────────────────────────────────────────────────────────────────────────
def _toml(chemin: Path) -> tuple[dict[str, Any] | None, str]:
    try:
        return tomllib.loads(chemin.read_text(encoding="utf-8")), ""
    except (OSError, tomllib.TOMLDecodeError) as exc:
        return None, f"{chemin.name} illisible ({type(exc).__name__}: {exc})"


def _inconnues(table: dict[str, Any], cles: frozenset[str], ou: str) -> list[str]:
    return [f"{ou} : clé inconnue « {k} »" for k in sorted(set(table) - cles)]


def charger_personnalite(chemin: Path) -> tuple[Personnalite | None, list[str]]:
    data, err = _toml(chemin)
    if data is None:
        return None, [err]
    t = data.get("personnalite")
    if not isinstance(t, dict):
        return None, [f"{chemin.name} : table [personnalite] absente"]
    erreurs = _inconnues(t, CLES_PERSONNALITE, chemin.name)
    code = str(t.get("code") or "")
    if not _MBTI.fullmatch(code) or code != chemin.stem:
        erreurs.append(f"{chemin.name} : code « {code} » (quatre lettres MBTI, le nom du fichier)")
    vides = [k for k in ("nom", "traits", "reponse") if not str(t.get(k) or "").strip()]
    erreurs += [f"{chemin.name} : « {k} » vide" for k in vides]
    if erreurs:
        return None, erreurs
    return Personnalite(
        code=code,
        nom=str(t["nom"]).strip(),
        traits=str(t["traits"]).strip(),
        reponse=str(t["reponse"]).strip(),
        conflit=str(t.get("conflit") or "").strip(),
        organisation=str(t.get("organisation") or "").strip(),
    ), []


def _modele_valide(modele: str) -> bool:
    return modele in MODELES or re.fullmatch(r"claude-[a-z0-9.-]+", modele) is not None


def _skills(dossier: Path) -> tuple[tuple[str, str], ...]:
    d = dossier / "skills"
    if not d.is_dir():
        return ()
    return tuple((p.stem, t) for p in sorted(d.glob("*.md")) if (t := p.read_text(encoding="utf-8").strip()))


def _verifier_agent(t: dict[str, Any], dossier: Path, personnalites: dict[str, Personnalite]) -> list[str]:
    erreurs = _inconnues(t, CLES_AGENT, "[agent]")
    if t.get("id") != dossier.name or not _ID.fullmatch(dossier.name):
        erreurs.append(f"id « {t.get('id')} » : le nom du dossier, en minuscules et tirets")
    erreurs += [f"« {k} » vide" for k in ("nom", "description") if not str(t.get(k) or "").strip()]
    if not _modele_valide(str(t.get("modele") or "inherit")):
        erreurs.append(f"modèle « {t.get('modele')} » : un modèle Claude (inherit, sonnet, opus, haiku ou claude-…)")
    p = str(t.get("personnalite") or "")
    if p and p not in personnalites:
        erreurs.append(f"personnalité inconnue : « {p} »")
    if not isinstance(t.get("lecture_seule", False), bool):
        erreurs.append("« lecture_seule » : vrai ou faux")
    if (g := t.get("genre", "")) and g not in GENRES:
        erreurs.append(f"genre « {g} » : « f » ou « m »")
    if (a := t.get("avatar", "")) and not (isinstance(a, str) and _AVATAR.fullmatch(a)):
        erreurs.append(f"avatar « {a} » : le nom d'une image du dossier (png, jpg, webp), sans chemin")
    return erreurs


def charger_expert(dossier: Path, personnalites: dict[str, Personnalite]) -> tuple[Expert | None, list[str]]:
    """L'expert du dossier, ou None et ses erreurs (préfixées par son nom de dossier)."""
    data, err = _toml(dossier / "agent.toml")
    if data is None:
        return None, [f"{dossier.name} : {err}"]
    t = data.get("agent")
    o = data.get("outils", {})
    if not isinstance(t, dict) or not isinstance(o, dict):
        return None, [f"{dossier.name} : tables [agent] et [outils] attendues"]
    erreurs = _inconnues(data, frozenset({"agent", "outils"}), "agent.toml")
    erreurs += _verifier_agent(t, dossier, personnalites) + _inconnues(o, CLES_OUTILS, "[outils]")
    lecture_seule = t.get("lecture_seule", False) is True
    noms, mods = _liste(o.get("noms"), "noms", erreurs), _liste(o.get("modules"), "modules", erreurs)
    mcp = _liste(o.get("mcp"), "mcp", erreurs)
    outils, exclus, errs = resoudre_outils(noms, mods, lecture_seule)
    erreurs += errs
    if reserves := sorted(set(mcp) & _noms_reserves()):
        erreurs.append(f"serveurs MCP réservés à Jarvis : {', '.join(reserves)}")
    soul_f = dossier / "SOUL.md"
    soul = soul_f.read_text(encoding="utf-8").strip() if soul_f.is_file() else ""
    if not soul:
        erreurs.append("SOUL.md absent ou vide")
    if not outils:
        erreurs.append("aucun outil permis")
    if erreurs:
        return None, [f"{dossier.name} : {e}" for e in erreurs]
    return Expert(
        id=dossier.name,
        nom=str(t["nom"]).strip(),
        description=str(t["description"]).strip(),
        soul=soul,
        outils=outils,
        mcp=tuple(dict.fromkeys(mcp)),
        modele=str(t.get("modele") or "inherit"),
        personnalite=str(t.get("personnalite") or ""),
        voix=str(t.get("voix") or "").strip(),
        lecture_seule=lecture_seule,
        skills=_skills(dossier),
        exclus=exclus,
        dossier=dossier,
        genre=str(t.get("genre") or ""),
        avatar=str(t.get("avatar") or ""),
    ), []


def _noms_reserves() -> frozenset[str]:
    from jarvis_core.connexions.mcp.client import noms_reserves

    return noms_reserves()


def charger_equipe(chemin: Path, experts: dict[str, Expert]) -> tuple[Equipe | None, list[str]]:
    data, err = _toml(chemin)
    if data is None:
        return None, [err]
    t = data.get("equipe")
    if not isinstance(t, dict):
        return None, [f"{chemin.name} : table [equipe] absente"]
    erreurs = _inconnues(t, CLES_EQUIPE, chemin.name)
    if t.get("id") != chemin.stem:
        erreurs.append(f"{chemin.name} : id « {t.get('id')} » (le nom du fichier)")
    if str(t.get("coordinateur") or COORDINATEUR) != COORDINATEUR:
        erreurs.append(f"{chemin.name} : le coordinateur est toujours « {COORDINATEUR} »")
    membres = _liste(t.get("membres", []), f"{chemin.name} : membres", erreurs)
    personnages = _liste(t.get("personnages", []), f"{chemin.name} : personnages", erreurs)
    pilote = str(t.get("pilote") or "")
    erreurs += [f"{chemin.name} : personnage inconnu « {p} »" for p in personnages if not (PERSONNAGES / p / "fiche.json").is_file()]
    if pilote and pilote not in personnages:
        erreurs.append(f"{chemin.name} : le pilote « {pilote} » n'est pas dans l'équipe")
    erreurs += [f"{chemin.name} : membre inconnu ou écarté « {m} »" for m in membres if m not in experts]
    if len({*membres, *personnages}) < 2:
        erreurs.append(f"{chemin.name} : au moins deux membres")
    erreurs += [f"{chemin.name} : « {k} » vide" for k in ("nom", "description") if not str(t.get(k) or "").strip()]
    if erreurs:
        return None, erreurs
    return Equipe(
        id=chemin.stem,
        nom=str(t["nom"]).strip(),
        description=str(t["description"]).strip(),
        membres=tuple(dict.fromkeys(membres)),
        personnages=tuple(dict.fromkeys(personnages)),
        pilote=pilote,
    ), []


def charger(racine: Path = RACINE) -> Bibliotheque:
    """Toute la bibliothèque : personnalités, puis experts (qui les citent), puis équipes (qui citent les experts)."""
    b = Bibliotheque()
    for p in sorted((racine / "personnalites").glob("*.toml")):
        pers, errs = charger_personnalite(p)
        b.erreurs += errs
        if pers:
            b.personnalites[pers.code] = pers
    dossiers = (racine / "experts").iterdir() if (racine / "experts").is_dir() else iter(())
    for d in sorted(dossiers):
        if d.is_dir() and not d.name.startswith(("_", ".")):
            e, errs = charger_expert(d, b.personnalites)
            b.erreurs += errs
            if e:
                b.experts[e.id] = e
    for p in sorted((racine / "equipes").glob("*.toml")):
        eq, errs = charger_equipe(p, b.experts)
        b.erreurs += errs
        if eq:
            b.equipes[eq.id] = eq
    return b


def lister(racine: Path = RACINE) -> list[dict[str, Any]]:
    """Pour un écran ou un outil de lecture : chaque expert valide, en clair."""
    b = charger(racine)
    return [
        {
            "id": e.id,
            "nom": e.nom,
            "description": e.description,
            "outils": len(e.outils),
            "mcp": list(e.mcp),
            "genre": e.genre,
            "avatar": e.avatar_chemin() is not None,
        }
        for e in b.experts.values()
    ]
