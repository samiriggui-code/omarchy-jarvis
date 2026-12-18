/* L'état du graphe, tel que le Core l'envoie (modules/memoire/graphe/stockage.py, message « graphe_etat »). */
export type Carte = { id: string; type: string; titre: string; sous_titre: string; resume: string; quand: string; x: number | null; y: number | null };
export type Lien = { de: string; vers: string; relation: string };
export type EtatGraphe = { noeuds: Carte[]; liens: Lien[]; total: number; refus?: string };
