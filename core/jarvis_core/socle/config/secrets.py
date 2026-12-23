"""Les secrets de Jarvis dans le trousseau du système, plus dans `core/.env` (passation du 2/11, §1.2 ; Cindy).

Les clés et jetons (ElevenLabs, Anthropic, OpenRouter, Home Assistant, Plex, GitHub, Hostinger, ntfy, le salon, le
MCP…) vont dans le trousseau du système par `keyring` (Secret Service / libsecret), service « jarvis », un élément par
nom. Sans trousseau utilisable, repli sur `~/.config/jarvis/secrets.toml` en 0600, jamais à côté de la configuration
dans le même fichier (`jarvis.toml` ne contient aucun secret).

  Lire       `secret(nom)` : le trousseau, sinon l'environnement (un `.env` pas encore migré).
  Démarrage  `appliquer()` pose les secrets du trousseau dans `os.environ` pour le code existant (le trousseau fait
             foi : une valeur différente de l'environnement est remplacée, le journal dit seulement le NOM). Le
             trousseau verrouillé ou muet ne bloque pas le démarrage (5 s au plus) : les valeurs de `.env` restent.
  Jamais     une valeur dans un journal, une réponse HTTP ou l'interface : seulement « présente / absente / refusée /
             à vérifier ».
  Tester     `tester(nom)` vérifie la clé auprès du service quand c'est simple et sans effet (ElevenLabs GET /v1/user,
             Home Assistant GET /api/, Anthropic et OpenRouter : la liste des modèles ou la clé, GitHub GET /user,
             Plex GET /library/sections, Telegram getMe, Discord GET /users/@me) ; sinon « non testable ».

    cd core && .venv/bin/python -m jarvis_core.socle.config.secrets migrer            # à blanc : ce qui serait rangé
    cd core && .venv/bin/python -m jarvis_core.socle.config.secrets migrer --ecrire   # range dans le trousseau (n'efface pas .env)
    cd core && .venv/bin/python -m jarvis_core.socle.config.secrets etat              # présente / absente, où

`JARVIS_SECRETS_FICHIER=1` force le fichier (tests, poste sans trousseau). `keyring` n'est importé qu'au premier usage.
"""
from __future__ import annotations

import base64
import logging
import os
import sys
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable

logger = logging.getLogger("jarvis.secrets")

SERVICE = "jarvis"
PRESENTE, ABSENTE, REFUSEE, A_VERIFIER = "présente", "absente", "refusée", "à vérifier"
OK, INJOIGNABLE, NON_TESTABLE = "ok", "injoignable", "non testable"


@dataclass(frozen=True)
class Secret:
    nom: str                 # la variable d'environnement lue par le code
    libelle: str
    aide: str
    test: str = ""           # identifiant du test auprès du service ; vide = non testable


