"""Données de `ecole_extraire.py` : documents officiels, notions relevées à la main, calendrier zone C.

Chaque notion relevée à la main porte un MOTIF : un court extrait copié du PDF officiel. `ecole_extraire.py` le cherche
dans le texte du document (accents et espaces ignorés) pour donner la page ; une notion dont le motif est introuvable
fait échouer l'extraction (rien n'est présenté comme officiel sans être vérifié dans le texte).

Aucun prénom, aucune donnée personnelle : seulement des niveaux (CE2, CM2, 6e).
"""

from __future__ import annotations

from typing import Any

# clé → (chemin sous ~/jarvis-data/ecole, libellé de la référence). « ocr: » = PDF image, texte lu par OCR page à page.
DOCS: dict[str, tuple[str, str]] = {
    "fr2": ("ce2/officiel/c2-francais-annexe3-BO41-2024.pdf", "Français cycle 2, BO n°41 du 31/10/2024, annexe 3"),
    "ma2": ("ce2/officiel/c2-maths-annexe4-BO41-2024.pdf", "Mathématiques cycle 2, BO n°41 du 31/10/2024, annexe 4"),
    "c2-2020": ("ce2/officiel/c2-arts-questionner-le-monde-BO2020.pdf", "Programme du cycle 2, BO n°31 du 30/07/2020"),
    "emc": ("ce2/officiel/c2-emc-BO24-2024.pdf", "EMC du CP à la terminale, BO n°24 du 13/06/2024"),
    "ang-ce2": ("ce2/officiel/c2-anglais-attendus-ce2.pdf", "Attendus de fin de CE2, anglais (éduscol)"),
    "fr3": ("cm2/officiel/c3-francais-BO16-2025.pdf", "Français cycle 3, BO n°16 du 17/04/2025"),
    "ma3": ("cm2/officiel/c3-maths-BO16-2025.pdf", "Mathématiques cycle 3, BO n°16 du 17/04/2025"),
    "c3-2023": (
        "cm2/officiel/c3-programme-consolide-2023-histgeo-sciences-eps-2020.pdf",
        "Programme du cycle 3 consolidé, BO n°31 du 30/07/2020 et BO n°25 du 22/06/2023",
    ),
    "ang-cm2": ("cm2/officiel/c3-anglais-attendus-cm2.pdf", "Attendus de fin de CM2, anglais (éduscol)"),
    "hg3": ("cm1/officiel/c3-histoire-geo-BO22-2026.pdf", "Histoire-géographie cycle 3, BO n°22 du 28/05/2026"),
    "sci3": ("ocr:_txt/ocr/sci3", "Sciences et technologie cycle 3, BO n°24 du 11/06/2026 (texte lu par OCR)"),
    "eps3": ("cm1/officiel/c3-eps-BO22-2026.pdf", "EPS cycle 3, BO n°22 du 28/05/2026"),
    "ang-6e": ("6e/officiel/lv-anglais-college-BO22-2025.pdf", "Anglais collège, BO n°22 du 29/05/2025, annexe 3"),
    "ma6-livret": ("6e/officiel/livret-maths-6e-2026.pdf", "Livret d'accompagnement mathématiques 6e (éduscol, 2026)"),
}

