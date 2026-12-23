/* Le check système tel que le Core l'envoie (modules/corps/soi/controle, messages controle_etat et controle_schema). */
export type Verdict = "ok" | "warn" | "crit" | "rien" | "pause" | "jarvis";
export type Serie = { t: string; d: number[]; u: string; s?: number; b?: number; l?: string[] };
export type Constat = { code: string; n: string; v: Verdict; d: string; w: string; etapes: string[]; q: string; risque: string;
  serie: Serie | null; appareils: { cle: string; nom: string; marque: string }[] };
export type Systeme = { c: string; n: string; r: string; q: string; p: { code: string; n: string }[] };
export type Chemin = { boites: { id: string; nom: string; quoi: string }[]; liens: { de: string; vers: string; mot: string; casse: boolean; coupe: boolean }[] };
export type MessageControle = Partial<Chemin> & { kind: "controle_etat" | "controle_chemin"; phase?: "debut" | "points" | "fin" | "refus" | "ordre"; ordre?: "ouvrir" | "suivant" | "confier" | "fermer" | "resultat"; systemes?: Systeme[]; points?: Constat[];
  erreurs?: number[]; quand?: number; refus?: string; code?: string };
/** Un point de la roue : son nom d'abord, son constat quand le Core l'a rendu, `vu` quand la roue s'est arrêtée dessus. */
export type PointRoue = { s: number; code: string; n: string; r: Constat | null; v: Verdict; vu: boolean };

export const MOT: Record<Verdict, string> = { ok: "Bon", warn: "À surveiller", crit: "Critique", rien: "Non vérifié", pause: "De côté", jarvis: "Confié à Jarvis" };
export const RANG: Record<Verdict, number> = { ok: 0, pause: 0.2, jarvis: 0.5, rien: 1, warn: 2, crit: 3 };
export type Palette = Record<Verdict | "encre" | "doux" | "carte" | "attente" | "metal" | "secteur", string>;
