"""contacts (2/11) : le carnet de contacts, hors dépôt, avec résolution « écris à maman » pour WhatsApp et les mails.

Un HOME temporaire : aucun vrai carnet n'est lu ni écrit. Import d'un .vcf (vCard 2.1 quoted-printable et 3.0),
recherche floue, résolution (carnet et proches de people), doublons, fusion et suppression avec l'accord du
propriétaire (owner_gate), refus aux enfants, masquage en tournage, journal sans données, branchement gmail.

    cd core && .venv/bin/python -m jarvis_core.tests contacts
"""
from __future__ import annotations

import asyncio
import json
import logging
import os
import stat
import tempfile
from pathlib import Path

FAILS: list[str] = []

VCF = (
    "BEGIN:VCARD\r\nVERSION:2.1\r\nN;CHARSET=UTF-8;ENCODING=QUOTED-PRINTABLE:Durand;Fatima;;;\r\n"
    "FN;CHARSET=UTF-8;ENCODING=QUOTED-PRINTABLE:Fatima Durand =C3=A9t=C3=A9\r\nNICKNAME:Maman\r\n"
    "TEL;CELL:06 11 22 33 44\r\nEMAIL;HOME:fatima@exemple.fr\r\nEND:VCARD\r\n"
    "BEGIN:VCARD\r\nVERSION:3.0\r\nFN:Ali Ben Salah\r\nNICKNAME:Tonton Ali\r\nTEL;TYPE=CELL:+33 6 55 44 33 22\r\n"
    "CATEGORIES:famille\r\nNOTE:Habite à Lyon\\, appelle le dimanche\r\nEND:VCARD\r\n"
    "BEGIN:VCARD\r\nVERSION:3.0\r\nFN:Ali B.\r\nTEL:0655443322\r\nEMAIL:ali@exemple.fr\r\nEND:VCARD\r\n"
    "BEGIN:VCARD\r\nVERSION:3.0\r\nFN:École Jules Ferry\r\nTEL:04 78 00 00 00\r\nEMAIL:ecole@exemple.fr\r\n"
    "CATEGORIES:école\r\nEND:VCARD\r\n"
    "BEGIN:VCARD\r\nVERSION:3.0\r\nFN:Alice Martin\r\nEMAIL:alice@exemple.fr\r\nEND:VCARD\r\n"
    "BEGIN:VCARD\r\nVERSION:3.0\r\nN:;;;;\r\nEND:VCARD\r\n"
)


def check(label: str, ok: bool, detail: str = "") -> None:
    print(("  OK  " if ok else "  ÉCHEC ") + label + (f" ({detail})" if detail and not ok else ""))
    if not ok:
        FAILS.append(label)