# Niveau → année scolaire visée, cycle, documents de français et de maths (extraits automatiquement), matières en
# vigueur (calendrier de mise en œuvre des nouveaux programmes, éduscol 07.2026).
NIVEAUX: dict[str, dict[str, object]] = {
    "CE2": {
        "annee": "2026-2027",
        "cycle": 2,
        "fr": "fr2",
        "ma": "ma2",
        "note": "En 2026-2027, le CE2 suit les nouveaux programmes de français et de mathématiques (BO n°41 de 2024) "
        "et d'EMC (BO n°24 de 2024) ; questionner le monde, anglais et EPS restent ceux de 2020 (les "
        "nouveaux entrent au CE2 à la rentrée 2027).",
    },
    "CM2": {
        "annee": "2026-2027",
        "cycle": 3,
        "fr": "fr3",
        "ma": "ma3",
        "note": "En 2026-2027, le CM2 suit les nouveaux programmes de français et de mathématiques (BO n°16 de 2025) "
        "et d'EMC (BO n°24 de 2024) ; histoire-géographie, sciences, anglais et EPS restent ceux de 2020/2023 "
        "(les nouveaux entrent au CM2 à la rentrée 2027).",
    },
    "6e": {
        "annee": "2027-2028",
        "cycle": 3,
        "fr": "fr3",
        "ma": "ma3",
        "note": "La 6e est l'année 2027-2028 (entrée au collège). Français et mathématiques : BO n°16 de 2025 ; EMC : "
        "BO n°24 de 2024 ; anglais : BO n°22 de 2025 ; histoire-géographie, sciences et EPS : nouveaux "
        "programmes de 2026, appliqués en 6e à la rentrée 2027.",
    },
}

