"""Garde-fou des commits : aucun fichier sensible ne part dans un dépôt (4/11, repris de Cindy).

Jarvis fait travailler ses agents dans des dépôts git (missions, équipes, studio). Un agent pressé peut faire
`git add -A` et embarquer un `.env`, une clé SSH ou un coffre de mots de passe : ce module pose un crochet
`pre-commit` qui refuse alors le commit, avec la raison. Les modèles (`.env.example`, `.env.sample`,
`.env.template`) restent permis.

    python -m jarvis_core.modules.dev.projets.chemins_sensibles --hook     # ce que lance le crochet
    installer(depot)                                                       # pose le crochet (si absent ou déjà le nôtre)
"""
from __future__ import annotations

import fnmatch
import subprocess
import sys
from pathlib import Path, PurePosixPath

MARQUE = "# jarvis: garde-fou des fichiers sensibles"
MODELES = (".example", ".sample", ".template", ".dist")
MOTIFS = (
    ".env", ".env.*", "*.env",
    "*.pem", "*.key", "*.p12", "*.pfx", "*.jks", "*.keystore", "*.kdbx",
    "id_rsa*", "id_ecdsa*", "id_ed25519*", "id_dsa*",
    "credentials*.json", "service-account*.json", "client_secret*.json",
    ".netrc", ".pypirc", ".npmrc", ".htpasswd",
    "secrets.yaml", "secrets.yml", "secrets.toml", "secrets.json",
)
_RAISONS = {
    "env": "fichier d'environnement (clés, jetons)",
    "ssh": "clé SSH",
    "cle": "clé ou certificat privé",
    "coffre": "coffre de mots de passe",
    "ident": "fichier d'identifiants",
}


def _raison(nom: str) -> str:
    if nom.startswith(".env") or nom.endswith(".env"):
        return _RAISONS["env"]
    if nom.startswith("id_"):
        return _RAISONS["ssh"]
    if nom.endswith(".kdbx"):
        return _RAISONS["coffre"]
    if fnmatch.fnmatch(nom, "*.*") and nom.rsplit(".", 1)[1] in ("pem", "key", "p12", "pfx", "jks", "keystore"):
        return _RAISONS["cle"]
    return _RAISONS["ident"]


def sensible(chemin: str) -> str:
    """→ la raison si ce chemin (relatif au dépôt) ne doit jamais être commité, sinon ""."""
    p = PurePosixPath(chemin.replace("\\", "/"))
    nom = p.name
    if not nom:
        return ""
    if ".ssh" in p.parts[:-1]:
        return _RAISONS["ssh"]
    if nom.lower().endswith(MODELES) or nom.endswith(".pub"):
        return ""                                          # modèle à remplir, clé publique : permis
    if any(fnmatch.fnmatchcase(nom, m) for m in MOTIFS):
        return _raison(nom)
    return ""


def bloques(chemins: list[str]) -> list[tuple[str, str]]:
    return [(c, r) for c in chemins if (r := sensible(c))]


def _indexes(depot: Path) -> list[str]:
    """Les fichiers ajoutés ou modifiés dans l'index (les suppressions passent : retirer un secret est permis)."""
    r = subprocess.run(["git", "diff", "--cached", "--name-only", "--diff-filter=ACMR", "-z"], cwd=depot,
                       capture_output=True, text=True)
    return [c for c in r.stdout.split("\0") if c]


def crochet(depot: Path | None = None) -> int:
    """Le crochet pre-commit : 1 (commit refusé) si un fichier sensible est dans l'index."""
    trouves = bloques(_indexes(depot or Path.cwd()))
    if not trouves:
        return 0
    print("Jarvis refuse ce commit : il contient des fichiers sensibles.", file=sys.stderr)
    for c, r in trouves:
        print(f"  {c} — {r}", file=sys.stderr)
    print("Retirez-les de l'index (git rm --cached <fichier>) et ajoutez-les au .gitignore.", file=sys.stderr)
    return 1


def _dossier_crochets(depot: Path) -> Path | None:
    r = subprocess.run(["git", "rev-parse", "--git-common-dir"], cwd=depot, capture_output=True, text=True)
    if r.returncode != 0:
        return None
    commun = Path(r.stdout.strip())
    return (commun if commun.is_absolute() else (depot / commun)).resolve() / "hooks"


def installer(depot: Path) -> str:
    """Pose le crochet pre-commit du dépôt (partagé par ses worktrees). Ne remplace jamais un crochet qui n'est
    pas le nôtre. → "posé", "déjà là", "crochet existant gardé" ou "pas un dépôt git"."""
    dossier = _dossier_crochets(depot)
    if dossier is None:
        return "pas un dépôt git"
    fichier = dossier / "pre-commit"
    core = Path(__file__).resolve().parents[4]             # core/ (le paquet jarvis_core y est importable)
    python = core / ".venv" / "bin" / "python"
    texte = (f"#!/bin/sh\n{MARQUE}\n"
             f"PYTHONPATH='{core}' exec '{python if python.exists() else sys.executable}' "
             f"-m jarvis_core.modules.dev.projets.chemins_sensibles --hook\n")
    if fichier.exists():
        ancien = fichier.read_text(encoding="utf-8", errors="ignore")
        if MARQUE not in ancien:
            return "crochet existant gardé"
        if ancien == texte:
            return "déjà là"
    dossier.mkdir(parents=True, exist_ok=True)
    fichier.write_text(texte, encoding="utf-8")
    fichier.chmod(0o755)
    return "posé"


if __name__ == "__main__":
    if "--hook" in sys.argv[1:]:
        sys.exit(crochet())
    for c in sys.argv[1:]:
        print(f"{c}: {sensible(c) or 'permis'}")
