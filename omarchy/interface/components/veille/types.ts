/* L'état de la veille, tel que le Core l'enverra (message « veille_etat », lot 2 de
 * docs/claude/handoff/2026-12-21-veille-orbe/PROMPT.md). La page ne fait qu'afficher : les compteurs, les menaces et le
 * journal sont calculés par le Core sur les vraies données. */

export type EtatMenace = "analyse" | "confirmee" | "traitee" | "ecartee";

export type Signal = { id: string; source: string; type: string; cible: string; quand: string; empreinte: string; brut_resume: string };

export type Menace = {
  id: string; titre: string; resume: string; etat: EtatMenace;
  confiance: number;          // 0 à 100
  cible: string;
  signaux: Signal[];
};

export type Compteurs = { lus: number; ecartes: number; relies: number; ouvertes: number };
export type LigneJournal = { qui: string; quoi: string; quand: string };
export type EtatVeille = { compteurs: Compteurs; menaces: Menace[]; journal: LigneJournal[]; refus?: string };

export const COULEUR: Record<EtatMenace, string> = { analyse: "#ff9a3d", confirmee: "#ff4b5c", traitee: "#4ade9b", ecartee: "#9fb2c2" };
export const MOT: Record<EtatMenace, string> = { analyse: "En cours d'analyse", confirmee: "Menace confirmée", traitee: "Traitée", ecartee: "Écartée" };

const ETATS = new Set<string>(["analyse", "confirmee", "traitee", "ecartee"]);
const texte = (v: unknown) => (typeof v === "string" ? v : v == null ? "" : String(v));
const nombre = (v: unknown) => { const n = Number(v); return Number.isFinite(n) && n >= 0 ? n : 0; };
const liste = (v: unknown): Record<string, unknown>[] => (Array.isArray(v) ? v.filter((x) => x && typeof x === "object") : []);

function lireSignal(s: Record<string, unknown>): Signal {
  return { id: texte(s.id), source: texte(s.source), type: texte(s.type), cible: texte(s.cible), quand: texte(s.quand),
    empreinte: texte(s.empreinte), brut_resume: texte(s.brut_resume) };
}

function lireMenace(m: Record<string, unknown>): Menace | null {
  const id = texte(m.id), etat = texte(m.etat);
  if (!id || !ETATS.has(etat)) return null;
  return { id, titre: texte(m.titre) || "Menace sans titre", resume: texte(m.resume), etat: etat as EtatMenace,
    confiance: Math.min(100, Math.round(nombre(m.confiance))), cible: texte(m.cible), signaux: liste(m.signaux).map(lireSignal) };
}

/** Le message « veille_etat » du Core, vérifié champ par champ : ce qui manque ou ne va pas est laissé de côté. */
export function lireVeille(m: Record<string, unknown>): EtatVeille {
  const c = (m.compteurs && typeof m.compteurs === "object" ? m.compteurs : {}) as Record<string, unknown>;
  return {
    compteurs: { lus: nombre(c.lus), ecartes: nombre(c.ecartes), relies: nombre(c.relies), ouvertes: nombre(c.ouvertes) },
    menaces: liste(m.menaces).map(lireMenace).filter((x): x is Menace => !!x),
    journal: liste(m.journal).map((l) => ({ qui: texte(l.qui), quoi: texte(l.quoi), quand: texte(l.quand) })).filter((l) => l.qui || l.quoi),
    refus: m.refus ? texte(m.refus) : undefined,
  };
}

/** La source d'une menace : celle de son premier signal. */
export const sourceDe = (m: Menace) => m.signaux.find((s) => s.source)?.source || "—";
