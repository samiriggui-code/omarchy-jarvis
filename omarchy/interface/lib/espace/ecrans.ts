/**
 * Les écrans, tels que la surcouche les voit (Lot 1, 19/12) : overlay.py envoie l'évènement `jarvis-ecrans`
 * {ecrans:[{nom,id,l,h,lp,hp,x,y,echelle,hz,actif,reserve:[gauche,haut,droite,bas]}], hud:"DP-2"} à l'affichage et à
 * chaque branchement ou retrait d'écran. Lu par `useEcrans()` ; servira aux espaces de travail (Lots 3 et 5).
 */
import { useSyncExternalStore } from "react";

export type Ecran = {
  nom: string; id: number; l: number; h: number; lp: number; hp: number; x: number; y: number;
  echelle: number; hz: number; actif: boolean; reserve: [number, number, number, number];
};
export type EtatEcrans = { ecrans: Ecran[]; hud: string | null };

const VIDE: EtatEcrans = { ecrans: [], hud: null };
let etat: EtatEcrans = VIDE;
const abonnes = new Set<() => void>();

export const lireEcrans = () => etat;

/** Ajoute un état reçu (aussi utilisé par les tests). Refuse ce qui n'a pas la bonne forme. */
export function recevoirEcrans(d: unknown): void {
  const o = d as Partial<EtatEcrans> | null;
  if (!o || !Array.isArray(o.ecrans)) return;
  etat = { ecrans: o.ecrans.filter((e) => e && typeof e.nom === "string" && e.l > 0 && e.h > 0), hud: typeof o.hud === "string" ? o.hud : null };
  abonnes.forEach((f) => f());
}

if (typeof window !== "undefined") {
  window.addEventListener("jarvis-ecrans", (e) => recevoirEcrans((e as CustomEvent).detail));
  (window as unknown as { __jarvisEcrans: () => EtatEcrans }).__jarvisEcrans = lireEcrans;   // tests, diagnostic
}

const abonner = (f: () => void) => { abonnes.add(f); return () => { abonnes.delete(f); }; };
export const useEcrans = () => useSyncExternalStore(abonner, lireEcrans, () => VIDE);
