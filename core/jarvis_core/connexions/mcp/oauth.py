"""OAuth 2.1 des serveurs MCP distants (Notion, Google, HubSpot, Canva, Linear, Figma, Sentry…) : `jarvis mcp connecter`.

Repris d'Octop (`infra/connectors/oauth/{pkce,discovery,mcp}.py`), adapté : synchrone (bibliothèque standard), un seul
utilisateur, le jeton rangé dans le trousseau. Le chemin :

  1. découverte (RFC 9728) : une requête MCP sans jeton rend 401 et `WWW-Authenticate: … resource_metadata="…"` ;
     sinon `/.well-known/oauth-protected-resource[/chemin]` ; le document nomme le serveur d'autorisation ;
     à défaut (anciens serveurs), l'origine de l'adresse MCP ;
  2. les métadonnées du serveur d'autorisation (RFC 8414 : `/.well-known/oauth-authorization-server`, sinon
     `openid-configuration`) ; chaque point (autorisation, jeton, enregistrement) doit être sur l'hôte de l'émetteur
     (ou un sous-domaine de son domaine) et suivre les règles d'`adresses.py` (https, pas de réseau privé) ;
  3. l'enregistrement dynamique du client (RFC 7591) avec l'adresse de retour locale ;
  4. PKCE S256 (RFC 7636) et `state` ; le navigateur s'ouvre sur la page d'autorisation, le code revient sur
     `http://127.0.0.1:<port éphémère>/callback` ;
  5. l'échange du code contre le jeton d'accès et le jeton de rafraîchissement, rangés ENSEMBLE (JSON) dans le
     trousseau sous `MCP_<NOM>_OAUTH` (service `jarvis`) avec ce qu'il faut pour rafraîchir ;
  6. `jeton(nom)` rend le jeton d'accès, rafraîchi automatiquement une minute avant son expiration.

Aucune redirection n'est suivie (une réponse 3xx est une erreur) ; jamais un jeton au journal.
"""

from __future__ import annotations

import base64
import hashlib
import http.server
import json
import logging
import re
import secrets as _alea
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import webbrowser
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

logger = logging.getLogger("jarvis.connexions.mcp.oauth")

DELAI_HTTP_S = 20.0
DELAI_NAVIGATEUR_S = 300.0
MARGE_EXPIRATION_S = 60
NOM_CLIENT = "Jarvis"
_RESOURCE_METADATA = re.compile(r'resource_metadata\s*=\s*"([^"]+)"', re.IGNORECASE)


class ErreurOAuth(Exception):
    """Une étape de l'OAuth a échoué ; le message dit laquelle (jamais un jeton)."""


def nom_secret(nom: str) -> str:
    """Le nom du jeton OAuth d'un serveur dans le trousseau : `MCP_<NOM>_OAUTH` (« google-agenda » → MCP_GOOGLE_AGENDA_OAUTH)."""
    return "MCP_" + re.sub(r"[^A-Z0-9]", "_", nom.upper()) + "_OAUTH"


# ── PKCE ─────────────────────────────────────────────────────────────────────────────────────────────────────────────
def defi_s256(verificateur: str) -> str:
    """Le défi PKCE S256 (RFC 7636) : SHA-256 est ici le hachage du protocole, pas celui d'un mot de passe."""
    empreinte = hashlib.sha256(verificateur.encode("ascii")).digest()
    return base64.urlsafe_b64encode(empreinte).rstrip(b"=").decode("ascii")


def paire_pkce() -> tuple[str, str]:
    verificateur = _alea.token_urlsafe(64)
    return verificateur, defi_s256(verificateur)


# ── Les adresses permises ────────────────────────────────────────────────────────────────────────────────────────────
def _hote(url: str) -> str:
    return (urllib.parse.urlparse(url).hostname or "").lower().rstrip(".")


def verifier_adresse(url: str, *, quoi: str = "adresse") -> str:
    """Les règles des adresses MCP (`adresses.py`) : https (http seulement vers 127.0.0.1/localhost écrit), aucun
    réseau privé hors de `[mcp] reseaux_permis`."""
    from jarvis_core.connexions.mcp import adresses

    if raison := adresses.verifier(url):
        raise ErreurOAuth(f"{quoi} : {raison}")
    return url


