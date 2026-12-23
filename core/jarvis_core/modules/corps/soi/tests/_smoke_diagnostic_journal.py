"""Diagnostic par le journal : ce qui est cité dans une ligne (texte entre « », arguments d'un appel d'outil) n'en dit
pas l'issue. Lignes reprises du journal du 21/12 (sans valeur privée), passées par `analyser_lignes`, la fonction du
diagnostic du matin et du soir."""
from __future__ import annotations

from jarvis_core.modules.corps.soi import diagnostic as D

ECHECS: list[str] = []


def check(nom: str, ok: bool) -> None:
    print(("  ok  " if ok else "  ÉCHEC  ") + nom)
    if not ok:
        ECHECS.append(nom)


def titres(*messages: str, service: str = "jarvis-core") -> list[str]:
    return [a.titre for a in D.analyser_lignes([{"t": 1.0 + i, "msg": m, "service": service}
                                                for i, m in enumerate(messages)])]


def main() -> int:
    check("arguments d'un outil : pas un délai dépassé", titres(
        "[jarvis.brain] agent → outil mcp__bureau__clipboard {'action': 'write', 'text': "
        "'sudo ufw status | grep 19132; sudo timeout 20 tcpdump -ni any udp port 19132'}") == [])
    check("réponse citée du chat : pas un délai dépassé", titres(
        "[jarvis.core] chat libre · provider=cloud · composant=ResultPanel · "
        "« timeout: failed to run command ‘tcpdump’: No such file » → 195 car.") == [])
    check("arguments cités : un refus dans le texte ne compte pas non plus", titres(
        "[jarvis.brain] agent → outil mcp__bureau__terminal {'command': 'echo Connection refused'}") == [])
    check("un vrai délai dépassé reste relevé", titres(
        "[jarvis.missions] mission m12 : trop longue (délai dépassé)") == ["Délai dépassé"])
    check("hors citation, la règle lit toujours la ligne", titres(
        "[jarvis.x] « bonjour » : TimeoutError après 30 s") == ["Délai dépassé"])
    check("refus de connexion réel : toujours une panne", titres(
        "[chromium] connexion impossible (<urlopen error [Errno 111] Connection refused>) : nouvel essai dans 5 s",
        service="jarvis-interface") == ["Un service ne répond pas"])
    check("Chromium fermé pendant la reconnexion : rien à signaler", titres(
        "[chromium] fermé pendant la reconnexion : relance", service="jarvis-interface") == [])
    check("a_classer garde le nom de l'outil", D.a_classer(
        "agent → outil mcp__socle__clipboard {'text': 'x'}") == "agent → outil mcp__socle__clipboard")

    print(f"\n{len(ECHECS)} échec(s) : {', '.join(ECHECS)}" if ECHECS else "\nTout est bon.")
    return 1 if ECHECS else 0


if __name__ == "__main__":
    raise SystemExit(main())