SECRETS: tuple[Secret, ...] = (
    Secret("ELEVENLABS_API_KEY", "ElevenLabs", "La voix de Jarvis et la transcription.", "elevenlabs"),
    Secret("ANTHROPIC_API_KEY", "Anthropic", "Clé d'API : Jarvis s'en sert toujours, jamais l'abonnement Claude Code (sans elle, il refuse au lieu de basculer).", "anthropic"),
    Secret("OPENROUTER_API_KEY", "OpenRouter", "Repli du cerveau par OpenRouter.", "openrouter"),
    Secret("XAI_API_KEY", "xAI (Grok)", "Grok dans la chaîne des moteurs.", "xai"),
    Secret("OPENAI_API_KEY", "OpenAI", "GPT dans la chaîne des moteurs (moteur gpt) et transcription des vidéos regardées (repli).", "openai"),
    Secret("GROQ_API_KEY", "Groq", "Transcription des vidéos regardées (repli).", "groq"),
    Secret("GEMINI_API_KEY", "Gemini", "Regarder une vidéo par Google.", "gemini"),
    Secret("MISTRAL_API_KEY", "Mistral", "Lecture des scans et photos (Mistral OCR) et vecteurs de secours de la base de connaissances.", "mistral"),
    Secret("CURSOR_API_KEY", "Cursor", "Agents de code Cursor.", "cursor"),
    Secret("GITHUB_TOKEN", "GitHub", "Dépôts privés et brief des projets.", "github"),
    Secret("HOSTINGER_API_TOKEN", "Hostinger", "Santé du VPS par l'API Hostinger.", "hostinger"),
    Secret("JARVIS_HASS_TOKEN", "Home Assistant", "Jeton longue durée de Home Assistant.", "home_assistant"),
    Secret("JARVIS_PLEX_TOKEN", "Plex", "Jeton du serveur Plex.", "plex"),
    Secret("JARVIS_SALON_TOKEN", "Jeton du salon", "Partagé avec le satellite du salon (micro, caméra, haut-parleur)."),
    Secret("JARVIS_SATELLITE_ADMIN_TOKEN", "Satellite : administration", "Sessions et journal du satellite du salon."),
    Secret("JARVIS_CAMERA_TOKEN_SECRET", "Caméra : signature", "Signe les liens temporaires de la caméra."),
    Secret("JARVIS_MCP_TOKEN", "Jeton MCP", "Accès des sessions Claude au serveur MCP de Jarvis."),
    Secret("JARVIS_NTFY_TOKEN", "ntfy", "Jeton du serveur de notifications.", "ntfy"),
    Secret("JARVIS_TELEGRAM_TOKEN", "Telegram", "Jeton du bot Telegram de Jarvis (donné par @BotFather).", "telegram"),
    Secret("JARVIS_DISCORD_TOKEN", "Discord", "Jeton du bot Discord de Jarvis (portail des développeurs).", "discord"),
    Secret("JARVIS_GMAIL_APP_PASSWORD", "Gmail", "Mot de passe d'application du compte Gmail."),
    Secret("JARVIS_GCAL_ICS_URL", "Google Agenda", "Adresses privées des agendas (ICS) : elles valent un mot de passe."),
    Secret("JARVIS_ILO_PASSWORD", "iLO", "Mot de passe de l'iLO du ProLiant."),
    Secret("JARVIS_DATABASE_URL", "Base de données", "Adresse PostgreSQL avec son mot de passe."),
    Secret("HIBP_API_KEY", "Have I Been Pwned",
           "Clé de l'API des fuites. La veille ne l'utilise que si le réglage fuites est ouvert."),
)
NOMS: dict[str, Secret] = {s.nom: s for s in SECRETS}
# Anciens noms lus par le code en plus du nom canonique : la migration les range sous le nom canonique.
ALIAS: dict[str, str] = {"JARVIS_ELEVENLABS_API_KEY": "ELEVENLABS_API_KEY", "JARVIS_GITHUB_TOKEN": "GITHUB_TOKEN"}

_VERDICTS: dict[str, str] = {}      # dernier test de chaque secret (ce processus) : ok, refusée, injoignable
_MESURES: dict[str, dict[str, float]] = {}   # son dernier test : durée (ms) et heure (Paramètres : « ✓ · 120 ms · il y a 2 min »)
_VERROU = threading.RLock()


# ── Le coffre : trousseau du système, ou fichier 0600 ───────────────────────────────────────────────────────────────


class _Trousseau:
    nom = "trousseau"

    def __init__(self, kr: Any) -> None:
        self.kr = kr

    def lire(self, nom: str) -> str | None:
        return self.kr.get_password(SERVICE, nom)

    def ecrire(self, nom: str, valeur: str) -> None:
        self.kr.set_password(SERVICE, nom, valeur)

    def effacer(self, nom: str) -> None:
        try:
            self.kr.delete_password(SERVICE, nom)
        except Exception:  # noqa: BLE001 — PasswordDeleteError : déjà absent
            pass


