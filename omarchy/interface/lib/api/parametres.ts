import { REGLAGES } from "./hote";
/* Page Paramètres : ce que le Core expose sur 127.0.0.1:8772 (core/jarvis_core/surfaces/reglages_http.py).
 * Le schéma et les groupes viennent du Core (config.py) : rien n'est recopié ici. La page ne lit ni n'écrit jamais
 * jarvis.toml ; un secret n'y transite qu'à l'aller, au moment de l'enregistrer, et n'en revient jamais. */

export const CORE = REGLAGES;

export type TypeReglage = "bool" | "int" | "float" | "texte" | "liste" | "choix";
export type Valeur = boolean | number | string | string[] | null;

export interface Reglage {
  cle: string;
  type: TypeReglage;
  libelle: string;
  aide: string;
  valeur: Valeur;
  defaut: Valeur;
  min: number | null;
  max: number | null;
  choix: string[];
  /** Valeurs que le Core connaît pour un réglage texte (les micros de la machine…) : proposées dans un menu. */
  propositions?: string[];
  source: "fichier" | "environnement" | "defaut";
  redemarrage: boolean;
  verrou: boolean;
  masque: boolean;
  a_redemarrer: boolean;
  variable: string;
}

export interface Section {
  id: string;
  titre: string;
  groupe: string;
  aide: string;
  reglages: Reglage[];
}

export interface EtatSecret {
  nom: string;
  libelle: string;
  aide: string;
  etat: "présente" | "absente" | "refusée" | "à vérifier";
  ou: string;
  testable: boolean;
  verdict: string;
  ms?: number | null;      // durée du dernier test (4/11)
  quand?: number | null;   // son heure (secondes epoch)
}

export interface Vue {
  groupes: { id: string; titre: string }[];
  sections: Section[];
  secrets: EtatSecret[];
  fichier: string;
  existe: boolean;
}

let jeton = "";

async function lireJeton(): Promise<string> {
  if (!jeton) {
    const r = await fetch(`${CORE}/config/jeton`, { cache: "no-store" });
    if (!r.ok) throw new Error("jeton");
    jeton = (await r.json()).jeton as string;
  }
  return jeton;
}

export async function lireVue(): Promise<Vue> {
  const r = await fetch(`${CORE}/config`, { cache: "no-store" });
  if (!r.ok) throw new Error("config");
  return (await r.json()) as Vue;
}

export async function poster(chemin: string, corps: unknown, reessai = false): Promise<{ status: number; data: Record<string, unknown> }> {
  const r = await fetch(`${CORE}${chemin}`, {
    method: "POST",
    cache: "no-store",
    headers: { "Content-Type": "application/json", "X-Jarvis-Jeton": await lireJeton() },
    body: JSON.stringify(corps),
  });
  if (r.status === 403 && !reessai) { // Core redémarré : son jeton a changé ; on le relit et on renvoie, une fois
    jeton = "";
    return poster(chemin, corps, true);
  }
  return { status: r.status, data: (await r.json().catch(() => ({}))) as Record<string, unknown> };
}

/* Les appareils (6/11) : GET /appareils. Une fiche par appareil connu du Core ; `reglages` : ses clés dans la section
 * « appareils » de la Vue (les valeurs restent là-bas, rien n'est dédoublé). */
export interface Pouvoir { groupe: string; libelle: string; detail: string; niveau: Niveau; outil: string; disponible: boolean; raison: string }
export interface FicheTechnique {
  id: string; nom: string; fabricant: string; annee?: number | null; generique: boolean; resume: string; voies: string[]; note: string;
  raccorder: string; parametres: { libelle: string; voie?: string; description?: string }[]; caracteristiques: Record<string, unknown>;
  certitude: string; preuves: string[];
}
export interface Appareil {
  id: string; nom: string; type: string; famille: string; piece: string; en_ligne: boolean; vu_il_y_a_s: number | null;
  modele: string; systeme: string; ecran: string; batterie: string; micro: string; applications?: number | null; version_appli: string;
  capacites: { id: string; libelle: string }[]; pouvoirs: Pouvoir[]; limites: string[]; reglages: string[]; reglages_aide: string;
  modifiable: boolean; fiche: FicheTechnique | null;
}
export interface VueAppareils { appareils: Appareil[]; sans_appareil: string[] }

