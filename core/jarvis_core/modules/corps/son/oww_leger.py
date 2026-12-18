"""openWakeWord sans scikit-learn (14/10, temps de démarrage) : `import openwakeword` charge
`openwakeword.custom_verifier_model`, qui importe scikit-learn (≈ 0,9 s) pour entraîner des vérificateurs que Jarvis
n'utilise pas. Avant le premier import, on pose à sa place un module vide : l'import tombe de 1,2 s à 0,35 s, et le
micro écoute d'autant plus tôt. `train_custom_verifier` lève si on l'appelait quand même.
"""
from __future__ import annotations

import sys
import types


def preparer() -> None:
    nom = "openwakeword.custom_verifier_model"
    if nom in sys.modules or "openwakeword" in sys.modules:
        return

    def train_custom_verifier(*_a: object, **_k: object) -> None:
        raise RuntimeError("vérificateur personnalisé d'openWakeWord non chargé par Jarvis (voir jarvis_core/oww_leger.py)")

    vide = types.ModuleType(nom)
    vide.train_custom_verifier = train_custom_verifier  # type: ignore[attr-defined]
    sys.modules[nom] = vide


__all__ = ["preparer"]