class _Fichier:
    nom = "fichier"

    def chemin(self) -> Path:
        from jarvis_core.socle.config.config import chemin

        return chemin().parent / "secrets.toml"

    def _tout(self) -> dict[str, str]:
        import tomllib

        try:
            data = tomllib.loads(self.chemin().read_text(encoding="utf-8"))
        except FileNotFoundError:
            return {}
        except (OSError, tomllib.TOMLDecodeError) as exc:
            logger.error("secrets.toml illisible (%s)", type(exc).__name__)
            return {}
        return {k: str(v) for k, v in (data.get("secrets") or {}).items()}

    def lire(self, nom: str) -> str | None:
        return self._tout().get(nom)

    def _ecrire_tout(self, d: dict[str, str]) -> None:
        import tomlkit

        from jarvis_core.socle.config.config import _ecrire_atomique

        doc = tomlkit.document()
        doc.add(tomlkit.comment("Secrets de Jarvis (repli sans trousseau du système) : 0600, jamais dans jarvis.toml."))
        t = tomlkit.table()
        for k in sorted(d):
            t[k] = d[k]
        doc["secrets"] = t
        p = self.chemin()
        p.parent.mkdir(parents=True, exist_ok=True)
        _ecrire_atomique(p, tomlkit.dumps(doc))

    def ecrire(self, nom: str, valeur: str) -> None:
        d = self._tout()
        d[nom] = valeur
        self._ecrire_tout(d)

    def effacer(self, nom: str) -> None:
        d = self._tout()
        if d.pop(nom, None) is not None:
            self._ecrire_tout(d)


_COFFRE: dict[str, Any] = {"c": None}


def coffre() -> Any:
    """Le trousseau du système s'il est utilisable, sinon le fichier 0600."""
    with _VERROU:
        if _COFFRE["c"] is not None:
            return _COFFRE["c"]
        c: Any = None
        if os.environ.get("JARVIS_SECRETS_FICHIER", "").strip() not in ("", "0"):
            c = _Fichier()
        else:
            try:
                import keyring
                from keyring.backends import fail

                kr = keyring.get_keyring()
                if not isinstance(kr, fail.Keyring) and getattr(kr, "priority", 1) > 0:
                    c = _Trousseau(kr)
            except Exception as exc:  # noqa: BLE001 — pas de keyring, pas de D-Bus : le fichier
                logger.info("trousseau du système indisponible (%s) : secrets.toml", type(exc).__name__)
            if c is None:
                c = _Fichier()
        _COFFRE["c"] = c
        return c


def _oublier_coffre() -> None:
    """Tests : refaire le choix du coffre (après keyring.set_keyring ou un changement de JARVIS_SECRETS_FICHIER)."""
    _COFFRE["c"] = None
    _VERDICTS.clear()


def _canon(nom: str) -> str:
    nom = ALIAS.get(nom, nom)
    if nom not in NOMS:
        raise KeyError(f"secret inconnu : {nom[:60]}")
    return nom


def _du_coffre(nom: str) -> str | None:
    try:
        v = coffre().lire(nom)
    except Exception as exc:  # noqa: BLE001 — trousseau verrouillé, refus : jamais la valeur, seulement le type d'erreur
        logger.warning("trousseau : lecture de %s impossible (%s)", nom, type(exc).__name__)
        return None
    return v or None


def secret(nom: str) -> str | None:
    """La valeur d'un secret : le coffre, sinon l'environnement (`.env` pas encore migré). Jamais à journaliser."""
    nom = _canon(nom)
    return _du_coffre(nom) or os.environ.get(nom) or next(
        (os.environ[a] for a, c in ALIAS.items() if c == nom and os.environ.get(a)), None) or None


def etat(nom: str) -> str:
    """présente / absente / refusée (dernier test refusé) / à vérifier (service injoignable au dernier test)."""
    nom = _canon(nom)
    if not secret(nom):
        return ABSENTE
    v = _VERDICTS.get(nom)
    return REFUSEE if v == REFUSEE else A_VERIFIER if v == INJOIGNABLE else PRESENTE


def etats() -> list[dict[str, Any]]:
    """Pour l'interface : nom, libellé, aide, état, où il est rangé, testable. JAMAIS la valeur."""
    out = []
    for s in SECRETS:
        dans_coffre = _du_coffre(s.nom) is not None
        e = etat(s.nom)
        out.append({"nom": s.nom, "libelle": s.libelle, "aide": s.aide, "etat": e,
                    "ou": coffre().nom if dans_coffre else ("environnement" if e != ABSENTE else ""),
                    "testable": bool(s.test), "verdict": _VERDICTS.get(s.nom, ""),
                    "ms": (_MESURES.get(s.nom) or {}).get("ms"), "quand": (_MESURES.get(s.nom) or {}).get("quand")})
    return out


# ── Tests auprès des services ────────────────────────────────────────────────────────────────────────────────────