# (niveau, matière, domaine, libellé court, document, motif cherché dans le texte)
# fmt: off
NOTIONS: list[tuple[str, str, str, str, str, str]] = [
    # ── CE2 : questionner le monde (programme 2020) ──
    ("CE2", "sciences", "Qu'est-ce que la matière ?", "Les trois états de la matière et les changements d'état", "c2-2020", "Identifier les trois états de la matière"),
    ("CE2", "sciences", "Qu'est-ce que la matière ?", "Les états de l'eau : liquide, glace, vapeur d'eau", "c2-2020", "Les états de l’eau (liquide, glace, vapeur"),
    ("CE2", "sciences", "Qu'est-ce que la matière ?", "L'air existe : effets et propriétés (l'état gazeux, abordé au CE2)", "c2-2020", "Tout ce qui est lié à l’état gazeux est abordé en CE2"),
    ("CE2", "sciences", "Le monde vivant", "Le cycle de vie des êtres vivants", "c2-2020", "Le cycle de vie des êtres vivants"),
    ("CE2", "sciences", "Le monde vivant", "Régimes alimentaires de quelques animaux", "c2-2020", "Régimes alimentaires de quelques animaux"),
    ("CE2", "sciences", "Le monde vivant", "Les besoins vitaux des végétaux", "c2-2020", "Quelques besoins vitaux des végétaux"),
    ("CE2", "sciences", "Le monde vivant", "Relations alimentaires et chaînes de prédation", "c2-2020", "Chaînes de prédation"),
    ("CE2", "sciences", "Le monde vivant", "Hygiène de vie : équilibre alimentaire, sommeil, activité physique", "c2-2020", "La notion d’équilibre alimentaire"),
    ("CE2", "sciences", "Les objets techniques", "Le circuit électrique simple et le rôle de l'interrupteur", "c2-2020", "Constituants et fonctionnement d’un circuit"),
    ("CE2", "sciences", "Les objets techniques", "Bons conducteurs et isolants", "c2-2020", "Exemples de bon conducteurs et d’isolants"),
    ("CE2", "sciences", "Les objets techniques", "Règles élémentaires de sécurité électrique", "c2-2020", "Règles élémentaires de sécurité."),
    ("CE2", "sciences", "Les objets techniques", "Premiers usages du traitement de texte", "c2-2020", "avec le traitement de texte"),
    ("CE2", "histoire-géographie", "Se situer dans l'espace", "Lire des plans, se repérer sur des cartes (titre, échelle, légende)", "c2-2020", "Lire des plans, se repérer sur des cartes"),
    ("CE2", "histoire-géographie", "Se situer dans l'espace", "Situer sa région, la France, l'Europe, les continents et océans", "c2-2020", "Repérer la position de sa région, de la France"),
    ("CE2", "histoire-géographie", "Se situer dans l'espace", "La Terre dans le système solaire", "c2-2020", "Savoir que la Terre fait partie d’un univers"),
    ("CE2", "histoire-géographie", "Se situer dans le temps", "Calendrier, heures, durées et leurs unités", "c2-2020", "Unités de mesure usuelles de durées"),
    ("CE2", "histoire-géographie", "Se situer dans le temps", "Frises : antériorité, postériorité, simultanéité", "c2-2020", "Continuité et succession, antériorité et postériorité"),
    ("CE2", "histoire-géographie", "Se situer dans le temps", "Le temps long : périodes de l'histoire, personnages et dates", "c2-2020", "Repérer des périodes de l'histoire du monde"),
    ("CE2", "histoire-géographie", "Explorer les organisations du monde", "Comparer des modes de vie d'autrefois et d'ailleurs", "c2-2020", "Au CE2 : les élèves découvrent et comparent les modes de vie"),
    ("CE2", "histoire-géographie", "Explorer les organisations du monde", "Le quartier, le village, la ville : un espace organisé", "c2-2020", "Découvrir le quartier, le village, la ville"),
    ("CE2", "histoire-géographie", "Explorer les organisations du monde", "Reconnaître des paysages (littoraux, montagnes, villes, campagnes)", "c2-2020", "Reconnaître différents paysages"),
    ("CE2", "EMC", "Apprendre ensemble et vivre ensemble", "L'engagement pour le bien commun", "emc", "L’engagement pour le bien commun"),
    ("CE2", "EMC", "Apprendre ensemble et vivre ensemble", "La République et son fonctionnement", "emc", "La République et son fonctionnement"),
    ("CE2", "anglais", "Écouter et comprendre", "Comprendre les consignes de la classe et des mots familiers", "ang-ce2", "Il peut comprendre les consignes utilisées en"),
    ("CE2", "anglais", "Écouter et comprendre", "Suivre des instructions courtes et simples", "ang-ce2", "Il peut suivre des instructions courtes et"),
    ("CE2", "anglais", "Lire et comprendre", "Comprendre de petits messages simples et illustrés", "ang-ce2", "petits messages simples et brefs sur une"),
    ("CE2", "anglais", "Parler en continu", "Prononcer de façon compréhensible des mots et expressions mémorisés", "ang-ce2", "Il peut prononcer un répertoire de"),
    ("CE2", "anglais", "Parler en continu", "Reproduire un modèle oral court (répéter, réciter)", "ang-ce2", "Il peut lire et reproduire un modèle oral"),
    ("CE2", "EPS", "Champs d'apprentissage", "Produire une performance optimale, mesurable (courir, sauter, lancer)", "c2-2020", "Produire une performance optimale, mesurable"),
    ("CE2", "EPS", "Champs d'apprentissage", "Adapter ses déplacements à des environnements variés (savoir nager)", "c2-2020", "Adapter ses déplacements à des environnements variés"),
    ("CE2", "EPS", "Champs d'apprentissage", "S'exprimer devant les autres (danse, acrobatie)", "c2-2020", "S’exprimer devant les autres par une prestation"),
    ("CE2", "EPS", "Champs d'apprentissage", "Conduire et maîtriser un affrontement (jeux collectifs, lutte)", "c2-2020", "Conduire et maîtriser un affrontement"),
    # ── CM2 : histoire-géographie, sciences, EPS (programme 2020/2023), EMC 2024, anglais ──
    ("CM2", "histoire-géographie", "Histoire", "Le temps de la République : 1892, l'école de Jules Ferry, libertés et droits", "c3-2023", "Thème 1 - Le temps de la République"),
    ("CM2", "histoire-géographie", "Histoire", "L'âge industriel en France : énergies, machines, mine, usine, ville", "c3-2023", "Thème 2 - L’âge industriel en France"),
    ("CM2", "histoire-géographie", "Histoire", "Les deux guerres mondiales et la construction européenne", "c3-2023", "Thème 3 - La France, des guerres mondiales"),
    ("CM2", "histoire-géographie", "Géographie", "Se déplacer : au quotidien, de ville en ville, et développement durable", "c3-2023", "Thème 1 - Se déplacer"),
    ("CM2", "histoire-géographie", "Géographie", "Communiquer d'un bout à l'autre du monde grâce à l'Internet", "c3-2023", "Communiquer d’un bout à l’autre du monde grâce à l’Internet"),
    ("CM2", "histoire-géographie", "Géographie", "Mieux habiter : nature en ville, recycler, écoquartier", "c3-2023", "Thème 3 - Mieux habiter"),
    ("CM2", "sciences", "Matière, mouvement, énergie, information", "Propriétés de la matière et états physiques", "c3-2023", "Identifier les différents états physiques de"),
    ("CM2", "sciences", "Matière, mouvement, énergie, information", "Masse et volume", "c3-2023", "Masse et volume                                   Masse et volume"),
    ("CM2", "sciences", "Matière, mouvement, énergie, information", "Les mélanges et leur séparation", "c3-2023", "Séparer les constituants d’un mélange"),
    ("CM2", "sciences", "Matière, mouvement, énergie, information", "Décrire un mouvement selon un point de vue", "c3-2023", "Décrire un mouvement en précisant le point de vue."),
    ("CM2", "sciences", "Matière, mouvement, énergie, information", "Les formes et conversions d'énergie", "c3-2023", "Ressources en énergie et conversions d’énergie"),
    ("CM2", "sciences", "Matière, mouvement, énergie, information", "Lumière et ombres", "c3-2023", "Produire expérimentalement une ombre"),
    ("CM2", "sciences", "Matière, mouvement, énergie, information", "L'électricité : circuits, conducteurs et isolants", "c3-2023", "La notion de circulation du courant électrique"),
    ("CM2", "sciences", "Le vivant", "Organisation et classification des êtres vivants", "c3-2023", "Classer les organismes et établir les liens de parenté."),
    ("CM2", "sciences", "Le vivant", "La biodiversité actuelle et passée", "c3-2023", "Biodiversité actuelle et passée"),
    ("CM2", "sciences", "Le vivant", "Besoins alimentaires et nutrition humaine", "c3-2023", "Besoins alimentaires et nutrition humaine"),
    ("CM2", "sciences", "Le vivant", "Production et conservation des aliments", "c3-2023", "Production et conservation des aliments"),
    ("CM2", "sciences", "Le vivant", "Cycle de vie, reproduction et puberté", "c3-2023", "Reproduction et sexualité humaine"),
    ("CM2", "sciences", "Objets techniques", "Fonctionnement et constitution d'objets techniques", "c3-2023", "Description du fonctionnement et de la constitution d’objets techniques"),
    ("CM2", "sciences", "Objets techniques", "Concevoir et réaliser un objet technique", "c3-2023", "Démarche de conception et de réalisation d’un objet technique"),
    ("CM2", "sciences", "Objets techniques", "Programmer des objets : algorithmes et programmation", "c3-2023", "Algorithmes et programmation"),
    ("CM2", "sciences", "La planète Terre", "La Terre, une planète singulière et active", "c3-2023", "La Terre, une planète singulière et active"),
    ("CM2", "sciences", "La planète Terre", "Les écosystèmes et les effets des actions humaines", "c3-2023", "Écosystème : structure, fonctionnement et dynamique"),
    ("CM2", "EMC", "Vivre en République", "Citoyenneté et nationalité", "emc", "Citoyenneté et nationalité"),
    ("CM2", "EMC", "Vivre en République", "Libertés et droits fondamentaux", "emc", "Libertés et droits fondamentaux"),
    ("CM2", "EMC", "Vivre en République", "Respecter les droits de tous", "emc", "Respecter les droits de tous"),
    ("CM2", "EMC", "Vivre en République", "À l'école laïque", "emc", "À l’école laïque"),
    ("CM2", "anglais", "Écouter et comprendre", "Comprendre l'ensemble des consignes de la classe", "ang-cm2", "l’ensemble des consignes"),
    ("CM2", "anglais", "Écouter et comprendre", "Isoler des informations simples dans un message clair", "ang-cm2", "Il peut isoler des"),
    ("CM2", "anglais", "Lire et comprendre", "Comprendre de courts messages, courriels et récits illustrés", "ang-cm2", "messages ou courriels"),
    ("CM2", "anglais", "Parler en continu", "Prononcer et lire à haute voix des mots et expressions mémorisés", "ang-cm2", "Il peut prononcer de manière"),
    ("CM2", "anglais", "Écrire", "Écrire une série de phrases simples", "ang-cm2", "Écrire une série de phrases"),
    ("CM2", "EPS", "Champs d'apprentissage", "Produire une performance optimale, mesurable (courir, sauter, lancer)", "c3-2023", "Produire une performance optimale, mesurable"),
    ("CM2", "EPS", "Champs d'apprentissage", "Adapter ses déplacements à des environnements variés (savoir nager)", "c3-2023", "Adapter ses déplacements à des environnements variés"),
    ("CM2", "EPS", "Champs d'apprentissage", "S'exprimer devant les autres (danse, acrobatie)", "c3-2023", "S’exprimer devant les autres par une prestation"),
    ("CM2", "EPS", "Champs d'apprentissage", "Conduire et maîtriser un affrontement (jeux collectifs, lutte)", "c3-2023", "Conduire et maîtriser un affrontement"),
    # ── 6e (2027-2028) : histoire-géographie, sciences et EPS de 2026, EMC 2024, anglais 2025 ──
    ("6e", "histoire-géographie", "Histoire", "Se repérer dans le temps (thème introductif)", "hg3", "Thème introductif : Se repérer dans le temps"),
    ("6e", "histoire-géographie", "Histoire", "Du Paléolithique au Néolithique : chasseurs-cueilleurs et premiers agriculteurs", "hg3", "Thème 1 : Du Paléolithique au Néolithique"),
    ("6e", "histoire-géographie", "Histoire", "Proche-Orient et Égypte pharaonique : sociétés, États, dieux", "hg3", "Thème 2 : Des sociétés, des États, des dieux"),
    ("6e", "histoire-géographie", "Histoire", "Le monde grec : cités-États, citoyenneté, Alexandre le Grand", "hg3", "Thème 3 : Le monde grec"),
    ("6e", "histoire-géographie", "Histoire", "Les mondes celtes et la Méditerranée", "hg3", "Thème 4 : Les mondes celtes"),
    ("6e", "histoire-géographie", "Géographie", "Je me repère à la surface de la Terre (thème introductif)", "hg3", "Thème introductif : Je me repère à la surface de la Terre"),
    ("6e", "histoire-géographie", "Géographie", "Le peuplement de la Terre", "hg3", "Thème 1 : Le peuplement de la Terre"),
    ("6e", "histoire-géographie", "Géographie", "Habiter une métropole", "hg3", "Thème 2 : Habiter une métropole"),
    ("6e", "histoire-géographie", "Géographie", "Habiter un espace soumis à des contraintes naturelles", "hg3", "Thème 3 : Habiter un espace soumis à des contraintes naturelles"),
    ("6e", "histoire-géographie", "Géographie", "Habiter un espace exposé aux risques et au dérèglement climatique", "hg3", "Thème 4 : Habiter un espace exposé aux risques"),
    ("6e", "sciences", "La matière, les mouvements et les signaux", "Températures et paliers de changement d'état", "sci3", "Mesurer des températures de changement"),
    ("6e", "sciences", "La matière, les mouvements et les signaux", "Masse et volume : mesures, conversions, proportionnalité", "sci3", "Mesurer un volume de gaz par déplacement"),
    ("6e", "sciences", "La matière, les mouvements et les signaux", "Le mouvement décrit « par rapport à » un observateur", "sci3", "toujours décrit par rapport"),
    ("6e", "sciences", "La matière, les mouvements et les signaux", "Circuits électriques à une boucle, capteurs et moteurs", "sci3", "acquises précédemment dans le domaine de"),
    ("6e", "sciences", "Les êtres vivants dans leur environnement", "La cellule, unité commune des êtres vivants (microscope)", "sci3", "Identifier la cellule comme"),
    ("6e", "sciences", "Les êtres vivants dans leur environnement", "Classer les êtres vivants, lire un arbre de parenté", "sci3", "Lire et interpreter des arbres de parente"),
    ("6e", "sciences", "Les êtres vivants dans leur environnement", "L'espèce et la variation héréditaire", "sci3", "notion de variation"),
    ("6e", "sciences", "Les êtres vivants dans leur environnement", "Pollinisation : de la fleur au fruit et à la graine", "sci3", "de la pollinisation dans la"),
    ("6e", "sciences", "Les êtres vivants dans leur environnement", "Écosystèmes : milieu, peuplement, saisons", "sci3", "Etablir un lien entre un milieu et son peuplement"),
    ("6e", "sciences", "Le corps humain et la santé", "Alimentation humaine et micro-organismes (hygiène)", "sci3", "L'etude des microorganismes"),
    ("6e", "sciences", "Le corps humain et la santé", "Puberté et reproduction", "sci3", "relier puberte et reproduction"),
    ("6e", "EMC", "Vivre dans une société démocratique", "Représenter les autres et servir l'intérêt général", "emc", "Représenter les autres et servir l’intérêt général (5 à 6 heures)"),
    ("6e", "EMC", "Vivre dans une société démocratique", "Respecter des règles : la laïcité à l'École", "emc", "l’exemple de la laïcité à l’École"),
    ("6e", "EMC", "Vivre dans une société démocratique", "Le droit à la vie privée", "emc", "l’exemple du droit à la vie privée"),
    ("6e", "anglais", "Axes culturels (les cinq dans l'année)", "Personnes et personnages", "ang-6e", "Axe 1. Personnes et personnages"),
    ("6e", "anglais", "Axes culturels (les cinq dans l'année)", "Le quotidien : vivre, jouer, apprendre", "ang-6e", "Axe 2. Le quotidien : vivre, jouer, apprendre"),
    ("6e", "anglais", "Axes culturels (les cinq dans l'année)", "Pays et paysages", "ang-6e", "Axe 3. Pays et paysages"),
    ("6e", "anglais", "Axes culturels (les cinq dans l'année)", "Imaginaire, contes et légendes", "ang-6e", "Axe 4. Imaginaire, contes et légendes"),
    ("6e", "anglais", "Axes culturels (les cinq dans l'année)", "Arts et expression des sentiments", "ang-6e", "Axe 5. Arts et expression des sentiments"),
    ("6e", "EPS", "Champs d'apprentissage", "Produire une performance optimale mesurable", "eps3", "Produire une performance optimale mesurable"),
    ("6e", "EPS", "Champs d'apprentissage", "S'engager en sécurité dans un environnement inhabituel (savoir nager)", "eps3", "S’engager en sécurité et adapter son déplacement"),
    ("6e", "EPS", "Champs d'apprentissage", "Composer et réaliser une prestation corporelle", "eps3", "Composer et réaliser une prestation corporelle"),
    ("6e", "EPS", "Champs d'apprentissage", "Conduire une confrontation collective ou individuelle", "eps3", "Conduire et maitriser une confrontation"),
]

