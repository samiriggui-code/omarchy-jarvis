"""Le pliage d'accents, écrit une seule fois (règle 2 du code premium : un helper existe une fois, dans `socle/util/`).

Avant l'étape 5B, une quarantaine de fichiers recopiaient leur `_fold` / `_plier`. Les copies ne faisaient pas toutes
la même chose : la forme de décomposition (NFKD ou NFD), le filtre (marque combinante, catégorie « Mn », ASCII seul,
lettres et chiffres seuls) et l'ordre minuscule/décomposition changent le résultat sur des centaines de caractères
(vérifié caractère par caractère sur tout Unicode). Chaque variante réellement employée a donc ici sa fonction, au
comportement identique à l'octet près aux copies qu'elle remplace ; une copie isolée et différente reste chez elle.

Les fonctions prennent un `str` : l'appelant garde ses conversions (`s or ""`, `str(t)`), comme avant.
"""

from __future__ import annotations

import unicodedata


def plier(texte: str) -> str:
    """Minuscules, décomposition NFKD, marques combinantes retirées : « Séjour Éclairé » → « sejour eclaire ».

    Les caractères non latins restent (« ß », « œ », lettres grecques) ; les ligatures se décomposent (« ﬁ » → « fi »)."""
    return "".join(c for c in unicodedata.normalize("NFKD", texte.lower()) if not unicodedata.combining(c))


def plier_nfd(texte: str) -> str:
    """Minuscules, décomposition NFD, caractères de catégorie « Mn » retirés : « Séries » → « series ».

    Proche de `plier` mais pas identique : NFD ne décompose pas les ligatures ni les formes de compatibilité, et le
    filtre « Mn » diffère de `combining()` sur plus d'un millier de caractères."""
    return "".join(c for c in unicodedata.normalize("NFD", texte.lower()) if unicodedata.category(c) != "Mn")


def plier_ascii(texte: str) -> str:
    """Minuscules, puis NFKD, puis ASCII seul (le reste est jeté) : « Dépôt Œuvre » → « depot uvre »."""
    return unicodedata.normalize("NFKD", texte.lower()).encode("ascii", "ignore").decode()


def ascii_puis_minuscules(texte: str) -> str:
    """NFKD, ASCII seul, puis minuscules : « Dépôt » → « depot ».

    L'ordre compte : sur 492 caractères (lettres en exposant « ᴬ », lettres doubles « ℂ », « ₨ »…), `plier_ascii`
    laisse une majuscule que celle-ci rabaisse. Ne pas fondre les deux."""
    return unicodedata.normalize("NFKD", texte).encode("ascii", "ignore").decode().lower()


def cle_alnum(texte: str) -> str:
    """Minuscules, NFD, lettres et chiffres seuls (accents, espaces, ponctuation retirés) : « Salle à manger » → « salleamanger »."""
    return "".join(c for c in unicodedata.normalize("NFD", texte.lower()) if c.isalnum())
