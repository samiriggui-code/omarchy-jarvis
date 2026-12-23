/* Les espaces de travail dans le graphe : la place des applis, gardée par la surcouche (espace_dispositions.py). Leurs
 * cartes n'existent que dans la page : le Core ne les voit pas, et ne reçoit aucun de leurs gestes.
 * Repliés, ils attendent ; en déplier un montre ses applis et replie l'autre. Seul « rappeler » bouge des fenêtres. */
import { useCallback, useEffect, useState } from "react";
import type { Carte, EtatGraphe, Lien } from "./types";

export type Espace = { id: string; nom: string; applis: { nom: string; bureau: number; ouverte: boolean }[] };
type Place = { x: number; y: number };
const PLACES = "graphe-espaces-places";   // la place donnée à la main aux cartes d'espace
export const post = (m: string) => (window as any).webkit?.messageHandlers?.jarvis?.postMessage(m);
export const estLocale = (id: string) => /^(espace|appli|veille):/.test(id);
export const rappeler = (id: string) => post(`espace:rappeler:${id.slice("espace:".length)}`);

const vide = { x: null, y: null, resume: "", quand: "" };
const pluriel = (n: number, mot: string) => `${n} ${mot}${n > 1 ? "s" : ""}`;
function carteEspace(e: Espace, places: Record<string, Place>): Carte {
  const id = `espace:${e.id}`, fermees = e.applis.filter((a) => !a.ouverte).length;
  return { ...vide, id, type: "espace", titre: e.nom, ...places[id],
    sous_titre: pluriel(e.applis.length, "appli") + (fermees ? ` · ${pluriel(fermees, "fermée")}` : "") };
}

/** L'état du Core, plus les cartes d'espace et les applis de celui qui est déplié. Un graphe refusé n'en montre aucun. */
export function avecEspaces(etat: EtatGraphe | null, espaces: Espace[], ouvert: string | null, places: Record<string, Place>): EtatGraphe | null {
  if (!etat || etat.refus || !espaces.length) return etat;
  const e = espaces.find((x) => `espace:${x.id}` === ouvert);
  const applis: Carte[] = (e?.applis || []).map((a, i) => ({ ...vide, id: `appli:${e!.id}:${i}`, type: "appli", titre: a.nom, sous_titre: a.ouverte ? "ouverte" : "fermée" }));
  const liens: Lien[] = applis.map((a, i) => ({ de: ouvert!, vers: a.id, relation: `bureau ${e!.applis[i].bureau}` }));
  return { ...etat, noeuds: [...espaces.map((x) => carteEspace(x, places)), ...applis, ...etat.noeuds], liens: [...liens, ...etat.liens], total: etat.total + espaces.length };
}

/** La carte de la vue Veille : toujours là (sauf graphe refusé), avec le nombre de menaces à traiter. Elle ouvre la vue. */
export const CARTE_VEILLE = "veille:vue";
export function avecVeille(etat: EtatGraphe | null, aTraiter: number | null, places: Record<string, Place>): EtatGraphe | null {
  if (!etat || etat.refus) return etat;
  const sous_titre = aTraiter === null ? "en attente des données" : aTraiter ? pluriel(aTraiter, "menace") + " à traiter" : "aucune menace";
  const carte: Carte = { ...vide, id: CARTE_VEILLE, type: "veille", titre: "Veille", sous_titre,
    resume: "Tes domaines, tes adresses et ton réseau", ...places[CARTE_VEILLE] };
  return { ...etat, noeuds: [carte, ...etat.noeuds], total: etat.total + 1 };
}

/** Ce que la surcouche envoie, et ce que la page retient : l'espace déplié, la place des cartes, le dernier message. */
export function useEspaces() {
  const [espaces, setEspaces] = useState<Espace[]>([]), [ouvert, setOuvert] = useState<string | null>(null), [message, setMessage] = useState("");
  const [places, setPlaces] = useState<Record<string, Place>>(() => { try { return JSON.parse(localStorage.getItem(PLACES) || "{}"); } catch { return {}; } });
  useEffect(() => {
    const recevoir = (ev: Event) => {
      const d = (ev as CustomEvent).detail || {};
      const liste: Espace[] = d.espaces || [];
      setEspaces((avant) => (JSON.stringify(avant) === JSON.stringify(liste) ? avant : liste));
      setMessage(d.message || "");
    };
    window.addEventListener("jarvis-espaces", recevoir);
    return () => window.removeEventListener("jarvis-espaces", recevoir);
  }, []);
  useEffect(() => { if (!message) return; const t = setTimeout(() => setMessage(""), 5000); return () => clearTimeout(t); }, [message]);
  const placer = useCallback((id: string | null, x = 0, y = 0) => setPlaces((p) => {   // null : tout ranger
    const n = id ? { ...p, [id]: { x, y } } : {};
    try { localStorage.setItem(PLACES, JSON.stringify(n)); } catch { /* sans mémoire : la place dure le temps de la vue */ }
    return n;
  }), []);
  return { espaces, ouvert, setOuvert, message, places, placer };
}