export async function lireAppareils(): Promise<VueAppareils> {
  const r = await fetch(`${CORE}/appareils`, { cache: "no-store" });
  if (!r.ok) throw new Error("appareils");
  return (await r.json()) as VueAppareils;
}

export async function reglerAppareil(id: string, changes: { nom?: string; piece?: string }): Promise<void> {
  const { status, data } = await poster(`/appareils/${encodeURIComponent(id)}`, changes);
  if (status !== 200) throw new Error(String(data.erreur || "refusé"));
}

/** Enregistre une section : les valeurs normalisées, ou les erreurs par champ. */
export async function enregistrerSection(
  section: string,
  changes: Record<string, Valeur>,
): Promise<{ valeurs?: Record<string, Valeur>; erreurs?: Record<string, string> }> {
  const { status, data } = await poster(`/config/${section}`, changes);
  if (status === 200) return { valeurs: data.valeurs as Record<string, Valeur> };
  return { erreurs: (data.erreurs as Record<string, string>) || { _: String(data.erreur || "refusé") } };
}

export interface ReponseSecret {
  ok?: boolean;
  etat?: string;
  verdict?: string;
  raison?: string;
  erreur?: string;
  ms?: number | null;
  quand?: number | null;
}

/* La consommation (tableau de bord, 4/11) : GET /usage, gardée 5 min par le Core. null = source muette (« — »). */
export interface Usage {
  claude: { used: number; budget: number; pct: number } | null;
  credit_api: { depense: number; jour: number; appels: number; credit: number | null; total: number; restant: number | null; pct: number | null; taux: number | null } | null;
  elevenlabs: { ok: boolean; configured: boolean; tier?: string; character_count?: number; character_limit?: number;
    next_character_count_reset_unix?: number; status?: string } | null;
}

/* « À propos » (GET /infos, 4/11) : nom, version, cerveau, voix, interface, machine, modules. */
export interface Infos {
  nom: string; edition: string; revision: string; date: string; branche: string; etape: string; depuis_s: number;
  cerveau: string; sdk: string; voix: string; interface: string; next: string;
  machine: string; omarchy: string; hyprland: string; noyau: string; python: string;
  modules: number; outils: number; satellites: number;
}

export async function lireInfos(): Promise<Infos> {
  const r = await fetch(`${CORE}/infos`, { cache: "no-store" });
  if (!r.ok) throw new Error("infos");
  return (await r.json()) as Infos;
}

export async function lireUsage(): Promise<Usage> {
  const r = await fetch(`${CORE}/usage`, { cache: "no-store" });
  if (!r.ok) throw new Error("usage");
  return (await r.json()) as Usage;
}

/* Le playground (POST /playground) : une requête à l'API Anthropic, payée sur le crédit. */
export interface ReponsePlayground {
  texte?: string; stop_reason?: string; cout_usd?: number; ms?: number; erreur?: string;
  usage?: { input_tokens?: number; output_tokens?: number; cache_read_input_tokens?: number; cache_creation_input_tokens?: number };
}

export async function remettreCreditApi(): Promise<Usage["credit_api"]> {
  return (await poster("/usage/credit/remise", {})).data.credit_api as Usage["credit_api"];
}

export async function lancerPlayground(requete: { modele: string; message: string; systeme: string; effort: string; cache: boolean; conseiller: string }): Promise<ReponsePlayground> {
  return (await poster("/playground", requete)).data as ReponsePlayground;
}

export async function enregistrerSecret(nom: string, valeur: string): Promise<ReponseSecret> {
  return (await poster(`/secrets/${nom}`, { valeur })).data as ReponseSecret;
}

export async function effacerSecret(nom: string): Promise<ReponseSecret> {
  return (await poster(`/secrets/${nom}`, { effacer: true })).data as ReponseSecret;
}

export async function testerSecret(nom: string): Promise<ReponseSecret> {
  return (await poster(`/secrets/${nom}/tester`, {})).data as ReponseSecret;
}

/** Texte d'un champ ↔ valeur du schéma (la validation reste au Core). */
export function enTexte(r: Reglage, v: Valeur): string {
  if (v === null || v === undefined) return "";
  if (Array.isArray(v)) return v.join(", ");
  return String(v);
}

export function depuisTexte(r: Reglage, s: string): Valeur {
  const t = s.trim();
  if (!t) return "";
  if (r.type === "liste") return t.split(",").map((x) => x.trim()).filter(Boolean);
  return t; // nombres : le Core accepte « 0,8 » comme « 0.8 » et dit l'erreur s'il y en a une
}