def _http_get(url: str, headers: dict[str, str], timeout: float = 8.0) -> int:
    """Code HTTP d'un GET (0 = injoignable). Ni le corps ni l'URL ne sont journalisés."""
    from urllib import error, request

    req = request.Request(url, headers={"User-Agent": "jarvis-os", **headers}, method="GET")
    try:
        with request.urlopen(req, timeout=timeout) as r:
            return int(r.status)
    except error.HTTPError as exc:
        return int(exc.code)
    except Exception:  # noqa: BLE001 — DNS, refus, délai : injoignable
        return 0


def _base(var: str) -> str:
    from jarvis_core.socle.config import config

    r = config.reglage(var)
    v = config.get(r.id) if r is not None else os.environ.get(var)
    return str(v or "").rstrip("/")


def _origine(url: str) -> str:
    """scheme://hôte[:port] d'une adresse (le réglage ntfy peut nommer le sujet : https://serveur/sujet)."""
    from urllib.parse import urlsplit

    u = urlsplit(url)
    return f"{u.scheme}://{u.netloc}" if u.scheme and u.netloc else url


def _api(var: str, defaut: str) -> str:
    """Adresse d'une API publique ; la variable technique la remplace (faux serveur des tests)."""
    return (os.environ.get(var, "").strip() or defaut).rstrip("/")


_TESTS: dict[str, Callable[[str], tuple[str, dict[str, str]] | None]] = {
    "elevenlabs": lambda v: ("https://api.elevenlabs.io/v1/user", {"xi-api-key": v}),
    "anthropic": lambda v: ("https://api.anthropic.com/v1/models?limit=1", {"x-api-key": v, "anthropic-version": "2023-06-01"}),
    "openrouter": lambda v: ("https://openrouter.ai/api/v1/key", {"Authorization": f"Bearer {v}"}),
    "mistral": lambda v: ("https://api.mistral.ai/v1/models", {"Authorization": f"Bearer {v}"}),
    "github": lambda v: ("https://api.github.com/user", {"Authorization": f"Bearer {v}", "Accept": "application/vnd.github+json"}),
    "home_assistant": lambda v: (f"{_base('JARVIS_HASS_URL')}/api/", {"Authorization": f"Bearer {v}"})
    if _base("JARVIS_HASS_URL") else None,
    "plex": lambda v: (f"{_base('JARVIS_PLEX_URL')}/library/sections", {"X-Plex-Token": v, "Accept": "application/json"})
    if _base("JARVIS_PLEX_URL") else None,
    "telegram": lambda v: (f"{_api('JARVIS_TELEGRAM_API', 'https://api.telegram.org')}/bot{v}/getMe", {}),
    "discord": lambda v: (f"{_api('JARVIS_DISCORD_API', 'https://discord.com/api/v10')}/users/@me",
                          {"Authorization": f"Bot {v}"}),
    # 4/11 : chacun par une lecture qui ne coûte rien (la clé elle-même, la liste des modèles, son compte)
    "xai": lambda v: ("https://api.x.ai/v1/api-key", {"Authorization": f"Bearer {v}"}),
    "openai": lambda v: ("https://api.openai.com/v1/models", {"Authorization": f"Bearer {v}"}),
    "groq": lambda v: ("https://api.groq.com/openai/v1/models", {"Authorization": f"Bearer {v}"}),
    "gemini": lambda v: ("https://generativelanguage.googleapis.com/v1beta/models?pageSize=1",
                         {"x-goog-api-key": v}),
    "cursor": lambda v: ("https://api.cursor.com/v0/me",
                         {"Authorization": "Basic " + base64.b64encode(f"{v}:".encode()).decode()}),
    "hostinger": lambda v: ("https://developers.hostinger.com/api/vps/v1/virtual-machines",
                            {"Authorization": f"Bearer {v}", "Accept": "application/json"}),
    "ntfy": lambda v: (f"{_origine(_base('JARVIS_NTFY_URL'))}/v1/account", {"Authorization": f"Bearer {v}"})
    if _base("JARVIS_NTFY_URL") else None,
}
# Les services qui disent « clé invalide » par un 400 plutôt qu'un 401 (Google).
_REFUS_400 = {"gemini"}