def _domaine(hote: str) -> str:
    parts = hote.split(".")
    return ".".join(parts[-2:]) if len(parts) >= 2 and not hote.replace(".", "").isdigit() else hote


def hote_permis(url: str, emetteur: str) -> bool:
    """Le point appartient-il à l'émetteur : même hôte, ou son domaine, ou un sous-domaine de son domaine (Octop)."""
    hote, h_emetteur = _hote(url), _hote(emetteur)
    base = _domaine(h_emetteur)
    return hote in {h_emetteur, base} or hote.endswith(f".{base}")


def _point(url: Any, emetteur: str, quoi: str) -> str:
    url = str(url or "")
    verifier_adresse(url, quoi=quoi)
    if not hote_permis(url, emetteur):
        raise ErreurOAuth(f"{quoi} : hôte étranger à l'émetteur")
    return url


# ── HTTP sans redirection ────────────────────────────────────────────────────────────────────────────────────────────
class _SansRedirection(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a: Any, **kw: Any) -> None:
        return None  # la réponse 3xx remonte comme une erreur : jamais suivie vers un autre hôte


_OUVREUR = urllib.request.build_opener(_SansRedirection())


@dataclass
class Reponse:
    statut: int
    entetes: dict[str, str]
    corps: bytes

    def json(self) -> Any:
        try:
            return json.loads(self.corps.decode("utf-8"))
        except (UnicodeDecodeError, ValueError):
            return None


def requete(
    methode: str,
    url: str,
    *,
    donnees: dict[str, str] | None = None,
    json_: Any = None,
    entetes: dict[str, str] | None = None,
) -> Reponse:
    """Une requête HTTP sans redirection ; rend aussi les réponses 4xx/5xx (jamais d'exception pour un statut)."""
    corps: bytes | None = None
    h = {"Accept": "application/json", "User-Agent": "jarvis-mcp-oauth"}
    if donnees is not None:
        corps = urllib.parse.urlencode(donnees).encode()
        h["Content-Type"] = "application/x-www-form-urlencoded"
    elif json_ is not None:
        corps = json.dumps(json_).encode()
        h["Content-Type"] = "application/json"
    h.update(entetes or {})
    req = urllib.request.Request(url, data=corps, method=methode, headers=h)
    try:
        with _OUVREUR.open(req, timeout=DELAI_HTTP_S) as r:
            return Reponse(r.status, {k.lower(): v for k, v in r.headers.items()}, r.read())
    except urllib.error.HTTPError as e:
        return Reponse(e.code, {k.lower(): v for k, v in (e.headers or {}).items()}, e.read() or b"")
    except (urllib.error.URLError, OSError) as e:
        raise ErreurOAuth(f"injoignable ({type(e).__name__})") from e


# ── 1-2. Découverte ──────────────────────────────────────────────────────────────────────────────────────────────────
def adresses_prm(url_mcp: str, depuis_entete: str | None = None) -> list[str]:
    """Les adresses du document de la ressource protégée (RFC 9728), dans l'ordre d'essai."""
    p = urllib.parse.urlparse(url_mcp)
    base = f"{p.scheme}://{p.netloc}"
    urls = [depuis_entete] if depuis_entete else []
    if p.path and p.path != "/":
        urls.append(f"{base}/.well-known/oauth-protected-resource{p.path}")
    urls.append(f"{base}/.well-known/oauth-protected-resource")
    return list(dict.fromkeys(u for u in urls if u))


def _sonde_401(url_mcp: str) -> str | None:
    """Un `initialize` sans jeton : le 401 nomme souvent le document de la ressource protégée."""
    r = requete(
        "POST",
        url_mcp,
        json_={
            "jsonrpc": "2.0",
            "id": 1,
            "method": "initialize",
            "params": {
                "protocolVersion": "2025-06-18",
                "capabilities": {},
                "clientInfo": {"name": "jarvis", "version": "1"},
            },
        },
        entetes={"Accept": "application/json, text/event-stream"},
    )
    if r.statut not in (401, 403):
        return None
    m = _RESOURCE_METADATA.search(r.entetes.get("www-authenticate", ""))
    return m.group(1).strip() if m else None