/* Modules (3/11, core/jarvis_core/brain/modules.py) : un interrupteur par module du registre ; les essentiels ne se
 * coupent pas. Un module coupé disparaît des outils de Jarvis au tour suivant. */
export type Niveau = "lecture" | "action" | "owner_gate" | "critique";

export interface OutilModule {
  nom: string;
  risque: "lecture" | "action" | "critique";
  niveau: Niveau;
}

export interface EtatModule {
  module: string;
  nom: string;
  mission: string;
  niveau: Niveau;
  outils: OutilModule[];
  essentiel: boolean;
  raison: string;
  actif: boolean;
  sante?: SanteModule;
  decouverte?: boolean;
}

/* Besoins, santé et découverte d'un module (3/11, core/jarvis_core/brain/modules_sante.py). */
export type EtatSante = "coupé" | "non configuré" | "ok" | "dégradé" | "en panne" | "prêt" | "à tester";

export interface Besoin {
  genre: "secret" | "reglage" | "commande" | "module";
  nom: string;
  libelle: string;
  ok: boolean;
  requis: boolean;
}

export interface Sonde {
  sonde: string;
  ok: boolean | null; // null : non configurée (besoin facultatif vide), pas comptée comme une panne
  detail: string;
  ms: number | null;
}

export interface SanteModule {
  module: string;
  etat: EtatSante;
  besoins: { liste: Besoin[]; manquants: string[]; options_manquantes: string[] };
  sondes: Sonde[];
  quand: number | null;
}

export interface Proposition {
  source: string;
  reglage: string;
  libelle: string;
  valeur: string;
  actuelle?: boolean;
}

export async function testerModule(module: string): Promise<SanteModule> {
  const { status, data } = await poster(`/modules/${module}/tester`, {});
  if (status !== 200) throw new Error(String(data.erreur || "test impossible"));
  return data.sante as SanteModule;
}

export async function testerTousModules(): Promise<Destination[]> {
  const { status, data } = await poster("/modules/tester", {});
  if (status !== 200) throw new Error(String(data.erreur || "test impossible"));
  return data.destinations as Destination[];
}

export async function decouvrirModule(module: string): Promise<Proposition[]> {
  const { status, data } = await poster(`/modules/${module}/decouvrir`, {});
  if (status !== 200) throw new Error(String(data.erreur || "découverte impossible"));
  return (data.propositions || []) as Proposition[];
}

export interface Destination {
  destination: string;
  titre: string;
  modules: EtatModule[];
}

export async function lireModules(): Promise<Destination[]> {
  const r = await fetch(`${CORE}/modules`, { cache: "no-store" });
  if (!r.ok) throw new Error("modules");
  return ((await r.json()).destinations || []) as Destination[];
}

export async function basculerModule(
  module: string,
  actif: boolean,
): Promise<{ destinations?: Destination[]; message?: string; erreur?: string }> {
  const { status, data } = await poster(`/modules/${module}`, { actif });
  if (status === 200) return { destinations: data.destinations as Destination[], message: String(data.message || "") };
  return { erreur: String(data.erreur || "refusé") };
}

/* Diagnostic (POST /diagnostic, 4/11, core/jarvis_core/desktop/diagnostic.py) : cerveau, voix, écoute vérifiés d'un coup,
 * sans rien dépenser. `ok` : true, false, ou null (« sans objet » : réglé ainsi). */
export interface Controle { nom: string; ok: boolean | null; detail: string }
export interface DomaineDiag { id: string; titre: string; etat: "ok" | "dégradé" | "en panne"; controles: Controle[]; ms: number }

export async function diagnostiquer(domaine = ""): Promise<{ domaines: DomaineDiag[]; quand: number }> {
  const { status, data } = await poster("/diagnostic", domaine ? { domaine } : {});
  if (status !== 200) throw new Error(String(data.erreur || "diagnostic impossible"));
  return data as unknown as { domaines: DomaineDiag[]; quand: number };
}

/* Rubriques « dans le sens d'Octop » (core/jarvis_core/surfaces/reglages_lecture.py) : experts, équipes, connexions,
 * serveurs MCP, automatisations, foyer. Lecture ; seul l'interrupteur d'un expert écrit (`[experts]` de jarvis.toml). */
