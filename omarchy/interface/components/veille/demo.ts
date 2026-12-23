/* Le mode démo de la vue Veille : des données fictives, affichées comme telles (bandeau « MODE DÉMO »), jamais
 * mélangées aux vraies. Reprises de la maquette (orbe-veille.html). Rien n'est envoyé au Core. */
import type { EtatVeille, Menace, Signal } from "./types";

const signaux = (source: string, n: number): Signal[] =>
  Array.from({ length: n }, (_, i) => ({ id: `demo-${source}-${i}`, source, type: "démo", cible: "", quand: "", empreinte: "", brut_resume: "" }));

let numero = 0;
const menace = (titre: string, etat: Menace["etat"], source: string, cible: string, confiance: number, n: number, resume: string): Menace =>
  ({ id: `demo-${++numero}`, titre, etat, cible, confiance, resume, signaux: signaux(source, n) });

export function etatDemo(): EtatVeille {
  const menaces = [
    menace("Identifiants exposés", "confirmee", "Base de fuites", "contact@exemple.fr", 96, 9, "Une adresse surveillée apparaît dans une fuite récente. Changer le mot de passe et vérifier la double authentification."),
    menace("Nom de domaine imité", "confirmee", "Certificats publics", "exemple.fr", 91, 7, "Un certificat vient d'être émis pour un nom presque identique au tien. Page de connexion copiée possible."),
    menace("Appareil inconnu", "analyse", "Réseau maison", "Wi-Fi", 64, 5, "Un appareil jamais vu s'est connecté cette nuit. Jarvis compare son fabricant et ses échanges."),
    menace("Appels réguliers suspects", "analyse", "Zeek et RITA", "Un poste du réseau", 72, 8, "Un poste contacte la même adresse à intervalle fixe. Ce rythme ressemble à un programme qui attend des ordres."),
    menace("Essais de connexion SSH", "traitee", "Journaux du serveur", "Serveur web", 99, 10, "Rafale d'essais depuis plusieurs adresses. Elles sont bloquées et aucun essai n'a abouti."),
    menace("Faille activement exploitée", "confirmee", "Catalogue KEV", "Une dépendance du site", 88, 6, "Une bibliothèque utilisée par un projet déployé figure au catalogue des failles exploitées. Mise à jour à préparer."),
    menace("Certificat bientôt expiré", "traitee", "Surveillance des sites", "exemple.fr", 100, 4, "Le certificat arrivait à échéance. Il a été renouvelé."),
  ];
  return compter({ compteurs: { lus: 12840, ecartes: 0, relies: 0, ouvertes: 0 }, menaces, refus: undefined,
    journal: [["Réseau", "inventaire terminé"], ["Fuites", "une adresse retrouvée"], ["Domaines", "un nom proche repéré"], ["Système", "journaux relus"]]
      .map(([qui, quoi]) => ({ qui, quoi, quand: "" })) });
}

const FUTURES: [string, string, string, number, number, string][] = [
  ["Fichier suspect téléchargé", "Règles YARA", "Dossier Téléchargements", 93, 8, "Un fichier correspond à une règle connue. Il est à isoler avant ouverture."],
  ["Mail de faux fournisseur", "Boîte mail", "Facturation", 89, 7, "Le domaine de l'expéditeur a deux jours et demande un changement de coordonnées bancaires."],
  ["Clé publiée par erreur", "Dépôts GitHub", "Un dépôt public", 97, 5, "Un texte qui ressemble à une clé d'accès vient d'être poussé. Il faut la révoquer, puis nettoyer l'historique."],
];
let prochaine = 0;

/** Une menace simulée arrive « en cours d'analyse ». Au plus 12 : la plus ancienne traitée laisse sa place. */
export function simuler(e: EtatVeille): { etat: EtatVeille; nouvelle: Menace } {
  const [titre, source, cible, confiance, n, resume] = FUTURES[prochaine++ % FUTURES.length];
  const nouvelle = menace(titre, "analyse", source, cible, confiance, n, resume);
  const menaces = [...e.menaces, nouvelle];
  if (menaces.length > 12) { const i = menaces.findIndex((m) => m.etat === "traitee"); menaces.splice(Math.max(0, i), 1); }
  const journal = [{ qui: source, quoi: `${n} signaux à relier`, quand: "" }, ...e.journal].slice(0, 6);
  return { etat: compter({ ...e, menaces, journal, compteurs: { ...e.compteurs, lus: e.compteurs.lus + n } }), nouvelle };
}

/** Change l'état d'une menace et note la ligne au journal. */
export function changer(e: EtatVeille, id: string, etat: Menace["etat"], qui: string, quoi: string): EtatVeille {
  const journal = [{ qui, quoi, quand: "" }, ...e.journal].slice(0, 6);
  return compter({ ...e, journal, menaces: e.menaces.map((m) => (m.id === id ? { ...m, etat } : m)) });
}

/** Les compteurs de la démo, recalculés comme le ferait le Core. */
export function compter(e: EtatVeille): EtatVeille {
  const relies = e.menaces.reduce((s, m) => s + m.signaux.length, 0);
  return { ...e, compteurs: { lus: e.compteurs.lus, relies, ecartes: Math.max(0, e.compteurs.lus - relies),
    ouvertes: e.menaces.filter((m) => m.etat === "analyse" || m.etat === "confirmee").length } };
}