def adresses_metadonnees(emetteur: str) -> list[str]:
    """RFC 8414 (chemin de l'émetteur APRÈS le point connu), puis à la suite, puis OpenID Connect."""
    p = urllib.parse.urlparse(emetteur.rstrip("/"))
    base, chemin = f"{p.scheme}://{p.netloc}", p.path.rstrip("/")
    urls = [f"{base}/.well-known/oauth-authorization-server{chemin}"]
    if chemin:
        urls.append(f"{base}{chemin}/.well-known/oauth-authorization-server")
    urls += [f"{base}/.well-known/openid-configuration{chemin}", f"{base}{chemin}/.well-known/openid-configuration"]
    return list(dict.fromkeys(urls))


def metadonnees(emetteur: str) -> dict[str, Any]:
    for url in adresses_metadonnees(emetteur):
        r = requete("GET", _point(url, emetteur, "métadonnées"))
        data = r.json() if r.statut == 200 else None
        if isinstance(data, dict) and data.get("authorization_endpoint") and data.get("token_endpoint"):
            for cle in ("authorization_endpoint", "token_endpoint"):
                _point(data[cle], emetteur, cle)
            if data.get("registration_endpoint"):
                _point(data["registration_endpoint"], emetteur, "registration_endpoint")
            return data
    raise ErreurOAuth("métadonnées du serveur d'autorisation introuvables")


def decouvrir(url_mcp: str) -> dict[str, Any]:
    """{emetteur, ressource, metadonnees, portees} pour l'adresse MCP ; ErreurOAuth sinon."""
    verifier_adresse(url_mcp, quoi="adresse MCP")
    prm: dict[str, Any] | None = None
    for url in adresses_prm(url_mcp, _sonde_401(url_mcp)):
        try:
            verifier_adresse(url, quoi="resource_metadata")
        except ErreurOAuth:
            continue
        r = requete("GET", url)
        data = r.json() if r.statut == 200 else None
        if (
            isinstance(data, dict)
            and isinstance(data.get("authorization_servers"), list)
            and data["authorization_servers"]
        ):
            prm = data
            break
    p = urllib.parse.urlparse(url_mcp)
    if prm is None:  # anciens serveurs (MCP 2025-03-26) : l'émetteur est l'origine de l'adresse MCP
        emetteur, ressource, portees = f"{p.scheme}://{p.netloc}", url_mcp, []
    else:
        brut = str(prm["authorization_servers"][0]).strip().rstrip("/")
        emetteur = brut if brut.startswith(("http://", "https://")) else f"{p.scheme}://{p.netloc}{brut}"
        ressource = str(prm.get("resource") or url_mcp)
        portees = [str(s) for s in prm.get("scopes_supported") or [] if s]
    verifier_adresse(emetteur, quoi="émetteur")
    return {"emetteur": emetteur, "ressource": ressource, "metadonnees": metadonnees(emetteur), "portees": portees}


# ── 3. Enregistrement dynamique ──────────────────────────────────────────────────────────────────────────────────────
def enregistrer_client(meta: dict[str, Any], emetteur: str, retour: str) -> dict[str, Any]:
    if not meta.get("registration_endpoint"):
        raise ErreurOAuth("le serveur n'accepte pas l'enregistrement dynamique du client")
    methodes = meta.get("token_endpoint_auth_methods_supported") or []
    r = requete(
        "POST",
        _point(meta["registration_endpoint"], emetteur, "registration_endpoint"),
        json_={
            "client_name": NOM_CLIENT,
            "redirect_uris": [retour],
            "grant_types": ["authorization_code", "refresh_token"],
            "response_types": ["code"],
            "token_endpoint_auth_method": "none" if not methodes or "none" in methodes else "client_secret_post",
        },
    )
    data = r.json()
    if r.statut not in (200, 201) or not isinstance(data, dict) or not data.get("client_id"):
        raise ErreurOAuth(f"enregistrement du client refusé (HTTP {r.statut})")
    return data