async function lireJson<T>(chemin: string): Promise<T> {
  const r = await fetch(`${CORE}${chemin}`, { cache: "no-store" });
  if (!r.ok) throw new Error(chemin);
  return (await r.json()) as T;
}

export interface AppliMcp { nom: string; etat: "branché" | "déclaré" | "non branché"; raison: string }
export interface Expert {
  id: string; nom: string; description: string; genre: "" | "f" | "m";
  personnalite: { code: string; nom: string; traits: string; reponse?: string; conflit?: string; organisation?: string } | null;
  modele: string; lecture_seule: boolean; outils: string[]; exclus: string[]; mcp: AppliMcp[]; skills: string[];
  avatar: boolean; actif: boolean; equipes: string[];
  soul?: string; savoir_faire?: { nom: string; texte: string }[];
}
export interface VueExperts { general: boolean; coordinateur: string; experts: Expert[]; erreurs: string[] }
export interface Equipe {
  id: string; nom: string; description: string; coordinateur: string;
  membres: { id: string; nom: string; genre: string; avatar: boolean; persona?: boolean; pilote?: boolean; part?: string[] }[];   // persona : un personnage (équipe Éducation)
}

export const lireExperts = () => lireJson<VueExperts>("/experts");
export const lireExpert = (id: string) => lireJson<Expert>(`/experts/${encodeURIComponent(id)}`);
export const lireEquipes = () => lireJson<{ general: boolean; equipes: Equipe[] }>("/equipes");
export const avatarExpert = (id: string) => `${CORE}/experts/${encodeURIComponent(id)}/avatar.png`;
export const avatarJarvis = () => `${CORE}/jarvis/avatar.png`;
export const avatarPersona = (cle: string) => `${CORE}/personas/${encodeURIComponent(cle)}/avatar.png`;

export async function basculerExpert(id: string, actif: boolean): Promise<string> {
  const { status, data } = await poster(`/experts/${encodeURIComponent(id)}`, { actif });
  if (status !== 200) throw new Error(String(data.erreur || "refusé"));
  return String(data.message || "");
}

/* Personas (core/jarvis_core/surfaces/reglages_personas.py) : la voix et l'ambiance de Jarvis (« passe-moi le prof »),
 * PAS les experts. Lecture ; seul l'interrupteur écrit (`[personas]` de jarvis.toml). */
export interface OutilPersona { nom: string; existe: boolean; actif: boolean; module: string }
export interface RituelPersona { texte: string; a_venir: boolean; planifie: boolean; propose: boolean }
export interface Persona {
  cle: string; nom: string; couleur: string; decor: string; voix: { nom: string; connue: boolean }; fiche: boolean;
  mission: string; mode: string; mode_libelle: string; outils: OutilPersona[]; declencheurs: string[];
  relais: { vers: string; vers_nom: string; pour: string; existe: boolean }[]; mesure: string[]; rituels: RituelPersona[];
  carnet: string; actif: boolean; avatar?: boolean; skill?: string; style?: string;
}
export interface VuePersonas { entree: { phrase: string; retour: string; note: string }; en_scene: string; personas: Persona[] }
export const lirePersonas = () => lireJson<VuePersonas>("/personas");
export const lirePersona = (cle: string) => lireJson<Persona>(`/personas/${encodeURIComponent(cle)}`);

export async function basculerPersona(cle: string, actif: boolean): Promise<string> {
  const { status, data } = await poster(`/personas/${encodeURIComponent(cle)}`, { actif });
  if (status !== 200) throw new Error(String(data.erreur || "refusé"));
  return String(data.message || "");
}

export interface Connexion {
  connexion: string; nom: string; description: string; modules: { module: string; nom: string }[];
  secrets: string[]; reglages: string[]; sante: SanteModule; sondes: number; details: Record<string, unknown>;
}
export const lireConnexions = async () => (await lireJson<{ connexions: Connexion[] }>("/connexions")).connexions;

export async function testerConnexion(id: string): Promise<SanteModule> {
  const { status, data } = await poster(`/connexions/${encodeURIComponent(id)}/tester`, {});
  if (status !== 200) throw new Error(String(data.erreur || "test impossible"));
  return data.sante as SanteModule;
}