# Attendus de fin d'année ou de cycle relevés dans les textes (en plus des objectifs annuels de français et de maths,
# qui en tiennent lieu : « une clarification de la progressivité est désormais incluse dans les nouveaux programmes, sous
# la forme d'objectifs annuels », éduscol 6910). (niveau, matière, attendu, document, motif)
ATTENDUS: list[tuple[str, str, str, str, str]] = [
    ("CE2", "sciences", "Identifier les trois états de la matière et observer des changements d'états", "c2-2020", "Identifier les trois états de la matière et observer des changements d’états."),
    ("CE2", "sciences", "Connaître des caractéristiques du monde vivant, ses interactions, sa diversité", "c2-2020", "Connaître des caractéristiques du monde vivant, ses interactions, sa diversité."),
    ("CE2", "sciences", "Réaliser quelques objets et circuits électriques simples, en sécurité", "c2-2020", "Réaliser quelques objets et circuits électriques simples"),
    ("CE2", "histoire-géographie", "Situer un lieu sur une carte, sur un globe ou sur un écran", "c2-2020", "Situer un lieu sur une carte, sur un globe"),
    ("CE2", "histoire-géographie", "Repérer et situer quelques événements dans un temps long", "c2-2020", "Repérer et situer quelques événements dans un temps long."),
    ("CE2", "EMC", "Développer le sentiment d'appartenance à la communauté scolaire", "emc", "s’agit de développer le sentiment d’appartenance à la communauté scolaire"),
    ("CE2", "anglais", "Niveau visé : vers A1 du CECRL (attendus de fin de CE2)", "ang-ce2", "Attendus de fin d’année de CE2"),
    ("CM2", "sciences", "Caractériser un mouvement par des mesures", "c3-2023", "Caractériser un mouvement par des mesures."),
    ("CM2", "sciences", "Classer les organismes et établir les liens de parenté", "c3-2023", "Classer les organismes et établir les liens de parenté."),
    ("CM2", "EMC", "Comprendre les fondements de la vie en république", "emc", "ils sont amenés à comprendre les fondements de la vie en république"),
    ("CM2", "anglais", "Niveau visé : A1, vers A1+ (attendus de fin de CM2)", "ang-cm2", "Attendus de fin d’année de CM2"),
    ("6e", "anglais", "Niveau visé en fin de 6e : A1+ (anglais appris dès le primaire)", "ang-6e", "(langue apprise dès le primaire)"),
    ("6e", "EPS", "Avoir validé l'attestation du savoir nager en sécurité (ASNS)", "eps3", "En fin de sixième les élèves doivent avoir validé l’attestation du savoir nager"),
]