def main() -> int:
    home = Path(tempfile.mkdtemp(prefix="smoke-contacts-"))
    os.environ["HOME"] = str(home)
    (home / "Downloads").mkdir()
    (home / "Downloads" / "contacts.vcf").write_text(VCF, encoding="utf-8")
    (home / "Downloads" / "notes.txt").write_text("pas une vcard")
    (home / ".config/jarvis").mkdir(parents=True)
    (home / ".config/jarvis/people.json").write_text(json.dumps(
        {"ingrid": {"name": "Ingrid", "relation": "fille", "age": 9, "memories": []}}), encoding="utf-8")

    from jarvis_core.modules.communication.messages import contacts_tools as C
    from jarvis_core.socle.securite import owner_gate
    from jarvis_core.socle.util import ui_hook

    vus: list[dict] = []
    ui_hook.emit = lambda m: vus.append(m)
    C._child = lambda: False
    journaux: list[str] = []

    class Capte(logging.Handler):
        def emit(self, r: logging.LogRecord) -> None:
            journaux.append(r.getMessage())

    lg = logging.getLogger("jarvis.brain.contacts")
    lg.addHandler(Capte())
    lg.setLevel(logging.INFO)

    def appel(**a):
        r = asyncio.run(C.contacts.handler(a))
        return r, r["content"][0]["text"]

    print("1. Import vCard")
    r, t = appel(action="importer", fichier="contacts.vcf")
    check("import : 5 cartes lues, 4 ajoutées, 1 complétée (même numéro), 1 vide ignorée",
          not r.get("is_error") and "5 cartes lues : 4 fiches ajoutées, 1 complétées" in t, t)
    fiches = C.charger()
    mode = stat.S_IMODE(C.chemin().stat().st_mode)
    check("stocké hors dépôt, ~/.local/share/jarvis/contacts.json en 0600", C.chemin().is_file() and mode == 0o600, oct(mode))
    check("dossier en 0700", stat.S_IMODE(C.chemin().parent.stat().st_mode) == 0o700)
    fatima = next((f for f in fiches.values() if f["nom"].startswith("Fatima")), {})
    check("quoted-printable UTF-8 décodé (vCard 2.1 d'Android)", fatima.get("nom") == "Fatima Durand été", fatima.get("nom"))
    ali = next((f for f in fiches.values() if f["nom"] == "Ali Ben Salah"), {})
    check("même numéro écrit autrement : fiche complétée, pas doublée",
          ali.get("emails") == ["ali@exemple.fr"] and "Ali B." in ali.get("surnoms", []) and len(ali.get("numeros", [])) == 1,
          str(ali))
    check("note avec virgule échappée, groupe", ali.get("notes") == "Habite à Lyon, appelle le dimanche"
          and ali.get("groupe") == "famille", str(ali))
    for fichier, attendu, label in (("notes.txt", ".vcf", "pas une vCard"), ("~/.ssh/x.vcf", "introuvable", "hors dossiers"),
                                     ("absent.vcf", "introuvable", "fichier absent")):
        r, t = appel(action="importer", fichier=fichier)
        check(f"import refusé : {label}", r.get("is_error") and attendu in t, t)

    print("2. Recherche floue et résolution")
    r, t = appel(action="chercher", requete="fatma")
    check("faute de frappe : « fatma » trouve Fatima", "Fatima" in t, t[:200])
    r, t = appel(action="chercher", requete="ecole")
    check("sans accent : « ecole » trouve l'École", "Jules Ferry" in t, t[:200])
    r, t = appel(action="chercher", requete="33 22")
    check("par numéro", "Ali Ben Salah" in t, t[:200])
    check("chercher affiche une fenêtre table", vus and vus[-1].get("panels", [{}])[0].get("type") == "table")
    f, cands, raison = C.resoudre("maman", "whatsapp")
    check("« écris à maman » → la fiche au surnom Maman", f is not None and f["nom"].startswith("Fatima"), raison)
    f, cands, raison = C.resoudre("tonton ali", "telephone")
    check("« tonton Ali » → Ali Ben Salah", f is not None and f["nom"] == "Ali Ben Salah", raison)
    f, cands, raison = C.resoudre("Ali", "")
    check("« Ali » (Ali Ben Salah, Alice Martin) : ambigu, candidats rendus, rien choisi", f is None and len(cands) >= 2, f"{raison} {len(cands)}")
    f, cands, raison = C.resoudre("Personne Inconnue", "")
    check("inconnu : rien", f is None and not cands, raison)
    f, cands, raison = C.resoudre("Ali Ben Salah", "mail")
    check("mail : l'adresse de la fiche", f is not None and f["emails"] == ["ali@exemple.fr"], raison)
    r, t = appel(action="resoudre", requete="maman", canal="mail")
    check("l'outil resoudre rend la fiche et l'adresse", not r.get("is_error") and "fatima@exemple.fr" in t, t)
    check("noms_whatsapp(« maman ») = le nom de la fiche", C.noms_whatsapp("maman") == ["Fatima Durand été"],
          str(C.noms_whatsapp("maman")))
    r, t = appel(action="ajouter", nom="Ingrid Durand", proche="Ingrid", numeros=["07 00 00 00 01"])
    check("lien vers un proche de people", not r.get("is_error"), t)
    f, _, raison = C.resoudre("ma fille", "")
    f2, _, _ = C.resoudre("fille", "")
    check("« fille » (relation dans people) → la fiche liée au proche", f2 is not None and f2["nom"] == "Ingrid Durand", raison)
    r, t = appel(action="ajouter", nom="X", proche="Inconnu")
    check("proche inconnu de people : refusé", r.get("is_error") and "people" in t, t)
    r, t = appel(action="ajouter", nom="Y", emails=["pas-une-adresse"])
    check("e-mail invalide : refusé", r.get("is_error") and "invalide" in t, t)

    print("3. Doublons, fusion et suppression avec accord")
    r, t = appel(action="ajouter", nom="Alice Martin", numeros=["06 99 88 77 66"])
    check("ajout d'un homonyme : signalé", "doublons" in t, t)
    groupes = C.doublons(C.charger())
    check("doublons : les deux Alice Martin", any(len(g) == 2 and all(C.charger()[k]["nom"] == "Alice Martin" for k in g)
                                                for g in groupes), str(groupes))
    g = next(g for g in groupes if all(C.charger()[k]["nom"] == "Alice Martin" for k in g))
    owner_gate.reset()
    r, t = appel(action="fusionner", id=g[0], avec=[g[1]])
    check("fusion : d'abord l'accord du propriétaire", r.get("is_error") and "RIEN N'EST FAIT" in t
          and len(C.charger()) == 6, t[:80])
    owner_gate.heard("non, attends")
    r, t = appel(action="fusionner", id=g[0], avec=[g[1]])
    check("un « non » ne vaut pas accord", r.get("is_error") and len(C.charger()) == 6)
    owner_gate.heard("oui")
    r, t = appel(action="fusionner", id=g[0], avec=[g[1]])
    fus = C.charger().get(g[0], {})
    check("après « oui » : fusionnées, numéro et e-mail réunis", not r.get("is_error") and len(C.charger()) == 5
          and fus.get("emails") == ["alice@exemple.fr"] and fus.get("numeros") == ["06 99 88 77 66"], f"{t} {fus}")
    r, t = appel(action="fusionner", id=g[0], avec=[g[1]])
    check("un id disparu : refusé", r.get("is_error"))
    owner_gate.reset()
    r, t = appel(action="supprimer", id=g[0])
    check("suppression : d'abord l'accord", r.get("is_error") and "RIEN N'EST FAIT" in t and g[0] in C.charger())
    owner_gate.heard("je confirme")
    r, t = appel(action="supprimer", id=g[0])
    check("après accord : supprimée", not r.get("is_error") and g[0] not in C.charger(), t)

    print("4. Enfant, tournage, export, journal")
    C._child = lambda: True
    avant = C.chemin().read_bytes()
    for a in (dict(action="ajouter", nom="Z"), dict(action="importer", fichier="contacts.vcf"),
              dict(action="modifier", id=ali.get("id", ""), notes="x"), dict(action="exporter")):
        r, t = appel(**a)
        check(f"un enfant : {a['action']} refusé", r.get("is_error") and "enfant" in t, t)
    check("rien n'a changé", C.chemin().read_bytes() == avant)
    r, t = appel(action="chercher", requete="maman")
    check("un enfant peut chercher", not r.get("is_error"), t[:80])
    C._child = lambda: False
    C._tournage = lambda: True
    vus.clear()
    r, t = appel(action="chercher", requete="ali")
    affiche = json.dumps(vus, ensure_ascii=False)
    check("tournage : numéros et adresses masqués pour le cerveau", "55 44 33 22" not in t and "ali@exemple.fr" not in t
          and "••" in t, t[:200])
    check("tournage : masqués à l'écran", "55 44 33 22" not in affiche and "ali@exemple" not in affiche and "••" in affiche)
    r, t = appel(action="resoudre", requete="maman", canal="mail")
    check("tournage : resoudre garde l'adresse (pour écrire) et dit de ne pas la prononcer", "fatima@exemple.fr" in t
          and "tournage" in t, t)
    C._tournage = lambda: False
    r, t = appel(action="exporter")
    exp = next((home / "Downloads").glob("contacts-jarvis-*.vcf"), None)
    check("export vCard dans ~/Downloads en 0600", exp is not None and stat.S_IMODE(exp.stat().st_mode) == 0o600, t)
    relu = C.lire_vcf(exp.read_text(encoding="utf-8")) if exp else []
    check("l'export se relit (aller-retour)", len(relu) == len(C.charger())
          and any(c["notes"] == "Habite à Lyon, appelle le dimanche" for c in relu), str(len(relu)))
    secrets_vus = ("Fatima", "Ali", "06 ", "@exemple", "Lyon", "maman", "Maman", "Ingrid")
    check("journal : des compteurs, jamais un nom, un numéro ou une adresse",
          journaux and not any(s in j for j in journaux for s in secrets_vus), str([j for j in journaux if any(s in j for s in secrets_vus)][:3]))

    print("5. Branchement gmail")
    adr, raison = C.adresse_pour("maman")
    check("gmail : « maman » → l'adresse de la fiche", adr == "fatima@exemple.fr", raison)
    adr, raison = C.adresse_pour("Durand")
    check("gmail : ambigu → aucune adresse, la raison", adr == "" and "ne tranche pas" in raison, f"{adr} {raison}")
    from jarvis_core.modules.communication.messages import mail_tools as M

    M._creds = lambda: ("moi@exemple.fr", "x")
    M._child = lambda: False
    owner_gate.reset()
    r = asyncio.run(M.gmail.handler({"action": "send", "to": "maman", "subject": "Coucou", "body": "Bisous"}))
    check("gmail send to=maman : résolu, puis l'accord est demandé (rien n'est envoyé)",
          r.get("is_error") is None and "RIEN N'EST FAIT" in r["content"][0]["text"], str(r)[:200])
    r = asyncio.run(M.gmail.handler({"action": "send", "to": "Durand", "subject": "x", "body": "y"}))
    check("gmail send to=Durand : refusé avant l'accord (ambigu)", r.get("is_error") and "ne tranche pas" in r["content"][0]["text"])

    print(f"\n{'ÉCHECS : ' + ', '.join(FAILS) if FAILS else 'Tout est bon.'}")
    return 1 if FAILS else 0


if __name__ == "__main__":
    raise SystemExit(main())
