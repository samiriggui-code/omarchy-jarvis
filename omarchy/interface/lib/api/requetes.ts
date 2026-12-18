/* Les appels de l'interface au Core (étape 10 du chantier « Jarvis structuré ») : chaque requête vers le relais, le
 * cockpit Maison ou le pont part d'ici, avec les mêmes adresses (hote.ts) et les mêmes options qu'avant. Chacun rend la
 * réponse brute (ou le WebSocket) : le composant garde sa lecture et ses messages d'erreur. Les Paramètres ont les leurs
 * dans parametres.ts. */
import { MAISON, PONT, RELAIS } from "./hote";

/** GET sur le relais du pont (127.0.0.1:8767, ou /relais sur la tablette), sans cache. */
export const lireRelais = (chemin: string): Promise<Response> => fetch(`${RELAIS}${chemin}`, { cache: "no-store" });

/** GET sur le cockpit Maison (les Paramètres sur le PC, /maison sur la tablette), sans cache. */
export const lireMaison = (chemin: string): Promise<Response> => fetch(`${MAISON}${chemin}`, { cache: "no-store" });

/** POST d'un corps JSON, sans jeton (la tablette, à la même origine). */
export const posterJson = (url: string, corps: unknown): Promise<Response> =>
  fetch(url, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(corps) });

/** Le WebSocket du pont (l'adresse du pont, sauf un faux Core de test). */
export const ouvrirPont = (url: string = PONT): WebSocket => new WebSocket(url);
