/* Le rangement automatique du graphe (ELK, « en couches » de gauche à droite). Une carte déplacée à la main garde sa
 * place ; les autres sont rangées, puis poussées vers le bas si elles tombent sur elle. */
import { hauteur } from "./cartes";
import type { Carte, EtatGraphe } from "./types";

const LARGEUR = 250;
type Place = { x: number; y: number };

/** Les cartes reliées à celle-ci, avec le nom du lien. */
export function voisines(e: EtatGraphe, id: string): { carte: Carte; relation: string }[] {
  const par = new Map(e.noeuds.map((n) => [n.id, n]));
  return e.liens.filter((l) => l.de === id || l.vers === id)
    .flatMap((l) => { const carte = par.get(l.de === id ? l.vers : l.de); return carte ? [{ carte, relation: l.relation }] : []; });
}

/** Le groupe d'une carte : celles qui ne tiennent au graphe que par elle (repliées, elles rentrent dedans). */
export function groupe(e: EtatGraphe, id: string): string[] {
  const proches = [...new Set(e.liens.flatMap((l) => (l.de === id ? [l.vers] : l.vers === id ? [l.de] : [])))];
  return proches.filter((v) => e.liens.every((l) => (l.de !== v && l.vers !== v) || l.de === id || l.vers === id));
}

export async function ranger(e: EtatGraphe): Promise<Record<string, Place>> {
  const { default: ELK } = await import("elkjs/lib/elk.bundled.js");
  const g = await new ELK().layout({
    id: "graphe",
    layoutOptions: { "elk.algorithm": "layered", "elk.direction": "RIGHT", "elk.spacing.nodeNode": "34",
      "elk.layered.spacing.nodeNodeBetweenLayers": "130", "elk.spacing.componentComponent": "60", "elk.aspectRatio": "1.7" },
    children: e.noeuds.map((n) => ({ id: n.id, width: LARGEUR, height: hauteur(n) })),
    edges: e.liens.map((l) => ({ id: `${l.de}>${l.vers}`, sources: [l.de], targets: [l.vers] })),
  });
  const places: Record<string, Place> = {}, prises: (Place & { h: number })[] = [], haut = new Map(e.noeuds.map((n) => [n.id, hauteur(n)]));
  for (const n of e.noeuds) if (n.x != null && n.y != null) { places[n.id] = { x: n.x, y: n.y }; prises.push({ ...places[n.id], h: hauteur(n) }); }
  if (!prises.length) { for (const c of g.children || []) places[c.id] = { x: c.x || 0, y: c.y || 0 }; return places; }
  const touche = (a: Place & { h: number }, b: Place & { h: number }) => Math.abs(a.x - b.x) < LARGEUR + 20 && a.y < b.y + b.h + 16 && b.y < a.y + a.h + 16;
  for (const c of [...(g.children || [])].sort((a, b) => (a.y || 0) - (b.y || 0))) {
    if (places[c.id]) continue;
    const p = { x: c.x || 0, y: c.y || 0, h: haut.get(c.id) || 0 };
    for (let q; (q = prises.find((o) => touche(p, o)));) p.y = q.y + q.h + 34;
    places[c.id] = { x: p.x, y: p.y }; prises.push(p);
  }
  return places;
}