/* Greffons (core/jarvis_core/surfaces/reglages_greffons.py, 21/12) : compétences et serveurs MCP choisis dans un
 * catalogue épinglé. Allumer une compétence attend le « oui » de samir à Jarvis : la réponse porte alors `question`. */
export interface Greffon {
  nom: string; sorte: "competence" | "mcp"; titre: string; description: string; etat: string;
  depot: string; commit: string; licence: string; demande: string; mcp: string;
}
export interface DetailGreffon extends Greffon { texte?: string; retire?: string; modifie?: boolean; fichiers?: string[]; outils?: string[] }
export const lireGreffons = () => lireJson<{ greffons: Greffon[]; erreurs: string[] }>("/greffons");
export const lireGreffon = (nom: string) => lireJson<DetailGreffon>(`/greffons/${encodeURIComponent(nom)}`);

export async function agirGreffon(
  nom: string, action: "installer" | "connecter" | "tester" | "desinstaller", oublierCompte = false,
): Promise<{ ok: boolean; message: string }> {
  const corps = action === "desinstaller" ? { oublier_compte: oublierCompte } : {};
  const { status, data } = await poster(`/greffons/${encodeURIComponent(nom)}/${action}`, corps);
  if (status !== 200) return { ok: false, message: String(data.erreur || "refusé") };
  return { ok: Boolean(data.ok), message: String(data.message || "") };
}

export async function basculerGreffon(nom: string, actif: boolean): Promise<{ ok: boolean; message: string; question?: string }> {
  const { status, data } = await poster(`/greffons/${encodeURIComponent(nom)}`, { actif });
  if (status === 409) return { ok: false, message: "", question: String(data.question || "") };
  if (status !== 200) return { ok: false, message: String(data.erreur || "refusé") };
  return { ok: true, message: String(data.message || "") };
}

export interface ServeurDeclare { nom: string; description: string; transport: string; secret: string; outils: string[]; utilisable: boolean; raison: string }
export interface FicheMcp {
  nom: string; description: string; transport: string; adresse: string; secret: string; outils: string[];
  offre: string; palier: string; pour: string[]; experts: string[]; etat: AppliMcp["etat"]; raison: string;
  etapes: string[]; bloc: string;
}
export interface VueMcp { declares: ServeurDeclare[]; erreurs: string[]; catalogue: FicheMcp[]; a_creer: string[] }
export const lireMcp = () => lireJson<VueMcp>("/mcp");

export interface Planifie {
  id: string; source: "automatisations" | "routines" | "rappels" | "minuteurs" | "persona"; nom: string; action: string; expert: string;
  persona: string; proposee: boolean;
  declencheur: string; quand: string; prochaine: string | null; destination: string; actif: boolean;
  derniere: number | null; derniere_issue: string; note: string; pause: boolean;
  /* 17/11 : de quoi reprendre l'automatisation dans le formulaire, et ce que la page peut en faire. */
  nom_brut: string; type: "phrase" | "outil"; texte: string; expert_id: string; modifiable: boolean; lancable: boolean;
}
export interface VueAutomatisations { general: boolean; en_marche: boolean; experts: boolean; masque: boolean; pause: string; liste: Planifie[] }
export const lireAutomatisations = () => lireJson<VueAutomatisations>("/automatisations");

/* Créer, modifier, lancer (core/jarvis_core/surfaces/reglages_automatisations.py, 17/11) : derrière le jeton de session,
 * depuis le PC seulement ; un lancement passe par la garde (origine LOCAL : jamais critique, jamais d'accord contourné). */
export type DestinationAuto = "voix" | "notification" | "ecran" | "aucune";
export interface SaisieAutomatisation {
  nom?: string; declencheur?: string; destination?: DestinationAuto; actif?: boolean;
  action?: { type: "phrase"; texte: string; persona?: string; expert?: string };
}
export interface Apercu { declencheur: string; quand: string; evenement: boolean; prochaines: string[] }
export interface EvenementConnu { declencheur: string; source: string; type: string; libelle: string }