def tester(nom: str, valeur: str | None = None) -> str:
    """ok / refusée / injoignable / non testable / absente. `valeur` : une clé pas encore enregistrée."""
    nom = _canon(nom)
    v = valeur if valeur is not None else secret(nom)
    if not v:
        return ABSENTE
    s = NOMS[nom]
    req = _TESTS[s.test](v) if s.test else None
    if req is None:
        return NON_TESTABLE
    t0 = time.monotonic()
    code = _http_get(*req)
    refus = (401, 403, 400) if s.test in _REFUS_400 else (401, 403)
    verdict = OK if 200 <= code < 300 else REFUSEE if code in refus else INJOIGNABLE
    if valeur is None:
        _VERDICTS[nom] = verdict
        _MESURES[nom] = {"ms": round((time.monotonic() - t0) * 1000), "quand": time.time()}
    logger.info("secret %s testé : %s", nom, verdict)
    return verdict


def enregistrer(nom: str, valeur: str, *, tester_avant: bool = True) -> dict[str, Any]:
    """Range un secret (après test quand il est testable). Refusé par le service : rien n'est rangé.
    Rend {"ok", "etat", "verdict"} — jamais la valeur."""
    nom = _canon(nom)
    valeur = (valeur or "").strip()
    if not valeur:
        return {"ok": False, "etat": etat(nom), "verdict": "", "raison": "vide"}
    if "\n" in valeur or "\r" in valeur or len(valeur) > 4096:
        return {"ok": False, "etat": etat(nom), "verdict": "", "raison": "une seule ligne, 4096 caractères au plus"}
    verdict = tester(nom, valeur) if tester_avant else NON_TESTABLE
    if verdict == REFUSEE:
        logger.info("secret %s refusé par le service : pas enregistré", nom)
        return {"ok": False, "etat": etat(nom), "verdict": verdict, "raison": "refusée par le service"}
    try:
        coffre().ecrire(nom, valeur)
    except Exception as exc:  # noqa: BLE001
        logger.warning("secret %s : écriture impossible (%s)", nom, type(exc).__name__)
        return {"ok": False, "etat": etat(nom), "verdict": verdict, "raison": "coffre indisponible"}
    os.environ[nom] = valeur
    if verdict in (OK, INJOIGNABLE):
        _VERDICTS[nom] = verdict
    else:
        _VERDICTS.pop(nom, None)
    logger.info("secret %s enregistré (%s, test : %s)", nom, coffre().nom, verdict)
    return {"ok": True, "etat": etat(nom), "verdict": verdict}


def effacer(nom: str) -> dict[str, Any]:
    nom = _canon(nom)
    try:
        coffre().effacer(nom)
    except Exception as exc:  # noqa: BLE001
        logger.warning("secret %s : effacement impossible (%s)", nom, type(exc).__name__)
        return {"ok": False, "etat": etat(nom)}
    os.environ.pop(nom, None)
    _VERDICTS.pop(nom, None)
    logger.info("secret %s effacé du coffre", nom)
    return {"ok": True, "etat": etat(nom)}


# ── Démarrage ────────────────────────────────────────────────────────────────────────────────────────────────────


def appliquer(environ: dict[str, str] | None = None, *, delai: float = 5.0) -> dict[str, list[str]]:
    """Pose dans l'environnement les secrets du coffre. Rend {"poses": [...], "remplaces": [...]} (des NOMS).
    Le coffre est lu dans un fil : au-delà de `delai` (trousseau verrouillé qui attend un déverrouillage), on part
    avec l'environnement tel qu'il est, sans bloquer le Core."""
    env = os.environ if environ is None else environ
    trouves: dict[str, str] = {}

    def lire() -> None:
        for s in SECRETS:
            v = _du_coffre(s.nom)
            if v:
                trouves[s.nom] = v

    fil = threading.Thread(target=lire, name="jarvis-secrets", daemon=True)
    fil.start()
    fil.join(delai)
    bilan: dict[str, list[str]] = {"poses": [], "remplaces": []}
    if fil.is_alive():
        logger.warning("trousseau muet après %.0f s (verrouillé ?) : les secrets de l'environnement restent", delai)
        return bilan
    for nom, v in dict(trouves).items():
        actuel = env.get(nom)
        if actuel and actuel != v:
            bilan["remplaces"].append(nom)
            logger.warning("%s de l'environnement ignorée, le trousseau fait foi", nom)
        env[nom] = v
        bilan["poses"].append(nom)
    if bilan["poses"]:
        logger.info("%d secret(s) du %s posés : %s", len(bilan["poses"]), coffre().nom, ", ".join(bilan["poses"]))
    return bilan