# fmt: on

# Calendrier scolaire 2026-2027, zone C (académies de Créteil, Montpellier, Paris, Toulouse, Versailles), relevé sur
# l'image officielle d'education.gouv.fr (juin 2026). Les cours reprennent le matin du jour donné ; la période s'arrête
# le jour de fin des cours (samedi).
CALENDRIER_ZONE_C = {
    "2026-2027": {
        "source": "https://www.education.gouv.fr/calendrier-scolaire-toutes-les-dates-des-cours-et-des-vacances-100148",
        "periodes": [
            ("2026-09-01", "2026-10-17", "Toussaint du 17/10 au 02/11/2026"),
            ("2026-11-02", "2026-12-19", "Noël du 19/12/2026 au 04/01/2027"),
            ("2027-01-04", "2027-02-06", "Hiver du 06/02 au 22/02/2027"),
            ("2027-02-22", "2027-04-03", "Printemps du 03/04 au 19/04/2027"),
            ("2027-04-19", "2027-07-03", "Été à partir du 03/07/2027"),
        ],
    },
}
# 2027-2028 : calendrier non publié au 17/11/2026 ; mois indicatifs seulement (proposition), à caler à la publication.
MOIS_INDICATIFS_2027 = [
    ("2027-09-01", "2027-10-16"),
    ("2027-11-02", "2027-12-18"),
    ("2028-01-03", "2028-02-12"),
    ("2028-02-28", "2028-04-15"),
    ("2028-05-02", "2028-07-01"),
]

# Préparer la 6e (fin de CM2) : proposition. Les notions de CM2 dont dépend le programme de 6e (mêmes domaines dans le
# programme de 6e du BO n°16 de 2025) ; les phrases du texte de 6e qui renvoient au CM2 sont citées comme officielles.
PREPARER_6E: dict[str, Any] = {
    "debut": "2027-05-31",
    "fin": "2027-07-03",
    "domaines": {
        "mathématiques": [
            "Les fractions",
            "Les nombres décimaux",
            "Les quatre opérations",
            "La résolution de problèmes",
            "La proportionnalité",
            "La géométrie plane",
            "Les aires",
        ],
        "français": [
            "Lire avec fluidité",
            "Analyser une phrase simple",
            "Approfondir sa maîtrise de la conjugaison",
            "Produire des écrits variés",
            "Mémoriser l’orthographe des mots",
        ],
    },
}

__all__ = ["ATTENDUS", "CALENDRIER_ZONE_C", "DOCS", "MOIS_INDICATIFS_2027", "NIVEAUX", "NOTIONS", "PREPARER_6E"]
