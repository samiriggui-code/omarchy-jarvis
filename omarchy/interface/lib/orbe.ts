/* Quelle orbe de Jarvis dessiner (21/12) : « nouvelle » (la houle de la maquette de veille) ou « ancienne » (l'orbe
 * d'avant, gardée pour revenir en arrière tout de suite). Ordre : `?orbe=` dans l'adresse (tests, essais), sinon le
 * réglage [interface] orbe du Core (message `scene_reglages`), sinon « nouvelle ». */
import { useSyncExternalStore } from "react";

export type OrbeVariante = "nouvelle" | "ancienne";

const ecoutes = new Set<() => void>();
let duCore: OrbeVariante = "nouvelle";

function forcee(): OrbeVariante | null {
  if (typeof window === "undefined") return null;
  const v = new URLSearchParams(window.location.search).get("orbe");
  return v === "ancienne" || v === "nouvelle" ? v : null;
}

export function orbeVariante(): OrbeVariante {
  return forcee() ?? duCore;
}

export function setOrbeVariante(v: string): void {
  const n: OrbeVariante = v === "ancienne" ? "ancienne" : "nouvelle";
  if (n === duCore) return;
  duCore = n;
  ecoutes.forEach((f) => f());
}

export function useOrbeVariante(): OrbeVariante {
  return useSyncExternalStore(
    (f) => { ecoutes.add(f); return () => { ecoutes.delete(f); }; },
    orbeVariante,
    () => "nouvelle",
  );
}