# ── Migration depuis core/.env ───────────────────────────────────────────────────────────────────────────────────


def migrer(env_fichier: Path | None = None, *, ecrire: bool = False) -> dict[str, Any]:
    """Range dans le coffre les secrets de `core/.env`. N'efface rien : rend la liste des lignes à retirer."""
    from jarvis_core.socle.config.config import env_par_defaut, lire_dotenv

    env_fichier = env_fichier or env_par_defaut()
    dotenv = lire_dotenv(env_fichier)
    rap: dict[str, Any] = {"ranges": [], "deja": [], "differents": [], "lignes_a_retirer": [], "coffre": "",
                           "ecrit": False, "erreurs": []}
    rap["coffre"] = coffre().nom
    for var, v in sorted(dotenv.items()):
        if var not in NOMS and var not in ALIAS or not (v or "").strip():
            continue
        nom = ALIAS.get(var, var)
        present = _du_coffre(nom)
        rap["lignes_a_retirer"].append(var)
        if present == v.strip():
            rap["deja"].append(nom)
            continue
        if present:
            rap["differents"].append(nom)      # déjà dans le coffre avec une autre valeur : le coffre est gardé
            continue
        if ecrire:
            try:
                coffre().ecrire(nom, v.strip())
            except Exception as exc:  # noqa: BLE001
                rap["erreurs"].append(f"{nom} ({type(exc).__name__})")
                continue
            rap["ecrit"] = True
        rap["ranges"].append(nom + (f" (depuis {var})" if var != nom else ""))
    return rap


def main(argv: list[str] | None = None) -> int:
    import argparse

    ap = argparse.ArgumentParser(prog="python -m jarvis_core.socle.config.secrets", description="Secrets de Jarvis (trousseau).")
    sub = ap.add_subparsers(dest="cmd", required=True)
    m = sub.add_parser("migrer", help="ranger dans le trousseau les secrets de core/.env (n'efface pas .env)")
    g = m.add_mutually_exclusive_group()
    g.add_argument("--a-blanc", action="store_true", default=True, help="ne rien écrire (par défaut)")
    g.add_argument("--ecrire", action="store_true", help="ranger dans le trousseau")
    m.add_argument("--env", type=Path, default=None, help="fichier .env (défaut core/.env)")
    sub.add_parser("etat", help="présente / absente de chaque secret, et où")
    t = sub.add_parser("tester", help="vérifier un secret auprès de son service")
    t.add_argument("nom")
    a = ap.parse_args(argv)
    logging.basicConfig(level=logging.WARNING, format="[%(name)s] %(message)s")
    if a.cmd == "migrer":
        rap = migrer(a.env, ecrire=a.ecrire)
        print(f"Secrets → {rap['coffre']} — {'ÉCRITURE' if a.ecrire else 'à blanc (--ecrire pour ranger)'}")
        for titre, cle in (("Rangés" if a.ecrire else "À ranger", "ranges"), ("Déjà dans le coffre", "deja"),
                           ("Dans le coffre avec une autre valeur (le coffre est gardé)", "differents"),
                           ("Erreurs", "erreurs")):
            if rap[cle]:
                print(f"\n{titre} ({len(rap[cle])})")
                for n in rap[cle]:
                    print(f"  - {n}")
        if rap["lignes_a_retirer"]:
            print("\nLignes de core/.env que vous pourrez retirer une fois le trousseau vérifié "
                  "(python -m jarvis_core.socle.config.secrets etat) :")
            for n in rap["lignes_a_retirer"]:
                print(f"  - {n}=…")
        return 1 if rap["erreurs"] else 0
    if a.cmd == "tester":
        print(tester(a.nom))
        return 0
    for e in etats():
        print(f"  {e['nom']:<30} {e['etat']:<11} {e['ou']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