# ── 4. L'adresse de retour locale ────────────────────────────────────────────────────────────────────────────────────
PAGE_RETOUR = (
    "<!doctype html><meta charset=utf-8><title>Jarvis</title><p style='font:16px sans-serif;margin:3em'>{}</p>"
)
MSG_OK = "Jarvis est connecté. Vous pouvez fermer cette page."
MSG_ECHEC = "La connexion a échoué. Vous pouvez fermer cette page et relancer la commande."


class Retour:
    """Un serveur HTTP sur 127.0.0.1, port éphémère, qui attend UN code d'autorisation (`/callback`)."""

    def __init__(self) -> None:
        self.params: dict[str, str] = {}
        self.recu = threading.Event()
        parent = self

        class _Gestion(http.server.BaseHTTPRequestHandler):
            def do_GET(self) -> None:
                u = urllib.parse.urlparse(self.path)
                if u.path != "/callback":
                    self.send_error(404)
                    return
                q = dict(urllib.parse.parse_qsl(u.query))
                ok = bool(q.get("code"))
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.end_headers()
                self.wfile.write(PAGE_RETOUR.format(MSG_OK if ok else MSG_ECHEC).encode())
                if not parent.recu.is_set():
                    parent.params = q
                    parent.recu.set()

            def log_message(self, *a: Any) -> None:  # le code ne va jamais au journal
                return

        self.serveur = http.server.HTTPServer(("127.0.0.1", 0), _Gestion)
        self.adresse = f"http://127.0.0.1:{self.serveur.server_address[1]}/callback"
        self._fil = threading.Thread(target=self.serveur.serve_forever, daemon=True, name="mcp-oauth-retour")
        self._fil.start()

    def attendre(self, delai: float) -> dict[str, str]:
        if not self.recu.wait(delai):
            raise ErreurOAuth("pas de réponse du navigateur (délai dépassé)")
        return self.params

    def fermer(self) -> None:
        self.serveur.shutdown()
        self.serveur.server_close()


def adresse_autorisation(
    meta: dict[str, Any], *, client_id: str, retour: str, state: str, defi: str, ressource: str, portees: list[str]
) -> str:
    params = {
        "response_type": "code",
        "client_id": client_id,
        "redirect_uri": retour,
        "state": state,
        "code_challenge": defi,
        "code_challenge_method": "S256",
        "resource": ressource,
    }
    if portees:
        params["scope"] = " ".join(portees)
    sep = "&" if "?" in str(meta["authorization_endpoint"]) else "?"
    return f"{meta['authorization_endpoint']}{sep}{urllib.parse.urlencode(params)}"


# ── 5. Jetons ────────────────────────────────────────────────────────────────────────────────────────────────────────
def _jetons(r: Reponse, avant: str = "") -> dict[str, Any]:
    data = r.json()
    if r.statut != 200 or not isinstance(data, dict) or not data.get("access_token"):
        raise ErreurOAuth(f"jeton refusé (HTTP {r.statut})")
    duree = int(data.get("expires_in") or 0)
    return {
        "access_token": str(data["access_token"]),
        "refresh_token": str(data.get("refresh_token") or avant),
        "expires_at": int(time.time()) + duree if duree else None,
    }


def _formulaire_client(client: dict[str, Any]) -> dict[str, str]:
    d = {"client_id": str(client["client_id"])}
    if client.get("client_secret"):
        d["client_secret"] = str(client["client_secret"])
    return d


def echanger_code(meta: dict[str, Any], emetteur: str, client: dict[str, Any], **kw: str) -> dict[str, Any]:
    donnees = {
        "grant_type": "authorization_code",
        "code": kw["code"],
        "redirect_uri": kw["retour"],
        "code_verifier": kw["verificateur"],
        "resource": kw["ressource"],
        **_formulaire_client(client),
    }
    return _jetons(requete("POST", _point(meta["token_endpoint"], emetteur, "token_endpoint"), donnees=donnees))


def _coffre() -> Any:
    from jarvis_core.socle.config import secrets

    return secrets.coffre()