async function ecrireAuto(chemin: string, corps: unknown): Promise<string> {
  const { status, data } = await poster(chemin, corps);
  if (status !== 200 && status !== 202) throw new Error(String(data.erreur || "refusé"));
  return String(data.message || "");
}
export const creerAutomatisation = (s: SaisieAutomatisation) => ecrireAuto("/automatisations", s);
export const modifierAutomatisation = (id: string, s: SaisieAutomatisation) => ecrireAuto(`/automatisations/${encodeURIComponent(id)}`, s);
export const supprimerAutomatisation = (id: string) => ecrireAuto(`/automatisations/${encodeURIComponent(id)}/supprimer`, {});
export const lancerAutomatisation = (id: string) => ecrireAuto(`/automatisations/${encodeURIComponent(id)}/lancer`, {});
export const lancerPersona = (cle: string, consigne: string, destination: DestinationAuto) =>
  ecrireAuto(`/personas/${encodeURIComponent(cle)}/lancer`, { consigne, destination });
export const lancerExpert = (id: string, consigne: string, destination: DestinationAuto) =>
  ecrireAuto(`/experts/${encodeURIComponent(id)}/lancer`, { consigne, destination });
export const lireEvenementsConnus = async () => (await lireJson<{ evenements: EvenementConnu[] }>("/evenements/connus")).evenements;

export async function apercuDeclencheur(declencheur: string): Promise<Apercu> {
  const r = await fetch(`${CORE}/automatisations/apercu?declencheur=${encodeURIComponent(declencheur)}&n=3`, { cache: "no-store" });
  const d = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(String(d.erreur || "déclencheur illisible"));
  return d as Apercu;
}

export interface RoleFoyer { id: string; libelle: string; reconnu: string; droits: string; compte: string; permissions: string[] }
export const lireFoyer = () => lireJson<{ roles: RoleFoyer[]; a_venir: string[] }>("/foyer");

/* Connaissances (core/jarvis_core/surfaces/reglages_connaissances.py, 17/11) : les bases de documents sur ce PC.
 * Lecture et écritures depuis le PC seulement (refusées quand c'est relayé d'un appareil : documents privés). */
export type EtatDocument = "attente" | "cours" | "pret" | "refuse" | "echec";
export interface BaseConnaissances {
  nom: string; description: string; lecteurs: string[]; documents: number; etats: Record<string, number>;
  passages: number; avec_vecteurs: number; taille: number;
}
export interface DocumentConnaissances {
  id: string; titre: string; chemin: string; taille: number; etiquettes: string[]; etat: EtatDocument; erreur: string;
  modele: string; pages: number; passages: number; ajoute: string; indexe: string;
}
export interface MoteurVecteurs {
  actuel: string; role: string; passages: number; avec_vecteurs: number;
  ocr: { cle: string; verdict: string; pret: boolean }; ocr_local: boolean;
}
export interface VueConnaissances {
  general: boolean; bases: BaseConnaissances[]; file: { attente: number; en_cours: string };
  modeles: { modele: string; disponible: boolean }[]; moteur: MoteurVecteurs; lecteurs: string[];
}
export interface ResultatConnaissances {
  base: string; document: string; titre: string; page: number | null; passage: string; chemin: string; score: number; texte: string;
}
export const lireConnaissances = () => lireJson<VueConnaissances>("/connaissances");
export const lireDocumentsBase = async (base: string) =>
  (await lireJson<{ documents: DocumentConnaissances[] }>(`/connaissances/${encodeURIComponent(base)}/documents`)).documents;
export async function chercherConnaissances(question: string, base = ""): Promise<ResultatConnaissances[]> {
  const q = `q=${encodeURIComponent(question)}${base ? `&base=${encodeURIComponent(base)}` : ""}`;
  const r = await fetch(`${CORE}/connaissances/chercher?${q}`, { cache: "no-store" });
  const d = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(String(d.erreur || "recherche impossible"));
  return (d as { resultats: ResultatConnaissances[] }).resultats;
}
async function ecrireConnaissances(chemin: string, corps: unknown): Promise<string> {
  const { status, data } = await poster(chemin, corps);
  if (status !== 200) throw new Error(String(data.erreur || "refusé"));
  return String(data.message || "");
}
export const ajouterDocument = (base: string, chemin: string) =>
  ecrireConnaissances(`/connaissances/${encodeURIComponent(base)}/ajouter`, { chemin });
export const deposerDocument = (base: string, nom: string, contenu: string) =>
  ecrireConnaissances(`/connaissances/${encodeURIComponent(base)}/ajouter`, { nom, contenu });
export const reindexerBase = (base: string, document = "") =>
  ecrireConnaissances(`/connaissances/${encodeURIComponent(base)}/reindexer`, document ? { document } : {});
