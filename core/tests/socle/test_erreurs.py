"""Les erreurs de Jarvis (`socle/erreurs.py`) : un code par famille, un message en français."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from jarvis_core.socle.erreurs import CodeErreur, JarvisError


def test_code_et_message() -> None:
    e = JarvisError(CodeErreur.CONNEXION, "Home Assistant ne répond pas.")
    assert e.code is CodeErreur.CONNEXION
    assert e.message == "Home Assistant ne répond pas."
    assert str(e) == "[connexion] Home Assistant ne répond pas."
    assert e.args == ("Home Assistant ne répond pas.",)
    assert repr(e) == "JarvisError(CONNEXION, 'Home Assistant ne répond pas.')"


def test_attrapee_comme_une_exception() -> None:
    with pytest.raises(JarvisError) as info:
        raise JarvisError(CodeErreur.GARDE, "Il faut l'accord du propriétaire.")
    assert info.value.code == "garde"  # StrEnum : la valeur se compare au texte


def test_familles() -> None:
    attendues = {"config", "secret", "connexion", "outil", "garde", "registre", "voix", "interne"}
    assert {c.value for c in CodeErreur} == attendues