def lire(nom: str) -> dict[str, Any] | None:
    try:
        brut = _coffre().lire(nom_secret(nom))
    except Exception as exc:  # noqa: BLE001 — trousseau verrouillé : pas de jeton OAuth, jamais la valeur au journal
        logger.warning("OAuth MCP %s : trousseau illisible (%s)", nom, type(exc).__name__)
        return None
    try:
        data = json.loads(brut) if brut else None
    except ValueError:
        logger.warning("OAuth MCP %s : entrée du trousseau illisible, à reconnecter", nom)
        return None
    return data if isinstance(data, dict) and data.get("access_token") else None


def ranger(nom: str, data: dict[str, Any]) -> None:
    _coffre().ecrire(nom_secret(nom), json.dumps(data, separators=(",", ":")))


def connecter(
    nom: str,
    url_mcp: str,
    *,
    ouvrir: Callable[[str], Any] | None = None,
    delai: float = DELAI_NAVIGATEUR_S,
    afficher: Callable[[str], Any] = print,
) -> dict[str, Any]:
    """Le parcours complet ; rend {emetteur, expire_a} (jamais un jeton). ErreurOAuth si une étape échoue."""
    d = decouvrir(url_mcp)
    meta, emetteur = d["metadonnees"], d["emetteur"]
    retour = Retour()
    try:
        client = enregistrer_client(meta, emetteur, retour.adresse)
        verificateur, defi = paire_pkce()
        state = _alea.token_urlsafe(24)
        url = adresse_autorisation(
            meta,
            client_id=str(client["client_id"]),
            retour=retour.adresse,
            state=state,
            defi=defi,
            ressource=d["ressource"],
            portees=d["portees"],
        )
        afficher(f"Ouvrez cette page pour autoriser Jarvis (si le navigateur ne s'ouvre pas) :\n{url}")
        (ouvrir or webbrowser.open)(url)
        q = retour.attendre(delai)
    finally:
        retour.fermer()
    if q.get("error"):
        raise ErreurOAuth(f"autorisation refusée ({q['error'][:60]})")
    if not _alea.compare_digest(q.get("state", ""), state) or not q.get("code"):
        raise ErreurOAuth("réponse d'autorisation invalide (state)")
    jetons = echanger_code(
        meta,
        emetteur,
        client,
        code=q["code"],
        retour=retour.adresse,
        verificateur=verificateur,
        ressource=d["ressource"],
    )
    ranger(
        nom,
        {
            **jetons,
            "emetteur": emetteur,
            "token_endpoint": meta["token_endpoint"],
            "ressource": d["ressource"],
            **_formulaire_client(client),
        },
    )
    return {"emetteur": emetteur, "expire_a": jetons["expires_at"]}


def rafraichir(nom: str, data: dict[str, Any]) -> dict[str, Any]:
    if not data.get("refresh_token"):
        raise ErreurOAuth("pas de jeton de rafraîchissement")
    donnees = {"grant_type": "refresh_token", "refresh_token": str(data["refresh_token"]), **_formulaire_client(data)}
    if data.get("ressource"):
        donnees["resource"] = str(data["ressource"])
    url = _point(data.get("token_endpoint"), str(data.get("emetteur") or ""), "token_endpoint")
    neuf = {**data, **_jetons(requete("POST", url, donnees=donnees), str(data["refresh_token"]))}
    ranger(nom, neuf)
    return neuf


def jeton(nom: str, *, rafraichir_si_besoin: bool = True) -> str | None:
    """Le jeton d'accès OAuth du serveur, rafraîchi s'il expire dans la minute ; None s'il n'y en a pas (ou plus)."""
    data = lire(nom)
    if data is None:
        return None
    expire = data.get("expires_at")
    if isinstance(expire, int) and expire - MARGE_EXPIRATION_S < time.time():
        if not rafraichir_si_besoin:
            return None
        try:
            data = rafraichir(nom, data)
        except ErreurOAuth as exc:
            logger.warning("OAuth MCP %s : rafraîchissement impossible (%s) ; jarvis mcp connecter %s", nom, exc, nom)
            return None
    return str(data["access_token"])


def present(nom: str) -> bool:
    """Un jeton OAuth est-il rangé (même expiré : il sera rafraîchi) ? Rien ne part sur le réseau."""
    return lire(nom) is not None
